"""Build a clip set from its specification: refuse unrecorded licences, retarget or bake each clip in
Blender on `ai2`, measure and check every clip, and only when all pass write the set glb, the set
sidecar, the pack sidecar and the credits list.

    python3 clipset.py sets/SET.json [--out DIR] [--host ai2] [--keep-remote]
    python3 clipset.py sets/SET.json --assemble DIR   # check and assemble clip glbs already built in DIR

Blender runs as `~/blender-5.2/blender` on the host, from a temporary folder removed on exit; a run fails
on a non-zero exit, a `Traceback` in its log, or a missing done marker.
"""
import copy
import json
import math
import shlex
import subprocess
import sys
from pathlib import Path

import checks
import gltf
import motion
import records
import target

HERE = Path(__file__).resolve().parent
CONTRACTS = HERE.parent.parent / "contracts"
DATA_AREA = Path("/srv/3rd/quaternius/clipsets")
REPO_OUT = HERE / "out"
BLENDER = "~/blender-5.2/blender"
DONE = "CLIPS_DONE"
LOCOMOTION_SPEED_METHOD = "stance_foot"


class Refused(Exception):
    pass


def load_set(path):
    with open(path) as fh:
        spec = json.load(fh)
    names = [c["name"] for c in spec["clips"]]
    if len(set(names)) != len(names):
        raise Refused(f"{path}: clip names repeat")
    return spec


def licence_gate(spec, kits, root=HERE):
    """Every clip's kit must pass the licence predicate before anything is copied or run."""
    refusals = [f"{c['name']}: {r}" for c in spec["clips"]
                for r in [records.licence_refusal(c["source"]["kit"], kits, root)] if r]
    if refusals:
        raise Refused("licence: " + "; ".join(refusals))


def ssh(host, command, **kw):
    return subprocess.run(["ssh", host, command], stdin=subprocess.DEVNULL, capture_output=True, text=True, **kw)


def run_blender(host, remote, script, args, log):
    cmd = (f"cd {remote}/clips && PYTHONDONTWRITEBYTECODE=1 {BLENDER} -b --python-exit-code 1 "
           f"--python blender/{script} -- " + " ".join(shlex.quote(str(a)) for a in args))
    proc = ssh(host, cmd)
    text = proc.stdout + proc.stderr
    log.write_text(text)
    if "CLIPS_REFUSED" in text:
        raise Refused(text[text.index("CLIPS_REFUSED"):].splitlines()[0])
    if proc.returncode != 0 or "Traceback" in text or DONE not in text:
        raise Refused(f"{script} failed (exit {proc.returncode}); log {log}")


def build_remote(spec, kits, out, host, keep=False):
    """Run Blender for every clip of the set on `host`; clip glbs and reports land in `out`."""
    remote = ssh(host, "mktemp -d /tmp/clips.XXXXXX").stdout.strip()
    if not remote.startswith("/tmp/clips."):
        raise Refused(f"could not make a folder on {host}")
    try:
        subprocess.run(["scp", "-q", "-r", str(HERE), f"{host}:{remote}/clips"], check=True)
        sources = {}
        for c in spec["clips"]:
            src = c["source"]
            if "file" in src:
                for key in ("file", "twin_file"):
                    if key in src:
                        sources.setdefault(src[key], Path(kits[src["kit"]]["extracted"]) / src[key])
        ssh(host, f"mkdir -p {remote}/src {remote}/out")
        for rel, local in sources.items():
            dest = f"{remote}/src/{rel}"
            ssh(host, f"mkdir -p {shlex.quote(str(Path(dest).parent))}")
            subprocess.run(["scp", "-q", str(local), f"{host}:{shlex.quote(dest)}"], check=True)
        for c in spec["clips"]:
            src = c["source"]
            glb, report = f"{remote}/out/{c['name']}.glb", f"{remote}/out/{c['name']}.report.json"
            if "table" in src:
                run_blender(host, remote, "keyed.py", ["--rig", "target/rig.game_engine.json", "--table", src["table"],
                                                       "--out", glb, "--name", c["name"], "--report", report],
                            out / f"{c['name']}.log")
                continue
            common = ["--rig", "target/rig.game_engine.json", "--map", src["map"], "--fps", str(src.get("fps", 30))]
            # a clip that does not travel has a still ground, whatever its feet do
            speed = [] if c.get("locomotion") else ["--move-speed", "0"]
            if "twin_file" in src:
                # the root-motion twin first: its travel is the clip's move speed, which the foot lock uses
                twin_report = out / f"{c['name']}.twin.report.json"
                run_blender(host, remote, "retarget.py", common + [
                    "--source", f"{remote}/src/{src['twin_file']}", "--action", src["twin_action"],
                    "--out", f"{remote}/out/{c['name']}.twin.glb", "--name", c["name"] + "_twin",
                    "--root-mode", "in_place", "--report", f"{remote}/out/{c['name']}.twin.report.json"],
                    out / f"{c['name']}.twin.log")
                subprocess.run(["scp", "-q", f"{host}:{remote}/out/{c['name']}.twin.report.json", str(twin_report)],
                               check=True)
                speed = ["--move-speed", str(twin_speed(json.loads(twin_report.read_text())))]
            run_blender(host, remote, "retarget.py", common + speed + [
                "--source", f"{remote}/src/{src['file']}", "--action", src["action"], "--out", glb,
                "--name", c["name"], "--root-mode", c["root_mode"], "--report", report,
                "--foot-lock", "1" if c.get("foot_lock") else "0", "--loop", "1" if c.get("loop") else "0"],
                out / f"{c['name']}.log")
        subprocess.run(["scp", "-q", f"{host}:{remote}/out/*", str(out)], check=True)
    finally:
        if not keep:
            ssh(host, f"rm -rf {remote}")


def twin_speed(twin_report):
    """Metres per second the root-motion twin travels over its clip."""
    frames = twin_report["source_frames"][1] - twin_report["source_frames"][0]
    return round(twin_report["root_track"]["travel_m"] * twin_report["fps"] / frames, 6)


def sha256(path):
    return records.sha256_file(path)


def measure(clip_path, c, kits, report, twin_report):
    """The clip record from the clip glb, its spec entry and the Blender report."""
    clip = motion.Clip(clip_path)
    ex = clip.extras
    src = c["source"]
    kit = kits[src["kit"]]
    rec = {"fps": ex["fps"], "frame_start": int(ex["frame_start"]), "frame_end": int(ex["frame_end"]),
           "loop": bool(c.get("loop")), "one_shot": bool(c.get("one_shot")),
           "nominal_duration_s": round((ex["frame_end"] - ex["frame_start"]) / ex["fps"], 6),
           "source": {"kit": src["kit"], "title": kit.get("title"), "version": kit.get("version"),
                      "page": kit.get("page"), **({"action": src["action"], "file": src["file"]} if "action" in src
                                                  else {"table": src["table"]})},
           "licence": records.licence_field(kit),
           "skeleton": {"id": target.SKELETON_ID, "rig_sha256": sha256(target.RIG_FILE)},
           "retarget_map_id": ({"file": src["map"], "sha256": sha256(HERE / src["map"])} if "map" in src else "keyed"),
           "root_mode": c["root_mode"], "root_track": report.get("root_track", {}),
           "blend_in_s": c.get("blend_in_s", 0.2), "blend_out_s": c.get("blend_out_s", 0.2),
           "foot_lock": report.get("foot_lock", {"ran": False})}
    if c.get("locomotion"):
        rec["cycle_s"] = rec["nominal_duration_s"]
        stance = motion.stance_speed(clip) if c.get("grounded") else None
        if twin_report is not None:
            # root travel is the reference where the kit ships a root-motion twin
            rec["root_travel_mps"] = twin_speed(twin_report)
            rec["move_speed_mps"] = rec["root_travel_mps"]
            rec["speed_method"] = "root_travel"
        else:
            rec["move_speed_mps"] = None if stance is None else round(stance, 6)
            rec["speed_method"] = LOCOMOTION_SPEED_METHOD
        if stance is not None:
            rec["stance_mps"] = round(stance, 6)
    else:
        rec["move_speed_mps"] = 0.0
        rec["speed_method"] = "none"
    contacts = motion.contacts(clip)
    rec["contacts"] = {f: [list(r) for r in motion.intervals(fr)] for f, fr in contacts.items()}
    if c.get("events") == "contacts":
        rec["events"] = motion.contact_events(clip)
    elif c.get("events") == "hit":
        rec["events"] = motion.hit_event(clip)
    else:
        rec["events"] = []
    if c.get("locomotion"):
        rec["steps_per_cycle"] = sum(1 for e in rec["events"] if e["type"] == "foot_plant") or 2
        rec["stride_m"] = round((rec["move_speed_mps"] or 0.0) * rec["cycle_s"], 6)
    return rec


def contract_errors(record):
    """Schema 3's `clip` definition against the record (it admits the extra fields)."""
    sys.path.insert(0, str(CONTRACTS))
    try:
        import contracts_validator
    finally:
        sys.path.remove(str(CONTRACTS))
    with open(CONTRACTS / "contracts-3.schema.json") as fh:
        schema = json.load(fh)
    return contracts_validator.validate_ref(schema, "#/definitions/clip", record)


def rewrite_extras(path, record):
    doc, binary = gltf.read_glb(path)
    doc["animations"][0]["extras"] = record
    gltf.write_glb(path, doc, binary)


def required_bones(report):
    return report.get("mapped", [])


def source_jerk(c, kits):
    """The jerk p95 of a retargeted clip's own source action, on the source rig; None for a keyed clip."""
    src = c["source"]
    if "action" not in src:
        return None
    return motion.jerk_p95(motion.Clip(Path(kits[src["kit"]]["extracted"]) / src["file"], src["action"]))


def check_clip(path, c, record, report, jerk_limit, kits, jerk_source=None):
    rewrite_extras(path, record)
    spec = {k: c.get(k) for k in ("loop", "root_mode", "grounded", "locomotion", "events")}
    res = checks.run(path, spec, required_bones(report), jerk_limit, kits=kits, jerk_source=jerk_source)
    record["loop_endpoint"] = res["loop_closure"].get("loop_endpoint")
    record["qa"] = {"checks": res, "limits": dict(checks.LIMITS, jerk_p95=jerk_limit),
                    "validator": res["structure"].get("validator"), "blender": "5.2.3"}
    rewrite_extras(path, record)
    return res


def assemble(clip_paths, out):
    """One glb with every clip's animation on the shared skeleton, in the given order."""
    base_doc, base_bin = gltf.read_glb(clip_paths[0])
    names = [n.get("name") for n in base_doc["nodes"]]
    binary = bytearray(base_bin)
    for path in clip_paths[1:]:
        doc, extra = gltf.read_glb(path)
        if [n.get("name") for n in doc["nodes"]] != names:
            raise Refused(f"{path}: its nodes differ from {clip_paths[0]}")
        for a, b in zip(doc["nodes"], base_doc["nodes"]):
            for key in ("translation", "rotation", "scale"):
                if any(abs(x - y) > 1e-6 for x, y in zip(a.get(key, []), b.get(key, []))):
                    raise Refused(f"{path}: node {a.get('name')} rest differs")
        pad = (-len(binary)) % 4
        binary += b"\0" * pad
        offset = len(binary)
        view0, acc0 = len(base_doc["bufferViews"]), len(base_doc["accessors"])
        for v in doc["bufferViews"]:
            v = dict(v, byteOffset=v.get("byteOffset", 0) + offset)
            base_doc["bufferViews"].append(v)
        for acc in doc["accessors"]:
            base_doc["accessors"].append(dict(acc, bufferView=acc["bufferView"] + view0))
        for anim in doc["animations"]:
            anim = copy.deepcopy(anim)
            for s in anim["samplers"]:
                s["input"] += acc0
                s["output"] += acc0
            base_doc["animations"].append(anim)
        binary += extra
    gltf.write_glb(out, base_doc, binary)


def pack_sidecar(spec, clip_records):
    seqs = []
    for i, c in enumerate(spec["clips"]):
        rec = clip_records[c["name"]]
        seqs.append({"index": i, "id": c["pack_id"], "exported": True,
                     "duration": int(round(rec["nominal_duration_s"] * 1000)),
                     "move_speed": rec.get("move_speed_mps") or 0.0, "name": c["name"]})
    return {"name": spec["name"], "sequences": seqs}


def finish(spec, work, kits, out_dir=None):
    """Measure, check and, when every clip passes, assemble and write the set. Returns the output folder."""
    clip_records, results, failed = {}, {}, []
    sources = {c["name"]: source_jerk(c, kits) for c in spec["clips"]}
    jerk_limit = spec.get("jerk_limit")
    if jerk_limit is None and any(v is not None for v in sources.values()):
        # a keyed clip may be no jerkier than the jerkiest library source in its set
        jerk_limit = round(max(v for v in sources.values() if v is not None), 2)
    for c in spec["clips"]:
        path = work / f"{c['name']}.glb"
        report = json.loads((work / f"{c['name']}.report.json").read_text())
        twin = work / f"{c['name']}.twin.report.json"
        twin_report = json.loads(twin.read_text()) if twin.is_file() else None
        rec = measure(path, c, kits, report, twin_report)
        clip_records[c["name"]] = rec
        errors = contract_errors(rec)
        if errors:
            results[c["name"]] = {"contract": {"status": "fail", "errors": errors[:10]}}
            failed.append((c["name"], ["contract"], results[c["name"]]))
            continue
        res = check_clip(path, c, rec, report, jerk_limit, kits, sources[c["name"]])
        results[c["name"]] = res
        bad = checks.failures(res)
        if bad:
            failed.append((c["name"], bad, {k: res[k] for k in bad}))
    (work / "checks.json").write_text(json.dumps(results, indent=1, sort_keys=True))
    if failed:
        lines = [f"{name}: {', '.join(bad)}" for name, bad, _ in failed]
        raise Refused("clips refused by the checks: " + "; ".join(lines) + f" (details in {work / 'checks.json'})")
    committed = records.may_commit(clip_records)
    dest = Path(out_dir) if out_dir else (REPO_OUT / spec["name"] if committed else DATA_AREA / spec["name"])
    dest.mkdir(parents=True, exist_ok=True)
    set_glb = dest / f"{spec['name']}.glb"
    assemble([work / f"{c['name']}.glb" for c in spec["clips"]], set_glb)
    structure = checks.check_structure(set_glb)
    if structure["status"] != "pass":
        raise Refused(f"the set glb fails glTF-Validator: {structure}")
    sidecar = {"name": spec["name"], "skeleton": {"id": target.SKELETON_ID, "armature": target.ARMATURE,
                                                   "rig_sha256": sha256(target.RIG_FILE),
                                                   "frame": "armature at the identity; ground at Root's tail"},
               "clips": clip_records}
    (dest / f"{spec['name']}_clips.json").write_text(json.dumps(sidecar, indent=1, sort_keys=True) + "\n")
    (dest / f"{spec['name']}_pack.json").write_text(json.dumps(pack_sidecar(spec, clip_records), indent=1) + "\n")
    (dest / "CREDITS.md").write_text(records.credits_markdown(spec["name"], clip_records))
    print(f"set {spec['name']}: {len(clip_records)} clips passed; written to {dest} "
          f"({'repository' if committed and not out_dir else 'data area' if not out_dir else 'as asked'})")
    return dest


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    spec = load_set(argv[0])
    kits = records.load_sources()
    opt = {argv[i].lstrip("-"): argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("--") else True
           for i in range(1, len(argv)) if argv[i].startswith("--")}
    try:
        licence_gate(spec, kits)
        if "assemble" in opt:
            work = Path(opt["assemble"])
        else:
            work = DATA_AREA / spec["name"] / "work"
            work.mkdir(parents=True, exist_ok=True)
            build_remote(spec, kits, work, opt.get("host", "ai2"), keep=bool(opt.get("keep-remote")))
        finish(spec, work, kits, opt.get("out"))
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
