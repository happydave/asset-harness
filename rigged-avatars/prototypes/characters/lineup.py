"""Render a character's exported VRM 1.0 the way a VRM runtime loads it: neutral, happy, surprised, a wink
and a three-quarter view, framed to the character's own extents.

  ~/blender-4.2/blender -b --python lineup.py -- --vrm DIR/v1_face_rig.vrm --out DIR/lineup
"""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
arg = lambda f: argv[argv.index(f) + 1]
VRM, OUT = Path(arg("--vrm")), Path(arg("--out"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vrm_export          # noqa: E402


def lineup():
    """Render the exported VRM 1.0 as a VRM runtime would load it: front neutral, happy, surprised, a wink,
    and a three-quarter view."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    vrm_export.ensure_addon()
    bpy.ops.import_scene.vrm(filepath=str(VRM))
    scn = bpy.context.scene
    face = next(o for o in scn.objects if o.type == "MESH" and o.data.shape_keys
                and "jawOpen" in o.data.shape_keys.key_blocks)
    kb = face.data.shape_keys.key_blocks
    world = bpy.data.worlds.new("w")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.20, 0.21, 0.24, 1)
    world.node_tree.nodes["Background"].inputs[1].default_value = 0.9
    scn.world = world
    # framed to the character: from the chin line to the top of its tallest prop
    ztop = max((o.matrix_world @ Vector(c)).z for o in scn.objects if o.type == "MESH" for c in o.bound_box)
    zbot = 0.98
    tgt = bpy.data.objects.new("tgt", None)
    tgt.location = (0, 0, (ztop + zbot) / 2)
    scn.collection.objects.link(tgt)
    cam_d = bpy.data.cameras.new("cam")
    cam_d.lens = 70
    cam = bpy.data.objects.new("cam", cam_d)
    scn.collection.objects.link(cam)
    scn.camera = cam
    con = cam.constraints.new("TRACK_TO")
    con.target, con.track_axis, con.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
    sun_d = bpy.data.lights.new("s", "SUN")
    sun_d.energy = 3.2
    sun = bpy.data.objects.new("s", sun_d)
    scn.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(55), 0, math.radians(-25))
    engines = {e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
    scn.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
    scn.render.resolution_x, scn.render.resolution_y = 480, 560
    # the imported VRM faces -Y in Blender (glTF +Z), so the camera sits at -Y
    shots = {"neutral": ({}, 0), "happy": ({"mouthSmileLeft": 1, "mouthSmileRight": 1, "eyeSquintLeft": 0.6,
                                            "eyeSquintRight": 0.6, "browInnerUp": 0.3}, 0),
             "surprised": ({"eyeWideLeft": 1, "eyeWideRight": 1, "browInnerUp": 0.9, "jawOpen": 0.5}, 0),
             "wink": ({"eyeBlinkRight": 1, "mouthSmileLeft": 0.7, "mouthSmileRight": 0.4}, 0),
             "three_quarter": ({"mouthSmileLeft": 0.4, "mouthSmileRight": 0.4}, 35)}
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (vals, yaw) in shots.items():
        for k in kb:
            k.value = 0.0
        for k, v in vals.items():
            if k in kb:
                kb[k].value = v
        r = max(0.95, ((ztop - zbot) / 2 + 0.05) / math.tan(math.atan(18 / 70)))
        cam.location = (r * math.sin(math.radians(yaw)), -r * math.cos(math.radians(yaw)), (ztop + zbot) / 2 + 0.05)
        bpy.context.view_layer.update()
        scn.render.filepath = str(OUT / f"{name}.png")
        bpy.ops.render.render(write_still=True)


lineup()
