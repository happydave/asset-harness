#!/bin/bash
# WI 2871, on ai2 as notdave: each list line is one nan_split.py call in its own fresh wi1611 container.
#   nan_run.sh faults   (the fault lines of a kernel log on stdin)
#   nan_run.sh LIST     (a line: "<tag> <nan_split.py arguments>"; results in ~/wi2871/runs/<tag>/)
# Before a new container the last prompt must have finished, the queue be empty and dmesg clean; only then does the
# launcher remove the old one. Any doubt writes ~/wi2871/STOP and ends, leaving the container and the card alone.
set -u
W=$HOME/wi2871
NAME=wi2871
URL=http://127.0.0.1:7124
PY=/opt/comfyui-env/bin/python
VRAM=/sys/class/drm/card1/device/mem_info_vram_used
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

[ "${1:-}" = faults ] && { fault_lines; exit 0; }
[ -e "$W/STOP" ] && { echo "a STOP file stands: $(cat "$W/STOP")"; exit 1; }
while read -r tag args; do
	[ -n "$tag" ] || continue
	res=$W/runs/$tag
	mkdir -p "$res"
	echo "$(date '+%F %T') $tag: $args"
	n=$(kernel_lines)
	[ "$n" = 0 ] || halt "$tag: dmesg has $n kernel error lines before the launch"
	state=$(timeout 20 podman ps -a --filter "name=^$NAME\$" --format '{{.State}}') || halt "$tag: podman ps did not answer"
	if [ "$state" = running ]; then
		q=$(curl -s -m 10 "$URL/queue" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(len(d["queue_running"])+len(d["queue_pending"]))')
		[ "$q" = 0 ] || halt "$tag: the last container's queue reads '$q', not 0"
	fi
	COMFYUI_NAME=$NAME timeout 420 "$HOME/wi2579/comfyui-container/funcontrol_container.sh" "${FLAGS[@]}" \
		> "$res/launch.log" 2>&1 < /dev/null || halt "$tag: the launcher failed or ran over its time"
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
