#!/usr/bin/env python3
"""Cards and slates: the images behind `card` and `slate` shots, drawn with Pillow in DejaVu Sans.

A card is a title (and an optional subtitle) on a dark ground. A slate stands in for a capture the owner
has not recorded yet: amber stripes, the shot id, what to record and for how long, so a draft cut is
watchable end to end before any recording exists. Text that will not fit at the smallest size is
refused, never clipped.

The renderer only ever sees the PNG; it draws no text itself.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = (1920, 1080)
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
REGULAR = FONT_DIR / "DejaVuSans.ttf"
BOLD = FONT_DIR / "DejaVuSans-Bold.ttf"
MARGIN = 160
INK = (240, 240, 236)
GROUND = (22, 24, 30)
SUBTLE = (170, 176, 188)
STRIPE_A, STRIPE_B = (52, 42, 14), (30, 26, 12)
AMBER = (255, 190, 60)


class CardError(ValueError):
    """Card text does not fit. Raised instead of drawing clipped text."""


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def fit(draw: ImageDraw.ImageDraw, text: str, font_path: Path, *, largest: int, smallest: int, width: int,
        max_lines: int) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """The largest size at which `text` wraps into `max_lines` lines no wider than `width`."""
    for size in range(largest, smallest - 1, -4):
        font = ImageFont.truetype(str(font_path), size)
        lines = _wrap(draw, text, font, width)
        if len(lines) <= max_lines and all(draw.textlength(ln, font=font) <= width for ln in lines):
            return font, lines
    raise CardError(f"text does not fit in {max_lines} line(s) at {smallest}px: {text[:60]!r}")


def _block(draw, blocks: list[tuple[ImageFont.FreeTypeFont, list[str], tuple]], gap: int = 28) -> None:
    """Draw text blocks centred as one column in the frame."""
    heights = []
    for font, lines, _ in blocks:
        asc, desc = font.getmetrics()
        heights.append(len(lines) * (asc + desc) + (len(lines) - 1) * 8)
    y = (SIZE[1] - (sum(heights) + gap * (len(blocks) - 1))) // 2
    for (font, lines, colour), h in zip(blocks, heights):
        asc, desc = font.getmetrics()
        for ln in lines:
            x = (SIZE[0] - draw.textlength(ln, font=font)) // 2
            draw.text((x, y), ln, font=font, fill=colour)
            y += asc + desc + 8
        y += gap - 8


def card(title: str, subtitle: str, out: Path) -> Path:
    img = Image.new("RGB", SIZE, GROUND)
    d = ImageDraw.Draw(img)
    width = SIZE[0] - 2 * MARGIN
    blocks = [(*fit(d, title, BOLD, largest=120, smallest=48, width=width, max_lines=2), INK)]
    if subtitle.strip():
        blocks.append((*fit(d, subtitle, REGULAR, largest=56, smallest=28, width=width, max_lines=3), SUBTLE))
    _block(d, blocks)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def slate(shot_id: str, record: str, required: int, slot: float, out: Path) -> Path:
    img = Image.new("RGB", SIZE, STRIPE_B)
    d = ImageDraw.Draw(img)
    for x in range(-SIZE[1], SIZE[0], 120):
        d.polygon([(x, SIZE[1]), (x + 60, SIZE[1]), (x + 60 + SIZE[1], 0), (x + SIZE[1], 0)], fill=STRIPE_A)
    pad = 80
    d.rectangle([MARGIN - pad // 2, 220, SIZE[0] - MARGIN + pad // 2, SIZE[1] - 220], fill=GROUND, outline=AMBER,
                width=6)
    width = SIZE[0] - 2 * MARGIN - pad
    blocks = [(*fit(d, f"CAPTURE {shot_id}", BOLD, largest=96, smallest=40, width=width, max_lines=1), AMBER),
              (*fit(d, record, REGULAR, largest=60, smallest=30, width=width, max_lines=3), INK),
              (*fit(d, f"record at least {required} s  ·  slot {slot:.1f} s", REGULAR, largest=44, smallest=28,
                    width=width, max_lines=1), SUBTLE)]
    _block(d, blocks)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def render_cards(manifest: dict, run_dir: Path) -> list[Path]:
    """Draw every card and slate the manifest names, at the paths it names."""
    made = []
    for s in manifest["shots"]:
        c = s.get("card")
        if not c:
            continue
        out = run_dir / s["asset"]
        if c.get("slate"):
            made.append(slate(c["id"], c["record"], c["required"], c["slot"], out))
        else:
            made.append(card(c["title"], c.get("subtitle", ""), out))
    return made
