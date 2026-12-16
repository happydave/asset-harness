#!/usr/bin/env python3
"""Silhouette overlap of two magenta-keyed 33-frame clips, frame by frame.  clip_iou.py DIR_A DIR_B"""
import sys

import hit_measure as H

a, b = (H.masks(H.frames(d), "magenta") for d in sys.argv[1:3])
v = [H.iou(x, y) for x, y in zip(a, b)]
print(f"mean {sum(v) / 33:.3f}  frames 0-8 {sum(v[:9]) / 9:.3f}  9-32 {sum(v[9:]) / 24:.3f}  "
      f"min {min(v):.3f} at {v.index(min(v))}")
