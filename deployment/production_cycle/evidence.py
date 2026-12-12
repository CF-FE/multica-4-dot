"""Read-only validation of original Multica comments and attachment bytes."""

from datetime import datetime
from hashlib import sha256
from uuid import UUID


def require(condition, message):
    if not condition:
        raise ValueError(message)


def instant(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() is not None, "missing offset")
    return parsed


def native_id(value):
    try:
        identifier = UUID(value)
    except (AttributeError, TypeError, ValueError):
        raise ValueError("expected an original native UUID") from None
    require(identifier.int and str(identifier) == value, "expected canonical native UUID")
    return value


def original_comment(thread, identifier, author=None):
    """Use the caller's trusted scope and optional nominated agent."""
    row = thread.comments.get(native_id(identifier))
    require(
        row
        and not row.get("deleted_at")
        and row.get("revision") == 1
        and instant(row.get("updated_at") or row["created_at"]) == instant(row["created_at"])
        and row.get("type") == "comment"
        and row.get("issue_id") == thread.site.task_id
        and thread.in_scope(row)
        and (
            author is None
            or (
                row.get("author_type") == "agent"
                and row.get("author_id") == author
                and native_id(row.get("source_task_id"))
            )
        ),
        "invalid original same-thread comment or author",
    )
    return row


def attachment_metadata(thread, row, identifier, media_type):
    """Bind a single attachment to its exact comment, uploader and known type."""
    matches = [a for a in row.get("attachments") or [] if a.get("id") == native_id(identifier)]
    require(len(matches) == 1, "attachment is missing or ambiguous")
    match = matches[0]
    require(
        (
            match.get("content_type"), match.get("comment_id"), match.get("issue_id"),
            match.get("workspace_id"), match.get("uploader_type"), match.get("uploader_id"),
        ) == (
            media_type, row["id"], thread.site.task_id, thread.site.workspace_id,
            row["author_type"], row["author_id"],
        )
        and type(match.get("size_bytes")) is int
        and match["size_bytes"] > 0
        and instant(match["created_at"]) <= instant(row["created_at"]),
        "attachment does not match its original native comment or uploader",
    )
    return match


def verify_digest(data, expected, *, message="original attachment SHA-256 differs"):
    require(sha256(data).hexdigest() == expected, message)


def bytes_for(meta, read, max_size, *, expected_sha256=None):
    """Read metadata already validated by the caller, then check length and digest."""
    require(meta["size_bytes"] <= max_size, "original attachment exceeds validation limit")
    data = read(meta["id"])
    require(isinstance(data, bytes) and len(data) == meta["size_bytes"],
            "original attachment byte length differs")
    if expected_sha256 is not None:
        verify_digest(data, expected_sha256)
    return data
