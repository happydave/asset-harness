"""The skin weights repeat, run inside Blender on `ai2`:

    blender -b --python-exit-code 1 --python test_weight_order.py

`ARMATURE_AUTO` adds up over the faces in the order they are stored, so the weights of the default head and the body
repeat only while the mouth pocket's faces and the body's sphere are put in one order."""
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.argv = [sys.argv[0]]
import bpy  # noqa: E402

import blender_v1_face_rig as rig  # noqa: E402

BUILDS = 6


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig.apply_character()
    mats = {k: rig._mat(k, (0.5, 0.5, 0.5)) for k in ("face", "cavity", "suit")}
    arm = rig.build_armature(rig.corn_bone_defs(), "rig")
    head, body = rig.build_head(mats), rig.build_body(mats)
    rig.auto_skin([head, body], arm)
    return head, body


def weights(o):
    names = {g.index: g.name for g in o.vertex_groups}
    rows = [sorted((names[g.group], g.weight) for g in v.groups) for v in o.data.vertices]
    return hashlib.sha256(repr(rows).encode()).hexdigest()


class WeightOrder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pocket, cls.body, cls.weights = [], set(), {rig.HEAD: set(), rig.BODY: set()}
        for _ in range(BUILDS):
            head, body = build()
            cls.pocket.append([sorted(p.vertices) for p in head.data.polygons if p.material_index == 1])
            cls.body.add(tuple(tuple(p.vertices) for p in body.data.polygons))
            for o in (head, body):
                cls.weights[o.name].add(weights(o))

    def test_the_pockets_faces_are_in_the_order_of_their_vertices(self):
        for faces in self.pocket:
            self.assertGreater(len(faces), 50)
            self.assertEqual(faces, sorted(faces))
            self.assertEqual(len(set(map(tuple, faces))), len(faces))

    def test_the_painted_faces_keep_their_places(self):
        settle, painted = rig._settle_pocket, []
        self.addCleanup(setattr, rig, "_settle_pocket", settle)
        for step in (settle, lambda bm, tag: None):
            rig._settle_pocket = step
            head, _ = build()
            painted.append({p.index: tuple(p.vertices) for p in head.data.polygons if p.material_index == 0})
        self.assertGreater(len(painted[0]), 9000)
        moved = sum(painted[0].get(i) != painted[1].get(i) for i in painted[0].keys() | painted[1].keys())
        self.assertEqual(moved, 0)          # a count: unittest takes minutes to print the difference of the lists

    def test_the_bodys_faces_are_stored_in_one_order(self):
        self.assertEqual({len(faces) for faces in self.body}, {24 * 16})
        self.assertEqual(len(self.body), 1)

    def test_repeated_builds_give_one_set_of_weights(self):
        self.assertEqual({k: len(v) for k, v in self.weights.items()}, {rig.HEAD: 1, rig.BODY: 1})


if __name__ == "__main__":
    unittest.main(argv=["test_weight_order"], exit=False).result.wasSuccessful() or sys.exit(1)
