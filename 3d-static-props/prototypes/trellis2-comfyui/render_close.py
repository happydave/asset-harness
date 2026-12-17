"""Two close views of a GLB, textured or as plain grey clay, to tell a rough surface from a rough texture.

    blender -b -P render_close.py -- IN.glb OUT_PREFIX tex|clay

The views are aimed at the middle of an object about one unit across, which is how the lane's meshes come out.
"""
import bpy, sys, math
src, out, mode = sys.argv[sys.argv.index("--") + 1:]
if mode not in ("tex", "clay"):
    sys.exit(f"the mode is tex or clay, not {mode}")
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if mode == "clay":
    m = bpy.data.materials.new("clay"); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]; b.inputs["Base Color"].default_value = (.5, .5, .5, 1); b.inputs["Roughness"].default_value = .6
    for o in meshes:
        o.data.materials.clear(); o.data.materials.append(m)
s = bpy.context.scene
w = bpy.data.worlds.new("w"); s.world = w; w.use_nodes = True; w.node_tree.nodes["Background"].inputs[1].default_value = .8
t = bpy.data.objects.new("t", None); s.collection.objects.link(t)
c = bpy.data.objects.new("c", bpy.data.cameras.new("c")); s.collection.objects.link(c); s.camera = c; c.data.lens = 85
l = bpy.data.objects.new("l", bpy.data.lights.new("l", type="SUN")); l.data.energy = 3; s.collection.objects.link(l)
for o in (c, l):
    k = o.constraints.new(type="TRACK_TO"); k.target = t; k.track_axis = "TRACK_NEGATIVE_Z"; k.up_axis = "UP_Y"
e = [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
s.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in e else "BLENDER_EEVEE"
s.render.resolution_x = s.render.resolution_y = 768
for i, (tx, ty, tz) in enumerate(((0, 0, .05), (0, 0, -.1))):
    t.location = (tx, ty, tz)
    a = math.radians((-60, 30)[i])
    c.location = (tx + 1.5 * math.cos(a), ty + 1.5 * math.sin(a), tz + .7)
    l.location = (tx + 1.5 * math.cos(a + .6), ty + 1.5 * math.sin(a + .6), tz + .9)
    bpy.context.view_layer.update()
    s.render.filepath = f"{out}_{mode}_{i}.png"; bpy.ops.render.render(write_still=True)
