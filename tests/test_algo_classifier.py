import os
import struct
import tempfile
import unittest
from pathlib import Path

from aifm.algo_classifier import algo_classify_bytes, algo_classify_image, shannon_entropy
from aifm.vlm import classify_image


def _write_bmp(path: Path, width: int, height: int, pixel_fn) -> None:
    """Write a valid 24-bit uncompressed BMP for deterministic CV tests."""
    row_pad = (4 - (width * 3) % 4) % 4
    pixel_data = bytearray()
    for y in range(height - 1, -1, -1):
        for x in range(width):
            r, g, b = pixel_fn(x, y)
            pixel_data.extend((b & 0xFF, g & 0xFF, r & 0xFF))
        pixel_data.extend(b"\x00" * row_pad)
    file_size = 54 + len(pixel_data)
    header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    dib = struct.pack("<IIIHHIIIIII", 40, width, height, 1, 24, 0, len(pixel_data), 2835, 2835, 0, 0)
    path.write_bytes(header + dib + bytes(pixel_data))


class TestAlgoClassifier(unittest.TestCase):
    def test_classifies_green_teal_image_as_nature_or_aquarium(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "tank.bmp"
            _write_bmp(img, 32, 32, lambda x, y: (25, 145, 110) if y > 10 else (30, 120, 180))
            res = algo_classify_image(img)
            self.assertEqual(res["backend"], "algo_cv")
            self.assertTrue(
                any(lbl in res["labels"] for lbl in ("aquatic_or_nature", "green_foliage", "water_scene")),
                msg="Got labels: %s" % res["labels"],
            )

    def test_classifies_high_contrast_white_stripes_as_screenshot_or_doc(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "screen.bmp"
            # Bright white background with crisp dark horizontal text-like bars
            _write_bmp(img, 32, 32, lambda x, y: (20, 20, 20) if (y % 4 == 0 and 4 <= x <= 26) else (248, 248, 250))
            res = algo_classify_image(img)
            self.assertEqual(res["backend"], "algo_cv")
            self.assertIn("screenshot_or_document", res["labels"])

    def test_classifies_bytes_entropy_and_structure(self):
        self.assertEqual(algo_classify_bytes(b"def hello(x):\n    return x + 1\n")["label"], "source_code_text")
        self.assertEqual(algo_classify_bytes(b"id,name,val\n1,a,10\n2,b,20\n3,c,30\n")["label"], "tabular_text")
        self.assertEqual(algo_classify_bytes(b"This is a plain paragraph about aquarium care and plants.\n")["label"], "natural_language_doc")

        pseudo_random = bytes((i * 73 + 19) % 256 for i in range(512))
        self.assertGreater(shannon_entropy(pseudo_random), 7.0)
        self.assertEqual(algo_classify_bytes(pseudo_random)["label"], "high_entropy_binary")

    def test_vlm_falls_back_to_algo_cv_when_models_unavailable_or_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = root / "IMG_5555.bmp"
            _write_bmp(img, 32, 32, lambda x, y: (25, 160, 100))
            res = classify_image(
                img,
                "sha_algo_1",
                root / ".aifm",
                {
                    "vlm_enabled": True,
                    "use_ollama": False,
                    "use_apple_vision": False,
                    "local_vision_hook": ["/nonexistent/vlm_fail"],
                },
            )
            self.assertEqual(res["backend"], "algo_cv")
            self.assertGreater(len(res["labels"]), 0)


if __name__ == "__main__":
    unittest.main()
