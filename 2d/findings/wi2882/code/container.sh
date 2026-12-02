#!/usr/bin/env bash
# WI 2882 (from WI 2784's container.sh): the WI 1611 image (ComfyUI 0.34.6) on ai2 as notdave, rootless podman, on 127.0.0.1:7124.
# Qwen-Image-Edit-2511 int8 from ~/wi1599/models and Wan-Animate-2 from ~/wi2784/models, read-only, through
# extra_models.yaml; the shared text encoders read-only. No loras folder is mounted from either work item.
#   container.sh TAG [main.py args...]
set -u
TAG=$1; shift
NAME=wi2882; PORT=7124; CPUS=24-31
W=$HOME/wi2882; SRC=$HOME/wi1611/ComfyUI; S=/opt/comfyui/models
. "$W/comfyui-container/preflight.sh"
mkdir -p "$W/logs" "$W/input" "$W/output"
podman rm -f "$NAME" >/dev/null 2>&1
comfyui_clear_stale_lock "$SRC"
comfyui_gpu_probe "$COMFYUI_IMAGE" "${COMFYUI_GPU_FLAGS[@]}" || exit $?
setsid bash "$W/code/vram_sampler.sh" "$W/logs/$TAG.vram" > /dev/null 2>&1 < /dev/null &
echo "$! $(ps -o args= -p $!)" > "$W/logs/$TAG.sampler.pid"
taskset -c "$CPUS" podman run -d --name "$NAME" \
  "${COMFYUI_GPU_FLAGS[@]}" \
  -p "127.0.0.1:${PORT}:8188" \
  -v "$SRC:/opt/comfyui" \
  -v "$S/text_encoders:/opt/comfyui/models/text_encoders:ro" \
  -v "$HOME/wi1599/models/diffusion_models:/m1599/diffusion_models:ro" \
  -v "$HOME/wi1599/models/text_encoders:/m1599/text_encoders:ro" \
  -v "$HOME/wi1599/models/vae:/m1599/vae:ro" \
  -v "$HOME/wi2784/models:/m2784:ro" \
  -v "$W/code/extra_models.yaml:/wi2882/extra_models.yaml:ro" \
  -v "$W/input:/opt/comfyui/input" -v "$W/output:/opt/comfyui/output" \
  "$COMFYUI_IMAGE" \
  python main.py --listen 0.0.0.0 --port 8188 --disable-mmap --extra-model-paths-config /wi2882/extra_models.yaml "$@"
echo "container $(podman inspect -f '{{.Id}} {{.State.Pid}}' $NAME)" > "$W/logs/$TAG.container"
