"""COCO-18 limb pairs and colours, the OpenPose drawing convention as comfy-sprite-lab writes it down.

Source: https://github.com/themessie/comfy-sprite-lab at d08fffd50c6203956ca2a3e04ad11d1d6e438cd9, `pose_start.py`
lines 41-44 (`LIMBS`, `COLOURS`), copied as data. Copyright (c) 2026 themessie. MIT License; the full text is in LICENSE
beside this file.

Point order: 0 nose, 1 neck, 2-4 right shoulder/elbow/wrist, 5-7 left, 8-10 right hip/knee/ankle, 11-13 left,
14/15 right/left eye, 16/17 right/left ear. Limb i is drawn in COLOURS[i] x 0.6 and point i's disc in COLOURS[i].
"""
LIMBS = [(1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10), (1, 11), (11, 12), (12, 13), (1, 0), (0, 14), (14, 16),
         (0, 15), (15, 17)]
COLOURS = [(255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0), (0, 255, 0), (0, 255, 85), (0, 255, 170),
           (0, 255, 255), (0, 170, 255), (0, 85, 255), (0, 0, 255), (85, 0, 255), (170, 0, 255), (255, 0, 255), (255, 0, 85), (255, 0, 0)]
