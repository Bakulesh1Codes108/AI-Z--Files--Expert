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

    def test_context_learn_and_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "coral_shot_01.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            (root / "nsfw_secret.txt").write_text("private", encoding="utf-8")

            code, out = _run_cli("scan", str(root), "--no-vlm")
            self.assertEqual(code, 0)
            self.assertIn("AI Context:", out)

            code, ctx_out = _run_cli("context", str(root), "--budget", "900", "--query", "coral")
            self.assertEqual(code, 0)
            self.assertIn("Token savings:", ctx_out)
            self.assertNotIn("nsfw_secret.txt", ctx_out)
            self.assertTrue((root / ".aifm" / "AI_CONTEXT.md").is_file())

            inv = json.loads((root / ".aifm" / "public_inventory.json").read_text(encoding="utf-8"))
            fid = inv["files"][0]["id"]
            code, learn_out = _run_cli("learn", str(root), "correct", fid, "--topic", "Marine-Reef", "--note", "Always classify coral shots as Marine-Reef")
            self.assertEqual(code, 0)
            self.assertIn("Marine-Reef", learn_out)

            code, list_out = _run_cli("learn", str(root), "list")
            self.assertEqual(code, 0)
            self.assertIn("Marine-Reef", list_out)

            # New matching file automatically uses learned rule on next scan
            (root / "coral_shot_02.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            code, _ = _run_cli("scan", str(root), "--no-vlm")
            self.assertEqual(code, 0)
            inv2 = json.loads((root / ".aifm" / "public_inventory.json").read_text(encoding="utf-8"))
            shot2 = next(f for f in inv2["files"] if f["path"] == "coral_shot_02.jpg")
            self.assertEqual(shot2["topic"], "Marine-Reef")

            # Chat translates noisy command, dry-runs cleanly, then executes on --confirm
            code, chat_dry = _run_cli("chat", str(root), "kepp coral in fldr Reef_Pack and creat reef_notes.md")
            self.assertEqual(code, 0)
            self.assertIn("Dry-run only", chat_dry)
            self.assertFalse((root / "Reef_Pack").exists())

            code, chat_run = _run_cli("chat", str(root), "kepp coral in fldr Reef_Pack and creat reef_notes.md", "--confirm")
            self.assertEqual(code, 0)
            self.assertTrue((root / "Reef_Pack" / "reef_notes.md").is_file())
            self.assertTrue((root / "Reef_Pack" / "coral_shot_01.jpg").is_file())

        # --version exits cleanly with SystemExit(0) printing version string
        buf = io.StringIO()
        with redirect_stdout(buf):
            with self.assertRaises(SystemExit) as cm:
                main(["--version"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("aifm ", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
