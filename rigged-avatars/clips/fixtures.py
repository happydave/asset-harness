"""Test clips on the target skeleton, built without Blender: the 53 bones at their MPFB rest positions
(identity rest rotations) and a procedural in-place walk whose stance feet track the ground exactly."""
import math

import gltf
import motion
import target

FPS = 30.0
CYCLE_FRAMES = 30
STANCE = 0.6
STRIDE_M = 0.4           # ankle travel in one stance
CROUCH_M = 0.06          # pelvis lowered so the leg reaches both ends of the stride
LIFT_M = 0.15


def to_gltf(p):
    """Blender (x, y, z), Z-up facing −Y, to glTF (x, y, z), Y-up facing +Z."""
    return (p[0], p[2], -p[1])


def heads():
    return {b: to_gltf(target.RIG[b]["head"]["default_position"]) for b in target.BONES}


def build(path, channels, extras=None, name="clip", extra_nodes=None):
    """A glb with `Human.rig` and the 53 bones, and one animation from `channels`
    ({bone: {path: (times, values)}})."""
    b = gltf.Builder()
    arm = b.node(target.ARMATURE)
    h = heads()
    idx = {}
    for bone in target.BONES:
        parent = target.RIG[bone]["parent"]
        p = idx[parent] if parent else arm
        off = h[bone] if not parent else tuple(a - c for a, c in zip(h[bone], h[parent]))
        idx[bone] = b.node(bone, parent=p, translation=off)
    for extra in extra_nodes or []:
        b.node(extra)
    chans = []
    for bone in sorted(channels):
        for path_kind, (times, values) in sorted(channels[bone].items()):
            chans.append((idx[bone], path_kind, times, values))
    b.animation(name, chans, extras)
    b.write(path)
    return idx


def _ik(hip, ankle, l1, l2):
    """Planar two-bone IK in (y, z): thigh and calf directions as angles from straight down (+z forward)."""
    dy, dz = ankle[0] - hip[0], ankle[1] - hip[1]
    d = min(math.hypot(dy, dz), l1 + l2 - 1e-6)
    base = math.atan2(dz, -dy)          # angle of the hip-to-ankle line from straight down
    knee = math.acos(max(-1.0, min(1.0, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d))))
    thigh = base + knee                 # knee bends forward
    calf = thigh - (math.pi - math.acos(max(-1.0, min(1.0, (l1 * l1 + l2 * l2 - d * d) / (2 * l1 * l2)))))
    return thigh, calf


def _angle_down(v):
    """The angle of a (y, z) vector from straight down, positive toward +z."""
    return math.atan2(v[1], -v[0])


def walk_channels(frames=CYCLE_FRAMES + 1, stride=STRIDE_M, lift=LIFT_M, crouch=CROUCH_M):
    """An in-place walk: per frame, rotation channels on every bone (identity unless a leg bone), the
    legs solved so each ankle follows a stance line on the ground and a quick swing arc."""
    h = heads()
    times = [k / FPS for k in range(frames)]
    ch = {b: {"rotation": (times, [(0.0, 0.0, 0.0, 1.0)] * frames)} for b in target.BONES}
    pelvis_rest = tuple(a - c for a, c in zip(h["pelvis"], h["Root"]))
    ch["pelvis"]["translation"] = (times, [(pelvis_rest[0], pelvis_rest[1] - crouch, pelvis_rest[2])] * frames)
    for side, phase0 in (("l", 0.0), ("r", 0.5)):
        thigh, calf, foot = f"thigh_{side}", f"calf_{side}", f"foot_{side}"
        hip_rest = (h[thigh][1], h[thigh][2])
        hip = (hip_rest[0] - crouch, hip_rest[1])
        knee = (h[calf][1], h[calf][2])
        ankle_rest = (h[foot][1], h[foot][2])
        l1, l2 = math.dist(hip_rest, knee), math.dist(knee, ankle_rest)
        rest_thigh = _angle_down((knee[0] - hip_rest[0], knee[1] - hip_rest[1]))
        rest_calf = _angle_down((ankle_rest[0] - knee[0], ankle_rest[1] - knee[1]))
        q_thigh, q_calf, q_foot = [], [], []
        for k in range(frames):
            u = (k / CYCLE_FRAMES + phase0) % 1.0
            if u < STANCE:
                z = ankle_rest[1] + stride / 2 - stride * (u / STANCE)
                y = ankle_rest[0]
            else:
                s = (u - STANCE) / (1 - STANCE)
                z = ankle_rest[1] - stride / 2 + stride * s
                y = ankle_rest[0] + lift * math.sqrt(math.sin(math.pi * s))
            a_thigh, a_calf = _ik(hip, (y, z), l1, l2)
            # rotations about +X: a positive angle swings a downward segment toward +z
            d_thigh = a_thigh - rest_thigh
            d_calf = (a_calf - rest_calf) - d_thigh
            q_thigh.append(gltf.qaxis((1, 0, 0), -math.degrees(d_thigh)))
            q_calf.append(gltf.qaxis((1, 0, 0), -math.degrees(d_calf)))
            q_foot.append(gltf.qaxis((1, 0, 0), math.degrees(d_thigh + d_calf)))
        ch[thigh]["rotation"] = (times, q_thigh)
        ch[calf]["rotation"] = (times, q_calf)
        ch[foot]["rotation"] = (times, q_foot)
    return ch


WALK_SPEC = {"loop": True, "root_mode": "in_place", "grounded": True, "locomotion": True, "events": "contacts"}


def walk_record(path):
    """The clip record a walk built at `path` (without extras) measures to."""
    clip = motion.Clip(path, fps=FPS)
    speed = motion.stance_speed(clip)
    return {"fps": FPS, "frame_start": 0, "frame_end": CYCLE_FRAMES, "loop": True, "one_shot": False,
            "nominal_duration_s": CYCLE_FRAMES / FPS, "move_speed_mps": None if speed is None else round(speed, 6), "speed_method": "stance_foot",
            "events": motion.contact_events(clip), "source": {"kit": "asset-harness-keyed"}}


def build_walk(path, mutate=None, record_mutate=None, name="walk_loop"):
    """Build the walk with its measured record in `extras`; `mutate(channels)` and
    `record_mutate(record)` inject a defect for a negative control."""
    ch = walk_channels()
    if mutate:
        mutate(ch)
    build(path, ch, name=name)
    rec = walk_record(path)
    if record_mutate:
        record_mutate(rec)
    build(path, ch, extras=rec, name=name)
    return rec
