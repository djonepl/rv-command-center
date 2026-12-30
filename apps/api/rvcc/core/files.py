"""Uploaded documents shared by modules: scale tickets, invoices, manuals. A PDF or a picture, sent as the raw request body.

The type is read from the file's own bytes, never from its name, and files are only ever served back as that type.
"""

import re
from urllib.parse import quote

from fastapi import HTTPException, Request, Response

from rvcc.core import images

MAX_BYTES = 12 * 1024 * 1024
_EXT = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def _bad(message: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": "bad_file", "message": message})


async def read(request: Request, *, pdf: bool = True) -> tuple[bytes, str]:
    """(data, content type) of an upload, or an error that says what to do."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise _bad("The file is larger than 12 MB.", 413)
    if not data:
        raise _bad("The file is empty.")
    if pdf and data[:5] == b"%PDF-":
        return bytes(data), "application/pdf"
    try:
        return bytes(data), images.inspect(bytes(data))[0]
    except images.BadImage as exc:
        raise _bad(str(exc) if len(data) > images.MAX_BYTES or not pdf else "Upload a PDF, or a PNG, JPEG or WebP picture.") from exc


def clean_name(name: str, content_type: str, default: str) -> str:
    """A file name without folders or control characters, ending as its real type does."""
    stem = re.sub(r"[\x00-\x1f\x7f\"<>|:*?]+", " ", re.split(r"[\\/]", name)[-1])
    stem = re.sub(r"\.(pdf|jpe?g|png|webp|heic|heif)$", "", stem.strip(), flags=re.I).strip(" .")[:140]
    return f"{stem or default}.{_EXT[content_type]}"


def serve(data: bytes, content_type: str, name: str) -> Response:
    return Response(data, media_type=content_type, headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(name)}", "Cache-Control": "private, max-age=86400",
        "X-Content-Type-Options": "nosniff"})
