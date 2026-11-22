"""Labelled comparison sheet: rows = heads, columns = shots."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
S = Path(sys.argv[1]); out = Path(sys.argv[2])
rows = [("default", S / "new_default/previews"), ("Z-Anime, brow set", S / "runs/zanime_brow-full/previews"),
        ("Z-Anime, brow derived", S / "runs/zanime_derived-full/previews"), ("small features", S / "runs/small-full/previews")]
cols = ["neutral", "blink", "jawOpen", "smile", "surprised", "angry"]
T, L, H = 300, 210, 40
font = ImageFont.load_default(size=22) if hasattr(ImageFont, "load_default") else None
img = Image.new("RGB", (L + T * len(cols), H + T * len(rows)), "white")
d = ImageDraw.Draw(img)
for j, c in enumerate(cols):
    d.text((L + j * T + 10, 8), c, fill="black", font=font)
for i, (name, p) in enumerate(rows):
    d.text((8, H + i * T + T // 2 - 12), name, fill="black", font=font)
    for j, c in enumerate(cols):
        f = p / f"{c}.png"
        if f.is_file():
            img.paste(Image.open(f).convert("RGB").resize((T, T)), (L + j * T, H + i * T))
img.save(out); print(out, img.size)
