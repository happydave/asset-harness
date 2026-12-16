#!/bin/bash
# WI 2901, on gtr: run one named clip detached under a time limit; logs/current/<CLIP>.done holds the exit status.
# Refuses unless the watchdog sampled in the last 5 s, both queues are empty (counts only) and foundry holds no model.
# The limit ends only this client (status 124); the prompt ID is in data/runs/<CLIP>.submitted.json, and the container
# is left as it is.
#   gtr_clip.sh LIMIT_SECONDS CLIP
set -u
W=$HOME/wi2901 limit=$1 clip=$2
L=$(readlink -f "$W/logs/current")
[ -e "$L/$clip.log" ] && { echo "REFUSED: $clip was run already in this container"; exit 1; }
last=$(grep -E '^[0-9]+ ' "$L/samples.txt" | tail -1 | cut -d' ' -f1)
[ $(( $(date +%s) - ${last:-0} )) -le 5 ] || { echo "REFUSED: the watchdog is not sampling"; exit 1; }
for port in 8188 7124; do
	q=$(curl -s -m 5 "http://127.0.0.1:$port/queue" | python3 -c 'import json,sys; print(sum(len(v) for v in json.load(sys.stdin).values()))')
	[ "$q" = 0 ] || { echo "REFUSED: queue count on $port is '$q'"; exit 1; }
done
f=$(curl -s -m 5 http://127.0.0.1:3456/api/v1/status | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["loaded_models"]))')
[ "$f" = 0 ] || { echo "REFUSED: foundry loaded count is '$f'"; exit 1; }
nohup setsid bash -c 'timeout "$1" python3 "$2/code/cells_auth.py" --dir "$2/data" "$3"; echo $? > "$4/$3.done"' \
	clip "$limit" "$W" "$clip" "$L" > "$L/$clip.log" 2>&1 < /dev/null &
echo "started $clip"
