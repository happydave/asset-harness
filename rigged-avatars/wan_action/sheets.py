"""WI 2839 spike: a contact sheet (every third frame), a small GIF and an mp4 from a folder of PNG frames.

    sheets.py DIR OUT_STEM [--label TEXT] [--every 3] [--cols 14] [--mp4]

Writes OUT_STEM_sheet.png (frames scaled to 120 px wide, numbered), OUT_STEM.gif (240 px wide, every second frame at
8 fps, so real time), and with --mp4 OUT_STEM.mp4 (H.264, crf 20, 16 fps, every frame).
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", type=Path)
    ap.add_argument("stem")
    ap.add_argument("--label", default="")
    ap.add_argument("--every", type=int, default=3)
    ap.add_argument("--cols", type=int, default=14)
    ap.add_argument("--mp4", action="store_true")
    a = ap.parse_args()
    frames = sorted(a.dir.glob("*.png"))
    first = Image.open(frames[0])
    tw = 120
    th = round(first.height * tw / first.width)
    pick = list(range(0, len(frames), a.every))
    rows = -(-len(pick) // a.cols)
    head = 18 if a.label else 0
    sheet = Image.new("RGB", (tw * a.cols, th * rows + head), "white")
    d = ImageDraw.Draw(sheet)
    if a.label:
        d.text((4, 3), a.label, fill="black")
    for n, i in enumerate(pick):
        im = Image.open(frames[i]).convert("RGB").resize((tw, th), Image.LANCZOS)
        x, y = (n % a.cols) * tw, head + (n // a.cols) * th
        sheet.paste(im, (x, y))
        d.text((x + 3, y + 2), str(i), fill="white")
    sheet.save(f"{a.stem}_sheet.png")
    gw = 240
    gh = round(first.height * gw / first.width)
    gif = [Image.open(f).convert("RGB").resize((gw, gh), Image.LANCZOS) for f in frames[::2]]
    gif[0].save(f"{a.stem}.gif", save_all=True, append_images=gif[1:], duration=125, loop=0)
    if a.mp4:
        with tempfile.TemporaryDirectory() as tmp:
            for n, f in enumerate(frames):
                (Path(tmp) / f"f_{n:04d}.png").symlink_to(f.resolve())
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "16", "-i", str(Path(tmp) / "f_%04d.png"),
                            "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", f"{a.stem}.mp4"], check=True)


if __name__ == "__main__":
    main()
