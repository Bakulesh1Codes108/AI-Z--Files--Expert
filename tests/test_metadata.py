import sqlite3
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from aifm.metadata import detect_encryption, enrich_files
from aifm.scanner import scan_directory


def _make_1x1_png() -> bytes:
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)
    raw = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


class TestMetadata(unittest.TestCase):
    def test_extracts_markdown_heading_png_and_zip_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.md").write_text("# Shrimp Feeding Plan\nFeed once daily.\n", encoding="utf-8")
            (root / "dot.png").write_bytes(_make_1x1_png())
            with zipfile.ZipFile(str(root / "backup.zip"), "w") as zf:
                zf.writestr("a.txt", "hello")
                zf.writestr("b.txt", "world")

            scan = scan_directory(root)
            enriched = {
                item["path"]: item
                for item in enrich_files(scan["files"], root, {}, use_vlm=False)
            }
            self.assertIn("Shrimp Feeding Plan", enriched["notes.md"]["description"])
            self.assertIn("1x1", enriched["dot.png"]["description"])
            self.assertIn("2 entries", enriched["backup.zip"]["description"])
            self.assertFalse(enriched["backup.zip"]["encrypted"])

    def test_extracts_docx_csv_and_sqlite_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(str(root / "report.docx"), "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    "<w:body><w:p><w:r><w:t>Annual Aquarium Budget</w:t></w:r></w:p></w:body></w:document>",
                )
            (root / "expenses.csv").write_text("date,item,cost\n2026-01-01,filter,45\n2026-01-02,shrimp,20\n", encoding="utf-8")
            conn = sqlite3.connect(str(root / "catalog.sqlite"))
            conn.execute("CREATE TABLE species (id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute("CREATE TABLE tanks (id INTEGER PRIMARY KEY, liters INTEGER)")
            conn.commit()
            conn.close()

            scan = scan_directory(root)
            enriched = {
                item["path"]: item
                for item in enrich_files(scan["files"], root, {}, use_vlm=False)
            }
            self.assertIn("Annual Aquarium Budget", enriched["report.docx"]["description"])
            self.assertIn("3 cols", enriched["expenses.csv"]["description"])
            self.assertIn("species", enriched["catalog.sqlite"]["description"])
            self.assertIn("tanks", enriched["catalog.sqlite"]["description"])

    def test_detects_encrypted_zip_and_pdf_with_user_guidance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Craft a minimal ZIP central/local header with bit 0 (encrypted) set
            zpath = root / "locked.zip"
            with zipfile.ZipFile(str(zpath), "w") as zf:
                zf.writestr("secret.txt", "data")
            raw = bytearray(zpath.read_bytes())
            # Local file header general purpose bit flag is at offset 6..8, central dir at PK\x01\x02+8
            raw[6] |= 0x01
            cd_idx = raw.find(b"PK\x01\x02")
            if cd_idx != -1:
                raw[cd_idx + 8] |= 0x01
            zpath.write_bytes(bytes(raw))

            pdf_path = root / "tax_locked.pdf"
            pdf_path.write_bytes(b"%PDF-1.7\n1 0 obj\n<< /Filter /Standard /V 2 >>\nendobj\ntrailer\n<< /Encrypt 1 0 R >>\n%%EOF\n")

            enc_zip, notice_zip = detect_encryption(zpath, ".zip")
            enc_pdf, notice_pdf = detect_encryption(pdf_path, ".pdf")
            self.assertTrue(enc_zip)
            self.assertTrue(enc_pdf)
            self.assertIn("Password-protected", notice_zip)
            self.assertIn("Password-protected", notice_pdf)

            scan = scan_directory(root)
            enriched = {
                item["path"]: item
                for item in enrich_files(scan["files"], root, {}, use_vlm=False)
            }
            self.assertTrue(enriched["locked.zip"]["encrypted"])
            self.assertTrue(enriched["tax_locked.pdf"]["encrypted"])
            self.assertIn("aifm note", enriched["tax_locked.pdf"]["encryption_notice"])

    def test_user_notes_override_and_topic_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "IMG_1234.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            (root / "family_picnic.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            (root / "cherry_shrimp_tank.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            (root / "blob.xyz").write_bytes(b"\x01\x02\x03\x04\x00\xff")

            scan = scan_directory(root)
            by_path = {f["path"]: f for f in scan["files"]}
            user_notes = {
                by_path["IMG_1234.jpg"]["id"]: {
                    "description": "Grandma birthday cake photo",
                    "topic": "Family",
                    "tags": ["family", "birthday"],
                }
            }
            enriched = {
                item["path"]: item
                for item in enrich_files(scan["files"], root, {}, user_notes=user_notes, use_vlm=False)
            }
            self.assertEqual(enriched["IMG_1234.jpg"]["source"], "user")
            self.assertEqual(enriched["IMG_1234.jpg"]["topic"], "Family")
            self.assertEqual(enriched["family_picnic.jpg"]["topic"], "Family")
            self.assertEqual(enriched["cherry_shrimp_tank.jpg"]["topic"], "Aquarium-Shrimp")
            self.assertFalse(enriched["cherry_shrimp_tank.jpg"]["needs_lookup"])
            self.assertTrue(enriched["blob.xyz"]["needs_lookup"])

            # Without user note, generic IMG_1234.jpg sets needs_ai_review=True and needs_lookup=False
            enriched_no_note = {
                item["path"]: item
                for item in enrich_files(scan["files"], root, {}, user_notes={}, use_vlm=False)
            }
            self.assertTrue(enriched_no_note["IMG_1234.jpg"]["needs_ai_review"])
            self.assertFalse(enriched_no_note["IMG_1234.jpg"]["needs_lookup"])

    def test_mdls_camera_make_apple_does_not_misclassify_generic_photo_as_code(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "IMG_1234.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            scan = scan_directory(root)
            with mock.patch("aifm.metadata._mdls_metadata", return_value=([], "Apple")):
                enriched = enrich_files(scan["files"], root, {}, user_notes={}, use_vlm=False)
            self.assertEqual(enriched[0]["topic"], "Photos-Unsorted")
            self.assertTrue(enriched[0]["needs_ai_review"])
            self.assertEqual(enriched[0]["camera_make"], "Apple")


if __name__ == "__main__":
    unittest.main()
