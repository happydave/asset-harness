#!/usr/bin/env bash
# The TRELLIS.2 lane's GPU steps on ai2, one at a time and fail-closed: a container killed while it holds the R9700
# can wedge the host (WI 2900), so nothing here kills or force-removes one, and any doubt stops the next step.
#
#   ai2_lane.sh probe                      the preflight alone
#   ai2_lane.sh gate TAG GUARD             the live gate in its own container; GUARD is 1 (installed) or 0 (off)
#   ai2_lane.sh run TAG SCRIPT [ARGS]      a lane script in its own container, with no network; logs in runs/TAG
#   ai2_lane.sh serve                      start the server on 127.0.0.1:7121
#   ai2_lane.sh tail IMAGE SEED PREFIX     one geometry-tail prompt on that server
#   ai2_lane.sh graph GRAPH.json           one API graph (template_to_api.py) on that server, textures included
#   ai2_lane.sh down                       free the card, stop the server with SIGINT, remove it; runs under STOP
#   ai2_lane.sh faults < KERNEL_LOG        print the fault lines
#   ai2_lane.sh verdict GUARD RC LOG       does a gate's log show a completed gate
#   ai2_lane.sh may-stop QUEUE FAULTS      may the server be stopped
#
# Launch detached from ssh, with a log. Needs preflight.sh (tools/comfyui-container/) beside this file.
# State in $LANE_ROOT: UNTIL (the reeve claim's end, epoch seconds, written by the operator), STOP (why no step may
# start), RUNNING (the step in progress; serve leaves it for down) and BUSY (a tail, a graph or a down has the server).
# The runbook says who clears STOP, RUNNING and BUSY, and when.
set -u

ROOT=${LANE_ROOT:-$HOME/wi1767}
MODELS=${LANE_MODELS:-$HOME/wi1600/models}
IMAGE=${LANE_IMAGE:-localhost/wi1600-comfyui:0.37.2}
CORES=${LANE_CORES:-8-15,24-31}
POLL=${LANE_POLL:-5}
PROBE_LIMIT=${LANE_PROBE_LIMIT:-300}
GATE_LIMIT=${LANE_GATE_LIMIT:-600}
RUN_LIMIT=${LANE_RUN_LIMIT:-3600}
TAIL_LIMIT=${LANE_TAIL_LIMIT:-1800}
GRAPH_LIMIT=${LANE_GRAPH_LIMIT:-5400}
DOWN_LIMIT=${LANE_DOWN_LIMIT:-180}
NAME=wi1767
PORT=7121
URL=http://127.0.0.1:$PORT
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MEMORY_FLAGS=(--disable-mmap --disable-pinned-memory --disable-async-offload)
GIB=1073741824

# A crash unrelated to the GPU that ai2's kernel log still holds: torchvision's, in a container with no GPU (WI 3284). An
# entry goes when the host reboots, which clears the log.
KNOWN='python[170760]: segfault at fffffffe4bf30b84 ip 0000711e7f580f38'
FAULTS='bad page|corrupted page|oops|general protection|segfault|traps:|rcu.*stall|unable to handle|lockup'
FAULTS+='|kernel bug at|list_(add|del) corruption|blocked for more than|amdgpu.*(page fault|reset|timeout|timed out|\bhang\b|failed|\*error\*)'

say() { echo "$(date '+%F %T') $*"; }
refuse() { say "refused: $*" >&2; exit 1; }
halt() { say "STOP: $*" | tee -a "$ROOT/STOP" >&2; exit 1; }

fault_lines() { grep -vF "$KNOWN" | grep -iE "$FAULTS"; }

may_stop() { [ "${1-}" = 0 ] && [ "${2-}" = 0 ]; }

# A gate that raised an exception also exits 1, so an unguarded failure counts only with its run lines.
verdict() {
  local guard=${1-} rc=${2-} log=${3-} flag
  for flag in disable_mmap disable_pinned_memory disable_async_offload; do
    grep -qE "^gate: .*\b$flag True\b" "$log" || { echo "no '$flag True' in the gate's settings line"; return 1; }
  done
  [ "$(grep -cE '^run [0-9]+: .* vertices [0-9]+ ' "$log")" = 2 ] || { echo "not two run lines"; return 1; }
  case $guard in
    1) grep -qx 'rocm_gemm_guard installed: True' "$log" || { echo "the guard was not installed"; return 1; }
       [ "$rc" = 0 ] || { echo "the guarded gate exited $rc"; return 1; } ;;
    0) grep -qx 'rocm_gemm_guard installed: False' "$log" || { echo "the guard was not off"; return 1; }
       [ "$rc" = 0 ] || { [ "$rc" = 1 ] && grep -q '^FAILED on runs' "$log"; } \
         || { echo "the unguarded gate exited $rc with no count failure"; return 1; } ;;
    *) echo "GUARD must be 0 or 1"; return 1 ;;
  esac
}

kernel_faults() {
  local log
  log=$(timeout 20 dmesg) && [ -n "$log" ] || { echo unknown; return; }
  fault_lines <<<"$log" | wc -l
}

check_log() {
  local n
  n=$(kernel_faults)
  [ "$n" = 0 ] || halt "$1: fault lines in the kernel log: $n"
}

vram_file() {
  local total
  [ -n "${LANE_VRAM-}" ] && { echo "$LANE_VRAM"; return; }
  for total in /sys/class/drm/card*/device/mem_info_vram_total; do
    [ "$(cat "$total")" -gt $((24 * GIB)) ] && { echo "${total%total}used"; return; }
  done
}

vram_below() {
  local used
  used=$(cat "$(vram_file)" 2>/dev/null)
  [[ $used =~ ^[0-9]+$ ]] && [ "$used" -lt "$1" ]
}

time_for() {
  local until
  until=$(cat "$ROOT/UNTIL" 2>/dev/null)
  [[ $until =~ ^[0-9]+$ ]] && [ $(($(date +%s) + $1 + 600)) -le "$until" ]
}

begin() {
  local step=$1 limit=$2 names
  [ ! -e "$ROOT/STOP" ] || refuse "STOP stands: $(cat "$ROOT/STOP")"
  [ ! -e "$ROOT/RUNNING" ] || refuse "a step has not ended: $(cat "$ROOT/RUNNING")"
  [ ! -e "$ROOT/BUSY" ] || refuse "a step is using the server: $(cat "$ROOT/BUSY")"
  check_log "before $step"
  names=$(timeout 20 podman ps -a --format '{{.Names}}') || refuse "podman ps did not answer"
  ! grep -E "^($NAME|comfyui-probe-)" <<<"$names" >&2 || refuse "a container of the lane or a probe exists"
  vram_below "$GIB" || refuse "the R9700 is not empty, or its VRAM cannot be read"
  time_for $((PROBE_LIMIT + limit)) || refuse "the claim (UNTIL) ends too soon for $step, or is not recorded"
  (set -C; say "$step (pid $$)" >"$ROOT/RUNNING") 2>/dev/null || refuse "another step took RUNNING first"
  timeout 20 dmesg | grep 'hogged CPU' >"$ROOT/hogged.before"
}

# Prints the kernel's new "hogged CPU" lines: a record of GPU driver work, not a fault.
finish() {
  check_log "after $1"
  timeout 20 dmesg | grep 'hogged CPU' | grep -vxFf "$ROOT/hogged.before"
  rm -f "$ROOT/RUNNING"
  say "$1: done"
}

# Waits for a child of this script. Past the limit the child is left alone.
wait_child() {
  local pid=$1 limit=$2 what=$3 end
  end=$(($(date +%s) + limit))
  while kill -0 "$pid" 2>/dev/null; do
    check_log "during $what"
    [ "$(date +%s)" -lt "$end" ] || halt "$what has not ended in $limit s; its container is left alone"
    sleep "$POLL"
  done
  wait "$pid"
}

state() { timeout 20 podman inspect -f '{{.State.Status}}' "$NAME" 2>/dev/null; }

wait_exited() {
  local limit=$1 what=$2 end
  end=$(($(date +%s) + limit))
  until [ "$(state)" = exited ]; do
    check_log "during $what"
    [ "$(date +%s)" -lt "$end" ] || halt "$what has not exited in $limit s; its container is left alone"
    sleep "$POLL"
  done
}

# The preflight stops waiting first, after COMFYUI_PROBE_TIMEOUT, and names the container it leaves in the log.
run_probe() {
  local log=$1
  (
    comfyui_clear_stale_lock "$ROOT/ComfyUI"
    comfyui_gpu_probe "$IMAGE" "${COMFYUI_GPU_FLAGS[@]}"
  ) >"$log" 2>&1 &
  wait_child $! "$PROBE_LIMIT" "the probe" || halt "the probe failed; see $log"
  [ ! -e "$ROOT/STOP" ] || refuse "STOP appeared during the probe: $(cat "$ROOT/STOP")"
  check_log "after the probe"
  grep 'GPU probe passed' "$log" || halt "the probe printed no pass; see $log"
}

run_container() {
  podman run -d --pull=never --name "$NAME" "${COMFYUI_GPU_FLAGS[@]}" -w /opt/comfyui \
    -v "$ROOT/ComfyUI:/opt/comfyui" -v "$MODELS:/opt/comfyui/models:ro" -v "$HERE:/opt/lane:ro" \
    -v "$ROOT/input:/opt/comfyui/input" -v "$ROOT/output:/opt/comfyui/output" "$@"
}

# A tag can move, and two images can give one vertex count, so a run keeps its image's full ID.
note_image() { timeout 20 podman inspect -f '{{.Image}}' "$NAME" >"$1/image.txt" 2>&1; }

# One script in a container that exits by itself: STEP, its folder, its limit, then run_container's arguments. Sets RC.
one_shot() {
  local step=$1 dir=$2 limit=$3
  shift 3
  run_container --network none "$@" >"$dir/container.txt" 2>&1 \
    || halt "$step: podman run failed; see $dir/container.txt"
  note_image "$dir"
  wait_exited "$limit" "$step"
  RC=$(podman inspect -f '{{.State.ExitCode}}' "$NAME")
  podman logs "$NAME" >"$dir/${step%% *}.log" 2>&1
  podman rm "$NAME" >/dev/null || halt "$step: the exited container could not be removed"
}

gate() {
  local tag=${1-} guard=${2-} dir why env=()
  [[ $tag =~ ^[a-z0-9-]+$ ]] && [[ $guard =~ ^[01]$ ]] || refuse "usage: gate TAG GUARD (0 or 1)"
  dir=$ROOT/runs/$tag
  [ ! -e "$dir" ] || refuse "$dir exists; choose a new tag"
  begin "gate $tag guard=$guard" "$GATE_LIMIT"
  mkdir -p "$dir"
  run_probe "$dir/probe.log"
  [ "$guard" = 1 ] || env=(-e ROCM_GEMM_GUARD=0)
  one_shot "gate $tag" "$dir" "$GATE_LIMIT" "${env[@]}" "$IMAGE" python /opt/lane/test_trellis2_rocm_guard_live.py \
    /opt/comfyui/output/crate_1024.pt 6481922 2 "${MEMORY_FLAGS[@]}"
  grep -E '^(run [0-9]+:|FAILED|all runs)' "$dir/gate.log"
  why=$(verdict "$guard" "$RC" "$dir/gate.log") || halt "gate $tag: $why; see $dir/gate.log"
  finish "gate $tag (exit $RC)"
}

run_script() {
  local tag=${1-} script=${2-} dir
  [[ $tag =~ ^[a-z0-9-]+$ ]] && [[ $script =~ ^[A-Za-z0-9_]+\.py$ ]] && [ -f "$HERE/$script" ] \
    || refuse "usage: run TAG SCRIPT [ARGS]; SCRIPT is a Python file beside this script"
  shift 2
  dir=$ROOT/runs/$tag
  [ ! -e "$dir" ] || refuse "$dir exists; choose a new tag"
  begin "run $tag" "$RUN_LIMIT"
  mkdir -p "$dir"
  run_probe "$dir/probe.log"
  one_shot "run $tag" "$dir" "$RUN_LIMIT" "$IMAGE" python "/opt/lane/$script" "$@"
  [ "$RC" = 0 ] || halt "run $tag: $script exited $RC; see $dir/run.log"
  finish "run $tag"
}

# Counts the entries of /queue (running and pending) or /history.
entries() {
  curl -s -m 10 "$URL/$1" | python3 -c 'import json, sys
d = json.load(sys.stdin)
print(len(d["queue_running"]) + len(d["queue_pending"]) if "queue_running" in d else len(d))' 2>/dev/null || echo unknown
}

serve() {
  local end
  begin serve "$TAIL_LIMIT"
  mkdir -p "$ROOT/runs/serve"
  run_probe "$ROOT/runs/serve/probe.log"
  run_container -p "127.0.0.1:$PORT:$PORT" "$IMAGE" python main.py --listen 0.0.0.0 --port "$PORT" \
    "${MEMORY_FLAGS[@]}" >"$ROOT/runs/serve/container.txt" 2>&1 || halt "serve: podman run failed"
  note_image "$ROOT/runs/serve"
  end=$(($(date +%s) + PROBE_LIMIT))
  until curl -s -m 5 -o /dev/null "$URL/system_stats"; do
    check_log "during serve"
    [ "$(date +%s)" -lt "$end" ] || halt "serve: no answer on $URL in $PROBE_LIMIT s"
    sleep "$POLL"
  done
  check_log "after serve"
  say "serving on $URL"
}

need_server() {
  grep -qE '^[-0-9]+ [:0-9]+ serve \(pid' "$ROOT/RUNNING" 2>/dev/null && [ "$(state)" = running ] \
    || refuse "no server of this script is running"
}

# One prompt or down at a time: between a prompt's checks and its arrival, the queue still reads empty.
take_server() { (set -C; say "$1 (pid $$)" >"$ROOT/BUSY") 2>/dev/null || refuse "a step is using the server: $(cat "$ROOT/BUSY")"; }
leave_server() { rm -f "$ROOT/BUSY"; }

# One prompt on the server: STEP NAME, its limit, and the driver's command line, in which @DIR@ is the run's folder.
prompt() {
  local step=$1 name=$2 limit=$3 dir=$ROOT/runs/$2 driver
  shift 3
  [ ! -e "$ROOT/STOP" ] || refuse "STOP stands: $(cat "$ROOT/STOP")"
  need_server
  check_log "before $step"
  time_for "$limit" || refuse "the claim (UNTIL) ends too soon for $step, or is not recorded"
  [ ! -e "$dir" ] || refuse "$dir exists; choose a new prefix"
  take_server "$step $name"
  [ "$(entries queue)" = 0 ] && [ "$(entries history)" = 0 ] \
    || { leave_server; refuse "the server has run a prompt, or does not answer"; }
  mkdir -p "$dir"
  [ "$step" != graph ] || cp "$GRAPH" "$dir/graph.json" \
    || { rm -f "$dir/graph.json"; rmdir "$dir"; leave_server; refuse "cannot copy $GRAPH"; }
  note_image "$dir"
  bash "$HERE/gpu_sample.sh" "$dir/gpu.tsv" &
  # shellcheck disable=SC2064
  trap "kill $!" EXIT
  python3 "${@//@DIR@/$dir}" >"$dir/driver.log" 2>&1 &
  driver=$!
  wait_child "$driver" "$limit" "$step $name"
  podman logs "$NAME" >"$dir/server.log" 2>&1
  # A driver that lost the server for a moment ends while its prompt runs on.
  grep -q '^DONE ' "$dir/driver.log" || [ "$(entries queue)" = 0 ] \
    || halt "$step $name: the driver ended, but its prompt may still be running; see $dir/driver.log"
  leave_server
  check_log "after $step"
  ! grep -iE '\bloaded partially' "$dir/server.log" || halt "$step $name: a model loaded partially"
  grep '^DONE status=success ' "$dir/driver.log" || halt "$step $name: no success; see $dir/driver.log"
}

tail_prompt() {
  local prefix=${3-}
  [ -n "$prefix" ] || refuse "usage: tail IMAGE SEED PREFIX"
  prompt tail "$(basename "$prefix")" "$TAIL_LIMIT" "$HERE/run_trellis2_full.py" "$1" "$2" "$prefix"
}

# Prints the run's name, the last part of the graph's one Save3DAdvanced prefix, or says why the graph cannot run.
graph_name() {
  python3 - "$1" "$ROOT/input" <<'P'
import json, pathlib, re, sys
try:
    nodes = list(json.load(open(sys.argv[1])).values())
    saves = [n["inputs"]["filename_prefix"] for n in nodes if n["class_type"] == "Save3DAdvanced"]
    images = [n["inputs"]["image"] for n in nodes if n["class_type"] == "LoadImage"]
except (OSError, ValueError, AttributeError, KeyError, TypeError) as why:
    sys.exit(f"not an API graph: {why!r}")
if len(saves) != 1 or not re.fullmatch(r"3d/[A-Za-z0-9_-]+", str(saves[0])):
    sys.exit(f"needs one Save3DAdvanced node with a prefix 3d/NAME, has {saves}")
for image in images:
    if not (pathlib.Path(sys.argv[2]) / str(image)).is_file():
        sys.exit(f"the input image {image} is not in {sys.argv[2]}")
print(saves[0].removeprefix("3d/"))
P
}

# The driver's own timeout is past the limit, so the script's check ends the wait.
graph_prompt() {
  local name
  GRAPH=${1-}
  [ -n "$GRAPH" ] || refuse "usage: graph GRAPH.json"
  name=$(graph_name "$GRAPH") || refuse "$GRAPH cannot run"
  prompt graph "$name" "$GRAPH_LIMIT" "$HERE/run_api_graph.py" @DIR@/graph.json "$URL" "$((GRAPH_LIMIT + 600))"
}

# Until SIGINT is sent the server is as it was, so a halt gives it back and down can be tried again.
down() {
  local end
  need_server
  take_server down
  may_stop "$(entries queue)" "$(kernel_faults)" \
    || { leave_server; halt "down: the queue or the kernel log is not clean; nothing was sent"; }
  curl -s -m 30 -X POST -H 'Content-Type: application/json' -d '{"unload_models": true, "free_memory": true}' \
    "$URL/free" >/dev/null || { leave_server; halt "down: /free did not answer; no signal was sent"; }
  end=$(($(date +%s) + DOWN_LIMIT))
  until vram_below $((4 * GIB)); do
    [ "$(date +%s)" -lt "$end" ] || { leave_server; halt "down: VRAM did not fall after /free; no signal was sent"; }
    sleep "$POLL"
  done
  may_stop "$(entries queue)" "$(kernel_faults)" \
    || { leave_server; halt "down: the queue or the kernel log changed; no signal was sent"; }
  podman kill -s INT "$NAME" >/dev/null || halt "down: SIGINT could not be sent"
  wait_exited "$DOWN_LIMIT" "the server after SIGINT"
  podman logs "$NAME" >"$ROOT/runs/serve/server.log" 2>&1
  podman rm "$NAME" >/dev/null || halt "down: the exited container could not be removed"
  leave_server
  finish down
}

case ${1-} in
  faults) fault_lines; exit 0 ;;
  verdict) shift; verdict "$@"; exit $? ;;
  may-stop) shift; may_stop "$@"; exit $? ;;
  probe|gate|run|serve|tail|graph|down) ;;
  *) sed -n '5,14p' "${BASH_SOURCE[0]}" >&2; exit 2 ;;
esac

# shellcheck source=/dev/null
. "$HERE/preflight.sh" || refuse "no preflight.sh beside this script"
taskset -cp "$CORES" $$ >/dev/null || refuse "cannot pin to cores $CORES"
step=$1
shift
case $step in
  probe|gate|run|serve)
    declare -F comfyui_replace_container >/dev/null \
      || refuse "the preflight.sh beside this script is an old one, which force-removes its probe; copy the pair together" ;;
esac
case $step in
  probe) begin probe 0; run_probe "$ROOT/probe.log"; finish probe ;;
  gate) gate "$@" ;;
  run) run_script "$@" ;;
  serve) serve ;;
  tail) tail_prompt "$@" ;;
  graph) graph_prompt "$@" ;;
  down) down ;;
esac
