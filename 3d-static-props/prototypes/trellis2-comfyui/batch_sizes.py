#!/usr/bin/env python3
"""The largest batch of matrices each listed module hands to a batched product (WI 3284). Runs in the ComfyUI container on
the CPU, with no GPU and no model files: weights are random, since a batch depends only on shapes.

    cd /opt/comfyui && python /opt/lane/batch_sizes.py

A torch dispatch mode sees every product after torch has chosen how to carry it out, so it also catches a product that
only becomes a batch because its input is not contiguous. It first checks itself on batches of 7, and exits 1 if one is
missed. An attention call counts as batch x heads, which is what it is when torch carries it out with bmm.
"""
import math
import sys

sys.path.insert(0, "/opt/comfyui")
sys.argv = [sys.argv[0], "--cpu", "--use-pytorch-cross-attention"]

import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from torch.utils._python_dispatch import TorchDispatchMode  # noqa: E402

import comfy.options  # noqa: E402
comfy.options.enable_args_parsing()
import comfy.ldm.audio.vae_sa3 as vae_sa3  # noqa: E402
import comfy.ops  # noqa: E402
from comfy.background_removal.birefnet import BiRefNet  # noqa: E402
from comfy.image_encoders.naf import NAF  # noqa: E402
from comfy_kitchen.tensor.int8_utils import _build_hadamard, _rotate_activation  # noqa: E402


class Record(TorchDispatchMode):
    def __init__(self):
        super().__init__()
        self.seen = {}

    def __torch_dispatch__(self, func, types, args=(), kwargs=None):
        name = func.name().removeprefix("aten::")
        shapes = [tuple(x.shape) for x in args if torch.is_tensor(x)]
        if name.startswith(("bmm", "baddbmm")):
            self.note(shapes[-1][0], name, shapes)
        elif "dot_product" in name:
            self.note(math.prod(shapes[0][:-2]), name, shapes)
        return func(*args, **(kwargs or {}))

    def note(self, batch, name, shapes):
        if batch > self.seen.get(name, (0,))[0]:
            self.seen[name] = batch, shapes


def record(run):
    with torch.no_grad(), Record() as mode:
        run()
    return mode.seen


def largest(seen):
    return max((batch for batch, _ in seen.values()), default=0)


def say(*parts):
    print(*parts, sep="\t", flush=True)


def naf(size):
    model = NAF(operations=comfy.ops.manual_cast).eval()
    # 256 feature channels, not the encoder's 1,024: they only set how many products are made, each of one batch.
    return lambda: model(torch.rand(1, 3, size, size), torch.rand(1, 256, size // 16, size // 16), (size, size))


def stable_audio(**config):
    model = vae_sa3.SA3AudioVAE(**config).eval()
    return lambda: model.decode(torch.rand(1, 256, math.ceil(12 * 44100 / 4096)))


def rotation(contiguous):
    tokens, width, group = 44_586, 1024, 256
    x = torch.rand(tokens, width) if contiguous else torch.rand(width, tokens).t()
    return lambda: _rotate_activation(x, _build_hadamard(group), group)


CONTROLS = {
    "bmm": lambda: torch.bmm(torch.ones(7, 2, 3), torch.ones(7, 3, 2)),
    "N-D by 2-D matmul, transposed input": lambda: torch.ones(3, 7, 5).transpose(0, 1) @ torch.ones(5, 5),
    "2-D by N-D matmul": lambda: torch.ones(4, 3) @ torch.ones(7, 3, 5),
    "linear, transposed input": lambda: F.linear(torch.ones(3, 7, 5).transpose(0, 1), torch.ones(6, 5), torch.ones(6)),
}
MODULES = {
    "qem_decimate's einsum, 100,000 edges": lambda: lambda: torch.einsum(
        "ei,eij,ej->e", torch.rand(100_000, 4), torch.rand(100_000, 4, 4), torch.rand(100_000, 4)),
    "NAF to 512 x 512": lambda: naf(512),
    "NAF to 1024 x 1024": lambda: naf(1024),
    # The backbone alone: the decoder has no matrix product, and its deformable convolution reads out of bounds on random weights.
    "BiRefNet's backbone at 1024": lambda: (lambda model: lambda: model.bb(torch.rand(1, 3, 1024, 1024)))(
        BiRefNet(dtype=torch.float32, device="cpu", operations=comfy.ops.manual_cast).eval()),
    "Stable Audio 3 VAE, 12 s, large": lambda: stable_audio(
        channels=256, transformer_depths=12, sinusoidal_blocks=8, sliding_window=[1, 1], decoder_conv_mapping=False,
        chunk_size=128, chunk_midpoint_shift=False),
    "Stable Audio 3 VAE, 12 s, small": lambda: stable_audio(
        channels=128, transformer_depths=6, sinusoidal_blocks=0, sliding_window=None, decoder_conv_mapping=True,
        chunk_size=32, chunk_midpoint_shift=True),
    "int8 rotation, 44,586 tokens": lambda: rotation(True),
    "int8 rotation, 44,586 tokens, transposed input": lambda: rotation(False),
    "video_fit, 49 frames x 400 tracks": lambda: lambda: torch.rand(49, 400, 3, 3) @ torch.rand(1, 400, 3, 1),
}

say("torch", torch.__version__)
missed = [name for name, run in CONTROLS.items() if largest(record(run)) != 7]
if missed:
    sys.exit(f"control batches of 7 not recorded: {missed}")
say("controls", "four batches of 7, each recorded")
say("module", "largest batch", "by operation")
for name, build in MODULES.items():
    seen = record(build())
    say(name, largest(seen), "; ".join(f"{op} {batch} {shapes}" for op, (batch, shapes) in seen.items()) or "no batched product")
