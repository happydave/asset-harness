#!/bin/bash
# Start the VRAM sampler and an ephemeral ComfyUI from the host install; record each PID with its command line.
tag=$1 d=$HOME/wi2872
cd "$d" || exit 1
mkdir -p logs input output user temp
setsid bash "$d/code/vram_sampler.sh" "$d/logs/$tag.vram" > /dev/null 2>&1 < /dev/null &
echo "$! $(ps -o args= -p $!)" > "$d/logs/$tag.sampler.pid"
cd /opt/comfyui
setsid taskset -c 24-31 /opt/comfyui-env/bin/python /opt/comfyui/main.py \
  --listen 127.0.0.1 --port 7124 --disable-mmap --disable-all-custom-nodes --disable-auto-launch \
  --input-directory "$d/input" --output-directory "$d/output" --user-directory "$d/user" \
  --temp-directory "$d/temp" --extra-model-paths-config "$d/code/extra_model_paths.yaml" > "$d/logs/$tag.comfy.log" 2>&1 < /dev/null &
echo "$! $(ps -o args= -p $!)" > "$d/logs/$tag.comfy.pid"
