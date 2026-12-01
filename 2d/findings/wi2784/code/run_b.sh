#!/bin/bash
# Arm (b): seeds 1-3 in order, each skipped when its run record exists; the done file holds the last exit status.
d=$HOME/wi2784 img=$1
for s in 1 2 3; do
  [ -f "$d/walk/B_walk_s$s.run.json" ] && continue
  /opt/comfyui-env/bin/python "$d/code/walk_b.py" --seed $s --image "$img" --out "$d/walk" >> "$d/logs/walk.log" 2>&1 || { echo $? > "$d/logs/walk.done"; exit; }
done
echo 0 > "$d/logs/walk.done"
