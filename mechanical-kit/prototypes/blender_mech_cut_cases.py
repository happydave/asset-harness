#!/usr/bin/env python3
"""The plane cut of blender_mech_parts.py on small pieces, for test_mech_parts.py, which runs this in headless Blender:

  blender --background --python blender_mech_cut_cases.py -- --out DIR

Writes DIR/cuts.json: for each case, what the cut raised, or what it left: the number of pieces, whether every edge has a face on
each side, and the volume, which is positive where the faces look outward.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blender_mech_parts as mech  # noqa: E402
from blender_parts import OUT  # noqa: E402


def cube(p, low, high):
    p.box("steel", low, high, 0)


def left(p):
    """What a part holds after a cut that did not raise. Edges are matched by exact position: the faces on both sides of a cut edge
    must work out the same point, not two points a rounding apart. Faces without area, such as those of a lathe's ends that are not
    rounded, are left out."""
    points, _, faces = p.surfaces["steel"]
    key = [tuple(q) for q in points]
    faces = [f for f in faces if len({key[i] for i in f}) > 2]
    edges = {}
    volume = 0.0
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1]):
            edges[key[a], key[b]] = edges.get((key[a], key[b]), 0) + 1
        a = mech.Vector(points[f[0]])
        for b, c in zip(f[1:], f[2:]):
            volume += a.dot(mech.Vector(points[b]).cross(mech.Vector(points[c]))) / 6
    closed = all(n == 1 and edges.get((b, a)) == 1 for (a, b), n in edges.items())
    return {"pieces": len(p.pieces("steel")), "closed": closed, "volume": volume}


def bow_tie(p):
    """A loft along x whose outline crosses itself; one lobe much larger, so that the section's area is not zero."""
    tie = [(0, 0), (0.6, 0.6), (0.6, 0), (0, 0.1)]
    p.loft("steel", [(-0.5, y, z) for y, z in tie], [(0.5, y, z) for y, z in tie], 0)


def slanted(p):
    """A skewed loft whose cut edges, worked out from one end and then from the other, land on points a rounding apart. Rounder
    figures land on the same points either way, and test nothing."""
    outline = ((0, 0), (0.38120685437784985, 0.04478274870593495), (0.22131027354536173, 0.3469743990317843),
               (0.03354988781294496, 0.4571939978137046))
    p.loft("steel", [(-0.37, y, z) for y, z in outline], [(0.53, y + 0.06789216057608838, z - 0.07674541696434233) for y, z in outline], 0)


def tube(p):
    p.lathe("steel", (-0.5, 0, 0), (1, 0, 0), [(0, 0.2), (1, 0.2), (1, 0.3), (0, 0.3)], 12, 0, ring=True)


def without_top(p):
    """A cube with its +y face taken out."""
    cube(p, (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5))
    points, normals, faces = p.surfaces["steel"]
    p.surfaces["steel"] = (points, normals, [f for f in faces if not all(abs(points[i][1] - 0.5) < 1e-9 for i in f)])


CASES = {
    "a cube cut through its middle": (lambda p: cube(p, (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5)), 0.0),
    "a slanted box cut off centre": (slanted, 0.04237766627138498),
    "a cube with a corner 1e-8 m from the cut": (lambda p: cube(p, (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5)), 0.5 - mech.CUT_STEP - 1e-8),
    "a cube with a corner 1.5e-5 m from the cut": (lambda p: cube(p, (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5)), 0.5 - mech.CUT_STEP - 1.5e-5),
    "a cube with a corner 3e-5 m from the cut": (lambda p: cube(p, (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5)), 0.5 - mech.CUT_STEP - 3e-5),
    "an L-shaped prism cut through one arm": (lambda p: p.prism("steel", "y", [(0, 0), (1, 0), (1, 0.3), (0.3, 0.3), (0.3, 1), (0, 1)], -0.5, 0.5, 0), 0.6),
    "a lathe that is not rounded, cut along its axis": (lambda p: p.lathe("steel", (0, -0.5, 0), (0, 1, 0), [(0, 0), (0, 0.3), (1, 0.3), (1, 0)], 12, 0), 0.0),
    "a cube with a face missing": (without_top, 0.0),
    "a bow-tie loft": (bow_tie, 0.0),
    "a tube cut across its wall": (tube, 0.0),
    "two cubes that share an edge across the cut": (lambda p: (cube(p, (-0.5, -0.5, 0), (0.5, 0.5, 1)), cube(p, (-0.5, 0.5, -1), (0.5, 1.5, 0))), 0.0),
}

found = {}
for label, (make, at) in CASES.items():
    p = mech.Part()
    make(p)
    try:
        p.cut((1, 0, 0), at, slabs=False)
        found[label] = left(p)
    except ValueError as e:
        found[label] = {"raised": str(e)}
(OUT / "cuts.json").write_text(json.dumps(found, indent=1))
