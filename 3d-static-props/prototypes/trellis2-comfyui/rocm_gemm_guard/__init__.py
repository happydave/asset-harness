"""ROCm GEMM guard for the TRELLIS.2 shape decoder (asset-harness WI 1741, from WI 1613; the chunk, WI 3334).

On torch 2.10.0+rocm7.2.4 / gfx1201 a product of many rows leaves the rows past a limit unwritten. At the widths of the
decoder's per-voxel heads (`SparseLinear(C, 8)`, `SparseLinear(C, 7)`) the limit is 2^20 rows in fp16 and bf16, and 2^19
in fp32. The heads pass it at a million voxels and the mesh comes out wrong: NaN at fp16, silently different at fp32. A
chunk of 2^19 rows is right in all three precisions. The ConvNeXt blocks' wider layers (`mlp`, 128 to 512 and back) are
also wrong past 2^19 and 2^20 rows in fp32, and past 2^22, 512 to 128, in fp16 and bf16. Those take at most 2^21 rows.

A ComfyUI custom-node package that registers no nodes: at import it replaces `comfy.ldm.trellis2.vae.SparseLinear` with a
factory whose modules apply their forward in row chunks, and `SparseConvNeXtBlock3d` with one whose `mlp` does so too.
Active on HIP builds (`torch.version.hip`) or when ROCM_GEMM_GUARD=1; ROCM_GEMM_GUARD=0 switches it off. Install by
copying this directory into the checkout's `custom_nodes/`.
"""
import logging
import os

import torch

CHUNK = 1 << 19
WIDE_CHUNK = 1 << 21  # the ConvNeXt blocks' mlp in fp16 and bf16
_ENV = "ROCM_GEMM_GUARD"
_log = logging.getLogger("rocm_gemm_guard")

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


def chunked_forward(module, orig_forward, chunk=CHUNK):
    """A forward for a SparseLinear-built module that never hands more than `chunk` rows to one GEMM.

    The module's input is a sparse tensor (`.feats`, `.replace`) or a plain tensor; the original
    forward is what runs on each slice, so the arithmetic is the module's own.
    """
    def forward(inp):
        feats = inp.feats if hasattr(inp, "feats") else inp
        if feats.shape[0] <= chunk:
            return orig_forward(inp)
        parts = []
        for s in range(0, feats.shape[0], chunk):
            piece = inp.replace(feats[s:s + chunk]) if hasattr(inp, "feats") else feats[s:s + chunk]
            out = orig_forward(piece)
            parts.append(out.feats if hasattr(out, "feats") else out)
        joined = torch.cat(parts, dim=0)
        return inp.replace(joined) if hasattr(inp, "feats") else joined
    return forward


def guard_factory(original):
    """Wrap a SparseLinear-style factory so every module it builds forwards in chunks."""
    def factory(*args, **kwargs):
        module = original(*args, **kwargs)
        module.forward = chunked_forward(module, module.forward)
        module.rocm_gemm_guard = CHUNK
        return module
    factory.rocm_gemm_guard_original = original
    factory.rocm_gemm_guard = CHUNK
    return factory


def by_precision(fp32, others):
    """`fp32` for fp32 rows, `others` for any other precision."""
    def forward(rows):
        return (fp32 if rows.dtype == torch.float32 else others)(rows)
    return forward


def block_factory(original):
    """Wrap the ConvNeXt block's class so that every block's `mlp` takes its rows in chunks."""
    def factory(*args, **kwargs):
        block = original(*args, **kwargs)
        mlp = getattr(block, "mlp", None)
        if mlp is None:
            _log.warning("rocm_gemm_guard: a SparseConvNeXtBlock3d has no mlp; its layers are not guarded")
        else:
            mlp.forward = by_precision(chunked_forward(mlp, mlp.forward), chunked_forward(mlp, mlp.forward, WIDE_CHUNK))
        return block
    factory.rocm_gemm_guard_original = original
    factory.rocm_gemm_guard = (CHUNK, WIDE_CHUNK)
    return factory


def install(vae_module=None) -> bool:
    """Replace `vae_module.SparseLinear`, and `SparseConvNeXtBlock3d` where there is one; idempotent. Returns whether
    `SparseLinear` is guarded."""
    if vae_module is None:
        import comfy.ldm.trellis2.vae as vae_module  # noqa: PLC0415
    current = getattr(vae_module, "SparseLinear", None)
    if current is None:
        _log.warning("rocm_gemm_guard: comfy.ldm.trellis2.vae has no SparseLinear; nothing installed")
        return False
    if getattr(current, "rocm_gemm_guard_original", None) is None:
        vae_module.SparseLinear = guard_factory(current)
    block = getattr(vae_module, "SparseConvNeXtBlock3d", None)
    if block is None:
        _log.warning("rocm_gemm_guard: comfy.ldm.trellis2.vae has no SparseConvNeXtBlock3d; its layers are not guarded")
    elif getattr(block, "rocm_gemm_guard_original", None) is None:
        vae_module.SparseConvNeXtBlock3d = block_factory(block)
        _log.info("rocm_gemm_guard: SparseConvNeXtBlock3d's rows run in %d-row chunks in fp32, %d in other precisions", CHUNK, WIDE_CHUNK)
    return True


if wanted():
    try:
        installed = install()
    except ImportError as why:
        installed = False   # imported outside ComfyUI (the unit test); install() is called explicitly there
        _log.warning("rocm_gemm_guard: cannot import comfy.ldm.trellis2.vae (%s); nothing installed", why)
    if installed:
        _log.info("rocm_gemm_guard: active — TRELLIS.2 SparseLinear layers run in %d-row chunks", CHUNK)
else:
    _log.info("rocm_gemm_guard: inactive (not a HIP build, or %s=0)", _ENV)
