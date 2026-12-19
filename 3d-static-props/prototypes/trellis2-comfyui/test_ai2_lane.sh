#!/usr/bin/env bash
# Offline test of ai2_lane.sh: podman, curl, dmesg, both prompt drivers and the sampler are doubles that run nothing real.
#   test_ai2_lane.sh [PREFLIGHT]      (default: the repository's tools/comfyui-container/preflight.sh)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PREFLIGHT=${1:-$HERE/../../../tools/comfyui-container/preflight.sh}
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
pass=0
fail=0
ok() { if "${@:2}"; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "FAIL: $1"; fi; }
no() { if "${@:2}"; then fail=$((fail + 1)); echo "FAIL: $1"; else pass=$((pass + 1)); fi; }

mkdir "$T/lane" "$T/bin"
cp "$HERE/ai2_lane.sh" "$PREFLIGHT" "$T/lane/"
cat >"$T/lane/gpu_sample.sh" <<'D'
echo "$1" >"$T/sampler"
D
cat >"$T/lane/run_trellis2_full.py" <<'D'
import os, sys, time
with open(os.environ["T"] + "/calls", "a") as calls:
    calls.write(" ".join(["driver", os.path.basename(sys.argv[0])] + sys.argv[1:]) + "\n")
time.sleep(float(os.environ.get("D_DRIVER_SLEEP", 0)))
if os.environ.get("D_DRIVER_FAULT"):
    with open(os.environ["T"] + "/dmesg", "a") as log:
        log.write("Oops: 000d\n")
    time.sleep(float(os.environ["D_DRIVER_FAULT"]))
print(os.environ.get("D_DRIVER", "DONE status=success completed=True elapsed=1s"))
D
cp "$T/lane/run_trellis2_full.py" "$T/lane/run_api_graph.py"
cat >"$T/bin/podman" <<'D'
#!/usr/bin/env bash
echo "podman $*" >>"$T/calls"
probe=$T/probe/$(grep -oE -m 1 'comfyui-probe-[0-9]+' <<<"$*") # each probe's state, by name
case "$*" in
  ps*--filter*) # the preflight: any probe container, then the state of its own
    [[ $* == *Names* ]] || cat "$probe" 2>/dev/null ;;
  ps*) [ -n "${D_RACE-}" ] && echo other >"$LANE_ROOT/RUNNING"; echo "${D_NAMES-}"; exit "${D_PS_RC:-0}" ;;
  run*comfyui-probe-*) [ -n "${D_STOP_IN_PROBE-}" ] && echo test >"$LANE_ROOT/STOP"
    echo running >"$probe"
    (sleep "${D_PROBE_SLEEP:-0}"
     [ -n "${D_PROBE_FAULT-}" ] && { echo 'Oops: 000d' >>"$T/dmesg"; sleep "$D_PROBE_FAULT"; }
     [ -n "${D_PROBE_STAYS-}" ] || echo exited >"$probe") >/dev/null 2>&1 & ;;
  logs*comfyui-probe-*) [ "${D_PROBE_RC:-0}" != 0 ] || printf 'alloc ok\nsilu 12.5\n' ;;
  *ExitCode*comfyui-probe-*) echo "${D_PROBE_RC:-0}" ;;
  rm*comfyui-probe-*) rm -f "$probe" ;;
  run*) [ -n "${D_FAULT_IN_RUN-}" ] && echo 'BUG: Bad page map in process python' >>"$T/dmesg"; echo id; exit "${D_RUN_RC:-0}" ;;
  *State.Status*) if [ -n "${D_STATE-}" ]; then echo "$D_STATE"; elif [ -e "$T/up" ]; then echo running; else echo exited; fi ;;
  kill*) [ -n "${D_DEAF-}" ] || rm -f "$T/up" ;;
  rm*) exit "${D_RM_RC:-0}" ;;
  *State.ExitCode*) echo "${D_RC:-0}" ;;
  *{{.Image}}*) echo sha-of-the-image ;;
  logs*) cat "$T/log" ;;
esac
D
cat >"$T/bin/curl" <<'D'
#!/usr/bin/env bash
echo "curl $*" >>"$T/calls"
case "$*" in
  */system_stats) exit "${D_STATS_RC:-0}" ;;
  */queue) if [ -n "${D_QUEUE_RUN+set}" ] && grep -q ^driver "$T/calls"; then echo "$D_QUEUE_RUN"; exit; fi # once a prompt is in
    if [ -n "${D_QUEUE_LATER-}" ] && [ -e "$T/freed" ]; then echo "$D_QUEUE_LATER"; exit; fi
    echo "${D_QUEUE-{\"queue_running\": [], \"queue_pending\": []\}}" ;;
  */history) echo "${D_HISTORY-{\}}" ;;
  */free) : >"$T/freed"; [ -n "${D_VRAM_STAYS-}" ] || echo 700000000 >"$LANE_VRAM"; exit "${D_FREE_RC:-0}" ;;
esac
D
printf '#!/usr/bin/env bash\ncat "$T/dmesg"; exit "${D_DMESG_RC:-0}"\n' >"$T/bin/dmesg"
printf '#!/usr/bin/env bash\necho "timeout $*" >>"$T/calls"; exec /usr/bin/timeout "$@"\n' >"$T/bin/timeout"
printf '#!/usr/bin/env bash\n[ -z "${D_CP_FAILS-}" ] || { : >"${@: -1}"; exit 1; }; exec /usr/bin/cp "$@"\n' >"$T/bin/cp"
chmod +x "$T"/bin/*

export T LANE_ROOT=$T/root LANE_VRAM=$T/vram LANE_CORES=0 LANE_POLL=0.1
export COMFYUI_PROBE_TIMEOUT=20 COMFYUI_PROBE_POLL=0.1
export LANE_PROBE_LIMIT=20 LANE_GATE_LIMIT=20 LANE_TAIL_LIMIT=20 LANE_GRAPH_LIMIT=20 LANE_DOWN_LIMIT=1
L=$T/lane/ai2_lane.sh
BOOT='amdgpu 0000:7a:00.0: Trusted Memory Zone (TMZ) feature disabled as experimental (default)'
OLD='python[170760]: segfault at fffffffe4bf30b84 ip 0000711e7f580f38 sp 00007ffd3f036858 error 5 in _C.so[85f38,711e7f51b000+f0000] likely on CPU 8'
HOG='workqueue: svm_range_restore_work [amdgpu] hogged CPU for >10000us 4 times, consider switching to WQ_UNBOUND'

RUNS='{"queue_running": [1], "queue_pending": []}'

gate_log() { # GUARDED FLAGS RUNS [LAST LINE]
  echo "gate: latent x expected 6481922 tolerance 648 runs 2 disable_mmap $2 disable_pinned_memory $2 disable_async_offload $2"
  echo "rocm_gemm_guard installed: $1"
  for ((i = 1; i <= $3; i++)); do echo "run $i: 9.1s vertices 7194418 (expected 6481922 ± 648) nonfinite_vertices 0 -> FAIL"; done
  [ -z "${4-}" ] || echo "$4"
}
fresh() { # a root ready for a first step
  rm -rf "$LANE_ROOT" "$T/up" "$T/freed" "$T/probe"; mkdir -p "$LANE_ROOT/ComfyUI" "$T/probe"
  echo $(($(date +%s) + 7200)) >"$LANE_ROOT/UNTIL"
  echo 58568704 >"$LANE_VRAM"; printf '%s\n%s\n%s\n' "$BOOT" "$OLD" "$HOG" >"$T/dmesg"; : >"$T/calls"
  gate_log True True 2 >"$T/log"
}
served() { fresh; : >"$T/up"; echo "2026-12-16 18:00:00 serve (pid 1)" >"$LANE_ROOT/RUNNING"; : >"$LANE_ROOT/hogged.before"; mkdir -p "$LANE_ROOT/runs/serve"; echo 20000000000 >"$LANE_VRAM"
  echo "rocm_gemm_guard: active" >"$T/log"; }
lane() { PATH=$T/bin:$PATH /usr/bin/timeout 60 bash "$L" "$@" >"$T/out" 2>&1; }
stopped() { grep -q "$1" "$LANE_ROOT/STOP" 2>/dev/null; }
called() { grep -qE -- "$1" "$T/calls"; }
started() { called '^podman run .*--name wi1767 '; }
said() { grep -q -- "$1" "$T/out"; }
# A signal, a forced removal, or any removal of the lane's own container. The preflight removes its exited probe.
touched() { called '^podman (kill|stop|rm (.*-f|wi1767))'; }
probe_removed() { called '^podman rm .*comfyui-probe-'; }

# --- the fault lines ---
faults() { bash "$L" faults <<<"$1" | grep -q .; }
while IFS= read -r line; do ok "faults: $line" faults "$line"; done <<'F'
python: bad page state
python: Corrupted page table at address 7102d79aa4f0
Oops: 000d [#1] SMP NOPTI
general protection fault, probably for non-canonical address
python[1]: segfault at 0 ip 0 sp 0 error 4
traps: python3[12] trap invalid opcode in libamdhip64.so
rcu: INFO: rcu_preempt detected stalls on CPUs/tasks
BUG: unable to handle kernel paging request
watchdog: BUG: soft lockup - CPU#3 stuck for 22s
watchdog: Watchdog detected hard LOCKUP on cpu 4
kernel BUG at mm/slub.c:4433!
list_del corruption. prev->next should be ffff8dddc6ae92d8
INFO: task python:12 blocked for more than 122 seconds
amdgpu 0000:03:00.0: amdgpu: [gfxhub] page fault (src_id:0 ring:24 vmid:3)
amdgpu 0000:03:00.0: amdgpu: GPU reset begin!
amdgpu 0000:03:00.0: ring gfx_0.0.0 timeout, signaled seq=1
amdgpu 0000:03:00.0: amdgpu: waiting for fence timed out
amdgpu 0000:03:00.0: amdgpu: GPU hang detected
amdgpu 0000:03:00.0: amdgpu: MES failed to respond to msg=REMOVE_QUEUE
[drm:gfx_v12_0 [amdgpu]] *ERROR* illegal instruction
traps: .NET TP Worker[299689] general protection fault ip:7f
python[170761]: segfault at fffffffe4bf30b84 ip 0000711e7f580f38 sp 00007ffd3f036858 error 5 in _C.so[85f38,711e7f51b000+f0000]
python[170760]: segfault at fffffffe4bf30b88 ip 0000711e7f580f38 sp 00007ffd3f036858 error 5 in _C.so[85f38,711e7f51b000+f0000]
python[170760]: segfault at fffffffe4bf30b84 ip 0000711e7f580f39 sp 00007ffd3f036858 error 5 in _C.so[85f38,711e7f51b000+f0000]
python[9]: segfault at 7102d79aa4f0 ip 00007102d79aa4f0 sp 00007ffd3f036858 error 4 in _C.so[85f38,711e7f51b000+f0000]
F
ok "faults: a GPU fault beside the excused line" faults "$OLD"$'\n''amdgpu 0000:03:00.0: amdgpu: GPU reset begin!'
ok "faults: the excused line hides only itself" test "$(bash "$L" faults <<<"$OLD"$'\n''Oops: 000d')" = 'Oops: 000d'
for line in "$BOOT" "$OLD" "$HOG"; do no "not a fault: $line" faults "$line"; done

# --- may-stop ---
ok "may-stop 0 0" bash "$L" may-stop 0 0
for args in "1 0" "0 1" "unknown 0" "0 unknown" "0" ""; do
  # shellcheck disable=SC2086
  no "may-stop '$args'" bash "$L" may-stop $args
done
no "may-stop with empty arguments" bash "$L" may-stop "" ""

# --- verdict ---
FAILED='FAILED on runs [1, 2]: the decode is not the reference mesh'
verdict() { gate_log "${@:3}" >"$T/v"; bash "$L" verdict "$1" "$2" "$T/v" >/dev/null; }
ok "verdict: guarded pass" verdict 1 0 True True 2
no "verdict: guarded exit 1" verdict 1 1 True True 2 "$FAILED"
no "verdict: guarded but not installed" verdict 1 0 False True 2
no "verdict: guarded with one run line" verdict 1 0 True True 1
no "verdict: guarded without the flags" verdict 1 0 True False 2
ok "verdict: unguarded count failure" verdict 0 1 False True 2 "$FAILED"
ok "verdict: unguarded pass" verdict 0 0 False True 2
no "verdict: unguarded but installed" verdict 0 1 True True 2 "$FAILED"
no "verdict: unguarded exit 1 with no FAILED line" verdict 0 1 False True 2
no "verdict: unguarded traceback before a run" verdict 0 1 False True 0 "$FAILED"
no "verdict: unguarded exit 139" verdict 0 139 False True 2 "$FAILED"
for flag in disable_mmap disable_pinned_memory disable_async_offload; do
  gate_log True True 2 | sed "s/$flag True/$flag False/" >"$T/v"
  no "verdict: $flag off" bash "$L" verdict 1 0 "$T/v"
done

# --- gate: the clean path ---
fresh; ok "gate: guarded passes" lane gate g1 1
R=$(grep '^podman run .*--name wi1767 ' "$T/calls")
ok "gate: no STOP, no RUNNING" test ! -e "$LANE_ROOT/STOP" -a ! -e "$LANE_ROOT/RUNNING"
for want in 'localhost/wi1600-comfyui:0.37.2' '/wi1600/models:/opt/comfyui/models:ro' '--network none' '--name wi1767 ' \
  'ROCR_VISIBLE_DEVICES=0' '--disable-mmap' '--disable-pinned-memory' '--disable-async-offload'; do
  ok "gate: the container has $want" grep -qF -- "$want" <<<"$R"
done
no "gate: guarded sets no ROCM_GEMM_GUARD" grep -q ROCM_GEMM_GUARD <<<"$R"
no "gate: no time limit on a container" called '^timeout .*podman run'
ok "gate: the exited probe is removed" probe_removed
no "gate: no forced removal" called '^podman rm .*-f'
fresh; gate_log False True 2 "$FAILED" >"$T/log"
ok "gate: unguarded count failure goes on" env D_RC=1 PATH="$T/bin:$PATH" bash "$L" gate c1 0
ok "gate: unguarded sets ROCM_GEMM_GUARD=0" called '^podman run -d.*--name wi1767 .*ROCM_GEMM_GUARD=0'
no "gate: unguarded count failure writes no STOP" test -e "$LANE_ROOT/STOP"

# --- gate: each refusal alone, before any container ---
refuses() { no "gate refuses: $1" lane gate g1 1; no "no container: $1" called '^podman run'; ok "reason: $1" said "$2"; }
fresh; echo why >"$LANE_ROOT/STOP"; refuses "STOP" 'STOP stands'
fresh; echo step >"$LANE_ROOT/RUNNING"; refuses "RUNNING" 'has not ended'
fresh; echo 'Oops: 000d' >>"$T/dmesg"; refuses "fault line" 'fault lines in the kernel log: 1'
fresh; D_DMESG_RC=1 refuses "unreadable log" 'kernel log: unknown'
fresh; : >"$T/dmesg"; refuses "empty log" 'kernel log: unknown'
fresh; D_NAMES=wi1767 refuses "lane container" 'container of the lane'
fresh; D_NAMES=comfyui-probe-77 refuses "probe container" 'container of the lane'
fresh; D_PS_RC=1 refuses "podman ps fails" 'did not answer'
fresh; echo 5000000000 >"$LANE_VRAM"; refuses "VRAM in use" 'not empty'
fresh; echo >"$LANE_VRAM"; refuses "VRAM unreadable" 'not empty'
fresh; rm "$LANE_ROOT/UNTIL"; refuses "no UNTIL" 'ends too soon'
fresh; echo $(($(date +%s) + 620)) >"$LANE_ROOT/UNTIL"; refuses "UNTIL too near" 'ends too soon'
fresh; mkdir -p "$LANE_ROOT/runs/g1"; refuses "a used tag" 'choose a new tag'
fresh; echo tail >"$LANE_ROOT/BUSY"; refuses "BUSY" 'using the server'
fresh; D_RACE=1 refuses "RUNNING taken meanwhile" 'took RUNNING first'
fresh; echo 1073741824 >"$LANE_VRAM"; refuses "VRAM at 1 GiB" 'not empty'
fresh; echo 1073741823 >"$LANE_VRAM"; ok "gate: VRAM just under 1 GiB" lane gate g1 1

# --- run: any lane script, as the gate is run ---
run_one() { lane run r1 run_api_graph.py raw.npz --reps 2; }
fresh; ok "run: passes" run_one
ok "run: no STOP, no RUNNING" test ! -e "$LANE_ROOT/STOP" -a ! -e "$LANE_ROOT/RUNNING"
ok "run: the script and its arguments" called '^podman run -d.*--name wi1767 .*--network none .*python /opt/lane/run_api_graph.py raw.npz --reps 2$'
ok "run: the models are read-only" called '^podman run -d.*/wi1600/models:/opt/comfyui/models:ro'
ok "run: the probe comes first" test "$(grep -oE '^podman run .*(comfyui-probe|--name wi1767)' "$T/calls" | grep -oE 'comfyui-probe|wi1767' | tr '\n' ' ')" = 'comfyui-probe wi1767 '
ok "run: log and image ID kept" test -s "$LANE_ROOT/runs/r1/run.log" -a -s "$LANE_ROOT/runs/r1/image.txt"
ok "run: the log is saved before the removal" test "$(grep -oE '^podman (logs|rm) wi1767' "$T/calls" | tr '\n' ' ')" = 'podman logs wi1767 podman rm wi1767 '
no "run: no time limit on the container" called '^timeout .*podman run'
no "run: no variable of its own" called '^podman run -d.*--name wi1767 .*-e (ROCM_|LANE_)'
for bad in "R1 run_api_graph.py" "r1" "r1 ../x.py" "r1 absent.py" "r1 gpu_sample.sh"; do
  # shellcheck disable=SC2086
  fresh; no "run refuses '$bad'" lane run $bad; no "run '$bad': no container" called '^podman run'; ok "run '$bad': usage" said 'usage: run'
done
fresh; mkdir -p "$LANE_ROOT/runs/r1"; no "run: a used tag" run_one; ok "run: a used tag: reason" said 'choose a new tag'
fresh; echo why >"$LANE_ROOT/STOP"; no "run under STOP" run_one; no "run under STOP: no container" called '^podman run'
fresh; D_RUN_RC=125 no "run: podman run fails" run_one; ok "run: podman run fails: STOP" stopped 'podman run failed'
fresh; D_RC=1 no "run: the script fails" run_one; ok "run: the script fails: STOP" stopped 'run_api_graph.py exited 1'
ok "run: the script fails: RUNNING stays" test -e "$LANE_ROOT/RUNNING"
fresh; D_FAULT_IN_RUN=1 no "run: a fault" run_one; ok "run: a fault: STOP" stopped 'fault lines'
fresh; D_STATE=running LANE_RUN_LIMIT=1 no "run past its limit" run_one; ok "run past its limit: STOP" stopped 'has not exited'
no "run past its limit: left alone" touched

# --- the default limits, through UNTIL: the probe's 300 s, the gate's 600 s, the tail's 1800 s, 600 s to tear down ---
left() { echo $(($(date +%s) + $1)) >"$LANE_ROOT/UNTIL"; }
plain() { env -u LANE_PROBE_LIMIT -u LANE_GATE_LIMIT -u LANE_RUN_LIMIT -u LANE_TAIL_LIMIT -u LANE_GRAPH_LIMIT PATH="$T/bin:$PATH" bash "$L" "$@" >"$T/out" 2>&1; }
fresh; left 1490; no "gate needs 1500 s" plain gate g1 1; fresh; left 1530; ok "gate fits 1530 s" plain gate g1 1
fresh; left 4490; no "run needs 4500 s" plain run r1 run_api_graph.py; fresh; left 4530; ok "run fits 4530 s" plain run r1 run_api_graph.py
fresh; left 890; no "probe needs 900 s" plain probe; fresh; left 930; ok "probe fits 930 s" plain probe
served; left 2390; no "tail needs 2400 s" plain tail a.png 56 3d/x; served; left 2430; ok "tail fits 2430 s" plain tail a.png 56 3d/x

# --- probe ---
fresh; ok "probe" lane probe; ok "probe: ran" called '^podman run .*comfyui-probe-'; no "probe: RUNNING gone" test -e "$LANE_ROOT/RUNNING"
no "probe: nothing else started" started; no "probe: nothing else touched" touched
fresh; D_PROBE_RC=1 no "probe fails" lane probe; ok "probe step fails: STOP" stopped 'probe failed'; no "probe step fails: no forced removal" touched
fresh; echo why >"$LANE_ROOT/STOP"; no "probe under STOP" lane probe; no "probe under STOP: none ran" called '^podman run'

# --- gate: the probe ---
fresh; D_PROBE_RC=125 no "probe fails: gate stops" lane gate g1 1
ok "probe fails: STOP" stopped 'probe failed'; no "probe fails: no gate container" started
no "probe fails: no forced removal" touched; ok "probe fails: RUNNING stays" test -e "$LANE_ROOT/RUNNING"
fresh; D_STOP_IN_PROBE=1 no "STOP during the probe" lane gate g1 1; no "STOP during the probe: no gate container" started
# The preflight's own wait outlives the script here; it ends without touching the container.
fresh; D_PROBE_STAYS=1 LANE_PROBE_LIMIT=1 COMFYUI_PROBE_TIMEOUT=3 no "probe past its limit" lane gate g1 1
ok "probe past its limit: STOP" stopped 'the probe has not ended'; no "probe past its limit: left alone" touched
no "probe past its limit: no gate container" started
for ((i = 0; i < 60; i++)); do grep -q 'left alone' "$LANE_ROOT/runs/g1/probe.log" && break; sleep 0.1; done
ok "probe past its limit: the log names it" grep -qE 'comfyui-probe-[0-9]+ running' "$LANE_ROOT/runs/g1/probe.log"
no "probe past its limit: not removed later" probe_removed
fresh; D_PROBE_STAYS=1 COMFYUI_PROBE_TIMEOUT=1 no "probe past the preflight's limit" lane gate g1 1
ok "probe past the preflight's limit: STOP" stopped 'the probe failed'
ok "probe past the preflight's limit: the log names it" grep -qE 'comfyui-probe-[0-9]+ running' "$LANE_ROOT/runs/g1/probe.log"
no "probe past the preflight's limit: left alone" touched; no "probe past the preflight's limit: not removed" probe_removed
no "probe past the preflight's limit: no gate container" started

fresh; D_PROBE_STAYS=1 D_PROBE_SLEEP=0.3 D_PROBE_FAULT=0 COMFYUI_PROBE_TIMEOUT=2 no "fault during the probe" lane gate g1 1
ok "fault during the probe: STOP" stopped 'during the probe'; no "fault during the probe: left alone" touched
fresh; D_PROBE_SLEEP=0.3 D_PROBE_FAULT=0 LANE_POLL=1 no "fault as the probe ends" lane gate g1 1
ok "fault as the probe ends: STOP" stopped 'after the probe'; no "fault as the probe ends: no gate container" started

# --- an old preflight.sh beside the script, which would force-remove its probe ---
mkdir "$T/old"; cp "$T/lane/"* "$T/old/"
printf '%s\n' 'COMFYUI_GPU_FLAGS=()' 'comfyui_clear_stale_lock() { :; }' \
  'comfyui_gpu_probe() { podman run --rm --name comfyui-probe-1; echo "GPU probe passed"; }' >"$T/old/preflight.sh"
old() { PATH=$T/bin:$PATH /usr/bin/timeout 60 bash "$T/old/ai2_lane.sh" "$@" >"$T/out" 2>&1; }
for step in probe "gate g1 1" serve; do
  fresh
  # shellcheck disable=SC2086
  no "old preflight: $step" old $step; no "old preflight: $step: no container" called '^podman run'
  ok "old preflight: $step: reason" said 'copy the pair together'
done
served; ok "old preflight: down still runs" old down

# --- gate: failures ---
fresh; D_RUN_RC=125 no "gate: podman run fails" lane gate g1 1; ok "gate: podman run fails: STOP" stopped 'podman run failed'
fresh; D_RM_RC=1 no "gate: rm fails" lane gate g1 1; ok "gate: rm fails: STOP" stopped 'could not be removed'
fresh; lane gate g1 1
ok "gate: the log is saved before the removal" test "$(grep -oE '^podman (logs|rm) wi1767' "$T/calls" | tr '\n' ' ')" = 'podman logs wi1767 podman rm wi1767 '
fresh; D_RC=1 no "guarded exit 1" lane gate g1 1
ok "guarded exit 1: STOP" stopped 'guarded gate exited 1'; ok "guarded exit 1: RUNNING stays" test -e "$LANE_ROOT/RUNNING"
fresh; gate_log False True 2 "$FAILED" >"$T/log"; D_RC=139 no "unguarded exit 139" lane gate c1 0
ok "unguarded exit 139: STOP" stopped 'exited 139'
fresh; D_STATE=running LANE_GATE_LIMIT=1 no "gate past its limit" lane gate g1 1
ok "past its limit: STOP" stopped 'has not exited'; ok "past its limit: RUNNING stays" test -e "$LANE_ROOT/RUNNING"
no "past its limit: the container is left alone" touched
fresh; D_FAULT_IN_RUN=1 no "fault during a gate that exits 0" lane gate g1 1; ok "fault during a gate: STOP" stopped 'fault lines'
fresh; D_FAULT_IN_RUN=1 D_STATE=running no "fault while the gate runs" lane gate g1 1
ok "fault while the gate runs: STOP" stopped 'during gate g1'; no "fault while the gate runs: left alone" touched

# --- serve and tail ---
fresh; ok "serve" lane serve; ok "serve: loopback only" called '^podman run -d.*-p 127.0.0.1:7121:7121 '
ok "serve: the three memory flags" called '^podman run -d.*--disable-mmap --disable-pinned-memory --disable-async-offload$'
ok "serve: the probe runs first" test "$(grep -oE -- '--name (comfyui-probe|wi1767)' "$T/calls" | tr '\n' ' ')" = '--name comfyui-probe --name wi1767 '
ok "serve: RUNNING stays" grep -q ' serve ' "$LANE_ROOT/RUNNING"
fresh; D_PROBE_RC=1 no "serve: probe fails" lane serve; no "serve: probe fails: no server" started
fresh; D_RUN_RC=125 no "serve: podman run fails" lane serve; ok "serve: podman run fails: STOP" stopped 'podman run failed'
fresh; D_FAULT_IN_RUN=1 no "fault as the server starts" lane serve; ok "fault as the server starts: STOP" stopped 'after serve'
fresh; D_FAULT_IN_RUN=1 D_STATS_RC=1 no "fault while serve waits" lane serve; ok "fault while serve waits: STOP" stopped 'during serve'
fresh; D_STATS_RC=1 LANE_PROBE_LIMIT=1 no "server never answers" lane serve; ok "server never answers: STOP" stopped 'no answer'
no "server never answers: left alone" touched
served; ok "tail" lane tail a.png 56 3d/x; no "tail: BUSY gone" test -e "$LANE_ROOT/BUSY"; ok "tail: sampler writes under the root" grep -q "^$LANE_ROOT/" "$T/sampler"
fresh; no "tail without a server" lane tail a.png 56 3d/x; ok "tail without a server: reason" said 'no server'
served; echo why >"$LANE_ROOT/STOP"; no "tail under STOP" lane tail a.png 56 3d/x; ok "tail under STOP: reason" said 'STOP stands'
served; D_HISTORY='{"a": {}}' no "tail on a used server" lane tail a.png 56 3d/x; ok "used server: reason" said 'has run a prompt'
served; D_QUEUE='{"queue_running": [1], "queue_pending": []}' no "tail on a busy server" lane tail a.png 56 3d/x
served; D_QUEUE='' no "tail when the queue cannot be read" lane tail a.png 56 3d/x
served; echo $(($(date +%s) + 610)) >"$LANE_ROOT/UNTIL"; no "tail too near UNTIL" lane tail a.png 56 3d/x
served; echo 'loaded partially; 3000 MB usable' >"$T/log"; no "tail: loaded partially" lane tail a.png 56 3d/x
ok "tail: loaded partially: STOP" stopped 'loaded partially'
served; echo 'Unloaded partially: 300 MB freed' >"$T/log"; ok "tail: Unloaded partially is harmless" lane tail a.png 56 3d/x
served; D_DRIVER='DONE status=error completed=False' no "tail: prompt error" lane tail a.png 56 3d/x; ok "prompt error: STOP" stopped 'no success'
ok "prompt error: the server is given back" test ! -e "$LANE_ROOT/BUSY"
drove() { called '^driver'; }
served; mkdir -p "$LANE_ROOT/runs/x"; no "tail: a used prefix" lane tail a.png 56 3d/x; ok "used prefix: reason" said 'choose a new prefix'
served; echo 'Oops: 000d' >>"$T/dmesg"; no "fault before tail" lane tail a.png 56 3d/x; no "fault before tail: no prompt" drove
served; D_DRIVER_FAULT=3 no "fault during tail" lane tail a.png 56 3d/x; ok "fault during tail: STOP" stopped 'during tail'
no "fault during tail: left alone" touched
served; D_DRIVER_SLEEP=0.3 D_DRIVER_FAULT=0 LANE_POLL=1 no "fault as tail ends" lane tail a.png 56 3d/x; ok "fault as tail ends: STOP" stopped 'after tail'
served; D_DRIVER_SLEEP=3 LANE_TAIL_LIMIT=1 no "tail past its limit" lane tail a.png 56 3d/x
ok "tail past its limit: STOP" stopped 'has not ended'; ok "tail past its limit: BUSY stays" test -e "$LANE_ROOT/BUSY"
no "tail past its limit: left alone" touched
served; echo 'x tail 3d/y' >"$LANE_ROOT/BUSY"; no "second tail" lane tail a.png 56 3d/x; no "second tail: no prompt" drove
ok "second tail: the first keeps BUSY" grep -q 3d/y "$LANE_ROOT/BUSY"
served; D_STATE=created no "tail: server not running" lane tail a.png 56 3d/x; no "server not running: no prompt" drove

served; lane tail a.png 56 3d/x; ok "tail: image, seed and prefix, in order" called '^driver run_trellis2_full\.py a\.png 56 3d/x$'

# --- graph ---
graph_file() { # PREFIX IMAGE [MORE NODES]
  echo "{\"1\": {\"class_type\": \"LoadImage\", \"inputs\": {\"image\": \"$2\"}}, \"2\": {\"class_type\": \"Save3DAdvanced\", \"inputs\": {\"filename_prefix\": \"$1\"}}${3-}}" >"$T/arm.json"
}
ready() { served; mkdir "$LANE_ROOT/input"; : >"$LANE_ROOT/input/a.png"; graph_file 3d/crate a.png; }
ready; ok "graph" lane graph "$T/arm.json"; ok "graph: prints the driver's end" said '^DONE status=success'
ok "graph: the driver's arguments" called "^driver run_api_graph\.py $LANE_ROOT/runs/crate/graph\.json http://127\.0\.0\.1:7121 620$"
ok "graph: the run keeps the graph" cmp "$T/arm.json" "$LANE_ROOT/runs/crate/graph.json"
no "graph: BUSY gone" test -e "$LANE_ROOT/BUSY"; no "graph: no STOP" test -e "$LANE_ROOT/STOP"; no "graph: nothing touched" touched
ok "graph: the server's log is kept" test -s "$LANE_ROOT/runs/crate/server.log"
graph_refuses() { # NAME REASON [GRAPH]
  no "graph refuses: $1" lane graph "${3-$T/arm.json}"; no "graph refuses: $1: no prompt" drove; ok "graph refuses: $1: reason" said "$2"
}
no_stop() { no "graph refuses: $1: no STOP" test -e "$LANE_ROOT/STOP"; no "graph refuses: $1: no BUSY" test -e "$LANE_ROOT/BUSY"; }
ready; graph_refuses "no argument" usage ''; no_stop "no argument"
ready; graph_refuses "no file" 'not an API graph: FileNotFoundError' "$T/none.json"; no_stop "no file"
ready; echo '{' >"$T/arm.json"; graph_refuses "not JSON" 'not an API graph: JSONDecodeError'; no_stop "not JSON"
ready; echo '{"nodes": [{"id": 1}], "links": []}' >"$T/arm.json"; graph_refuses "a UI template" 'not an API graph: TypeError'; no_stop "a UI template"
ready; echo '{}' >"$T/arm.json"; graph_refuses "an empty graph" 'needs one Save3DAdvanced'; no_stop "an empty graph"
no "graph refuses: an empty graph: at the name, not at a later check" said 'choose a new prefix'
ready; graph_file 3d/crate a.png ', "3": {"class_type": "Save3DAdvanced", "inputs": {"filename_prefix": "3d/b"}}'
graph_refuses "two outputs" 'needs one Save3DAdvanced'; no_stop "two outputs"
ready; graph_file 3d/../../x a.png; graph_refuses "a prefix that leaves 3d" 'needs one Save3DAdvanced'; no_stop "a prefix that leaves 3d"
ready; graph_file 3d/crate/../../x a.png; graph_refuses "a path after the name" 'needs one Save3DAdvanced'; no_stop "a path after the name"
ready; D_CP_FAILS=1 graph_refuses "a graph that cannot be copied" 'cannot copy'; no_stop "a graph that cannot be copied"
ok "graph: the same name after a failed copy" lane graph "$T/arm.json"
ready; graph_file 3d/crate b.png; graph_refuses "a missing input image" 'input image b.png is not in'; no_stop "a missing input image"
ready; mkdir -p "$LANE_ROOT/runs/crate"; graph_refuses "a used name" 'choose a new prefix'; no_stop "a used name"
ready; rm "$LANE_ROOT/RUNNING" "$T/up"; graph_refuses "no server" 'no server'; no_stop "no server"
ready; D_HISTORY='{"a": {}}' graph_refuses "a used server" 'has run a prompt'; no_stop "a used server"
ready; D_QUEUE="$RUNS" graph_refuses "a busy server" 'has run a prompt'; no_stop "a busy server"
ready; echo why >"$LANE_ROOT/STOP"; graph_refuses "STOP" 'STOP stands'
ready; echo 'x tail 3d/y' >"$LANE_ROOT/BUSY"; graph_refuses "BUSY" 'using the server'
ready; echo 'Oops: 000d' >>"$T/dmesg"; graph_refuses "a fault line" 'before graph'
ready; left 5990; no "graph needs 6000 s" plain graph "$T/arm.json"; no "graph needs 6000 s: no prompt" drove
ready; left 6030; ok "graph fits 6030 s" plain graph "$T/arm.json"
ready; echo 'loaded partially; 3000 MB usable' >"$T/log"; no "graph: loaded partially" lane graph "$T/arm.json"; ok "graph: loaded partially: STOP" stopped 'loaded partially'
ready; D_DRIVER='DONE status=error elapsed=9s' no "graph: prompt error" lane graph "$T/arm.json"; ok "graph: prompt error: STOP" stopped 'no success'
no "graph: prompt error: the server is given back" test -e "$LANE_ROOT/BUSY"
ready; D_DRIVER_SLEEP=0.3 D_DRIVER_FAULT=0 LANE_POLL=1 no "fault as graph ends" lane graph "$T/arm.json"; ok "fault as graph ends: STOP" stopped 'after graph'
ready; D_DRIVER_SLEEP=3 LANE_GRAPH_LIMIT=1 no "graph past its limit" lane graph "$T/arm.json"; ok "graph past its limit: STOP" stopped 'graph crate has not ended in 1 s'
ok "graph past its limit: BUSY stays" test -e "$LANE_ROOT/BUSY"; no "graph past its limit: left alone" touched
ready; D_DRIVER_SLEEP=2 LANE_TAIL_LIMIT=1 ok "graph has its own limit" lane graph "$T/arm.json"

# --- a driver that ends without a DONE line, as after a poll the server did not answer ---
for step in "tail a.png 56 3d/crate" "graph $T/arm.json"; do
  name=${step%% *}
  for queue in "$RUNS" ''; do
    ready
    # shellcheck disable=SC2086
    D_DRIVER=Traceback D_QUEUE_RUN=$queue no "$name loses its driver, queue '$queue'" lane $step
    ok "$name loses its driver, queue '$queue': STOP" stopped 'may still be running'
    ok "$name loses its driver, queue '$queue': BUSY stays" test -e "$LANE_ROOT/BUSY"
    no "$name loses its driver, queue '$queue': left alone" touched
    ok "$name loses its driver, queue '$queue': the server's log is kept" test -s "$LANE_ROOT/runs/crate/server.log"
  done
  ready
  # shellcheck disable=SC2086
  D_DRIVER='TIMEOUT after 6000s' D_QUEUE_RUN=$RUNS no "$name: the driver's own timeout" lane $step
  ok "$name: the driver's own timeout: STOP" stopped 'may still be running'; ok "$name: the driver's own timeout: BUSY stays" test -e "$LANE_ROOT/BUSY"
  ready
  # shellcheck disable=SC2086
  D_QUEUE_RUN=$RUNS ok "$name: a DONE line settles it" lane $step
  ready
  # shellcheck disable=SC2086
  D_DRIVER=Traceback no "$name: a refused prompt" lane $step; ok "$name: a refused prompt: STOP" stopped 'no success'
  no "$name: a refused prompt: the server is given back" test -e "$LANE_ROOT/BUSY"
done

# --- the image a run was on ---
fresh; lane gate g1 1; ok "gate: the image's ID is kept" grep -qx sha-of-the-image "$LANE_ROOT/runs/g1/image.txt"
fresh; lane serve; ok "serve: the image's ID is kept" grep -qx sha-of-the-image "$LANE_ROOT/runs/serve/image.txt"
ready; lane graph "$T/arm.json"; ok "graph: the image's ID is kept" grep -qx sha-of-the-image "$LANE_ROOT/runs/crate/image.txt"
ready; lane tail a.png 56 3d/x; ok "tail: the image's ID is kept" grep -qx sha-of-the-image "$LANE_ROOT/runs/x/image.txt"

# --- down ---
signals() { grep -E '^podman (kill|stop)|^podman rm .*-f' "$T/calls"; }
served; ok "down" lane down; ok "down: only SIGINT" test "$(signals)" = 'podman kill -s INT wi1767'
ok "down: container removed, without force" called '^podman rm wi1767$'; no "down: RUNNING gone" test -e "$LANE_ROOT/RUNNING"
no "down: BUSY gone" test -e "$LANE_ROOT/BUSY"
served; D_DEAF=1 no "down: never exits" lane down; ok "never exits: STOP" stopped 'has not exited'
ok "never exits: only SIGINT" test "$(signals)" = 'podman kill -s INT wi1767'; no "never exits: not removed" called '^podman rm'
served; D_QUEUE='{"queue_running": [], "queue_pending": [1]}' no "down: queued prompt" lane down; no "queued prompt: no signal" touched
no "queued prompt: no /free" called /free; no "queued prompt: the server is given back" test -e "$LANE_ROOT/BUSY"
served; D_QUEUE_LATER='{"queue_running": [1], "queue_pending": []}' no "down: a prompt arrives after /free" lane down
ok "a prompt after /free: /free was sent" called /free; no "a prompt after /free: no signal" touched
served; D_FREE_RC=7 no "down: /free fails" lane down; ok "/free fails: STOP" stopped 'free did not answer'; no "/free fails: no signal" touched
served; echo why >"$LANE_ROOT/STOP"; ok "down runs under STOP" lane down; ok "down leaves STOP" stopped why
served; D_DRIVER_SLEEP=2 lane tail a.png 56 3d/x & racer=$!
for ((i = 0; i < 50; i++)); do called '^driver' && break; sleep 0.1; done
PATH=$T/bin:$PATH no "down while tail runs" bash "$L" down 2>"$T/down.err"; ok "down while tail runs: reason" grep -q 'using the server' "$T/down.err"
no "down while tail runs: no signal" touched; wait "$racer"
served; echo "2026-12-16 18:00:00 gate serve guard=1 (pid 1)" >"$LANE_ROOT/RUNNING"; no "down on a gate tagged serve" lane down
no "down on a gate: no signal" touched
served; D_STATE=created no "down: server not running" lane down; no "down: server not running: no /free" called /free
served; echo "${HOG/4 times/7 times}" >>"$T/dmesg"; echo "$HOG" >"$LANE_ROOT/hogged.before"; ok "down with a hogged line" lane down
ok "a new hogged line is recorded" said '7 times'; no "an old hogged line is not" said '4 times'
served; D_VRAM_STAYS=1 no "down: VRAM stays" lane down; ok "VRAM stays: STOP" stopped 'VRAM did not fall'; no "VRAM stays: no signal" touched
served; echo 'Oops: 000d' >>"$T/dmesg"; no "down: fault line" lane down; no "fault line: no signal" touched
fresh; no "down without a server" lane down; no "down without a server: no signal" touched

echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
