import tempfile
import unittest
from pathlib import Path

from aifm.activity_log import append_log, clear_logs, format_logs_for_ai, read_logs


class TestActivityLog(unittest.TestCase):
    def test_appends_caps_redacts_nsfw_and_formats_for_ai(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            append_log(aifm_dir, "INFO", "scan", "Started workspace scan", file_path="notes.md")
            append_log(aifm_dir, "WARN", "vault", "Moved sensitive item", file_path="nsfw_secret.jpg", is_nsfw=True)
            append_log(aifm_dir, "ERROR", "video", "ffmpeg missing", file_path="clip.mp4", fix_hint="Install ffmpeg")

            rows = read_logs(aifm_dir, limit=10)
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]["level"], "ERROR")
            vault_row = next(r for r in rows if r["stage"] == "vault")
            self.assertEqual(vault_row["file_path"], "[REDACTED-NSFW]")
            self.assertNotIn("nsfw_secret.jpg", str(rows))

            digest = format_logs_for_ai(aifm_dir)
            self.assertIn("ffmpeg missing", digest)
            self.assertNotIn("nsfw_secret.jpg", digest)

            clear_logs(aifm_dir)
            self.assertEqual(read_logs(aifm_dir), [])


if __name__ == "__main__":
    unittest.main()
