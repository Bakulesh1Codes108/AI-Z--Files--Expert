import json
import tempfile
import unittest
from pathlib import Path

from aifm.feedback import (
    load_learned_rules,
    predict_from_learned,
    record_correction,
)
from aifm.metadata import enrich_files
from aifm.scanner import scan_directory


class TestFeedback(unittest.TestCase):
    def test_records_correction_and_applies_to_future_similar_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            aifm_dir = root / ".aifm"
            f1 = {
                "id": "f_1",
                "path": "caridina_moss_photo1.jpg",
                "ext": ".jpg",
                "category": "images",
                "tags": ["crustacean", "plant"],
                "topic": "Photos-Unsorted",
            }
            record_correction(
                aifm_dir,
                f1,
                wrong_label="Photos-Unsorted",
                right_label="Aquarium-Shrimp",
                correction_type="topic",
                note="User teaches caridina means shrimp tank",
            )
            rules = load_learned_rules(aifm_dir)
            self.assertEqual(len(rules), 1)

            # Future scan of a new unseen file sharing learned tokens auto-classifies cleanly
            (root / "caridina_moss_photo2.jpg").write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF")
            scan = scan_directory(root)
            enriched = enrich_files(
                scan["files"],
                root,
                policy={},
                learned_rules=rules,
                use_vlm=False,
            )
            self.assertEqual(enriched[0]["topic"], "Aquarium-Shrimp")
            self.assertEqual(enriched[0]["source"], "learned")

    def test_duplicate_correction_increments_hits_instead_of_bloating(self):
        with tempfile.TemporaryDirectory() as tmp:
            aifm_dir = Path(tmp) / ".aifm"
            item = {"id": "f_1", "path": "kribensis_01.jpg", "ext": ".jpg", "tags": ["cichlid"]}
            record_correction(aifm_dir, item, "Photos-Unsorted", "Aquarium-Fish", "topic")
            record_correction(aifm_dir, item, "Photos-Unsorted", "Aquarium-Fish", "topic")
            rules = load_learned_rules(aifm_dir)
            self.assertEqual(len(rules), 1)
            self.assertEqual(rules[0]["hits"], 2)

            pred = predict_from_learned(
                {"path": "kribensis_02.jpg", "ext": ".jpg", "tags": ["cichlid"]},
                rules,
            )
            self.assertIsNotNone(pred)
            self.assertEqual(pred["right_label"], "Aquarium-Fish")


if __name__ == "__main__":
    unittest.main()
