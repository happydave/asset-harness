import copy
import unittest

import maps
import target

SOURCE = ["Hips", "Spine", "LFoot", "LBall", "RFoot", "RBall"]


def good():
    bones = {b: {"policy": "follow"} for b in target.BONES}
    bones["Root"] = {"policy": "root"}
    bones["pelvis"] = {"policy": "map", "source": "Hips"}
    bones["spine_01"] = {"policy": "map", "source": "Spine"}
    return {"id": "t", "hips": "Hips", "bones": bones,
            "feet": {"foot_l": "LFoot", "ball_l": "LBall", "foot_r": "RFoot", "ball_r": "RBall"}}


class ValidateMap(unittest.TestCase):
    def refusal(self, m):
        return maps.validate_map(m, target.BONES, SOURCE)

    def test_a_complete_map_passes(self):
        self.assertIsNone(self.refusal(good()))

    def test_a_target_bone_unaccounted_for(self):
        m = good()
        del m["bones"]["hand_l"]
        self.assertIn("unaccounted for: ['hand_l']", self.refusal(m))

    def test_a_bone_the_target_lacks(self):
        m = good()
        m["bones"]["tail_01"] = {"policy": "follow"}
        self.assertIn("target lacks", self.refusal(m))

    def test_a_source_bone_the_rig_lacks(self):
        m = good()
        m["bones"]["head"] = {"policy": "map", "source": "Head"}
        self.assertIn("'Head' is not in the source rig", self.refusal(m))

    def test_one_source_bone_feeding_two(self):
        m = good()
        m["bones"]["spine_02"] = {"policy": "aim", "source": "Spine"}
        self.assertIn("feeds both", self.refusal(m))

    def test_an_unknown_policy(self):
        m = good()
        m["bones"]["head"] = {"policy": "copy"}
        self.assertIn("unknown policy", self.refusal(m))

    def test_hips_and_feet_must_exist(self):
        m = good()
        m["hips"] = "Pelvis"
        self.assertIn("hips bone", self.refusal(m))
        m = good()
        m["feet"]["ball_r"] = "RToe"
        self.assertIn("ball_r", self.refusal(m))


if __name__ == "__main__":
    unittest.main()
