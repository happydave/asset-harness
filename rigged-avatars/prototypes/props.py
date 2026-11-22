"""Rigid props for the stylized head (WI 2715, from WI 2712's spike): ears, noses, glasses, hats and the like,
each placed from the head's own landmarks. `build` returns the objects it made; the generator joins them into
one `props` mesh weighted to the head bone.
"""
import math

import bmesh
import bpy
from mathutils import Vector

import toon_paint as tp

np = tp.np
g = None                                # the generator module, set by build()
CTX = {}
MADE = []
NOSES = []                              # (z, frontmost depth) of each nose built, for the generator's check
NOSE_MOUTH_CLEARANCE = 0.006            # a nose's lowest point stays this far above the mouth patch


def head_axes():
    return g.HR * g.HS[0], g.HR * g.HS[1], g.HR * g.HS[2]


def front(x, z, out=0.0):
    """A point on the head's front surface at (x, z), pushed `out` metres further forward."""
    return Vector((x, (g._shell_depth(x, z) + out) * g.FACE_Y, z))


def mat(name, rgb, metal=None):
    m = g._mat(f"prop_{name}", tuple(rgb))
    if CTX["material"] == "pbr" and metal is not None:
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Metallic"].default_value = metal
        b.inputs["Roughness"].default_value = 0.38
    else:
        shade = tuple(float(c) for c in tp.shade_from(np.array([rgb]), tp.DEFAULT_SPEC["shade"])[0])
        g.toonify(m, rgb=tuple(rgb), shade_rgb=shade, outline_mm=CTX["outline_mm"], outline_rgb=CTX["outline_rgb"])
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
    MADE.append(o)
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

def p_nose(p):
    """A nose above the mouth: `human` is a soft bump in the skin colour, `button` a round or oval nub."""
    m = mat("nose", p["colour"])
    z = p.get("z", (g.EYE_CZ - g.EYE_AZ + g.MOUTH_CZ + g.MOUTH_AZ) / 2)
    if p.get("shape", "human") == "human":
        half = (p.get("w", 0.011), p.get("d", 0.012), p.get("h", 0.022))
        out = -0.004
    else:
        half = (p.get("w", 0.018), p.get("d", 0.012), p.get("h", 0.013))
        out = 0.0
    z = max(z, g.MOUTH_CZ + g.MOUTH_AZ + NOSE_MOUTH_CLEARANCE + half[2])
    o = ball(front(0.0, z, out), half, m, "nose")
    NOSES.append((z, max(v.co.y * g.FACE_Y for v in o.data.vertices)))


def p_human_ears(p):
    a, b, c = head_axes()
    m, inner = mat("ear", p["colour"]), mat("ear_inner", p.get("inner", p["colour"]))
    z = g.EYE_CZ + p.get("dz", -0.012)
    for sx in (1, -1):
        base = Vector((sx * a * 1.0, 0.012 * -g.FACE_Y, z))
        ball(base, (0.013, 0.027, 0.042), m, f"hear{sx}", rot=(0, 0, sx * math.radians(-24)))
        ball(base + Vector((sx * 0.008, 0.004 * g.FACE_Y, 0)), (0.006, 0.017, 0.028), inner, f"hear_in{sx}",
             rot=(0, 0, sx * math.radians(-24)))


def p_straw_hat(p):
    a, b, c = head_axes()
    m, band = mat("straw", p["colour"]), mat("straw_band", p["band"])
    z0 = g.HZ + c * p.get("z", 0.70)
    disc(Vector((0, 0.01, z0)), a * p.get("brim", 1.75), 0.010, m, "straw_brim", tilt=-6)
    disc(Vector((0, 0.01, z0 + 0.045)), a * 0.82, 0.09, m, "straw_crown", tilt=-6)
    disc(Vector((0, 0.01, z0 + 0.018)), a * 0.83, 0.026, band, "straw_band", tilt=-6)


PROPS = {"ears": p_ears, "nose": p_nose, "human_ears": p_human_ears, "straw_hat": p_straw_hat,
         "glasses": p_glasses, "monocle": p_monocle, "wizard_hat": p_wizard_hat,
         "hard_hat": p_hard_hat, "goggles": p_goggles, "top_hat": p_top_hat, "antenna": p_antenna,
         "beak": p_beak, "mushroom_cap": p_cap}


def build(generator, specs, material="toon", outline_mm=2.0, outline_rgb=(0.2, 0.15, 0.12)):
    global g
    g = generator
    CTX.update(material=material, outline_mm=outline_mm, outline_rgb=tuple(outline_rgb))
    MADE.clear()
    NOSES.clear()
    for spec in specs:
        if spec.get("kind") not in PROPS:
            raise SystemExit(f"character: unknown prop kind {spec.get('kind')!r}; known {sorted(PROPS)}")
        PROPS[spec["kind"]](spec)
    return list(MADE)
