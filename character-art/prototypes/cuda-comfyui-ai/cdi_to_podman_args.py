#!/usr/bin/env python3
"""Podman flags for an NVIDIA GPU from a CDI spec podman 4.9.3 cannot parse.

podman 4.9.3 rejects nvidia-ctk's 0.7.0 spec (the field `additionalGids`) and ignores
`cdi_spec_dirs`, so the spec's device nodes, mounts and environment are passed as plain
--device, -v and -e flags instead (asset-harness WI 1616). The spec's hooks are not: the container
runs `ldconfig` at start in place of `update-ldcache`. Safe because /dev/nvidia* are mode 666.

Reads /var/run/cdi/nvidia.yaml by default, the copy nvidia-cdi-refresh rewrites at boot and on a
driver change; the spec names versioned driver files, so a stale copy mounts files that are gone.

    cdi_to_podman_args.py [--spec PATH] [DEVICE]    (DEVICE defaults to "all")
"""
import argparse
import sys

import yaml

ap = argparse.ArgumentParser()
ap.add_argument("--spec", default="/var/run/cdi/nvidia.yaml")
ap.add_argument("device", nargs="?", default="all")
a = ap.parse_args()

try:
    spec = yaml.safe_load(open(a.spec))
except OSError as e:
    sys.exit("cdi_to_podman_args: cannot read the CDI spec: %s" % e)

edits = [spec.get("containerEdits", {})]
named = [d.get("containerEdits", {}) for d in spec.get("devices", []) if d.get("name") == a.device]
if not named:
    sys.exit("cdi_to_podman_args: no device %r in %s" % (a.device, a.spec))
edits += named

args, libdirs = [], set()
seen_dev, seen_mnt = set(), set()
for e in edits:
    for dn in e.get("deviceNodes", []) or []:
        p = dn.get("path")
        if p and p not in seen_dev:
            seen_dev.add(p)
            args += ["--device", "%s:%s:rwm" % (p, p)]
    for m in e.get("mounts", []) or []:
        hp, cp = m.get("hostPath"), m.get("containerPath")
        if not hp or (hp, cp) in seen_mnt:
            continue
        seen_mnt.add((hp, cp))
        opts = [o for o in (m.get("options") or []) if o in ("ro", "rw", "nosuid", "nodev", "noexec")]
        args += ["-v", "%s:%s:%s" % (hp, cp, ",".join(opts) if opts else "ro")]
        if cp.endswith(".so") or ".so." in cp:
            libdirs.add(cp.rsplit("/", 1)[0])
    for kv in e.get("env", []) or []:
        if not kv.startswith("NVIDIA_CTK_"):
            args += ["-e", kv]

if libdirs:
    args += ["-e", "LD_LIBRARY_PATH=" + ":".join(sorted(libdirs))]
print(" ".join(args))
