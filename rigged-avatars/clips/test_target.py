import json
import unittest
from pathlib import Path

import target

EVIDENCE = Path(__file__).resolve().parent.parent / "findings" / "samples-2026-07-15-mpfb2-body" / "mpfb_body_game_engine.json"


class Target(unittest.TestCase):
    def test_the_bones_are_mpfbs_game_engine_53(self):
        evidence = json.loads(EVIDENCE.read_text())
        self.assertEqual(len(target.BONES), 53)
        self.assertEqual(sorted(target.BONES), sorted(evidence["bones"]))
        self.assertEqual(target.ARMATURE, evidence["armature_object"])

    def test_parents_come_before_children(self):
        seen = set()
        for b in target.BONES:
            parent = target.RIG[b]["parent"]
            self.assertTrue(not parent or parent in seen, b)
            seen.add(b)

    def test_ground_and_hip_height(self):
        self.assertAlmostEqual(target.GROUND_Y, -0.8183, places=4)
        self.assertAlmostEqual(target.HIP_HEIGHT, 0.056 - (-0.8183), places=3)


if __name__ == "__main__":
    unittest.main()
