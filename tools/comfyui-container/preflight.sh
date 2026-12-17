#!/usr/bin/env bash
# Preflight for a ComfyUI container of the WI 1611 image on ai2: clear a dead container's empty database lock, then
# run a bare-container 64x64 silu on the GPU with the launch's device flags, and refuse when it fails (ops WI 2833).
#
# Nothing here kills, stops or force-removes a container, or signals a podman that is starting one: a container
# force-removed while it held the R9700 was followed by a wedge of ai2 until a reboot (asset-harness WI 2900). Time
# limits are on the waiting, and a container that is still running is left and named. Do not run a launcher under
# timeout: that signals its whole process group, and only the probe's podman is outside it.
#
# Sourced by a launcher, in this order:
#   . preflight.sh; comfyui_replace_container "$NAME" || exit $?; comfyui_clear_stale_lock "$SRC"
#   comfyui_gpu_probe "$IMAGE" "${COMFYUI_GPU_FLAGS[@]}" || exit $?
# Run as a wrapper:
#   preflight.sh --checkout <dir> [--replace <name>] [--image <ref>] [-- <launcher> [args...]]

COMFYUI_IMAGE=${COMFYUI_IMAGE:-localhost/wi1611-comfyui:0.34.6}
# WI 1064's ROCm flags: what makes the R9700 work in the container.
COMFYUI_GPU_FLAGS=(--device /dev/kfd --device /dev/dri --group-add keep-groups --ipc=host
  -e ROCR_VISIBLE_DEVICES=0 -e HSA_ENABLE_SDMA=0)
# How long to wait for the probe, in whole seconds, and how often to look.
COMFYUI_PROBE_TIMEOUT=${COMFYUI_PROBE_TIMEOUT:-180}
COMFYUI_PROBE_POLL=${COMFYUI_PROBE_POLL:-1}
COMFYUI_EXIT_USAGE=2
COMFYUI_EXIT_PROBE=3
COMFYUI_EXIT_RUNNING=4

# ops WI 2833's probe. The sum is tagged so a warning on the merged output cannot pose as the result.
COMFYUI_PROBE_PY='
import torch
print(torch.__version__, torch.cuda.is_available(), flush=True)
x=torch.randn(64,64,device="cuda")
print("alloc ok", flush=True)
print("silu", torch.nn.functional.silu(x).sum().item(), flush=True)
'

# Only for a podman that queries, or that removes without force: the limit ends the client, never a container.
comfyui_podman() { timeout -k 5 20 podman "$@"; }

# Prints the state podman gives container $1, "absent", or "unknown" when podman does not say.
comfyui_container_state() {
  local state
  state=$(comfyui_podman ps -a --filter "name=^$1\$" --format '{{.State}}' 2>/dev/null) || state=unknown
  echo "${state:-absent}"
}

# Decides whether a container may be removed, from its state. Pure: it reads nothing.
comfyui_may_remove() { [ "$1" = exited ] || [ "$1" = created ]; }

# Removes a launcher's old container once it has exited; refuses one in any other state.
comfyui_replace_container() {
  local name=$1 state
  state=$(comfyui_container_state "$name")
  [ "$state" != absent ] || return 0
  if comfyui_may_remove "$state" && comfyui_podman rm "$name" >/dev/null; then
    echo "preflight: removed the old container $name ($state)"
    return 0
  fi
  cat >&2 <<EOF
preflight: the old container $name was NOT removed (state: $state), and nothing was started.
  Do not force-remove it: if it holds the R9700, that can wedge the host until a reboot (asset-harness WI 2900).
  If it is running, with its queue empty and dmesg clean, take it down, then run the launcher again:
    curl -sf -X POST -H 'Content-Type: application/json' -d '{"unload_models": true, "free_memory": true}' http://127.0.0.1:<its port>/free
    grep . /sys/class/drm/card*/device/mem_info_vram_used    (wait until the R9700's is below 4294967296)
    podman kill -s INT $name    (only with the queue still empty and dmesg still clean)
    podman ps -a --filter 'name=^$name\$' --format '{{.Status}}'    (wait until it reads Exited)
    podman rm $name
  If /free fails or the VRAM does not fall, send no signal. Then, or if it is stalled or does not exit, leave it alone
  and report it.
EOF
  return "$COMFYUI_EXIT_RUNNING"
}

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
  ids=$(comfyui_podman ps -q) || return 1
  [ -n "$ids" ] || { echo 0; return 0; }
  # shellcheck disable=SC2086
  out=$(comfyui_podman inspect --format '{{range .Mounts}}{{.Source}}{{"\n"}}{{end}}--end--' $ids) || return 1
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

#   $1 the re-probe command  $2 "name state" of each probe container left behind, or nothing
comfyui_refusal() {
  echo "preflight: the GPU probe failed; ComfyUI was NOT started." >&2
  if [ -n "${2-}" ]; then
    echo "  A probe container was left alone (name, state):" >&2
    printf '%s\n' "$2" | sed 's/^/    /' >&2
    cat >&2 <<EOF
  Do not kill, stop or force-remove it: if it holds the R9700, that can wedge the host until a reboot (asset-harness
  WI 2900). Look at it with:
    podman ps -a --filter name=comfyui-probe-
  Once it reads Exited, save its podman logs, remove it with plain podman rm, never with -f, and only then re-probe.
  If it does not exit, or never appears, leave it alone, do not re-probe, and report it.
EOF
  fi
  cat >&2 <<EOF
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
  local name=comfyui-probe-$$ limit=$COMFYUI_PROBE_TIMEOUT
  local reprobe found log client end what keep='' left='' state=absent rc=unknown out='' sum
  if ! [[ $limit =~ ^[1-9][0-9]*$ ]]; then
    echo "preflight: COMFYUI_PROBE_TIMEOUT is '$limit', not a positive number of seconds; nothing was started" >&2
    return "$COMFYUI_EXIT_USAGE"
  fi
  reprobe=$(comfyui_reprobe_command "$image")
  found=$(comfyui_podman ps -a --filter 'name=^comfyui-probe-' --format '{{.Names}} {{.State}}') \
    || { echo "preflight: podman did not list its containers, so no GPU probe was started" >&2
         comfyui_refusal "$reprobe"; return "$COMFYUI_EXIT_PROBE"; }
  if [ -n "$found" ]; then
    echo "preflight: an earlier probe container is still there, so no GPU probe was started" >&2
    comfyui_refusal "$reprobe" "$found"
    return "$COMFYUI_EXIT_PROBE"
  fi
  log=$(mktemp) || { echo "preflight: no temporary file, so no GPU probe was started" >&2; return "$COMFYUI_EXIT_PROBE"; }

  echo "preflight: probing the GPU in container $name; waiting up to $limit s"
  # In a session of its own, so a signal to the caller's process group or terminal does not reach a starting podman.
  setsid -w podman run -d --pull=never --network none --name "$name" "$@" "$image" python -c "$COMFYUI_PROBE_PY" \
    >"$log" 2>&1 </dev/null &
  client=$!
  end=$((SECONDS + limit))
  while :; do
    if [ -n "$client" ] && ! kill -0 "$client" 2>/dev/null; then
      wait "$client"; rc=$?; client=''
      [ "$rc" = 0 ] || break
    fi
    [ -n "$client" ] || state=$(comfyui_container_state "$name")
    [ "$state" != exited ] && [ "$SECONDS" -lt "$end" ] || break
    sleep "$COMFYUI_PROBE_POLL"
  done

  if [ -n "$client" ]; then
    what="podman has not answered the probe's start: timed out after $limit s of waiting; its container may still appear"
    keep=1 state=$(comfyui_container_state "$name")
  elif [ "$rc" != 0 ]; then
    what="GPU probe exit status $rc, from podman run" out=$(cat "$log") state=$(comfyui_container_state "$name")
  elif [ "$state" != exited ]; then
    what="GPU probe has not ended: timed out after $limit s of waiting" keep=1
  elif out=$(comfyui_podman logs "$name" 2>&1) \
    && rc=$(comfyui_podman inspect -f '{{.State.ExitCode}}' "$name" 2>/dev/null); then
    what="GPU probe exit status $rc"
  else
    what="GPU probe ended, but podman did not give its output and exit status" keep=1 rc=unknown
  fi
  rm -f -- "$log"
  if [ -n "$keep" ]; then
    left="$name $state"
  elif [ "$state" != absent ]; then
    { comfyui_may_remove "$state" && comfyui_podman rm "$name" >/dev/null 2>&1; } || left="$name $state"
  fi

  sum=$(printf '%s\n' "$out" | sed -n 's/^silu //p' | tail -n 1)
  if [ "$rc" = 0 ] && printf '%s\n' "$out" | grep -qx 'alloc ok' \
    && [[ $sum =~ ^-?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?$ ]]; then
    echo "preflight: GPU probe passed (silu sum $sum)"
    [ -z "$left" ] || echo "preflight: its container could not be removed; before the next probe: podman rm $name"
    return 0
  fi
  {
    echo "preflight: $what"
    [ -z "$out" ] || printf '%s\n' "$out" | tail -n 8 | sed 's/^/  | /'
  } >&2
  comfyui_refusal "$reprobe" "$left"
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
    comfyui_replace_container "$replace" || return $?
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
