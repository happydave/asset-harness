"""The checks a clip passes before it joins a set. Each returns a result with its values and, on a
failure, the frames and bones at fault; a check that does not apply says so and is never a pass.

    python3 checks.py CLIP.glb [--spec SPEC.json]   prints the results; exit 1 when any check fails
"""
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import gltf
import motion
import records
import target

HERE = Path(__file__).resolve().parent
VALIDATOR = Path(os.environ.get("CLIPS_GLTF_VALIDATOR")
                 or HERE.parent / "prototypes" / "vrm_gate" / "vendor" / "gltf_validator" / "gltf_validator")

# Starting thresholds (plan, checks table). Changes are entered in plan.md as dated amendments.
LIMITS = {
    "unit_quaternion_tol": 1e-3,
    "adjacent_key_deg": 90.0,     # adjacent keys further apart than this are a hemisphere flip
    "loop_duplicate_deg": 0.5,    # under this first-to-last, the last frame duplicates the first
    "loop_rotation_deg": 3.0,
    "loop_pelvis_m": 0.01,
    "loop_exclusive_ratio": 2.0,
    "drift_m": 0.05,
    "speed_agreement": 0.10,
    "skate_speed_mps": 0.2,
    "skate_ratio": 0.10,
    "penetration_m": 0.02,
    "float_m": 0.03,
    "edge_lift_m": 0.005,         # a stance's last pair rising, or first pair falling, this much is toe-off or touch-down
    "jerk_source_ratio": 1.25,    # a retargeted clip's jerk p95 against its source's (amendment 2026-11-29)
}


def result(status, **values):
    return {"status": status, **values}


def ok(cond, **values):
    return result("pass" if cond else "fail", **values)


def na(reason):
    return result("not_applicable", reason=reason)


def check_structure(path):
    if not VALIDATOR.is_file():
        return result("fail", reason=f"glTF-Validator missing at {VALIDATOR}")
    with tempfile.TemporaryDirectory() as tmp:
        alias = Path(tmp) / "clip.glb"
        alias.symlink_to(Path(path).resolve())
        try:
            proc = subprocess.run([str(VALIDATOR), "-o", str(alias)], capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            return result("fail", reason="glTF-Validator did not finish in 300 s")
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return result("fail", reason="validator output is not JSON", stderr=proc.stderr[-400:])
    issues = report.get("issues", {})
    errors = [m for m in issues.get("messages", []) if m.get("severity") == 0]
    return ok(issues.get("numErrors", 0) == 0, errors=issues.get("numErrors", 0),
              warnings=issues.get("numWarnings", 0), first=[e.get("code") for e in errors[:5]],
              validator=report.get("validatorVersion"))


def check_hygiene(clip):
    bad = []
    for (node, path), (times, values, _) in clip.anim.channels.items():
        name = clip.doc["nodes"][node].get("name")
        for k, v in enumerate(values):
            if not all(math.isfinite(c) for c in v):
                bad.append({"bone": name, "path": path, "key": k, "fault": "not finite"})
            elif path == "rotation":
                if abs(math.sqrt(sum(c * c for c in v)) - 1) > LIMITS["unit_quaternion_tol"]:
                    bad.append({"bone": name, "path": path, "key": k, "fault": "not a unit quaternion"})
                elif (k and any(values[k - 1]) and all(math.isfinite(c) for c in values[k - 1])
                      and gltf.qangle_deg(v, values[k - 1]) > LIMITS["adjacent_key_deg"]):
                    bad.append({"bone": name, "path": path, "key": k, "fault": "hemisphere flip"})
        if not all(math.isfinite(t) for t in times):
            bad.append({"bone": name, "path": path, "fault": "time not finite"})
    return ok(not bad, faults=bad[:10], count=len(bad))


def check_duration(clip, rec):
    want = (rec["frame_end"] - rec["frame_start"]) / rec["fps"]
    got, start = clip.anim.duration(), clip.anim.start()
    return ok(abs(got - want) <= 1.0 / rec["fps"] + 1e-6 and abs(start) < 1e-6,
              sampler_s=round(got, 6), record_s=round(want, 6), start_s=round(start, 6))


def check_translation(clip):
    bad = sorted({clip.doc["nodes"][node].get("name") for (node, path) in clip.anim.channels
                  if path in ("translation", "scale") and clip.doc["nodes"][node].get("name") not in target.TRANSLATING})
    return ok(not bad, bones=bad)


def check_bones(clip, required):
    animated = {clip.doc["nodes"][n].get("name") for (n, p) in clip.anim.channels if p == "rotation"}
    missing = sorted(set(required) - animated)
    arm = clip.nodes.get(target.ARMATURE)
    par = gltf.parents(clip.doc)

    def under_armature(i):
        while i in par:
            i = par[i]
            if i == arm:
                return True
        return False

    outside = sorted(b for b in required if b in clip.nodes and not under_armature(clip.nodes[b]))
    return ok(arm is not None and not missing and not outside, armature=arm is not None,
              missing=missing, outside_armature=outside)


def check_loop(clip, spec):
    if not spec.get("loop"):
        return na("not a looping clip")
    first, last = clip.local_rotations(0), clip.local_rotations(clip.frames - 1)
    diffs = {b: gltf.qangle_deg(first[b], last[b]) for b in first}
    pel = clip.positions().get("pelvis", [])
    pel_d = math.dist(pel[0], pel[-1]) if pel else 0.0
    if max(diffs.values(), default=0.0) < LIMITS["loop_duplicate_deg"]:
        kind = "duplicated"
        worst = max(diffs, key=diffs.get) if diffs else None
        return ok(diffs.get(worst, 0.0) <= LIMITS["loop_rotation_deg"] and pel_d <= LIMITS["loop_pelvis_m"],
                  loop_endpoint=kind, worst_bone=worst, worst_deg=round(diffs.get(worst, 0.0), 4),
                  pelvis_m=round(pel_d, 5))
    # exclusive endpoint: the wrap step is compared with each bone's own frame-to-frame steps
    bad = []
    if pel:
        steps = sorted(math.dist(a, b) for a, b in zip(pel, pel[1:]))
        median = steps[len(steps) // 2] if steps else 0.0
        if pel_d > max(LIMITS["loop_exclusive_ratio"] * median, LIMITS["loop_pelvis_m"]):
            bad.append({"bone": "pelvis", "wrap_m": round(pel_d, 4), "median_step_m": round(median, 4)})
    for b in first:
        steps = sorted(gltf.qangle_deg(r0, r1) for r0, r1 in
                       ((clip.local_rotations(k)[b], clip.local_rotations(k + 1)[b]) for k in range(clip.frames - 1)))
        median = steps[len(steps) // 2] if steps else 0.0
        if diffs[b] > max(LIMITS["loop_exclusive_ratio"] * median, LIMITS["loop_duplicate_deg"]):
            bad.append({"bone": b, "wrap_deg": round(diffs[b], 3), "median_step_deg": round(median, 3)})
    return ok(not bad, loop_endpoint="exclusive", faults=bad[:10])


def check_drift(clip, spec):
    if spec.get("root_mode") != "in_place":
        return na("root motion clip")
    pel = clip.positions().get("pelvis", [])
    if not pel:
        return result("fail", reason="no pelvis")
    dists = [math.hypot(p[0] - pel[0][0], p[2] - pel[0][2]) for p in pel]
    worst = max(range(len(dists)), key=dists.__getitem__)
    return ok(dists[worst] <= LIMITS["drift_m"], max_m=round(dists[worst], 4), frame=worst)


def check_speed(clip, spec, rec):
    """A locomotion clip's declared speed against a measurement that did not produce it: the stance feet
    when the speed came from the root-motion twin, the twin when it came from the stance feet."""
    if not spec.get("locomotion"):
        return na("not a locomotion clip")
    declared = rec.get("move_speed_mps")
    if not declared:
        return result("fail", reason="a locomotion clip without a declared move speed")
    method = rec.get("speed_method")
    twin = rec.get("root_travel_mps")
    values = {"declared_mps": declared, "speed_method": method}
    if method == "root_travel":
        if not spec.get("grounded"):
            return na("the speed is the twin's root travel, and no stance feet measure it again")
        measured = motion.stance_speed(clip)
        if measured is None:
            return result("fail", reason="no stance frames to measure a speed from", **values)
        values["stance_mps"] = round(measured, 4)
        return ok(abs(declared - measured) <= LIMITS["speed_agreement"] * declared, **values)
    if method == "stance_foot":
        if twin is None:
            return na("the speed is the stance feet's own, and no root-motion twin measures it again")
        values["root_travel_mps"] = twin
        return ok(abs(twin - declared) <= LIMITS["speed_agreement"] * declared, **values)
    return result("fail", reason=f"unknown speed_method {method!r}", **values)


def check_skate(clip, spec, rec):
    if not spec.get("grounded"):
        return na("not a grounded clip")
    pos = clip.positions()
    v_move = (rec.get("move_speed_mps") or 0.0) if spec.get("root_mode") == "in_place" else 0.0
    total, skating, exempt = 0, [], 0
    for foot, frames in motion.contacts(clip).items():
        ball = target.FEET[foot][1]
        track = pos.get(ball)
        if track is None:
            return result("fail", reason=f"no {ball} in the clip")
        edges = set()
        for first, last in motion.intervals(frames):
            # toe-off and touch-down: the ball leaving or meeting the ground moves by design (amendment 2026-11-29)
            if motion.height(track[last + 1]) - motion.height(track[last]) >= LIMITS["edge_lift_m"]:
                edges.add(last)
            if motion.height(track[first]) - motion.height(track[first + 1]) >= LIMITS["edge_lift_m"]:
                edges.add(first)
        for k in frames:
            if k in edges:
                exempt += 1
                continue
            # contact is a pair of frames (k, k + 1), so its speed is the step between them
            v = motion.ground_velocity(motion.step_velocity(track, clip.fps, k), v_move)
            s = math.hypot(v[0], v[2])
            total += 1
            if s > LIMITS["skate_speed_mps"]:
                skating.append({"bone": ball, "frame": k, "mps": round(s, 3)})
    if total == 0:
        if spec.get("locomotion"):
            return result("fail", reason="a grounded locomotion clip with no contact frames")
        return na("no contact frames")
    ratio = len(skating) / total
    return ok(ratio < LIMITS["skate_ratio"], ratio=round(ratio, 4), contact_frames=total, edge_pairs_exempt=exempt,
              faults=sorted(skating, key=lambda f: -f["mps"])[:10])


def check_ground(clip, spec):
    if not spec.get("grounded"):
        return na("not a grounded clip")
    pos = clip.positions()
    points = [b for pair in target.FEET.values() for b in pair if b in pos]
    lowest = [min(motion.height(pos[b][k]) for b in points) for k in range(clip.frames)]
    worst = min(range(len(lowest)), key=lowest.__getitem__)
    contact = sorted({k for fr in motion.contacts(clip).values() for k in fr})
    floating = [k for k in contact if lowest[k] > LIMITS["float_m"]]
    return ok(lowest[worst] >= -LIMITS["penetration_m"] and not floating,
              lowest_m=round(lowest[worst], 4), frame=worst, floating_frames=floating[:10])


def check_jerk(clip, limit, source_p95=None):
    """A retargeted clip is held to its source's jerk; a keyed clip, which has none, to the set's limit."""
    value = motion.jerk_p95(clip)
    if source_p95 is not None:
        bound = LIMITS["jerk_source_ratio"] * source_p95
        return ok(value <= bound, p95=round(value, 2), source_p95=round(source_p95, 2), limit=round(bound, 2))
    if limit is None:
        return result("fail", reason="no jerk limit set for the set", p95=round(value, 2))
    return ok(value <= limit, p95=round(value, 2), limit=limit)


def check_events(clip, spec, rec):
    want = spec.get("events")
    events = rec.get("events", [])
    if not want and not events:
        return na("no events asked for")
    bad = []
    if want and not events:
        bad.append("asked for and absent")
    frames = [e.get("frame", -1) for e in events]
    if frames != sorted(frames):
        bad.append("not ordered by frame")
    for e in events:
        if not (0 <= e.get("phase", -1) < 1):
            bad.append(f"phase {e.get('phase')} at frame {e.get('frame')}")
    for foot in target.FEET:
        seq = [e["type"] for e in events if e.get("foot") == foot]
        if any(a == b for a, b in zip(seq, seq[1:])):
            bad.append(f"foot {foot}: plant and lift do not alternate")
    if want == "contacts" and not any(e["type"] == "foot_plant" for e in events):
        bad.append("no foot_plant")
    if want == "hit" and not any(e["type"] == "hit" for e in events):
        bad.append("no hit")
    return ok(not bad, faults=bad, count=len(events))


def check_licence(rec, kits, root):
    reason = records.licence_refusal(rec.get("source", {}).get("kit"), kits, root)
    return ok(reason is None, reason=reason)


def run(path, spec, required_bones, jerk_limit, kits=None, root=records.HERE, structure=True, jerk_source=None):
    """Every check on the clip at `path`. `spec` is the clip's set entry; the record is the
    animation's `extras`."""
    clip = motion.Clip(path)
    rec = clip.extras
    kits = records.load_sources() if kits is None else kits
    out = {
        "structure": check_structure(path) if structure else na("structure run on the set glb"),
        "hygiene": check_hygiene(clip),
        "duration": check_duration(clip, rec),
        "translation": check_translation(clip),
        "bones": check_bones(clip, required_bones),
        "loop_closure": check_loop(clip, spec),
        "in_place_drift": check_drift(clip, spec),
        "move_speed": check_speed(clip, spec, rec),
        "foot_skate": check_skate(clip, spec, rec),
        "penetration_float": check_ground(clip, spec),
        "jerk": check_jerk(clip, jerk_limit, jerk_source),
        "events": check_events(clip, spec, rec),
        "licence": check_licence(rec, kits, root),
    }
    return out


def failures(results):
    return [name for name, r in results.items() if r["status"] == "fail"]


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    spec = {}
    if "--spec" in argv:
        with open(argv[argv.index("--spec") + 1]) as fh:
            spec = json.load(fh)
    res = run(argv[0], spec, spec.get("required_bones", []), spec.get("jerk_limit"))
    print(json.dumps(res, indent=1, sort_keys=True))
    return 1 if failures(res) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
