"""A local HTML gallery of every .png, .gif, .webm and .mp4 new or changed since a commit (plain python3).

Run from anywhere inside the repo:

    python3 tools/media_gallery.py ca6311f
    python3 tools/media_gallery.py            # since the upstream branch: what a push would carry
    python3 tools/media_gallery.py --ignored rigged-avatars/wan_action   # plus ignored media there

Writes tmp/media-gallery.html (gitignored), which references the files in place. Open it in a
browser to eyeball the media before pushing.

A file is listed when it was added or modified between COMMIT and the working tree: in commits
since COMMIT, staged, unstaged, or untracked and not ignored. Ignored files are left out, since a
push never carries them, unless a folder is named with --ignored: then the ignored media under it
are listed too, marked "ignored", whatever their age (*.mp4 is ignored repo-wide). Deleted files are
left out, since there is nothing to show.
"""

import argparse
import datetime
import html
import os
import struct
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "tmp" / "media-gallery.html"
EXTS = (".png", ".gif", ".webm", ".mp4")


def git(*args):
    result = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True
    )
    if result.returncode != 0:
        sys.exit(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def null_split(out):
    return [p for p in out.split("\0") if p]


def is_media(path):
    return path.lower().endswith(EXTS)


def collect(commit, ignored_dirs=()):
    """Return {path: state}, state one of committed / uncommitted / untracked / ignored."""
    since_commit = null_split(
        git("diff", "--name-only", "-z", "--no-renames", "--diff-filter=AM", commit, "HEAD", "--")
    )
    since_worktree = null_split(
        git("diff", "--name-only", "-z", "--no-renames", "--diff-filter=AM", commit, "--")
    )
    untracked = null_split(git("ls-files", "-z", "--others", "--exclude-standard"))
    ignored = []
    if ignored_dirs:
        ignored = null_split(
            git("ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", *ignored_dirs)
        )

    found = {}
    committed = set(since_commit)
    for path in since_worktree:
        if is_media(path):
            found[path] = "committed" if path in committed else "uncommitted"
    for path in untracked:
        if is_media(path):
            found[path] = "untracked"
    for path in ignored:
        if is_media(path):
            found[path] = "ignored"
    # A file committed since COMMIT and then deleted in the working tree has nothing to show.
    return {p: s for p, s in found.items() if (ROOT / p).is_file()}


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) == 24 and head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        return struct.unpack(">II", head[16:24])
    return None


def gif_size(path):
    with open(path, "rb") as f:
        head = f.read(10)
    if len(head) == 10 and head[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", head[6:10])
    return None


def human_bytes(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Media since {commit_short}</title>
<style>
:root {{
  --bg: #f6f6f4; --fg: #1d1d1b; --muted: #6b6b66; --card: #ffffff; --line: #deded8;
  --committed: #2f6f3e; --uncommitted: #9a6a00; --untracked: #a33a2a; --ignored: #5b5b8a;
  --chk-a: #ffffff; --chk-b: #e4e4e0;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #161615; --fg: #e8e8e3; --muted: #9a9a93; --card: #20201e; --line: #34342f;
    --committed: #6cc283; --uncommitted: #e0b040; --untracked: #ef7a66; --ignored: #a5a5d6;
    --chk-a: #2a2a27; --chk-b: #3a3a36;
  }}
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--fg);
  font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; }}
header {{ position: sticky; top: 0; z-index: 1; background: var(--bg);
  border-bottom: 1px solid var(--line); padding: 12px 16px; }}
h1 {{ margin: 0 0 4px; font-size: 18px; }}
.meta {{ color: var(--muted); }}
.controls {{ display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 8px; align-items: center; }}
.controls input[type=search] {{ flex: 1 1 240px; padding: 6px 8px; border: 1px solid var(--line);
  border-radius: 6px; background: var(--card); color: var(--fg); }}
main {{ padding: 8px 16px 48px; }}
h2 {{ font-size: 15px; font-family: ui-monospace, monospace; margin: 24px 0 8px;
  overflow-wrap: anywhere; }}
.grid {{ display: grid; gap: 12px;
  grid-template-columns: repeat(auto-fill, minmax(var(--thumb, 260px), 1fr)); }}
.card {{ background: var(--card); border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }}
.media {{ display: flex; align-items: center; justify-content: center; aspect-ratio: 1;
  background: var(--bg); }}
body.checker .media {{ background: repeating-conic-gradient(var(--chk-a) 0 25%, var(--chk-b) 0 50%)
  0 0 / 16px 16px; }}
body.dark .media {{ background: #000; }}
body.light .media {{ background: #fff; }}
.media img, .media video {{ max-width: 100%; max-height: 100%; display: block; }}
body.pixel .media img {{ image-rendering: pixelated; }}
.cap {{ padding: 8px 10px; }}
.name {{ font-family: ui-monospace, monospace; font-size: 12px; overflow-wrap: anywhere; }}
.name a {{ color: inherit; }}
.sub {{ color: var(--muted); font-size: 12px; margin-top: 2px; }}
.state {{ font-weight: 600; }}
.state.committed {{ color: var(--committed); }}
.state.uncommitted {{ color: var(--uncommitted); }}
.state.untracked {{ color: var(--untracked); }}
.state.ignored {{ color: var(--ignored); }}
.hidden {{ display: none; }}
</style>
</head>
<body class="checker">
<header>
  <h1>{count} file(s) new or changed since <code>{commit_short}</code></h1>
  <div class="meta">{commit_subject} &middot; {total} total &middot; {breakdown} &middot; generated {generated}</div>
  <div class="controls">
    <input type="search" id="filter" placeholder="Filter by path">
    <label>Background
      <select id="bg">
        <option value="checker">checker</option><option value="light">white</option>
        <option value="dark">black</option><option value="plain">page</option>
      </select></label>
    <label>Size <input type="range" id="thumb" min="120" max="720" step="20" value="260"></label>
    <label><input type="checkbox" id="pixel"> pixelated</label>
  </div>
</header>
<main>
{sections}
</main>
<script>
const body = document.body;
document.getElementById('bg').addEventListener('change', e => {{
  body.classList.remove('checker', 'light', 'dark', 'plain');
  body.classList.add(e.target.value);
}});
document.getElementById('thumb').addEventListener('input', e => {{
  document.documentElement.style.setProperty('--thumb', e.target.value + 'px');
}});
document.getElementById('pixel').addEventListener('change', e => {{
  body.classList.toggle('pixel', e.target.checked);
}});
document.getElementById('filter').addEventListener('input', e => {{
  const q = e.target.value.toLowerCase();
  document.querySelectorAll('section').forEach(sec => {{
    let shown = 0;
    sec.querySelectorAll('.card').forEach(card => {{
      const hit = card.dataset.path.toLowerCase().includes(q);
      card.classList.toggle('hidden', !hit);
      shown += hit;
    }});
    sec.classList.toggle('hidden', shown === 0);
  }});
}});
// Play clips only while they are on screen, so a long page of video stays responsive.
const seen = new IntersectionObserver(entries => {{
  for (const en of entries) {{
    if (en.isIntersecting) en.target.play().catch(() => {{}});
    else en.target.pause();
  }}
}});
document.querySelectorAll('video').forEach(v => seen.observe(v));
</script>
</body>
</html>
"""


def card(path, state, out_dir):
    full = ROOT / path
    src = quote(Path(os.path.relpath(full, out_dir)).as_posix())
    name = html.escape(Path(path).name)
    size = full.stat().st_size
    details = [human_bytes(size)]
    if path.lower().endswith((".png", ".gif")):
        dims = png_size(full) if path.lower().endswith(".png") else gif_size(full)
        if dims:
            details.insert(0, f"{dims[0]}&times;{dims[1]}")
        media = f'<img src="{src}" alt="{name}" loading="lazy">'
    else:
        media = f'<video src="{src}" muted loop playsinline controls preload="metadata"></video>'
    return (
        f'<div class="card" data-path="{html.escape(path)}">'
        f'<a class="media" href="{src}" target="_blank">{media}</a>'
        f'<div class="cap"><div class="name"><a href="{src}" target="_blank">{name}</a></div>'
        f'<div class="sub"><span class="state {state}">{state}</span> &middot; {" &middot; ".join(details)}</div>'
        f"</div></div>"
    ), size


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "commit", nargs="?", default="@{upstream}",
        help="list media changed since this commit (default: the upstream branch)",
    )
    parser.add_argument(
        "--ignored", action="append", default=[], metavar="DIR",
        help="also list ignored media under DIR (repeatable); a push never carries these",
    )
    parser.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT, help=f"output HTML (default: {DEFAULT_OUT.relative_to(ROOT)})")
    args = parser.parse_args()

    commit = git("rev-parse", "--verify", f"{args.commit}^{{commit}}").strip()
    commit_short = git("rev-parse", "--short", commit).strip()
    commit_subject = git("log", "-1", "--format=%s", commit).strip()

    files = collect(commit, args.ignored)
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    by_dir = {}
    for path in sorted(files):
        by_dir.setdefault(str(Path(path).parent), []).append(path)

    sections, total = [], 0
    for directory, paths in by_dir.items():
        cards = []
        for path in paths:
            markup, size = card(path, files[path], out.parent)
            cards.append(markup)
            total += size
        sections.append(
            f"<section><h2>{html.escape(directory)}/ ({len(paths)})</h2>"
            f'<div class="grid">{"".join(cards)}</div></section>'
        )

    counts = {s: sum(1 for v in files.values() if v == s) for s in ("committed", "uncommitted", "untracked", "ignored")}
    breakdown = ", ".join(f"{n} {s}" for s, n in counts.items() if n) or "nothing found"
    out.write_text(
        PAGE.format(
            commit_short=html.escape(commit_short),
            commit_subject=html.escape(commit_subject),
            count=len(files),
            total=human_bytes(total),
            breakdown=breakdown,
            generated=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            sections="\n".join(sections) or "<p>No .png, .gif, .webm or .mp4 files changed since this commit.</p>",
        ),
        encoding="utf-8",
    )
    print(f"{len(files)} file(s) ({breakdown}), {human_bytes(total)} -> {out}")


if __name__ == "__main__":
    main()
