#!/bin/bash
# Starts the ComfyUI container for comfyui.service (or, with the overrides below, a rehearsal instance).
# Detached with --sdnotify=conmon, so conmon is the unit's main process and the container's exit is the
# unit's. --init puts catatonit at PID 1, so podman stop's SIGTERM reaches Python.
#   run-comfyui.sh CIDFILE
# Overrides (environment): COMFY_NAME, COMFY_LISTEN, COMFY_PORT, COMFY_DATA (holds input/, output/,
# user/), COMFY_MODELS (mounted read-only), COMFY_IMAGE.
set -u
cd ~ || exit 1
cidfile=${1:?usage: run-comfyui.sh CIDFILE}
name=${COMFY_NAME:-comfyui}
listen=${COMFY_LISTEN:-0.0.0.0}
port=${COMFY_PORT:-8188}
data=${COMFY_DATA:-/opt/comfyui}
models=${COMFY_MODELS:-/opt/comfyui/models}
image=${COMFY_IMAGE:-localhost/comfyui-rocm:0.46.3}

exec podman run --cidfile="$cidfile" --cgroups=no-conmon --rm --sdnotify=conmon -d --replace --init \
	--name "$name" --network host --ipc=host \
	--device /dev/kfd --device /dev/dri --group-add keep-groups \
	-e HSA_ENABLE_SDMA=0 \
	-v "$models":/opt/comfyui/models:ro \
	-v "$data/input":/opt/comfyui/input \
	-v "$data/output":/opt/comfyui/output \
	-v "$data/user":/opt/comfyui/user \
	"$image" \
	sh -c "python /opt/check_gfx1151.py && exec python main.py --listen $listen --port $port --disable-async-offload --disable-pinned-memory"
