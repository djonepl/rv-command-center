"""atlas-stt: offline speech recognition for RV Command Center (see README.md).

GET  /health          state and counters, no token needed
POST /v1/transcribe   raw recording in, JSON out, bearer token needed

Recordings are decoded in memory. They are never written to disk, and neither they nor the recognised
text are ever logged.
"""

import asyncio
import gc
import hmac
import io
import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import av
import huggingface_hub
import numpy as np
import uvicorn
from faster_whisper import WhisperModel
from faster_whisper.utils import _MODELS
from faster_whisper.vad import collect_chunks, get_speech_timestamps
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

VERSION = "1.0.1"
RATE = 16000
SUPPORTED_LANGUAGES = ("en", "pl")
MODEL_FILES = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]
UPLOAD_SECONDS = 15  # how long a client may take to send a recording
STUCK_SECONDS = 60  # a job still running this long after its timeout means the process is stuck

log = logging.getLogger("atlas-stt")


# --- Configuration ----------------------------------------------------------------------------------


def _number(name: str, default: float, low: float, high: float, kind=int):
    raw = os.environ.get(name, "").strip()
    try:
        value = kind(raw) if raw else kind(default)
    except ValueError:
        raise SystemExit(f"{name} must be a number, not {raw!r}") from None
    if not low <= value <= high:
        raise SystemExit(f"{name} must be between {low} and {high}")
    return value


@dataclass(frozen=True)
class Config:
    model: str
    revision: str | None
    compute_type: str
    cpu_threads: int
    beam_size: int
    hotwords: str | None
    languages: tuple[str, ...]
    max_audio_seconds: float
    max_upload_bytes: int
    max_waiting: int
    timeout_seconds: float
    models_dir: Path
    token_file: Path
    port: int

    @classmethod
    def from_env(cls) -> "Config":
        def text(name: str, default: str = "") -> str:
            return os.environ.get(name, "").strip() or default

        model = text("ATLAS_STT_MODEL", "small")
        if model not in _MODELS and not re.fullmatch(r"[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*", model):
            raise SystemExit(f"ATLAS_STT_MODEL {model!r} is unknown. Known: {', '.join(_MODELS)}")
        languages = tuple(x for x in re.split(r"[,\s]+", text("ATLAS_STT_LANGUAGES", "en,pl")) if x)
        if not languages or set(languages) - set(SUPPORTED_LANGUAGES):
            raise SystemExit(f"ATLAS_STT_LANGUAGES may only contain {', '.join(SUPPORTED_LANGUAGES)}")
        return cls(
            model=model,
            revision=text("ATLAS_STT_MODEL_REVISION") or None,
            compute_type=text("ATLAS_STT_COMPUTE_TYPE", "int8"),
            cpu_threads=_number("ATLAS_STT_CPU_THREADS", 4, 1, 4),
            beam_size=_number("ATLAS_STT_BEAM_SIZE", 5, 1, 10),
            hotwords=text("ATLAS_STT_HOTWORDS") or None,
            languages=languages,
            max_audio_seconds=_number("ATLAS_STT_MAX_AUDIO_SECONDS", 35, 1, 300, float),
            max_upload_bytes=_number("ATLAS_STT_MAX_UPLOAD_MB", 10, 1, 50) * 1024 * 1024,
            max_waiting=_number("ATLAS_STT_MAX_WAITING", 2, 0, 10),
            timeout_seconds=_number("ATLAS_STT_TIMEOUT_SECONDS", 60, 5, 300, float),
            models_dir=Path(text("ATLAS_STT_MODELS_DIR", "/models")),
            token_file=Path(text("ATLAS_STT_TOKEN_FILE", "/run/secrets/token")),
            port=_number("ATLAS_STT_PORT", 8767, 1024, 65535),
        )


# --- Errors -----------------------------------------------------------------------------------------


class SttError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}


def _timed_out() -> SttError:
    return SttError(504, "timeout", "The transcription took too long.")


# --- Audio ------------------------------------------------------------------------------------------


def sniff(data: bytes) -> str | None:
    """The container format, from the bytes. FFmpeg is only ever given one of these four, so formats that
    can point to other files or addresses (playlists and so on) are never opened."""
    if data[4:8] == b"ftyp":
        return "mp4"
    if data[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    if data[:4] == b"OggS":
        return "ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    return None


def decode(data: bytes, max_seconds: float, deadline: float) -> np.ndarray:
    """16 kHz mono samples. Stops as soon as the audio is longer than allowed."""
    fmt = sniff(data)
    if fmt is None:
        raise SttError(415, "unsupported_format", "Send MP4/M4A, WebM, Ogg or WAV audio.")
    limit, total, parts = int(max_seconds * RATE), 0, []
    try:
        with av.open(io.BytesIO(data), mode="r", format=fmt) as container:
            if not container.streams.audio:
                raise SttError(422, "invalid_audio", "The recording has no audio.")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)

            def frames():
                for frame in container.decode(container.streams.audio[0]):
                    frame.pts = None  # recorders leave gaps in the timestamps; only the samples matter
                    yield from resampler.resample(frame)
                yield from resampler.resample(None)

            for frame in frames():
                samples = frame.to_ndarray().reshape(-1)
                total += samples.size
                if total > limit:
                    raise SttError(413, "too_long", f"The recording is longer than {max_seconds:g} seconds.")
                if time.monotonic() > deadline:
                    raise _timed_out()
                parts.append(samples)
    except (av.error.FFmpegError, ValueError, EOFError):
        raise SttError(422, "invalid_audio", "The recording could not be decoded.") from None
    if not total:
        raise SttError(422, "invalid_audio", "The recording has no audio.")
    return np.concatenate(parts).astype(np.float32) / 32768.0


# --- Recognition ------------------------------------------------------------------------------------


class Whisper(WhisperModel):
    """Two changes to faster-whisper: detection only chooses between our languages, and the encoder, by far
    the slowest step, runs once instead of twice when the language is detected."""

    languages: tuple[str, ...] = SUPPORTED_LANGUAGES
    _memo: tuple | None = None

    def encode(self, features):
        if self._memo is not None and np.array_equal(self._memo[0], features):
            return self._memo[1]
        output = super().encode(features)
        self._memo = (features, output)
        return output

    def detect_language(self, audio=None, features=None, **kwargs):
        # The transcription ignores the last frame. Dropping it here too makes both encoder inputs equal.
        features = features[..., :-1]
        _, _, probabilities = super().detect_language(audio=audio, features=features, **kwargs)
        language, probability = max((p for p in probabilities if p[0] in self.languages), key=lambda p: p[1])
        return language, probability, probabilities

    def forget(self) -> None:
        self._memo = None


class Engine:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.status = "loading"
        self.languages = config.languages
        self.whisper: Whisper | None = None

    def _folder(self) -> Path:
        name = self.config.model + (f"@{self.config.revision}" if self.config.revision else "")
        return self.config.models_dir / re.sub(r"[^\w.@-]", "--", name)

    def _download(self, folder: Path) -> None:
        log.info("downloading model %s (only needed once)", self.config.model)
        huggingface_hub.snapshot_download(
            _MODELS.get(self.config.model, self.config.model), revision=self.config.revision,
            local_dir=folder, allow_patterns=MODEL_FILES)
        if not (folder / "model.bin").is_file():
            raise RuntimeError("not a faster-whisper model")
        (folder / ".complete").touch()

    def load(self) -> None:
        """Runs in the worker thread. After the first download nothing here uses the network."""
        folder, delay = self._folder(), 30
        while not (folder / ".complete").is_file():
            self.status = "downloading"
            try:
                self._download(folder)
            except Exception as e:  # no internet, no space, unknown model: say so and try again
                self.status = "error"
                log.error("model download failed (%s: %s), next try in %d s", type(e).__name__,
                          str(e).splitlines()[0][:300] if str(e) else "", delay)
                time.sleep(delay)
                delay = min(delay * 2, 600)
        self.status = "loading"
        started = time.monotonic()
        try:
            whisper = Whisper(str(folder), device="cpu", compute_type=self.config.compute_type,
                              cpu_threads=self.config.cpu_threads, num_workers=1, local_files_only=True)
            if not whisper.model.is_multilingual:
                self.languages = ("en",)
            whisper.languages = self.languages
            self.whisper = whisper
            self._recognise(np.zeros(RATE, dtype=np.float32), "en", time.monotonic() + 600)  # warm up
        except Exception as e:
            self.status = "error"
            log.error("model could not be loaded (%s: %s)", type(e).__name__, str(e)[:300])
            return
        self.status = "ready"
        log.info("ready: model %s, %s, %d threads, loaded in %.1f s", self.config.model,
                 self.config.compute_type, self.config.cpu_threads, time.monotonic() - started)

    def _recognise(self, audio: np.ndarray, language: str | None, deadline: float) -> tuple[str, str]:
        try:
            if language is None:
                language = self.whisper.detect_language(features=self.whisper.feature_extractor(audio))[0]
            segments, info = self.whisper.transcribe(
                audio, language=language, beam_size=self.config.beam_size, temperature=[0.0, 0.2, 0.4],
                condition_on_previous_text=False, without_timestamps=False,
                hotwords=self.config.hotwords if language == "en" else None)  # they are English words
            texts = []
            for segment in segments:
                if time.monotonic() > deadline:
                    raise _timed_out()
                texts.append(segment.text.strip())
            return " ".join(t for t in texts if t), info.language
        finally:
            self.whisper.forget()

    def transcribe(self, data: bytes, language: str | None, deadline: float) -> dict:
        """Runs in the worker thread."""
        started = time.monotonic()
        try:
            audio = decode(data, self.config.max_audio_seconds, deadline)
        finally:
            gc.collect()  # PyAV's resampler sits in a reference cycle and holds threads until it is collected
        text = ""
        # Whisper invents words in silence, so only the parts with speech reach it.
        speech = get_speech_timestamps(audio)
        if speech:
            chunks, _ = collect_chunks(audio, speech)
            text, language = self._recognise(np.concatenate(chunks), language, deadline)
        return {"text": text, "language": language, "duration_seconds": round(audio.size / RATE, 2),
                "processing_seconds": round(time.monotonic() - started, 2)}


# --- HTTP -------------------------------------------------------------------------------------------


def _memory() -> dict:
    values = {"memory_mb": None, "peak_memory_mb": None}
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            for key, field in (("VmRSS:", "memory_mb"), ("VmHWM:", "peak_memory_mb")):
                if line.startswith(key):
                    values[field] = round(int(line.split()[1]) / 1024)
    except (OSError, ValueError):
        pass
    return values


class Service:
    def __init__(self, config: Config, engine: Engine | None = None) -> None:
        self.config = config
        self.engine = engine or Engine(config)
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.slot = asyncio.Semaphore(1)
        self.admitted = 0
        self.active = 0
        self.requests = 0
        self.processing_total = 0.0
        self.last: dict | None = None

    # GET /health
    async def health(self, _: Request) -> JSONResponse:
        c, e = self.config, self.engine
        return JSONResponse({
            "status": e.status, "version": VERSION, "model": c.model, "compute_type": c.compute_type,
            "cpu_threads": c.cpu_threads, "languages": list(e.languages),
            "max_audio_seconds": c.max_audio_seconds, "max_upload_bytes": c.max_upload_bytes,
            "active": self.active, "waiting": max(0, self.admitted - self.active), "requests": self.requests,
            "last_duration_seconds": self.last and self.last["duration_seconds"],
            "last_processing_seconds": self.last and self.last["processing_seconds"],
            "average_processing_seconds":
                round(self.processing_total / self.requests, 2) if self.requests else None,
            **_memory(),
        }, status_code=200 if e.status == "ready" else 503, headers={"Cache-Control": "no-store"})

    def _authorize(self, request: Request) -> None:
        # Read for each request, so a replaced token works without a restart.
        try:
            token = self.config.token_file.read_bytes().strip()
        except OSError:
            token = b""
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        if len(token) < 16:
            log.error("the token file is missing, unreadable or shorter than 16 characters")
        elif scheme.lower() == "bearer" and hmac.compare_digest(given.strip().encode("latin-1", "replace"), token):
            return
        raise SttError(401, "unauthorized", "A valid bearer token is required.", {"WWW-Authenticate": "Bearer"})

    def _language(self, request: Request) -> str | None:
        language = request.query_params.get("language", "auto").lower()
        if language == "auto":
            return None if len(self.engine.languages) > 1 else self.engine.languages[0]
        if language not in self.engine.languages:
            raise SttError(400, "invalid_language", f"language must be auto, {', '.join(self.engine.languages)}.")
        return language

    async def _body(self, request: Request) -> bytes:
        limit = self.config.max_upload_bytes
        too_large = SttError(413, "too_large", f"The recording is larger than {limit // 1024 // 1024} MB.")
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            raise too_large
        body = bytearray()
        try:
            async with asyncio.timeout(UPLOAD_SECONDS):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > limit:
                        raise too_large
                    body += chunk
        except TimeoutError:
            raise SttError(408, "upload_timeout", "The recording arrived too slowly.") from None
        if not body:
            raise SttError(400, "empty_body", "Send the recording as the request body.")
        return bytes(body)

    async def _run(self, data: bytes, language: str | None) -> dict:
        loop = asyncio.get_running_loop()
        deadline = time.monotonic() + self.config.timeout_seconds
        job = None
        try:
            async with asyncio.timeout(self.config.timeout_seconds):
                await self.slot.acquire()
                self.active = 1
                job = loop.run_in_executor(self.worker, self.engine.transcribe, data, language, deadline)
                job.add_done_callback(self._finished)
                return await asyncio.shield(job)
        except TimeoutError:
            if job is not None:
                # The slot stays taken until the thread really ends. If it never does, Docker restarts us.
                loop.call_later(STUCK_SECONDS, self._exit_if_stuck, job)
            raise _timed_out() from None

    def _finished(self, job: asyncio.Future) -> None:
        self.active = 0
        self.slot.release()
        if not job.cancelled():
            job.exception()  # marks it as seen when the request has already timed out

    @staticmethod
    def _exit_if_stuck(job: asyncio.Future) -> None:
        if not job.done():
            log.critical("a transcription is stuck, restarting")
            os._exit(1)

    # POST /v1/transcribe
    async def transcribe(self, request: Request) -> JSONResponse:
        self._authorize(request)
        if self.engine.status != "ready":
            raise SttError(503, "not_ready", "The speech model is not ready yet.", {"Retry-After": "10"})
        language = self._language(request)
        if self.admitted > self.config.max_waiting:
            raise SttError(429, "busy", "Too many recordings at once.", {"Retry-After": "3"})
        self.admitted += 1
        try:
            result = await self._run(await self._body(request), language)
        finally:
            self.admitted -= 1
        self.requests += 1
        self.processing_total += result["processing_seconds"]
        self.last = result | {"text": None}
        log.info("transcribed %.1f s of audio in %.1f s (%s)", result["duration_seconds"],
                 result["processing_seconds"], result["language"])
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    # --- errors, all as {"error": code, "message": sentence} ---

    async def on_stt_error(self, request: Request, e: SttError) -> JSONResponse:
        # Take in and drop the rest of the upload, within reason, so the client reads the answer, not a broken connection.
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) <= 4 * self.config.max_upload_bytes and e.code != "upload_timeout":
            try:
                async with asyncio.timeout(5):
                    async for _ in request.stream():
                        pass
            except (TimeoutError, RuntimeError, ClientDisconnect):
                pass
        log.info("refused: %s", e.code)
        return JSONResponse({"error": e.code, "message": e.message}, status_code=e.status, headers=e.headers)

    async def on_http_error(self, _: Request, e: HTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "bad_request")
        return JSONResponse({"error": code, "message": e.detail}, status_code=e.status_code, headers=e.headers)

    async def on_disconnect(self, _: Request, __: Exception) -> JSONResponse:
        return JSONResponse({"error": "cancelled", "message": "The client went away."}, status_code=499)

    async def on_crash(self, _: Request, e: Exception) -> JSONResponse:
        log.error("internal error: %s", type(e).__name__)
        return JSONResponse({"error": "internal", "message": "The transcription failed."}, status_code=500)

    def app(self) -> Starlette:
        @asynccontextmanager
        async def lifespan(_):
            self.worker.submit(self.engine.load)
            yield

        return Starlette(
            routes=[Route("/health", self.health, methods=["GET"]),
                    Route("/v1/transcribe", self.transcribe, methods=["POST"])],
            exception_handlers={SttError: self.on_stt_error, HTTPException: self.on_http_error,
                                ClientDisconnect: self.on_disconnect, Exception: self.on_crash},
            lifespan=lifespan)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for noisy in ("httpx", "httpx2", "httpcore", "huggingface_hub", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    config = Config.from_env()
    uvicorn.run(Service(config).app(), host="0.0.0.0", port=config.port, access_log=False,
                log_level="warning", server_header=False, timeout_graceful_shutdown=5)


if __name__ == "__main__":
    main()
