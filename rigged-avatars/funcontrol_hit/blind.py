"""WI 2850 spike: copy contact sheets under shuffled codes for a blind read, and write the key.

    blind.py OUT_DIR SHEET.png...   (seed 2850; codes Z01, Z02, ...)
"""
import json
import random
import shutil
import sys
from pathlib import Path


def main():
    out = Path(sys.argv[1])
    sheets = [Path(p) for p in sys.argv[2:]]
    out.mkdir(parents=True, exist_ok=True)
    order = list(range(len(sheets)))
    random.Random(2850).shuffle(order)
    key = {}
    for n, i in enumerate(order, 1):
        code = f"Z{n:02d}"
        shutil.copy(sheets[i], out / f"{code}.png")
        key[code] = sheets[i].stem
    (out / "key.json").write_text(json.dumps(key, indent=1))
    print(f"{len(key)} sheets coded in {out}")


if __name__ == "__main__":
    main()
