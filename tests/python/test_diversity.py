import random
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from parallellife.diversity import guidance, history_signatures, recent_context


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

    def test_style_break_names_only_the_newest_looks(self):
        result = guidance([], recent_styles=[f"Documentary photo {i}" for i in range(4)] + ["Old gouache"],
                          rng=random.Random(3))
        self.assertIn("STYLE BREAK", result["text"])
        self.assertIn("(1) Documentary photo 0", result["text"])
        self.assertIn("(4) Documentary photo 3", result["text"])
        # A month-old look must not keep steering every new image.
        self.assertNotIn("gouache", result["text"])
        self.assertIn("STYLE BREAK", guidance([], rng=random.Random(3))["text"])

    def test_premise_initials_and_hue_are_drawn_locally(self):
        draws = [guidance([], rng=random.Random(i)) for i in range(60)]
        self.assertGreater(len({(d["draw"]["subject"], d["draw"]["setting"]) for d in draws}), 50)
        self.assertGreater(len({d["draw"]["hue"] for d in draws}), 10)
        first = draws[0]
        self.assertIn(f"the setting starts with {first['draw']['setting']}", first["text"])
        self.assertIn(f"The dominant color is {first['draw']['hue']}", first["text"])

    def test_no_history_still_varies_and_ignores_outside_files(self):
        results = [guidance([],rng=random.Random(i))["target"] for i in range(30)]
        self.assertTrue(any(x["lightness"]>.6 for x in results))
        self.assertTrue(any(x["lightness"]<.4 for x in results))
        self.assertGreater(len({x["horizontalEmphasis"] for x in results}),10)
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(history_signatures(Path(temp).resolve(), [{"imageFile":"../outside.png"}]), [])


class RecentContextTest(unittest.TestCase):
    def record(self, concept, **generation):
        return {"concept": concept, "favorite": False, "rating": None,
                **({"generation": generation} if generation is not None else {})}

    def test_reported_style_travels_with_each_caption(self):
        records = [self.record(f"Scene {i}", style=f"Style {i}", reportedImagePrompt="long prompt") for i in range(6)]
        result = recent_context(records)
        self.assertEqual([r["style"] for r in result], [f"Style {i}" for i in range(6)])
        self.assertEqual([r.get("imagePrompt") for r in result], [None] * 6)
        self.assertEqual(set(result[0]), {"concept", "favorite", "rating", "style"})

    def test_legacy_records_fall_back_to_prompt_for_newest_few_only(self):
        records = [self.record(f"Scene {i}", reportedImagePrompt="x" * 2000) for i in range(6)]
        result = recent_context(records)
        self.assertEqual([len(r.get("imagePrompt", "")) for r in result], [1600] * 4 + [0, 0])
        self.assertTrue(all("style" not in r for r in result))

    def test_observed_style_fallback_is_not_reported_style(self):
        record = self.record("Scene", style=None, reportedImagePrompt=None,
                             visualObserved={"lightness": .2, "warmth": -.3, "chroma": .4})
        entry = recent_context([record])[0]
        self.assertEqual(entry["visualObserved"], record["generation"]["visualObserved"])
        self.assertNotIn("style", entry)
        self.assertNotIn("imagePrompt", entry)

    def test_plans_are_labeled_and_never_override_reports(self):
        entries = recent_context([self.record("Scene", plannedStyle="Ink", plannedImagePrompt="Plan"),
                                  self.record("Other", style="Photo", reportedImagePrompt="Actual", plannedStyle="Ink", plannedImagePrompt="Plan")])
        self.assertEqual(entries[0]["plannedStyle"], "Ink")
        self.assertNotIn("plannedImagePrompt", entries[0])
        self.assertNotIn("style", entries[0])
        self.assertNotIn("plannedStyle", entries[1])
        self.assertNotIn("plannedImagePrompt", entries[1])

    def test_old_explicit_ratings_reach_model_within_existing_context_budget(self):
        records = [self.record(f"Scene {i}", style=f"Style {i}") for i in range(40)]
        records[37]["rating"] = "dislike"
        records[38]["rating"] = "like"
        result = recent_context(records)
        self.assertEqual(len(result), 30)
        self.assertEqual([r["concept"] for r in result[:4]], [f"Scene {i}" for i in range(4)])
        self.assertEqual([(r["concept"], r["rating"]) for r in result[-2:]],
                         [("Scene 37", "dislike"), ("Scene 38", "like")])

    def test_placeholder_caption_is_not_sent_as_history(self):
        entry = recent_context([self.record("ParallelLife wallpaper (Codex did not return a valid description).", style="Ink")])[0]
        self.assertEqual(entry, {"favorite": False, "rating": None, "style": "Ink"})

    def test_records_without_generation_data_and_limit(self):
        records = [{"concept": f"Scene {i}", "favorite": True, "rating": "like"} for i in range(40)]
        records[1]["generation"] = "unexpected"
        result = recent_context(records)
        self.assertEqual(len(result), 30)
        self.assertEqual(result[1], {"concept": "Scene 1", "favorite": True, "rating": "like"})


if __name__ == "__main__":
    unittest.main()
