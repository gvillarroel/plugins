"""Exercise the same selection and clock used by previews and exported shots."""
import json
from pathlib import Path
import unittest

from adapt_motion import adapt
from motion_recipe import compile_recipe


EXAMPLE = Path(__file__).resolve().parents[2] / "line-world-video/assets/examples/briefs/desglose.json"


def compile_shot(recipe):
    return compile_recipe(recipe, {"staged-network": {}}, {"cut"})


class ConceptFocusTests(unittest.TestCase):
    def setUp(self):
        self.request = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.parts = self.request["concepts"][0]["parts"]

    def test_priority_chooses_the_cast_but_does_not_reorder_the_script(self):
        scene, report = adapt(self.request)
        self.assertNotIn("Registro", json.dumps(scene))
        selection = {row["id"]: row["reason"] for row in report["direction"]["selection"]}
        self.assertEqual(selection["log"], "maxConcepts")
        self.assertEqual(selection["ttl"], "required")
        path = scene["scenes"][0]["props"]["conceptPath"]
        self.assertEqual([b["id"] for b in path["beats"]], ["cache", "key", "ttl", "hit", "cache"])
        self.assertEqual(len(path["items"]), 4)
        self.assertEqual(compile_shot(scene)["frames"], 420)

    def test_focused_leaf_requires_its_parent_even_with_zero_relevance(self):
        self.parts[0].update(relevance=0, parts=[self.parts.pop()])
        self.request.update(focus="log", maxConcepts=4)
        recipe, report = adapt(self.request)
        self.assertEqual(report["direction"]["selection"][1]["reason"], "parent")
        items = recipe["scenes"][0]["props"]["conceptPath"]["items"]
        self.assertEqual([(n["id"], n.get("parent")) for n in items],
                         [("cache", None), ("key", "cache"), ("log", "key"), ("ttl", "cache")])
        with self.assertRaisesRegex(ValueError, "maxConcepts"):
            adapt(dict(self.request, maxConcepts=3))

    def test_time_budget_drops_optional_content_and_keeps_the_reading_hold(self):
        for fps in (12, 24, 25, 30, 60):
            with self.subTest(fps=fps):
                scene, report = adapt(dict(self.request, totalDuration=7, fps=fps,
                                           width=720, height=1280, recap=False))
                plan = compile_shot(scene)
                self.assertEqual((plan["frames"], plan["width"], plan["height"]), (7*fps, 720, 1280))
                self.assertEqual([b["id"] for b in report["direction"]["beats"]], ["cache", "ttl"])
                self.assertEqual(report["direction"]["selection"][1]["reason"], "reading-time")
        with self.assertRaisesRegex(ValueError, "tiempo"):
            adapt(dict(self.request, totalDuration=3))

    def test_voice_drives_focus_and_return_with_no_unspoken_parts(self):
        narration = dict(duration_s=12, words=[dict(text="vigencia", start_s=4.01)],
                         cues=[dict(target="ttl", word_index=0), dict(target="cache", mention_s=9)])
        scene, report = adapt(dict(self.request, narration=narration))
        self.assertEqual(report["narration"]["cues"][0]["frame"], 97)
        self.assertEqual(compile_shot(scene)["frames"], 288)
        self.assertEqual([b["id"] for b in report["direction"]["beats"]], ["cache", "ttl", "cache"])
        narration["cues"][1]["mention_s"] = 4.7
        with self.assertRaisesRegex(ValueError, "pausa"):
            adapt(dict(self.request, narration=narration))

    def test_conflicting_identities_and_edited_recipes_fail_before_capture(self):
        scene, _ = adapt(self.request)
        scene["scenes"][0]["props"]["conceptPath"]["beats"][1]["id"] = "missing"
        with self.assertRaises(ValueError):
            compile_shot(scene)
        for change in ({"id": "cache"}, {"required": 1}, {"relevance": float("nan")}, {"symbol": "bad"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.parts[0] = {"id": "key", "label": "Clave", **change}
                adapt(self.request)


if __name__ == "__main__":
    unittest.main()
