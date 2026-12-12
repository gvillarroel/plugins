#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11"]
# ///
"""Check the motion itself, independently from video compression."""
import unittest

import numpy as np

from one_bit_sea import Ocean, choose_ink


class OceanTests(unittest.TestCase):
    def test_sparse_seekable_loop(self):
        sea = Ocean(lighthouse=True)
        initial = sea.frame(0)
        self.assertEqual(initial.dtype, np.bool_)
        self.assertEqual(initial.shape, (360, 640))
        self.assertTrue(.015 < initial.mean() < .055)
        previous = initial
        changes = []
        for n in range(1, 121):
            sample = sea.frame(n / 120)
            self.assertFalse(sample[:80].any())
            self.assertTrue((sample[sea.level + 1:] != previous[sea.level + 1:]).any())
            changes.append((previous != sample).mean())
            previous = sample
        self.assertTrue(np.array_equal(initial, previous))
        self.assertLess(changes[-1], 1.6 * np.mean(changes))
        self.assertTrue(np.array_equal(sea.frame(.25), sea.frame(1.25)))
        self.assertTrue(np.array_equal(sea.frame(0), initial))

    def test_density_and_vertical_mirroring(self):
        common = dict(width=270, height=480, horizon=.66)
        sparse = Ocean(**common).frame(.38)
        medium = Ocean(**common, density="medium").frame(.38)
        rich = Ocean(**common, density="rich").frame(.38)
        self.assertLess(sparse.mean(), medium.mean())
        self.assertLess(medium.mean(), rich.mean())
        self.assertTrue(np.array_equal(sparse[:, ::-1], Ocean(**common, sun="left").frame(.38)))

    def test_uncluttered_sky_is_static_without_birds(self):
        sea = Ocean(480, 270, birds=False, sun="none")
        self.assertTrue(np.array_equal(sea.frame(0)[:sea.level], sea.frame(.37)[:sea.level]))
        self.assertFalse(np.array_equal(sea.frame(0), sea.frame(.37)))

    def test_ink_choice(self):
        self.assertEqual(choose_ink(None, "#ffffff"), ("#9e1b32", "colorset1"))
        self.assertEqual(choose_ink(None, "#f7f7f7"), ("#9e1b32", "colorset1"))
        self.assertEqual(choose_ink("#000000", "#ffffff"), ("#000000", "colorset1"))
        self.assertEqual(choose_ink(None, "#1c1c1c"), ("#ffffff", "colorset1"))
        self.assertEqual(choose_ink("#007298", "#ffffff"), ("#007298", "colorset2"))
        for ink in ("#e7e7e7", "#ffffff", "#abcdef"):
            with self.assertRaises(ValueError):
                choose_ink(ink, "#ffffff")


if __name__ == "__main__":
    unittest.main()
