"""The target skeleton: MPFB 2's `game_engine` armature as its rig file defines it.

Blender is Z-up with the character facing −Y; the glTF exporter writes Y-up with Blender's −Y as +Z.
So in a clip glb the ground is the plane y = GROUND_Y and the character faces +Z."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RIG_FILE = HERE / "target" / "rig.game_engine.json"
ARMATURE = "Human.rig"
SKELETON_ID = "mpfb2-game_engine"
UP = 1                     # glTF axis index of up
FORWARD = (0.0, 0.0, 1.0)  # glTF direction the character faces
TRANSLATING = ("Root", "pelvis")
FEET = {"l": ("foot_l", "ball_l"), "r": ("foot_r", "ball_r")}
HANDS = ("hand_l", "hand_r")


def load(path=RIG_FILE):
    with open(path) as fh:
        return json.load(fh)


def bones(rig):
    """Bone names, parents before children."""
    order, seen = [], set()

    def visit(name):
        if name in seen:
            return
        parent = rig[name]["parent"]
        if parent:
            visit(parent)
        seen.add(name)
        order.append(name)

    for name in sorted(rig):
        visit(name)
    return order


def ground_z(rig):
    """The ground, in the rig file's (Blender) coordinates: the z of `Root`'s tail."""
    return rig["Root"]["tail"]["default_position"][2]


def hip_height(rig):
    """The pelvis head's height above the ground, in metres."""
    return rig["pelvis"]["head"]["default_position"][2] - ground_z(rig)


RIG = load()
BONES = bones(RIG)
GROUND_Y = ground_z(RIG)
HIP_HEIGHT = hip_height(RIG)
