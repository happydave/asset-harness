#!/usr/bin/env python3
"""No narrated-video module may share a name with anything importable from music-video/prototypes,
and the renderer imports no pipeline stage.

nv_render.py puts that folder on sys.path to import music-video's `render`, which itself does
`import manifest`; a same-named module here would shadow it or be shadowed. Plain `python3 test_nv_names.py`.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MV = HERE.parent.parent / "music-video" / "prototypes"


def importable(folder: Path) -> set[str]:
    names = {p.stem for p in folder.glob("*.py")}
    # a folder holding Python files imports as a namespace package; a data folder (inputs/) does not matter
    names |= {p.name for p in folder.iterdir()
              if p.is_dir() and not p.name.startswith((".", "__")) and any(p.glob("*.py"))}
    return names


def imports(path: Path) -> set[str]:
    import ast
    tree = ast.parse(path.read_text())
    return ({a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            | {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module})


def main():
    # the renderer is a pure function of the manifest: it imports no stage that makes one
    stages = {"nv_script", "nv_voices", "nv_align", "nv_layout", "nv_cards", "nv_driver", "narrate",
              "generate_song", "comfy_client"}   # the renderer generates nothing: no bed, no model call
    leaked = sorted(imports(HERE / "nv_render.py") & stages)
    ok_pure = not leaked and "render" in imports(HERE / "nv_render.py")
    print(f"  {'ok  ' if ok_pure else 'FAIL'} nv_render imports no pipeline stage" + (f" ({leaked})" if leaked else ""))
    ours, theirs = importable(HERE), importable(MV)
    clash = sorted(ours & theirs)
    ok = bool(ours) and "render" in theirs and "manifest" in theirs and not clash
    print(f"  {'ok  ' if ok else 'FAIL'} no narrated module shares a name with music-video's "
          f"({len(ours)} ours, {len(theirs)} theirs" + (f"; clash: {clash})" if clash else ")"))
    print()
    if not (ok and ok_pure):
        print("FAILED: " + ", ".join(n for n, good in (("module names", ok), ("renderer purity", ok_pure)) if not good))
        sys.exit(1)
    print("all name checks passed")


if __name__ == "__main__":
    main()
