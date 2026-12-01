#!/bin/bash
# Arm (c) c8 on ai: fetch, frame check, every-frame sheets, follow (walk) or extent (punch), cliptools at 128 px for the
# walk on frames 0-42 padded 64 px, view by direction.
cd "$(dirname "$0")/.." || exit 1
P=../../cliptools/.venv/bin/python; T="taskset -c 16-19"
rsync -a ai2:wi2784/out/ animate/ && rsync -a ai2:wi2784/runs/ runs/
for di in down down_left up_left up up_right right down_right; do
  w=animate/c8walk_walk_${di}_81f; p=animate/c8punch_punch_${di}_33f
  case $di in down|down_left|down_right) view=front;; up|up_left|up_right) view=back;; *) view=side;; esac
  if [ -d "$w" ]; then
    echo "== walk $di ($view)"
    $P code/clipsheet.py $w sheets/c8_walk_${di}_every.jpg --cols 9 --scale 0.2
    $T $P code/follow.py $w renders/walk/$di/mannequin
    mkdir -p animate/pad/c8_$di animate/pad/anchor_$di
    $T $P code/pad.py $w animate/pad/c8_${di}_all
    rm -rf animate/pad/c8_$di/*; head -43 < <(ls animate/pad/c8_${di}_all/*.png) | xargs -I{} cp {} animate/pad/c8_$di/
    mkdir -p animate/anchor_$di && cp anchors_c/anchor_$di.png animate/anchor_$di/start.png
    $T $P code/pad.py animate/anchor_$di animate/pad/anchor_$di
    rm -rf animate/out_c8_$di
    $T $P ../../cliptools/cliptools.py run animate/pad/c8_$di animate/out_c8_$di --anchor animate/pad/anchor_$di/start.png \
      --target-height 512 --kcentroid 4 --erode 0 --frames 8 --view $view --name c8_walk_$di > animate/out_c8_$di.log 2>&1 \
      && python3 code/qcsum.py animate/out_c8_$di/report.json || { echo "cliptools refused:"; tail -1 animate/out_c8_$di.log; }
  fi
  if [ -d "$p" ]; then
    echo "== punch $di"
    $P code/clipsheet.py $p sheets/c8_punch_${di}_every.jpg --cols 11 --scale 0.25
    $T $P code/extent.py $p renders/punch/$di/mannequin
  fi
done
