#!/bin/bash
# WI 2901, on gtr: 1 s samples (epoch, GPU busy %, GTT MiB, MemAvailable MiB) until this spike's container is gone.
# Gone means podman said "absent" (status 1) three checks running; an error or a podman that blocks keeps sampling.
# Watchdog: below 8 GiB of MemAvailable it interrupts the prompt on 7124; still below 20 s later, it stops the
# container named wi2901. Those are its only targets.
#   gtr_watch.sh OUT
out=$1 floor=8192 low=0 absent=0 n=0
dev=/sys/class/drm/card1/device
echo "t busy gtt_mib avail_mib" > "$out"
while [ "$absent" -lt 3 ]; do
	avail=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
	echo "$(date +%s) $(cat $dev/gpu_busy_percent) $(( $(cat $dev/mem_info_gtt_used) / 1048576 )) $avail" >> "$out"
	if [ "$avail" -lt "$floor" ]; then
		low=$((low + 1))
		if [ "$low" = 1 ]; then
			echo "watchdog: MemAvailable $avail MiB, interrupting the prompt on 7124" >> "$out"
			curl -s -m 5 -X POST http://127.0.0.1:7124/interrupt &
		elif [ "$low" = 20 ]; then
			echo "watchdog: MemAvailable $avail MiB, stopping wi2901" >> "$out"
			podman stop -t 30 wi2901 &
		fi
	else
		low=0
	fi
	n=$((n + 1))
	if [ $((n % 10)) = 0 ]; then
		timeout 5 podman container exists wi2901
		s=$?
		case $s in
		0) absent=0 ;;
		1) absent=$((absent + 1)) ;;
		*) absent=0; echo "podman check failed: $s" >> "$out" ;;
		esac
	fi
	sleep 1
done
echo "container gone" >> "$out"
