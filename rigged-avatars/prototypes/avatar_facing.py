#!/usr/bin/env python3
"""Does the corn person face the way its skeleton and its walk do? Reads the exported files; no Blender, no deps.

    python3 avatar_facing.py corn.vrm corn.vrm0.vrm corn.glb

vrm_gate judges facing by eye bones, and corn has none, so this reads its meshes. The front is +Z with the left at +X,
in glTF and VRM 1.0 alike. VRM 0.x is a half turn from that. Exit 0 when every row passes, 1 when one fails, 2 when a
file cannot be read.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "vrm_gate"))
import glb as glb_reader  # noqa: E402
from glb import Glb, GlbError  # noqa: E402

FACE_AHEAD, TOES_AHEAD, LEAF_BEHIND = 0.050, 0.020, 0.020   # metres
STRIDE, KNEE_BEHIND = 0.100, 0.020
SAMPLES = 25                                                # moments of the walk looked at for the deepest knee


class Missing(Exception):
    """The file lacks a part that a row needs."""


def spec(g):
    ext = g.json.get("extensions", {})
    return "1.0" if "VRMC_vrm" in ext else "0.x" if "VRM" in ext else "glb"


def named(g, name):
    for i, n in enumerate(g.json["nodes"]):
        if n.get("name") == name:
            return i
    raise Missing(f"no node named {name!r}")


def meshes(g, prefix, count):
    """Exactly `count` mesh nodes called `prefix`, or `prefix.` and more."""
    found = [i for i, n in enumerate(g.json["nodes"])
             if "mesh" in n and (n.get("name", "") + ".").startswith(prefix + ".")]
    if len(found) != count:
        raise Missing(f"{len(found)} meshes named {prefix!r}, not {count}")
    return found


def times(matrix, p):
    return tuple(sum(matrix[r][c] * p[c] for c in range(3)) + matrix[r][3] for r in range(3))


def centre(g, node):
    """The middle of a mesh's vertices. Its node's origin can be anywhere."""
    boxes = [g.json["accessors"][p["attributes"]["POSITION"]] for p in g.json["meshes"][g.json["nodes"][node]["mesh"]]["primitives"]]
    lo = [min(b["min"][k] for b in boxes) for k in range(3)]
    hi = [max(b["max"][k] for b in boxes) for k in range(3)]
    return times(g.world_matrix(node), [(a + b) / 2 for a, b in zip(lo, hi)])


def humanoid(g):
    """VRM bone name to node, or the same slots by corn's own bone names in a plain glb."""
    ext = g.json.get("extensions", {})
    if "VRMC_vrm" in ext:
        return {k: v["node"] for k, v in ext["VRMC_vrm"]["humanoid"]["humanBones"].items()}
    if "VRM" in ext:
        return {b["bone"]: b["node"] for b in ext["VRM"]["humanoid"]["humanBones"]}
    return {side + slot: named(g, bone + "." + side[0].upper())
            for side in ("left", "right") for slot, bone in (("Hand", "hand"), ("Foot", "foot"))}


class Clip:
    """One animation, posed at a moment. Linear between keys."""

    def __init__(self, g, name):
        self.g = g
        found = [a for a in g.json.get("animations", []) if a.get("name") == name]
        if not found:
            raise Missing(f"no clip named {name!r}")
        self.keys = {}
        for c in found[0]["channels"]:
            s = found[0]["samplers"][c["sampler"]]
            at, values = list(g.accessor(s["input"])), g.accessor(s["output"])
            width = len(values) // len(at)
            self.keys[(c["target"]["node"], c["target"]["path"])] = (
                at, [tuple(values[i:i + width]) for i in range(0, len(values), width)])
        self.start = min(at[0] for at, _ in self.keys.values())
        self.end = max(at[-1] for at, _ in self.keys.values())
        self.parents = {c: i for i, n in enumerate(g.json["nodes"]) for c in n.get("children", [])}

    def _value(self, key, t):
        at, values = self.keys[key]
        k = next((i for i, x in enumerate(at) if x >= t), len(at) - 1)
        if k == 0 or at[k] <= t:
            return values[k]
        a, b, f = values[k - 1], values[k], (t - at[k - 1]) / (at[k] - at[k - 1])
        if key[1] == "rotation" and sum(x * y for x, y in zip(a, b)) < 0:
            b = tuple(-x for x in b)
        mixed = tuple(x + (y - x) * f for x, y in zip(a, b))
        size = math.sqrt(sum(x * x for x in mixed)) if key[1] == "rotation" else 1.0
        return tuple(x / size for x in mixed)

    def pose(self, phase):
        """World matrices of every node, at 0 for the clip's start and 1 for its end."""
        t, world = self.start + (self.end - self.start) * phase, {}

        def at(i):
            if i not in world:
                node = dict(self.g.json["nodes"][i])
                for path in ("translation", "rotation", "scale"):
                    if (i, path) in self.keys:
                        node[path] = self._value((i, path), t)
                local = glb_reader._local_matrix(node)
                world[i] = glb_reader._matmul(at(self.parents[i]), local) if i in self.parents else local
            return world[i]

        return [at(i) for i in range(len(self.g.json["nodes"]))]


def rows(g):
    """[(row, passed, detail)]; passed is None for a row that does not apply."""
    kind = spec(g)
    front = -1.0 if kind == "0.x" else 1.0
    out = []

    def mm(x):
        return f"{x * 1000:+.0f} mm"

    def row(name, fn):
        try:
            out.append((name, *fn()))
        except Missing as e:
            out.append((name, False, str(e)))

    def ahead(p, q):
        return front * (p[2] - q[2])

    def face():
        head = g.world_position(named(g, "head"))
        eyes = [ahead(centre(g, i), head) for i in meshes(g, "eye", 2)]
        smile = ahead(centre(g, meshes(g, "smile", 1)[0]), head)
        return min(*eyes, smile) >= FACE_AHEAD, f"eyes {mm(eyes[0])} and {mm(eyes[1])}, smile {mm(smile)} ahead of the head bone"

    def toes():
        got = [ahead(centre(g, meshes(g, "foot_m." + s, 1)[0]), g.world_position(named(g, "foot." + s))) for s in "LR"]
        return min(got) >= TOES_AHEAD, f"foot meshes {mm(got[0])} and {mm(got[1])} ahead of their bones"

    def foot_bones():
        if kind == "0.x":
            return None, "VRM 0.x nodes carry no turn"
        got = [front * g.world_matrix(named(g, "foot." + s))[2][1] for s in "LR"]
        return min(got) > 0.5, f"foot bones point {got[0]:+.2f} and {got[1]:+.2f} ahead, of 1"

    def left():
        bones = humanoid(g)
        lack = [b for b in ("leftHand", "leftFoot", "rightHand", "rightFoot") if b not in bones]
        if lack:
            raise Missing(f"no humanoid bone {', '.join(lack)}")
        got = {b: front * g.world_position(bones[b])[0] for b in ("leftHand", "leftFoot", "rightHand", "rightFoot")}
        return (all((x > 0) == b.startswith("left") and x != 0 for b, x in got.items()),
                ", ".join(f"{b} {mm(x)}" for b, x in got.items()) + " to the left")

    def leaf():
        middle = [p for p in (centre(g, i) for i in meshes(g, "husk", 3)) if abs(p[0]) < 0.01]
        if len(middle) != 1:
            raise Missing(f"{len(middle)} husk leaves on the centre line, not 1")
        got = ahead(middle[0], g.world_position(named(g, "chest")))
        return got <= -LEAF_BEHIND, f"{mm(got)} ahead of the chest bone"

    def walk():
        clip = Clip(g, "walk")
        foot = {s: named(g, "foot." + s) for s in "LR"}
        z = [{s: front * pose[i][2][3] for s, i in foot.items()} for pose in map(clip.pose, (0, 0.5, 1))]
        got = [z[0]["L"] - z[1]["L"], z[1]["R"] - z[2]["R"]]
        return min(got) >= STRIDE, f"planted feet go back {mm(got[0])} (left) and {mm(got[1])} (right)"

    def knees():
        clip, got = Clip(g, "walk"), []
        poses = [clip.pose(k / (SAMPLES - 1)) for k in range(SAMPLES)]
        for s in "LR":
            hip, knee, ankle = (named(g, f"{b}.{s}") for b in ("thigh", "shin", "foot"))
            worst = (-1.0, 0.0)
            for pose in poses:
                a, b, c = ([pose[i][r][3] for r in range(3)] for i in (hip, knee, ankle))
                thigh, shin = [y - x for x, y in zip(a, b)], [y - x for x, y in zip(b, c)]
                along = sum(x * y for x, y in zip(thigh, shin)) / sum(x * x for x in thigh)
                off = [y - along * x for x, y in zip(thigh, shin)]
                worst = max(worst, (math.sqrt(sum(x * x for x in off)), front * off[2]))
            got.append(worst[1])
        return max(got) <= -KNEE_BEHIND, f"ankles {mm(got[0])} and {mm(got[1])} ahead of the thigh's line at the deepest bend"

    row("the face is at the front", face)
    row("the toes are at the front", toes)
    row("the foot bones point at the toes", foot_bones)
    row("left is left", left)
    row("the odd husk leaf is at the back", leaf)
    for name, fn in (("it walks the way it faces", walk), ("the knees bend backwards", knees)):
        if kind == "glb":
            row(name, fn)
        else:
            out.append((name, None, "a VRM carries no clips"))
    return out


def main(paths):
    if not paths:
        print(__doc__)
        return 2
    code = 0
    for path in paths:
        try:
            g = Glb.load(path)
            result = rows(g)
        except (OSError, GlbError) as e:
            print(f"{path}: cannot be read: {e}")
            code = 2
            continue
        print(f"{path} ({'VRM ' + spec(g) if spec(g) != 'glb' else 'glTF'})")
        for name, passed, detail in result:
            print(f"  [{'----' if passed is None else 'PASS' if passed else 'FAIL'}] {name}: {detail}")
        if any(passed is False for _, passed, _ in result):
            code = max(code, 1)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
