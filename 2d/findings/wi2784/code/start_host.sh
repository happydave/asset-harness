#!/bin/bash
# WI 2784 arm (b): the VRAM sampler and an ephemeral ComfyUI from the host install (0.22.0) on 127.0.0.1:7124 with this
# work item's own folders; each PID recorded with its command line.  start_host.sh TAG
tag=$1 d=$HOME/wi2784/host
mkdir -p "$d/input" "$d/output" "$d/user" "$d/temp" "$HOME/wi2784/logs"
setsid bash "$HOME/wi2784/code/vram_sampler.sh" "$HOME/wi2784/logs/$tag.vram" > /dev/null 2>&1 < /dev/null &
echo "$! $(ps -o args= -p $!)" > "$HOME/wi2784/logs/$tag.sampler.pid"
cd /opt/comfyui
setsid taskset -c 24-31 /opt/comfyui-env/bin/python /opt/comfyui/main.py \
  --listen 127.0.0.1 --port 7124 --disable-mmap --disable-all-custom-nodes --disable-auto-launch \
  --input-directory "$d/input" --output-directory "$d/output" --user-directory "$d/user" \
  --temp-directory "$d/temp" > "$HOME/wi2784/logs/$tag.comfy.log" 2>&1 < /dev/null &
echo "$! $(ps -o args= -p $!)" > "$HOME/wi2784/logs/$tag.comfy.pid"
