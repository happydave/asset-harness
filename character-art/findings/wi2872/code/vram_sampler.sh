#!/bin/bash
out=$1
src=/sys/class/drm/card1/device/mem_info_vram_used
echo "# $src every 5 s, started $(date +%s)" > "$out"
while :; do echo "$(date +%s) $(cat "$src")" >> "$out"; sleep 5; done
