"""Clip folders: PNG frames in natural filename order, all the same size."""
import hashlib
import re
from pathlib import Path

import numpy as np
from PIL import Image


class ClipError(Exception):
    """A refusal: the input does not meet a starting condition. The message names what was seen."""


def _natural_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def frame_paths(folder):
    """PNG files in `folder`, natural-sorted (f_2 before f_10). Other files are ignored."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ClipError(f"{folder}: not a folder")
    paths = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".png"),
                   key=lambda p: _natural_key(p.name))
    if not paths:
        raise ClipError(f"{folder}: no PNG frames")
    return paths


def load_clip(folder):
    """(paths, frames): frames as (H, W, 4) uint8 RGBA arrays. Refuses an empty folder and frames of different sizes."""
    paths = frame_paths(folder)
    frames = [np.asarray(Image.open(p).convert("RGBA")).copy() for p in paths]
    size = frames[0].shape[:2]
    for p, f in zip(paths, frames):
        if f.shape[:2] != size:
            raise ClipError(f"{p}: size {f.shape[1]}x{f.shape[0]} differs from {paths[0].name}'s {size[1]}x{size[0]}")
    return paths, frames


def is_matted(frames):
    """True when any frame has a transparent pixel: the clip has been matted already."""
    return any((f[..., 3] < 255).any() for f in frames)


def save_frames(frames, folder, names=None):
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    names = names or [f"f_{i:04d}.png" for i in range(len(frames))]
    for f, n in zip(frames, names):
        Image.fromarray(f, "RGBA").save(folder / n)
    return folder


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
