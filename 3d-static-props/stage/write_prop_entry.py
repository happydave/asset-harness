#!/usr/bin/env python3
"""Write a stage-accepted prop's catalog entry: a contracts `static-prop` document beside its glbs.

    python3 write_prop_entry.py PATH/<stem>.stage.json --id ID [--out DIR]

Writes `<stem>.entry.json` beside the stage's sidecar, or in DIR. The licence and the provenance are
the lane record's, unchanged. Triangle counts and bounds are read from the files themselves. Refuses,
writing nothing and exiting 1 with the reason, when the prop was not accepted, has no lane licence, or
does not match its record. Standard library only.
"""
import argparse
import json
import struct
import sys
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
sys.path.insert(0, str(CONTRACTS))
import contracts_rules  # noqa: E402
import contracts_validator  # noqa: E402

SCHEMA = CONTRACTS / "contracts-4.schema.json"
SUFFIX = ".stage.json"
METRES_PER_YARD = 0.9144
# The frames a collision file may declare, as (up axis, metres per unit). The glbs share the frame.
FRAMES = {"glb (y up), yards": ("+Y", METRES_PER_YARD)}


class Refused(Exception):
    pass


def glb_document(path):
    data = path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise Refused(f"{path.name} is not a glb")
    size, kind = struct.unpack_from("<I4s", data, 12)
    if kind != b"JSON":
        raise Refused(f"{path.name} has no JSON chunk")
    return json.loads(data[20:20 + size])


def measure(path):
    """A glb's triangle count and bounds. A node with a transform is refused, since the bounds are the
    vertices' own."""
    doc = glb_document(path)
    for node in doc.get("nodes", []):
        if any(key in node for key in ("matrix", "translation", "rotation", "scale")):
            raise Refused(f"{path.name}: node {node.get('name')!r} has a transform")
    triangles, lows, highs = 0, [], []
    for mesh in doc.get("meshes", []):
        for primitive in mesh["primitives"]:
            position = doc["accessors"][primitive["attributes"]["POSITION"]]
            corners = doc["accessors"][primitive["indices"]] if "indices" in primitive else position
            triangles += corners["count"] // 3
            lows.append(position["min"])
            highs.append(position["max"])
    if not lows:
        raise Refused(f"{path.name} holds no mesh")
    return triangles, {"min": [min(v) for v in zip(*lows)], "max": [max(v) for v in zip(*highs)]}


def same_count(name, found, recorded):
    if found != recorded:
        raise Refused(f"{name} has {found} triangles, and the stage recorded {recorded}")


def build(stage_path, entry_id):
    stage = json.loads(stage_path.read_text())
    if stage.get("result") != "accepted":
        raise Refused(f"the stage's result is {stage.get('result')!r}, not accepted")
    if stage.get("control"):
        raise Refused("the prop is a control")
    lane = stage.get("lane_record") or {}
    for key in ("license_record", "provenance"):
        if not lane.get(key):
            raise Refused(f"the lane record has no {key}")

    folder, files = stage_path.parent, stage["files"]
    named = sorted(key for key in files if key.startswith("lod"))
    if named != sorted(f"lod{level}" for level in range(len(stage["lod_triangles"]))):
        raise Refused(f"the stage names {', '.join(named)} and counts {len(stage['lod_triangles'])} LODs")
    for name in files.values():
        if not (folder / name).is_file():
            raise Refused(f"{name} is missing")

    lods, bounds = [], None
    for level, recorded in enumerate(stage["lod_triangles"]):
        name = files[f"lod{level}"]
        triangles, extent = measure(folder / name)
        same_count(name, triangles, recorded)
        lods.append({"file": name, "triangles": triangles})
        bounds = bounds or extent

    # `triangles` in a collision file is a flat list of indices, three to a triangle.
    collision = json.loads((folder / files["collision"]).read_text())
    if collision.get("frame") not in FRAMES:
        raise Refused(f"{files['collision']} declares the frame {collision.get('frame')!r}, which is not known")
    up_axis, metres_per_unit = FRAMES[collision["frame"]]
    solid = len(collision["triangles"]) // 3
    same_count(files["collision"], solid, stage["collision"]["triangles"])

    category = stage["category"]
    entry = {
        "schema_version": 4,
        "id": entry_id,
        "class": "static-prop",
        "frame": collision["frame"],
        "up_axis": up_axis,
        "metres_per_unit": metres_per_unit,
        "license_record": lane["license_record"],
        "provenance": lane["provenance"],
        "budget": {"triangles": category["budget"], "texture_px": category["texture"]},
        "texture_px": stage["texture"],
        "lods": lods,
        "bounds": bounds,
        "collision": {"kind": stage["collision"]["kind"], "file": files["collision"], "triangles": solid},
        "category": {key: category[key] for key in ("name", "class", "governing", "size")},
        "source": stage["source"],
        "normalisation": stage["normalisation"],
        "rebuild_arm": stage["accepted_arm"],
        "gate": stage["gate"],
    }
    errors = contracts_validator.validate_ref(
        json.loads(SCHEMA.read_text()), "#/definitions/sidecarManifest", entry) or contracts_rules.check(entry)
    if errors:
        raise Refused("the entry breaks the contract: " + "; ".join(errors[:5]))
    return entry


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", type=Path, help="the stage's <stem>.stage.json")
    ap.add_argument("--id", required=True, help="the catalog id: lower-case letters, digits and hyphens")
    ap.add_argument("--out", type=Path, help="write here instead of beside the stage's sidecar")
    a = ap.parse_args(argv)
    if not a.stage.name.endswith(SUFFIX):
        ap.error(f"{a.stage.name} is not a <stem>{SUFFIX}")
    target = (a.out or a.stage.parent) / (a.stage.name[:-len(SUFFIX)] + ".entry.json")
    try:
        text = json.dumps(build(a.stage, a.id), indent=1) + "\n"
        target.write_text(text)
    except (Refused, OSError, LookupError, TypeError, ValueError, struct.error) as e:
        reason = str(e) if isinstance(e, Refused) else f"{type(e).__name__}: {e}"
        left = f" (an earlier {target.name} is still there)" if target.exists() else ""
        print(f"REFUSED {a.stage}: {reason}{left}", file=sys.stderr)
        return 1
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
