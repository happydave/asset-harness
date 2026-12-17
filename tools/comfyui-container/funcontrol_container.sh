#!/usr/bin/env bash
# Bring up cinematic-engine WI 2579's ComfyUI container on ai2, as notdave, rootless podman: the WI 1611 image with
# the Wan2.2 Fun-Control and Fun-VACE fp8 pairs from ~/wi2579/models (extra_models.yaml), on 127.0.0.1:7124.
#
#   funcontrol_container.sh [main.py args...]
#
# Arguments, and EXTRA (word-split, as WI 2579's launch.sh took it), go to main.py: WI 2579's VACE run needed
# async offload and pinned memory off. Order: remove the old container if it has exited, clear a dead container's lock,
# probe the GPU, start; nothing starts when the old container is still running or the probe fails.
#
# Fun-Control fp8 without a LoRA can give an all-black clip with the default memory settings (2 of 3 clips in WI 2850;
# cause unknown). Until it is explained:
#   - start with: funcontrol_container.sh --disable-pinned-memory --disable-async-offload
#   - send one prompt per fresh container;
#   - check that a clip is not black before using it.
# To start again, first take the old container down, once its prompt has finished; the refusal prints how. If a prompt
# stalls, leave the container alone: killing one that holds the GPU can wedge the host until a reboot.
set -u

NAME=${COMFYUI_NAME:-wi2579}
PORT=${COMFYUI_PORT:-7124}
CPUS=${COMFYUI_CPUS:-24-31}       # taskset: conmon and the container inherit it (ai2 ledger, Fragilities)
W=$HOME/wi2579                    # models, extra_models.yaml, input, output
SRC=$HOME/wi1611/ComfyUI          # ComfyUI checkout + custom nodes, shared with WI 1611
S=/opt/comfyui/models             # the host's shared text encoders, VAE and LoRAs, read-only

HERE=$(dirname "$(readlink -f "$0")")
PREFLIGHT=$HERE/preflight.sh
[ -f "$PREFLIGHT" ] || { echo "funcontrol_container.sh: preflight.sh not found beside this script" >&2; exit 2; }
# shellcheck source=preflight.sh
. "$PREFLIGHT"

comfyui_replace_container "$NAME" || exit $?
comfyui_clear_stale_lock "$SRC"
comfyui_gpu_probe "$COMFYUI_IMAGE" "${COMFYUI_GPU_FLAGS[@]}" || exit $?

# shellcheck disable=SC2086
taskset -c "$CPUS" podman run -d --name "$NAME" \
  "${COMFYUI_GPU_FLAGS[@]}" \
  -p "127.0.0.1:${PORT}:8188" \
  -v "$SRC:/opt/comfyui" \
  -v "$S/text_encoders:/opt/comfyui/models/text_encoders:ro" \
  -v "$S/vae:/opt/comfyui/models/vae:ro" \
  -v "$S/loras:/opt/comfyui/models/loras:ro" \
  -v "$W/models:/wi2579models:ro" \
  -v "$W/extra_models.yaml:/wi2579/extra_models.yaml:ro" \
  -v "$W/input:/opt/comfyui/input" -v "$W/output:/opt/comfyui/output" \
  "$COMFYUI_IMAGE" \
  python main.py --listen 0.0.0.0 --port 8188 --disable-mmap --extra-model-paths-config /wi2579/extra_models.yaml \
  ${EXTRA-} "$@"
  # --listen 0.0.0.0 binds inside the container; the publish keeps it loopback-only on ai2.
  # --disable-mmap is a host fragility (WI 1054), not a preference.
