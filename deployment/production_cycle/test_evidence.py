import hashlib
from types import SimpleNamespace
import unittest
from uuid import UUID
from unittest.mock import Mock

import evidence


def uid(number):
    return str(UUID(int=number))


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.payload = b"RIFFsample"
        uploaded_at = "2026-12-12T02:45:00+00:00"
        self.row = dict(id=uid(1), issue_id=uid(2), author_type="agent", author_id=uid(3),
                        type="comment", revision=1, source_task_id=uid(4), created_at=uploaded_at)
        self.attachment = dict(id=uid(5), comment_id=uid(1), issue_id=uid(2), uploader_id=uid(3),
                               uploader_type="agent", workspace_id=uid(6), content_type="audio/wav",
                               size_bytes=len(self.payload), created_at=uploaded_at)
        self.row["attachments"] = [self.attachment]
        self.thread = SimpleNamespace(comments={uid(1): self.row},
                                      site=SimpleNamespace(task_id=uid(2), workspace_id=uid(6)),
                                      in_scope=lambda row: row is self.row)

    def test_original_audio_attachment_and_checksum(self):
        row = evidence.original_comment(self.thread, uid(1), uid(3))
        self.assertIs(row, self.row)
        meta = evidence.attachment_metadata(self.thread, row, uid(5), "audio/wav")
        digest = hashlib.sha256(self.payload).hexdigest()
        read = Mock(return_value=self.payload)
        self.assertEqual(evidence.bytes_for(meta, read, 64, expected_sha256=digest), self.payload)
        read.assert_called_once_with(uid(5))
        for payload, message in ((b"too short", "byte length"), (b"FWAVsample", "SHA-256")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                evidence.bytes_for(meta, Mock(return_value=payload), 64, expected_sha256=digest)
        blocked = Mock()
        with self.assertRaisesRegex(ValueError, "validation limit"):
            evidence.bytes_for(meta, blocked, 1, expected_sha256=digest)
        blocked.assert_not_called()

    def test_reject_multiple_and_foreign_attachment(self):
        self.row["attachments"].append(self.attachment.copy())
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            evidence.attachment_metadata(self.thread, self.row, uid(5), "audio/wav")
        self.row["attachments"].pop()
        bad_fields = dict(comment_id=uid(9), issue_id=uid(9), workspace_id=uid(9), uploader_id=uid(9),
                          uploader_type="member", content_type="image/png", size_bytes=True,
                          created_at="2026-12-12T02:45:01+00:00")
        for name, bad in bad_fields.items():
            with self.subTest(field=name):
                good = self.attachment[name]
                self.attachment[name] = bad
                with self.assertRaisesRegex(ValueError, "comment or uploader"):
                    evidence.attachment_metadata(self.thread, self.row, uid(5), "audio/wav")
                self.attachment[name] = good

    def test_comment_must_be_original_and_in_scope(self):
        for name, bad in (("revision", 2), ("updated_at", "2026-12-12T03:01:00Z"),
                          ("issue_id", uid(9)), ("author_id", uid(9))):
            with self.subTest(field=name):
                row = dict(self.row, **{name: bad})
                thread = SimpleNamespace(site=self.thread.site, comments={uid(1): row},
                                         in_scope=lambda current: True)
                with self.assertRaisesRegex(ValueError, "same-thread comment or author"):
                    evidence.original_comment(thread, uid(1), uid(3))
        self.thread.in_scope = lambda row: False
        with self.assertRaisesRegex(ValueError, "same-thread comment or author"):
            evidence.original_comment(self.thread, uid(1), uid(3))
