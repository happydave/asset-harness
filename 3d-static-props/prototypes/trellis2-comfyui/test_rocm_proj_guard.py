#!/usr/bin/env python3
"""Tests for rocm_proj_guard, CPU only, plain `python3 test_rocm_proj_guard.py`, no pytest. Needs torch.

The module is a stand-in whose two functions have the shapes of Pixal3D's, and record the voxels of each call."""
import importlib
import logging
import os
import sys
import types
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["ROCM_PROJ_GUARD"] = "0"
import rocm_proj_guard as G  # noqa: E402

LIMIT = 524_288  # written out, so that a changed CHUNK fails here
FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def module(calls):
    def world(coords, resolution, mesh_scale=1.0):
        calls.append(("world", coords.shape[0], resolution, mesh_scale))
        return coords[:, 1:].float() * mesh_scale / resolution, coords[:, 0].long()

    def image(points_world, transform_matrix, camera_angle_x, resolution):
        calls.append(("image", points_world.shape[1], camera_angle_x, resolution))
        depth = points_world.sum(-1)
        return points_world[..., :2] * resolution, depth, depth > 3
    return types.SimpleNamespace(_coords_to_proj_world=world, _project_points_to_image=image)


def same(a, b):
    return isinstance(a, tuple) and len(a) == len(b) and all(
        torch.equal(x, y) and x.dtype == y.dtype for x, y in zip(a, b))


calls = []
plain, guarded = module([]), module(calls)
check("install guards both functions", G.install(guarded) and all(
    hasattr(getattr(guarded, name), "rocm_proj_guard_original") for name in ("_coords_to_proj_world", "_project_points_to_image")))
first = guarded._coords_to_proj_world, guarded._project_points_to_image
check("install is idempotent", G.install(guarded) and first == (guarded._coords_to_proj_world, guarded._project_points_to_image))

for n, pieces in ((LIMIT - 1, [LIMIT - 1]), (LIMIT, [LIMIT]), (LIMIT + 1, [LIMIT, 1]), (2 * LIMIT + 7, [LIMIT, LIMIT, 7])):
    coords = torch.randint(0, 96, (n, 4), dtype=torch.int32)
    points = torch.rand(2, n, 3)
    calls.clear()
    out = guarded._coords_to_proj_world(coords, 96, mesh_scale=1.25)
    check(f"{n} voxels to world points: calls of {pieces}, the other arguments passed on",
          calls == [("world", p, 96, 1.25) for p in pieces], calls)
    check(f"{n} voxels to world points: the plain result", same(out, plain._coords_to_proj_world(coords, 96, 1.25)))
    calls.clear()
    out = guarded._project_points_to_image(points, None, 0.7, 1024)
    check(f"{n} points of two views to the image: calls of {pieces}", calls == [("image", p, 0.7, 1024) for p in pieces], calls)
    check(f"{n} points of two views to the image: the plain result", same(out, plain._project_points_to_image(points, None, 0.7, 1024)))

half = module([])
del half._project_points_to_image
before = half._coords_to_proj_world
heard = []
G._log.warning = lambda text, *values: heard.append(text % values)
check("a module without one of them is left as it was, with a warning that names it", G.install(half) is False
      and half._coords_to_proj_world is before and len(heard) == 1 and "_project_points_to_image" in heard[0], heard)
os.environ["ROCM_PROJ_GUARD"] = "1"
heard.clear()
logging.getLogger("rocm_proj_guard").warning = lambda text, *values: heard.append(text % values)
importlib.reload(G)
check("loaded where Pixal3D cannot be imported: a warning", len(heard) == 1 and "cannot import" in heard[0], heard)

hip = torch.version.hip
for flag, build, want in (("0", "7.2", False), ("1", None, True), (None, "7.2", True), (None, None, False)):
    os.environ.pop("ROCM_PROJ_GUARD", None)
    if flag is not None:
        os.environ["ROCM_PROJ_GUARD"] = flag
    torch.version.hip = build
    check(f"wanted with ROCM_PROJ_GUARD={flag} on {'a HIP' if build else 'another'} build: {want}", G.wanted() is want)
torch.version.hip = hip

print(f"{len(FAILS)} failed" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
