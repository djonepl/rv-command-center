"""Mailgun: sends one email through the HTTP API (the only thing this client does).

A domain sending key is enough and preferred: it can only send, and only for its own domain. Such a key
cannot be checked without sending, so there is no separate "is the key valid" call.
"""

import httpx

from rvcc import __version__

from . import AdapterError

BASE_URLS = {"us": "https://api.mailgun.net", "eu": "https://api.eu.mailgun.net"}


class MailRejected(AdapterError):
    """Mailgun refused the message; trying again without changing something will not help."""


def _message(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        body = None
    text = body.get("message") if isinstance(body, dict) else r.text
    return " ".join(str(text or "").split())[:200]


async def send(*, api_key: str, domain: str, region: str, sender: str, to: list[str], subject: str, html: str,
               text: str, tag: str | None = None, timeout: float = 20, transport=None) -> str:
    """Send, and return Mailgun's message id. Mailgun answering 200 means it queued the email.

    MailRejected: a setting or the message is wrong. Any other AdapterError (no internet, rate limit,
    Mailgun trouble) is worth trying again later.
    """
    data = {"from": sender, "to": to, "subject": subject, "html": html, "text": text, "o:tracking": "no"}
    if tag:
        data["o:tag"] = tag
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport, auth=("api", api_key),
                                     headers={"User-Agent": f"RV-Command-Center/{__version__}"}) as http:
            r = await http.post(f"{BASE_URLS[region]}/v3/{domain}/messages", data=data)
    except httpx.HTTPError as exc:
        raise AdapterError(f"Mailgun not reachable ({exc.__class__.__name__}). It needs the internet connection.") from exc
    if r.status_code == 200:
        try:
            return str(r.json().get("id") or "")
        except (ValueError, AttributeError):
            return ""  # accepted; only the id is unreadable
    why = _message(r)
    if r.status_code == 401:
        raise MailRejected("Mailgun did not accept the API key (HTTP 401). Check the key, the domain it belongs to and the region.")
    if r.status_code == 404:
        raise MailRejected(f"Mailgun does not know the domain {domain} in this region (HTTP 404). Check the domain and the region.")
    if r.status_code in (408, 420, 429) or r.status_code >= 500:
        raise AdapterError(f"Mailgun is busy or over its limit (HTTP {r.status_code}). {why}".strip())
    raise MailRejected(f"Mailgun refused the email (HTTP {r.status_code}). {why}".strip())
