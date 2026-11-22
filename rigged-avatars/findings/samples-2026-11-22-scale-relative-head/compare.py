"""Scenario 1: the default head before and after WI 1529, from the two evidence files."""
import json, re, sys
a, b = (json.load(open(p)) for p in sys.argv[1:3])
fig = lambda e: {m.group(1): float(re.match(r"([\d.]+) mm", r["detail"]).group(1))
                 for r in e["checks"] if (m := re.match(r"authored morph (\w+) reaches", r["check"]))}
fa, fb = fig(a), fig(b)
bad = [n for n in fa if abs(fa[n] - fb.get(n, -99)) > 0.01]
print("morphs compared:", len(fa), "differ >0.01 mm:", bad)
print("checks:", a["summary"], "->", b["summary"])
print("check names equal:", [r["check"] for r in a["checks"]] == [r["check"] for r in b["checks"]])
print("details equal:", sum(x["detail"] == y["detail"] for x, y in zip(a["checks"], b["checks"])), "of", len(a["checks"]))
print("topology:", a["topology"] == {k: v for k, v in b["topology"].items()}, b.get("resolved"))
want = {"brow_cz": 1.247, "eyeball_r": 0.032, "eyeball_sy": 0.78, "eyeball_depth": 0.107}
got = b.get("resolved", {})
off = {k: got.get(k) for k in want if got.get(k) is None or abs(got[k] - want[k]) > 1e-5}
print("resolved equals the old constants:", not off, off or "")
sys.exit(1 if (bad or off) else 0)
