import os
import tempfile
import unittest
from pathlib import Path

from aifm.scanner import detect_magic_category, scan_directory


class TestScanner(unittest.TestCase):
    def test_scan_distinguishes_hard_links_from_true_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orig = root / "orig.txt"
            orig.write_bytes(b"shared-content-xyz")
            linked = root / "hardlink.txt"
            os.link(str(orig), str(linked))

            copy_a = root / "copy_a.txt"
            copy_a.write_bytes(b"duplicate-bytes-123")
            copy_b = root / "copy_b.txt"
            copy_b.write_bytes(b"duplicate-bytes-123")

            report = scan_directory(root)

            self.assertEqual(report["total_files"], 4)
            self.assertEqual(len(report["hard_links"]), 1)
            self.assertEqual(
                sorted(report["hard_links"][0]["paths"]),
                ["hardlink.txt", "orig.txt"],
            )
            self.assertEqual(len(report["duplicates"]), 1)
            self.assertEqual(
                sorted(report["duplicates"][0]["paths"]),
                ["copy_a.txt", "copy_b.txt"],
            )

    def test_magic_bytes_override_missing_or_wrong_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_bin = root / "mystery.bin"
            fake_bin.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            pdf_noext = root / "statement"
            pdf_noext.write_bytes(b"%PDF-1.7\n1 0 obj\n")
            zip_dat = root / "bundle.dat"
            zip_dat.write_bytes(b"PK\x03\x04\x14\x00\x00\x00")

            self.assertEqual(detect_magic_category(fake_bin), ("images", "png_magic"))
            self.assertEqual(detect_magic_category(pdf_noext), ("docs", "pdf_magic"))
            self.assertEqual(detect_magic_category(zip_dat), ("archives", "zip_magic"))

    def test_heic_ftyp_stays_images_not_audio_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            heic = Path(tmp) / "IMG_9999.heic"
            heic.write_bytes(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic")
            self.assertEqual(detect_magic_category(heic), ("images", "heic_magic"))

    def test_skips_symlinks_and_excluded_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "keep.py").write_text("x = 1\n", encoding="utf-8")
            os.symlink(str(root), str(root / "loop"))
            os.symlink(str(root / "keep.py"), str(root / "keep_link.py"))
            (root / ".git").mkdir()
            (root / ".git" / "config").write_text("[core]\n", encoding="utf-8")
            (root / ".aifm").mkdir()
            (root / ".aifm" / "MEMORY.md").write_text("# mem\n", encoding="utf-8")

            report = scan_directory(root)
            self.assertEqual(report["total_files"], 1)
            self.assertEqual(report["files"][0]["path"], "keep.py")


if __name__ == "__main__":
    unittest.main()
