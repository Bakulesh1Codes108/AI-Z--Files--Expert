import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from aifm.cli import main


def _run_cli(*args: str) -> tuple:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main(list(args))
    return code, buf.getvalue()


class TestCliEndToEnd(unittest.TestCase):
    def test_full_dump_scan_status_plan_note_goal_apply_and_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "family_picnic.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            (root / "shrimp_tank.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            (root / "notes.md").write_text("# Shrimp Care\n", encoding="utf-8")
            (root / "dup_a.txt").write_bytes(b"same-txt")
            (root / "dup_b.txt").write_bytes(b"same-txt")
            (root / "nsfw_secret.txt").write_text("private", encoding="utf-8")

            code, out = _run_cli("scan", str(root), "--no-vlm")
            self.assertEqual(code, 0)
            self.assertIn("Public files:", out)
            self.assertNotIn("nsfw_secret.txt", out)

            code, status_out = _run_cli("status", str(root))
            self.assertEqual(code, 0)
            self.assertNotIn("nsfw_secret.txt", status_out)
            self.assertIn("Vaulted (locked): 1", status_out)

            code, vault_out = _run_cli("status", str(root), "--show-vault")
            self.assertEqual(code, 0)
            self.assertIn("nsfw_secret.txt", vault_out)

            code, plan_out = _run_cli("plan", str(root))
            self.assertEqual(code, 0)
            self.assertIn("Family", plan_out)
            self.assertIn("Aquarium-Shrimp", plan_out)

            # Note add & delete with confirmation
            plan_data = json.loads((root / ".aifm" / "plan.json").read_text(encoding="utf-8"))
            shrimp_act = next(a for a in plan_data["actions"] if a["source"] == "shrimp_tank.jpg")
            fid = shrimp_act["file_id"]
            code, _ = _run_cli("note", str(root), "add", fid, "--desc", "Red cherry shrimp tank", "--topic", "Aquarium-Shrimp")
            self.assertEqual(code, 0)

            code, bp_out = _run_cli("goal", str(root), "documentary")
            self.assertEqual(code, 0)
            self.assertTrue((root / ".aifm" / "BLUEPRINT.md").is_file())
            bp_text = (root / ".aifm" / "BLUEPRINT.md").read_text(encoding="utf-8")
            self.assertNotIn("nsfw_secret.txt", bp_text)
            self.assertIn("shrimp_tank.jpg", bp_text)

            code, _ = _run_cli("apply", str(root), "--approve-all")
            self.assertEqual(code, 0)
            self.assertFalse((root / "shrimp_tank.jpg").exists())
            self.assertTrue((root / ".aifm" / "vault-nsfw" / "nsfw_secret.txt").is_file())

            code, _ = _run_cli("undo", str(root))
            self.assertEqual(code, 0)
            self.assertTrue((root / "shrimp_tank.jpg").is_file())
            self.assertTrue((root / "nsfw_secret.txt").is_file())


if __name__ == "__main__":
    unittest.main()
