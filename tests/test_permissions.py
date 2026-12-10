import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from aifm.permissions import (
    apply_plan,
    build_plan,
    load_policy,
    manage_lookup,
    manage_user_note,
    run_ai_cli,
    save_policy,
    undo_last_apply,
    vault_restore,
)


class TestPermissions(unittest.TestCase):
    def test_never_touch_globs_override_all_proposed_moves(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            policy = load_policy(aifm_dir)
            policy["never_touch_globs"] = ["pinned/*"]
            save_policy(aifm_dir, policy)

            public = [
                {"id": "f_1", "path": "pinned/keep.txt", "category": "docs", "topic": "Documents", "nsfw": False},
                {"id": "f_2", "path": "shrimp.jpg", "category": "images", "topic": "Aquarium-Shrimp", "nsfw": False},
            ]
            vaulted = [
                {"id": "f_3", "path": "pinned/nsfw_keep.txt", "category": "docs", "topic": "Private", "nsfw": True},
            ]
            plan = build_plan(public, vaulted, duplicates=[], policy=policy, aifm_dir=aifm_dir)
            sources = [a["source"] for a in plan["actions"]]
            self.assertEqual(sources, ["shrimp.jpg"])

    def test_default_plan_is_lossless_and_dedupe_adds_trash_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            policy = load_policy(aifm_dir)
            public = [
                {"id": "f_1", "path": "a.txt", "category": "docs", "topic": "Documents", "nsfw": False},
                {"id": "f_2", "path": "copy_a.txt", "category": "docs", "topic": "Documents", "nsfw": False},
            ]
            dupes = [{"sha256": "abc123", "size": 10, "paths": ["a.txt", "copy_a.txt"]}]

            lossless = build_plan(public, [], duplicates=dupes, policy=policy, aifm_dir=aifm_dir, dedupe=False)
            self.assertFalse(any(a["action"] == "trash" for a in lossless["actions"]))

            with_dedupe = build_plan(public, [], duplicates=dupes, policy=policy, aifm_dir=aifm_dir, dedupe=True)
            trash_actions = [a for a in with_dedupe["actions"] if a["action"] == "trash"]
            self.assertEqual(len(trash_actions), 1)
            self.assertEqual(trash_actions[0]["source"], "copy_a.txt")

    def test_apply_handles_collisions_safely_and_undo_restores_all_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            (root / "shrimp.jpg").write_bytes(b"new-shrimp")
            dest_dir = root / "Organized" / "images" / "Aquarium-Shrimp"
            dest_dir.mkdir(parents=True)
            (dest_dir / "shrimp.jpg").write_bytes(b"existing-shrimp")

            policy = load_policy(aifm_dir)
            public = [{"id": "f_1", "path": "shrimp.jpg", "category": "images", "topic": "Aquarium-Shrimp", "nsfw": False}]
            plan = build_plan(public, [], [], policy=policy, aifm_dir=aifm_dir)
            action_id = plan["actions"][0]["id"]

            applied = apply_plan(root, aifm_dir, approve_ids=[action_id])
            self.assertEqual(len(applied), 1)
            self.assertFalse((root / "shrimp.jpg").exists())
            # Existing file was NOT overwritten; new file got collision-safe suffix
            self.assertEqual((dest_dir / "shrimp.jpg").read_bytes(), b"existing-shrimp")
            moved_dest = root / applied[0]["dest"]
            self.assertTrue(moved_dest.is_file())
            self.assertEqual(moved_dest.read_bytes(), b"new-shrimp")

            restored = undo_last_apply(root, aifm_dir)
            self.assertEqual(len(restored), 1)
            self.assertTrue((root / "shrimp.jpg").is_file())
            self.assertEqual((root / "shrimp.jpg").read_bytes(), b"new-shrimp")
            self.assertFalse(moved_dest.exists())

    def test_vault_restore_moves_back_and_adds_allow_non_nsfw_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            vault_dir = aifm_dir / "vault-nsfw"
            vault_dir.mkdir(parents=True)
            vaulted_file = vault_dir / "beach.jpg"
            vaulted_file.write_bytes(b"family-beach")
            (vault_dir / "vault.json").write_text(
                json.dumps({
                    "items": [{
                        "id": "f_beach",
                        "path": ".aifm/vault-nsfw/beach.jpg",
                        "original_path": "beach.jpg",
                        "sha256": "sha_beach",
                        "in_vault": True,
                    }]
                }),
                encoding="utf-8",
            )

            restored_path = vault_restore(root, aifm_dir, "f_beach")
            self.assertEqual(restored_path, "beach.jpg")
            self.assertTrue((root / "beach.jpg").is_file())
            self.assertFalse(vaulted_file.exists())

            pol = load_policy(aifm_dir)
            self.assertIn("beach.jpg", pol["allow_non_nsfw"])
            self.assertIn("sha_beach", pol["allow_non_nsfw"])

    def test_lookup_blocks_nsfw_and_records_non_nsfw_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            aifm_dir.mkdir()
            (aifm_dir / "lookup_queue.json").write_text(
                json.dumps({
                    "items": [
                        {"id": "f_ok", "path": "weird.xyz", "nsfw": False, "status": "pending"},
                        {"id": "f_bad", "path": "nsfw.xyz", "nsfw": True, "status": "pending"},
                    ]
                }),
                encoding="utf-8",
            )

            with self.assertRaises(PermissionError):
                manage_lookup(aifm_dir, "approve", file_id="f_bad")

            manage_lookup(aifm_dir, "approve", file_id="f_ok")
            manage_lookup(aifm_dir, "record", file_id="f_ok", summary="XYZ CAD archive format")
            listed = manage_lookup(aifm_dir, "list")
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["status"], "recorded")
            self.assertEqual(listed[0]["summary"], "XYZ CAD archive format")

    def test_user_note_add_edit_delete_requires_permission(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            manage_user_note(aifm_dir, "add", "f_1", description="First note", topic="Family", tags=["mom"])
            # Overwriting or deleting requires explicit confirmation
            with self.assertRaises(PermissionError):
                manage_user_note(aifm_dir, "edit", "f_1", description="Updated", confirmed=False)
            with self.assertRaises(PermissionError):
                manage_user_note(aifm_dir, "delete", "f_1", confirmed=False)

            manage_user_note(aifm_dir, "edit", "f_1", description="Updated", confirmed=True)
            notes = json.loads((aifm_dir / "user_notes.json").read_text(encoding="utf-8"))
            self.assertEqual(notes["f_1"]["description"], "Updated")

            manage_user_note(aifm_dir, "delete", "f_1", confirmed=True)
            notes_after = json.loads((aifm_dir / "user_notes.json").read_text(encoding="utf-8"))
            self.assertNotIn("f_1", notes_after)

    def test_run_ai_cli_can_be_cancelled_via_stop_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stop_evt = threading.Event()
            timer = threading.Timer(0.15, stop_evt.set)
            timer.start()
            res = run_ai_cli(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                cwd=root,
                stop_event=stop_evt,
            )
            timer.cancel()
            self.assertTrue(res["cancelled"])


if __name__ == "__main__":
    unittest.main()
