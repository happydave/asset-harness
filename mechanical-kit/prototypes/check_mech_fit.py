#!/usr/bin/env python3
"""Assemble the labour-frame parts through their mount nodes and check that they meet.

  python3 mechanical-kit/prototypes/check_mech_fit.py [DIR]      # DIR holds the glbs, manifest.json and mounts.json; default parts-mech/

Measures the company frame, and the same torso with the bin in the tank's place and the plate on; an arm with the saw at the wrist, and one
with the torch; the torso with the dish on its sensor mount; and the hips with the stump on one leg mount and a leg on the other. Parts at a
joint are within JOINT_M of each other, and no part is more than JOINT_M inside another. A tool at the wrist is within JOINT_M of each of the
forearm's two pads. The shoulders stay open because the game's content gives them no way to close: OPEN holds their
gaps, with the mount and extents that each was worked out from. Exit 0: every row passes; 1: a row fails; 2: not run. Needs Blender
in compare_parts.py's version (MK_BLENDER, default ~/blender-5.2/blender), and no file of the game.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from compare_parts import NotRun, check_version

HERE = Path(__file__).resolve().parent
JOINT_M = 0.002
GAP_TOL = 0.001     # metres that a shoulder's gap may fall short
FAR = 99.0          # what the Blender half gives for two parts with no pieces near each other
SAMPLE_M = 0.02     # the widest spacing of the points that depth is measured at

ARM = ("lift_upper_arm", {"elbow": ("lift_forearm", {})})
COMPANY_FRAME = ("strider_hips", {
    "hip": ("yard_torso", {
        "power-bay": ("cell_pack", {}), "left-arm": ("lift_upper_arm", {"elbow": ("lift_forearm", {"wrist": ("cutter_head", {})})}),
        "right-arm": ARM, "sensor": ("sensor_mast", {}), "tank-bay": ("fuel_tank", {})}),
    "left-leg": ("strider_leg", {}), "right-leg": ("strider_leg", {})})
ARMOURED_TORSO = ("yard_torso", {**COMPANY_FRAME[1]["hip"][1], "tank-bay": ("ammo_bin", {}), "front-plate": ("front_plate", {})})
ASSEMBLIES = {"company frame": COMPANY_FRAME, "torso with bin and plate": ARMOURED_TORSO,
              "arm with the saw": ("lift_upper_arm", {"elbow": ("lift_forearm", {"wrist": ("breaker_saw", {})})}),
              "arm with the torch": ("lift_upper_arm", {"elbow": ("lift_forearm", {"wrist": ("parting_torch", {})})}),
              "torso with the dish": ("yard_torso", {"sensor": ("survey_dish", {})}),
              "hips with a stump and a leg": ("strider_hips", {"left-leg": ("strider_leg_stump", {}), "right-leg": ("strider_leg", {})})}
# The assemblies whose tool is held at the wrist by the forearm's two pads, which `grip` measures it from, each pad on its own.
GRIP = {"arm with the saw": "breaker_saw", "arm with the torch": "parting_torch"}
PAD_X = (0.19, 0.23)    # metres from the forearm's middle: the span that a pad's piece lies within, and no other piece of it does

TORSO = {"min_m": [-1.5, 0, -1.3], "max_m": [1.5, 2.6, 1.3]}
UPPER_ARM = {"min_m": [-0.4, -1.33, -0.42], "max_m": [0.4, 0, 0.35]}
# Metres. The arm's inner face, 0.4 from its middle, leans 8 degrees away from the torso's side at x 1.5, so the gap along x widens below height 1.97.
SHOULDER = {"gap_at": {1.80: 0.0242, 1.68: 0.0410, 1.50: 0.0663}, "child": ("lift_upper_arm", UPPER_ARM)}
OPEN = {
    "left-arm": {**SHOULDER, "mount": {"position_m": [1.9, 2.0, 0], "rotation_deg": [-25, 0, 8]}},
    "right-arm": {**SHOULDER, "mount": {"position_m": [-1.9, 2.0, 0], "rotation_deg": [-25, 0, -8]}},
}


def expectation(mount, mounts, manifest):
    """Whether the mount and the extents that an open joint's gap was worked out from are still the set's."""
    want = OPEN[mount]
    held = next((m for m in mounts.get("yard_torso", []) if m["id"] == mount), {})
    child, extent = want["child"]
    return ({k: held.get(k) for k in ("position_m", "rotation_deg")} == want["mount"]
            and manifest["parts"].get("yard_torso", {}).get("extent_m") == TORSO and manifest["parts"].get(child, {}).get("extent_m") == extent)


def rows(measured, mounts, manifest):
    """[(where, row, passes, value, limit)] from what the Blender half measured."""
    out = []
    for part, off in sorted(measured["mounts"].items()):
        out.append((part, "mounts", not off, off, "the mounts of mounts.json, within 0.01 mm and 0.001 degrees"))
    for assembly, pairs in measured["pairs"].items():
        for p in pairs:
            where = f"{assembly}: {p['a']} and {p['b']}"
            mount = p["mount"]
            out.append((where, "depth", p["depth"] <= JOINT_M, round(p["depth"], 5), f"{JOINT_M} m inside, from {p['samples']} points"))
            if mount is None:
                continue
            if mount not in OPEN:
                out.append((where, "joint", p["gap"] <= JOINT_M, round(p["gap"], 5), f"{JOINT_M} m apart"))
            elif not expectation(mount, mounts, manifest):
                out.append((where, "open joint", False, "expectation out of date", "the mount and extents that OPEN states"))
            else:
                out.append((where, "open joint", p["gap"] <= JOINT_M, round(p["gap"], 5), f"{JOINT_M} m at the nearest"))
                for height, want in OPEN[mount]["gap_at"].items():
                    got = p["gap_at"].get(str(height))
                    out.append((where, f"gap at {height:.2f} m", got is not None and want - GAP_TOL <= got <= want + JOINT_M,
                                got if got is None else round(got, 5), f"{want} m, {GAP_TOL} less to {JOINT_M} more"))
    for assembly, sides in sorted(measured.get("grip", {}).items()):
        for side, g in sorted(sides.items()):
            out.append((f"{assembly}: {GRIP[assembly]} and the pad at {side}", "grip", g["pads"] == 1 and g["gap"] <= JOINT_M,
                        f"{g['pads']} pads, {round(g['gap'], 5)} m apart", f"one pad, {JOINT_M} m apart"))
    return out


def measure(folder, mounts):
    blender = os.environ.get("MK_BLENDER") or str(Path.home() / "blender-5.2" / "blender")
    job = {"folder": str(folder), "assemblies": ASSEMBLIES, "mounts": mounts, "sample_m": SAMPLE_M,
           "heights": {m: list(w["gap_at"]) for m, w in OPEN.items()}, "grip": GRIP, "pad_x": PAD_X}
    with tempfile.TemporaryDirectory(prefix="mk-fit-") as t:
        given, out = Path(t) / "job.json", Path(t) / "measured.json"
        given.write_text(json.dumps(job))

        def run(*args):
            try:
                return subprocess.run([blender, *map(str, args)], capture_output=True, text=True, errors="replace", timeout=600,
                                      env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            except (OSError, subprocess.TimeoutExpired) as e:
                raise NotRun(f"Blender did not run: {e}") from e

        check_version(blender, run("--version").stdout)
        p = run("--background", "--python-exit-code", "1", "--python", HERE / "blender_mech_fit.py", "--", given, out)
        if p.returncode or not out.exists():
            raise NotRun(f"Blender failed, exit {p.returncode}:\n{(p.stdout + p.stderr)[-1200:]}")
        return json.loads(out.read_text())


def main(argv):
    folder = Path(argv[0]) if argv else HERE.parent / "parts-mech"
    try:
        mounts, manifest = (json.loads((folder / f).read_text()) for f in ("mounts.json", "manifest.json"))
        measured = measure(folder, mounts)
        checked = rows(measured, mounts, manifest)
    except NotRun as e:
        print(f"NOT RUN: {e}")
        return 2
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
        print(f"NOT RUN: cannot read the set at {folder}: {e!r}")
        return 2
    failed = [r for r in checked if not r[2]]
    for assembly, pairs in measured["pairs"].items():
        for p in pairs:
            at = f"mount {p['mount']}" if p["mount"] else "not jointed"
            wedge = "".join(f", {v * 1000:.1f} mm at {h} m" for h, v in p["gap_at"].items() if v is not None)
            apart = f"{p['gap'] * 1000:.2f} mm apart" if p["gap"] < FAR else "over 100 mm apart"
            print(f"{assembly}: {p['a']} and {p['b']}, {at}: {apart}{wedge}, {p['depth'] * 1000:.2f} mm inside ({p['samples']} points)")
    for assembly, sides in sorted(measured.get("grip", {}).items()):
        for side, g in sorted(sides.items()):
            print(f"{assembly}: {GRIP[assembly]} and the pad at {side}: {g['gap'] * 1000:.2f} mm apart, of {g['pads']} pads found")
    for where, row, _, value, limit in failed:
        print(f"FAIL {where} {row}: {value}, limit {limit}")
    print(f"{len(measured['pairs'])} assemblies, {sum(map(len, measured['pairs'].values()))} pairs, {len(checked)} rows, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
