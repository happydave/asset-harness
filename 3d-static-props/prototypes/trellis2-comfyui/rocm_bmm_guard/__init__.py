"""ROCm batched-product guard for ComfyUI's mesh decimation (asset-harness WI 3278).

On torch 2.10.0+rocm7.2.4 / gfx1201 a single-precision batched matrix product of more than 65,536 matrices writes the
first 65,536 results and leaves the rest as the memory held them. `qem_decimate` prices every edge collapse with
`torch.einsum("ei,eij,ej->e", ...)` over millions of edges, so most costs are garbage and the wrong edges collapse:
the mesh comes out pitted. `remesh`'s QEF branch has the same form.

A ComfyUI custom-node package that registers no nodes: at import it gives `qem_decimate` and `remesh` a `torch` whose
`einsum` makes such a call in runs of at most 65,536 along its leading index. Every other name is torch's own. Active
on HIP builds (`torch.version.hip`) or when ROCM_BMM_GUARD=1; ROCM_BMM_GUARD=0 switches it off. Install by copying this
directory into the checkout's `custom_nodes/`.
"""
import importlib
import logging
import os

import torch

CHUNK = 1 << 16
MODULES = ("comfy_extras.mesh3d.postprocess.qem_decimate", "comfy_extras.mesh3d.postprocess.remesh")
_ENV = "ROCM_BMM_GUARD"
_log = logging.getLogger("rocm_bmm_guard")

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


def batch_size(form, operands, chunk=CHUNK):
    """The size of the index to split on, or None when the call goes to einsum unchanged.

    Splits only an explicit form (`->`, no `...`) whose output's first index leads every operand once, that sums at
    least one index, over tensors whose first dimensions are all that size and larger than `chunk`.
    """
    if not isinstance(form, str) or "->" not in form or "..." in form:
        return None
    inputs, output = form.replace(" ", "").split("->")
    parts = inputs.split(",")
    if not output or len(parts) != len(operands) or not all(torch.is_tensor(x) for x in operands):
        return None
    lead = output[0]
    if lead in output[1:] or any(not p or p[0] != lead or lead in p[1:] for p in parts):
        return None
    if not set("".join(parts)) - set(output):
        return None
    sizes = {x.shape[0] if x.dim() else None for x in operands}
    if len(sizes) != 1:
        return None
    size = sizes.pop()
    return size if size is not None and size > chunk else None


def split_einsum(einsum, chunk=CHUNK):
    """An einsum that hands `einsum` at most `chunk` matrices per call, joining the pieces in order."""
    def call(form, *operands):
        size = batch_size(form, operands, chunk)
        if size is None:
            return einsum(form, *operands)
        return torch.cat([einsum(form, *(x[s:s + chunk] for x in operands)) for s in range(0, size, chunk)])
    call.rocm_bmm_guard_original = einsum
    return call


class GuardedTorch:
    """Stands in for `torch` inside one module: einsum is split, every other name is torch's."""
    rocm_bmm_guard = CHUNK

    def __init__(self, einsum):
        self.einsum = einsum

    def __getattr__(self, name):
        return getattr(torch, name)


def install(modules=MODULES, importer=importlib.import_module) -> dict:
    """Guard each module's `torch`; idempotent. Returns {module name: guarded}."""
    done = {}
    for name in modules:
        try:
            module = importer(name)
        except ImportError as why:
            _log.warning("rocm_bmm_guard: cannot import %s (%s); not guarded", name, why)
            done[name] = False
            continue
        current = getattr(module, "torch", None)
        if current is None:
            _log.warning("rocm_bmm_guard: %s has no torch name; not guarded", name)
            done[name] = False
        elif getattr(current, "rocm_bmm_guard", None):
            done[name] = True
        else:
            module.torch = GuardedTorch(split_einsum(torch.einsum))
            done[name] = True
    return done


if wanted():
    guarded = [name.rsplit(".", 1)[1] for name, ok in install().items() if ok]
    if guarded:
        _log.info("rocm_bmm_guard: active — einsum in %s runs at most %d matrices per call",
                  ", ".join(guarded), CHUNK)
    else:
        _log.warning("rocm_bmm_guard: wanted, but no module could be guarded")
else:
    _log.info("rocm_bmm_guard: inactive (not a HIP build, or %s=0)", _ENV)
