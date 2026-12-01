#!/bin/bash
# Run the spike's plan against the loopback ComfyUI; done file holds the exit status.
d=$HOME/wi2872 only=$1
cd "$d" || exit 1
/opt/comfyui-env/bin/python code/cnspike.py --dir "$d" --server http://127.0.0.1:7124 --only "$only" > "$d/logs/batch.log" 2>&1
echo $? > "$d/logs/batch.done.tmp"; mv "$d/logs/batch.done.tmp" "$d/logs/batch.done"
