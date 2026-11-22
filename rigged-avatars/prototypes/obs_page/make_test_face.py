"""Render the frames of a fake-camera clip for `drive_check.py`: a VRM face front-on, neutral, mouth open
and smiling, as a webcam would see it.

  ~/blender-4.2/blender -b --python make_test_face.py -- --vrm FACE.vrm --out DIR
"""
import math
import sys
from pathlib import Path

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
arg = lambda f: argv[argv.index(f) + 1]
VRM, OUT = Path(arg("--vrm")), Path(arg("--out"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vrm_export          # noqa: E402

SHOTS = {"neutral": {}, "open": {"jawOpen": 1.0}, "smile": {"mouthSmileLeft": 1.0, "mouthSmileRight": 1.0}}

bpy.ops.wm.read_factory_settings(use_empty=True)
vrm_export.ensure_addon()
bpy.ops.import_scene.vrm(filepath=str(VRM))
scn = bpy.context.scene
face = next(o for o in scn.objects if o.type == "MESH" and o.data.shape_keys and "jawOpen" in o.data.shape_keys.key_blocks)
kb = face.data.shape_keys.key_blocks
world = bpy.data.worlds.new("w")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.55, 0.55, 0.58, 1)
scn.world = world
cam_d = bpy.data.cameras.new("cam")
cam_d.lens = 50
cam = bpy.data.objects.new("cam", cam_d)
scn.collection.objects.link(cam)
cam.location = (0.0, -1.05, 1.15)
cam.rotation_euler = (math.radians(90), 0, 0)
scn.camera = cam
sun_d = bpy.data.lights.new("s", "SUN")
sun_d.energy = 3.0
sun = bpy.data.objects.new("s", sun_d)
scn.collection.objects.link(sun)
sun.rotation_euler = (math.radians(60), 0, math.radians(-20))
engines = {e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
scn.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
scn.render.resolution_x, scn.render.resolution_y = 640, 480
OUT.mkdir(parents=True, exist_ok=True)
for name, vals in SHOTS.items():
    for k in kb:
        k.value = vals.get(k.name, 0.0)
    bpy.context.view_layer.update()
    scn.render.filepath = str(OUT / f"{name}.png")
    bpy.ops.render.render(write_still=True)
print("TEST_FACE_DONE")
