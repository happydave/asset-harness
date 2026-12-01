#!/bin/bash
# WI 2850: an ephemeral ComfyUI from the host install (0.22.0), its own folders under ~/wi2850, the Fun-Control pair
# read from ~/wi2579/models through an extra model path; records its PID with its command line.
d=$HOME/wi2850
mkdir -p "$d"/{input,output,user,temp,logs}
cd /opt/comfyui || exit 1
setsid taskset -c 24-31 /opt/comfyui-env/bin/python /opt/comfyui/main.py \
  --listen 127.0.0.1 --port 7124 --disable-mmap --disable-all-custom-nodes --disable-auto-launch \
  --extra-model-paths-config "$d/extra_models.yaml" \
  --input-directory "$d/input" --output-directory "$d/output" --user-directory "$d/user" \
  --temp-directory "$d/temp" > "$d/logs/host.comfy.log" 2>&1 < /dev/null &
echo "$! $(ps -o args= -p $!)" > "$d/logs/host.comfy.pid"
