"""Manifest validation gate for asset-harness (plain python3, no third-party imports).

Run from the repo root:  python3 tools/validate_manifests.py

This IS the CI gate under this repo's convention (plain-python check scripts, cf.
2d/prototypes/test_build_atlas.py): run it before committing any change that touches a
sidecar manifest or contracts/. It performs three checks and exits nonzero on any failure:

1. PIN check — every file in contracts/ matches the SHA-256 recorded in contracts/PIN.
   Drift means the vendored copy was edited by hand or a contracts update was applied
   without re-vendoring; fix by re-running asset-studio's vendor_to_harness.py.
2. Schema validation — each known sidecar manifest validates against
   #/definitions/sidecarManifest of the vendored contracts schema. Seven classes are covered:
   rigged-avatar, mechanical-part-collection, sprite-atlas, material-set, audio-collection,
   static-prop, clip-set.
3. Cross-field rules — every entry also passes the vendored contracts_rules, which state what the
   schema cannot (contracts/contracts_rules.py lists them and the classes each judges).

The contracts source of truth lives in the asset-studio repo
(packages/contracts/); this directory is a pinned vendored copy.
"""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "contracts"

MANIFESTS = [
    # rigged avatars + the mechanical kit (schema v1, WI 902)
    "rigged-avatars/prototypes/out/robot_manifest.json",
    "rigged-avatars/prototypes/out/corn_manifest.json",
    "rigged-avatars/prototypes/out/popcorn_burst_manifest.json",
    "mechanical-kit/parts/manifest.json",
    "mechanical-kit/parts-mech/manifest.json",
    # 2D sprite atlases (schema v2, WI 905) — the committed representative samples; the
    # frames/meta blocks Phaser loads are untouched by the catalog keys.
    "2d/findings/samples-2026-06-21-fleet/dwa_ships.json",
    "2d/findings/samples-2026-06-21-station/dwa_station.json",
    "2d/findings/samples-2026-06-22-celestial/dwa_asteroids.json",
    "2d/findings/samples-2026-06-22-celestial/dwa_planet.json",
    "2d/findings/samples-2026-07-03-spider-miner/dwa_miner.json",
    "2d/findings/samples-2026-07-04-leg-segment/dwa_miner_leg.json",
    "2d/findings/samples-2026-12-25-dwa-sheets/dwa_ships.json",
    "2d/findings/samples-2026-12-25-dwa-sheets/dwa_station.json",
    "2d/findings/samples-2026-12-25-dwa-sheets/dwa_asteroids.json",
    "2d/findings/samples-2026-12-25-dwa-sheets/dwa_planet.json",
    "2d/findings/samples-2026-12-25-dwa-sheets/dwa_miner.json",
    "2d/findings/samples-2026-12-25-dwa-sheets/dwa_miner_leg.json",
    # PBR material sets (schema v2, WI 905)
    "pbr-materials/findings/samples-2026-06-22/materials_manifest.json",
    "pbr-materials/findings/samples-2026-07-07/materials_manifest.json",
    # audio collections (schema v2, WI 905) — authored by audio/prototypes/write_audio_manifests.py
    "audio/findings/samples-2026-06-23/audio_manifest.json",
    "audio/findings/samples-2026-06-24/audio_manifest.json",
    "audio/findings/samples-2026-06-24-music/audio_manifest.json",
    # the VRM avatar sidecar (schema v3, WI 1368) — written by rigged-avatars/prototypes/write_avatar_sidecar.py
    "rigged-avatars/findings/samples-2026-09-17-spring-bones/v1_face_rig_sidecar.json",
    # static props (schema v4, WI 2094) — written by 3d-static-props/stage/write_prop_entry.py
    "3d-static-props/findings/samples-2026-10-03-game-asset-stage-second-pass/2120_rug/rug.entry.json",
    "3d-static-props/findings/samples-2026-10-03-game-asset-stage-second-pass/2120_barrel/barrel.entry.json",
    "3d-static-props/findings/samples-2026-10-03-game-asset-stage-second-pass/2120_chair/chair.entry.json",
    # clip sets (schema v4, WI 2795) — written by rigged-avatars/clips/clipset.py
    "rigged-avatars/clips/out/pack12/pack12_entry.json",
]


def check_pin():
    failures = []
    pin = json.loads((CONTRACTS / "PIN").read_text())
    for name, expected in pin["files"].items():
        path = CONTRACTS / name
        if not path.exists():
            failures.append("PIN: vendored file missing: %s" % name)
            continue
        actual = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            failures.append("PIN: %s drifted from pinned hash (re-vendor from asset-studio)" % name)
    return pin, failures


def check_manifests():
    sys.path.insert(0, str(CONTRACTS))
    import contracts_rules  # vendored, stdlib-only
    import contracts_validator  # vendored, stdlib-only

    schema = json.loads((CONTRACTS / "contracts-4.schema.json").read_text())
    failures = []
    for rel in MANIFESTS:
        path = ROOT / rel
        if not path.exists():
            failures.append("%s: file missing" % rel)
            continue
        try:
            doc = json.loads(path.read_text())
        except ValueError as e:
            failures.append("%s: JSON parse error: %s" % (rel, e))
            continue
        errors = contracts_validator.validate_ref(
            schema, "#/definitions/sidecarManifest", doc)
        if not errors:
            errors = contracts_rules.check(doc)
        for err in errors:
            failures.append("%s: %s" % (rel, err))
    return failures


def main():
    pin, failures = check_pin()
    if not failures:
        print("PIN ok (contracts %s, schema_version %s)"
              % (pin["contracts_version"], pin["schema_version"]))
        manifest_failures = check_manifests()
        for rel in MANIFESTS:
            if not any(f.startswith(rel) for f in manifest_failures):
                print("ok   %s" % rel)
        failures.extend(manifest_failures)
    for f in failures:
        print("FAIL %s" % f)
    print("%d failure(s)" % len(failures) if failures else "all manifests valid")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
