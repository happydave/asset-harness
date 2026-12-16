#!/usr/bin/env bash
# WI 2901: author one round's drive on ai2, render it with WI 2877's camera, and make its every-frame sheet.
#   author.sh ROUND "PIN"      (needs a cores claim on ai2; PIN is reeve's `pin:` prefix)
# Reads findings/authored/ROUND/keys.json; writes the report and the sheet beside it, frames to work/authored/ROUND.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
round=$1 pin=$2
out=$here/findings/authored/$round work=$here/work/authored/$round
rig=/srv/3rd/quaternius/ual1-standard/Unreal-Godot/UAL1_Standard.glb
py=${CONTROL_RENDER_PY:-/home/notdave/Documents/projects/asset-harness/rigged-avatars/control_render/.venv/bin/python}
mkdir -p "$work/rig"
remote=$(ssh ai2 mktemp -d)
[[ $remote == /tmp/tmp.* ]] || { echo "unexpected temporary folder: $remote" >&2; exit 1; }
trap 'ssh ai2 "rm -rf -- $remote"' EXIT
scp -q "$here/author_hit.py" "$out/keys.json" "$rig" "$here/findings/compose/hits.blend" "ai2:$remote/"
status=0
ssh ai2 "cd $remote && timeout 300 $pin ~/blender-5.2/blender -b --python-exit-code 1 --python author_hit.py -- \
    $(basename "$rig") keys.json drive.blend report.json hits.blend:x3b12_chest > author.log 2>&1" </dev/null || status=$?
scp -q "ai2:$remote/author.log" "$work/"
grep -q AUTHOR_DONE "$work/author.log" && [[ $status == 0 ]] || { tail -20 "$work/author.log" >&2; exit 1; }
scp -q "ai2:$remote/report.json" "$out/report.json"
scp -q "ai2:$remote/drive.blend" "$work/rig/drive.blend"
timeout 900 "$py" "$here/../control_render/control_render.py" --rig "$work/rig/drive.blend" \
    --table "$here/../funcontrol_hit/ual.json" --clip hit_auth --fps 24 --frames 33 --one-shot --directions left \
    --size 480x832 --key magenta --fill 0.8 --out "$work/render" --pin "$pin"
cp "$work/render/report.json" "$out/render.report.json"
"$py" "$here/../funcontrol_hit/sheet_every.py" "$work/sheet.png" "$work"/render/left/mannequin/f_*.png --width 160
echo "AUTHOR_SH_DONE $round"
