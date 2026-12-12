import unittest

from adapt_motion import adapt
from motion_recipe import check_props
from systems_recipe import SYMBOLS


class ObjectLocationTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"item": "Pieza A", "shape": "star", "before": "Armario 1", "after": "Armario 1"},
            {"item": "Pieza B", "shape": "diamond", "before": "Armario 1", "after": "Armario 2"},
            {"item": "Pieza C", "shape": "circle", "before": "Armario 2", "after": "Armario 2"},
        ]

    def test_one_identity_per_piece_and_only_the_transfer_moves(self):
        for shape in SYMBOLS:
            with self.subTest(shape=shape):
                self.rows[1]["shape"] = shape
                recipe, report = adapt({"rows": self.rows})
                self.assertEqual(report["relation"], "object-locations")
                props = recipe["scenes"][0]["props"]
                check_props("staged-network", props, set())
                a, b, c = [node for node in props["nodes"] if node["shape"] == "symbol"]
                self.assertEqual(b["symbol"], shape)
                self.assertEqual(b["moveFrom"][:2], [a["x"], b["y"]])
                self.assertEqual(b["x"], c["x"])
                self.assertNotIn("moveFrom", a)
                self.assertNotIn("moveFrom", c)
                self.assertGreaterEqual(recipe["scenes"][0]["hold"], 2)

    def test_unavailable_outline_is_handed_off_with_source_rows(self):
        self.rows[0]["shape"] = "horseshoe"
        recipe, report = adapt({"rows": self.rows})
        self.assertIsNone(recipe)
        self.assertIn("silueta", report["question"])
        self.assertEqual(report["input"]["rows"], self.rows)

    def test_existing_unshaped_categorical_pairs_keep_their_layout(self):
        for row in self.rows:
            del row["shape"]
        _, report = adapt({"rows": self.rows})
        self.assertEqual(report["relation"], "parallel-states")


if __name__ == "__main__":
    unittest.main()
