#!/usr/bin/env python3
"""WI 1362: the stylized head archetype's **v1 face rig** — WI 923 VTuber ladder step 6.

    ~/blender-4.2/blender --background --python blender_v1_face_rig.py -- --out DIR [--previews]

What this adds over WI 936's first cut, and why:

* **Real loop topology.** 936 authored morphs on a smooth UV sphere and recorded the ceiling in its own
  reflection: "a smooth sphere has no eyelid loops, so 'close the lid' is a crude vert push that overlaps
  the brow." WI 938 then produced the converse on dense topology. Here each eye and the mouth is an
  *aperture* surrounded by concentric loops laid down with repeated `inset_region`, so a blink is a lid
  folding shut over an eyeball rather than a dent in a shell. Topology is the ladder's one irreversible
  decision (re-topologizing invalidates every shape key), so it is taken here and frozen before the first
  `shape_key_add`.
* **Bone-driven gaze.** Two eye bones + `look_at.type = 'bone'`, which makes the eight `eyeLook*` ARKit
  clips legitimate free stubs rather than unauthored gaps.
* **The full contract.** 16 authored morphs -> the 13 morph-composed VRM presets, all 52 ARKit clips
  declared (36 as sanctioned empty Perfect-Sync stubs), expression override modes set so stacked
  expressions suppress instead of summing.

The 52 names, the preset table and the stub reasons live in `arkit52.py`, which owns them; this generator
imports them. Exports VRM 1.0 (master) + VRM 0.x (derived, for VSeeFace) + a game-lane `.glb` through the
shared `vrm_export.py`, extended not forked.

`--negative-control VALUE` builds with one defect so the row that guards it is seen to fail. Each value, what it
breaks, and the row it must fail (the generator's own rows unless the gate is named):

* `old-facing` -- builds the head facing +Y (FACE_Y = +1), the WI 1362 defect. Fails "the avatar faces +Z
  (VRM 1.0)".
* `tangled` -- skips `_untangle`, so the aperture rims keep their flipped faces. Fails "no face around an
  aperture points into the head".
* `uv-folded` -- skips the UV fold relax in `set_face_uv`. Fails "UV folds: no texel is shared by surface
  points over 0.5 mm apart" only on a head with a front fold over 0.5 mm, the threshold that also seeds the
  relax. Which heads have one is measured, not readable here: WI 2731 ran it on the fox
  (`characters/chars/fox_ember.json`), which also fails position registration; the mushroom is the other head
  the relax moves. A head with no such fold, the default among them, is refused.
* `pole-folded` -- gives the crown and chin poles the projection's one longitude instead of each face's own. Fails
  the same UV folds row, behind the front, on every head.
* `prop-on-chest` -- skins the props to `chest` instead of `head`. Fails "every prop vertex is weighted 1.0 to
  the head bone"; a head whose props build no mesh (the default head has none) is refused.
* `center-head` -- sets each hair chain's centre to `head`. Fails "every chain measures its inertia against the
  contract's centre bone".
* `no-center` -- sets each hair chain's centre to none. Fails the same row.
* `no-collider` -- gives each hair chain no collider group. Fails "every chain collides with the contract's
  collider group".
* `collider-blender-frame` -- writes the head collider's centre in Blender's frame, un-converted, so it lands
  at head + (dx, -dz, dy). No generator row reads the centre, so the generator passes; it must fail the gate's
  "the head collider contains both eye bones (its offset is in the right frame)" (`vrm_gate/vrm_gate.py`).
* `flat-morph` -- authors `mouthPucker` with zero displacement. Fails "authored morph mouthPucker reaches its
  nominal amplitude".
* `nonzero-stub` -- adds a `cheekPuff` shape key that moves the back of the head 10 mm and binds it, a declared
  stub that is not flat. Fails "authored shape keys are exactly the contract's authored set", "glb re-imports
  with every authored morph", "the authored clips are bound 1:1" and "the remaining clips are declared empty
  stubs".
* `compound-falloff` -- reports `browOuterUpLeft` at 35 % of its measured amplitude; the geometry is unchanged,
  so it tests the row, not the morph. Fails "authored morph browOuterUpLeft reaches its nominal amplitude"
  whenever the measured amplitude is under 1.7 times nominal (0.35 x amplitude against the 60 % floor).
* `stray-object` -- adds a cube after topology is frozen and turns the exporter's purge of non-avatar objects
  off, so the detector rather than the purge is tested. Fails "VRM 1.0 carries only the avatar" and "VRM 0.x
  carries only the avatar".
* `blender-frame-offset` -- writes the look-at offset in Blender's frame instead of glTF's. Fails "the gaze
  origin matches the eye bones".

A value not listed here, a misspelling included, is refused before the build. So is a control whose precondition
the character does not meet: a hair value on a character built with `"hair": "none"`, `prop-on-chest` without a
prop mesh, and `uv-folded` without a front fold to relax.

Licence: clean. Blender primitives + hand-authored morphs, ours; the GPL/MIT toolchain binds the tool and
imposes nothing on exported assets. Describe the result as "ARKit-compatible" / "Perfect Sync".
"""
import bpy
import bmesh
import hashlib
import itertools
import json
import math
import sys
from pathlib import Path

from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _arg(flag, default=None):
    return argv[argv.index(flag) + 1] if flag in argv else default


OUT = Path(_arg("--out", "/tmp/v1_face_rig"))
PREVIEWS = "--previews" in argv
PAINT = _arg("--paint")         # a JSON paint spec laid over toon_paint.DEFAULT_SPEC
CHAR = json.loads(Path(_arg("--char")).read_text()) if _arg("--char") else {}
CHAR_KEYS = {"name", "about", "params", "paint", "props", "hair", "material", "metal", "outline_mm"}
# Negative controls (plan section G): deliberately break one thing so the checks are seen to fail.
NEGATIVE = _arg("--negative-control")
NEGATIVE_CONTROLS = ("old-facing", "tangled", "uv-folded", "pole-folded", "prop-on-chest", "center-head", "no-center",
                     "no-collider", "collider-blender-frame", "flat-morph", "nonzero-stub", "compound-falloff",
                     "stray-object", "blender-frame-offset")
HAIR_CONTROLS = ("center-head", "no-center", "no-collider", "collider-blender-frame")


def negative_control_refusal(value, hair=None, prop_mesh=None, front_folds=None):
    """Why `value` cannot run as a negative control, or None. A fact left None is not known yet and refuses nothing:
    `hair` whether the character has hair, `prop_mesh` whether its props made a mesh, `front_folds` how many front
    UV folds would seed the relax. A control whose precondition fails would build the normal avatar and pass."""
    if value is None:
        return None
    if value not in NEGATIVE_CONTROLS:
        return f"{value!r} is not a control; use one of {', '.join(NEGATIVE_CONTROLS)}"
    if value in HAIR_CONTROLS and hair is False:
        return f"{value} needs hair, and this character is built with \"hair\": \"none\""
    if value == "prop-on-chest" and prop_mesh is False:
        return f"{value} needs a prop mesh, and this character's props build none"
    if value == "uv-folded" and front_folds == 0:
        return f"{value} needs a front UV fold the relax would move, and this head has none"
    return None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blender_corn import corn_bone_defs, build_armature          # noqa: E402
import arkit52                                                    # noqa: E402
import vrm_export                                                 # noqa: E402
import toon_paint                                                 # noqa: E402
import props as prop_kit                                           # noqa: E402

HEAD, BODY = "face", "torso"
EYE_L, EYE_R = "eyeball.L", "eyeball.R"
HAIR = "hair"

# ---- head frame (armature/world space) --------------------------------------
# WI 1372. FACE_Y is the ONLY statement of which way the character points, and everything
# front-related is expressed through _depth() below rather than through a bare sign.
#
# It is -1 because Blender's standard character convention is facing -Y (which is what makes the
# 19-bone rig's `.L` bones at +X the character's LEFT), and because Blender -Y exports to glTF +Z,
# which is what VRM 1.0 requires. WI 936 built its face at +Y and WI 1362 inherited that, so the
# shipped avatar faced -Z and the rig and the face disagreed about which way the character pointed.
#
# NOT fixed by rotating the finished model: a 180 deg turn about the up axis would also swap left and
# right, and a mirror would invert handedness. The head is BUILT facing -Y.
# `--negative-control old-facing` rebuilds the WI 1362 defect, so the facing check is seen to fail
# rather than merely seen to pass on a build that was never wrong.
FACE_Y = 1.0 if NEGATIVE == "old-facing" else -1.0

HZ = 1.15                       # head centre z
HR = 0.16                       # head sphere radius before scaling
HS = (1.0, 0.98, 1.14)          # head scale -> ellipsoid semi-axes (0.160, 0.1568, 0.1824)

EYE_CX, EYE_CZ = 0.068, 1.185   # eye centres
EYE_AX, EYE_AZ = 0.044, 0.038   # eye PATCH half-extents (the lid zone's outer edge)
# A flattened, recessed dome rather than a full sphere. A sphere wide enough to fill the aperture
# breaches the head shell just outside the aperture's outer corner — which rendered as a black crescent
# beside each eye — because the shell curves away faster than the ball does.
EYE_BALL_R = None               # None: derived from the eye hole (resolve_params); a number overrides
EYE_BALL_SY = 0.78              # flattened, so it does not breach the shell beside the eye
IRIS_FRACTION = 0.35            # front fraction of the ball that is iris

BROW_CZ = None                   # None: a fixed gap above the eye patch's top edge; a number overrides
BROW_AX, BROW_AZ = 0.052, 0.027  # brow arc half-extents (the deform zone)

MOUTH_CZ = 1.062
MOUTH_AX, MOUTH_AZ = 0.052, 0.030

INSETS = 3                       # concentric loops laid around each aperture
EYE_INSET_T = None               # None: a fraction of the patch's smaller half-extent; a number overrides
MOUTH_INSET_T = None
CAVITY_VERTS = set()            # the mouth pocket's vertex indices, set by build_head

# The head the other constants were tuned on. A feature's dependent constants scale by its extent against
# this table; every ratio is exactly 1.0 here, so the default head is built from the tuned numbers.
DEFAULT = {"EYE_CX": 0.068, "EYE_CZ": 1.185, "EYE_AX": 0.044, "EYE_AZ": 0.038,
           "BROW_AX": 0.052, "BROW_AZ": 0.027, "BROW_CZ": 1.247, "MOUTH_AX": 0.052, "MOUTH_AZ": 0.030,
           "INSET_T": 0.008, "EYE_BALL_R": 0.032, "EYE_BALL_D": 0.107, "HS": (1.0, 0.98, 1.14)}


class Resolved:
    """The derived parameters of one build, recomputed by every `build_head` call so a driver that
    changes the constants between builds never reads the previous build's values."""
    eye_inset = mouth_inset = brow_cz = lid_close_z = None
    ball_r = ball_d = None
    uv_relax = (0, 0)           # (vertices, passes) set_face_uv's relax moved
    f = {}


RES = Resolved()


# ---- head shape --------------------------------------------------------------------------------------------
# The head is |q| = S(u) in normalised coordinates q = (x/a, y/b, (z - HZ)/c), u = q/|q|: the HS ellipsoid when
# every term below is 0 (S = 1 exactly), shaped otherwise. All are fractions of the head's radius.
HEAD_JAW = 0.0          # width of the lower sides: + square and wide, - narrow
HEAD_CHIN = 0.0         # the lower front: + drawn out to a point, - rounded off
HEAD_CHEEK = 0.0        # width at cheek height
HEAD_FOREHEAD = 0.0     # height of the upper front
HEAD_MUZZLE = 0.0       # a forward bump centred on the lower front
HEAD_MUZZLE_W = 0.45    # the muzzle's angular half-width, radians
HEAD_EYE_BUMP = 0.0     # bumps above each eye (eyes on top)


def _shaped():
    return any((HEAD_JAW, HEAD_CHIN, HEAD_CHEEK, HEAD_FOREHEAD, HEAD_MUZZLE, HEAD_EYE_BUMP))


def _bump(u, d, width):
    return math.exp(-(math.acos(max(-1.0, min(1.0, u.dot(d)))) / width) ** 2)


def _toward(x, z):
    """The unit direction, in normalised coordinates, of the front surface point at (x, z) on the ellipsoid."""
    a, c = HR * HS[0], HR * HS[2]
    qx, qz = x / a, (z - HZ) / c
    return Vector((qx, FACE_Y * math.sqrt(max(0.0, 1.0 - qx * qx - qz * qz)), qz)).normalized()


def _shape(u):
    """S(u): the head's radius along unit direction u, in normalised coordinates."""
    side, fwd, up = u.x, u.y * FACE_Y, u.z
    below, above = max(0.0, -up), max(0.0, up)
    s = 1.0 + HEAD_JAW * 2.0 * below * side * side
    s += HEAD_CHIN * _bump(u, Vector((0.0, 0.55 * FACE_Y, -0.83)).normalized(), 0.40)
    s += HEAD_CHEEK * math.exp(-((up + 0.15) / 0.30) ** 2) * side * side
    s += HEAD_FOREHEAD * above * above * max(0.0, fwd + 0.3)
    s += HEAD_MUZZLE * _bump(u, _toward(0.0, MOUTH_CZ + MOUTH_AZ), HEAD_MUZZLE_W)
    for sx in (1, -1):
        s += HEAD_EYE_BUMP * _bump(u, _toward(sx * EYE_CX, EYE_CZ + EYE_AZ * 0.5), 0.32)
    return s


def _norm(co):
    a, b, c = HR * HS[0], HR * HS[1], HR * HS[2]
    return Vector((co[0] / a, co[1] / b, (co[2] - HZ) / c))


def _surface_gap(co):
    """|q| - S(u): negative inside the head, positive outside."""
    q = _norm(co)
    return q.length - _shape(q.normalized()) if q.length > 1e-12 else -1.0


def _check_shape():
    """A shape that folds the head back on itself stops the build."""
    worst = min(_shape(Vector((math.sin(t) * math.cos(f), math.sin(t) * math.sin(f), math.cos(t))))
                for t in (math.pi * (i + 0.5) / 40 for i in range(40)) for f in (math.tau * j / 50 for j in range(50)))
    if worst <= 0.3:
        raise SystemExit(f"head shape folds (S down to {worst:.2f}): jaw {HEAD_JAW}, chin {HEAD_CHIN}, cheek "
                         f"{HEAD_CHEEK}, forehead {HEAD_FOREHEAD}, muzzle {HEAD_MUZZLE}, eye bump {HEAD_EYE_BUMP}")


def _shell_depth(x, z, reference=False):
    """Depth of the head's front surface at (x, z), before any aperture is cut. `reference` asks for the
    unshaped ellipsoid, which the eyeball's gap rule measures from."""
    ax, ay, az = HR * HS[0], HR * HS[1], HR * HS[2]
    if reference or not _shaped():
        u = 1.0 - (x / ax) ** 2 - ((z - HZ) / az) ** 2
        return ay * math.sqrt(max(0.0, u))
    lo, hi = 0.0, ay * 3.0
    if _surface_gap((x, 0.0, z)) >= 0.0:
        return 0.0
    for _ in range(50):
        mid = (lo + hi) / 2
        if _surface_gap((x, mid * FACE_Y, z)) < 0.0:
            lo = mid
        else:
            hi = mid
    return lo


def _hole_corner(ax, az, inset):
    """Nominal corner distance of an aperture: its patch half-extents less the inset loops."""
    return math.hypot(ax - INSETS * inset, az - INSETS * inset)


def resolve_params():
    """Everything that follows a feature's extents, derived from the current constants. The eyeball's
    depth also depends on the built shell and is finished by `_fit_eyeball`."""
    d = DEFAULT
    RES.f = {"eye_v": EYE_AZ / d["EYE_AZ"], "eye_h": EYE_AX / d["EYE_AX"],
             "brow_v": BROW_AZ / d["BROW_AZ"], "brow_h": BROW_AX / d["BROW_AX"],
             "mouth_v": MOUTH_AZ / d["MOUTH_AZ"], "mouth_h": MOUTH_AX / d["MOUTH_AX"]}
    eye_min, mouth_min = min(d["EYE_AX"], d["EYE_AZ"]), min(d["MOUTH_AX"], d["MOUTH_AZ"])
    RES.eye_inset = EYE_INSET_T if EYE_INSET_T is not None else \
        d["INSET_T"] * (min(EYE_AX, EYE_AZ) / eye_min)
    RES.mouth_inset = MOUTH_INSET_T if MOUTH_INSET_T is not None else \
        d["INSET_T"] * (min(MOUTH_AX, MOUTH_AZ) / mouth_min)
    RES.brow_cz = BROW_CZ if BROW_CZ is not None else \
        d["BROW_CZ"] + ((EYE_CZ + EYE_AZ) - (d["EYE_CZ"] + d["EYE_AZ"]))
    RES.lid_close_z = EYE_CZ - LID_CLOSE_DZ * RES.f["eye_v"]
    RES.ball_r = EYE_BALL_R if EYE_BALL_R is not None else \
        d["EYE_BALL_R"] * (_hole_corner(EYE_AX, EYE_AZ, RES.eye_inset) /
                           _hole_corner(d["EYE_AX"], d["EYE_AZ"], d["INSET_T"]))
    RES.ball_d = None
    # The hair roots and the head collider follow the head's x and z extents.
    global HAIR_SIDE_X, HAIR_TOP_Z, HEAD_COLLIDER_R
    HAIR_SIDE_X = 0.178 + (HR * HS[0] - HR * d["HS"][0])
    HEAD_COLLIDER_R = 0.160 + (HR * HS[0] - HR * d["HS"][0])
    HAIR_TOP_Z = HZ + HR * HS[2] - 0.004


AUTHORED = list(arkit52.STYLIZED_V1_AUTHORED)

# ---- hair (WI 1366) ----------------------------------------------------------
# Placeholder shapes: what hair LOOKS like is the toon lane's job. What matters here is where the chains
# sit. The side tails hang outside the head's x semi-axis (0.160) at ear height, so a sideways head tilt
# drives one into the head, which is the case the collider exists for.
HAIR_SEG = 0.08                                   # bone length
HAIR_SIDE_X, HAIR_SIDE_Z = 0.178, 1.19            # side tail root; back of the ear, so it clears the face
HAIR_SIDE_DEPTH = -0.03                           # behind the head's mid-plane (negative depth = away from the face)
HAIR_TOP_Z = HZ + HR * HS[2] - 0.004              # just inside the crown, so the lock has no visible gap
HAIR_R0, HAIR_R1 = 0.030, 0.010                   # tube radius, root -> tip
HAIR_HIT_RADIUS = 0.02
HEAD_COLLIDER_R = 0.160                           # the head ellipsoid's x semi-axis
SPRING_CENTER = "hips"


HAIR_END = 0.03                                   # length of the end-marker bone


def hair_chains():
    """{chain name: [(bone, head, tail), ...]} root first, in armature space.

    The LAST bone of each chain is an end marker and carries no mesh. A VRM 1.0 runtime swings joint k
    toward joint k+1, so the last joint listed is only ever a target: without a marker the final hair
    segment would never bend at its own joint (three-vrm builds n-1 spring joints from n)."""
    y = HAIR_SIDE_DEPTH * FACE_Y
    chains = {}
    for suffix, sx in (("L", 1), ("R", -1)):
        zs = [HAIR_SIDE_Z - HAIR_SEG * i for i in range(4)] + [HAIR_SIDE_Z - HAIR_SEG * 3 - HAIR_END]
        chains[f"hair.{suffix}"] = [(f"hair.{suffix}.{i}", (sx * HAIR_SIDE_X, y, zs[i]), (sx * HAIR_SIDE_X, y, zs[i + 1]))
                                    for i in range(4)]
    pts = [(0.0, y * i, HAIR_TOP_Z + 0.06 * i) for i in range(3)]
    pts.append((0.0, y * 2, HAIR_TOP_Z + 0.12 + HAIR_END))
    chains["hair.top"] = [(f"hair.top.{i}", pts[i], pts[i + 1]) for i in range(3)]
    return chains


# ---------------------------------------------------------------------------
# materials
# ---------------------------------------------------------------------------
def _mat(name, rgb, rough=0.6, cull=True):
    """`cull` matters here: the head shell is a zero-thickness surface with holes cut in it, so without
    backface culling the camera sees the INSIDE of the shell through each aperture and renders it as a
    black jagged wedge beside the eye. Culling is also what a toon shader does, and it survives export
    as glTF `doubleSided: false`."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = cull
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1.0)
    b.inputs["Roughness"].default_value = rough
    return m


# ---------------------------------------------------------------------------
# aperture construction — this is what makes the loops real
# ---------------------------------------------------------------------------
def _depth(co):
    """How far a point is toward the FRONT of the face, in metres. Positive is frontward whichever way
    FACE_Y points, so every front-test reads the same and none of them carries a bare sign."""
    return co[1] * FACE_Y


def _ellipse_e(co, cx, cz, ax, az):
    """Normalised elliptical radius about a feature centre: 0 at the centre, 1 at the patch edge."""
    return math.hypot((co[0] - cx) / ax, (co[2] - cz) / az)


def _carve_aperture(bm, cx, cz, ax, az, thickness, insets=INSETS):
    """Lay `insets` concentric loops around an elliptical face patch, then delete the patch interior.

    `inset_region` inserts a rim of faces between a region's border and its shrunk interior, so applying
    it repeatedly is literally how you lay eyelid loops parametrically. Deleting what is left opens the
    aperture; the loops stay behind as the lid.

    Returns (boundary_edges, (hx, hz)) where (hx, hz) are the aperture's MEASURED half-extents. They
    are measured rather than derived because an inset shrinks a curved staircase-bordered patch by an
    amount flat arithmetic only approximates — and the morph falloff has to be exactly 1.0 at the rim,
    or the lid stops short of closing (which is precisely how the first run failed: 11 mm still open).
    """
    def patch(step):
        """Re-select by geometry each pass rather than tracking what the op returned. `inset_region`'s
        `faces` output is the ring, not the interior, and filtering the tracked list against it walked
        the boundary in by one inset's worth total instead of `insets` — re-selecting against a
        shrinking ellipse is independent of that ambiguity and says plainly where the rim will land."""
        sax, saz = ax - step * thickness, az - step * thickness
        if sax <= 0.0 or saz <= 0.0:
            raise SystemExit(f"aperture at ({cx}, {cz}): {insets} insets of {thickness} overrun a "
                             f"{ax} x {az} patch")
        return [f for f in bm.faces
                if _depth(f.calc_center_median()) > 0.03
                and _ellipse_e(f.calc_center_median(), cx, cz, sax, saz) <= 1.0]

    for step in range(insets):
        faces = patch(step)
        if not faces:
            raise SystemExit(f"aperture at ({cx}, {cz}) selected no faces on inset {step}")
        # use_even_offset=False deliberately. The ellipse patch has a staircase border, and even-offset
        # mitring at those acute corners spikes vertices off the mesh entirely — measured: one vert
        # thrown to x = -1.65 on a 0.16 m head, which silently poisoned the rim measurement below.
        bmesh.ops.inset_region(bm, faces=faces, use_even_offset=False,
                               use_boundary=True, thickness=thickness, depth=0.0)
    faces = patch(insets)
    if not faces:
        raise SystemExit(f"aperture at ({cx}, {cz}) closed up before it could be opened")
    bmesh.ops.delete(bm, geom=faces, context='FACES')
    bm.edges.ensure_lookup_table()
    edges = [e for e in bm.edges if len(e.link_faces) == 1
             and all(_ellipse_e(v.co, cx, cz, ax, az) <= 1.0 and _depth(v.co) > 0.03 for v in e.verts)]
    rim = {v for e in edges for v in e.verts}
    hx = max(abs(v.co.x - cx) for v in rim)
    hz = max(abs(v.co.z - cz) for v in rim)
    return edges, (hx, hz)


# (fraction of the rim's offset from the mouth centre kept, depth behind the rim) for each ring of the pocket
POCKET_RINGS = ((0.85, 0.006), (0.60, 0.013), (0.30, 0.018))
POCKET_DEPTH = 0.020
POCKET_MAX = 0.025          # the check's own ceiling: the cone this replaced reached 75 mm into the head


def _cavity(bm, edges, cx, cz):
    """Close an aperture with a shallow rounded pocket behind the lips, so an open mouth shows a dark interior
    instead of the inside of the head shell: rings stepping in and back from the rim, merged to a centre.
    Returns the pocket's vertices, tagged in the `cavity` layer."""
    tag = bm.verts.layers.int.get("cavity") or bm.verts.layers.int.new("cavity")
    rim = {v for e in edges for v in e.verts}
    centre = Vector((cx, sum(v.co.y for v in rim) / len(rim), cz))
    rim_co = {v: v.co.copy() for v in rim}
    ring_edges, made = edges, []
    for keep, back in POCKET_RINGS:
        res = bmesh.ops.extrude_edge_only(bm, edges=ring_edges)
        verts = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
        for v in verts:
            src = min(rim_co, key=lambda r: (rim_co[r] - v.co).length)       # the nearest rim vertex, not always its own
            off = rim_co[src] - centre
            v.co = Vector((cx + off.x * keep, rim_co[src].y - back * FACE_Y, cz + off.z * keep))
            v[tag] = 1
        made += verts
        ring_edges = [g for g in res["geom"] if isinstance(g, bmesh.types.BMEdge)
                      and all(w in verts for w in g.verts)]
    res = bmesh.ops.extrude_edge_only(bm, edges=ring_edges)
    last = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
    bmesh.ops.pointmerge(bm, verts=last, merge_co=(cx, centre.y - POCKET_DEPTH * FACE_Y, cz))
    for v in bm.verts:
        if v.is_valid and (v.co - Vector((cx, centre.y - POCKET_DEPTH * FACE_Y, cz))).length < 1e-9:
            v[tag] = 1
    _settle_pocket(bm, tag)
    return [v for v in made if v.is_valid]


def _settle_pocket(bm, tag):
    """Sort the pocket's faces by their vertices' indices: `extrude_edge_only` shuffles them on every run, and
    `auto_skin`'s weights depend on the order of the faces. They keep to the places they already hold, because the painter
    keeps the last triangle on a shared texel: sorting the painted faces too changes some heads' textures.

    This settles which result the weighting takes; it does not cure the folded ring behind it. `_cavity` moves a ring's
    vertex to the nearest rim point, not the one it grew from, so the inner rings fold over themselves. On some heads the
    normals round the pocket's centre then cancel, and rounding decides its weights. `frog_bard`'s settled weights are a
    result that 120 builds without this order did not give."""
    bm.verts.index_update()
    faces = list(bm.faces)
    places = [i for i, f in enumerate(faces) if any(v[tag] for v in f.verts)]
    for i, f in zip(places, sorted((faces[i] for i in places), key=lambda f: sorted(v.index for v in f.verts))):
        faces[i] = f
    place = {f: i for i, f in enumerate(faces)}
    bm.faces.sort(key=place.__getitem__)


def _ball_breaches(depth_v, rho2, d):
    """True when a shell vertex at `depth_v`, `rho2` from the eye axis, sits behind the surface of a
    ball centred at depth `d` and in front of its equator — the predicate `check_geometry` reports."""
    if depth_v < d or rho2 >= RES.ball_r ** 2:
        return False
    return depth_v < d + EYE_BALL_SY * math.sqrt(RES.ball_r ** 2 - rho2)


def _fit_eyeball(me):
    """Eyeball depth: the default's gap behind the shell at the eye centre, pushed back until no
    vertex of the built shell breaches the ball. Both eyes are mirror images, so the left one decides."""
    d = DEFAULT
    want = d["EYE_BALL_D"] + (_shell_depth(EYE_CX, EYE_CZ) - _shell_depth(d["EYE_CX"], d["EYE_CZ"], reference=True)) \
        - EYE_BALL_SY * (RES.ball_r - d["EYE_BALL_R"])
    shell = [(_depth(v.co), (v.co.x - EYE_CX) ** 2 + (v.co.z - EYE_CZ) ** 2) for v in me.vertices]
    depth = want
    for _ in range(len(shell)):
        hit = next(((dv, r2) for dv, r2 in shell if _ball_breaches(dv, r2, depth)), None)
        if hit is None:
            break
        depth = hit[0] - EYE_BALL_SY * math.sqrt(RES.ball_r ** 2 - hit[1]) - 1e-6
    if depth <= 0.0:
        raise SystemExit(f"eyeball r={RES.ball_r:.4f} at ({EYE_CX}, {EYE_CZ}) cannot sit behind the shell "
                         f"in front of the head's centre plane (deepest tried {depth:.4f})")
    RES.ball_d = depth
    print(f"  eyeball fitted: r {RES.ball_r * 1000:.1f} mm, depth {depth * 1000:.1f} mm "
          f"(gap rule asked {want * 1000:.1f} mm)")


def _clear_brow(bm):
    """A derived brow sits a fixed gap above the eye patch, which lets its band overlap the patch's top
    edge by a few millimetres; lift it until the band clears the highest lid vertex a blink moves."""
    moving = [v.co.z for v in bm.verts if _lid(v.co, 1)[0] and _lid(v.co, 1)[1] > 0.0]
    need = max(moving) + 1e-6 + BROW_AZ if moving else RES.brow_cz
    if need > RES.brow_cz:
        print(f"  brow lifted {(need - RES.brow_cz) * 1000:.1f} mm to clear the lid zone")
        RES.brow_cz = need


def _aperture_zones():
    return [(sx * EYE_CX, EYE_CZ, EYE_AX, EYE_AZ) for sx in (1, -1)] + [(0.0, MOUTH_CZ, MOUTH_AX, MOUTH_AZ)]


def _outward(co):
    """The head surface's outward normal at the point nearest `co` in direction."""
    a, b, c = HR * HS[0], HR * HS[1], HR * HS[2]
    if not _shaped():
        return Vector((co[0] / a ** 2, co[1] / b ** 2, (co[2] - HZ) / c ** 2)).normalized()
    h = 1e-4
    return Vector([(_surface_gap([co[k] + h * (k == i) for k in range(3)])
                    - _surface_gap([co[k] - h * (k == i) for k in range(3)])) for i in range(3)]).normalized()


UNTANGLE_ITERATIONS, UNTANGLE_ZONE, MOUTH_RIM_ITERATIONS, UNTANGLE_LOCAL_PASSES = 20, 1.05, 0, 60


def _onto_head(q):
    a, b, c = HR * HS[0], HR * HS[1], HR * HS[2]
    n = Vector((q.x / a, q.y / b, (q.z - HZ) / c))
    r = n.length / (_shape(n.normalized()) if _shaped() else 1.0)
    return Vector((q.x / r, q.y / r, HZ + (q.z - HZ) / r))


def _untangle(bm):
    """Smooth the loops around each aperture back onto the ellipsoid. `inset_region` folds the patch's
    staircase border into faces that point into the head, and back-face culling shows the shell's inside
    through each one as a dark fleck. The eye rims stay put (the blink closes onto them); the mouth rim
    slides along itself, where a staircase notch otherwise pins a fold at each corner."""
    global MOUTH_HOLE, EYE_HOLE
    zones = _aperture_zones()
    movable = [v for v in bm.verts if _depth(v.co) > 0.03 and not v.is_boundary
               and any(_ellipse_e(v.co, *z) < UNTANGLE_ZONE for z in zones)]
    rim = [v for v in bm.verts if v.is_boundary and _depth(v.co) > 0.03 and _ellipse_e(v.co, *zones[2]) <= 1.0]
    on_rim = set(rim)
    eye_rims = [[v for v in bm.verts if v.is_boundary and _depth(v.co) > 0.03 and _ellipse_e(v.co, *z) <= 1.0]
                for z in zones[:2]]
    any_rim = on_rim.union(*map(set, eye_rims))
    for _ in range(MOUTH_RIM_ITERATIONS):
        for v in rim:
            nbrs = [e.other_vert(v).co for e in v.link_edges if e.is_boundary and e.other_vert(v) in on_rim]
            if len(nbrs) == 2:
                v.co = _onto_head((v.co + (nbrs[0] + nbrs[1]) / 2) / 2)
    for _ in range(UNTANGLE_ITERATIONS):
        mean = {v: sum((e.other_vert(v).co for e in v.link_edges), Vector()) / len(v.link_edges) for v in movable}
        for v, m in mean.items():
            v.co = _onto_head((v.co + m) / 2)
    # What the global pass leaves (wide mouths, moved eyes): relax only the vertices of faces still folded.
    near = [f for f in bm.faces if _depth(f.calc_center_median()) > 0.03
            and any(_ellipse_e(f.calc_center_median(), *z) <= 1.2 for z in zones)]
    for k in range(UNTANGLE_LOCAL_PASSES):
        folded = {v for f in near if _folded([w.co for w in f.verts]) for v in f.verts}
        if not folded:
            break
        if k >= UNTANGLE_LOCAL_PASSES // 2:
            # still folded halfway through (a slit-like mouth): relax the neighbours too, since a fold whose
            # own corners are relaxed against folded neighbours can oscillate
            folded |= {e.other_vert(v) for v in list(folded) for e in v.link_edges
                       if not e.other_vert(v).is_boundary or e.other_vert(v) in any_rim}
        for v in sorted(folded, key=lambda w: w.index):         # in place, so the order is part of the result
            if v in any_rim:
                nbrs = [e.other_vert(v).co for e in v.link_edges if e.is_boundary and e.other_vert(v) in any_rim]
                if len(nbrs) != 2:
                    continue
                m = (nbrs[0] + nbrs[1]) / 2
            elif v.is_boundary:
                continue
            else:
                m = sum((e.other_vert(v).co for e in v.link_edges), Vector()) / len(v.link_edges)
            v.co = _onto_head(m)
    MOUTH_HOLE = (max(abs(v.co.x) for v in rim), max(abs(v.co.z - MOUTH_CZ) for v in rim))
    EYE_HOLE = tuple(sum(max(abs(c - o) for c in cs) for cs, o in pair) / 2 for pair in
                     ([([v.co.x for v in r], sx * EYE_CX) for r, sx in zip(eye_rims, (1, -1))],
                      [([v.co.z for v in r], EYE_CZ) for r in eye_rims]))


def _folded(cos):
    """True when a face's winding (Newell) normal points into the head at its centre."""
    n = Vector()
    for k in range(len(cos)):
        n += cos[k].cross(cos[(k + 1) % len(cos)])
    ctr = sum(cos, Vector()) / len(cos)
    return n.length > 1e-12 and n.normalized().dot(_outward(ctr)) < 0.0


def _flipped(me):
    """Faces in the front aperture zones whose winding normal points into the head, by zone."""
    out = {"eye": 0, "mouth": 0}
    zones = _aperture_zones()
    for poly in me.polygons:
        if poly.material_index != 0:              # the mouth's cavity cone faces inward by design
            continue
        vs = [me.vertices[i].co for i in poly.vertices]
        ctr = sum(vs, Vector()) / len(vs)
        if _depth(ctr) <= 0.03 or not any(_ellipse_e(ctr, *z) <= 1.2 for z in zones):
            continue
        if _folded(vs):
            out["mouth" if _ellipse_e(ctr, *zones[2]) <= 1.2 else "eye"] += 1
    return out


def _settle_sphere(me, rings):
    """Put a raw UV sphere's elements in one order. `uv_sphere_add` shuffles each slice's faces and level edges, and
    turns some of those edges round, differently on every run; `inset_region` numbers and links its new vertices by
    that order, and `_untangle`'s sums and in-place relax turn it into positions. `auto_skin`'s weights depend on the
    order of the faces too."""
    vs = me.vertices
    for e in me.edges:
        a, b = (vs[i].co for i in e.vertices)
        if abs(a.z - b.z) < 1e-6 and a.x * b.y - a.y * b.x < 0.0:
            e.vertices = tuple(e.vertices)[::-1]
    bm = bmesh.new()
    bm.from_mesh(me)
    top_down = lambda el: -sum(v.co.z for v in el.verts)
    edges, faces = [], list(bm.faces)
    for level, run in itertools.groupby(bm.edges, key=lambda e: abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-6):
        edges += sorted(run, key=top_down) if level else run
    faces = [f for k in range(0, len(faces), rings) for f in sorted(faces[k:k + rings], key=top_down)]
    for seq, order in ((bm.edges, edges), (bm.faces, faces)):
        place = {el: i for i, el in enumerate(order)}
        seq.sort(key=place.__getitem__)
    bm.to_mesh(me)
    bm.free()


def build_head(mats):
    resolve_params()
    rings = 72
    bpy.ops.mesh.primitive_uv_sphere_add(radius=HR, location=(0, 0, HZ), segments=128, ring_count=rings)
    o = bpy.context.active_object
    _settle_sphere(o.data, rings)
    o.name = HEAD
    o.scale = HS
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if _shaped():
        _check_shape()
        a, b, c = HR * HS[0], HR * HS[1], HR * HS[2]
        for v in o.data.vertices:
            n = _norm(v.co)
            k = _shape(n.normalized())
            v.co = Vector((v.co.x * k, v.co.y * k, HZ + (v.co.z - HZ) * k))

    me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()

    global EYE_HOLE, MOUTH_HOLE
    holes = []
    for sx in (1, -1):
        # No socket cone here. One was tried and made things worse: a cone from the aperture rim to an
        # apex behind the eye necessarily passes THROUGH the eyeball, so its dark wall rendered in
        # front of the iris. The eyeball itself is the seal — it is sized to cover the aperture's
        # furthest corner from any front-on ray.
        _, h = _carve_aperture(bm, sx * EYE_CX, EYE_CZ, EYE_AX, EYE_AZ, RES.eye_inset)
        holes.append(h)
    EYE_HOLE = (sum(h[0] for h in holes) / 2, sum(h[1] for h in holes) / 2)
    mouth_edges, MOUTH_HOLE = _carve_aperture(bm, 0.0, MOUTH_CZ, MOUTH_AX, MOUTH_AZ, RES.mouth_inset)
    if NEGATIVE != "tangled":
        _untangle(bm)
    if BROW_CZ is None:
        _clear_brow(bm)
    _cavity(bm, mouth_edges, 0.0, MOUTH_CZ)
    print(f"  aperture half-extents measured: eye {EYE_HOLE[0]*1000:.1f} x {EYE_HOLE[1]*1000:.1f} mm, "
          f"mouth {MOUTH_HOLE[0]*1000:.1f} x {MOUTH_HOLE[1]*1000:.1f} mm")

    bm.to_mesh(me)
    bm.free()
    me.update()
    _fit_eyeball(me)

    for k in ("face", "cavity"):
        me.materials.append(mats[k])
    # The pocket is every face on a tagged vertex. A depth test on face centres would call the faces
    # nearest the lip rim lip.
    global CAVITY_VERTS
    tagged = me.attributes.get("cavity")
    CAVITY_VERTS = {i for i, a in enumerate(tagged.data) if a.value} if tagged else set()
    if tagged:
        me.attributes.remove(tagged)
    for poly in me.polygons:
        poly.material_index = 1 if set(poly.vertices) & CAVITY_VERTS else 0
    set_face_uv(o)
    return o


def build_body(mats):
    rings = 16
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.19, location=(0, 0, 0.72), segments=24, ring_count=rings)
    o = bpy.context.active_object
    _settle_sphere(o.data, rings)
    o.name = BODY
    o.scale = (1.0, 0.7, 1.9)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    o.data.materials.append(mats["suit"])
    return o


def build_eyeball(name, cx, mats):
    """One ball, one painted material: sclera, iris on the front cap, pupil and highlights. The iris is
    what makes bone-driven gaze legible — rotate the eye bone and you can see where it looks."""
    bpy.ops.mesh.primitive_uv_sphere_add(radius=RES.ball_r, location=(cx, RES.ball_d * FACE_Y, EYE_CZ),
                                         segments=24, ring_count=16)
    o = bpy.context.active_object
    o.name = name
    o.scale = (1.0, EYE_BALL_SY, 1.0)
    bpy.ops.object.transform_apply(scale=True)
    me = o.data
    me.materials.append(mats["eye"])            # sclera, iris and highlights are painted (paint_eye_texture)
    return o


# ---------------------------------------------------------------------------
# toon art lane: UVs, painted textures, MToon
# ---------------------------------------------------------------------------
FACE_UV_POW = (0.6, 0.8)        # longitude, latitude compression toward the face; below 1 gives it more texels
POLE_R = 1e-6                   # m from the vertical axis: a vertex this close is a pole


def set_face_uv(head):
    """Replace the head's UVs with a spherical projection about the head centre, seam at the back. The
    primitive's own UVs give every inset ring zero area, and those rings are where the lids and lips are
    painted. A pole has no longitude, so in each face it takes the mean `u` of the other corners."""
    me = head.data
    uv = me.uv_layers.active.data
    for poly in me.polygons:
        rim, poles = [], []
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            x, d, z = co.x, _depth(co), co.z - HZ
            lon = math.atan2(x, d)
            lat = math.atan2(z, math.hypot(x, d))
            u = 0.5 + 0.5 * math.copysign(abs(lon / math.pi) ** FACE_UV_POW[0], lon)
            v = 0.5 + 0.5 * math.copysign(abs(lat / (math.pi / 2)) ** FACE_UV_POW[1], lat)
            pole = math.hypot(x, d) < POLE_R and NEGATIVE != "pole-folded"
            (poles if pole else rim).append([li, u, v])
        if max(q[1] for q in rim) - min(q[1] for q in rim) > 0.5:      # straddles the seam
            for q in rim:
                if q[1] < 0.5:
                    q[1] += 1.0
        for q in poles:
            q[1] = sum(r[1] for r in rim) / len(rim)
        for li, u, v in rim + poles:
            uv[li].uv = (u, v)
    if NEGATIVE == "uv-folded":
        seeds = sum(f[1] > 0.03 and f[2] > UV_FOLD_MM / 1000 for f in _uv_folds(me))
        why = negative_control_refusal(NEGATIVE, front_folds=seeds)
        if why:
            raise SystemExit(f"negative control: {why}")
    RES.uv_relax = (0, 0) if NEGATIVE == "uv-folded" else _relax_uv_folds(me)


# Where the surface turns past edge-on to the projection's centre (lid creases, a strong muzzle's lip) a face
# triangle's UVs fold over, and the texels it shares with a neighbour can be painted from a point millimetres
# away. UV_FOLD_MM is fitted to the gap between the characters' harmless folds and harmful ones; it is not a
# paint tolerance.
UV_GRID = 2048                  # texel centres the two measures sample
UV_FOLD_MM = 0.5
UV_FOLD_REACH = 0.020           # a harmful fold relaxes every front fold this close, or the folds beside it overlap
UV_RELAX_PASSES = 60


def _bary(tri, pts):
    """Barycentric weights of `pts` (n, 2) in each UV triangle of `tri` (m, 3, 2): (m, n, 3), -1 if degenerate."""
    np = toon_paint.np
    a, b, c = tri[:, 0, None, :], tri[:, 1, None, :], tri[:, 2, None, :]
    den = (b[..., 1] - c[..., 1]) * (a[..., 0] - c[..., 0]) + (c[..., 0] - b[..., 0]) * (a[..., 1] - c[..., 1])
    ok = np.abs(den) > 1e-18
    den = np.where(ok, den, 1.0)
    p = pts[None]
    w0 = ((b[..., 1] - c[..., 1]) * (p[..., 0] - c[..., 0]) + (c[..., 0] - b[..., 0]) * (p[..., 1] - c[..., 1])) / den
    w1 = ((c[..., 1] - a[..., 1]) * (p[..., 0] - c[..., 0]) + (a[..., 0] - c[..., 0]) * (p[..., 1] - c[..., 1])) / den
    return np.where(ok[..., None], np.stack([w0, w1, 1.0 - w0 - w1], -1), -1.0)


def _face_tris(me):
    np = toon_paint.np
    me.calc_loop_triangles()
    uv = me.uv_layers.active.data
    tris = [lt for lt in me.loop_triangles if lt.material_index == 0]
    return (tris, np.array([[tuple(uv[li].uv) for li in lt.loops] for lt in tris]),
            np.array([[tuple(me.vertices[v].co) for v in lt.vertices] for lt in tris]))


def _uv_folds(me):
    """Face loop triangles with reversed UV winding, as (vertex indices, centre depth, spread in m). The spread
    is the farthest another face triangle's surface point lies from this one's at a shared UV, over its centre,
    corners and the texel centres it covers; seam-shifted UVs are compared across the wrap."""
    np = toon_paint.np
    tris, T, P = _face_tris(me)
    e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    lo, hi = T.min(1), T.max(1)
    out = []
    for t in np.nonzero(e1[:, 0] * e2[:, 1] - e2[:, 0] * e1[:, 1] < 0)[0]:
        x0, y0 = np.floor(lo[t] * UV_GRID).astype(int)
        x1, y1 = np.ceil(hi[t] * UV_GRID).astype(int)
        xs, ys = np.meshgrid((np.arange(x0, x1 + 1) + 0.5) / UV_GRID, (np.arange(y0, y1 + 1) + 0.5) / UV_GRID)
        pts = np.concatenate([np.stack([xs.ravel(), ys.ravel()], 1), T[t], T[t].mean(0)[None]])
        w = _bary(T[t][None], pts)[0]
        keep = (w >= -1e-9).all(1)
        pts, own = pts[keep], w[keep] @ P[t]
        worst = 0.0
        if not len(pts):                        # degenerate: no area to share
            out.append((tuple(tris[t].vertices), _depth(P[t].mean(0)), worst))
            continue
        for shift in (0.0, 1.0, -1.0):
            q = pts + np.array([shift, 0.0])
            qlo, qhi = q.min(0), q.max(0)
            cand = np.nonzero((lo[:, 0] <= qhi[0]) & (hi[:, 0] >= qlo[0]) & (lo[:, 1] <= qhi[1])
                              & (hi[:, 1] >= qlo[1]))[0]
            cand = cand[cand != t]
            for k in range(0, len(cand), 256):
                c = cand[k:k + 256]
                wc = _bary(T[c], q)
                inside = (wc >= -1e-9).all(2)
                if inside.any():
                    d = np.linalg.norm(np.einsum("cpk,ckd->cpd", wc, P[c]) - own[None], axis=2)
                    worst = max(worst, float(d[inside].max()))
        out.append((tuple(tris[t].vertices), _depth(P[t].mean(0)), worst))
    return out


def _relax_uv_folds(me):
    """Relax the front folds within UV_FOLD_REACH of one whose spread has exceeded UV_FOLD_MM: each of their
    vertices takes its edge neighbours' mean UV, in place, in order of position, since the order is part of the
    result. Returns (vertices moved, passes)."""
    np = toon_paint.np
    loops_of, nbrs = {}, {}
    for lp in me.loops:
        loops_of.setdefault(lp.vertex_index, []).append(lp.index)
    for e in me.edges:
        a, b = e.vertices
        nbrs.setdefault(a, set()).add(b)
        nbrs.setdefault(b, set()).add(a)
    uv = me.uv_layers.active.data
    centre = lambda f: sum(np.array(me.vertices[v].co) for v in f[0]) / 3
    moved, seeds = set(), []
    for k in range(UV_RELAX_PASSES):
        front = [f for f in _uv_folds(me) if f[1] > 0.03]
        seeds += [centre(f) for f in front if f[2] > UV_FOLD_MM / 1000]
        todo = [f for f in front if any(np.linalg.norm(centre(f) - s) <= UV_FOLD_REACH for s in seeds)]
        if not todo:
            return len(moved), k
        order = lambda v: (tuple(me.vertices[v].co), sorted(tuple(me.vertices[n].co) for n in nbrs[v]))
        for v in sorted({v for f in todo for v in f[0]}, key=order):
            m = sum((np.array(uv[loops_of[n][0]].uv) for n in nbrs[v])) / len(nbrs[v])
            for li in loops_of[v]:
                uv[li].uv = tuple(m)
            moved.add(v)
    return len(moved), UV_RELAX_PASSES


def _texel_spread(me):
    """((worst m, texels over UV_FOLD_MM) on the front, the same behind it) over texel centres: the largest
    distance between the surface points of two face triangles covering one texel. A texel is on the front when
    any of its points is. A fold shows here, and so does an overlap that folds nothing."""
    np = toon_paint.np
    tris, T, P = _face_tris(me)
    T = T * UV_GRID
    hits = []
    for t in range(len(tris)):
        (ax, ay), (bx, by), (cx, cy) = T[t]
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        x0, y0 = np.floor(T[t].min(0)).astype(int)
        x1, y1 = np.ceil(T[t].max(0)).astype(int)
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
        w1 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if inside.any():
            cell = (np.floor(ys[inside]).astype(int) % UV_GRID) * UV_GRID + np.floor(xs[inside]).astype(int) % UV_GRID
            hits.append((cell, w0[inside, None] * P[t][0] + w1[inside, None] * P[t][1] + w2[inside, None] * P[t][2]))
    cell = np.concatenate([h[0] for h in hits])
    pts = np.concatenate([h[1] for h in hits])
    shared = np.bincount(cell, minlength=UV_GRID * UV_GRID)[cell] > 1
    cell, pts = cell[shared], pts[shared]
    o = np.argsort(cell, kind="stable")
    cell, pts = cell[o], pts[o]
    starts = np.flatnonzero(np.r_[True, cell[1:] != cell[:-1]])
    front, behind = [0.0, 0], [0.0, 0]
    for g in np.split(pts, starts[1:]) if len(pts) else ():
        side = front if (g[:, 1] * FACE_Y > 0.03).any() else behind
        d = float(np.linalg.norm(g[:, None] - g[None], axis=2).max())
        side[:] = max(side[0], d), side[1] + (d > UV_FOLD_MM / 1000)
    return tuple(front), tuple(behind)


def _uv_area(me, poly):
    uv = me.uv_layers.active.data
    us = [uv[li].uv for li in poly.loop_indices]
    return 0.5 * abs(sum(us[i].x * us[i - 1].y - us[i - 1].x * us[i].y for i in range(len(us))))


def _brow_field(co):
    """The painted brow arc as an ellipse metric (<= 1 inside). Arcs rather than bars: a rectangle of
    brown reads as a bandage."""
    if _depth(co) <= 0.03:
        return 9.0
    return min(_ellipse_e(co, sx * (EYE_CX + 0.004 * RES.f["brow_h"]), RES.brow_cz, BROW_AX * 0.94,
                          BROW_AZ * 0.58) for sx in (1, -1))


def _lid_field(upper):
    def fn(co):
        inz, t, up = _lid(co, 1 if co[0] > 0 else -1)
        return t if (inz and up == upper) else 0.0
    return fn


def _lip_field(co):
    inz, t = _lipz(co)
    return t if inz else 0.0


def face_fields():
    """name -> (field, box ((x0, x1), (z0, z1)) it is evaluated in, value outside the box)."""
    ex = EYE_CX + EYE_AX + 0.002
    eyes = ((-ex, ex), (EYE_CZ - EYE_AZ - 0.002, EYE_CZ + EYE_AZ + 0.002))
    mouth = ((-MOUTH_AX - 0.002, MOUTH_AX + 0.002), (MOUTH_CZ - MOUTH_AZ - 0.002, MOUTH_CZ + MOUTH_AZ + 0.002))
    bx = EYE_CX + BROW_AX + 0.01
    brow = ((-bx, bx), (RES.brow_cz - BROW_AZ, RES.brow_cz + BROW_AZ))
    return {"lid_upper": (_lid_field(True), eyes, 0.0), "lid_lower": (_lid_field(False), eyes, 0.0),
            "lip": (_lip_field, mouth, 0.0), "brow": (_brow_field, brow, 9.0)}


def landmarks():
    return {"EYE_CX": EYE_CX, "EYE_CZ": EYE_CZ, "EYE_AX": EYE_AX, "EYE_AZ": EYE_AZ, "BROW_CZ": RES.brow_cz,
            "BROW_AX": BROW_AX, "BROW_AZ": BROW_AZ, "MOUTH_CZ": MOUTH_CZ, "MOUTH_AX": MOUTH_AX,
            "MOUTH_AZ": MOUTH_AZ, "HZ": HZ, "HEAD_X": HR * HS[0], "HEAD_Y": HR * HS[1], "HEAD_Z": HR * HS[2]}


def _tris(obj, only_material=None):
    me = obj.data
    me.calc_loop_triangles()
    uv = me.uv_layers.active.data
    tri_uv, tri_pos = [], []
    for lt in me.loop_triangles:
        if only_material is not None and lt.material_index != only_material:
            continue
        tri_uv.append([tuple(uv[li].uv) for li in lt.loops])
        tri_pos.append([tuple(me.vertices[vi].co) for vi in lt.vertices])
    return toon_paint.np.array(tri_uv, float), toon_paint.np.array(tri_pos, float)


def paint_face_textures(head, spec):
    np = toon_paint.np
    size = spec["size"]
    pos, hit = toon_paint.rasterize(*_tris(head, only_material=0), size)
    depth = lambda q: q[..., 1] * FACE_Y
    albedo = toon_paint.pad(toon_paint.paint_face(pos, hit, spec, face_fields(), landmarks(), depth), hit)
    mask = toon_paint.pad(toon_paint.outline_mask(pos, hit, landmarks(), depth)[..., None], hit)[..., 0]
    shade = toon_paint.shade_from(albedo, spec["shade"])
    return {"albedo": albedo, "shade": shade, "outline": mask, "hit": hit, "pos": pos}


def paint_eye_texture(eyeball, spec):
    np = toon_paint.np
    tri_uv, tri_pos = _tris(eyeball)
    centre = (tri_pos.reshape(-1, 3).min(0) + tri_pos.reshape(-1, 3).max(0)) / 2
    pos, hit = toon_paint.rasterize(tri_uv, tri_pos - centre, spec["size"] // 4)
    unflat = pos / np.array([1.0, EYE_BALL_SY, 1.0])
    return toon_paint.pad(toon_paint.paint_eye(unflat, hit, spec, (0.0, FACE_Y, 0.0), 1.0 - 2.0 * IRIS_FRACTION), hit)


def save_texture(name, arr, out, colour=True):
    """Write `arr` as OUT/textures/NAME.png and return it as a packed Blender image."""
    np = toon_paint.np
    rgba = toon_paint.to_rgba8(arr)
    h, w = rgba.shape[:2]
    img = bpy.data.images.new(name, w, h, alpha=False)
    img.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    img.pixels.foreach_set((rgba.astype(np.float32) / 255.0).ravel())
    (out / "textures").mkdir(parents=True, exist_ok=True)
    img.filepath_raw = str(out / "textures" / f"{name}.png")
    img.file_format = "PNG"
    img.save()
    img.pack()
    return img


def toonify(mat, base=None, shade=None, outline=None, rgb=None, outline_mm=0.0, outline_rgb=None,
            double_sided=False, shade_rgb=None):
    """Turn `mat` into an MToon material through the VRM add-on."""
    mt = mat.vrm_addon_extension.mtoon1
    mt.enabled = True
    mt.alpha_mode = "OPAQUE"
    mt.double_sided = double_sided
    mat.use_backface_culling = not double_sided
    vm = mt.extensions.vrmc_materials_mtoon
    mt.pbr_metallic_roughness.base_color_factor = (*(rgb or (1.0, 1.0, 1.0)), 1.0)
    if base is not None:
        mt.pbr_metallic_roughness.base_color_texture.index.source = base
    vm.shade_color_factor = shade_rgb or (1.0, 1.0, 1.0)
    if shade is not None:
        vm.shade_multiply_texture.index.source = shade
    vm.shading_toony_factor = 0.9
    vm.shading_shift_factor = -0.1
    if outline_mm > 0.0:
        vm.outline_width_mode = "worldCoordinates"
        vm.outline_width_factor = outline_mm / 1000.0
        vm.outline_color_factor = outline_rgb or (0.2, 0.15, 0.12)
        if outline is not None:
            vm.outline_width_multiply_texture.index.source = outline
    else:
        vm.outline_width_mode = "none"


# ---------------------------------------------------------------------------
# characters: a JSON file of proportions, paint, props, hair and material
# ---------------------------------------------------------------------------
HAIR_ON, PROPS_ON, MATERIAL = True, False, "toon"


def apply_character():
    """Set the generator constants a character names; refuse anything unknown."""
    global HAIR_ON, MATERIAL
    unknown = set(CHAR) - CHAR_KEYS
    if unknown:
        raise SystemExit(f"character: unknown keys {sorted(unknown)}")
    for k, v in CHAR.get("params", {}).items():
        if not (k.isupper() and k in globals()) or k == "DEFAULT":
            raise SystemExit(f"character: {k!r} is not a generator constant")
        globals()[k] = tuple(v) if k == "HS" else v
    if CHAR.get("hair", "default") not in ("default", "none"):
        raise SystemExit(f"character: hair must be 'default' or 'none', not {CHAR.get('hair')!r}")
    HAIR_ON = CHAR.get("hair", "default") == "default"
    MATERIAL = CHAR.get("material", "toon")
    if MATERIAL not in ("toon", "pbr"):
        raise SystemExit(f"character: material must be 'toon' or 'pbr', not {MATERIAL!r}")


def build_props(arm, pal):
    """The character's props as one `props` mesh, every vertex on the head bone."""
    global PROPS_ON
    made = prop_kit.build(sys.modules[__name__], CHAR.get("props", []), MATERIAL,
                          CHAR.get("outline_mm", 2.0), pal["outline"])
    PROPS_ON = bool(made)
    why = negative_control_refusal(NEGATIVE, prop_mesh=PROPS_ON)
    if why:
        raise SystemExit(f"negative control: {why}")
    if not made:
        return None
    bpy.ops.object.select_all(action='DESELECT')
    for o in made:
        o.select_set(True)
    bpy.context.view_layer.objects.active = made[0]
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = o.data.name = "props"
    rigid_skin(o, arm, "chest" if NEGATIVE == "prop-on-chest" else "head")
    return o


def check_props(ck, o):
    names = {g_.index: g_.name for g_ in o.vertex_groups}
    ok = all(len(v.groups) == 1 and names[v.groups[0].group] == "head" and abs(v.groups[0].weight - 1.0) < 1e-6
             for v in o.data.vertices)
    ck.add("every prop vertex is weighted 1.0 to the head bone", ok, f"{len(o.data.vertices)} prop verts")
    # A prop in front of an eye or the mouth hides the shapes those features carry. Each prop vertex is
    # projected from a camera at eye height onto the face at the feature's depth; the patch's outer fifth is
    # left to frames and rims, which may cross it.
    cam_d, cam_z = 0.6, EYE_CZ
    blocked = {}
    for name, (cx, cz, ax, az) in (("left eye", (EYE_CX, EYE_CZ, EYE_AX, EYE_AZ)),
                                   ("right eye", (-EYE_CX, EYE_CZ, EYE_AX, EYE_AZ)),
                                   ("mouth", (0.0, MOUTH_CZ, MOUTH_AX, MOUTH_AZ))):
        fd = _shell_depth(cx, cz)
        n = 0
        for v in o.data.vertices:
            d = _depth(v.co)
            if d <= fd + 0.002 or d >= cam_d:
                continue
            k = (cam_d - fd) / (cam_d - d)
            if _ellipse_e((v.co.x * k, 0.0, cam_z + (v.co.z - cam_z) * k), cx, cz, ax, az) < 0.8:
                n += 1
        if n:
            blocked[name] = n
    ck.add("no prop sits in front of an eye or the mouth", not blocked,
           f"prop verts in front of: {blocked}" if blocked else "eyes and mouth clear")
    head = bpy.data.objects[HEAD].data
    for z, tip in prop_kit.NOSES:
        # measured against the built shell, not `_shell_depth`, so a helper that ignores the head shape shows
        face = max((_depth(v.co) for v in head.vertices if abs(v.co.x) < 0.006 and abs(v.co.z - z) < 0.006),
                   default=0.0)
        ck.add("the nose stands out of the face", tip > face + 0.002,
               f"nose tip {tip * 1000:.1f} mm forward, face there {face * 1000:.1f} mm")


def pbrify(m, base, metal):
    """A metal material: the painted albedo (if any) on a Principled BSDF, MToon off."""
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    if base is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = base
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = 0.35 if base is not None else 0.45


# ---------------------------------------------------------------------------
# rig
# ---------------------------------------------------------------------------
def add_eye_bones(arm):
    """Added AFTER auto-weighting, so the head and body cannot pick up eye-bone influence by accident —
    achieved by construction rather than by cleaning weights up afterwards."""
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones
    for name, sx in (("eye.L", 1), ("eye.R", -1)):
        b = eb.new(name)
        b.head = (sx * EYE_CX, RES.ball_d * FACE_Y, EYE_CZ)
        b.tail = (sx * EYE_CX, (RES.ball_d + 0.05) * FACE_Y, EYE_CZ)   # tail points out of the face
        b.use_connect = False
        b.parent = eb["head"]
    bpy.ops.object.mode_set(mode='OBJECT')


def add_hair_bones(arm):
    """After auto-weighting, like the eye bones: the head and body cannot pick up hair-bone influence."""
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones
    for chain in hair_chains().values():
        parent = eb["head"]
        for name, head, tail in chain:
            b = eb.new(name)
            b.head, b.tail = head, tail
            b.use_connect = False
            b.parent = parent
            parent = b
    bpy.ops.object.mode_set(mode='OBJECT')


def build_hair(mats, arm):
    """One mesh, a tapered tube per chain with a ring at every joint. Ring k sits at the tail of bone k-1,
    so it is weighted to that bone and each segment stays rigid while the tube bends at the joints."""
    sides = 8
    bm = bmesh.new()
    owner = []                                     # vertex index -> bone name
    for chain in hair_chains().values():
        chain = chain[:-1]                         # the end marker carries no mesh
        points = [chain[0][1]] + [tail for _, _, tail in chain]
        rings = []
        for k, (px, py, pz) in enumerate(points):
            r = HAIR_R0 + (HAIR_R1 - HAIR_R0) * k / (len(points) - 1)
            ring = [bm.verts.new((px + r * math.cos(2 * math.pi * i / sides),
                                  py + r * math.sin(2 * math.pi * i / sides), pz)) for i in range(sides)]
            owner += [chain[max(k - 1, 0)][0]] * sides
            rings.append(ring)
        # side tails run downward, the top lock upward; wind the quads so the normals face out either way
        down = points[-1][2] < points[0][2]
        for a, b in zip(rings, rings[1:]):
            for i in range(sides):
                quad = (a[i], a[(i + 1) % sides], b[(i + 1) % sides], b[i])
                bm.faces.new(quad if down else quad[::-1])
        bm.faces.new(rings[0][::-1] if down else rings[0])
        bm.faces.new(rings[-1] if down else rings[-1][::-1])
    me = bpy.data.meshes.new(HAIR)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mats["hair"])
    o = bpy.data.objects.new(HAIR, me)
    bpy.context.scene.collection.objects.link(o)
    for bone in sorted(set(owner)):
        o.vertex_groups.new(name=bone).add([i for i, b in enumerate(owner) if b == bone], 1.0, 'REPLACE')
    md = o.modifiers.new("Armature", 'ARMATURE')
    md.object = arm
    o.parent = arm
    o.matrix_parent_inverse = arm.matrix_world.inverted()
    return o


def springs_spec():
    """The table vrm_export writes to both VRM specs. The collider centre is in armature space."""
    chains = hair_chains()
    center = {"center-head": "head", "no-center": None}.get(NEGATIVE, SPRING_CENTER)
    collider_centre = (0.0, 0.0, HZ)
    if NEGATIVE == "collider-blender-frame":
        # what writing the Blender-frame offset un-converted into the add-on's glTF-frame property does:
        # the centre lands at head + (dx, -dz, dy)
        dz = HZ - 1.00
        collider_centre = (0.0, -dz, 1.00)
    return {
        "colliders": [{"name": "head", "bone": "head", "center": collider_centre, "radius": HEAD_COLLIDER_R}],
        "collider_groups": {"head": ["head"]},
        "chains": [{"name": name, "joints": [b for b, _, _ in bones], "center": center,
                    "collider_groups": [] if NEGATIVE == "no-collider" else ["head"],
                    "hit_radius": HAIR_HIT_RADIUS, "stiffness": 0.6, "gravity_power": 0.35,
                    "drag_force": 0.45}
                   for name, bones in chains.items()],
    }


def rigid_skin(obj, arm, bone):
    """One bone, all vertices, weight 1.0 — a rigid eyeball that follows its gaze bone exactly."""
    g = obj.vertex_groups.new(name=bone)
    g.add(range(len(obj.data.vertices)), 1.0, 'REPLACE')
    md = obj.modifiers.new("Armature", 'ARMATURE')
    md.object = arm
    obj.parent = arm
    obj.matrix_parent_inverse = arm.matrix_world.inverted()


def auto_skin(meshes, arm):
    bpy.ops.object.select_all(action='DESELECT')
    for m in meshes:
        m.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type='ARMATURE_AUTO')


# ---------------------------------------------------------------------------
# morphs — masks are geometric, computed against the FROZEN topology
# ---------------------------------------------------------------------------
def _aperture_t(co, cx, cz, ax, az, hole):
    """(in_zone, t) for the loop band between an aperture rim and the patch edge.

    t is exactly 1.0 AT the rim and 0.0 at the patch edge, per-vertex — which matters because the rim
    is a staircase, not a smooth ellipse, so a single scalar rim radius is wrong for most of it.

    `s` is the vertex's radius on the patch ellipse (1 at the patch edge); `q` is its radius on the
    HOLE ellipse (1 at the rim). The point on the rim in the same radial direction sits at s/q, so
    normalising (1 - s) by (1 - s/q) gives 1 at the rim and 0 at the patch edge for every direction.
    """
    hx, hz = hole
    if _depth(co) <= 0.03 or hx <= 0 or hz <= 0:
        return False, 0.0
    s = _ellipse_e(co, cx, cz, ax, az)
    if s > 1.0:
        return False, 0.0
    q = math.hypot((co[0] - cx) / hx, (co[2] - cz) / hz)
    if q <= 1e-6:
        return True, 1.0
    denom = 1.0 - s / q
    if denom <= 1e-6:
        return True, 1.0
    return True, max(0.0, min(1.0, (1.0 - s) / denom))


def _lid(co, side_sign):
    """(in_zone, t, upper) for the eyelid zone of one eye."""
    cx = side_sign * EYE_CX
    inz, t = _aperture_t(co, cx, EYE_CZ, EYE_AX, EYE_AZ, EYE_HOLE)
    return inz, t, co[2] > EYE_CZ


# Both lids meet on the eye centre line. An aperture cut from a quad grid is a staircase whose lower
# rim is not a function of x — measured, it steps between -4.4 mm and -14.6 mm within a 27 mm span — so
# aiming the upper lid at "the lower rim" either stops short or drives 10 mm through it depending on
# which vertex it reads. Converging BOTH lids on cz makes the closure exact by construction, needs no
# rim measurement at all, and is what a real blink does anyway (the lower lid rises a little too).
LID_CLOSE_DZ = 0.002                # just below centre — where a real lid line sits
LOWER_LID_SHARE = 1.0               # both rims land on the same line, so the closure is exact


def _lipz(co):
    return _aperture_t(co, 0.0, MOUTH_CZ, MOUTH_AX, MOUTH_AZ, MOUTH_HOLE)


def _brow_at(co, side_sign, dx_off, ax):
    """Weight for a brow shape whose own ellipse is centred where that shape acts — inner end for
    browInnerUp, outer end for browOuterUp. One falloff, so the peak reaches the requested amplitude.

    WI 1362 instead multiplied a brow-wide falloff by an inner taper, and the product peaked at 29% of
    nominal: the brows barely moved under a real tracker. Two falloffs multiplied is one falloff too
    many."""
    e = _ellipse_e(co, side_sign * (EYE_CX + dx_off * RES.f["brow_h"]), RES.brow_cz,
                     ax * RES.f["brow_h"], BROW_AZ)
    if _depth(co) <= 0.03 or e > 1.0:
        return 0.0
    return 1.0 - e


def _side_weight(x, side_sign, reach=0.015):
    """1 on the given side, 0 across the midline, smooth between — and it REACHES 1, so a shape gated
    by it can still hit its nominal amplitude."""
    return max(0.0, min(1.0, side_sign * x / (reach * RES.f["mouth_h"])))


def _brow(co, side_sign):
    """(in_zone, t) over one brow arc, t falling smoothly to 0 at the edge. A constant displacement
    inside a rectangular band left a hard step at the mask boundary, which rendered as a fold across
    the forehead on `angry` — the same class of defect as the smile's cutoff below."""
    e = _ellipse_e(co, side_sign * (EYE_CX + 0.004 * RES.f["brow_h"]), RES.brow_cz, BROW_AX, BROW_AZ)
    if _depth(co) <= 0.03 or e > 1.0:
        return False, 0.0
    return True, 1.0 - e


def _corner_weight(x, side_sign):
    """How much of a mouth-corner shape a vertex takes, tapering from the mouth centre outward. A hard
    `|x| > 0.012` cutoff moved the corners while leaving the centre behind, which read as a jagged W."""
    return max(0.0, min(1.0, (side_sign * x - 0.006 * RES.f["mouth_h"]) / (0.026 * RES.f["mouth_h"])))


def _front_falloff(co):
    """Smoothly kill a displacement toward the side of the head, so a jaw drop does not tear a seam at
    a hard cutoff the way WI 936's did."""
    return max(0.0, min(1.0, (_depth(co) - 0.02) / 0.05))


# Aperture half-extents, measured from the built mesh in build_head(). Placeholders until then.
EYE_HOLE = (0.0, 0.0)
MOUTH_HOLE = (0.0, 0.0)


def _disp(co, key):
    x, y, z = co
    left = x > 0
    side = 1 if left else -1
    named_side = ("Left" if left else "Right")
    side_ok = named_side in key
    ev, bv, mv, mh = (RES.f[k] for k in ("eye_v", "brow_v", "mouth_v", "mouth_h"))

    if key.startswith("eyeBlink") and side_ok:
        inz, t, upper = _lid(co, side)
        if not inz:
            return (0.0, 0.0, 0.0)
        if upper:
            # the upper lid does most of the work, and swings forward so it passes IN FRONT of the
            # eyeball rather than through it
            return (0.0, FACE_Y * 0.012 * ev * t, (RES.lid_close_z - z) * t)
        return (0.0, FACE_Y * 0.006 * ev * t, (RES.lid_close_z - z) * t * LOWER_LID_SHARE)   # lower lid meets it
    if key.startswith("eyeWide") and side_ok:
        inz, t, upper = _lid(co, side)
        return (0.0, 0.0, 0.015 * ev * t) if (inz and upper) else (0.0, 0.0, 0.0)
    if key.startswith("eyeSquint") and side_ok:
        inz, t, upper = _lid(co, side)
        return (0.0, 0.0, 0.013 * ev * t) if (inz and not upper) else (0.0, 0.0, 0.0)

    if key == "browInnerUp":
        w = max(_brow_at(co, 1, -0.030, 0.042), _brow_at(co, -1, -0.030, 0.042))
        return (0.0, 0.0, 0.030 * bv * w)
    if key.startswith("browOuterUp") and side_ok:
        return (0.0, 0.0, 0.026 * bv * _brow_at(co, side, 0.030, 0.042))
    if key.startswith("browDown") and side_ok:
        inz, t = _brow(co, side)
        return (0.0, 0.0, -0.026 * bv * t) if inz else (0.0, 0.0, 0.0)

    if key == "jawOpen":
        # Everything at or above the mouth line is the upper lip and stays put — an open mouth drops
        # the jaw, it does not stretch the whole face.
        if z > MOUTH_CZ:
            return (0.0, 0.0, 0.0)
        # the jaw as a whole swings down...
        drop = min(1.0, (MOUTH_CZ - z) / 0.12) * _front_falloff(co)
        dz = -0.070 * mv * drop
        # ...and the lower lip drops further still, or the aperture barely parts: the general jaw
        # falloff is near zero right at the lip, which is exactly where the mouth has to open.
        inz, t = _lipz(co)
        if inz:
            dz -= 0.030 * mv * t
        return (0.0, FACE_Y * 0.010 * mv * drop, dz)

    # WI 938's lesson, applied to the stylized head: a mouth corner is BOTH lips, so the mask is the whole
    # lip zone on that side rather than a single band, and the corner moves up-and-out, not just up.
    if key.startswith("mouthSmile") and side_ok:
        inz, t = _lipz(co)
        w = t * _corner_weight(x, side)
        return (side * 0.014 * mv * w, 0.0, 0.030 * mv * w) if inz else (0.0, 0.0, 0.0)
    if key.startswith("mouthFrown") and side_ok:
        inz, t = _lipz(co)
        w = t * _corner_weight(x, side)
        return (side * 0.007 * mv * w, 0.0, -0.030 * mv * w) if inz else (0.0, 0.0, 0.0)
    # --- WI 1363 mouth tranche -------------------------------------------------------------------
    # Upper and lower lip move independently; that is what makes these worth authoring rather than
    # stubbing, and it is where Perfect Sync visibly beats a preset.
    if key.startswith("mouthUpperUp") and side_ok:
        inz, t = _lipz(co)
        if inz and z > MOUTH_CZ:
            return (0.0, 0.0, 0.016 * mv * t * _side_weight(x, side))
        return (0.0, 0.0, 0.0)
    if key.startswith("mouthLowerDown") and side_ok:
        inz, t = _lipz(co)
        if inz and z <= MOUTH_CZ:
            return (0.0, 0.0, -0.018 * mv * t * _side_weight(x, side))
        return (0.0, 0.0, 0.0)
    if key.startswith("mouthStretch") and side_ok:
        inz, t = _lipz(co)
        if inz:
            return (side * 0.020 * mh * t * _side_weight(x, side), 0.0, 0.0)
        return (0.0, 0.0, 0.0)
    if key in ("mouthLeft", "mouthRight"):
        # ARKit means the subject's own left/right; +x is this character's left.
        inz, t = _lipz(co)
        return ((0.016 if key == "mouthLeft" else -0.016) * mh * t, 0.0, 0.0) if inz else (0.0, 0.0, 0.0)
    if key == "mouthClose":
        # lips meet WITHOUT the jaw rising — that is what distinguishes it from an un-driven jawOpen
        inz, t = _lipz(co)
        return (0.0, 0.0, (MOUTH_CZ - z) * t) if inz else (0.0, 0.0, 0.0)
    if key in ("jawLeft", "jawRight"):
        if z > MOUTH_CZ:
            return (0.0, 0.0, 0.0)
        drop = min(1.0, (MOUTH_CZ - z) / 0.12) * _front_falloff(co)
        # 0.022, not 0.014: the jaw falloff caps `drop` around 0.61, so a 14 mm request delivered
        # 8.6 mm — the same falloff-eats-amplitude shape as browInnerUp, an order milder. Asked for
        # what it needs to actually reach the nominal rather than leaving it scraping the floor.
        return ((0.022 if key == "jawLeft" else -0.022) * mh * drop, 0.0, 0.0)

    if key == "mouthFunnel":
        inz, t = _lipz(co)
        if inz:
            return (-x * 0.35 * t, FACE_Y * 0.020 * mh * t, -(z - MOUTH_CZ) * 0.25 * t)
        return (0.0, 0.0, 0.0)
    if key == "mouthPucker":
        inz, t = _lipz(co)
        if inz:
            return (-x * 0.55 * t, FACE_Y * 0.026 * mh * t, -(z - MOUTH_CZ) * 0.45 * t)
        return (0.0, 0.0, 0.0)
    return (0.0, 0.0, 0.0)


def add_shape_keys(head):
    """Runs only after every mesh edit is done: topology is frozen before shape 1 (plan invariant 4)."""
    head.shape_key_add(name="Basis", from_mix=False)
    for key in AUTHORED:
        sk = head.shape_key_add(name=key, from_mix=False)
        scale = 0.0 if (NEGATIVE == "flat-morph" and key == "mouthPucker") else 1.0
        for i, v in enumerate(head.data.vertices):
            bx, by, bz = v.co
            dx, dy, dz = _disp((bx, by, bz), key)
            sk.data[i].co = (bx + dx * scale, by + dy * scale, bz + dz * scale)
        sk.value = 0.0
    if NEGATIVE == "nonzero-stub":
        # a declared stub that is not actually flat — the exact defect the stub check exists to catch
        sk = head.shape_key_add(name="cheekPuff", from_mix=False)
        for i, v in enumerate(head.data.vertices):
            bx, by, bz = v.co
            sk.data[i].co = (bx, by + (0.01 if by > 0.10 else 0.0), bz)
        sk.value = 0.0


def expression_spec():
    have = {sk.name for sk in bpy.data.objects[HEAD].data.shape_keys.key_blocks}
    customs = {name: ([(HEAD, name)] if name in have and name in AUTHORED else [])
               for name in arkit52.ARKIT_52}
    if NEGATIVE == "nonzero-stub":
        customs["cheekPuff"] = [(HEAD, "cheekPuff")]
    presets = {p: [(HEAD, shape, w) for shape, w in binds]
               for p, binds in arkit52.PRESET_COMPOSITION.items()}
    return {"customs": customs, "presets": presets, "overrides": arkit52.PRESET_OVERRIDES}


# ---------------------------------------------------------------------------
# checks — every claim this work item makes, as something that can fail
# ---------------------------------------------------------------------------
class Checks:
    def __init__(self):
        self.rows = []

    def add(self, name, ok, detail=""):
        self.rows.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        return ok

    @property
    def failed(self):
        return [r for r in self.rows if not r["ok"]]


def _evaluated_coords(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    return [v.co.copy() for v in obj.evaluated_get(dg).data.vertices]


def _drive(head, values):
    kb = head.data.shape_keys.key_blocks
    for k in kb:
        k.value = 0.0
    for name, val in values.items():
        kb[name].value = val
    bpy.context.view_layer.update()


def check_geometry(ck, head):
    base = _evaluated_coords(head)

    # A mesh-integrity floor. An inset can throw a vertex clean off the model (measured: x = -1.65 on a
    # 0.16 m head, from even-offset mitring at the patch's staircase corners) and every downstream
    # number then quietly describes a mesh with a spike in it. Cheap check, caught a real defect.
    semi = max(HR * HS[0], HR * HS[1], HR * HS[2])
    if _shaped():
        outliers = [i for i, c in enumerate(base) if _norm(c).length > _shape(_norm(c).normalized()) * 1.02]
    else:
        outliers = [i for i, c in enumerate(base)
                    if math.dist((c.x, c.y, c.z - HZ), (0, 0, 0)) > semi * 1.02]
    for o in (bpy.data.objects[EYE_L], bpy.data.objects[EYE_R]):
        names = [m.name for m in o.data.materials]
        ck.add(f"{o.name} carries the one painted eye material", names == ["eye"], f"materials: {names}")
    me_ = head.data
    rim_d = [_depth(me_.vertices[i].co) for e in me_.edges for i in e.vertices
             if i not in CAVITY_VERTS and any(j in CAVITY_VERTS for j in e.vertices)]
    deepest = max((min(rim_d) - _depth(me_.vertices[i].co) for i in CAVITY_VERTS), default=0.0) if rim_d else 9.0
    bm_ = bmesh.new()
    bm_.from_mesh(me_)
    loose = sum(1 for e in bm_.edges if e.is_boundary and _ellipse_e(e.verts[0].co, 0.0, MOUTH_CZ, MOUTH_AX * 1.2,
                                                                       MOUTH_AZ * 1.5) <= 1.0)
    bm_.free()
    ck.add("the mouth pocket is shallow and closed", bool(CAVITY_VERTS) and deepest <= POCKET_MAX
           and loose == 0, f"{len(CAVITY_VERTS)} pocket verts, deepest {deepest * 1000:.1f} mm behind the rim, "
           f"{loose} open edges at the mouth")
    flipped = _flipped(head.data)
    ck.add("no face around an aperture points into the head", not any(flipped.values()),
           f"flipped faces: {flipped['eye']} around the eyes, {flipped['mouth']} around the mouth")
    ck.add("no vertex escapes the head volume", not outliers,
           f"{len(outliers)} verts beyond {semi * 1.02 * 1000:.1f} mm from the head centre")

    for side_sign, suffix in ((1, "Left"), (-1, "Right")):
        cx = side_sign * EYE_CX
        # the eyeball must stay inside the head shell OUTSIDE the aperture, or it breaks through as a
        # dark crescent beside the eye — the shell curves away faster than a ball of aperture width does
        breach = []
        for v in bpy.data.objects[HEAD].data.vertices:
            c = v.co
            d2 = (c.x - cx) ** 2 + (c.z - EYE_CZ) ** 2
            # only in front of the eyeball's equator: behind it, shell geometry inside the ball is the
            # socket doing its job, not a breach
            if _depth(c) < RES.ball_d or d2 >= RES.ball_r ** 2:
                continue
            if _depth(c) < RES.ball_d + EYE_BALL_SY * math.sqrt(RES.ball_r ** 2 - d2):
                breach.append(v.index)
        ck.add(f"the {suffix.lower()} eyeball stays inside the head shell", not breach,
               f"{len(breach)} shell verts sit behind the eyeball surface")
        # A ball narrower than its aperture leaves a hollow socket seen from the front.
        rim = [math.hypot(c.x - cx, c.z - EYE_CZ) for c in base if _lid(c, side_sign)[0]
               and _lid(c, side_sign)[1] >= 0.999]
        ck.add(f"the {suffix.lower()} eyeball fills its aperture seen from the front",
               bool(rim) and max(rim) < RES.ball_r,
               f"farthest rim vert {max(rim) * 1000:.1f} mm from the eye axis, ball radius "
               f"{RES.ball_r * 1000:.1f} mm" if rim else "no rim verts found")
        col = [i for i, c in enumerate(base) if abs(c.x - cx) < 0.014 * RES.f["eye_h"]
               and _depth(c) > 0.03
               and _ellipse_e(c, cx, EYE_CZ, EYE_AX, EYE_AZ) <= 1.0]
        ck.add(f"eyelid loops exist ({suffix})", len(col) >= 6,
               f"{len(col)} lid verts in the centre column of the aperture")

        upper = [i for i in col if base[i].z > EYE_CZ]
        lower = [i for i in col if base[i].z <= EYE_CZ]
        gap_open = min(base[i].z for i in upper) - max(base[i].z for i in lower)

        _drive(head, {f"eyeBlink{suffix}": 1.0})
        shut = _evaluated_coords(head)
        gap_shut = min(shut[i].z for i in upper) - max(shut[i].z for i in lower)
        # -4 mm ... +4 mm: shut, and not driven so far past the lower lid that the two interpenetrate.
        # This is the WI 936 defect ("a crude vert push") expressed as something that can fail.
        ck.add(f"eyeBlink{suffix} closes the aperture", -0.004 <= gap_shut <= 0.004,
               f"vertical gap {gap_open * 1000:.1f} mm open -> {gap_shut * 1000:.1f} mm shut")

        # the 936 defect, stated as a measurement: nothing may reach the brow band
        moved_into_brow = [i for i in range(len(base))
                           if (shut[i] - base[i]).length > 1e-6 and shut[i].z >= RES.brow_cz - BROW_AZ]
        ck.add(f"eyeBlink{suffix} does not disturb the brow", not moved_into_brow,
               f"{len(moved_into_brow)} displaced verts at or above the brow band")

        # The lid must pass IN FRONT of the eyeball, not through it. Measure the verts that actually
        # close — the rim — not the whole zone: the outer patch verts curve back over the brow and are
        # naturally the lowest-y in the column, which made the first version of this check measure
        # geometry that never moves.
        # ...compared PER VERTEX against the eyeball surface at that vertex's own (x, z). Comparing a
        # global minimum lid y against the eyeball's widest point mixes two different places on the
        # face and fails verts at the outer corner, where the eyeball is nowhere near the surface.
        rim_upper = [i for i in upper if _lid(base[i], side_sign)[1] >= 0.85]
        sunk = []
        for i in rim_upper:
            d2 = (shut[i].x - cx) ** 2 + (shut[i].z - EYE_CZ) ** 2
            if d2 >= RES.ball_r ** 2:
                continue
            surface_d = RES.ball_d + EYE_BALL_SY * math.sqrt(RES.ball_r ** 2 - d2)
            if _depth(shut[i]) <= surface_d:
                sunk.append(i)
        ck.add(f"eyeBlink{suffix} lid covers the eyeball", not sunk,
               f"{len(sunk)} of {len(rim_upper)} rim verts sink into the eyeball")

        other = "Right" if suffix == "Left" else "Left"
        ocx = -side_sign * EYE_CX
        ocol = [i for i, c in enumerate(base) if abs(c.x - ocx) < 0.014 * RES.f["eye_h"]
                and _depth(c) > 0.03
                and _ellipse_e(c, ocx, EYE_CZ, EYE_AX, EYE_AZ) <= 1.0]
        ck.add(f"eyeBlink{suffix} leaves the {other.lower()} eye alone",
               all((shut[i] - base[i]).length < 1e-6 for i in ocol))

    # Measure the mouth APERTURE, not a threshold straddle. The first version compared the lowest
    # upper-lip vert to the highest lower-lip vert across a z cutoff, which are adjacent verts either
    # side of the cutoff — it reported 1.6 mm whether the mouth was open or shut.
    mouth_col = [i for i, c in enumerate(base)
                 if abs(c.x) < 0.014 * RES.f["mouth_h"] and _depth(c) > 0.03 and _lipz(c)[1] >= 0.80]
    m_up = [i for i in mouth_col if base[i].z > MOUTH_CZ]
    m_dn = [i for i in mouth_col if base[i].z <= MOUTH_CZ]
    ck.add("the mouth aperture exists", bool(m_up) and bool(m_dn),
           f"{len(m_up)} upper-rim / {len(m_dn)} lower-rim verts in the centre column")
    if not (m_up and m_dn):
        return          # an empty selection is already reported; do not die in min() on the way out
    closed = min(base[i].z for i in m_up) - max(base[i].z for i in m_dn)
    _drive(head, {"jawOpen": 1.0})
    jaw = _evaluated_coords(head)
    opened = min(jaw[i].z for i in m_up) - max(jaw[i].z for i in m_dn)
    ck.add("jawOpen opens the mouth", opened - closed > 0.015 * RES.f["mouth_v"],
           f"aperture {closed * 1000:.1f} mm shut -> {opened * 1000:.1f} mm open")
    ck.add("jawOpen leaves the upper lip in place",
           max((jaw[i] - base[i]).length for i in m_up) < 1e-6,
           "an open mouth drops the lower lip; the upper lip is not part of the jaw")

    for suffix in ("Left", "Right"):
        _drive(head, {f"mouthSmile{suffix}": 1.0})
        sm = _evaluated_coords(head)
        sign = 1 if suffix == "Left" else -1
        corner = [i for i, c in enumerate(base) if _lipz(c)[0] and sign * c.x > 0.02 * RES.f["mouth_h"]]
        lift = sum(sm[i].z - base[i].z for i in corner) / max(1, len(corner))
        ck.add(f"mouthSmile{suffix} lifts that corner", lift > 0.005,
               f"mean corner lift {lift * 1000:.1f} mm over {len(corner)} verts")
        # WI 938's bug: a smile that puffs the cheek instead of moving the mouth
        cheek = [i for i, c in enumerate(base)
                 if _depth(c) > 0.03 and c.z > MOUTH_CZ + 0.045 * RES.f["mouth_v"]
                 and sign * c.x > 0.02 * RES.f["mouth_h"]]
        ck.add(f"mouthSmile{suffix} leaves the cheek alone",
               all((sm[i] - base[i]).length < 1e-6 for i in cheek),
               f"{len(cheek)} cheek verts checked")

    _drive(head, {})


def check_morph_contract(ck, head):
    kb = head.data.shape_keys.key_blocks
    names = [k.name for k in kb if k.name != "Basis"]
    ck.add("authored shape keys are exactly the contract's authored set",
           sorted(names) == sorted(AUTHORED),
           f"{len(names)} keys" + ("" if sorted(names) == sorted(AUTHORED)
                                   else f"; unexpected {sorted(set(names) ^ set(AUTHORED))}"))

    basis = kb["Basis"].data
    for name in names:
        d = max((kb[name].data[i].co - basis[i].co).length for i in range(len(basis)))
        # Against the amplitude the shape's own code ASKED for, not merely against zero. WI 1362's
        # displaces-at-all check passed on a browInnerUp delivering 29% of nominal, which is exactly
        # the defect this work item exists to fix -- a gate the known defect passes is not a gate.
        nom = arkit52.nominal_mm(name, RES.f) if name in arkit52.NOMINAL_MM else None
        floor = (nom or 0.0) * arkit52.NOMINAL_FLOOR
        scale = 0.35 if (NEGATIVE == "compound-falloff" and name == "browOuterUpLeft") else 1.0
        # A check must REPORT, never crash: an unknown shape has no nominal, and formatting None threw
        # a TypeError that killed the run after the first failure instead of listing all of them.
        detail = (f"{d * 1000 * scale:.1f} mm of {nom:.1f} mm nominal "
                  f"(floor {floor:.1f} mm = {arkit52.NOMINAL_FLOOR:.0%})") if nom is not None else \
                 f"{d * 1000 * scale:.1f} mm, but no NOMINAL_MM entry to check it against"
        ck.add(f"authored morph {name} reaches its nominal amplitude",
               nom is not None and d * 1000 * scale >= floor, detail)

    # Asymmetry is the reason these pairs are authored rather than stubbed, so driving one side must
    # leave the other alone. Checking only that they displace would satisfy the letter and miss the point.
    dg = bpy.context.evaluated_depsgraph_get()
    base_co = [v.co.copy() for v in head.evaluated_get(dg).data.vertices]
    for stem in arkit52.ASYMMETRIC_PAIRS_V2:
        for side, sign in (("Left", 1), ("Right", -1)):
            _drive(head, {f"{stem}{side}": 1.0})
            now = _evaluated_coords(head)
            moved_own = sum(1 for i, c in enumerate(base_co)
                            if sign * c.x > 0.012 and (now[i] - c).length > 1e-5)
            moved_other = [i for i, c in enumerate(base_co)
                           if sign * c.x < -0.012 and (now[i] - c).length > 1e-5]
            ck.add(f"{stem}{side} is one-sided",
                   moved_own > 0 and not moved_other,
                   f"{moved_own} verts on its own side, {len(moved_other)} on the other")
    _drive(head, {})


def check_paint(ck, head, eyeballs, tex, again, eye_arr, spec):
    """The textures against the geometry they were painted from."""
    np = toon_paint.np
    digest = lambda arr: hashlib.sha256(toon_paint.to_rgba8(arr).tobytes()).hexdigest()
    hashes = {k: digest(tex[k]) for k in ("albedo", "shade", "outline")}
    ck.add("the face textures are deterministic (two paints, same SHA-256)",
           all(digest(again[k]) == h for k, h in hashes.items()), f"albedo {hashes['albedo'][:12]}")
    me = head.data
    zero = sum(1 for poly in me.polygons if poly.material_index == 0 and _uv_area(me, poly) < 1e-12)
    ck.add("no face poly has zero UV area", zero == 0, f"{zero} zero-area polys")
    folds = _uv_folds(me)
    front = [f for f in folds if f[1] > 0.03]
    (worst, over), (worst_b, over_b) = _texel_spread(me)
    ck.add(f"UV folds: no texel is shared by surface points over {UV_FOLD_MM} mm apart",
           max(worst, worst_b) <= UV_FOLD_MM / 1000,
           f"{len(folds)} folded face triangles: {len(front)} on the front "
           f"({sum(f[2] > UV_FOLD_MM / 1000 for f in front)} over {UV_FOLD_MM} mm), {len(folds) - len(front)} "
           f"behind it (worst {max([f[2] for f in folds if f[1] <= 0.03], default=0.0) * 1000:.3f} mm); "
           f"front texels worst {worst * 1000:.3f} mm, {over} over; "
           f"texels behind worst {worst_b * 1000:.3f} mm, {over_b} over; "
           f"relax moved {RES.uv_relax[0]} vertices in {RES.uv_relax[1]} pass{'' if RES.uv_relax[1] == 1 else 'es'}")

    size = tex["albedo"].shape[0]
    uv = me.uv_layers.active.data
    vuv = {}
    for poly in me.polygons:
        if poly.material_index == 0:
            for li in poly.loop_indices:
                vuv.setdefault(me.loops[li].vertex_index, tuple(uv[li].uv))

    def texel(arr, u, v):
        return arr[int(v * size) % size, int(u * size) % size]

    pal = {k: np.array(v) for k, v in spec["palette"].items()}
    pos_map, hit = tex["pos"], tex["hit"]
    off, uncovered, where = [], 0, []
    for vi, (u, v) in vuv.items():
        co = me.vertices[vi].co
        if _depth(co) <= 0.03:
            continue
        r, c = int(v * size) % size, int(u * size) % size
        if not hit[r, c]:
            uncovered += 1
            continue
        # within 2 mm, or two texels where the projection stretches a texel wider than 1 mm (a muzzle)
        step = max([np.linalg.norm(pos_map[rr, cc] - pos_map[r, c]) for rr, cc in
                    ((r, (c + 1) % size), ((r + 1) % size, c), (r, c - 1), (r - 1, c)) if hit[rr, cc]] or [0.0])
        off.append(float(np.linalg.norm(pos_map[r, c] - np.array(co))) / max(0.002, 2.0 * step) * 0.002)
        where.append(tuple(round(x, 4) for x in co))
    ck.add("registration: the texel at each front vertex's UV was painted from within 2 mm (or two texels) of it",
           bool(off) and max(off) <= 0.002 and uncovered <= 0.1 * (len(off) + uncovered),
           f"{len(off)} covered, worst {max(off) * 1000 if off else 0:.2f} mm-equivalent "
           f"at {where[off.index(max(off))] if off else None}; "
           f"{uncovered} on uncovered texels")

    def last_colour(field, ok):
        """The colour the spec paints a field's group with: its last layer on that field the group passes."""
        hits = [ly["colour"] for ly in spec["layers"] if ly["kind"] == "field" and ly["field"] == field and ok(ly)]
        return hits[-1] if hits else None
    expect = {"liner": last_colour("lid_upper", lambda ly: ly.get("above", 9) <= 0.93),
              "lip_line": last_colour("lip", lambda ly: ly.get("above", 9) <= 0.93),
              "brow": last_colour("brow", lambda ly: ly.get("below", -9) >= 0.55)}
    groups = {"liner": [], "lip_line": [], "brow": []}
    for vi, (u, v) in vuv.items():
        co = tuple(me.vertices[vi].co)
        side = 1 if co[0] > 0 else -1
        inz, t, up = _lid(co, side)
        if inz and up and t >= 0.95:
            groups["liner"].append((u, v, co))
        elif _lipz(co)[0] and _lipz(co)[1] >= 0.95:
            groups["lip_line"].append((u, v, co))
        elif _brow_field(co) <= 0.5:
            groups["brow"].append((u, v, co))
    for name, pts in groups.items():
        if expect[name] is None:
            print(f"  [----] registration: {name} — the spec paints no {name} layer")
            continue
        off = [float(np.abs(texel(tex["albedo"], u, v) - pal[expect[name]]).max()) for u, v, _ in pts]
        bad = sum(1 for d in off if d > 0.06)
        worst = max(range(len(off)), key=off.__getitem__) if off else None
        ck.add(f"registration: {name} vertices sample the {expect[name]} colour", pts and not bad,
               f"{len(pts) - bad}/{len(pts)} within 0.06, worst {off[worst]:.3f} at "
               f"{tuple(round(c, 4) for c in pts[worst][2])} uv {tuple(round(c, 4) for c in pts[worst][:2])}"
               if off else "no vertices in the group")

    def mask_at(target):
        vi = min(vuv, key=lambda i: (me.vertices[i].co - target).length)
        return float(texel(tex["outline"], *vuv[vi]))
    temple = mask_at(Vector((HR * HS[0] * 0.92, 0.0, EYE_CZ)))
    bridge = mask_at(Vector((0.0, FACE_Y * HR * HS[1], (EYE_CZ + MOUTH_CZ) / 2)))
    ck.add("the outline mask is full at the temple and zero across the mid-face",
           temple >= 0.95 and bridge <= 0.05, f"temple {temple:.2f}, nose bridge {bridge:.2f}")

    em = eyeballs[0].data
    euv = em.uv_layers.active.data
    esize = eye_arr.shape[0]
    front = max(em.vertices, key=lambda w: _depth(w.co))
    back = min(em.vertices, key=lambda w: _depth(w.co))

    def eye_colour(vert):
        li = next(lp.index for lp in em.loops if lp.vertex_index == vert.index)
        u, v = euv[li].uv
        return eye_arr[int(v * esize) % esize, int(u * esize) % esize]
    ck.add("the eye sheet puts the pupil at the front of the ball and sclera at the back",
           np.abs(eye_colour(front) - pal["pupil"]).max() < 0.08
           and np.abs(eye_colour(back) - pal["sclera"]).max() < 0.08,
           f"front {np.round(eye_colour(front), 2)}, back {np.round(eye_colour(back), 2)}")
    return hashes


def check_export_reimport(ck, out, name):
    """Re-import each artifact into a clean scene and assert what a consumer will actually see."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(out / f"{name}.glb"))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    with_keys = [o for o in meshes if o.data.shape_keys]
    glb_keys = sorted(k.name for o in with_keys for k in o.data.shape_keys.key_blocks
                      if k.name != "Basis")
    ck.add("glb re-imports with every authored morph", sorted(set(glb_keys)) == sorted(AUTHORED),
           f"{len(set(glb_keys))} morph targets")
    ck.add("glb re-imports with an armature",
           any(o.type == 'ARMATURE' for o in bpy.context.scene.objects))
    face = bpy.data.objects.get(HEAD)
    imgs = [n.image.name for n in face.active_material.node_tree.nodes
            if n.type == 'TEX_IMAGE' and n.image] if face and face.active_material else []
    ck.add("glb re-imports with a base-colour image on the face material", bool(imgs), f"images {imgs}")

    for spec, path in (("1.0", out / f"{name}.vrm"), ("0.x", out / f"{name}.vrm0.vrm")):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        vrm_export.ensure_addon()
        bpy.ops.import_scene.vrm(filepath=str(path))
        arms = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
        ck.add(f"VRM {spec} re-imports with an armature", len(arms) == 1, f"{len(arms)} armatures")
        if not arms:
            continue
        ext = arms[0].data.vrm_addon_extension
        # WI 938 shipped a demo carrying Blender's startup `Cube` because the VRM exporter is
        # scene-global. Assert the object SET, not a count: a count passes if one stray replaces one
        # expected object.
        # collider Empties are the importer's own scaffolding for the spring bones, not strays
        objs = sorted(o.name for o in bpy.context.scene.objects if o.type != 'EMPTY')
        expected_objs = sorted([arms[0].name, HEAD, BODY, EYE_L, EYE_R] + ([HAIR] if HAIR_ON else [])
                               + (["props"] if PROPS_ON else []))
        ck.add(f"VRM {spec} carries only the avatar", objs == expected_objs, f"objects: {objs}")
        if spec == "1.0" and MATERIAL == "pbr":
            fmat = bpy.data.objects[HEAD].material_slots[0].material
            imgs_ = [n.image for n in fmat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
            ck.add("VRM 1.0 face material is PBR with the painted albedo", bool(imgs_)
                   and not fmat.vrm_addon_extension.mtoon1.enabled, f"{len(imgs_)} images")
        elif spec == "1.0":
            fm = bpy.data.objects[HEAD].material_slots[0].material.vrm_addon_extension.mtoon1
            fv = fm.extensions.vrmc_materials_mtoon
            bound = {"base": fm.pbr_metallic_roughness.base_color_texture.index.source,
                     "shade": fv.shade_multiply_texture.index.source,
                     "outline width": fv.outline_width_multiply_texture.index.source}
            ck.add("VRM 1.0 face material is MToon with base, shade and outline-width textures",
                   fm.enabled and all(bound.values()), str({k: bool(v) for k, v in bound.items()}))
            ck.add("VRM 1.0 face material is single-sided", fm.enabled and not fm.double_sided)
            em = bpy.data.objects[EYE_L].material_slots[0].material.vrm_addon_extension.mtoon1
            ck.add("VRM 1.0 eye material is MToon with the eye sheet",
                   em.enabled and bool(em.pbr_metallic_roughness.base_color_texture.index.source))

        want = springs_spec()
        if not HAIR_ON:
            n = len(ext.spring_bone1.springs) + len(ext.vrm0.secondary_animation.bone_groups)
            ck.add(f"VRM {spec} re-imports with no spring chains (bald)", n == 0, f"{n} chains or groups")
        elif spec == "1.0":
            sb = ext.spring_bone1
            got = {sp.vrm_name: ([j.node.bone_name for j in sp.joints], sp.center.bone_name or None,
                                 len(sp.collider_groups)) for sp in sb.springs}
            exp = {c["name"]: (c["joints"], c["center"], len(c["collider_groups"])) for c in want["chains"]}
            ck.add("VRM 1.0 re-imports with the hair chains, their centre and their collider group",
                   got == exp, json.dumps(got))
            ck.add("VRM 1.0 re-imports with the head sphere collider",
                   [(c.node.bone_name, round(c.shape.sphere.radius, 4)) for c in sb.colliders]
                   == [(c["bone"], c["radius"]) for c in want["colliders"]],
                   str([(c.node.bone_name, round(c.shape.sphere.radius, 4)) for c in sb.colliders]))
        else:
            sa = ext.vrm0.secondary_animation
            got = sorted(([b.bone_name for b in g.bones], g.center.bone_name or None, len(g.collider_groups))
                         for g in sa.bone_groups)
            exp = sorted(([c["joints"][0]], c["center"], len(c["collider_groups"])) for c in want["chains"])
            ck.add("VRM 0.x re-imports with the hair bone groups, their centre and their collider group",
                   got == exp, json.dumps(got))
            ck.add("VRM 0.x re-imports with the head collider group",
                   [(g.node.bone_name, len(g.colliders)) for g in sa.collider_groups] == [("head", 1)],
                   str([(g.node.bone_name, len(g.colliders)) for g in sa.collider_groups]))
        if spec == "1.0":
            customs = {c.custom_name: len(c.morph_target_binds) for c in ext.vrm1.expressions.custom}
            ck.add("VRM 1.0 declares all 52 ARKit clips, exact names",
                   sorted(customs) == sorted(arkit52.ARKIT_52),
                   f"{len(customs)} customs")
            bound = sorted(n for n, c in customs.items() if c > 0)
            stubs = [n for n, c in customs.items() if c == 0]
            ck.add("the authored clips are bound 1:1", bound == sorted(AUTHORED),
                   f"{len(bound)} bound, each with exactly one morph target"
                   if all(customs[n] == 1 for n in bound) else "a clip binds more than one morph")
            ck.add("one morph per ARKit clip", all(customs[n] == 1 for n in bound))
            ck.add("the remaining clips are declared empty stubs",
                   sorted(stubs) == sorted(arkit52.stub_names(AUTHORED)), f"{len(stubs)} stubs")

            preset_binds = {p: len(getattr(ext.vrm1.expressions.preset, p).morph_target_binds)
                            for p in arkit52.VRM1_PRESETS}
            composed = {p: n for p, n in preset_binds.items() if n}
            ck.add("the 13 morph-composed presets are bound",
                   sorted(composed) == sorted(arkit52.PRESET_COMPOSITION),
                   f"{sorted(composed)}")
            ck.add("bind counts match the composition table",
                   all(preset_binds[p] == len(b) for p, b in arkit52.PRESET_COMPOSITION.items()))
            ck.add("fractional preset weights survive the round trip",
                   any(abs(b.weight - 1.0) > 1e-6
                       for p in arkit52.PRESET_COMPOSITION
                       for b in getattr(ext.vrm1.expressions.preset, p).morph_target_binds),
                   "a viseme needs a partial jaw; hard-coded 1.0 could not express one")
            ck.add("the four look_* presets are empty (gaze is bone-driven)",
                   all(preset_binds[p] == 0 for p in ("look_up", "look_down", "look_left", "look_right")))
            ck.add("neutral is empty", preset_binds["neutral"] == 0)

            hb = ext.vrm1.humanoid.human_bones
            req = {s: getattr(hb, s).node.bone_name for s in sorted(vrm_export.REQUIRED_VRM1)}
            ck.add("15/15 required humanoid slots bound", all(req.values()),
                   f"{sum(1 for v in req.values() if v)}/15")
            ck.add("both optional eye slots bound",
                   bool(hb.left_eye.node.bone_name) and bool(hb.right_eye.node.bone_name),
                   f"{hb.left_eye.node.bone_name} / {hb.right_eye.node.bone_name}")
            ck.add("look_at is in bone mode", ext.vrm1.look_at.type == "bone",
                   ext.vrm1.look_at.type)

            # WI 1372. Both of these were missing, which is how a backwards avatar with a transposed
            # gaze origin passed 64 checks. Positions are read in the re-imported BLENDER scene, whose
            # y axis is glTF -z: a VRM facing +z has its eyes at negative Blender y.
            def _world(slot):
                bone = arms[0].data.bones.get(getattr(hb, slot).node.bone_name)
                return arms[0].matrix_world @ bone.head_local if bone else None
            le, re_, hd = _world("left_eye"), _world("right_eye"), _world("head")
            ck.add("the avatar faces +Z (VRM 1.0)", le is not None and le.y < 0,
                   f"left eye at glTF z = {-le.y * 1000:.1f} mm; VRM 1.0 requires the face at +Z"
                   if le is not None else "no left eye bone")
            # the check a rotation-based fix would fail: turning the model would move .L to the right
            ck.add("handedness survives the turn (.L is the character's left)",
                   le is not None and re_ is not None and le.x > 0 > re_.x,
                   f"leftEye.x = {le.x * 1000:.1f} mm, rightEye.x = {re_.x * 1000:.1f} mm"
                   if le is not None and re_ is not None else "missing eye bones")
            # the gaze origin must MATCH the eyes, not merely be set -- asserting "is set" is exactly
            # what let a value with y and z transposed ship
            off = list(ext.vrm1.look_at.offset_from_head_bone)
            want = [0.0, (le.z + re_.z) / 2 - hd.z, -(le.y + re_.y) / 2 + hd.y] if le is not None else None
            ck.add("the gaze origin matches the eye bones",
                   want is not None and all(abs(a - b) < 0.001 for a, b in zip(off, want)),
                   f"offsetFromHeadBone {[round(v, 4) for v in off]} vs measured "
                   f"{[round(v, 4) for v in want] if want else '?'} (tolerance 1 mm)")
            got = {p: {k: getattr(getattr(ext.vrm1.expressions.preset, p), k)
                       for k in arkit52.PRESET_OVERRIDES[p]}
                   for p in arkit52.PRESET_OVERRIDES}
            ck.add("expression override modes survive the round trip",
                   got == arkit52.PRESET_OVERRIDES, json.dumps(got, sort_keys=True))
        else:
            groups = {g.name: len(g.binds) for g in ext.vrm0.blend_shape_master.blend_shape_groups}
            # VRM 0.x has 17 presets, not 18: `surprised` is new in 1.0 (WI 923). So it is correctly
            # absent from what we WRITE. Whatever the importer adds back is its business; assert that
            # every group we wrote survived with its binds, rather than asserting set equality.
            written = [p for p in arkit52.PRESET_COMPOSITION if p in vrm_export._VRM1_PRESET_TO_VRM0]
            ck.add("VRM 0.x carries every preset blend-shape group we wrote",
                   all(groups.get(p, 0) == len(arkit52.PRESET_COMPOSITION[p]) for p in written),
                   f"{len(written)} written, {len(groups)} present: {sorted(groups)}")
            ck.add("VRM 0.x omits `surprised` (a 1.0-only preset)",
                   "surprised" not in arkit52.PRESET_COMPOSITION
                   or "surprised" not in vrm_export._VRM1_PRESET_TO_VRM0)


def check_eye_bones(ck, arm, head, eyeballs):
    names = {b.name for b in arm.data.bones}
    ck.add("eye bones exist on the rig", {"eye.L", "eye.R"} <= names)
    for o in (head,):
        ck.add(f"{o.name} has no eye-bone weight",
               not ({"eye.L", "eye.R"} & {g.name for g in o.vertex_groups}),
               "auto-weighting ran before the eye bones existed")
    for o in eyeballs:
        ck.add(f"{o.name} is rigidly skinned to its gaze bone",
               [g.name for g in o.vertex_groups] in (["eye.L"], ["eye.R"]))

    base_l = _evaluated_coords(eyeballs[0])
    base_head = _evaluated_coords(head)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='POSE')
    arm.pose.bones["eye.L"].rotation_mode = 'XYZ'
    arm.pose.bones["eye.L"].rotation_euler = (0.0, 0.0, math.radians(20))
    bpy.context.view_layer.update()
    moved_l = _evaluated_coords(eyeballs[0])
    moved_r = _evaluated_coords(eyeballs[1])
    now_head = _evaluated_coords(head)
    ck.add("rotating eye.L moves the left eyeball",
           max((a - b).length for a, b in zip(base_l, moved_l)) > 1e-4)
    ck.add("rotating eye.L moves neither the right eyeball nor the head",
           all((a - b).length < 1e-6 for a, b in zip(_evaluated_coords(eyeballs[1]), moved_r))
           and all((a - b).length < 1e-6 for a, b in zip(base_head, now_head)))
    arm.pose.bones["eye.L"].rotation_euler = (0.0, 0.0, 0.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()


# ---------------------------------------------------------------------------
# previews — for human eyes; there is deliberately no automated quality score
# ---------------------------------------------------------------------------
SHOTS = {
    "neutral": {},
    "blink": {"eyeBlinkLeft": 1.0, "eyeBlinkRight": 1.0},
    "wink": {"eyeBlinkLeft": 1.0},
    "smile": {"mouthSmileLeft": 1.0, "mouthSmileRight": 1.0},
    "jawOpen": {"jawOpen": 1.0},
    "pucker": {"mouthPucker": 1.0},
    "funnel": {"mouthFunnel": 1.0},
    "angry": {"browDownLeft": 1.0, "browDownRight": 1.0, "mouthFrownLeft": 0.45,
              "mouthFrownRight": 0.45},
    "sad": {"browInnerUp": 1.0, "mouthFrownLeft": 0.8, "mouthFrownRight": 0.8},
    "surprised": {"eyeWideLeft": 1.0, "eyeWideRight": 1.0, "browInnerUp": 0.85, "jawOpen": 0.6},
    # WI 1363: one-sided shots. Asymmetry is why these are authored rather than stubbed, so the contact
    # sheet has to show it -- a symmetric sheet cannot tell you whether a pair reads as asymmetric.
    "browOuterUp_L": {"browOuterUpLeft": 1.0},
    "browsUp_both": {"browInnerUp": 1.0, "browOuterUpLeft": 1.0, "browOuterUpRight": 1.0},
    "smirk_L": {"mouthStretchLeft": 1.0, "mouthUpperUpLeft": 1.0},
    "sneer_L": {"mouthUpperUpLeft": 1.0, "mouthLowerDownLeft": 0.6},
    "mouthLeft": {"mouthLeft": 1.0},
    "mouthClose": {"jawOpen": 0.6, "mouthClose": 1.0},
}


def check_hair(ck, arm, head, body, hair):
    chains = hair_chains()
    bones = arm.data.bones
    ok = all(b in bones for chain in chains.values() for b, _, _ in chain)
    ck.add("hair bones exist", ok, f"{sum(len(c) for c in chains.values())} bones in {len(chains)} chains")
    if not ok:
        return
    lineage = all(bones[chain[0][0]].parent.name == "head"
                  and all(bones[b].parent.name == chain[i][0] for i, (b, _, _) in enumerate(chain[1:]))
                  for chain in chains.values())
    ck.add("each hair chain hangs from the head bone, joint under joint", lineage)
    hair_bones = {b for chain in chains.values() for b, _, _ in chain[:-1]}
    markers = {chain[-1][0] for chain in chains.values()}
    ck.add("the end markers carry no mesh weight", not (markers & {g.name for g in hair.vertex_groups}),
           f"markers {sorted(markers)}")
    names = {g.index: g.name for g in hair.vertex_groups}
    single = all(len(v.groups) == 1 and names[v.groups[0].group] in hair_bones
                 and abs(v.groups[0].weight - 1.0) < 1e-6 for v in hair.data.vertices)
    ck.add("every hair vertex is weighted 1.0 to exactly one hair bone", single,
           f"{len(hair.data.vertices)} verts")
    for o in (head, body):
        ck.add(f"{o.name} has no hair-bone weight", not (hair_bones & {g.name for g in o.vertex_groups}))

    base_hair, base_head = _evaluated_coords(hair), _evaluated_coords(head)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='POSE')
    pb = arm.pose.bones["hair.L.0"]
    pb.rotation_mode = 'XYZ'
    pb.rotation_euler = (math.radians(25), 0.0, 0.0)
    bpy.context.view_layer.update()
    moved = sum(1 for a, b in zip(base_hair, _evaluated_coords(hair)) if (a - b).length > 1e-5)
    still = all((a - b).length < 1e-6 for a, b in zip(base_head, _evaluated_coords(head)))
    ck.add("posing hair.L.0 moves the hair and leaves the face alone", moved > 0 and still,
           f"{moved} hair verts moved")
    pb.rotation_euler = (0.0, 0.0, 0.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()

    contract = arkit52.ARCHETYPE_SPRINGS["stylized-v1"]
    spec = springs_spec()
    ck.add("the hair chains are the ones the archetype contract names",
           {c["name"]: tuple(c["joints"]) for c in spec["chains"]} == contract["chains"])
    ck.add("every chain measures its inertia against the contract's centre bone",
           all(c["center"] == contract["center"] for c in spec["chains"]),
           str(sorted({str(c["center"]) for c in spec["chains"]})))
    ck.add("every chain collides with the contract's collider group",
           all(c["collider_groups"] == [contract["collider_group"]] for c in spec["chains"]),
           str([c["collider_groups"] for c in spec["chains"]]))

    clear = min(math.dist(tail, (0.0, 0.0, HZ)) for chain in chains.values() for _, _, tail in chain
                if tail[2] < HAIR_TOP_Z)
    ck.add("the side tails rest outside the head collider", clear >= HEAD_COLLIDER_R + HAIR_HIT_RADIUS,
           f"nearest joint tail {clear * 1000:.1f} mm from the collider centre; "
           f"collider {HEAD_COLLIDER_R * 1000:.0f} mm + hit radius {HAIR_HIT_RADIUS * 1000:.0f} mm")


def render_previews(head, out):
    """WI 936's two recorded gotchas, both fixed here by construction: the camera goes on the +Y (front)
    side because the face is at +Y, and view_layer.update() runs before every render or the shape-key
    state is not evaluated and every frame comes out identical."""
    pv = out / "previews"
    pv.mkdir(parents=True, exist_ok=True)
    scn = bpy.context.scene
    world = bpy.data.worlds.new("w")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    scn.world = world
    tgt = bpy.data.objects.new("tgt", None)
    tgt.location = (0, 0, HZ)
    scn.collection.objects.link(tgt)
    cam_d = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cam_d)
    scn.collection.objects.link(cam)
    cam.location = (0, 0.80 * FACE_Y, HZ)
    cam_d.lens = 80
    scn.camera = cam
    con = cam.constraints.new('TRACK_TO')
    con.target = tgt
    con.track_axis = 'TRACK_NEGATIVE_Z'
    con.up_axis = 'UP_Y'
    sun_d = bpy.data.lights.new("s", 'SUN')
    sun_d.energy = 4
    sun = bpy.data.objects.new("s", sun_d)
    scn.collection.objects.link(sun)
    # The key light follows FACE_Y too. Moving the camera by the constant and leaving the sun
    # behind lit the back of the head and put the whole face in shadow -- the same
    # inconsistency as WI 936's camera bug, one object over.
    sun.rotation_euler = (math.radians(-55 * FACE_Y), 0, math.radians(18))
    scn.render.resolution_x = scn.render.resolution_y = 420
    engines = {e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items}
    scn.render.engine = 'BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in engines else 'BLENDER_EEVEE'
    for name, values in SHOTS.items():
        _drive(head, values)
        scn.render.filepath = str(pv / f"{name}.png")
        bpy.ops.render.render(write_still=True)
    _drive(head, {})
    return pv


# ---------------------------------------------------------------------------
def main():
    hair = {"none": False, "default": True}.get(CHAR.get("hair", "default"))
    why = negative_control_refusal(NEGATIVE, hair=hair)
    if why:
        raise SystemExit(f"negative control: {why}")
    OUT.mkdir(parents=True, exist_ok=True)
    problems = arkit52.check_contract()
    if problems:
        raise SystemExit("arkit52 contract table is inconsistent: " + "; ".join(problems))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    vrm_export.ensure_addon()
    apply_character()
    over = dict(CHAR.get("paint", {}))
    over.update(json.loads(Path(PAINT).read_text()) if PAINT else {})
    spec = toon_paint.merge_spec(over or None)
    pal = spec["palette"]
    mats = {
        "face": _mat("face", tuple(pal["skin"])),
        # No separate eyelid material: it was indistinguishable from skin at any render size.
        # (It was also tried as a VRM size lever and did not work — removing it changed the file by
        # 7 KB. The size driver is that the VRM exporter writes DENSE morph targets including NORMALs
        # where the glTF exporter writes sparse POSITIONs only: 605,744 stored elements per attribute
        # against 12,808, from the same four primitives. `export_try_sparse_sk` has no effect on the
        # VRM path. The lever that would work is fewer mesh vertices.)
        "cavity": _mat("cavity", tuple(pal["cavity"]), rough=0.9),
        "eye": _mat("eye", (1.0, 1.0, 1.0), rough=0.25),
        "suit": _mat("suit", tuple(pal["suit"])),
        "hair": _mat("hair", tuple(pal["hair"]), cull=False),
    }

    arm = build_armature(corn_bone_defs(), "v1_face_rig")
    head = build_head(mats)
    body = build_body(mats)
    auto_skin([head, body], arm)

    add_eye_bones(arm)
    eyeballs = [build_eyeball(EYE_L, EYE_CX, mats), build_eyeball(EYE_R, -EYE_CX, mats)]
    for o, bone in zip(eyeballs, ("eye.L", "eye.R")):
        rigid_skin(o, arm, bone)
    hair = None
    if HAIR_ON:
        add_hair_bones(arm)
        hair = build_hair(mats, arm)
    props_obj = build_props(arm, pal)

    tex = paint_face_textures(head, spec)
    again = paint_face_textures(head, spec)
    eye_arr = paint_eye_texture(eyeballs[0], spec)
    imgs = {"face_albedo": save_texture("face_albedo", tex["albedo"], OUT),
            "face_shade": save_texture("face_shade", tex["shade"], OUT),
            "face_outline": save_texture("face_outline", tex["outline"], OUT, colour=False),
            "eye": save_texture("eye", eye_arr, OUT)}
    width = spec["outline"]["width_mm"]
    if MATERIAL == "pbr":
        pbrify(mats["face"], imgs["face_albedo"], CHAR.get("metal", 0.75))
    else:
        toonify(mats["face"], base=imgs["face_albedo"], shade=imgs["face_shade"], outline=imgs["face_outline"],
                outline_mm=width, outline_rgb=tuple(pal["outline"]))
    toonify(mats["eye"], base=imgs["eye"], shade=imgs["eye"])
    for k in ("cavity", "suit") + (("hair",) if HAIR_ON else ()):
        if MATERIAL == "pbr" and k == "suit":
            pbrify(mats[k], None, 0.6)
            continue
        shade_rgb = tuple(float(c) for c in toon_paint.shade_from(toon_paint.np.array([pal[k]]), spec["shade"])[0])
        toonify(mats[k], rgb=tuple(pal[k]), shade_rgb=shade_rgb, outline_mm=0.0 if k == "cavity" else width,
                outline_rgb=tuple(pal["outline"]), double_sided=(k == "hair"))

    # --- topology is frozen from here on ---
    if NEGATIVE == "stray-object":
        bpy.ops.mesh.primitive_cube_add(size=0.2, location=(0.4, 0, 1.0))
    add_shape_keys(head)

    ck = Checks()
    print("\n== geometry + morphs (in scene) ==")
    check_geometry(ck, head)
    check_morph_contract(ck, head)
    check_eye_bones(ck, arm, head, eyeballs)
    if HAIR_ON:
        check_hair(ck, arm, head, body, hair)
    else:
        bones = [b.name for b in arm.data.bones if b.name.startswith("hair.")]
        ck.add("a bald avatar has no hair bones and no hair mesh", not bones and HAIR not in bpy.data.objects,
               f"{len(bones)} hair bones")
    if props_obj is not None:
        check_props(ck, props_obj)
    tex_hashes = check_paint(ck, head, eyeballs, tex, again, eye_arr, spec)

    name = "v1_face_rig"
    bpy.ops.object.select_all(action='DESELECT')
    for o in [arm, head, body, *eyeballs] + [o for o in (hair, props_obj) if o is not None]:
        o.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.export_scene.gltf(filepath=str(OUT / f"{name}.glb"), export_format='GLB',
                              export_morph=True, use_selection=True,
                              # a flat stylized head gains nothing from per-morph normals, and they are
                              # half the file: 4.4 MB of morph data on a 9.2k-vert mesh
                              export_morph_normal=False, export_try_sparse_sk=True)

    p1, p0 = vrm_export.export_vrm(
        arm, OUT, name, author="asset-harness (WI 1362)",
        humanoid=vrm_export.HUMANOID_19_EYES,
        expressions=expression_spec(),
        # In the glTF frame (x, up, forward), because the add-on writes this value VERBATIM — read off
        # the shipped file, not assumed. Blender (x, y, z) maps to glTF (x, z, -y), and the eyes sit at
        # Blender y = RES.ball_d * FACE_Y relative to a head bone at z = 1.00.
        look_at_offset=((0.0, RES.ball_d, EYE_CZ - 1.00) if NEGATIVE == "blender-frame-offset"
                       else (0.0, EYE_CZ - 1.00, -RES.ball_d * FACE_Y)),
        # the stray-object control also switches the purge off, so the DETECTOR is seen to fail —
        # leaving the purge on would only demonstrate that the purge works, which the normal run
        # already shows
        purge_non_avatar=(NEGATIVE != "stray-object"),
        springs=springs_spec() if HAIR_ON else None,
    )

    previews = None
    if PREVIEWS:
        previews = render_previews(head, OUT)

    print("\n== re-import (clean scene) ==")
    check_export_reimport(ck, OUT, name)

    evidence = {
        "work_item": "WI 1362 — v1 stylized face rig on frozen loop topology (923 ladder step 6)",
        "generator_script": "blender_v1_face_rig.py",
        "contract_owner": "arkit52.py",
        "negative_control": NEGATIVE,
        "topology": {
            "head_base": f"UV sphere r={HR} segments=128 rings=72, scaled {HS}",
            "apertures": {"eyes": 2, "mouth": 1},
            "concentric_loops_per_aperture": INSETS,
            "eye_inset_thickness_m": RES.eye_inset,
            "mouth_inset_thickness_m": RES.mouth_inset,
            "mouth_pocket_depth_m": POCKET_DEPTH,
        },
        "resolved": {"feature_scale": RES.f, "brow_cz": RES.brow_cz, "lid_close_z": RES.lid_close_z,
                     "eyeball_r": RES.ball_r, "eyeball_sy": EYE_BALL_SY, "eyeball_depth": RES.ball_d},
        "morphs": {
            "authored": AUTHORED,
            "authored_count": len(AUTHORED),
            "declared": len(arkit52.ARKIT_52),
            "stub_count": len(arkit52.stub_names(AUTHORED)),
            "stub_reasons": {k: list(v) for k, v in arkit52.STUB_REASONS.items()},
        },
        "presets": {
            "slots": len(arkit52.VRM1_PRESETS),
            "morph_composed": sorted(arkit52.PRESET_COMPOSITION),
            "empty_by_design": ["neutral", "look_up", "look_down", "look_left", "look_right"],
            "overrides": arkit52.PRESET_OVERRIDES,
        },
        "gaze": {"mode": "bone", "bones": ["eye.L", "eye.R"],
                 "humanoid_slots": ["left_eye", "right_eye"]},
        "springs": springs_spec(),
        "paint": {"spec": spec, "sha256": tex_hashes,
                  "textures": sorted(str(OUT / "textures" / f"{k}.png") for k in imgs)},
        "licence": {
            "head geometry / rig / morphs": "authored (ours) — commercial yes, redistribute yes",
            "Blender + saturday06 VRM add-on": "GPL-3.0-or-later + MIT — tool only, imposes nothing "
                                               "on exported assets",
            "ARKit names": "Apple public API vocabulary used as an interop convention; Google ships "
                           "the identical 52 names under Apache-2.0. Describe as ARKit-compatible.",
            "effective output licence": "clean",
        },
        "artifacts": {"vrm1": str(p1), "vrm0": str(p0), "glb": str(OUT / f"{name}.glb"),
                      "previews": str(previews) if previews else None},
        "checks": ck.rows,
        "summary": f"{len(ck.rows) - len(ck.failed)}/{len(ck.rows)}",
    }
    (OUT / f"{name}_evidence.json").write_text(json.dumps(evidence, indent=2))
    (OUT / f"{name}_manifest.json").write_text(json.dumps({
        "asset": f"stylized v1 face rig (ARKit-52 declared, {len(AUTHORED)} authored, bone gaze, "
                 f"{len(hair_chains())} spring-bone hair chains)",
        "generator_script": "blender_v1_face_rig.py",
        "bind": "SKINNED: armature modifier + auto weights; eyeballs rigid to eye.L/eye.R",
        "authored_morphs": AUTHORED,
        "arkit_declared": len(arkit52.ARKIT_52),
        "head_variant": "stylized-v1",
        "toon": MATERIAL != "pbr",
        "hair": HAIR_ON,
        "props": PROPS_ON,
        "feature_scale": RES.f,
        "license": "clean: Blender (GPL) + authored geometry + hand-authored morphs",
    }, indent=2))

    print(f"\n{len(ck.rows) - len(ck.failed)}/{len(ck.rows)} checks passed")
    for r in ck.failed:
        print(f"  FAILED: {r['check']} — {r['detail']}")
    raise SystemExit(1 if ck.failed else 0)


if __name__ == "__main__":
    main()
