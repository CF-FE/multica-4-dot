"""Verify native attachment bytes before accepting cover delivery evidence."""

import re
import struct
import zlib
from hashlib import sha256
from subprocess import SubprocessError
from uuid import UUID


ROLES = ("original", "titled", "masked")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_DEPTHS = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}


def _native_id(value):
    if isinstance(value, str):
        try:
            identifier = UUID(value)
            if identifier.int and str(identifier) == value:
                return value
        except ValueError:
            pass
    raise ValueError("expected a canonical native attachment or comment UUID")


def _png_size(data):
    """Read and validate the PNG envelope without inflating image data."""
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("expected PNG bytes")
    offset = len(PNG_SIGNATURE)
    dimensions = None
    has_image_data = False
    view = memoryview(data)
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", view, offset)
        body_start = offset + 8
        body_end = body_start + length
        next_offset = body_end + 4
        if length >= 2**31 or next_offset > len(data):
            break
        checksum, = struct.unpack_from(">I", view, body_end)
        if zlib.crc32(view[offset + 4:body_end]) != checksum:
            raise ValueError("PNG chunk CRC differs")
        if dimensions is None:
            if kind != b"IHDR" or length != 13:
                raise ValueError("PNG is missing its initial IHDR")
            width, height, depth, color, compression, filtering, interlace = struct.unpack_from(
                ">IIBBBBB", view, body_start
            )
            if (not 0 < width < 2**31 or not 0 < height < 2**31
                    or depth not in PNG_DEPTHS.get(color, ()) or compression != 0
                    or filtering != 0 or interlace not in (0, 1)):
                raise ValueError("invalid PNG IHDR")
            dimensions = (width, height)
        elif kind == b"IHDR":
            raise ValueError("PNG has multiple IHDR chunks")
        elif kind == b"IDAT" and length:
            has_image_data = True
        elif kind == b"IEND" and length == 0 and next_offset == len(data) and has_image_data:
            return dimensions
        offset = next_offset
    raise ValueError("PNG image data or final IEND is incomplete")


def validate_assets(comment, manifest, read_attachment):
    """Check three immutable attachment references, not visual review conclusions."""
    if not isinstance(comment, dict) or not isinstance(comment.get("attachments"), list):
        raise ValueError("expected the original native delivery comment with attachments")
    comment_id = _native_id(comment.get("id"))
    if not isinstance(manifest, dict) or set(manifest) != set(ROLES):
        raise ValueError("expected original, titled and masked cover attachment entries")

    checked = {}
    metadata = {}
    for role in ROLES:
        item = manifest[role]
        if not isinstance(item, dict) or set(item) != {"id", "sha256"}:
            raise ValueError(f"{role} attachment requires its ID and SHA-256")
        identifier = _native_id(item["id"])
        digest = item["sha256"]
        if not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
            raise ValueError(f"{role} attachment requires a hexadecimal SHA-256")
        matches = [row for row in comment["attachments"] if isinstance(row, dict) and row.get("id") == identifier]
        if (identifier in metadata or len(matches) != 1
                or matches[0].get("comment_id", comment_id) != comment_id):
            raise ValueError(f"{role} requires a distinct attachment from the original delivery comment")
        metadata[identifier] = matches[0]
        checked[role] = {"id": identifier, "sha256": digest.lower()}
    if checked["titled"]["sha256"] == checked["masked"]["sha256"]:
        raise ValueError("the titled and masked PNG bytes must differ")

    for role, item in checked.items():
        try:
            data = read_attachment(item["id"])
        except (OSError, SubprocessError, ValueError) as error:
            raise ValueError(f"{role} attachment could not be read") from error
        if not isinstance(data, bytes):
            raise ValueError(f"{role} attachment read did not return original bytes")
        size = metadata[item["id"]].get("size_bytes")
        if size is not None and (type(size) is not int or len(data) != size):
            raise ValueError(f"{role} attachment byte length differs")
        if sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"{role} attachment SHA-256 differs")
        width, height = _png_size(data)
        if role == "original":
            if width != height or width <= 160:
                raise ValueError("original cover must be a square larger than the 160px thumbnail")
        elif (width, height) != (160, 160):
            raise ValueError(f"{role} cover must be an actual 160×160 PNG")
    return checked
