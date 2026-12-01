#!/usr/bin/env bash
# Preflight for a ComfyUI container of the WI 1611 image on ai2: clear a dead container's empty database lock, then
# run a bare-container 64x64 silu on the GPU with the launch's device flags, and refuse when it fails (ops WI 2833).
#
# Sourced by a launcher:
#   . preflight.sh; comfyui_clear_stale_lock "$SRC"; comfyui_gpu_probe "$IMAGE" "${COMFYUI_GPU_FLAGS[@]}" || exit $?
# Run as a wrapper:
#   preflight.sh --checkout <dir> [--replace <name>] [--image <ref>] [-- <launcher> [args...]]

COMFYUI_IMAGE=${COMFYUI_IMAGE:-localhost/wi1611-comfyui:0.34.6}
# WI 1064's ROCm flags, carried through WIs 1600/1611/1626/2579: what makes the R9700 work in the container.
COMFYUI_GPU_FLAGS=(--device /dev/kfd --device /dev/dri --group-add keep-groups --ipc=host
  -e ROCR_VISIBLE_DEVICES=0 -e HSA_ENABLE_SDMA=0)
COMFYUI_PROBE_TIMEOUT=${COMFYUI_PROBE_TIMEOUT:-180}
COMFYUI_EXIT_USAGE=2
COMFYUI_EXIT_PROBE=3

# The probe that faulted at 19:59:10 on 2026-11-29 and passed at 23:28 (WI 2833 evidence), with its sum tagged
# `silu` as WI 2789's 23:14 probes printed it, so a warning on the merged output cannot pose as the result.
COMFYUI_PROBE_PY='
import torch
print(torch.__version__, torch.cuda.is_available(), flush=True)
x=torch.randn(64,64,device="cuda")
print("alloc ok", flush=True)
print("silu", torch.nn.functional.silu(x).sum().item(), flush=True)
'

# Decides whether a lock file may be removed. Pure: it reads nothing.
#   $1 kind (regular|symlink|other|absent)  $2 size in bytes  $3 held (held|free|unknown)
#   $4 running containers mounting the checkout (a count, or "unknown")
comfyui_lock_is_stale() {
  [ "$1" = regular ] && [ "$2" = 0 ] && [ "$3" = free ] && [ "$4" = 0 ]
}

# Running containers with a mount whose source is $1 or inside it; prints a count, or fails if podman cannot say.
comfyui_checkout_mounters() {
  local dir ids out line n=0 hit=0
  dir=$(readlink -m -- "$1")
  ids=$(podman ps -q) || return 1
  [ -n "$ids" ] || { echo 0; return 0; }
  # shellcheck disable=SC2086
  out=$(podman inspect --format '{{range .Mounts}}{{.Source}}{{"\n"}}{{end}}--end--' $ids) || return 1
  while IFS= read -r line; do
    if [ "$line" = --end-- ]; then
      n=$((n + hit)); hit=0
      continue
    fi
    [ -n "$line" ] && line=$(readlink -m -- "$line")
    if [ -n "$line" ] && { [ "$line" = "$dir" ] || [ "${line#"$dir"/}" != "$line" ]; }; then hit=1; fi
  done <<<"$out"
  echo "$n"
}

# Removes <checkout>/user/comfyui.db.lock when comfyui_lock_is_stale says so; prints what it found and did.
comfyui_clear_stale_lock() {
  local lock=${1%/}/user/comfyui.db.lock kind size=0 held=unknown mounters
  COMFYUI_CHECKOUT=$1
  if [ -L "$lock" ]; then kind=symlink
  elif [ ! -e "$lock" ]; then kind=absent
  elif [ -f "$lock" ]; then kind=regular
  else kind=other
  fi
  if [ "$kind" = absent ]; then
    echo "preflight: no $lock"
    return 0
  fi
  if [ "$kind" = regular ]; then
    size=$(stat -c %s -- "$lock")
    # A read-only open without O_CREAT, so the check never creates the file. ComfyUI holds it with flock(2).
    held=$( { exec 9<"$lock"; } 2>/dev/null && { if flock -n 9; then echo free; else echo held; fi; } )
    held=${held:-unknown}
  fi
  mounters=$(comfyui_checkout_mounters "$1") || mounters=unknown
  if comfyui_lock_is_stale "$kind" "$size" "$held" "$mounters"; then
    rm -f -- "$lock" && echo "preflight: removed a dead container's empty $lock"
  else
    echo "preflight: kept $lock (kind $kind, $size bytes, lock $held, mounted by $mounters running containers)"
  fi
}

comfyui_refusal() {
  cat >&2 <<EOF
preflight: the GPU probe failed; ComfyUI was NOT started.
  Do not relaunch ComfyUI in a loop: on 2026-11-29 every container started in the five minutes after a ComfyUI
  container was killed holding the R9700 faulted at its first GPU kernel (ops WI 2833), and the fault cleared on its
  own later. Wait, and re-probe every 5 minutes; once a re-probe passes, run the launcher again:
    $1
  Before anything else, as notdave and without root, record into the work item's folder:
    dmesg --time-format iso
    coredumpctl list --since today; coredumpctl info   (the newest dump)
    ls -la /dev/shm
    the processes holding /dev/kfd: for p in /proc/[0-9]*; do ls -l \$p/fd 2>/dev/null | grep -q /dev/kfd && echo \${p#/proc/} \$(tr '\0' ' ' < \$p/cmdline); done
  Then ask the owner for a root read of /sys/kernel/debug/kfd/ (processes and queues) while it is failing.
  No GPU reset or module reload: it cleared without one.
EOF
}

# Runs the probe in a fresh container with the given device flags; returns 0 on a pass, COMFYUI_EXIT_PROBE otherwise.
comfyui_gpu_probe() {
  local image=$1; shift
  local name=comfyui-probe-$$ out rc
  # -k: python is PID 1 in the image and ignores the SIGTERM podman passes on (runbook step 8).
  out=$(timeout -k 10 "$COMFYUI_PROBE_TIMEOUT" podman run --rm --pull=never --network none --name "$name" "$@" \
    "$image" python -c "$COMFYUI_PROBE_PY" 2>&1)
  rc=$?
  if [ "$rc" != 0 ]; then
    podman rm -f -t 0 "$name" >/dev/null 2>&1
  fi
  local sum
  sum=$(printf '%s\n' "$out" | sed -n 's/^silu //p' | tail -n 1)
  if [ "$rc" = 0 ] && printf '%s\n' "$out" | grep -qx 'alloc ok' \
    && [[ $sum =~ ^-?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?$ ]]; then
    echo "preflight: GPU probe passed (silu sum $sum)"
    return 0
  fi
  {
    echo "preflight: GPU probe exit status $rc$(case $rc in 124|137) echo " (timed out after ${COMFYUI_PROBE_TIMEOUT} s)";; esac)"
    printf '%s\n' "$out" | tail -n 8 | sed 's/^/  | /'
  } >&2
  comfyui_refusal "$(comfyui_reprobe_command "$image")"
  return "$COMFYUI_EXIT_PROBE"
}

comfyui_reprobe_command() {
  local cmd
  cmd=$(printf '%q' "$(readlink -f "${BASH_SOURCE[0]}")")
  if [ -n "${COMFYUI_CHECKOUT-}" ]; then
    cmd+=" --checkout $(printf '%q' "$COMFYUI_CHECKOUT")"
  else
    cmd+=" --checkout <checkout>"
  fi
  if [ "$1" != localhost/wi1611-comfyui:0.34.6 ]; then
    cmd+=" --image $(printf '%q' "$1")"
  fi
  printf '%s' "$cmd"
}

comfyui_preflight_main() {
  local checkout='' replace='' image=$COMFYUI_IMAGE
  while [ $# -gt 0 ]; do
    case $1 in
      --checkout|--replace|--image)
        if [ $# -lt 2 ] || [ -z "$2" ]; then
          echo "preflight: $1 needs a value" >&2; checkout=''; break
        fi
        case $1 in
          --checkout) checkout=$2 ;;
          --replace) replace=$2 ;;
          --image) image=$2 ;;
        esac
        shift 2 ;;
      --) shift; break ;;
      *) echo "preflight: unknown argument $1" >&2; checkout=''; break ;;
    esac
  done
  if [ -z "$checkout" ]; then
    echo "usage: preflight.sh --checkout <dir> [--replace <name>] [--image <ref>] [-- <launcher> [args...]]" >&2
    return "$COMFYUI_EXIT_USAGE"
  fi
  if [ -n "$replace" ]; then
    podman rm -f "$replace" >/dev/null 2>&1
  fi
  comfyui_clear_stale_lock "$checkout"
  comfyui_gpu_probe "$image" "${COMFYUI_GPU_FLAGS[@]}" || return $?
  if [ $# -gt 0 ]; then
    exec "$@"
  fi
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  comfyui_preflight_main "$@"
  exit $?
fi
