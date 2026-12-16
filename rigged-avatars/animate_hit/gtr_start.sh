#!/bin/bash
# WI 2901, on gtr as notdave: start this spike's own ComfyUI 0.46.3 on 127.0.0.1:7124, its log follower and its
# memory watchdog. Refuses when the standing service's queue is not empty (counts only), foundry holds a model,
# the port is taken or memory is short. Never touches comfyui.service; every start goes through this script, since
# run-comfyui.sh's own defaults are the service's name and port. Each start logs to its own folder, logs/current.
set -u
W=$HOME/wi2901
export COMFY_NAME=wi2901 COMFY_LISTEN=127.0.0.1 COMFY_PORT=7124 COMFY_DATA=$W/data COMFY_MODELS=$W/models
export COMFY_IMAGE=localhost/comfyui-rocm:0.46.3
podman container exists "$COMFY_NAME"; [ $? = 1 ] || { echo "container $COMFY_NAME exists, or podman failed"; exit 1; }
L=$W/logs/$(date +%Y%m%d-%H%M%S)
mkdir -p "$W"/data/{input,output,user,runs,out} "$L"
ln -sfn "$L" "$W/logs/current"
PORT=7124 bash "$W/code/start_check.sh" 8188 | tee "$L/start.txt"
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
env | grep '^COMFY_' | sort > "$L/launch.env"
cp "$HOME/comfyui/run-comfyui.sh" "$L/"
podman image inspect "$COMFY_IMAGE" --format '{{.Id}}' > "$L/image.id"
dmesg > "$L/dmesg.before"
"$HOME/comfyui/run-comfyui.sh" "$L/cid" > "$L/launch.txt" 2>&1 || { cat "$L/launch.txt"; exit 1; }
nohup setsid podman logs -f "$COMFY_NAME" > "$L/comfy.log" 2>&1 < /dev/null &
nohup setsid bash "$W/code/gtr_watch.sh" "$L/samples.txt" > "$L/watch.out" 2>&1 < /dev/null &
for _ in $(seq 180); do curl -s -m 2 -o /dev/null http://127.0.0.1:7124/system_stats && break; sleep 1; done
curl -s -m 5 http://127.0.0.1:7124/system_stats
