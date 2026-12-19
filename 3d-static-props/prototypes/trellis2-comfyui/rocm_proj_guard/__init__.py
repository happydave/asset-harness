"""ROCm guard for Pixal3D's projection of voxels into the image (asset-harness WI 3334).

On torch 2.10.0+rocm7.2.4 / gfx1201 an fp32 product of more than 2^19 rows leaves the rows from 2^19 on as the memory held
them. Pixal3D makes two with a row for each sparse voxel, in `comfy.ldm.trellis2.model`: `_coords_to_proj_world` turns the
voxels into world points and `_project_points_to_image` puts those on the image. At target 1536 there can be 884,736
voxels. A voxel past the limit takes its features from the wrong place in the picture, and often no NaN shows it.

A ComfyUI custom-node package that registers no nodes: at import it replaces both functions with ones that hand the
original at most 2^19 voxels at a time. The voxels must come as the first positional argument, as every caller in v0.37.2
passes them. Active on HIP builds (`torch.version.hip`) or when ROCM_PROJ_GUARD=1;
ROCM_PROJ_GUARD=0 switches it off. Install by copying this directory into the checkout's `custom_nodes/`.

`_dense_grid_proj_world`, the third such product, is left alone: its one caller asks for 16^3 rows.
"""
import functools
import importlib
import logging
import os

import torch

CHUNK = 1 << 19
MODULE = "comfy.ldm.trellis2.model"
# Each function's name, and the dimension of its first argument and of every result that counts voxels.
FUNCTIONS = {"_coords_to_proj_world": 0, "_project_points_to_image": 1}
_ENV = "ROCM_PROJ_GUARD"
_log = logging.getLogger("rocm_proj_guard")

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}


def wanted() -> bool:
    """Whether the guard should be active for this process."""
    flag = os.environ.get(_ENV)
    if flag == "0":
        return False
    if flag == "1":
        return True
    return bool(getattr(torch.version, "hip", None))


def split_voxels(original, dim, chunk=CHUNK):
    """`original`, given at most `chunk` voxels of its first argument at a time, with each result joined in order."""
    @functools.wraps(original)
    def call(voxels, /, *args, **kwargs):
        if voxels.shape[dim] <= chunk:
            return original(voxels, *args, **kwargs)
        parts = [original(piece, *args, **kwargs) for piece in voxels.split(chunk, dim)]
        return tuple(torch.cat(part, dim) for part in zip(*parts))
    call.rocm_proj_guard_original = original
    return call


def install(module=None) -> bool:
    """Guard both functions; idempotent. False, with nothing changed, when the module lacks one."""
    if module is None:
        module = importlib.import_module(MODULE)
    missing = [name for name in FUNCTIONS if not callable(getattr(module, name, None))]
    if missing:
        _log.warning("rocm_proj_guard: %s has no %s; nothing installed", MODULE, " or ".join(missing))
        return False
    for name, dim in FUNCTIONS.items():
        current = getattr(module, name)
        if not hasattr(current, "rocm_proj_guard_original"):
            setattr(module, name, split_voxels(current, dim))
    return True


if wanted():
    try:
        installed = install()
    except ImportError as why:
        installed = False
        _log.warning("rocm_proj_guard: cannot import %s (%s); nothing installed", MODULE, why)
    if installed:
        _log.info("rocm_proj_guard: active — Pixal3D projects at most %d voxels per call", CHUNK)
else:
    _log.info("rocm_proj_guard: inactive (not a HIP build, or %s=0)", _ENV)
