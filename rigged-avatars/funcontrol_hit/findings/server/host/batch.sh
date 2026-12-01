#!/bin/bash
# WI 2850: one drive.py call per line of the list ("cell seed"); each clip in its own folder.
cd ~/wi2850
while read -r cell seed; do
  [ -z "$cell" ] && continue
  echo "=== $cell $seed $(date -Is)"
  /opt/comfyui-env/bin/python code/drive.py --cell "$cell" --seed "$seed" --out "${2:-runs}/${cell}_s${seed}"
  echo "rc $? $(date -Is)"
done < "$1"
echo "BATCH DONE $(date -Is)"
