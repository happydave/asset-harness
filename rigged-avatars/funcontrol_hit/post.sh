#!/usr/bin/env bash
# WI 2850 spike, on ai: fetch one clip's folder from ai2 and measure it.
#   [RUNROOT=runs_host] post.sh TAG [STAGE]   (TAG e.g. chest_s1; STAGE defaults to the cell's own stage, static uses chest's)
set -u
TAG=$1
CELL=${TAG%_s*}
STAGE=${2:-$HOME/wi2850/stage/$([ "$CELL" = static ] && echo chest || echo "$CELL")}
HERE=$(dirname "$(readlink -f "$0")")
AH=$(readlink -f "$HERE/../..")
PY=$AH/2d/cliptools/.venv/bin/python
W=$HOME/wi2850
RR=${RUNROOT:-runs_host}
R=$W/$RR/$TAG
mkdir -p "$R" "$W/measures" "$W/sheets"
rsync -a "ai2:wi2850/$RR/$TAG/" "$R/"
n=$(ls "$R"/"$TAG"_*.png 2>/dev/null | wc -l)
echo "$TAG: $n frames"
python3 /home/notdave/Documents/tickets/docs/pending/2834-ah-wan22-fp8-without-lora-gives-nan-on-ai2/check_frames.py "$R" \
  > "$W/measures/$TAG.frames.json"
cat "$W/measures/$TAG.frames.json"
"$PY" "$AH/rigged-avatars/wan_action/measure.py" "$R" --key green --glob "${TAG}_*.png" --json "$W/measures/$TAG.motion.json" \
  | tail -n 1
"$PY" "$HERE/follow.py" "$R" "$TAG" "$STAGE" --json "$W/measures/$TAG.follow.json"
mapfile -t F < <(ls "$R"/"$TAG"_*.png | sort)
"$PY" "$HERE/sheet_every.py" "$W/sheets/$TAG.png" "${F[@]}"
python3 - "$R/$TAG.run.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
ts = {m[0]: m[1]["timestamp"] for m in r["status"].get("messages", []) if isinstance(m[1], dict) and "timestamp" in m[1]}
s, e = ts.get("execution_start"), ts.get("execution_success")
print(json.dumps({"tag": r["tag"], "wall_s": r["seconds"], "exec_s": round((e - s) / 1000, 1) if s and e else None,
                  "status": r["status"].get("status_str")}))
PY
