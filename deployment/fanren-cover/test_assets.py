import struct
import unittest
import zlib
from copy import deepcopy
from hashlib import sha256
from uuid import UUID

from assets import validate_assets


def uid(number):
    return str(UUID(int=number))


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def image(width, height, shade):
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    pixels = (b"\0" + bytes([shade]) * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


class CoverAssetsTest(unittest.TestCase):
    def setUp(self):
        self.comment = {"id": uid(10), "attachments": []}
        self.manifest = {}
        self.payloads = {}
        self.reads = []
        self.add("original", uid(1), image(1254, 1254, 30))
        self.add("titled", uid(2), image(160, 160, 40))
        self.add("masked", uid(3), image(160, 160, 50))

    def add(self, field, identifier, data):
        self.payloads[identifier] = data
        self.manifest[field] = {"id": identifier, "sha256": sha256(data).hexdigest()}
        self.comment["attachments"].append({"id": identifier, "comment_id": self.comment["id"], "size_bytes": len(data)})

    def read(self, identifier):
        self.reads.append(identifier)
        return self.payloads[identifier]

    def replace(self, field, data):
        identifier = self.manifest[field]["id"]
        self.payloads[identifier] = data
        self.manifest[field]["sha256"] = sha256(data).hexdigest()
        row = next(row for row in self.comment["attachments"] if row["id"] == identifier)
        row["size_bytes"] = len(data)

    def validate(self):
        return validate_assets(self.comment, self.manifest, self.read)

    def test_validates_distinct_png_files_from_the_original_comment(self):
        self.comment["attachments"].append({"id": uid(4), "filename": "layers.zip"})
        result = self.validate()
        self.assertEqual(result, self.manifest)
        self.assertEqual(self.reads, [uid(1), uid(2), uid(3)])

    def test_foreign_or_reused_attachment_is_never_downloaded(self):
        for alien in (uid(900), uid(2)):
            with self.subTest(alien=alien):
                original = deepcopy(self.manifest)
                self.manifest["masked"]["id"] = alien
                with self.assertRaises(ValueError):
                    self.validate()
                self.assertEqual(self.reads, [])
                self.manifest = original
        self.comment["attachments"][2]["comment_id"] = uid(99)
        with self.assertRaises(ValueError):
            self.validate()
        self.assertEqual(self.reads, [])

    def test_dimension_mismatch_both_for_thumbnails_and_original(self):
        self.replace("masked", image(160, 159, 30))
        with self.assertRaisesRegex(ValueError, "160"):
            self.validate()
        self.replace("masked", image(160, 160, 50))
        self.replace("original", image(1254, 1253, 30))
        with self.assertRaisesRegex(ValueError, "square"):
            self.validate()

    def test_hash_size_and_file_format_are_independently_validated(self):
        current = self.manifest["titled"]["sha256"]
        self.manifest["titled"]["sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.validate()
        self.manifest["titled"]["sha256"] = current
        self.comment["attachments"][1]["size_bytes"] += 1
        with self.assertRaisesRegex(ValueError, "length"):
            self.validate()
        for invalid in (b"PK\x03\x04", image(160, 160, 50)[:33], image(160, 160, 50) + b"junk"):
            with self.subTest(invalid=invalid[:8]):
                self.replace("titled", invalid)
                with self.assertRaisesRegex(ValueError, "PNG"):
                    self.validate()

    def test_titled_and_masked_must_be_different_images(self):
        self.replace("masked", self.payloads[uid(2)])
        with self.assertRaisesRegex(ValueError, "differ"):
            self.validate()

    def test_image_read_failure_is_a_validation_failure(self):
        def unavailable(identifier):
            raise OSError("detail should remain in original exception")

        with self.assertRaisesRegex(ValueError, "attachment could not be read"):
            validate_assets(self.comment, self.manifest, unavailable)


if __name__ == "__main__":
    unittest.main()
