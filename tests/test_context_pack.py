import tempfile
import unittest
from pathlib import Path

from aifm.context_pack import build_context_pack


class TestContextPack(unittest.TestCase):
    def test_builds_compact_ai_context_under_token_budget_with_token_savings(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            public_files = []
            for i in range(25):
                public_files.append({
                    "id": "f_%02d" % i,
                    "path": "folder/doc_%02d.md" % i,
                    "category": "docs",
                    "topic": "Documents",
                    "size": 1200 + i,
                    "description": "Detailed local summary for document number %d with extra metadata padding words" % i,
                    "tags": ["doc", "notes"],
                    "threat_level": "none",
                    "nsfw": False,
                })
            public_files.append({
                "id": "f_shrimp",
                "path": "aquarium/cherry_shrimp.jpg",
                "category": "images",
                "topic": "Aquarium-Shrimp",
                "size": 45000,
                "description": "Red cherry shrimp in planted tank",
                "tags": ["shrimp", "aquarium"],
                "threat_level": "none",
                "nsfw": False,
            })
            graph = {
                "nodes": [{"id": "topic:Aquarium-Shrimp", "type": "topic", "label": "Aquarium-Shrimp"}],
                "edges": [{"source": "f_shrimp", "target": "topic:Aquarium-Shrimp", "type": "in_topic"}],
            }
            learned = [{"id": "lr_1", "right_label": "Aquarium-Shrimp", "tokens": ["caridina"], "hits": 3}]

            res = build_context_pack(
                public_files,
                graph,
                learned_rules=learned,
                vault_count=2,
                aifm_dir=aifm_dir,
                token_budget=450,
                query="shrimp",
            )
            self.assertTrue((aifm_dir / "AI_CONTEXT.md").is_file())
            text = res["markdown"]
            self.assertIn("cherry_shrimp.jpg", text)
            self.assertIn("Aquarium-Shrimp", text)
            self.assertIn("Vaulted (locked): 2", text)
            self.assertLessEqual(res["compact_tokens"], 520)
            self.assertGreater(res["savings_pct"], 10.0)

    def test_assert_non_nsfw_blocks_nsfw_in_context_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            with self.assertRaises(PermissionError):
                build_context_pack(
                    [{"id": "f_bad", "path": "nsfw.jpg", "nsfw": True}],
                    {},
                    [],
                    0,
                    aifm_dir,
                )


if __name__ == "__main__":
    unittest.main()
