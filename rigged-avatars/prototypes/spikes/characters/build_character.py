"""Spike driver (WI 2712), run inside Blender: build one character on the stylized head from a JSON file.

  ~/blender-4.2/blender -b --python build_character.py -- --char CHAR.json --out DIR

A character is `params` (generator constants: proportions, hair size, `HS`), `paint` (a toon_paint spec
override), `props` (rigid pieces on the head bone: ears, glasses, hats, ...), an optional `grid` pattern
painted under the features, and `material` ("toon" or "pbr"). The generator runs unchanged; this file wraps
three of its functions to add props, weight them and swap materials. After the build it renders a lineup of
the exported VRM 1.0 into DIR/lineup/.

`--break-prop-weights` weights the props to `chest` instead of `head`: the control that the prop check fails.
"""
import bpy
import bmesh
import json
import math
import sys
from pathlib import Path

from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
arg = lambda f, d=None: argv[argv.index(f) + 1] if f in argv else d
CHAR = json.loads(Path(arg("--char")).read_text())
OUT = Path(arg("--out"))
OUT.mkdir(parents=True, exist_ok=True)
BREAK = "--break-prop-weights" in argv
(OUT / "paint.json").write_text(json.dumps(CHAR.get("paint", {})))
sys.argv = sys.argv[:sys.argv.index("--")] + ["--", "--out", str(OUT), "--paint", str(OUT / "paint.json")]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import blender_v1_face_rig as g      # noqa: E402
import toon_paint as tp              # noqa: E402
np = tp.np

for k, v in CHAR.get("params", {}).items():
    setattr(g, k, tuple(v) if k == "HS" else v)
if "HS" in CHAR.get("params", {}):
    # These follow the head only by hand: the generator computes them once from the default head.
    g.HAIR_TOP_Z = g.HZ + g.HR * g.HS[2] - 0.004
    g.HAIR_SIDE_X = g.HR * g.HS[0] + 0.018
    g.HEAD_COLLIDER_R = g.HR * g.HS[0]

PROP_VERTS = []                      # torso vertex indices that belong to props
PROP_MATS = []
LOG = {"char": CHAR.get("name"), "props": [], "notes": []}


# ---------------------------------------------------------------------------------------------------------
# geometry helpers
def head_axes():
    return g.HR * g.HS[0], g.HR * g.HS[1], g.HR * g.HS[2]


def front(x, z, out=0.0):
    """A point on the head's front surface at (x, z), pushed `out` metres further forward."""
    return Vector((x, (g._shell_depth(x, z) + out) * g.FACE_Y, z))


def mat(name, rgb, metal=None):
    m = g._mat(f"prop_{name}", tuple(rgb))
    if CHAR.get("material") == "pbr" and metal is not None:
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Metallic"].default_value = metal
        b.inputs["Roughness"].default_value = 0.38
    else:
        shade = tuple(float(c) for c in tp.shade_from(np.array([rgb]), tp.DEFAULT_SPEC["shade"])[0])
        g.toonify(m, rgb=tuple(rgb), shade_rgb=shade, outline_mm=CHAR.get("outline_mm", 2.0),
                  outline_rgb=tuple(CHAR.get("paint", {}).get("palette", {}).get("outline", (0.2, 0.15, 0.12))))
    PROP_MATS.append(m)
    return m


def finish(o, m, name):
    o.name = f"prop_{name}"
    o.data.materials.clear()
    o.data.materials.append(m)
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bpy.ops.object.shade_smooth()
    LOG["props"].append(name)
    return o


def rod(p0, p1, r, m, name, verts=12):
    d = p1 - p0
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=d.length, vertices=verts, location=(p0 + p1) / 2)
    o = bpy.context.active_object
    o.rotation_mode = "QUATERNION"
    o.rotation_quaternion = d.to_track_quat("Z", "Y")
    return finish(o, m, name)


def ball(c, scale, m, name, rot=(0, 0, 0), seg=24, rings=16):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=c, segments=seg, ring_count=rings)
    o = bpy.context.active_object
    o.scale = scale
    o.rotation_euler = rot
    return finish(o, m, name)


def ring(c, R, r, m, name, axis="Y", scale=(1, 1, 1)):
    rot = {"Y": (math.radians(90), 0, 0), "X": (0, math.radians(90), 0), "Z": (0, 0, 0)}[axis]
    bpy.ops.mesh.primitive_torus_add(major_radius=R, minor_radius=r, location=c, rotation=rot,
                                     major_segments=40, minor_segments=10)
    o = bpy.context.active_object
    o.scale = scale
    return finish(o, m, name)


def disc(c, R, depth, m, name, axis="Z", verts=48, tilt=0.0):
    rot = {"Y": (math.radians(90), 0, 0), "X": (0, math.radians(90), 0), "Z": (math.radians(tilt), 0, 0)}[axis]
    bpy.ops.mesh.primitive_cylinder_add(radius=R, depth=depth, vertices=verts, location=c, rotation=rot)
    return finish(bpy.context.active_object, m, name)


def cone(c, r1, r2, depth, m, name, rot=(0, 0, 0), verts=32):
    bpy.ops.mesh.primitive_cone_add(radius1=r1, radius2=r2, depth=depth, vertices=verts, location=c, rotation=rot)
    return finish(bpy.context.active_object, m, name)


def cap(zcut, scale, m, name, centre_z):
    """The part of a scaled sphere above `zcut`: a helmet or a mushroom cap."""
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(0, 0, centre_z), segments=48, ring_count=24)
    o = bpy.context.active_object
    o.scale = scale
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z < zcut], context="FACES")
    bm.to_mesh(o.data)
    bm.free()
    return finish(o, m, name)


# ---------------------------------------------------------------------------------------------------------
# props, each placed from the head's own landmarks
def p_ears(p):
    a, b, c = head_axes()
    outer, inner = mat("ear", p["colour"]), mat("ear_inner", p["inner"])
    for sx in (1, -1):
        x, z = sx * a * p.get("x", 0.62), g.HZ + c * p.get("z", 0.78)
        base = Vector((x, -0.005 * g.FACE_Y, z))
        tilt = (0, sx * math.radians(p.get("tilt", 22)), 0)
        if p.get("shape") == "pointed":
            cone(base + Vector((0, 0, 0.03)), p.get("w", 0.05), 0.004, p.get("h", 0.1), outer,
                 f"ear{sx}", rot=(0, -sx * math.radians(p.get("tilt", 22)), 0))
            cone(base + Vector((0, 0.012 * g.FACE_Y, 0.025)), p.get("w", 0.05) * 0.6, 0.002, p.get("h", 0.1) * 0.75,
                 inner, f"ear_in{sx}", rot=(0, -sx * math.radians(p.get("tilt", 22)), 0))
        else:
            ball(base, (p.get("w", 0.048), 0.016, p.get("h", 0.056)), outer, f"ear{sx}", rot=tilt)
            ball(base + Vector((0, 0.009 * g.FACE_Y, -0.004)), (p.get("w", 0.048) * 0.62, 0.01, p.get("h", 0.056) * 0.62),
                 inner, f"ear_in{sx}", rot=tilt)


def p_glasses(p):
    m = mat("glasses", p["colour"], metal=0.8)
    R = max(g.EYE_AX, g.EYE_AZ) + p.get("margin", 0.010)
    out = p.get("out", 0.014)
    a, b, c = head_axes()
    centres = []
    for sx in (1, -1):
        cpt = front(sx * g.EYE_CX, g.EYE_CZ, out)
        centres.append(cpt)
        if p.get("shape") == "square":
            ring(cpt, R, p.get("thick", 0.0035), m, f"lens{sx}", scale=(1.0, 1.0, 0.78))
        else:
            ring(cpt, R, p.get("thick", 0.0035), m, f"lens{sx}")
        hinge = cpt + Vector((sx * R, 0, 0.004))
        rod(hinge, Vector((sx * a * 0.99, -0.03 * g.FACE_Y, g.EYE_CZ + 0.012)), 0.0025, m, f"temple{sx}")
    rod(centres[0] - Vector((R * 0.92, 0, -0.006)), centres[1] + Vector((R * 0.92, 0, 0.006)), 0.0028, m, "bridge")


def p_monocle(p):
    m = mat("monocle", p["colour"], metal=0.9)
    R = max(g.EYE_AX, g.EYE_AZ) + 0.010
    cpt = front(-g.EYE_CX, g.EYE_CZ, 0.014)
    ring(cpt, R, 0.0045, m, "monocle")
    rod(cpt + Vector((0, 0, -R)), cpt + Vector((-0.02, 0.01 * g.FACE_Y, -R - 0.12)), 0.0018, m, "chain")


def p_wizard_hat(p):
    a, b, c = head_axes()
    m, band = mat("hat", p["colour"]), mat("hat_band", p["band"])
    z0 = g.HZ + c * 0.80
    t = math.radians(14)                     # tipped back: the brim's front edge rises, the point leans away
    disc(Vector((0, 0.01, z0)), a * 1.22, 0.012, m, "brim", tilt=-14)
    h = 0.36
    cone(Vector((0, 0.01 + (h / 2) * math.sin(t), z0 + (h / 2) * math.cos(t))), a * 0.98, 0.006, h, m, "cone",
         rot=(-t, 0, 0))
    disc(Vector((0, 0.01, z0 + 0.022)), a * 0.99, 0.03, band, "band", tilt=-14)
    if p.get("star"):
        ball(Vector((0, (0.01 + a * 0.75) * g.FACE_Y, z0 + 0.12)), (0.022, 0.006, 0.022),
             mat("star", p["star"]), "star")


def p_hard_hat(p):
    a, b, c = head_axes()
    m = mat("hard_hat", p["colour"])
    zc = g.HZ + c * p.get("cut", 0.62)
    cap(zc, (a * 1.1, b * 1.12, c * 1.22), m, "hard_hat", g.HZ - 0.02)
    disc(Vector((0, 0.03 * g.FACE_Y, zc + 0.002)), a * 1.14, 0.008, m, "hard_hat_brim")
    rod(Vector((0, -b * 0.4 * g.FACE_Y, zc + 0.05)), Vector((0, b * 1.0 * g.FACE_Y, zc + 0.05)),
        0.012, m, "hard_hat_ridge")


def p_goggles(p):
    a, b, c = head_axes()
    m, glass, strap = mat("goggle_rim", p["colour"], metal=0.85), mat("goggle_glass", p["glass"]), \
        mat("goggle_strap", p["strap"])
    z = g.HZ + c * p.get("z", 0.58)
    for sx in (1, -1):
        cpt = front(sx * 0.052 * g.HS[0], z, p.get("out", 0.012))
        disc(cpt, 0.032, 0.022, m, f"goggle{sx}", axis="Y")
        disc(cpt + Vector((0, 0.012 * g.FACE_Y, 0)), 0.024, 0.004, glass, f"goggle_glass{sx}", axis="Y")
    ring(Vector((0, 0, z)), a * 1.01, 0.006, strap, "goggle_strap", axis="Z", scale=(1.0, b / a, 1.0))


def p_top_hat(p):
    a, b, c = head_axes()
    m, band = mat("top_hat", p["colour"], metal=0.2), mat("top_hat_band", p["band"], metal=0.9)
    z0 = g.HZ + c * 0.82
    disc(Vector((0, 0.01, z0)), a * 1.32, 0.012, m, "top_brim", tilt=-8)
    disc(Vector((0, 0.01, z0 + 0.10)), a * 0.78, 0.20, m, "top_crown", tilt=-8)
    disc(Vector((0, 0.01, z0 + 0.03)), a * 0.79, 0.03, band, "top_band", tilt=-8)
    if p.get("gear"):
        ring(Vector((a * 0.6, 0.01 + a * 0.45 * g.FACE_Y, z0 + 0.04)), 0.03, 0.009, band, "gear", axis="Y")


def p_antenna(p):
    a, b, c = head_axes()
    m, tip = mat("antenna", p["colour"], metal=0.7), mat("antenna_tip", p["tip"])
    top = Vector((0, 0, g.HZ + c - 0.004))
    rod(top, top + Vector((0.01, 0, 0.11)), 0.004, m, "antenna_rod")
    ball(top + Vector((0.01, 0, 0.12)), (0.018, 0.018, 0.018), tip, "antenna_tip")
    for sx in (1, -1):
        disc(Vector((sx * a * 0.98, 0, g.HZ + 0.01)), 0.042, 0.03, m, f"ear_disc{sx}", axis="X")


def p_beak(p):
    m = mat("beak", p["colour"])
    z = (g.EYE_CZ + g.MOUTH_CZ) / 2 + p.get("dz", 0.0)
    base = front(0.0, z, -0.006)
    cone(base + Vector((0, 0.022 * g.FACE_Y, -0.006)), 0.024, 0.002, 0.05, m, "beak",
         rot=(math.radians(105), 0, 0))            # +Z turned to the front (-Y) and a little down


def p_cap(p):
    """A mushroom cap: a wide flattened dome over the crown, spots painted by `spots`."""
    a, b, c = head_axes()
    m = mat("mushroom_cap", p["colour"])
    zc = g.HZ + c * 0.55
    cap(zc, (a * 1.6, b * 1.6, c * 1.15), m, "cap", g.HZ + c * 0.3)
    for i, (ax, az) in enumerate(p.get("spots", [])):
        ball(Vector((ax * a * 1.5, -0.06 * g.FACE_Y, g.HZ + c * 0.3 + az * c * 1.1)), (0.03, 0.03, 0.012),
             mat(f"spot{i}", p["spot"]), f"spot{i}", rot=(math.radians(60) * g.FACE_Y, 0, 0))


PROPS = {"ears": p_ears, "glasses": p_glasses, "monocle": p_monocle, "wizard_hat": p_wizard_hat,
         "hard_hat": p_hard_hat, "goggles": p_goggles, "top_hat": p_top_hat, "antenna": p_antenna,
         "beak": p_beak, "mushroom_cap": p_cap}


# ---------------------------------------------------------------------------------------------------------
# wraps around the generator
_build_body, _auto_skin, _toonify, _paint_face = g.build_body, g.auto_skin, g.toonify, tp.paint_face


def build_body(mats):
    body = _build_body(mats)
    n0 = len(body.data.vertices)
    made = []
    for spec in CHAR.get("props", []):
        before = set(bpy.data.objects)
        PROPS[spec["kind"]](spec)
        made += [o for o in bpy.data.objects if o not in before]
    if made:
        bpy.ops.object.select_all(action="DESELECT")
        for o in made:
            o.select_set(True)
        body.select_set(True)
        bpy.context.view_layer.objects.active = body
        bpy.ops.object.join()
    PROP_VERTS.extend(range(n0, len(body.data.vertices)))
    return body


def auto_skin(meshes, arm):
    _auto_skin(meshes, arm)
    body = next(m for m in meshes if m.name == g.BODY)
    if not PROP_VERTS:
        return
    for vg in body.vertex_groups:
        vg.remove(PROP_VERTS)
    bone = "chest" if BREAK else "head"
    vg = body.vertex_groups.get(bone) or body.vertex_groups.new(name=bone)
    vg.add(PROP_VERTS, 1.0, "REPLACE")
    names = {v.index: v.name for v in body.vertex_groups}
    ok = all(len(body.data.vertices[i].groups) == 1 and names[body.data.vertices[i].groups[0].group] == "head"
             and abs(body.data.vertices[i].groups[0].weight - 1.0) < 1e-6 for i in PROP_VERTS)
    LOG["prop_weight_check"] = {"ok": ok, "verts": len(PROP_VERTS)}
    print(f"  [{'PASS' if ok else 'FAIL'}] every prop vertex is weighted 1.0 to the head bone — {len(PROP_VERTS)} verts")


def toonify(m, **kw):
    if CHAR.get("material") == "pbr" and m.name == "face":
        # Metal under PBR instead: the painted albedo drives a Principled BSDF and MToon stays off.
        nt = m.node_tree
        bsdf = nt.nodes["Principled BSDF"]
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = kw["base"]
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        bsdf.inputs["Metallic"].default_value = CHAR.get("metal", 0.75)
        bsdf.inputs["Roughness"].default_value = 0.35
        m.use_backface_culling = True
        return
    if CHAR.get("material") == "pbr" and m.name in ("suit",):
        bsdf = m.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Metallic"].default_value = 0.6
        bsdf.inputs["Roughness"].default_value = 0.45
        return
    _toonify(m, **kw)


def paint_face(pos, hit, spec, fields, marks, depth):
    """The character's grid pattern (kernels, plates and rivets) goes on the skin only, under every feature."""
    img = _paint_face(pos, hit, spec, fields, marks, depth)
    grid = CHAR.get("grid")
    if not grid:
        return img
    skin = np.array(spec["palette"]["skin"])
    bare = (np.abs(img - skin).max(-1) < 1e-3) & hit
    d = depth(pos)
    lon = np.arctan2(pos[..., 0], d)
    lat = np.arctan2(pos[..., 2] - g.HZ, np.hypot(pos[..., 0], d))
    rows = lat / math.radians(grid["dlat"])
    row = np.floor(rows)
    cols = lon / math.radians(grid["dlon"]) + 0.5 * (row % 2 if grid.get("offset", True) else 0)
    u, v = cols - np.floor(cols), rows - row
    e = np.maximum(np.abs(u - 0.5), np.abs(v - 0.5)) * 2           # 0 at a cell centre, 1 at its edge
    pal = {k: np.array(c) for k, c in grid["palette"].items()}
    out = np.where((e > 1 - grid["gap"])[..., None], pal["groove"], pal["cell"])
    if "shine" in pal:
        hl = np.clip(1 - np.hypot(u - 0.38, v - 0.62) / 0.22, 0, 1)[..., None]
        out = out * (1 - 0.5 * hl) + pal["shine"] * 0.5 * hl
    if grid.get("rivet"):
        r = np.minimum(np.hypot(u - 0.08, v - 0.08), np.hypot(u - 0.92, v - 0.92))
        out = np.where((r < grid["rivet"])[..., None], pal["rivet"], out)
    return np.where(bare[..., None], out, img)


g.build_body, g.auto_skin, g.toonify, tp.paint_face = build_body, auto_skin, toonify, paint_face


# ---------------------------------------------------------------------------------------------------------
def lineup():
    """Render the exported VRM 1.0 as a VRM runtime would load it: front neutral, happy, surprised, a wink,
    and a three-quarter view."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    g.vrm_export.ensure_addon()
    bpy.ops.import_scene.vrm(filepath=str(OUT / "v1_face_rig.vrm"))
    scn = bpy.context.scene
    face = next(o for o in scn.objects if o.type == "MESH" and o.data.shape_keys
                and "jawOpen" in o.data.shape_keys.key_blocks)
    kb = face.data.shape_keys.key_blocks
    a, b, c = head_axes()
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
    (OUT / "lineup").mkdir(exist_ok=True)
    for name, (vals, yaw) in shots.items():
        for k in kb:
            k.value = 0.0
        for k, v in vals.items():
            if k in kb:
                kb[k].value = v
        r = max(0.95, ((ztop - zbot) / 2 + 0.05) / math.tan(math.atan(18 / 70)))
        cam.location = (r * math.sin(math.radians(yaw)), -r * math.cos(math.radians(yaw)), (ztop + zbot) / 2 + 0.05)
        bpy.context.view_layer.update()
        scn.render.filepath = str(OUT / "lineup" / f"{name}.png")
        bpy.ops.render.render(write_still=True)


try:
    g.main()
except SystemExit as e:
    LOG["generator_exit"] = e.code
(OUT / "build_log.json").write_text(json.dumps(LOG, indent=1))
if CHAR.get("material") == "pbr":
    mf = OUT / "v1_face_rig_manifest.json"
    m = json.loads(mf.read_text())
    m["toon"] = False
    mf.write_text(json.dumps(m, indent=2))
lineup()
print("CHARACTER_DONE", CHAR.get("name"), LOG.get("generator_exit"))
