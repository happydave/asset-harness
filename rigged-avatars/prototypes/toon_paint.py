"""Toon textures for the stylized head, painted from its own geometry: the face albedo, its shade map,
the outline-width mask and the eye sheet. numpy only, no `bpy`, so the maths runs under any Python that has
numpy; on `ai2` that is Blender's bundled one:

    ~/blender-4.2/blender -b --python-expr "import sys; sys.path.insert(0, '.'); import toon_paint; toon_paint.self_test()"

The face is painted in 3D and stored through the UVs. Each texel carries the rest-pose position of the surface
it covers (`rasterize`), and every feature is a scalar field over that position, supplied by the generator
from the same functions that place the morphs. Paint and morph cannot disagree about where a lid is.

Arrays are (rows, cols, channels) with row 0 at v = 0, the bottom of the image, which is the order Blender's
`Image.pixels` uses.
"""
import json
import math
import re

import numpy as np

# The default face: a plain stylized human. A character spec replaces any part of it.
DEFAULT_SPEC = {
    "size": 2048,
    "palette": {
        "skin": [0.96, 0.80, 0.68], "blush": [0.95, 0.55, 0.55], "brow": [0.30, 0.19, 0.12],
        "liner": [0.16, 0.09, 0.07], "lid_lower": [0.55, 0.36, 0.30], "lip": [0.86, 0.47, 0.47],
        "lip_line": [0.55, 0.22, 0.24], "nose": [0.84, 0.62, 0.52],
        "iris": [0.22, 0.42, 0.72], "sclera": [0.97, 0.97, 0.98], "pupil": [0.05, 0.05, 0.08],
        "highlight": [1.0, 1.0, 1.0], "outline": [0.32, 0.20, 0.16],
        "cavity": [0.25, 0.06, 0.07], "suit": [0.30, 0.42, 0.66], "hair": [0.36, 0.22, 0.13],
    },
    # Painted in order. `field` layers threshold a generator field; `ellipse` layers are shapes placed by
    # landmark expressions (EYE_CX, MOUTH_CZ, ... in metres), mirrored across the midline when asked.
    "layers": [
        {"kind": "ellipse", "colour": "blush", "alpha": 0.35, "x": "EYE_CX + 0.012", "z": "EYE_CZ - EYE_AZ - 0.022",
         "ax": 0.030, "az": 0.016, "mirror": True, "soft": 0.9},
        {"kind": "field", "field": "brow", "below": 0.62, "soft": 0.10, "colour": "brow"},
        {"kind": "field", "field": "lid_upper", "above": 0.90, "soft": 0.04, "colour": "liner"},
        {"kind": "field", "field": "lid_lower", "above": 0.95, "soft": 0.03, "colour": "lid_lower"},
        {"kind": "field", "field": "lip", "above": 0.35, "soft": 0.06, "colour": "lip"},
        {"kind": "field", "field": "lip", "above": 0.88, "soft": 0.05, "colour": "lip_line"},
        {"kind": "ellipse", "colour": "nose", "alpha": 0.9, "x": "0.0", "z": "(EYE_CZ + MOUTH_CZ) / 2 - 0.004",
         "ax": 0.007, "az": 0.004, "mirror": False, "soft": 0.5},
    ],
    "shade": {"value": 0.78, "saturation": 1.2, "hue_deg": -15.0},
    "eye": {"pupil": 0.42, "ring": 0.86, "ring_dark": 0.55, "gradient": 0.35,
            "highlights": [[0.42, -0.36, 0.20], [-0.30, 0.38, 0.09]]},
    "outline": {"width_mm": 2.5},
}

_EXPR = re.compile(r"^[A-Z_0-9.+\-*/() ]+$")


def merge_spec(override):
    """DEFAULT_SPEC with `override` laid over it. `layers` replaces the list whole; dicts merge by key, and a
    key the default does not have is refused, so a typo stops the build instead of painting nothing."""
    spec = json.loads(json.dumps(DEFAULT_SPEC))
    for key, val in (override or {}).items():
        if key not in spec:
            raise SystemExit(f"paint spec: unknown key {key!r}")
        if isinstance(spec[key], dict) and key != "palette":
            for k, v in val.items():
                if k not in spec[key]:
                    raise SystemExit(f"paint spec: unknown key {key}.{k}")
                spec[key][k] = v
        elif key == "palette":
            spec[key].update(val)
        else:
            spec[key] = val
    for layer in spec["layers"]:
        if layer.get("kind") not in ("field", "ellipse", "grid"):
            raise SystemExit(f"paint spec: unknown layer kind {layer.get('kind')!r}")
        colours = [layer[k] for k in ("cell", "groove", "shine", "rivet") if k in layer] \
            if layer["kind"] == "grid" else [layer["colour"]]
        for c in colours:
            if c not in spec["palette"]:
                raise SystemExit(f"paint spec: layer colour {c!r} is not in the palette")
    return spec


def landmark(expr, marks):
    """A number, or an arithmetic expression over the generator's landmark names."""
    if isinstance(expr, (int, float)):
        return float(expr)
    if not _EXPR.match(expr):
        raise SystemExit(f"paint spec: {expr!r} is not a landmark expression")
    try:
        return float(eval(expr, {"__builtins__": {}}, dict(marks)))
    except NameError as err:
        raise SystemExit(f"paint spec: {expr!r}: {err}")


# ---------------------------------------------------------------------------------------------------------
def rasterize(tri_uv, tri_pos, size):
    """Texel-centre rasterization of triangles in UV space. Returns (positions (size, size, 3), covered mask).
    UVs beyond 1 wrap, which is how a poly shifted across the seam lands on both edges."""
    pos = np.zeros((size, size, 3), np.float64)
    hit = np.zeros((size, size), bool)
    for uv, p in zip(tri_uv, tri_pos):
        px = uv * size
        x0, y0 = np.floor(px.min(0)).astype(int)
        x1, y1 = np.ceil(px.max(0)).astype(int)
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = px
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        w0 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
        w1 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        cols = (np.floor(xs[inside]).astype(int)) % size
        rows = (np.floor(ys[inside]).astype(int)) % size
        pos[rows, cols] = (w0[inside, None] * p[0] + w1[inside, None] * p[1] + w2[inside, None] * p[2])
        hit[rows, cols] = True
    return pos, hit


def _smooth(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _field_values(pos, hit, fn, box):
    """`fn` at every covered texel inside the 3D box ((x0, x1), (z0, z1)); 0 elsewhere."""
    (x0, x1), (z0, z1) = box
    sel = hit & (pos[..., 0] >= x0) & (pos[..., 0] <= x1) & (pos[..., 2] >= z0) & (pos[..., 2] <= z1)
    out = np.zeros(hit.shape)
    pts = pos[sel]
    out[sel] = np.fromiter((fn((p[0], p[1], p[2])) for p in pts), float, count=len(pts))
    return out


def paint_face(pos, hit, spec, fields, marks, depth):
    """Albedo (size, size, 3) in [0, 1]. `fields` maps a field name to (fn, box, outside) where `outside` is
    the value the field takes off its box; `depth(pos)` gives how far toward the front each texel is."""
    pal = {k: np.array(v, np.float64) for k, v in spec["palette"].items()}
    img = np.empty(hit.shape + (3,))
    img[:] = pal["skin"]
    front = depth(pos) > 0.03
    cache = {}
    for layer in spec["layers"]:
        if layer["kind"] == "grid":
            img = np.where(hit[..., None], _grid(pos, layer, pal, marks, depth), img)
            continue
        colour = pal[layer["colour"]]
        if layer["kind"] == "field":
            name = layer["field"]
            if name not in fields:
                raise SystemExit(f"paint spec: unknown field {name!r}; known {sorted(fields)}")
            if name not in cache:
                fn, box, outside = fields[name]
                vals = _field_values(pos, hit, fn, box)
                (x0, x1), (z0, z1) = box
                inbox = hit & (pos[..., 0] >= x0) & (pos[..., 0] <= x1) & (pos[..., 2] >= z0) & (pos[..., 2] <= z1)
                vals[~inbox] = outside
                cache[name] = vals
            v, s = cache[name], layer["soft"]
            if "above" in layer:
                a = _smooth(layer["above"] - s / 2, layer["above"] + s / 2, v)
            else:
                a = 1.0 - _smooth(layer["below"] - s / 2, layer["below"] + s / 2, v)
        else:
            cx, cz = landmark(layer["x"], marks), landmark(layer["z"], marks)
            ax, az = landmark(layer["ax"], marks), landmark(layer["az"], marks)
            e = np.full(hit.shape, 9.0)
            for sx in ((1, -1) if layer.get("mirror") else (1,)):
                e = np.minimum(e, np.hypot((pos[..., 0] - sx * cx) / ax, (pos[..., 2] - cz) / az))
            soft = layer.get("soft", 0.2)
            a = 1.0 - _smooth(1.0 - soft, 1.0, e)
            a = np.where(front, a, 0.0)
        a = a * layer.get("alpha", 1.0) * hit
        img = img * (1.0 - a[..., None]) + colour * a[..., None]
    return np.clip(img, 0.0, 1.0)


def _grid(pos, layer, pal, marks, depth):
    """Cells in longitude and latitude about the head centre, with grooves between them: corn kernels,
    plates with rivets at their corners, panel seams. Painted whole; later layers sit on top."""
    d = depth(pos)
    lon = np.arctan2(pos[..., 0], d)
    lat = np.arctan2(pos[..., 2] - marks["HZ"], np.hypot(pos[..., 0], d))
    rows = lat / math.radians(layer["dlat"])
    row = np.floor(rows)
    cols = lon / math.radians(layer["dlon"]) + (0.5 * (row % 2) if layer.get("offset", True) else 0.0)
    u, v = cols - np.floor(cols), rows - row
    edge = np.maximum(np.abs(u - 0.5), np.abs(v - 0.5)) * 2
    out = np.where((edge > 1 - layer["gap"])[..., None], pal[layer["groove"]], pal[layer["cell"]])
    if "shine" in layer:
        hl = np.clip(1 - np.hypot(u - 0.38, v - 0.62) / 0.22, 0, 1)[..., None]
        out = out * (1 - 0.5 * hl) + pal[layer["shine"]] * 0.5 * hl
    if "rivet" in layer:
        r = np.minimum(np.hypot(u - 0.08, v - 0.08), np.hypot(u - 0.92, v - 0.92))
        out = np.where((r < layer.get("rivet_r", 0.07))[..., None], pal[layer["rivet"]], out)
    return out


def outline_mask(pos, hit, marks, depth):
    """1 on the head, falling to 0 across the mid-face, so the outline hull does not draw contour lines on
    the nose and the inner eyes."""
    cz = (marks["EYE_CZ"] + marks["MOUTH_CZ"]) / 2
    ax = marks["EYE_CX"] + marks["EYE_AX"] + 0.012
    az = (marks["EYE_CZ"] + marks["EYE_AZ"] - (marks["MOUTH_CZ"] - marks["MOUTH_AZ"])) / 2 + 0.012
    e = np.hypot(pos[..., 0] / ax, (pos[..., 2] - cz) / az)
    m = _smooth(0.75, 1.0, e)
    return np.where(hit & (depth(pos) > 0.0), m, 1.0)


# ---------------------------------------------------------------------------------------------------------
def rgb_to_hsv(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-12
    rm = nz & (mx == r)
    gm = nz & (mx == g) & ~rm
    bm = nz & ~rm & ~gm
    h[rm] = ((g - b)[rm] / d[rm]) % 6.0
    h[gm] = (b - r)[gm] / d[gm] + 2.0
    h[bm] = (r - g)[bm] / d[bm] + 4.0
    s = np.where(mx > 1e-12, d / np.maximum(mx, 1e-12), 0.0)
    return np.stack([h * 60.0, s, mx], -1)


def hsv_to_rgb(hsv):
    h, s, v = hsv[..., 0] % 360.0, hsv[..., 1], hsv[..., 2]
    c = v * s
    hp = h / 60.0
    x = c * (1 - np.abs(hp % 2 - 1))
    z = np.zeros_like(h)
    seg = np.floor(hp).astype(int) % 6
    tab = [(c, x, z), (x, c, z), (z, c, x), (z, x, c), (x, z, c), (c, z, x)]
    out = np.zeros(h.shape + (3,))
    for i, (a, b, cc) in enumerate(tab):
        m = seg == i
        out[m] = np.stack([a[m], b[m], cc[m]], -1)
    return out + (v - c)[..., None]


def shade_from(rgb, shade):
    """The shade map: darker, more saturated, hue pulled toward red. A toon shadow, not a multiply."""
    hsv = rgb_to_hsv(np.asarray(rgb, np.float64))
    hsv[..., 0] = hsv[..., 0] + shade["hue_deg"]
    hsv[..., 1] = np.clip(hsv[..., 1] * shade["saturation"], 0.0, 1.0)
    hsv[..., 2] = np.clip(hsv[..., 2] * shade["value"], 0.0, 1.0)
    return hsv_to_rgb(hsv)


# ---------------------------------------------------------------------------------------------------------
def paint_eye(pos, hit, spec, front_axis, iris_cos):
    """The eye sheet from the eyeball's own position map (ball-local, centred). `front_axis` is the unit
    vector out of the face; `iris_cos` is the cosine of the iris's angular radius."""
    pal = {k: np.array(v, np.float64) for k, v in spec["palette"].items()}
    e = spec["eye"]
    n = pos / np.maximum(np.linalg.norm(pos, axis=-1, keepdims=True), 1e-12)
    f = np.array(front_axis, np.float64)
    cos_t = n @ f
    theta = np.arccos(np.clip(cos_t, -1, 1))
    t_iris = math.acos(iris_cos)
    r = theta / t_iris                                     # 0 at the iris centre, 1 at its edge
    up = n[..., 2]                                         # +z is up in the ball's frame
    side = n[..., 0]
    img = np.empty(hit.shape + (3,))
    img[:] = pal["sclera"]
    iris = pal["iris"] * (1.0 + e["gradient"] * np.clip(-up / math.sin(t_iris), -1, 1))[..., None]
    iris = np.where((r > e["ring"])[..., None], pal["iris"] * e["ring_dark"], iris)
    a = 1.0 - _smooth(0.97, 1.0, r)
    img = img * (1 - a[..., None]) + np.clip(iris, 0, 1) * a[..., None]
    a = 1.0 - _smooth(e["pupil"] - 0.04, e["pupil"], r)
    img = img * (1 - a[..., None]) + pal["pupil"] * a[..., None]
    for hx, hz, hr in e["highlights"]:
        d = np.hypot(side / math.sin(t_iris) - hx, up / math.sin(t_iris) - hz)
        a = (1.0 - _smooth(hr * 0.8, hr, d)) * (cos_t > 0)
        img = img * (1 - a[..., None]) + pal["highlight"] * a[..., None]
    return np.clip(img, 0, 1)


def pad(img, hit, iters=8):
    """Grow each UV island outward by `iters` texels, so filtering at an island's edge, and a vertex on an
    aperture rim whose texel falls just outside every triangle, read the island's own colour."""
    img, have = np.array(img, np.float64), hit.copy()
    for _ in range(iters):
        acc = np.zeros(img.shape)
        cnt = np.zeros(hit.shape)
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            h = np.roll(np.roll(have, dr, 0), dc, 1)
            acc += np.roll(np.roll(img, dr, 0), dc, 1) * h.reshape(h.shape + (1,) * (img.ndim - 2))
            cnt += h
        grow = ~have & (cnt > 0)
        div = cnt[grow].reshape((-1,) + (1,) * (img.ndim - 2))
        img[grow] = acc[grow] / div
        have = have | grow
    return img


def to_rgba8(rgb):
    a = np.clip(np.rint(np.asarray(rgb) * 255.0), 0, 255).astype(np.uint8)
    if a.ndim == 2:
        a = np.repeat(a[..., None], 3, -1)
    return np.concatenate([a, np.full(a.shape[:2] + (1,), 255, np.uint8)], -1)


# ---------------------------------------------------------------------------------------------------------
def self_test():
    fails = []

    def check(name, ok, detail=""):
        print(f"  [{'ok' if ok else 'FAIL'}] {name}" + (f" — {detail}" if not ok and detail else ""))
        if not ok:
            fails.append(name)

    uv = np.array([[[0.1, 0.1], [0.9, 0.1], [0.1, 0.9]]])
    p = np.array([[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]])
    pos, hit = rasterize(uv, p, 64)
    want = lambda r, c: [((c + 0.5) / 64 - 0.1) / 0.8, 0.0, ((r + 0.5) / 64 - 0.1) / 0.8]
    check("a triangle rasterizes to the texels inside it", hit.sum() > 500 and not hit[2, 2] and not hit[60, 60],
          f"{hit.sum()} texels")
    for r, c in ((7, 7), (50, 8), (8, 50)):
        check(f"texel ({r}, {c}) carries the interpolated position", np.allclose(pos[r, c], want(r, c), atol=1e-9),
              f"{pos[r, c]} vs {want(r, c)}")
    grey = shade_from(np.array([[0.5, 0.5, 0.5]]), DEFAULT_SPEC["shade"])[0]
    check("grey 0.5 shades to 0.39", np.allclose(grey, 0.39, atol=1e-9), str(grey))
    red = shade_from(np.array([[1.0, 0.0, 0.0]]), DEFAULT_SPEC["shade"])
    hue = rgb_to_hsv(red)[0]
    check("pure red keeps hue 345 and saturation clamped at 1, value 0.78",
          abs(hue[0] - 345.0) < 1e-6 and abs(hue[1] - 1.0) < 1e-9 and abs(hue[2] - 0.78) < 1e-9, str(hue))
    rnd = np.random.default_rng(7).random((32, 32, 3))
    back = hsv_to_rgb(rgb_to_hsv(rnd))
    check("rgb -> hsv -> rgb round-trips", np.allclose(back, rnd, atol=1e-9))
    spec = merge_spec(None)
    marks = {"EYE_CX": 0.068, "EYE_CZ": 1.185, "EYE_AX": 0.044, "EYE_AZ": 0.038, "MOUTH_CZ": 1.062,
             "MOUTH_AX": 0.052, "MOUTH_AZ": 0.030}
    gx, gz = np.meshgrid(np.linspace(-0.15, 0.15, 96), np.linspace(1.0, 1.3, 96))
    fpos = np.stack([gx, np.full_like(gx, -0.13), gz], -1)
    fhit = np.ones(gx.shape, bool)
    fields = {k: (lambda c: 0.0, ((-1, 1), (0, 2)), 0.0) for k in ("brow", "lid_upper", "lid_lower", "lip")}
    fields["brow"] = (lambda c: 9.0, ((-1, 1), (0, 2)), 9.0)
    a1 = paint_face(fpos, fhit, spec, fields, marks, lambda q: -q[..., 1])
    a2 = paint_face(fpos, fhit, spec, fields, marks, lambda q: -q[..., 1])
    check("the same spec paints the same pixels", np.array_equal(to_rgba8(a1), to_rgba8(a2)))
    gspec = merge_spec({"palette": {"k": [1.0, 1.0, 0.0], "gr": [0.5, 0.25, 0.0]},
                        "layers": [{"kind": "grid", "cell": "k", "groove": "gr", "dlat": 10, "dlon": 10, "gap": 0.2,
                                    "offset": False}]})
    gx = 0.1 * math.tan(math.radians(5))            # longitude 5 degrees: the middle of a cell's column
    gpos = np.array([[[gx, -0.1, 1.15 + 0.1 * math.tan(math.radians(5))],
                      [gx, -0.1, 1.15 + 0.1 * math.tan(math.radians(9.9))]]])
    gimg = paint_face(gpos, np.ones((1, 2), bool), gspec, {}, {"HZ": 1.15}, lambda q: -q[..., 1])
    check("a grid paints a cell centre with the cell colour and its edge with the groove",
          np.allclose(gimg[0, 0], [1.0, 1.0, 0.0]) and np.allclose(gimg[0, 1], [0.5, 0.25, 0.0]), str(gimg))
    pimg = np.zeros((8, 8, 3))
    phit = np.zeros((8, 8), bool)
    pimg[3:5, 3:5] = [1.0, 0.5, 0.25]
    phit[3:5, 3:5] = True
    padded = pad(pimg, phit, iters=2)
    check("padding grows an island by its iterations and no further",
          np.allclose(padded[1, 3], [1.0, 0.5, 0.25]) and np.allclose(padded[0, 0], 0.0), str(padded[1, 3]))
    for bad in ({"palete": {}}, {"layers": [{"kind": "blob", "colour": "skin"}]},
                {"layers": [{"kind": "field", "field": "lip", "above": 0.5, "soft": 0.1, "colour": "teal"}]}):
        try:
            merge_spec(bad)
            check(f"spec {bad} is refused", False)
        except SystemExit:
            check(f"spec {list(bad)[0]} with a bad key is refused", True)
    print(f"toon_paint self-test: {'FAILED ' + str(len(fails)) if fails else 'all checks passed'}")
    return not fails


if __name__ == "__main__":
    raise SystemExit(0 if self_test() else 1)
