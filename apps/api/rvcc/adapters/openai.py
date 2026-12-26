"""OpenAI Responses API: one structured text request, and a free check of the key and model.

Nothing else is used: no tools, no files, no stored conversations (store: false). The key is only sent to
api.openai.com and never appears in an error or a log line.
"""

import json
from dataclasses import dataclass

import httpx

from rvcc import __version__

from . import AdapterError

BASE_URL = "https://api.openai.com/v1"
MAX_BODY_BYTES = 200_000


class OpenAIError(AdapterError):
    """charged: whether the request may have cost money. None = unknown, so it has to be counted."""

    def __init__(self, message: str, *, charged: bool | None = False, usage: "Usage | None" = None) -> None:
        super().__init__(message)
        self.charged = charged
        self.usage = usage


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int  # includes reasoning
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class Answer:
    data: dict
    usage: Usage


def _client(api_key: str, timeout: float, transport) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=BASE_URL, timeout=httpx.Timeout(timeout, connect=10), transport=transport,
                             follow_redirects=False, headers={"Authorization": f"Bearer {api_key}",
                                                              "User-Agent": f"RV-Command-Center/{__version__}"})


def _refused(status: int) -> str:
    return {401: "OpenAI did not accept the API key.", 403: "This API key may not use that model or project.",
            404: "OpenAI does not know this model, or the key may not use it.",
            429: "OpenAI's rate limit or the credit of the OpenAI account is used up."}.get(
        status, f"OpenAI refused the request (HTTP {status}).")


def _tokens(v: object) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 100_000_000 else None


def _usage(body: dict) -> Usage | None:
    u = body.get("usage")
    if not isinstance(u, dict):
        return None
    i, o = _tokens(u.get("input_tokens")), _tokens(u.get("output_tokens"))
    if i is None or o is None:
        return None
    details = u.get("input_tokens_details")
    return Usage(i, o, (_tokens(details.get("cache_write_tokens")) if isinstance(details, dict) else 0) or 0)


async def generate(*, api_key: str, model: str, instructions: str, prompt: str, schema: dict, schema_name: str,
                   max_output_tokens: int, timeout: float = 120, transport=None) -> Answer:
    """One request, never retried here (a retry could cost twice). Raises OpenAIError."""
    payload = request_body(model=model, instructions=instructions, prompt=prompt, schema=schema, schema_name=schema_name,
                           max_output_tokens=max_output_tokens)
    try:
        async with _client(api_key, timeout, transport) as http:
            r = await http.post("/responses", json=payload)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise OpenAIError("OpenAI could not be reached. Generating needs the internet.") from exc
    except httpx.HTTPError as exc:
        raise OpenAIError("The connection to OpenAI broke off before the answer arrived.", charged=None) from exc
    if 300 <= r.status_code < 500:
        raise OpenAIError(_refused(r.status_code))
    if r.status_code != 200:
        raise OpenAIError(f"OpenAI had a problem (HTTP {r.status_code}).", charged=None)
    try:
        body = json.loads(r.content) if len(r.content) <= MAX_BODY_BYTES else None
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise OpenAIError("OpenAI sent an unreadable answer.", charged=None)
    usage = _usage(body)
    bad = {"charged": True if usage else None, "usage": usage}
    if body.get("status") == "incomplete":
        raise OpenAIError("OpenAI stopped before the answer was complete.", **bad)
    texts, refused = [], False
    for item in body.get("output") if isinstance(body.get("output"), list) else []:
        if not isinstance(item, dict) or item.get("type") != "message" or not isinstance(item.get("content"), list):
            continue
        for part in item["content"]:
            if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
            elif isinstance(part, dict) and part.get("type") == "refusal":
                refused = True
    if refused:
        raise OpenAIError("OpenAI declined to write these texts.", **bad)
    try:
        data = json.loads("".join(texts))
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise OpenAIError("OpenAI's answer did not have the expected form.", **bad)
    if usage is None:
        raise OpenAIError("OpenAI did not say what the request cost.", charged=None)
    return Answer(data, usage)


def request_body(*, model: str, instructions: str, prompt: str, schema: dict, schema_name: str, max_output_tokens: int) -> dict:
    return {
        "model": model, "store": False, "max_output_tokens": max_output_tokens, "reasoning": {"effort": "low"},
        "input": [{"role": "system", "content": instructions}, {"role": "user", "content": prompt}],
        "text": {"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}},
    }


async def check(*, api_key: str, model: str, transport=None) -> None:
    """Ask for the model's description: proves the key and the model without generating (and paying for) anything."""
    try:
        async with _client(api_key, 15, transport) as http:
            r = await http.get(f"/models/{model}")
    except httpx.HTTPError as exc:
        raise OpenAIError("OpenAI could not be reached. Generating needs the internet.") from exc
    if r.status_code != 200:
        raise OpenAIError(_refused(r.status_code) if r.status_code < 500 else f"OpenAI had a problem (HTTP {r.status_code}).")
