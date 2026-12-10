import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from aifm.nsfw_guard import (
    apply_nsfw_guard,
    assert_non_nsfw,
    classify_nsfw,
    sanitize_for_ui,
)


class TestNsfwGuard(unittest.TestCase):
    def test_flags_nsfw_by_policy_globs_keywords_and_vlm_risk_unless_allowlisted(self):
        policy = {
            "always_vault_globs": ["private/*"],
            "nsfw_keywords": ["nsfw", "xxx"],
            "allow_non_nsfw": ["private/family_beach.jpg", "hash_ok"],
        }
        self.assertTrue(classify_nsfw({"path": "private/doc.txt", "tags": []}, policy))
        self.assertTrue(classify_nsfw({"path": "pics/xxx_clip.mp4", "tags": []}, policy))
        self.assertTrue(classify_nsfw({"path": "pics/a.jpg", "tags": [], "vlm_nsfw_risk": True}, policy))
        # Restored false positives in allow_non_nsfw override flags
        self.assertFalse(classify_nsfw({"path": "private/family_beach.jpg", "tags": []}, policy))
        self.assertFalse(classify_nsfw({"path": "pics/ok.jpg", "sha256": "hash_ok", "vlm_nsfw_risk": True}, policy))

    def test_assert_non_nsfw_raises_PermissionError_on_flagged_item(self):
        assert_non_nsfw({"path": "safe.txt", "nsfw": False})
        with self.assertRaises(PermissionError):
            assert_non_nsfw({"path": "secret.jpg", "nsfw": True})

    def test_sanitize_for_ui_strips_all_nsfw_paths_and_sets_locked_count(self):
        payload = {
            "files": [
                {"id": "f_1", "path": "shrimp.jpg", "nsfw": False, "description": "Shrimp tank"},
                {"id": "f_2", "path": "very_secret_nsfw_photo.jpg", "nsfw": True, "description": "Private"},
            ],
            "plan": [
                {"id": "p_1", "source": "shrimp.jpg", "nsfw": False},
                {"id": "p_2", "source": "very_secret_nsfw_photo.jpg", "nsfw": True},
            ],
            "lookup_queue": [
                {"id": "f_3", "path": "unknown.bin", "nsfw": False},
                {"id": "f_2", "path": "very_secret_nsfw_photo.jpg", "nsfw": True},
            ],
            "vault_items": [{"id": "f_2", "path": "very_secret_nsfw_photo.jpg"}],
        }
        clean = sanitize_for_ui(payload)
        serialized = json.dumps(clean)
        self.assertNotIn("very_secret_nsfw_photo.jpg", serialized)
        self.assertNotIn("vault_items", clean)
        self.assertEqual(clean["vault_locked_count"], 1)
        self.assertEqual(len(clean["files"]), 1)
        self.assertEqual(len(clean["plan"]), 1)
        self.assertEqual(len(clean["lookup_queue"]), 1)

    def test_vault_json_written_with_0600_and_vault_dir_0700(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            files = [
                {"id": "f_1", "path": "shrimp.jpg", "tags": []},
                {"id": "f_2", "path": "nsfw_private.jpg", "tags": []},
            ]
            public, vaulted = apply_nsfw_guard(files, aifm_dir, {})
            self.assertEqual([f["path"] for f in public], ["shrimp.jpg"])
            self.assertEqual([f["path"] for f in vaulted], ["nsfw_private.jpg"])

            vault_dir = aifm_dir / "vault-nsfw"
            vault_json = vault_dir / "vault.json"
            self.assertTrue(vault_json.is_file())
            self.assertEqual(stat.S_IMODE(os.stat(str(vault_dir)).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(str(vault_json)).st_mode), 0o600)

    def test_rescan_preserves_existing_in_vault_items_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            vault_dir = aifm_dir / "vault-nsfw"
            vault_dir.mkdir(parents=True)
            (vault_dir / "locked.jpg").write_bytes(b"already-vaulted")
            (vault_dir / "vault.json").write_text(
                json.dumps({
                    "items": [{
                        "id": "f_locked",
                        "path": ".aifm/vault-nsfw/locked.jpg",
                        "original_path": "sub/locked.jpg",
                        "size": 15,
                        "sha256": "deadbeef",
                        "in_vault": True,
                        "reason": "local_nsfw_guard",
                    }]
                }),
                encoding="utf-8",
            )
            public, vaulted = apply_nsfw_guard(
                [{"id": "f_pub", "path": "notes.md", "tags": []}],
                aifm_dir,
                {},
            )
            self.assertEqual(len(public), 1)
            self.assertEqual(len(vaulted), 1)
            self.assertEqual(vaulted[0]["id"], "f_locked")
            saved = json.loads((vault_dir / "vault.json").read_text(encoding="utf-8"))
            self.assertEqual([i["id"] for i in saved["items"]], ["f_locked"])


if __name__ == "__main__":
    unittest.main()
