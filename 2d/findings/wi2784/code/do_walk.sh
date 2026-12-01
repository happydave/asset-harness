#!/bin/bash
# Arm (b) on ai: fetch a seed's frames, frame check, every-frame sheet, cliptools run at 128 px with seed 1's profile.
s=$1; cd "$(dirname "$0")/.." || exit 1
P=../../cliptools/.venv/bin/python
rsync -a ai2:wi2784/walk/ walk/raw/
mkdir -p walk/s$s && cp walk/raw/B_walk_s${s}_*.png walk/s$s/
$P code/clipsheet.py walk/s$s sheets/b_walk_s${s}_every.jpg --cols 9 --scale 0.2
taskset -c 16-19 $P ../../cliptools/cliptools.py run walk/s$s walk/out_s$s --profile walk/out_s1/profile.json \
  --kcentroid 4 --erode 0 --frames 8 --view side --name walk_s$s > walk/out_s$s.log 2>&1; echo "cliptools rc=$?"
python3 code/qcsum.py walk/out_s$s/report.json
