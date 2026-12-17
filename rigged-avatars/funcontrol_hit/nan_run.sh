#!/bin/bash
# WI 2871, on ai2 as notdave: each list line is one nan_split.py call in its own fresh wi1611 container.
#   nan_run.sh faults   (the fault lines of a kernel log on stdin)
#   nan_run.sh LIST     (a line: "<tag> <nan_split.py arguments>"; results in ~/wi2871/runs/<tag>/)
# Before a new container the last prompt must have finished, the queue be empty and dmesg clean; only then is the old
# one freed, sent SIGINT and left to exit. Any doubt writes ~/wi2871/STOP and ends, leaving the container and the card
# alone.
set -u
W=$HOME/wi2871
NAME=wi2871
URL=http://127.0.0.1:7124
PY=/opt/comfyui-env/bin/python
VRAM=${NAN_VRAM:-/sys/class/drm/card1/device/mem_info_vram_used}
LAUNCH_LIMIT=${NAN_LAUNCH_LIMIT:-420}
DOWN_LIMIT=${NAN_DOWN_LIMIT:-60}
FLAGS=(--disable-pinned-memory --disable-async-offload)

halt() { echo "$(date '+%F %T') STOP: $*" | tee "$W/STOP"; exit 1; }
# Kernel faults and GPU-runtime crashes ("traps: python... in libamdhip64.so") in the kernel log on stdin.
# The one exception is a crash of 2026-12-08 that is still in ai2's log and was neither.
KNOWN='traps: .NET TP Worker[299689] general protection fault'
fault_lines() {
	grep -vF "$KNOWN" | grep -iE 'bad page|oops|corrupted page|general protection|segfault|rcu.*stall'
}
kernel_lines() {
	local log
	log=$(timeout 20 dmesg) && [ -n "$log" ] || { echo unreadable; return; }
	fault_lines <<< "$log" | wc -l
}

container_state() { timeout 20 podman ps -a --filter "name=^$NAME\$" --format '{{.State}}'; }
queued() {
	curl -s -m 10 "$URL/queue" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(len(d["queue_running"])+len(d["queue_pending"]))'
}
vram_freed() {
	local used
	used=$(cat "$VRAM")
	[[ $used =~ ^[0-9]+$ ]] && [ "$used" -lt $((4 << 30)) ]
}
# Decides whether the old container may be sent SIGINT: prompts queued, kernel fault lines. Pure: it reads nothing.
may_stop() { [ "$1" = 0 ] && [ "$2" = 0 ]; }
# /free answers before the models are gone, so the signal waits for the VRAM to fall.
take_down() {
	local end
	curl -s -f -m 30 -o /dev/null -X POST -H 'Content-Type: application/json' \
		-d '{"unload_models": true, "free_memory": true}' "$URL/free" || halt "$1: /free did not answer; no signal was sent"
	end=$((SECONDS + DOWN_LIMIT))
	until vram_freed; do
		[ "$SECONDS" -lt "$end" ] || halt "$1: VRAM did not fall after /free; no signal was sent"
		sleep 1
	done
	may_stop "$(queued)" "$(kernel_lines)" || halt "$1: the queue or dmesg changed after /free; no signal was sent"
	podman kill -s INT "$NAME" > /dev/null || halt "$1: SIGINT could not be sent"
	end=$((SECONDS + DOWN_LIMIT))
	until [ "$(container_state)" = exited ]; do
		[ "$SECONDS" -lt "$end" ] || halt "$1: the old container has not exited after SIGINT; it is left alone"
		sleep 1
	done
}
# The wait is bounded, not the launcher: timeout would signal its whole process group, a starting podman included.
launch() {
	local end pid
	COMFYUI_NAME=$NAME "$HOME/wi2579/comfyui-container/funcontrol_container.sh" "${FLAGS[@]}" \
		> "$res/launch.log" 2>&1 < /dev/null &
	pid=$!
	end=$((SECONDS + LAUNCH_LIMIT))
	while kill -0 "$pid" 2> /dev/null; do
		[ "$SECONDS" -lt "$end" ] || halt "$1: the launcher ran over its time; it is left alone and may still start ComfyUI"
		sleep 1
	done
	wait "$pid" || halt "$1: the launcher failed; see $res/launch.log"
}

[ "${1:-}" = faults ] && { fault_lines; exit 0; }
[ -e "$W/STOP" ] && { echo "a STOP file stands: $(cat "$W/STOP")"; exit 1; }
while read -r tag args; do
	[ -n "$tag" ] || continue
	res=$W/runs/$tag
	mkdir -p "$res"
	echo "$(date '+%F %T') $tag: $args"
	n=$(kernel_lines)
	[ "$n" = 0 ] || halt "$tag: dmesg has $n kernel error lines before the launch"
	state=$(container_state) || halt "$tag: podman ps did not answer"
	if [ "$state" = running ]; then
		q=$(queued)
		[ "$q" = 0 ] || halt "$tag: the last container's queue reads '$q', not 0"
		take_down "$tag"
	fi
	launch "$tag"
	for _ in $(seq 90); do curl -s -m 2 -o /dev/null "$URL/system_stats" && break; sleep 2; done
	timeout 20 podman inspect "$NAME" --format '{{.Created}} {{.ImageName}} {{.Config.Cmd}}' > "$res/container.txt"
	# shellcheck disable=SC2086
	(cd "$W/code" && "$PY" nan_split.py $args --out "$res" --server "$URL" --vram "$VRAM") < /dev/null
	rc=$?
	timeout 30 podman logs "$NAME" > "$res/server.log" 2>&1
	timeout 20 dmesg | grep 'hogged CPU' > "$res/hogged.txt"
	[ "$rc" = 3 ] && halt "$tag: the prompt ran over its limit"
	# "Unloaded partially" is an idle model making room; "loaded partially" is one that does not fit.
	grep -qi '\bloaded partially' "$res/server.log" && halt "$tag: a model loaded partially"
	n=$(kernel_lines)
	[ "$n" = 0 ] || halt "$tag: dmesg has $n kernel error lines after the prompt"
	[ "$rc" = 0 ] || halt "$tag: the prompt failed (rc $rc)"
	cp "$HOME"/wi2579/output/wi2871/* "$res/" && rm -f "$HOME"/wi2579/output/wi2871/*
	"$PY" "$W/code/nan_split.py" check "$res"/*.latent "$res" > "$res/check.jsonl"
	cat "$res/check.jsonl"
	grep -E 'Ran out of memory|invalid value' "$res/server.log"
done < "$1"
echo "$(date '+%F %T') LIST DONE"
