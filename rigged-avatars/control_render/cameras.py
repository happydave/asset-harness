"""Camera directions and framing, defined once for every consumer (control renders here, WI 973's baker later).

theta is the camera's azimuth from the character's `forward`, counter-clockwise about `up` seen from above, so 90 degrees
puts the camera on the character's left and the character faces screen-left. Dimetric cameras are orthographic, 30
degrees above the horizon (Clamor's 2:1 dimetric).
"""
import math

import numpy as np

DIRECTIONS = {"down": 0, "down_left": 45, "left": 90, "up_left": 135,
              "up": 180, "up_right": 225, "right": 270, "down_right": 315}
DIMETRIC_ELEVATION = 30.0


def unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def to_camera(forward, up, theta_deg, elevation_deg):
    """Unit vector from the character toward the camera, in the space `forward` and `up` are given in."""
    f, u = unit(forward), unit(up)
    left = np.cross(u, f)                      # up x forward points to the character's left
    t, e = math.radians(theta_deg), math.radians(elevation_deg)
    horizontal = math.cos(t) * f + math.sin(t) * left
    return unit(math.cos(e) * horizontal + math.sin(e) * u)


def direction(name):
    if name not in DIRECTIONS:
        raise ValueError(f"unknown direction {name!r}; use one of {', '.join(DIRECTIONS)}")
    return DIRECTIONS[name]


def ortho_height(box_height, fill=0.8):
    """World height the frame spans, so the rest-pose box fills `fill` of it."""
    return box_height / fill


def ortho_scale(box_height, width, height, fill=0.8):
    """Blender's ortho_scale spans the larger image side under the default sensor fit."""
    h = ortho_height(box_height, fill)
    return h * max(width, height) / height


def persp_distance(box_height, focal_mm, width, height, fill=0.8, sensor_mm=36.0):
    """Distance at which the box fills `fill` of the vertical field of view (sensor fit on the larger side)."""
    sensor_v = sensor_mm * min(width, height) / max(width, height) if width >= height else sensor_mm
    half_tan = (sensor_v / 2) / focal_mm
    return (ortho_height(box_height, fill) / 2) / half_tan
