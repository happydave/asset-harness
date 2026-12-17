#!/usr/bin/env bash
# Tests for preflight.sh, its launchers and nan_run.sh. Offline by default (bash, util-linux flock, and doubles for podman,
# curl and dmesg); --live adds the real probe and a real mount on ai2, which needs a reeve GPU claim (reeve claims ai2
# --wi <id>) before it runs. RUNBOOK=<ai2-character-art-container.md> adds the runbook's launch block.
set -u
HERE=$(dirname "$(readlink -f "$0")")
REPO=$(readlink -f "$HERE/../..")
LIVE=0
[ "${1-}" = --live ] && LIVE=1
PASS=0 FAIL=0
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

ok() { PASS=$((PASS + 1)); echo "ok   $*"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $*"; }
check() { local name=$1; shift; if "$@"; then ok "$name"; else bad "$name"; fi; }

# Runs a wrapper or launcher call under a deadline, so a break that blocks it fails its checks instead of hanging the
# suite. -k: a process ignoring SIGTERM is killed. The note goes to fd 3, the suite's stderr, since checks read $T/out.
# The preflight's own wait is lowered below it, so a probe that never ends is the preflight's to report.
exec 3>&2
TEST_DEADLINE=${TEST_DEADLINE:-20} TEST_KILL_AFTER=${TEST_KILL_AFTER:-5}
bounded() {
  local rc
  COMFYUI_PROBE_TIMEOUT=5 /usr/bin/timeout -k "$TEST_KILL_AFTER" "$TEST_DEADLINE" "$@" 3>&-; rc=$?
  case $rc in 124|137) echo "test: timed out after $TEST_DEADLINE s: $*" >&3 ;; esac
  return "$rc"
}

# shellcheck source=preflight.sh
. "$HERE/preflight.sh"

# The doubles stand first on PATH for the whole offline part, so nothing here can reach the real podman.
# The podman double keeps each container in $T/ctr/<name> as "state exit-status", and refuses to remove a running one
# without -f, as podman does. $T/podman.log is cleared between cases; $T/all.log never is. Its answers come from env:
#   DOUBLE_PS (ids printed by `ps -q`), DOUBLE_MOUNTS (inspect output), DOUBLE_INSPECT_FAIL
#   DOUBLE_WARN (a warning on stderr from every `ps -a`), DOUBLE_PS_FAIL (every `ps -a`), DOUBLE_PS_FAIL_LATER (`ps -a` once a probe container exists)
#   DOUBLE_PROBE_STATE (exited), DOUBLE_PROBE_SECS (running this long, then exited), DOUBLE_PROBE_RC, DOUBLE_PROBE_OUT,
#   DOUBLE_PROBE_SILENT, DOUBLE_RUN_RC with DOUBLE_RUN_LEAVES (the client fails, leaving that state),
#   DOUBLE_RUN_BLOCK (the client takes this long), DOUBLE_LOGS_FAIL, DOUBLE_CODE_FAIL, DOUBLE_RM_FAIL, DOUBLE_DEAF
mkdir -p "$T/bin" "$T/ctr"
cat >"$T/bin/podman" <<'EOF'
#!/usr/bin/env bash
note() { printf '%s\n' "$*" | tee -a "$PODMAN_LOG" >>"$PODMAN_ALL"; }
note "$*"
trap 'note "SIGNALLED $*"' TERM INT HUP
C=$DOUBLE_CTR
last=${*: -1}
case "$1 $2" in
  "ps -q") printf '%s' "${DOUBLE_PS-}"; [ -n "${DOUBLE_PS-}" ] && echo; exit 0 ;;
  "ps -a")
    [ -z "${DOUBLE_WARN-}" ] || echo "WARN[0000] something" >&2
    [ -z "${DOUBLE_PS_FAIL-}" ] || { echo "Error: no answer" >&2; exit 125; }
    [ -z "${DOUBLE_PS_FAIL_LATER-}" ] || ! ls "$C"/comfyui-probe-* >/dev/null 2>&1 || exit 125
    for f in "$C"/*; do
      [ -e "$f" ] && [[ ${f##*/} =~ ${4#name=} ]] || continue
      read -r state _ <"$f"
      if [ "$6" = '{{.State}}' ]; then echo "$state"; else echo "${f##*/} $state"; fi
    done ;;
  "inspect -f") [ -z "${DOUBLE_CODE_FAIL-}" ] || exit 125; read -r _ code <"$C/$last" && echo "$code" ;;
  "inspect "*) [ -n "${DOUBLE_INSPECT_FAIL-}" ] && exit 125; printf '%s\n' "${DOUBLE_MOUNTS-}" ;;
  "logs "*)
    [ -z "${DOUBLE_LOGS_FAIL-}" ] || exit 125
    if [ -n "${DOUBLE_PROBE_SILENT-}" ]; then :
    elif [ -n "${DOUBLE_PROBE_OUT-}" ]; then printf '%b' "$DOUBLE_PROBE_OUT"
    elif [ "${DOUBLE_PROBE_RC:-0}" = 0 ]; then printf '2.10.0 True\nalloc ok\nsilu 886.92\n'
    else echo "Segmentation fault"; fi ;;
  "run -d")
    while [ "$1" != --name ]; do shift; done
    name=$2
    [ ! -e "$C/$name" ] || { echo "Error: the name $name is in use" >&2; exit 125; }
    case $name in
      comfyui-probe-*)
        if [ -n "${DOUBLE_RUN_BLOCK-}" ]; then sleep "$DOUBLE_RUN_BLOCK"; note "client finished"; fi
        if [ -n "${DOUBLE_RUN_RC-}" ]; then
          [ -z "${DOUBLE_RUN_LEAVES-}" ] || echo "$DOUBLE_RUN_LEAVES 0" >"$C/$name"
          echo "Error: the double could not start it" >&2; exit "$DOUBLE_RUN_RC"
        fi
        echo "${DOUBLE_PROBE_STATE:-exited} ${DOUBLE_PROBE_RC:-0}" >"$C/$name"
        if [ -n "${DOUBLE_PROBE_SECS-}" ]; then
          echo "running 0" >"$C/$name"
          (sleep "$DOUBLE_PROBE_SECS"; echo "exited ${DOUBLE_PROBE_RC:-0}" >"$C/$name") >/dev/null 2>&1 &
        fi ;;
      *) echo "running 0" >"$C/$name" ;;
    esac
    echo cafe ;;
  "rm -f") rm -f "$C/$last" ;;
  "rm "*)
    read -r state _ <"$C/$last" || exit 1
    [ "$state" != running ] || { echo "Error: cannot remove container $last as it is running" >&2; exit 2; }
    [ -z "${DOUBLE_RM_FAIL-}" ] || exit 1
    rm -f "$C/$last" ;;
  "kill -s") [ -n "${DOUBLE_DEAF-}" ] || echo "exited 0" >"$C/$last" ;;
esac
EOF
cat >"$T/bin/timeout" <<'EOF'
#!/usr/bin/env bash
echo "timeout $*" >>"$PODMAN_ALL"
exec /usr/bin/timeout "$@"
EOF
chmod +x "$T/bin/podman" "$T/bin/timeout"
REAL_PATH=$PATH
export PATH="$T/bin:$PATH" PODMAN_LOG="$T/podman.log" PODMAN_ALL="$T/all.log" DOUBLE_CTR="$T/ctr" COMFYUI_PROBE_POLL=0.1
[ "$(command -v podman)" = "$T/bin/podman" ] || { echo "the podman double is not first on PATH" >&2; exit 1; }
called() { grep -qE -- "$1" "$T/podman.log"; }
not() { ! "$@"; }
# A container in the given state, for the next case.
place() { echo "$2 ${3:-0}" >"$T/ctr/$1"; }
reset() { : >"$T/podman.log"; rm -f "$T"/ctr/*; }
kept() { grep -q "^$2 " "$T/ctr/$1" 2>/dev/null && ! called "^(rm|kill|stop).* $1( |\$)"; }

# --- 1. the predicate -------------------------------------------------------------------------------------------
check "predicate: empty, free, unmounted regular file -> remove" comfyui_lock_is_stale regular 0 free 0
check "predicate: non-empty -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 1 free 0"
check "predicate: symlink -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale symlink 0 free 0"
check "predicate: held -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 held 0"
check "predicate: held unknown -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 unknown 0"
check "predicate: mounted -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 free 1"
check "predicate: mounters unknown -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 free unknown"
check "predicate: absent -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale absent 0 free 0"

for st in exited created; do check "may-remove: $st" comfyui_may_remove "$st"; done
for st in running paused stopping unknown absent ''; do check "may-remove: not '$st'" not comfyui_may_remove "$st"; done

# --- 2. the cleanup on locks this test creates (no containers: the double answers ps with nothing) -----------------
co=$T/co; mkdir -p "$co/user"; L=$co/user/comfyui.db.lock
clear_lock() { : >"$T/podman.log"; comfyui_clear_stale_lock "$co" >"$T/out" 2>&1; }

: >"$L"; check "cleanup: empty lock present before" test -f "$L"
clear_lock; check "cleanup: empty free lock removed" test ! -e "$L"

printf x >"$L"; clear_lock; check "cleanup: 1-byte lock kept" test -f "$L"; rm -f "$L"

: >"$L"
# One process holds the lock, so killing it releases the lock.
( exec 9<"$L"; flock 9; exec sleep 30 ) & holder=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do flock -n "$L" true 2>/dev/null || break; sleep 0.1; done
clear_lock; check "cleanup: held lock kept" test -f "$L"
check "cleanup: held lock reported held" grep -q 'lock held' "$T/out"
kill "$holder"; wait "$holder" 2>/dev/null
clear_lock; check "cleanup: lock removed once its holder ended" test ! -e "$L"

echo target >"$T/target"; ln -s "$T/target" "$L"
clear_lock; check "cleanup: symlink kept" test -L "$L"
check "cleanup: symlink target untouched" grep -qx target "$T/target"; rm -f "$L"

ln -s "$T/nowhere" "$L"
clear_lock; check "cleanup: dangling symlink kept" test -L "$L"
check "cleanup: dangling symlink's target not created" test ! -e "$T/nowhere"; rm -f "$L"

rm -rf "$co/user"; clear_lock; check "cleanup: absent lock reported" grep -q 'preflight: no ' "$T/out"
mkdir -p "$co/user"

# --- 3. mounters through the double -----------------------------------------------------------------------------
: >"$L"
DOUBLE_PS=abc DOUBLE_MOUNTS="$co
/opt/comfyui/models/checkpoints
--end--" clear_lock
check "mounters: lock kept while a running container mounts the checkout" test -f "$L"
DOUBLE_PS=abc DOUBLE_MOUNTS="$co/user
--end--" clear_lock
check "mounters: lock kept while a container mounts a path inside the checkout" test -f "$L"
DOUBLE_PS=abc DOUBLE_INSPECT_FAIL=1 clear_lock
check "mounters: lock kept when podman inspect fails" test -f "$L"
check "mounters: failure reported as unknown" grep -q 'mounted by unknown' "$T/out"
DOUBLE_PS=abc DOUBLE_MOUNTS="$co-other
--end--" clear_lock
check "mounters: a prefix-sharing directory is not the checkout (lock removed)" test ! -e "$L"
ln -s "$co" "$T/colink"
: >"$L"
(cd "$T" && DOUBLE_PS=abc DOUBLE_MOUNTS="$co
--end--" comfyui_clear_stale_lock co >"$T/out" 2>&1)
check "mounters: a relative checkout path still matches the mount" test -f "$L"
DOUBLE_PS=abc DOUBLE_MOUNTS="$co
--end--" comfyui_clear_stale_lock "$T/colink" >"$T/out" 2>&1
check "mounters: a symlinked checkout path still matches the mount" test -f "$L"
rm -f "$L"

# --- 4. the launcher and the wrapper, through the double ------------------------------------------------------------
FLAGS="${COMFYUI_GPU_FLAGS[*]}"
home=$T/home; hl=$home/wi1611/ComfyUI/user/comfyui.db.lock
# Before each call: an empty lock, and the launcher's old container ($1) in the state OLD, if OLD is set.
prep() { mkdir -p "$(dirname "$hl")"; : >"$hl"; [ -f "$hl" ] && PRE=present || PRE=missing; reset
  [ -z "${OLD-}" ] || place "$1" "$OLD"; }
launch() { prep wi1626
  HOME=$home bounded bash "$REPO/character-art/prototypes/group-shot/run_container.sh" >"$T/out" 2>&1; }
wrap() { prep wi2579
  HOME=$home bounded bash "$HERE/preflight.sh" --checkout "$home/wi1611/ComfyUI" "$@" >"$T/out" 2>&1; }
launches() { grep -c '^run -d --name ' "$T/podman.log"; }
probe_line() { grep -n -- "--name comfyui-probe-" "$T/podman.log" | head -n 1 | cut -d: -f1; }
lock_gone() { test "$PRE" = present && test ! -e "$hl"; }
# The cleanup's line precedes the probe's line (pass or failure) in the output.
cleanup_before_probe() {
  local a b
  a=$(grep -n 'removed a dead' "$T/out" | head -n 1 | cut -d: -f1)
  b=$(grep -nE 'GPU probe (passed|exit status)' "$T/out" | head -n 1 | cut -d: -f1)
  [ -n "$a" ] && [ -n "$b" ] && [ "$a" -lt "$b" ]
}

DOUBLE_PROBE_RC=139 launch; rc=$?
check "launcher: probe fault -> non-zero exit" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "launcher: probe fault -> ComfyUI not started" test "$(launches)" = 0
check "launcher: probe fault -> no other run besides the probe" test "$(grep -c '^run ' "$T/podman.log")" = 1
for w in 're-probe' 'dmesg' 'coredumpctl' '/dev/shm' '/dev/kfd' 'NOT started' 'No GPU reset'; do
  check "launcher: refusal names '$w'" grep -q -- "$w" "$T/out"
done
check "launcher: stale lock removed (probe faulting)" lock_gone
check "launcher: cleanup ran before the probe (probe faulting)" cleanup_before_probe

OLD=exited DOUBLE_PROBE_RC=0 launch; rc=$?
check "launcher: probe pass -> exit 0" test "$rc" = 0
check "launcher: exactly one launch" test "$(launches)" = 1
pl=$(probe_line); dl=$(grep -n '^run -d --name' "$T/podman.log" | cut -d: -f1)
check "launcher: run -d after the probe" test "${dl:-0}" -gt "${pl:-99}"
rl=$(grep -n '^rm wi1626$' "$T/podman.log" | head -n 1 | cut -d: -f1)
check "launcher: its exited old container removed before the probe" test "${rl:-99}" -lt "${pl:-0}"
check "launcher: probe carries the device flags in order" grep -q -- "--name comfyui-probe-[0-9]* $FLAGS localhost/wi1611-comfyui:0.34.6 python -c" "$T/podman.log"
check "launcher: run -d carries the device flags in order" grep -q -- "^run -d --name wi1626 $FLAGS -p " "$T/podman.log"
check "launcher: stale lock removed (probe passing)" lock_gone
check "launcher: cleanup ran before the probe (probe passing)" cleanup_before_probe

# The Fun-Control launcher (WI 2579's container), the same order and flags.
fc() { prep wi2579
  HOME=$home bounded bash "$HERE/funcontrol_container.sh" "$@" >"$T/out" 2>&1; }
DOUBLE_PROBE_RC=139 fc; rc=$?
check "funcontrol: probe fault -> probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "funcontrol: probe fault -> ComfyUI not started" test "$(launches)" = 0
check "funcontrol: probe fault -> refusal printed" grep -q 'NOT started' "$T/out"
check "funcontrol: stale lock removed (probe faulting)" lock_gone
check "funcontrol: cleanup ran before the probe (probe faulting)" cleanup_before_probe
OLD=exited DOUBLE_PROBE_RC=0 EXTRA='--x1 --x2' fc --y1; rc=$?
check "funcontrol: probe pass -> exit 0" test "$rc" = 0
check "funcontrol: exactly one launch" test "$(launches)" = 1
pl=$(probe_line); dl=$(grep -n '^run -d --name' "$T/podman.log" | cut -d: -f1)
check "funcontrol: run -d after the probe" test "${dl:-0}" -gt "${pl:-99}"
rl=$(grep -n '^rm wi2579$' "$T/podman.log" | head -n 1 | cut -d: -f1)
check "funcontrol: its exited old container removed before the probe" test "${rl:-99}" -lt "${pl:-0}"
check "funcontrol: probe carries the device flags in order" grep -q -- "--name comfyui-probe-[0-9]* $FLAGS localhost/wi1611-comfyui:0.34.6 python -c" "$T/podman.log"
check "funcontrol: run -d carries the device flags in order" grep -q -- "^run -d --name wi2579 $FLAGS -p 127.0.0.1:7124:8188 " "$T/podman.log"
check "funcontrol: EXTRA and arguments reach main.py" grep -q -- "--extra-model-paths-config /wi2579/extra_models.yaml --x1 --x2 --y1\$" "$T/podman.log"
check "funcontrol: stale lock removed (probe passing)" lock_gone
check "funcontrol: cleanup ran before the probe (probe passing)" cleanup_before_probe

# The Wan-Animate-2 launcher (WI 2877's container); it sources the copy beside its work tree.
mkdir -p "$home/wi2877/comfyui-container" "$home/wi2877/code"; cp "$HERE/preflight.sh" "$home/wi2877/comfyui-container/"
echo ':' >"$home/wi2877/code/vram_sampler.sh"
hit() { prep wi2877; HOME=$home bounded bash "$REPO/rigged-avatars/animate_hit/container.sh" t1 --y1 >"$T/out" 2>&1; }
DOUBLE_PROBE_RC=139 hit; rc=$?
check "animate: probe fault -> probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "animate: probe fault -> ComfyUI not started" test "$(launches)" = 0
OLD=exited hit; rc=$?
check "animate: probe pass -> exit 0" test "$rc" = 0
check "animate: one launch, with its arguments" test "$(grep -c '^run -d --name wi2877 .*--y1$' "$T/podman.log")" = 1
pl=$(probe_line); rl=$(grep -n '^rm wi2877$' "$T/podman.log" | cut -d: -f1)
check "animate: its exited old container removed before the probe" test "${rl:-99}" -lt "${pl:-0}"
check "animate: cleanup ran before the probe" cleanup_before_probe

vram_before_signal() {
  local free vram int
  free=$(grep -n 'curl -sf .*/free$' "$T/out" | cut -d: -f1)
  vram=$(grep -n 'mem_info_vram_used .*below 4294967296' "$T/out" | cut -d: -f1)
  int=$(grep -n 'podman kill -s INT' "$T/out" | cut -d: -f1)
  [ "${free:-99}" -lt "${vram:-0}" ] && [ "$vram" -lt "${int:-0}" ]
}
# Each launcher beside an old container that still runs.
refused() { # LABEL NAME CALL...
  local label=$1 name=$2 rc; shift 2
  OLD=running "$@"; rc=$?
  check "$label: running old container -> its own status" test "$rc" = "$COMFYUI_EXIT_RUNNING"
  check "$label: running old container -> left alone" kept "$name" running
  check "$label: running old container -> no probe, no launch" not called '^run '
  check "$label: running old container -> no lock cleanup" test -e "$hl"
  check "$label: running old container -> named, with the teardown" grep -q "podman kill -s INT $name" "$T/out"
  check "$label: running old container -> the teardown waits for the VRAM before the signal" vram_before_signal
}
refused launcher wi1626 launch
refused funcontrol wi2579 fc
refused animate wi2877 hit

cat >"$T/fake-launch.sh" <<EOF
#!/usr/bin/env bash
echo "launched \$*" >"$T/launched"
EOF
chmod +x "$T/fake-launch.sh"
rm -f "$T/launched"
DOUBLE_PROBE_RC=139 wrap --replace wi2579 -- "$T/fake-launch.sh" a b; rc=$?
check "wrapper: probe fault -> probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "wrapper: probe fault -> launcher not run" test ! -e "$T/launched"
check "wrapper: refusal printed" grep -q 'NOT started' "$T/out"
check "wrapper: cleanup ran before the probe (probe faulting)" cleanup_before_probe
check "wrapper: re-probe command names the checkout" grep -qF -- "--checkout $home/wi1611/ComfyUI" "$T/out"
check "wrapper: refusal says to run the launcher again after a pass" grep -q 'run the launcher again' "$T/out"
DOUBLE_PROBE_RC=139 wrap --image other/img:1
check "wrapper: re-probe command keeps a non-default image" grep -qF -- "--image other/img:1" "$T/out"
DOUBLE_PROBE_STATE=running wrap -- "$T/fake-launch.sh" a b; rc=$?
check "wrapper: a probe that hangs -> probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "wrapper: a probe that hangs -> launcher not run" test ! -e "$T/launched"
check "wrapper: a probe that hangs is reported timed out at 5 s" grep -q 'timed out after 5 s' "$T/out"
OLD=exited DOUBLE_PROBE_RC=0 wrap --replace wi2579 -- "$T/fake-launch.sh" a b; rc=$?
check "wrapper: probe pass -> launcher run with its arguments" grep -qx 'launched a b' "$T/launched"
check "wrapper: stale lock removed" lock_gone
check "wrapper: cleanup ran before the probe (probe passing)" cleanup_before_probe
pl=$(probe_line); rl=$(grep -n '^rm wi2579$' "$T/podman.log" | cut -d: -f1)
check "wrapper: --replace removes an exited container before the probe" test "${rl:-99}" -lt "${pl:-0}"
check "wrapper: probe carries the device flags in order" grep -q -- "--name comfyui-probe-[0-9]* $FLAGS localhost/wi1611-comfyui:0.34.6 python -c" "$T/podman.log"

rm -f "$T/launched"
refused "wrapper --replace" wi2579 wrap --replace wi2579 -- "$T/fake-launch.sh" a b
OLD=created wrap --replace wi2579; check "wrapper --replace: created -> removed" called '^rm wi2579$'
OLD=paused wrap --replace wi2579; rc=$?
check "wrapper --replace: paused -> refused" test "$rc" = "$COMFYUI_EXIT_RUNNING"
check "wrapper --replace: paused -> left alone" kept wi2579 paused
DOUBLE_PS_FAIL=1 OLD=exited wrap --replace wi2579; rc=$?
check "wrapper --replace: podman silent -> refused" test "$rc" = "$COMFYUI_EXIT_RUNNING"
check "wrapper --replace: podman silent -> state unknown, left alone" grep -q 'state: unknown' "$T/out"
check "wrapper --replace: podman silent -> not removed" kept wi2579 exited
DOUBLE_RM_FAIL=1 OLD=exited wrap --replace wi2579; rc=$?
check "wrapper --replace: removal fails -> refused" test "$rc" = "$COMFYUI_EXIT_RUNNING"
check "wrapper --replace: removal fails -> no probe" not called '^run '
wrap --replace wi2579; rc=$?
check "wrapper --replace: absent -> goes on" test "$rc" = 0
check "wrapper: no launcher run by a refusal" test ! -e "$T/launched"

# --- 4b. error paths ------------------------------------------------------------------------------------------------
s0=$SECONDS
TEST_DEADLINE=1 TEST_KILL_AFTER=1 bounded bash -c "trap '' TERM; sleep 30" 3>"$T/note" 2>/dev/null; rc=$?
check "deadline: a call ignoring SIGTERM returns within 10 s" test $((SECONDS - s0)) -lt 10
check "deadline: a call ignoring SIGTERM is killed (137)" test "$rc" = 137
check "deadline: the timed-out call is reported" grep -q 'timed out after 1 s: bash -c' "$T/note"
s0=$SECONDS
_=$( { bounded bash -c '(sleep 4 &); true' >/dev/null 2>&1; } 3>&1 )
check "deadline: a process left behind does not hold the suite's stderr" test $((SECONDS - s0)) -lt 3
mkdir -p "$T/alone"; cp "$REPO/character-art/prototypes/group-shot/run_container.sh" "$T/alone/"
: >"$T/podman.log"; HOME=$home bounded bash "$T/alone/run_container.sh" >"$T/out" 2>&1; rc=$?
check "launcher alone: non-zero exit" test "$rc" != 0
check "launcher alone: no podman call" test ! -s "$T/podman.log"
cp "$HERE/funcontrol_container.sh" "$T/alone/"
: >"$T/podman.log"; HOME=$home bounded bash "$T/alone/funcontrol_container.sh" >"$T/out" 2>&1; rc=$?
check "funcontrol alone: non-zero exit" test "$rc" != 0
check "funcontrol alone: no podman call" test ! -s "$T/podman.log"
: >"$T/podman.log"; bounded bash "$HERE/preflight.sh" -- "$T/fake-launch.sh" >"$T/out" 2>&1; rc=$?
check "wrapper without --checkout: usage status" test "$rc" = "$COMFYUI_EXIT_USAGE"
check "wrapper without --checkout: no podman call" test ! -s "$T/podman.log"
for opt in --image --replace --checkout; do
  : >"$T/podman.log"; bounded bash "$HERE/preflight.sh" --checkout "$co" "$opt" >"$T/out" 2>&1; rc=$?
  check "wrapper with $opt last: usage status" test "$rc" = "$COMFYUI_EXIT_USAGE"
  check "wrapper with $opt last: no podman call" test ! -s "$T/podman.log"
done
printf 'comfyui_clear_stale_lock() { :; }\ncomfyui_gpu_probe() { :; }\nCOMFYUI_GPU_FLAGS=()\n' >"$T/fake-preflight.sh"
: >"$T/podman.log"; PREFLIGHT=$T/fake-preflight.sh HOME=$home bounded bash "$T/alone/run_container.sh" >"$T/out" 2>&1; rc=$?
check "launcher alone with PREFLIGHT in the environment: non-zero exit" test "$rc" != 0
check "launcher alone with PREFLIGHT in the environment: no podman call" test ! -s "$T/podman.log"

# The probe itself. P is its container, named after this shell.
P=comfyui-probe-$$
# OLD=<state> puts an earlier probe container there, named EARLIER. The call runs under a deadline of its own.
probe() {
  local pid i
  reset; [ -z "${OLD-}" ] || place "$EARLIER" "$OLD"
  comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1 3>&- &
  pid=$!
  for ((i = 0; i < 150; i++)); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
  if kill -9 "$pid" 2>/dev/null; then echo "test: the probe call did not return in 15 s" >&2; wait "$pid" 2>/dev/null; return 124; fi
  wait "$pid"
}
fails() { test "$rc" = "$COMFYUI_EXIT_PROBE"; }
probe; rc=$?
check "probe pass: status 0" test "$rc" = 0
check "probe pass: container removed, without force" test "$(grep '^rm' "$T/podman.log")" = "rm $P"
DOUBLE_PROBE_SECS=1 probe; rc=$?
check "probe that takes a second: waited for, and passes" test "$rc" = 0
DOUBLE_PROBE_RC=139 DOUBLE_PROBE_OUT='2.10.0 True\nalloc ok\nsilu 886.92\n' probe; rc=$?
check "probe with full output but exit 139: probe-failure status" fails
check "probe with full output but exit 139: container removed, without force" test "$(grep '^rm' "$T/podman.log")" = "rm $P"
check "probe with full output but exit 139: no container reported left" not grep -q 'left alone' "$T/out"

s0=$SECONDS
DOUBLE_PROBE_STATE=running COMFYUI_PROBE_TIMEOUT=1 probe; rc=$?
check "probe past its limit: probe-failure status" fails
check "probe past its limit: returns within 10 s" test $((SECONDS - s0)) -lt 10
check "probe past its limit: container left running" kept "$P" running
check "probe past its limit: container and limit printed first" test "$(head -n 1 "$T/out")" = \
  "preflight: probing the GPU in container $P; waiting up to 1 s"
check "probe past its limit: container and state printed" grep -qE "^ +$P running\$" "$T/out"
check "probe past its limit: says not to force-remove it" grep -q 'Do not kill, stop or force-remove it' "$T/out"
check "probe past its limit: reported" grep -q 'timed out after 1 s' "$T/out"
DOUBLE_PROBE_STATE=created COMFYUI_PROBE_TIMEOUT=1 probe; rc=$?
check "probe past its limit, still created: probe-failure status" fails
check "probe past its limit, still created: left alone" kept "$P" created

s0=$SECONDS
DOUBLE_RUN_BLOCK=3 COMFYUI_PROBE_TIMEOUT=1 probe; rc=$?
check "podman run blocked: probe-failure status" fails
check "podman run blocked: returned before the client did" not called 'client finished'
check "podman run blocked: says the container may still appear" grep -q "may still appear" "$T/out"
check "podman run blocked: container named" grep -qE "^ +$P absent\$" "$T/out"
for ((i = 0; i < 60; i++)); do called 'client finished' && break; sleep 0.1; done
check "podman run blocked: the client was left to finish" called 'client finished'
check "podman run blocked: its container is left" kept "$P" exited

# The deadline here is timeout's, which signals the preflight's whole process group while podman is starting.
reset
DOUBLE_RUN_BLOCK=3 TEST_DEADLINE=1 bounded bash "$HERE/preflight.sh" --checkout "$co" >"$T/out" 2>&1; rc=$?
check "caller's group signalled: the preflight ended" test "$rc" = 124
for ((i = 0; i < 60; i++)); do called 'client finished' && break; sleep 0.1; done
check "caller's group signalled: the client was left to finish" called 'client finished'
check "caller's group signalled: the client got no signal" not called SIGNALLED

DOUBLE_RUN_RC=127 DOUBLE_RUN_LEAVES=created probe; rc=$?
check "podman run fails: probe-failure status" fails
check "podman run fails: its message printed" grep -q 'could not start it' "$T/out"
check "podman run fails: created container removed, without force" test "$(grep '^rm' "$T/podman.log")" = "rm $P"
DOUBLE_RUN_RC=125 DOUBLE_RUN_LEAVES=running probe; rc=$?
check "podman run fails beside a running container: probe-failure status" fails
check "podman run fails beside a running container: left alone" kept "$P" running
check "podman run fails beside a running container: named" grep -qE "^ +$P running\$" "$T/out"
DOUBLE_RUN_RC=125 DOUBLE_RUN_LEAVES=exited probe; rc=$?
check "podman run fails beside an exited, passing container: probe-failure status" fails

DOUBLE_PS_FAIL_LATER=1 COMFYUI_PROBE_TIMEOUT=1 probe; rc=$?
check "podman silent after the start: probe-failure status" fails
check "podman silent after the start: left alone" kept "$P" exited
check "podman silent after the start: state unknown" grep -qE "^ +$P unknown\$" "$T/out"
DOUBLE_PS_FAIL=1 probe; rc=$?
check "podman silent before the start: probe-failure status" fails
check "podman silent before the start: nothing started" not called '^run '
check "podman silent before the start: its message printed" grep -q 'Error: no answer' "$T/out"
DOUBLE_WARN=1 probe; rc=$?
check "podman warns on stderr: not read as a container" test "$rc" = 0
check "podman warns on stderr: the warning printed" grep -q 'WARN\[0000\]' "$T/out"
# The exited one has this probe's own name and a passing output, so it could answer for a probe that never started.
for st in running exited; do
  [ "$st" = exited ] && EARLIER=$P || EARLIER=comfyui-probe-1
  OLD=$st probe; rc=$?
  check "an earlier probe container ($st): probe-failure status" fails
  check "an earlier probe container ($st): nothing started" not called '^run '
  check "an earlier probe container ($st): left alone" kept "$EARLIER" "$st"
  check "an earlier probe container ($st): named" grep -qE "^ +$EARLIER $st\$" "$T/out"
done

DOUBLE_LOGS_FAIL=1 probe; rc=$?
check "no output from podman logs: probe-failure status" fails
check "no output from podman logs: container kept" kept "$P" exited
DOUBLE_CODE_FAIL=1 probe; rc=$?
check "no exit status from podman: probe-failure status" fails
check "no exit status from podman: container kept" kept "$P" exited
DOUBLE_RM_FAIL=1 probe; rc=$?
check "exited container cannot be removed: a pass is still a pass" test "$rc" = 0
check "exited container cannot be removed: said" grep -q "podman rm $P" "$T/out"
for limit in 0 -5 1x '08' ' '; do
  COMFYUI_PROBE_TIMEOUT=$limit probe; rc=$?
  check "limit '$limit': usage status" test "$rc" = "$COMFYUI_EXIT_USAGE"
  check "limit '$limit': no podman call" test ! -s "$T/podman.log"
done
# shellcheck disable=SC2329
(mktemp() { return 1; }; probe); rc=$?
check "no temporary file: probe-failure status" fails
check "no temporary file: nothing started" not called '^run '

DOUBLE_PROBE_OUT='2.10.0 True\nalloc ok\nsilu nan\n' probe; rc=$?
check "probe exit 0 with a nan sum: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
DOUBLE_PROBE_OUT='2.10.0 True\nsilu 886.92\n' probe; rc=$?
check "probe exit 0 with a sum but no alloc ok: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
DOUBLE_PROBE_OUT='2.10.0 True\nalloc ok\nUserWarning: something\nsilu 886.92\n' probe; rc=$?
check "probe with a warning before the sum: passes" test "$rc" = 0
DOUBLE_PROBE_SILENT=1 probe; rc=$?
check "probe exit 0 without its output: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"

# --- 4c. the flags are spelled once -----------------------------------------------------------------------------------
gs=$REPO/character-art/prototypes/group-shot/run_container.sh
check "flags: none in run_container.sh" bash -c "! grep -qE '/dev/kfd|HSA_ENABLE_SDMA' '$gs'"
check "flags: none in animate_hit/container.sh" bash -c "! grep -qE '/dev/kfd|HSA_ENABLE_SDMA' '$REPO/rigged-avatars/animate_hit/container.sh'"
check "flags: once each in preflight.sh" test "$(grep -c -- '--device /dev/kfd' "$HERE/preflight.sh"):$(grep -c HSA_ENABLE_SDMA "$HERE/preflight.sh")" = 1:1
others=$(find "$HERE" -type f ! -name preflight.sh ! -name test_preflight.sh -print)
check "flags: none in the rest of tools/comfyui-container" bash -c "[ -z '$others' ] || ! grep -lE '/dev/kfd|HSA_ENABLE_SDMA' $others"
# The regex sees only calls written as bash with the script's path quoted from $REPO, $T/alone, $T/block.sh or $HERE.
# shellcheck disable=SC2016
re='bash "\$(REPO/(character-art/prototypes/group-shot|rigged-avatars/[a-z_]+)|T/alone)/[a-z_]+\.sh"'
# shellcheck disable=SC2016
re+='|bash "\$T/block\.sh"|bash "\$HERE/(preflight|funcontrol_container)\.sh"'
calls=$(grep -E "$re" "$HERE/test_preflight.sh")
check "deadline: every wrapper and launcher call is bounded (12 sites)" \
  test "$(grep -c . <<<"$calls"):$(grep -c 'bounded bash' <<<"$calls")" = 12:12

# --- 4d. the runbook's launch block ----------------------------------------------------------------------------------
if [ -n "${RUNBOOK-}" ]; then
  step4=$(sed -n '/^4\. \*\*Launch\*\*/,/^5\. /p' "$RUNBOOK")
  check "flags: runbook step 4 found" test -n "$step4"
  check "flags: none in the runbook's step 4" bash -c "! grep -qE '/dev/kfd|HSA_ENABLE_SDMA' <<<\"\$1\"" _ "$step4"
  # shellcheck disable=SC2016
  sed -n '/```sh/,/```$/p' <<<"$step4" | sed '/```/d; s/<WI>/wi9999/g' >"$T/block.sh"
  mkdir -p "$home/wi9999/comfyui-container"; cp "$HERE/preflight.sh" "$home/wi9999/comfyui-container/"
  block() { prep wi9999; HOME=$home bounded bash "$T/block.sh" >"$T/out" 2>&1; }
  refused "runbook block" wi9999 block
  DOUBLE_PROBE_RC=139 block; check "runbook block: probe fault -> ComfyUI not started" test "$(launches)" = 0
  OLD=exited block; check "runbook block: probe pass -> one launch" test "$(launches)" = 1
fi

# --- 4e. the whole offline run ----------------------------------------------------------------------------------------
check "whole run: containers were removed, without force" grep -qE '^rm [^-]' "$T/all.log"
check "whole run: no kill, stop or forced removal" not grep -E '^(kill|stop|restart|pod|system) |^rm .*(-f|--force|-t)' "$T/all.log"
check "whole run: no podman client was signalled" not grep SIGNALLED "$T/all.log"
# animate_hit/container.sh's own inspect, after the launch, is the one with {{.Id}}.
bare=$(grep -E '^(ps|inspect|logs|rm) ' "$T/all.log" | grep -vcF '{{.Id}}')
under=$(grep -cE '^timeout -k 5 20 podman (ps|inspect|logs|rm) ' "$T/all.log")
check "whole run: every query and removal is bounded" test "$bare" -gt 0 -a "$bare" = "$under"
check "whole run: no podman run is under a time limit" not grep -E '^timeout .*podman run' "$T/all.log"

# --- 4f. nan_run.sh takes an idle old container down before the launcher runs --------------------------------------------
# Doubles for curl, dmesg and the launcher. A case that gets past the launch ends at the prompt, which has no script here.
cat >"$T/bin/curl" <<'EOF'
#!/usr/bin/env bash
echo "curl $*" >>"$PODMAN_LOG"
case "$*" in
  */queue) [ "$(cat "$T/queued")" = 0 ] && echo '{"queue_running": [], "queue_pending": []}' \
    || echo '{"queue_running": [1], "queue_pending": []}' ;;
  */free)
    [ -z "${D_FREE_RC-}" ] || exit "$D_FREE_RC"
    [ -n "${D_VRAM_STAYS-}" ] || echo 700000000 >"$T/vram"
    [ -z "${D_QUEUED_LATER-}" ] || echo 1 >"$T/queued"
    [ -z "${D_FAULT_LATER-}" ] || echo 'Oops: 000d' >>"$T/dmesg" ;;
esac
EOF
# shellcheck disable=SC2016
printf '#!/usr/bin/env bash\ncat "$T/dmesg"\n' >"$T/bin/dmesg"
mkdir -p "$home/wi2579/comfyui-container" "$home/wi2871/code"
cat >"$home/wi2579/comfyui-container/funcontrol_container.sh" <<'EOF'
#!/usr/bin/env bash
echo "launcher, old container $(cat "$DOUBLE_CTR/wi2871")" >>"$PODMAN_LOG"
sleep "${D_LAUNCH_SECS:-0}"
echo "launcher finished" >>"$PODMAN_LOG"
exit "${D_LAUNCH_RC:-0}"
EOF
chmod +x "$T/bin/curl" "$T/bin/dmesg" "$home/wi2579/comfyui-container/funcontrol_container.sh"
export T
stop=$home/wi2871/STOP
nan() { reset; place wi2871 running; rm -f "$stop"; echo "${D_QUEUED:-0}" >"$T/queued"; echo 20000000000 >"$T/vram"
  echo 'boot' >"$T/dmesg"; echo 'a1 x' >"$T/list"
  HOME=$home PODMAN_ALL=$T/nan.log NAN_VRAM=$T/vram NAN_DOWN_LIMIT=1 NAN_LAUNCH_LIMIT=${LIMIT:-10} \
    bounded bash "$REPO/rigged-avatars/funcontrol_hit/nan_run.sh" "$T/list" >"$T/out" 2>&1; }
no_signal() { # LABEL REASON
  check "nan_run: $1 -> STOP" grep -q "$2" "$stop"
  check "nan_run: $1 -> no signal, left running" kept wi2871 running
  check "nan_run: $1 -> not launched" not called '^launcher'
}
nan
check "nan_run: idle old container -> SIGINT" called '^kill -s INT wi2871$'
check "nan_run: idle old container -> exited before the launcher runs" called '^launcher, old container exited'
check "nan_run: idle old container -> goes on to the prompt" grep -q 'the prompt failed' "$stop"
DOUBLE_DEAF=1 nan
check "nan_run: SIGINT ignored -> STOP" grep -q 'has not exited after SIGINT' "$stop"
check "nan_run: SIGINT ignored -> only the one signal" test "$(grep -cE '^(kill|stop|rm)' "$T/podman.log")" = 1
check "nan_run: SIGINT ignored -> not launched" not called '^launcher'
D_QUEUED=1 nan; no_signal "a queued prompt" "queue reads '1'"
D_FREE_RC=22 nan; no_signal "/free fails" 'free did not answer'
D_VRAM_STAYS=1 nan; no_signal "VRAM stays" 'VRAM did not fall'
D_QUEUED_LATER=1 nan; no_signal "a prompt after /free" 'changed after /free'
D_FAULT_LATER=1 nan; no_signal "a fault after /free" 'changed after /free'
D_LAUNCH_RC=3 nan
check "nan_run: the launcher fails -> STOP" grep -q 'the launcher failed' "$stop"
check "nan_run: the launcher fails -> no prompt" not called 'system_stats'
D_LAUNCH_SECS=3 LIMIT=1 nan
check "nan_run: the launcher runs over -> STOP" grep -q 'ran over its time.*may still start' "$stop"
check "nan_run: the launcher runs over -> no prompt" not called 'system_stats'
for ((i = 0; i < 60; i++)); do called '^launcher finished' && break; sleep 0.1; done
check "nan_run: the launcher runs over -> left to finish" called '^launcher finished'
check "nan_run: no stop or forced removal, and SIGINT alone" not grep -E '^stop |^rm .*-f|^kill -s [^I]|SIGNALLED' "$T/nan.log"

# --- 5-7. live, on ai2 under a reeve GPU claim ----------------------------------------------------------------------
if [ "$LIVE" = 1 ]; then
  export PATH=$REAL_PATH
  hash -r
  [ "$(command -v podman)" != "$T/bin/podman" ] || { echo "--live would run against the podman double" >&2; exit 1; }
  comfyui_gpu_probe "$COMFYUI_IMAGE" "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
  cat "$T/out"
  check "live: real probe passes with the shared flags" test "$rc" = 0
  check "live: real probe printed a finite silu sum" grep -qE 'probe passed \(silu sum -?[0-9]' "$T/out"

  nokfd=(--device /dev/dri --group-add keep-groups --ipc=host -e ROCR_VISIBLE_DEVICES=0 -e HSA_ENABLE_SDMA=0)
  comfyui_gpu_probe "$COMFYUI_IMAGE" "${nokfd[@]}" >"$T/out" 2>&1; rc=$?
  cat "$T/out"
  check "live: probe without /dev/kfd fails with the probe status" test "$rc" = "$COMFYUI_EXIT_PROBE"
  check "live: probe without /dev/kfd prints the refusal" grep -q 'NOT started' "$T/out"

  : >"$L"
  name=wi2835-mount-$$
  podman run -d --rm --pull=never --network none --name "$name" -v "$co:/x" docker.io/library/ubuntu:24.04 sleep 120 >/dev/null
  comfyui_clear_stale_lock "$co" >"$T/out" 2>&1; cat "$T/out"
  check "live: lock kept while a real container mounts the checkout" test -f "$L"
  podman rm -f -t 0 "$name" >/dev/null 2>&1
  comfyui_clear_stale_lock "$co" >"$T/out" 2>&1; cat "$T/out"
  check "live: lock removed after that container is gone" test ! -e "$L"
fi

echo "passed $PASS, failed $FAIL"
[ "$FAIL" = 0 ]
