#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["harbor==0.18.0", "pyyaml>=6,<7"]
# ///
"""Exercise observed Harbor trial pairings without running jobs."""

import unittest

from harbor_operator_coevolution import fairness_signature


class OperatorFairnessTests(unittest.TestCase):
    def test_multiplicities_survive_profile_grouping(self):
        def signature(*versions):
            return fairness_signature([
                dict(taskName="one", taskChecksum="sha", agent="runner", agentVersion=v, model="m")
                for v in versions
            ])

        baseline = signature("v1", "v1", "v2")
        self.assertEqual(baseline, signature("v2", "v1", "v1"))
        self.assertNotEqual(baseline, signature("v1", "v2", "v2"))


if __name__ == "__main__":
    unittest.main()
