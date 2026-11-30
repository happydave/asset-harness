import math
import tempfile
import unittest
from pathlib import Path

import gltf


class ForwardKinematics(unittest.TestCase):
    """A two-node chain with known rotations against hand-computed positions."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        b = gltf.Builder()
        root = b.node("root", translation=(1.0, 0.0, 0.0))
        b.node("tip", parent=root, translation=(0.0, 2.0, 0.0))
        # root turns 90 degrees about +Z over one second
        b.animation("turn", [(root, "rotation", [0.0, 1.0], [gltf.qaxis((0, 0, 1), 0), gltf.qaxis((0, 0, 1), 90)])])
        self.path = Path(self.tmp.name) / "chain.glb"
        b.write(self.path)
        self.doc, self.bin = gltf.read_glb(self.path)
        self.anim = gltf.Animation(self.doc, self.bin, 0)

    def tearDown(self):
        self.tmp.cleanup()

    def tip(self, t):
        return gltf.position(gltf.world_matrices(self.doc, self.anim, t)[1])

    def test_rest_and_end_positions(self):
        for got, want in zip(self.tip(0.0), (1.0, 2.0, 0.0)):
            self.assertAlmostEqual(got, want, delta=1e-6)
        # (0, 2, 0) turned 90 degrees about +Z is (-2, 0, 0), then offset by the root's (1, 0, 0)
        for got, want in zip(self.tip(1.0), (-1.0, 0.0, 0.0)):
            self.assertAlmostEqual(got, want, delta=1e-6)

    def test_halfway_is_a_slerp(self):
        h = math.sqrt(2.0)
        for got, want in zip(self.tip(0.5), (1.0 - h, h, 0.0)):
            self.assertAlmostEqual(got, want, delta=1e-6)

    def test_a_quarter_way_is_a_slerp_not_a_normalised_lerp(self):
        # 22.5 degrees of the turn; a normalised lerp gives 21.6 and misses by about 3 cm
        a = math.radians(22.5)
        for got, want in zip(self.tip(0.25), (1.0 - 2 * math.sin(a), 2 * math.cos(a), 0.0)):
            self.assertAlmostEqual(got, want, delta=1e-6)

    def test_duration_and_round_trip(self):
        self.assertAlmostEqual(self.anim.duration(), 1.0)
        out = Path(self.tmp.name) / "again.glb"
        gltf.write_glb(out, self.doc, self.bin)
        doc, binary = gltf.read_glb(out)
        self.assertEqual(gltf.accessor(doc, binary, 0), gltf.accessor(self.doc, self.bin, 0))


def _rotate(q, v):
    """v rotated by q as q v q*, independent of the matrix code."""
    x, y, z, w = gltf.qmul(gltf.qmul(q, (v[0], v[1], v[2], 0.0)), (-q[0], -q[1], -q[2], q[3]))
    return (x, y, z)


class Matrices(unittest.TestCase):
    def test_every_axis_and_basis_vector(self):
        for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 2, 3)):
            q = gltf.qaxis(axis, 37)
            m = gltf.trs_matrix((0, 0, 0), q, (1, 1, 1))
            for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
                got = tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))
                for g, w in zip(got, _rotate(q, v)):
                    self.assertAlmostEqual(g, w, delta=1e-9)


class Quaternions(unittest.TestCase):
    def test_angle_ignores_sign(self):
        q = gltf.qaxis((1, 0, 0), 30)
        self.assertAlmostEqual(gltf.qangle_deg(q, tuple(-c for c in q)), 0.0, places=4)
        self.assertAlmostEqual(gltf.qangle_deg(gltf.qaxis((1, 0, 0), 0), q), 30.0, places=4)

    def test_mul_composes(self):
        a = gltf.qaxis((0, 0, 1), 30)
        self.assertAlmostEqual(gltf.qangle_deg(gltf.qmul(a, a), gltf.qaxis((0, 0, 1), 60)), 0.0, places=4)


if __name__ == "__main__":
    unittest.main()
