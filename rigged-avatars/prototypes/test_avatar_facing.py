#!/usr/bin/env python3
"""The committed corn files face the right way, and avatar_facing.py sees each way of getting that wrong.

    python3 test_avatar_facing.py
"""
import contextlib
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import avatar_facing as af  # noqa: E402
from glb import Glb, _local_matrix, _matmul  # noqa: E402

SAMPLES = HERE.parent / "findings/samples-2026-07-14-vrm"
VRM1, VRM0, GAME = SAMPLES / "corn.vrm", SAMPLES / "corn.vrm0.vrm", HERE / "out/corn.glb"
ROBOT = HERE / "out/robot.glb"    # built facing the other way from its own skeleton, so it fails

FACE, TOES, BONES, LEFT, LEAF, WALK, KNEES = (
    "the face is at the front", "the toes are at the front", "the foot bones point at the toes", "left is left",
    "the odd husk leaf is at the back", "it walks the way it faces", "the knees bend backwards")


def failed(g):
    return {name for name, passed, _ in af.rows(g) if passed is False}


def left_out(g):
    return {name for name, passed, _ in af.rows(g) if passed is None}


def under(g, **transform):
    """Put the whole scene under one more node."""
    scene = g.json["scenes"][g.json.get("scene", 0)]
    g.json["nodes"].append(dict(transform, name="turned", children=scene["nodes"]))
    scene["nodes"] = [len(g.json["nodes"]) - 1]
    return g


def alter(g, node, change):
    """Apply a matrix to one node in the world, whatever its parent's turn."""
    parent = next(i for i, n in enumerate(g.json["nodes"]) if node in n.get("children", []))
    p = g.world_matrix(parent)
    back = [[p[c][r] for c in range(3)] + [-sum(p[k][r] * p[k][3] for k in range(3))] for r in range(3)] + [[0, 0, 0, 1]]
    n = g.json["nodes"][node]
    m = _matmul(_matmul(back, _matmul(change, p)), _local_matrix(n))
    for key in ("translation", "rotation", "scale"):
        n.pop(key, None)
    n["matrix"] = [m[r][c] for c in range(4) for r in range(4)]
    g._world = {}


SWAP_ENDS = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, -1, 0], [0, 0, 0, 1]]


def shift(x=0.0, z=0.0):
    return [[1, 0, 0, x], [0, 1, 0, 0], [0, 0, 1, z], [0, 0, 0, 1]]


def turns(g, clip, bones, change):
    """Rewrite the turns some bones make in a clip, in the file's own bytes. `change` takes a turn and the bone's mean one."""
    data = bytearray(g.bin)
    clip = next(a for a in g.json["animations"] if a["name"] == clip)
    for c in clip["channels"]:
        if c["target"]["path"] != "rotation" or not g.json["nodes"][c["target"]["node"]]["name"].startswith(bones):
            continue
        acc = g.json["accessors"][clip["samplers"][c["sampler"]]["output"]]
        at = g.json["bufferViews"][acc["bufferView"]].get("byteOffset", 0) + acc.get("byteOffset", 0)
        keys = [struct.unpack_from("<4f", data, at + 16 * k) for k in range(acc["count"])]
        keys = [q if sum(x * y for x, y in zip(q, keys[0])) >= 0 else tuple(-x for x in q) for q in keys]
        mean = [sum(q[k] for q in keys) / len(keys) for k in range(4)]
        for k, q in enumerate(keys):
            new = change(q, mean)
            size = sum(x * x for x in new) ** 0.5
            struct.pack_into("<4f", data, at + 16 * k, *(x / size for x in new))
    g.bin = memoryview(bytes(data))


def reflected(q, mean):
    return -q[0], -q[1], q[2], q[3]


class Facing(unittest.TestCase):
    def test_the_committed_files_pass(self):
        for path, skipped in ((VRM1, {WALK, KNEES}), (VRM0, {WALK, KNEES, BONES}), (GAME, set())):
            with self.subTest(path.name):
                g = Glb.load(path)
                self.assertEqual((failed(g), left_out(g)), (set(), skipped))

    def test_the_old_file_turned_half_round_has_left_and_right_swapped(self):
        for path in (VRM1, VRM0, GAME):
            with self.subTest(path.name):
                self.assertEqual(failed(under(Glb.load(path), scale=[-1, 1, 1])), {LEFT})

    def test_turned_half_round_everything_about_the_front_fails(self):
        for path, want in ((VRM1, {FACE, TOES, BONES, LEFT, LEAF}), (VRM0, {FACE, TOES, LEFT, LEAF}),
                           (GAME, {FACE, TOES, BONES, LEFT, LEAF, WALK, KNEES})):
            with self.subTest(path.name):
                self.assertEqual(failed(under(Glb.load(path), rotation=[0, 1, 0, 0])), want)

    def test_one_part_reversed_fails_its_own_row(self):
        for path in (VRM1, VRM0, GAME):
            for row, part, count in ((FACE, "eye", 2), (FACE, "smile", 1), (TOES, "foot_m.L", 1), (TOES, "foot_m.R", 1), (LEAF, "husk", 3)):
                for k in range(count) if part == "eye" else (None,):
                    with self.subTest(path.name, part=part, k=k):
                        g = Glb.load(path)
                        for i in af.meshes(g, part, count)[slice(None) if k is None else slice(k, k + 1)]:
                            alter(g, i, SWAP_ENDS)
                        self.assertEqual(failed(g), {row})

    def test_a_part_not_far_enough_to_its_side_fails(self):
        # Where the parts stand: eyes 115 mm ahead, smile 120, foot meshes 40, the odd leaf 76 behind.
        for path in (VRM1, VRM0, GAME):
            ahead = -1 if path == VRM0 else 1
            for row, part, count, move in ((FACE, "eye", 2, -0.070), (FACE, "smile", 1, -0.075), (TOES, "foot_m.L", 1, -0.025),
                                           (TOES, "foot_m.R", 1, -0.025), (LEAF, "husk", 3, 0.066)):
                with self.subTest(path.name, part=part):
                    g = Glb.load(path)
                    for i in af.meshes(g, part, count):
                        alter(g, i, shift(z=ahead * move))
                    self.assertEqual(failed(g), {row})

    def test_one_limb_on_the_wrong_side_fails(self):
        for path in (VRM1, VRM0, GAME):
            for bone in ("hand.L", "hand.R", "foot.L", "foot.R"):
                with self.subTest(path.name, bone=bone):
                    g = Glb.load(path)
                    i = af.named(g, bone)
                    alter(g, i, shift(x=-2 * g.world_position(i)[0]))
                    self.assertEqual(failed(g), {LEFT})

    def test_a_foot_bone_left_pointing_back_fails(self):
        for path in (VRM1, GAME):
            for side in "LR":
                with self.subTest(path.name, side=side):
                    g = Glb.load(path)
                    bone, mesh = af.named(g, "foot." + side), af.named(g, "foot_m." + side)
                    kept = g.world_matrix(mesh)
                    x, y, z, w = g.json["nodes"][bone]["rotation"]
                    g.json["nodes"][bone]["rotation"] = [-x, -y, z, w]
                    g.json["nodes"][bone]["children"].remove(mesh)
                    g.json["nodes"][mesh] = {"name": "foot_m." + side, "mesh": g.json["nodes"][mesh]["mesh"],
                                             "matrix": [kept[r][c] for c in range(4) for r in range(4)]}
                    g.json["scenes"][0]["nodes"].append(mesh)
                    g = remade(g)
                    self.assertEqual(failed(g), {BONES})

    def test_a_walk_left_as_it_was_fails_both_walk_rows(self):
        for bones in ("", ("thigh.L", "shin.L"), ("thigh.R", "shin.R")):
            with self.subTest(bones=bones):
                g = Glb.load(GAME)
                turns(g, "walk", bones, reflected)
                self.assertEqual(failed(g), {WALK, KNEES})

    def test_a_shuffle_fails_and_so_do_stiff_knees(self):
        for row, bones, change in (
                (WALK, "thigh", lambda q, mean: [m + 0.2 * (x - m) for x, m in zip(q, mean)]),
                (KNEES, "shin", lambda q, mean: (0.05 * q[0], 0.05 * q[1], 0.05 * q[2], q[3]))):
            with self.subTest(row):
                g = Glb.load(GAME)
                turns(g, "walk", bones, change)
                self.assertEqual(failed(g), {row})

    def test_a_missing_part_fails_and_is_named(self):
        for path, name, rows in ((VRM1, "eye", {FACE}), (VRM1, "smile", {FACE}), (VRM1, "head", {FACE}), (VRM1, "foot_m.L", {TOES}),
                                 (VRM1, "foot.R", {TOES, BONES}), (VRM1, "husk.1", {LEAF}), (VRM1, "chest", {LEAF}),
                                 (GAME, "hand.L", {LEFT}), (GAME, "thigh.R", {KNEES})):
            with self.subTest(path.name, name=name):
                g = Glb.load(path)
                g.json["nodes"][af.named(g, name)]["name"] = "marble"
                self.assertEqual(failed(g), rows)
                for row, _, detail in af.rows(g):
                    if row in rows:
                        self.assertIn(name.split(".1")[0], detail)
        g = Glb.load(VRM1)
        del g.json["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"]["leftHand"]
        self.assertEqual(failed(g), {LEFT})
        self.assertIn("leftHand", {n: d for n, _, d in af.rows(g)}[LEFT])

    def test_a_game_file_without_its_clips_fails(self):
        g = Glb.load(GAME)
        del g.json["animations"]
        self.assertEqual(failed(g), {WALK, KNEES})
        self.assertIn("'walk'", {n: d for n, _, d in af.rows(g)}[WALK])

    def test_the_command_says_so_in_its_exit_code(self):
        def run(*paths):
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                code = af.main([str(p) for p in paths])
            return code, said.getvalue()

        self.assertEqual(run(VRM1, VRM0, GAME)[0], 0)
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "text.vrm"
            bad.write_text("not a model, whatever its name says")
            code, said = run(bad, VRM1)
            self.assertEqual(code, 2)
            self.assertIn("cannot be read", said)
            self.assertEqual(run(bad, ROBOT)[0], 2)
            self.assertEqual(run(Path(d) / "absent.vrm")[0], 2)
        self.assertEqual(run(ROBOT, VRM1)[0], 1)
        self.assertEqual(run()[0], 2)


def remade(g):
    """The same file with nothing remembered of its earlier tree."""
    fresh = Glb.__new__(Glb)
    fresh.json, fresh.bin, fresh.chunks, fresh._world = g.json, g.bin, g.chunks, {}
    return fresh


if __name__ == "__main__":
    unittest.main()
