import json
import os
import tempfile
import unittest
from pathlib import Path

from scripts.fs_memory import scan_directory, write_memory


class TestFsMemory(unittest.TestCase):
    def test_scan_counts_excludes_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.md").write_text("hello world\n", encoding="utf-8")
            (root / "sub").mkdir()
            (root / "sub" / "copy_a.txt").write_bytes(b"duplicate-payload-123")
            (root / "sub" / "copy_b.txt").write_bytes(b"duplicate-payload-123")
            (root / "sub" / "unique.py").write_text("print('ok')\n", encoding="utf-8")

            # Excluded directories should not be indexed
            (root / ".git").mkdir()
            (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            (root / "node_modules").mkdir()
            (root / "node_modules" / "pkg.js").write_text("module.exports = {}\n", encoding="utf-8")

            report = scan_directory(root)

            self.assertEqual(report["total_files"], 4)
            expected_bytes = (
                len(b"hello world\n")
                + len(b"duplicate-payload-123") * 2
                + len(b"print('ok')\n")
            )
            self.assertEqual(report["total_bytes"], expected_bytes)
            self.assertEqual(report["extensions"][".txt"], 2)
            self.assertEqual(report["extensions"][".md"], 1)
            self.assertEqual(report["extensions"][".py"], 1)

            dupes = report["duplicates"]
            self.assertEqual(len(dupes), 1)
            self.assertEqual(dupes[0]["size"], len(b"duplicate-payload-123"))
            self.assertEqual(sorted(dupes[0]["paths"]), ["sub/copy_a.txt", "sub/copy_b.txt"])

    def test_skips_symlinks_to_prevent_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "real.txt").write_text("real", encoding="utf-8")
            os.symlink(str(root), str(root / "loop"))

            report = scan_directory(root)
            self.assertEqual(report["total_files"], 1)

    def test_write_memory_creates_markdown_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "doc.md").write_text("# Doc\n", encoding="utf-8")
            (root / "a.bin").write_bytes(b"same")
            (root / "b.bin").write_bytes(b"same")

            report = scan_directory(root)
            md_path, json_path = write_memory(root, report)

            self.assertTrue(md_path.is_file())
            self.assertTrue(json_path.is_file())
            md_text = md_path.read_text(encoding="utf-8")
            self.assertIn("# Filesystem Memory", md_text)
            self.assertIn("a.bin", md_text)
            self.assertIn("b.bin", md_text)

            loaded = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["total_files"], 3)
            self.assertEqual(len(loaded["duplicates"]), 1)


if __name__ == "__main__":
    unittest.main()
