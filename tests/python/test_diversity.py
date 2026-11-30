import random
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from parallellife.diversity import guidance, history_signatures


class VisualDiversityTest(unittest.TestCase):
    def test_four_dark_blue_wallpapers_trigger_contrast(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            records = []
            for i in range(4):
                name = f"synthetic-{i}.png"
                Image.new("RGB", (160,90), (13+i,35,90)).save(root / name)
                records.append({"imageFile": name})
            recent = history_signatures(root, records)
            self.assertEqual(len(recent),4)
            self.assertLess(recent[0]["lightness"], .2)
            self.assertLess(recent[0]["warmth"], 0)
            result = guidance(recent, rng=random.Random(12))
            self.assertGreater(result["target"]["lightness"], .6)
            self.assertGreater(result["target"]["warmth"], 0)
            self.assertIn("high-key", result["text"])
            self.assertIn("at least three", result["text"])
            self.assertNotIn(str(root), result["text"])

    def test_light_warm_cluster_moves_in_opposite_direction(self):
        result = guidance([{"lightness":.8,"warmth":.3,"chroma":.5}]*4, rng=random.Random(1))
        self.assertLess(result["target"]["lightness"], .4)
        self.assertLess(result["target"]["warmth"], 0)
        self.assertLess(result["target"]["chroma"], .3)

    def test_no_history_still_varies_and_ignores_outside_files(self):
        results = [guidance([],rng=random.Random(i))["target"] for i in range(30)]
        self.assertTrue(any(x["lightness"]>.6 for x in results))
        self.assertTrue(any(x["lightness"]<.4 for x in results))
        self.assertGreater(len({x["horizontalEmphasis"] for x in results}),10)
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(history_signatures(Path(temp).resolve(), [{"imageFile":"../outside.png"}]), [])


if __name__ == "__main__":
    unittest.main()
