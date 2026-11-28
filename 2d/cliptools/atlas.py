"""Grid sheet: one row per clip, one column per frame, with a JSON-Hash descriptor carrying Aseprite-style durations and
frameTags. Frame entries and meta use the keys 2d/prototypes/build_atlas.py writes."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from clipio import ClipError
from vendor.comfy_sprite_lab import palette as palettes


def outputs(out_dir, name, with_palette):
    """The paths `build` writes: <name>.png, <name>.json and, with a palette, <name>_indexed.png and <name>_palette.png."""
    out_dir = Path(out_dir)
    paths = [out_dir / f"{name}.png", out_dir / f"{name}.json"]
    if with_palette:
        paths += [out_dir / f"{name}_indexed.png", out_dir / f"{name}_palette.png"]
    return paths


def build(rows, names, out_dir, name, fps, pal=None):
    """rows: lists of equal-size RGBA frames, one list per clip; names: one distinct name per row. Writes `outputs`, and
    creates `out_dir` only once every refusal has passed. Returns the descriptor."""
    if len(names) != len(rows):
        raise ClipError(f"{len(names)} row names for {len(rows)} clips")
    if len(set(names)) != len(names):
        dup = sorted({n for n in names if names.count(n) > 1})
        raise ClipError(f"row names repeat ({', '.join(dup)}); frame keys would collide, so name the rows (--names)")
    ch, cw = rows[0][0].shape[:2]
    ncol = max(len(r) for r in rows)
    sheet = np.zeros((ch * len(rows), cw * ncol, 4), np.uint8)
    frames, tags, k = {}, [], 0
    dur = round(1000 / fps)
    for r, (row, tag) in enumerate(zip(rows, names)):
        first = k
        for c, f in enumerate(row):
            if f.shape[:2] != (ch, cw):
                raise ClipError(f"{tag} frame {c}: {f.shape[1]}x{f.shape[0]} differs from the cell {cw}x{ch}")
            sheet[r * ch:(r + 1) * ch, c * cw:(c + 1) * cw] = f
            frames[f"{tag}_{c}"] = {
                "frame": {"x": c * cw, "y": r * ch, "w": cw, "h": ch},
                "rotated": False, "trimmed": False,
                "spriteSourceSize": {"x": 0, "y": 0, "w": cw, "h": ch},
                "sourceSize": {"w": cw, "h": ch},
                "duration": dur,
            }
            k += 1
        tags.append({"name": tag, "from": first, "to": k - 1, "direction": "forward"})
    descr = {"frames": frames, "meta": {"app": "asset-harness", "image": f"{name}.png", "format": "RGBA8888",
                                        "size": {"w": sheet.shape[1], "h": sheet.shape[0]}, "scale": 1,
                                        "frameTags": tags}}
    if pal is not None:
        op = sheet[..., 3] > 0
        code = lambda c: (c[..., 0].astype(np.int64) << 16) | (c[..., 1].astype(np.int64) << 8) | c[..., 2]
        stray = np.setdiff1d(np.unique(code(sheet[..., :3][op])), code(np.asarray(pal)))
        if len(stray):
            raise ClipError(f"{name}: {len(stray)} colour(s) in the frames are not in the palette, e.g. #{int(stray[0]):06x}; "
                            f"finish the frames with this palette first")
    paths = outputs(out_dir, name, pal is not None)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    Image.fromarray(sheet, "RGBA").save(paths[0])
    paths[1].write_text(json.dumps(descr, indent=1))
    if pal is not None:
        palettes.indexed(sheet, pal).save(paths[2], transparency=0)
        Image.fromarray(np.asarray(pal, np.uint8)[None]).save(paths[3])
    return descr
