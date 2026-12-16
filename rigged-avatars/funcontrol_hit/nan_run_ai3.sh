#!/bin/bash
# WI 2871, on ai3 as notdave: nan_split.py calls in a row in one temporary container of the CUDA ComfyUI image, with
# ComfyUI's default memory settings. The standing service (container comfyui, port 8188) is not touched.
#   nan_run_ai3.sh up          start the container wi2871 on 127.0.0.1:7124
#   nan_run_ai3.sh run LIST    (a line: "<tag> <nan_split.py arguments>"; results in ~/wi2871/runs/<tag>/)
#   nan_run_ai3.sh down        stop and remove that container
set -u
W=$HOME/wi2871
NAME=wi2871
URL=http://127.0.0.1:7124
IMAGE=localhost/comfyui-cuda:0.46.3

up() {
	local flags gpu
	flags=$(python3 "$HOME/comfyui/cdi_to_podman_args.py" --spec /var/run/cdi/nvidia.yaml all) || exit 1
	read -r -a gpu <<< "$flags"
	mkdir -p "$W/input" "$W/output" "$W/user" "$W/runs"
	podman run -d --name "$NAME" --shm-size 8g --init -p 127.0.0.1:7124:8188 "${gpu[@]}" \
		-v "$W/models:/opt/comfyui/models:ro" \
		-v "$W/input:/opt/comfyui/input" -v "$W/output:/opt/comfyui/output" -v "$W/user:/opt/comfyui/user" \
		-v "$W/code:/wi2871code:ro" \
		"$IMAGE" sh -c 'ldconfig && python /opt/check_sm120.py && exec python main.py --listen 0.0.0.0 --port 8188' || exit 1
	for _ in $(seq 60); do curl -s -m 2 -o /dev/null "$URL/system_stats" && return 0; sleep 2; done
	echo "the server did not answer"; podman logs --tail 30 "$NAME"; return 1
}

run() {
	while read -r tag args; do
		[ -n "$tag" ] || continue
		res=$W/runs/$tag
		mkdir -p "$res"
		echo "$(date '+%F %T') $tag: $args"
		before=$(podman logs "$NAME" 2>&1 | wc -l)
		# shellcheck disable=SC2086
		(cd "$W/code" && python3 nan_split.py $args --out "$res" --server "$URL") < /dev/null
		rc=$?
		podman logs "$NAME" 2>&1 | tail -n "+$((before + 1))" > "$res/server.log"
		[ "$rc" = 0 ] || { echo "STOP: $tag ended with $rc"; exit 1; }
		podman exec -w /wi2871code "$NAME" sh -c 'python nan_split.py check $(ls /opt/comfyui/output/wi2871/*.latent 2>/dev/null) /opt/comfyui/output/wi2871' \
			< /dev/null > "$res/check.jsonl"
		cat "$res/check.jsonl"
		grep -E 'loaded|Ran out of memory|invalid value' "$res/server.log"
		mv "$W"/output/wi2871/* "$res/"
	done < "$1"
	echo "$(date '+%F %T') LIST DONE"
}

case ${1:-} in
	up) up ;;
	run) run "$2" ;;
	down) podman stop -t 10 "$NAME" && podman rm "$NAME" ;;
	*) echo "usage: nan_run_ai3.sh up|run LIST|down"; exit 2 ;;
esac
