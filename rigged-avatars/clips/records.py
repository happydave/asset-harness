"""Source-kit records and the decisions made from them: may a clip use a kit, may a set's
outputs be committed, and the credits list. Pure functions over `sources.json` and clip records."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = HERE / "sources.json"

# Licences a clip may be built from. Anything else is held for the owner.
ACCEPTED_LICENCES = {"CC0-1.0", "CC-BY-4.0", "LicenseRef-QAL-1.0", "LicenseRef-asset-harness-original"}
# A kit of our own needs no archived licence file.
OWN_LICENCE = "LicenseRef-asset-harness-original"


def load_sources(path=SOURCES):
    with open(path) as fh:
        return json.load(fh)["kits"]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def licence_refusal(kit_id, kits, root=HERE):
    """Why a clip may not be built from `kit_id`, or None when it may.

    A kit may be used only when it has a record, its licence is one we accept, and every archived
    licence file it names exists under `root` with the recorded sha256."""
    kit = kits.get(kit_id)
    if kit is None:
        return f"{kit_id}: no record in sources.json"
    licence = kit.get("licence")
    if licence not in ACCEPTED_LICENCES:
        return f"{kit_id}: licence {licence!r} is not one the pipeline accepts; held for the owner"
    files = kit.get("licence_files") or []
    if licence != OWN_LICENCE and not files:
        return f"{kit_id}: no archived licence file"
    for entry in files:
        path = Path(root) / entry["path"]
        if not path.is_file():
            return f"{kit_id}: archived licence file {entry['path']} is missing"
        actual = sha256_file(path)
        if actual != entry["sha256"]:
            return f"{kit_id}: {entry['path']} sha256 {actual} differs from the record {entry['sha256']}"
    return None


def licence_field(kit):
    """The clip record's `licence` object for a clip drawn from `kit`."""
    return {
        "spdx": kit["licence"],
        "credit_required": bool(kit.get("credit_required")),
        "credit_text": kit.get("credit_text", ""),
        "standalone_redistribution": bool(kit.get("standalone_redistribution")),
    }


def may_commit(clip_records):
    """True when every clip's licence allows its file to be redistributed on its own, so the set's
    outputs may enter the repository; otherwise they stay in the data area."""
    return bool(clip_records) and all(
        r["licence"]["standalone_redistribution"] is True for r in clip_records.values())


def credits_markdown(set_name, clip_records):
    """The set's credits list, from the clip records alone. The same records give the same bytes."""
    by_licence = {}
    for name in sorted(clip_records):
        rec = clip_records[name]
        lic = rec["licence"]
        kit = rec["source"]["kit"]
        entry = by_licence.setdefault(lic["spdx"], {}).setdefault(
            kit, {"title": rec["source"].get("title", kit), "credit_required": lic["credit_required"],
                  "credit_text": lic["credit_text"], "clips": []})
        entry["clips"].append(name)
    lines = [f"# Credits: clip set `{set_name}`", "",
             "Generated from the clips' licence fields by `clipset.py`; do not edit by hand.", ""]
    for spdx in sorted(by_licence):
        lines += [f"## {spdx}", ""]
        for kit in sorted(by_licence[spdx]):
            e = by_licence[spdx][kit]
            if e["credit_required"]:
                lines.append(f"- {e['credit_text']} (required by the licence; source `{kit}`)")
            else:
                lines.append(f"- {e['title']} (`{kit}`; no credit required)")
            lines.append(f"  - clips: {', '.join(f'`{c}`' for c in e['clips'])}")
        lines.append("")
    return "\n".join(lines)
