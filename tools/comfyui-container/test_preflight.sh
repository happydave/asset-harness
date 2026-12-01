#!/usr/bin/env bash
# Tests for preflight.sh. Offline by default (bash, util-linux flock, a podman double); --live adds the real probe and
# a real mount on ai2, which needs a reeve GPU claim (reeve claims ai2 --wi <id>) before it runs.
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
# The probe's own timeout is lowered because it runs in its own process group, out of this deadline's reach.
exec 3>&2
TEST_DEADLINE=${TEST_DEADLINE:-20} TEST_KILL_AFTER=${TEST_KILL_AFTER:-5}
bounded() {
  local rc
  COMFYUI_PROBE_TIMEOUT=5 timeout -k "$TEST_KILL_AFTER" "$TEST_DEADLINE" "$@" 3>&-; rc=$?
  case $rc in 124|137) echo "test: timed out after $TEST_DEADLINE s: $*" >&3 ;; esac
  return "$rc"
}

# shellcheck source=preflight.sh
. "$HERE/preflight.sh"

# A podman double: logs every call to $PODMAN_LOG, never calls the real podman. Its answers come from env:
#   DOUBLE_PS (ids printed by `ps -q`), DOUBLE_MOUNTS (inspect output), DOUBLE_INSPECT_FAIL, DOUBLE_PROBE_RC,
#   DOUBLE_PROBE_SLEEP, DOUBLE_PROBE_IGNORE_TERM, DOUBLE_PROBE_SILENT, DOUBLE_PROBE_OUT.
mkdir -p "$T/bin"
cat >"$T/bin/podman" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$PODMAN_LOG"
case $1 in
  ps) printf '%s' "${DOUBLE_PS-}"; [ -n "${DOUBLE_PS-}" ] && echo; exit 0 ;;
  inspect) [ -n "${DOUBLE_INSPECT_FAIL-}" ] && exit 125; printf '%s\n' "${DOUBLE_MOUNTS-}"; exit 0 ;;
  rm) exit 0 ;;
  run)
    case " $* " in
      *" -d "*) echo cafe; exit 0 ;;
    esac
    [ -n "${DOUBLE_PROBE_SLEEP-}" ] && sleep "$DOUBLE_PROBE_SLEEP"
    if [ -n "${DOUBLE_PROBE_IGNORE_TERM-}" ]; then trap '' TERM; sleep 30; fi
    rc=${DOUBLE_PROBE_RC:-0}
    if [ -n "${DOUBLE_PROBE_SILENT-}" ]; then exit "$rc"; fi
    if [ -n "${DOUBLE_PROBE_OUT-}" ]; then printf '%b' "$DOUBLE_PROBE_OUT"; exit "$rc"; fi
    if [ "$rc" = 0 ]; then printf '2.10.0 True\nalloc ok\nsilu 886.92\n'; else echo "Segmentation fault"; fi
    exit "$rc" ;;
esac
exit 0
EOF
chmod +x "$T/bin/podman"
with_double() { PATH="$T/bin:$PATH" PODMAN_LOG="$T/podman.log" "$@"; }

# --- 1. the predicate -------------------------------------------------------------------------------------------
check "predicate: empty, free, unmounted regular file -> remove" comfyui_lock_is_stale regular 0 free 0
check "predicate: non-empty -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 1 free 0"
check "predicate: symlink -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale symlink 0 free 0"
check "predicate: held -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 held 0"
check "predicate: held unknown -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 unknown 0"
check "predicate: mounted -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 free 1"
check "predicate: mounters unknown -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale regular 0 free unknown"
check "predicate: absent -> keep" bash -c ". '$HERE/preflight.sh'; ! comfyui_lock_is_stale absent 0 free 0"

# --- 2. the cleanup on locks this test creates (no containers: the double answers ps with nothing) -----------------
co=$T/co; mkdir -p "$co/user"; L=$co/user/comfyui.db.lock
clear_lock() { : >"$T/podman.log"; with_double comfyui_clear_stale_lock "$co" >"$T/out" 2>&1; }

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
--end--" with_double comfyui_clear_stale_lock co >"$T/out" 2>&1)
check "mounters: a relative checkout path still matches the mount" test -f "$L"
DOUBLE_PS=abc DOUBLE_MOUNTS="$co
--end--" with_double comfyui_clear_stale_lock "$T/colink" >"$T/out" 2>&1
check "mounters: a symlinked checkout path still matches the mount" test -f "$L"
rm -f "$L"

# --- 4. the launcher and the wrapper, through the double ------------------------------------------------------------
FLAGS="${COMFYUI_GPU_FLAGS[*]}"
home=$T/home; hl=$home/wi1611/ComfyUI/user/comfyui.db.lock
launch() { mkdir -p "$(dirname "$hl")"; : >"$hl"; [ -f "$hl" ] && PRE=present || PRE=missing; : >"$T/podman.log"
  HOME=$home with_double bounded bash "$REPO/character-art/prototypes/group-shot/run_container.sh" >"$T/out" 2>&1; }
wrap() { mkdir -p "$(dirname "$hl")"; : >"$hl"; [ -f "$hl" ] && PRE=present || PRE=missing; : >"$T/podman.log"
  HOME=$home with_double bounded bash "$HERE/preflight.sh" --checkout "$home/wi1611/ComfyUI" "$@" >"$T/out" 2>&1; }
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
check "launcher: probe fault -> no run -d" bash -c "! grep -q '^run -d' '$T/podman.log'"
check "launcher: probe fault -> no other run besides the probe" test "$(grep -c '^run ' "$T/podman.log")" = 1
for w in 're-probe' 'dmesg' 'coredumpctl' '/dev/shm' '/dev/kfd' 'NOT started' 'No GPU reset'; do
  check "launcher: refusal names '$w'" grep -q -- "$w" "$T/out"
done
check "launcher: stale lock removed (probe faulting)" lock_gone
check "launcher: cleanup ran before the probe (probe faulting)" cleanup_before_probe

DOUBLE_PROBE_RC=0 launch; rc=$?
check "launcher: probe pass -> exit 0" test "$rc" = 0
check "launcher: exactly one run -d" test "$(grep -c '^run -d' "$T/podman.log")" = 1
pl=$(probe_line); dl=$(grep -n '^run -d' "$T/podman.log" | cut -d: -f1)
check "launcher: run -d after the probe" test "${dl:-0}" -gt "${pl:-99}"
rl=$(grep -n '^rm -f wi1626' "$T/podman.log" | head -n 1 | cut -d: -f1)
check "launcher: its old container removed before the probe" test "${rl:-99}" -lt "${pl:-0}"
check "launcher: probe carries the device flags in order" grep -q -- "--name comfyui-probe-[0-9]* $FLAGS localhost/wi1611-comfyui:0.34.6 python -c" "$T/podman.log"
check "launcher: run -d carries the device flags in order" grep -q -- "^run -d --name wi1626 $FLAGS -p " "$T/podman.log"
check "launcher: stale lock removed (probe passing)" lock_gone
check "launcher: cleanup ran before the probe (probe passing)" cleanup_before_probe

# The Fun-Control launcher (WI 2579's container), the same order and flags.
fc() { mkdir -p "$(dirname "$hl")"; : >"$hl"; [ -f "$hl" ] && PRE=present || PRE=missing; : >"$T/podman.log"
  HOME=$home with_double bounded bash "$HERE/funcontrol_container.sh" "$@" >"$T/out" 2>&1; }
DOUBLE_PROBE_RC=139 fc; rc=$?
check "funcontrol: probe fault -> probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "funcontrol: probe fault -> no run -d" bash -c "! grep -q '^run -d' '$T/podman.log'"
check "funcontrol: probe fault -> refusal printed" grep -q 'NOT started' "$T/out"
check "funcontrol: stale lock removed (probe faulting)" lock_gone
check "funcontrol: cleanup ran before the probe (probe faulting)" cleanup_before_probe
DOUBLE_PROBE_RC=0 EXTRA='--x1 --x2' fc --y1; rc=$?
check "funcontrol: probe pass -> exit 0" test "$rc" = 0
check "funcontrol: exactly one run -d" test "$(grep -c '^run -d' "$T/podman.log")" = 1
pl=$(probe_line); dl=$(grep -n '^run -d' "$T/podman.log" | cut -d: -f1)
check "funcontrol: run -d after the probe" test "${dl:-0}" -gt "${pl:-99}"
rl=$(grep -n '^rm -f wi2579' "$T/podman.log" | head -n 1 | cut -d: -f1)
check "funcontrol: its old container removed before the probe" test "${rl:-99}" -lt "${pl:-0}"
check "funcontrol: probe carries the device flags in order" grep -q -- "--name comfyui-probe-[0-9]* $FLAGS localhost/wi1611-comfyui:0.34.6 python -c" "$T/podman.log"
check "funcontrol: run -d carries the device flags in order" grep -q -- "^run -d --name wi2579 $FLAGS -p 127.0.0.1:7124:8188 " "$T/podman.log"
check "funcontrol: EXTRA and arguments reach main.py" grep -q -- "--extra-model-paths-config /wi2579/extra_models.yaml --x1 --x2 --y1\$" "$T/podman.log"
check "funcontrol: stale lock removed (probe passing)" lock_gone
check "funcontrol: cleanup ran before the probe (probe passing)" cleanup_before_probe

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
DOUBLE_PROBE_SLEEP=30 wrap; rc=$?
check "wrapper: a probe that hangs is ended by the probe's own time limit" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "wrapper: a probe that hangs is reported timed out at 5 s" grep -q 'timed out after 5 s' "$T/out"
DOUBLE_PROBE_RC=0 wrap --replace wi2579 -- "$T/fake-launch.sh" a b; rc=$?
check "wrapper: probe pass -> launcher run with its arguments" grep -qx 'launched a b' "$T/launched"
check "wrapper: stale lock removed" lock_gone
check "wrapper: cleanup ran before the probe (probe passing)" cleanup_before_probe
pl=$(probe_line); rl=$(grep -n '^rm -f wi2579' "$T/podman.log" | cut -d: -f1)
check "wrapper: --replace removes the container before the probe" test "${rl:-99}" -lt "${pl:-0}"
check "wrapper: probe carries the device flags in order" grep -q -- "--name comfyui-probe-[0-9]* $FLAGS localhost/wi1611-comfyui:0.34.6 python -c" "$T/podman.log"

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
: >"$T/podman.log"; HOME=$home with_double bounded bash "$T/alone/run_container.sh" >"$T/out" 2>&1; rc=$?
check "launcher alone: non-zero exit" test "$rc" != 0
check "launcher alone: no podman call" test ! -s "$T/podman.log"
cp "$HERE/funcontrol_container.sh" "$T/alone/"
: >"$T/podman.log"; HOME=$home with_double bounded bash "$T/alone/funcontrol_container.sh" >"$T/out" 2>&1; rc=$?
check "funcontrol alone: non-zero exit" test "$rc" != 0
check "funcontrol alone: no podman call" test ! -s "$T/podman.log"
: >"$T/podman.log"; with_double bounded bash "$HERE/preflight.sh" -- "$T/fake-launch.sh" >"$T/out" 2>&1; rc=$?
check "wrapper without --checkout: usage status" test "$rc" = "$COMFYUI_EXIT_USAGE"
check "wrapper without --checkout: no podman call" test ! -s "$T/podman.log"
for opt in --image --replace --checkout; do
  : >"$T/podman.log"; with_double bounded bash "$HERE/preflight.sh" --checkout "$co" "$opt" >"$T/out" 2>&1; rc=$?
  check "wrapper with $opt last: usage status" test "$rc" = "$COMFYUI_EXIT_USAGE"
  check "wrapper with $opt last: no podman call" test ! -s "$T/podman.log"
done
printf 'comfyui_clear_stale_lock() { :; }\ncomfyui_gpu_probe() { :; }\nCOMFYUI_GPU_FLAGS=()\n' >"$T/fake-preflight.sh"
: >"$T/podman.log"; PREFLIGHT=$T/fake-preflight.sh HOME=$home with_double bounded bash "$T/alone/run_container.sh" >"$T/out" 2>&1; rc=$?
check "launcher alone with PREFLIGHT in the environment: non-zero exit" test "$rc" != 0
check "launcher alone with PREFLIGHT in the environment: no podman call" test ! -s "$T/podman.log"
: >"$T/podman.log"
DOUBLE_PROBE_SLEEP=5 COMFYUI_PROBE_TIMEOUT=1 with_double comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
check "probe time-out: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "probe time-out: probe container removed by name" grep -q '^rm -f -t 0 comfyui-probe-' "$T/podman.log"
check "probe time-out: reported" grep -q 'timed out' "$T/out"
s0=$SECONDS
DOUBLE_PROBE_IGNORE_TERM=1 COMFYUI_PROBE_TIMEOUT=1 with_double comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
check "probe ignoring SIGTERM: returns within 20 s" test $((SECONDS - s0)) -lt 20
check "probe ignoring SIGTERM: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "probe ignoring SIGTERM: probe container removed by name" grep -q '^rm -f -t 0 comfyui-probe-' "$T/podman.log"
: >"$T/podman.log"
DOUBLE_PROBE_RC=139 DOUBLE_PROBE_OUT='2.10.0 True\nalloc ok\nsilu 886.92\n' with_double comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
check "probe with full output but exit 139: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
check "probe with full output but exit 139: probe container removed" grep -q '^rm -f -t 0 comfyui-probe-' "$T/podman.log"
DOUBLE_PROBE_OUT='2.10.0 True\nalloc ok\nsilu nan\n' with_double comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
check "probe exit 0 with a nan sum: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
DOUBLE_PROBE_OUT='2.10.0 True\nsilu 886.92\n' with_double comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
check "probe exit 0 with a sum but no alloc ok: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"
DOUBLE_PROBE_OUT='2.10.0 True\nalloc ok\nUserWarning: something\nsilu 886.92\n' with_double comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
check "probe with a warning before the sum: passes" test "$rc" = 0
DOUBLE_PROBE_SILENT=1 with_double comfyui_gpu_probe img "${COMFYUI_GPU_FLAGS[@]}" >"$T/out" 2>&1; rc=$?
check "probe exit 0 without its output: probe-failure status" test "$rc" = "$COMFYUI_EXIT_PROBE"

# --- 4c. the flags are spelled once -----------------------------------------------------------------------------------
gs=$REPO/character-art/prototypes/group-shot/run_container.sh
check "flags: none in run_container.sh" bash -c "! grep -qE '/dev/kfd|HSA_ENABLE_SDMA' '$gs'"
check "flags: once each in preflight.sh" test "$(grep -c -- '--device /dev/kfd' "$HERE/preflight.sh"):$(grep -c HSA_ENABLE_SDMA "$HERE/preflight.sh")" = 1:1
others=$(find "$HERE" -type f ! -name preflight.sh ! -name test_preflight.sh -print)
check "flags: none in the rest of tools/comfyui-container" bash -c "[ -z '$others' ] || ! grep -lE '/dev/kfd|HSA_ENABLE_SDMA' $others"
# The regex sees only calls written as bash with the script's path quoted from $REPO, $T/alone or $HERE.
# shellcheck disable=SC2016
re='bash "\$(REPO/character-art/prototypes/group-shot|T/alone)/(run|funcontrol)_container\.sh"|bash "\$HERE/(preflight|funcontrol_container)\.sh"'
calls=$(grep -E "$re" "$HERE/test_preflight.sh")
check "deadline: every wrapper and launcher call is bounded (8 sites)" \
  test "$(grep -c . <<<"$calls"):$(grep -c 'with_double bounded bash' <<<"$calls")" = 8:8
if [ -n "${RUNBOOK-}" ]; then
  step4=$(sed -n '/^4\. \*\*Launch\*\*/,/^5\. /p' "$RUNBOOK")
  check "flags: runbook step 4 found" test -n "$step4"
  check "flags: none in the runbook's step 4" bash -c "! grep -qE '/dev/kfd|HSA_ENABLE_SDMA' <<<\"\$1\"" _ "$step4"
fi

# --- 5-7. live, on ai2 under a reeve GPU claim ----------------------------------------------------------------------
if [ "$LIVE" = 1 ]; then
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
