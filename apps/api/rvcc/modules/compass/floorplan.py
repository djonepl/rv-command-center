"""The floorplan image: uploaded by an admin, stored in the database, replaceable at any time.

Only PNG, JPEG and WebP are accepted (checked from the file's own bytes, not its name), up to
8 MB. The size in pixels is read from the header so screens can keep the image's aspect ratio
and place icons by percentage, which stays right when the image is replaced by one of another size.
"""

import struct

MAX_BYTES = 8 * 1024 * 1024


class BadImage(ValueError):
    pass


def inspect(data: bytes) -> tuple[str, int, int]:
    """(content type, width, height) or BadImage."""
    if len(data) > MAX_BYTES:
        raise BadImage("The image is larger than 8 MB.")
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return _ok("image/png", w, h)
    if data[:3] == b"\xff\xd8\xff":
        return _ok("image/jpeg", *_jpeg_size(data))
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _ok("image/webp", *_webp_size(data))
    raise BadImage("Upload a PNG, JPEG or WebP image.")


def _ok(ct: str, w: int, h: int) -> tuple[str, int, int]:
    if not (16 <= w <= 10000 and 16 <= h <= 10000):
        raise BadImage("The image size is not usable.")
    return ct, w, h


def _jpeg_size(data: bytes) -> tuple[int, int]:
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + length
    raise BadImage("Could not read the JPEG size.")


def _webp_size(data: bytes) -> tuple[int, int]:
    chunk = data[12:16]
    if chunk == b"VP8X":
        w = int.from_bytes(data[24:27], "little") + 1
        h = int.from_bytes(data[27:30], "little") + 1
        return w, h
    if chunk == b"VP8 ":
        w, h = struct.unpack("<HH", data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L":
        b = data[21:25]
        w = 1 + (((b[1] & 0x3F) << 8) | b[0])
        h = 1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
        return w, h
    raise BadImage("Could not read the WebP size.")
