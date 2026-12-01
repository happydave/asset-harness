#!/bin/bash
# Run each "cell seed frames" line of LIST in turn against the loopback ComfyUI; one log line per clip.
list=$1 d=$HOME/wi2851
cd "$d" || exit 1
while read -r cell seed frames; do
  [ -z "$cell" ] && continue
  echo "$(date +%FT%T) start $cell $seed $frames"
  /opt/comfyui-env/bin/python code/short_strike.py --cell "$cell" --seed "$seed" --frames "$frames" \
    --image inputs/fight_s2.png --records runs --out "out/${cell}_f${frames}_s${seed}" --server http://127.0.0.1:7124
  echo "$(date +%FT%T) end $cell $seed $frames exit $?"
done < "$list"
echo "$(date +%FT%T) batch done"
