"""Tests of the HTTP layer, limits and decoding with a fake recogniser (not part of the installed package).

    pip install -r ../requirements.txt pytest && pytest
"""

import io
import sys
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import av
import numpy as np
import pytest
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import server  # noqa: E402

TOKEN = "t" * 64
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def wav(seconds: float, rate: int = 48000, channels: int = 2) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    samples = np.repeat((np.sin(2 * np.pi * 220 * t) * 9000).astype(np.int16), channels)
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return f.getvalue()


def convert(data: bytes, fmt: str, codec: str, rate: int = 48000, **options) -> bytes:
    out = io.BytesIO()
    with av.open(io.BytesIO(data)) as i, av.open(out, "w", format=fmt, options=options) as o:
        s = o.add_stream(codec, rate=rate, layout="mono")
        for frame in i.decode(audio=0):
            o.mux(s.encode(frame))
        o.mux(s.encode(None))
    return out.getvalue()


class FakeEngine(server.Engine):
    """Everything real except the model."""

    def __init__(self, config):
        super().__init__(config)
        self.hold = threading.Event()
        self.hold.set()
        self.error = None
        self.seen = []

    def load(self):
        self.status = "ready"

    def transcribe(self, data, language, deadline):
        self.hold.wait(10)
        if self.error:
            raise self.error
        audio = server.decode(data, self.config.max_audio_seconds, deadline)
        self.seen.append(language)
        return {"text": "hello", "language": language or "en", "duration_seconds": audio.size / server.RATE,
                "processing_seconds": 0.5}


@pytest.fixture
def make(tmp_path, monkeypatch):
    clients = []

    def build(**env):
        (tmp_path / "token").write_text(TOKEN + "\n")
        for k, v in {"MODELS_DIR": tmp_path, "TOKEN_FILE": tmp_path / "token", **env}.items():
            monkeypatch.setenv(f"ATLAS_STT_{k}", str(v))
        config = server.Config.from_env()
        engine = FakeEngine(config)
        client = TestClient(server.Service(config, engine).app(), raise_server_exceptions=False)
        client.__enter__()
        clients.append((client, engine))
        client.engine = engine
        client.token_file = tmp_path / "token"
        return client

    yield build
    for client, engine in clients:
        engine.hold.set()
        client.__exit__(None, None, None)


def post(client, body, headers=AUTH, query=""):
    r = client.post("/v1/transcribe" + query, content=body, headers=headers)
    return r.status_code, r.json()


CLIP = wav(1)
FORMATS = {
    "wav": CLIP,
    "iphone mp4": convert(CLIP, "mp4", "aac", movflags="frag_keyframe+empty_moov"),
    "plain mp4": convert(CLIP, "mp4", "aac"),
    "mp4 44.1k": convert(wav(1, 44100), "mp4", "aac", 44100),
    "webm": convert(CLIP, "webm", "libopus"),
    "ogg": convert(CLIP, "ogg", "libopus"),
}


@pytest.mark.parametrize("name", FORMATS)
def test_browser_formats(name):
    audio = server.decode(FORMATS[name], 35, time.monotonic() + 10)
    assert audio.dtype == np.float32 and 0.95 < audio.size / server.RATE < 1.1
    assert 0.2 < np.abs(audio).max() < 0.45  # the test encoder itself is a bit loud
    spectrum = np.abs(np.fft.rfft(audio))
    assert abs(np.argmax(spectrum) * server.RATE / audio.size - 220) < 3  # right pitch: rate and channels are right


@pytest.mark.parametrize(("data", "code"), [
    (b"#EXTM3U\nhttp://10.100.0.11/", "unsupported_format"),
    (b"ffconcat version 1.0\nfile /etc/passwd", "unsupported_format"),
    (b"fLaC" + bytes(100), "unsupported_format"),
    (b"x", "unsupported_format"),
    (FORMATS["plain mp4"][:60], "invalid_audio"),
    (b"\x1aE\xdf\xa3" + b"\xff" * 300, "invalid_audio"),
    (wav(0), "invalid_audio"),
])
def test_bad_audio(data, code):
    with pytest.raises(server.SttError) as e:
        server.decode(data, 35, time.monotonic() + 10)
    assert e.value.code == code


def test_decoding_stops_at_the_limit_and_the_deadline():
    with pytest.raises(server.SttError) as e:
        server.decode(convert(wav(20), "webm", "libopus"), 5, time.monotonic() + 10)
    assert (e.value.status, e.value.code) == (413, "too_long")
    with pytest.raises(server.SttError) as e:
        server.decode(CLIP, 5, time.monotonic() - 1)
    assert e.value.code == "timeout"


def test_repeated_decoding_leaves_no_threads_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "get_speech_timestamps", lambda _: [])
    monkeypatch.setenv("ATLAS_STT_MODELS_DIR", str(tmp_path))
    engine = server.Engine(server.Config.from_env())
    counts = []
    for _ in range(12):
        engine.transcribe(FORMATS["iphone mp4"], None, time.monotonic() + 10)
        with pytest.raises(server.SttError):
            engine.transcribe(FORMATS["plain mp4"][:60], None, time.monotonic() + 10)
        counts.append(len(list(Path("/proc/self/task").iterdir())))
    assert counts[-1] <= counts[1]


def test_answer_and_health_counters(make):
    c = make()
    h = c.get("/health").json()
    assert h["status"] == "ready" and h["model"] == "small" and h["languages"] == ["en", "pl"]
    assert h["last_processing_seconds"] is h["average_processing_seconds"] is None
    status, body = post(c, FORMATS["webm"], query="?language=pl")
    assert status == 200 and set(body) == {"text", "language", "duration_seconds", "processing_seconds"}
    post(c, CLIP)
    assert c.engine.seen == ["pl", None]
    h = c.get("/health").json()
    assert (h["requests"], h["average_processing_seconds"], h["active"], h["waiting"]) == (2, 0.5, 0, 0)
    assert "hello" not in str(h)


def test_authentication(make):
    c = make()
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": f"Basic {TOKEN}"},
                    {"Authorization": TOKEN}, {"Authorization": b"Bearer \xff\xfe"}):
        assert post(c, CLIP, headers)[1]["error"] == "unauthorized"
    c.token_file.write_text("n" * 64)  # replaced without a restart
    assert post(c, CLIP)[0] == 401
    assert post(c, CLIP, {"Authorization": "Bearer " + "n" * 64})[0] == 200
    for bad in ("", "short"):  # an empty token file must not let an empty token in
        c.token_file.write_text(bad)
        assert post(c, CLIP, {"Authorization": f"Bearer {bad}"})[0] == 401
    c.token_file.unlink()
    assert post(c, CLIP)[0] == 401


def test_requests_that_are_refused(make):
    c = make(MAX_UPLOAD_MB=1, MAX_AUDIO_SECONDS=2)
    assert post(c, b"")[1]["error"] == "empty_body"
    assert post(c, CLIP, query="?language=de")[1]["error"] == "invalid_language"
    assert post(c, bytes(1024 * 1024 + 1))[1]["error"] == "too_large"
    assert post(c, iter([bytes(700_000)] * 2))[1]["error"] == "too_large"  # chunked, no Content-Length
    assert post(c, wav(3))[1]["error"] == "too_long"
    assert c.get("/v1/transcribe").json()["error"] == "method_not_allowed"
    assert c.get("/docs").json()["error"] == "not_found"
    c.engine.error = RuntimeError("secret words")
    status, body = post(c, CLIP)
    assert status == 500 and body["error"] == "internal" and "secret" not in str(body)
    c.engine.error = None
    assert post(c, CLIP)[0] == 200
    c.engine.status = "loading"
    assert post(c, CLIP)[1]["error"] == "not_ready" and c.get("/health").status_code == 503


def test_one_runs_two_wait_the_rest_is_refused(make):
    c = make()
    c.engine.hold.clear()
    with ThreadPoolExecutor(6) as pool:
        jobs = [pool.submit(post, c, CLIP) for _ in range(6)]
        for _ in range(100):
            h = c.get("/health").json()
            if sum(j.done() for j in jobs) == 3:
                break
            time.sleep(0.05)
        assert (h["active"], h["waiting"]) == (1, 2)
        c.engine.hold.set()
        assert sorted(j.result()[0] for j in jobs) == [200, 200, 200, 429, 429, 429]


def test_timeout_keeps_the_slot_until_the_job_ends(make):
    c = make(TIMEOUT_SECONDS=5)
    object.__setattr__(c.engine.config, "timeout_seconds", 0.3)
    c.engine.hold.clear()
    assert post(c, CLIP)[1]["error"] == "timeout"
    assert c.get("/health").json()["active"] == 1
    assert post(c, CLIP)[1]["error"] == "timeout"  # never got the slot
    c.engine.hold.set()
    time.sleep(0.2)
    assert post(c, CLIP)[0] == 200
    assert c.get("/health").json()["active"] == 0


@pytest.mark.parametrize("env", [
    {"MODEL": "../etc"}, {"MODEL": "huge"}, {"LANGUAGES": "de"}, {"CPU_THREADS": "8"}, {"BEAM_SIZE": "x"}])
def test_bad_settings_stop_the_start(make, env):
    with pytest.raises(SystemExit):
        make(**env)


def test_logs_hold_no_text(make, caplog):
    caplog.set_level("DEBUG")
    post(make(), CLIP)
    assert "transcribed" in caplog.text and "hello" not in caplog.text and TOKEN not in caplog.text
