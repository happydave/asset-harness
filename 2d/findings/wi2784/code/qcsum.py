#!/usr/bin/env python3
"""One line of cliptools run results: period, picked frames, and each QC metric's value and status.  qcsum.py report.json..."""
import json
import sys

for p in sys.argv[1:]:
    r = json.load(open(p))
    c, q = r["cycle"], r["qc"]
    def v(k):
        m = q.get(k, {})
        x = m.get("value")
        if isinstance(x, dict):
            x = x.get("mean", x)
        return f"{x:.4f}" if isinstance(x, (int, float)) else str(x)
    print(p, "| period", c.get("period"), "| picks", c.get("picks", c.get("picked")), "| wobble", v("scale_wobble"),
          "| foot_slide", v("foot_slide"), "| absent", v("absent_colours"), "| flicker", v("flicker"))
