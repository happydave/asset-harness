"""Measurements of a clip on the target skeleton: per-frame bone positions, contacts, move speed,
events, jerk. The checks judge these; the set command writes them into the clip record."""
import math

import gltf
import target

CONTACT_HEIGHT_M = 0.05  # Kimodo's benchmark: toe under 5 cm is a contact candidate


class Clip:
    """One animation of a glb, sampled once per frame on the target's bones."""

    def __init__(self, path, animation=0, fps=30.0):
        self.path = path
        self.doc, self.bin = gltf.read_glb(path)
        if isinstance(animation, str):
            names = [a.get("name") for a in self.doc.get("animations", [])]
            animation = names.index(animation)
        self.anim = gltf.Animation(self.doc, self.bin, animation)
        self.name = self.anim.name
        self.extras = self.anim.extras
        self.fps = float(self.extras.get("fps", fps))
        self.frames = int(round(self.anim.duration() * self.fps)) + 1
        self.nodes = {n.get("name"): i for i, n in enumerate(self.doc.get("nodes", []))}
        self._pos = None
        self._rot = None

    def times(self):
        return [k / self.fps for k in range(self.frames)]

    def positions(self):
        """{bone: [(x, y, z) per frame]} in glTF world space, for the target bones present."""
        if self._pos is None:
            present = [b for b in target.BONES if b in self.nodes]
            self._pos = {b: [] for b in present}
            for t in self.times():
                world = gltf.world_matrices(self.doc, self.anim, t)
                for b in present:
                    self._pos[b].append(gltf.position(world[self.nodes[b]]))
        return self._pos

    def local_rotations(self, frame):
        t = frame / self.fps
        out = {}
        for b in target.BONES:
            i = self.nodes.get(b)
            if i is not None:
                rest = gltf.node_rest(self.doc["nodes"][i])[1]
                out[b] = self.anim.sample(i, "rotation", t, rest)
        return out


def height(p):
    return p[target.UP] - target.GROUND_Y


def velocity(track, fps, k):
    """Central difference (one-sided at the ends), metres per second."""
    a, b = max(k - 1, 0), min(k + 1, len(track) - 1)
    if a == b:
        return (0.0, 0.0, 0.0)
    return tuple((track[b][i] - track[a][i]) * fps / (b - a) for i in range(3))


def step_velocity(track, fps, k):
    """Forward difference from frame k to k + 1, metres per second: the speed over a contact pair."""
    return tuple((track[k + 1][i] - track[k][i]) * fps for i in range(3))


def stance_speed(clip):
    """In-place move speed from the feet: the mean backward speed of each ball over frame pairs where it
    is under the contact height on both frames and moving backward, averaged over the two feet. None
    without stance."""
    pos = clip.positions()
    per_foot = []
    for _, ball in target.FEET.values():
        track = pos.get(ball)
        if not track:
            continue
        speeds = []
        for k in range(len(track) - 1):
            forward = sum(step_velocity(track, clip.fps, k)[i] * target.FORWARD[i] for i in range(3))
            if height(track[k]) < CONTACT_HEIGHT_M and height(track[k + 1]) < CONTACT_HEIGHT_M and forward < 0:
                speeds.append(-forward)
        if speeds:
            per_foot.append(sum(speeds) / len(speeds))
    return sum(per_foot) / len(per_foot) if per_foot else None


def ground_velocity(v, move_speed):
    """A foot's velocity relative to the ground of an in-place clip that travels at `move_speed`."""
    return tuple(v[i] + move_speed * target.FORWARD[i] for i in range(3))


def contacts(clip):
    """{foot: [contact frame, ...]}: the ball under the contact height on this frame and the next."""
    pos = clip.positions()
    out = {}
    for foot, (_, ball) in target.FEET.items():
        track = pos.get(ball, [])
        out[foot] = [k for k in range(len(track) - 1)
                     if height(track[k]) < CONTACT_HEIGHT_M and height(track[k + 1]) < CONTACT_HEIGHT_M]
    return out


def intervals(frames):
    """Runs of consecutive frames as (first, last) pairs."""
    runs = []
    for f in frames:
        if runs and f == runs[-1][1] + 1:
            runs[-1][1] = f
        else:
            runs.append([f, f])
    return [tuple(r) for r in runs]


def contact_events(clip):
    """`foot_plant` at each stance interval's first frame and `foot_lift` after its last, by frame."""
    last = clip.frames - 1
    events = []
    for foot, frames in contacts(clip).items():
        for first, end in intervals(frames):
            if first > 0:
                events.append({"type": "foot_plant", "foot": foot, "frame": first})
            if end + 1 < last:
                events.append({"type": "foot_lift", "foot": foot, "frame": end + 1})
    return finish_events(events, clip.frames)


def hit_event(clip):
    """One `hit` at the frame of the striking hand's peak speed."""
    pos = clip.positions()
    best = (-1.0, 0, None)
    for hand in target.HANDS:
        track = pos.get(hand, [])
        for k in range(len(track)):
            s = math.sqrt(sum(c * c for c in velocity(track, clip.fps, k)))
            if s > best[0]:
                best = (s, k, hand)
    return finish_events([{"type": "hit", "bone": best[2], "frame": best[1]}], clip.frames)


def finish_events(events, frames):
    span = max(frames - 1, 1)
    for e in events:
        e["phase"] = round(e["frame"] / span, 6)
    return sorted(events, key=lambda e: (e["frame"], e["type"], e.get("foot", "")))


def jerk_p95(clip):
    """The 95th percentile of joint jerk magnitude over all target bones and frames, m/s³."""
    values = []
    fps3 = clip.fps ** 3
    for track in clip.positions().values():
        for k in range(len(track) - 3):
            j = [(track[k + 3][i] - 3 * track[k + 2][i] + 3 * track[k + 1][i] - track[k][i]) * fps3 for i in range(3)]
            values.append(math.sqrt(sum(c * c for c in j)))
    if not values:
        return 0.0
    values.sort()
    return values[min(len(values) - 1, int(math.ceil(0.95 * len(values))) - 1)]


def root_track(clip):
    """The pelvis's ground-plane travel from the first frame to the last, and its yaw change."""
    track = clip.positions().get("pelvis")
    if not track:
        return {"travel_m": 0.0, "dx_m": 0.0, "dz_m": 0.0}
    dx, dz = track[-1][0] - track[0][0], track[-1][2] - track[0][2]
    return {"travel_m": round(math.hypot(dx, dz), 6), "dx_m": round(dx, 6), "dz_m": round(dz, 6)}
