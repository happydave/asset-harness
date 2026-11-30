"""A small glTF 2.0 binary reader and writer for clip checks: accessors, animation sampling and forward
kinematics, in the standard library only (`ai`'s python3 has no NumPy)."""
import json
import math
import struct

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942
COMPONENT = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def read_glb(path):
    """The glb's JSON document and its binary chunk."""
    with open(path, "rb") as fh:
        data = fh.read()
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != 2:
        raise ValueError(f"{path}: not a glTF 2.0 binary")
    off, doc, binary = 12, None, b""
    while off < length:
        size, kind = struct.unpack_from("<II", data, off)
        chunk = data[off + 8: off + 8 + size]
        if kind == CHUNK_JSON:
            doc = json.loads(chunk.decode("utf-8"))
        elif kind == CHUNK_BIN:
            binary = chunk
        off += 8 + size
    if doc is None:
        raise ValueError(f"{path}: no JSON chunk")
    return doc, binary


def write_glb(path, doc, binary):
    text = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    binary = bytes(binary) + b"\0" * (-len(binary) % 4)
    if doc.get("buffers"):
        doc["buffers"][0]["byteLength"] = len(binary)
        text = json.dumps(doc, separators=(",", ":")).encode("utf-8")
        text += b" " * (-len(text) % 4)
    total = 12 + 8 + len(text) + (8 + len(binary) if binary else 0)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", GLB_MAGIC, 2, total))
        fh.write(struct.pack("<II", len(text), CHUNK_JSON) + text)
        if binary:
            fh.write(struct.pack("<II", len(binary), CHUNK_BIN) + binary)


def accessor(doc, binary, index):
    """An accessor's elements as tuples (floats as stored; normalized integers are not used here)."""
    acc = doc["accessors"][index]
    fmt = COMPONENT[acc["componentType"]]
    width = WIDTH[acc["type"]]
    view = doc["bufferViews"][acc["bufferView"]]
    base = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    item = struct.calcsize("<" + fmt) * width
    stride = view.get("byteStride", item)
    out = []
    for i in range(acc["count"]):
        out.append(struct.unpack_from("<" + fmt * width, binary, base + i * stride))
    return out


# --- quaternions (x, y, z, w), as glTF stores them ---------------------------------------------

def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def qnorm(q):
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q)


def qangle_deg(a, b):
    """The rotation angle between two orientations, in degrees."""
    dot = abs(sum(x * y for x, y in zip(qnorm(a), qnorm(b))))
    return math.degrees(2 * math.acos(min(1.0, dot)))


def qslerp(a, b, t):
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0:
        b, dot = tuple(-c for c in b), -dot
    if dot > 0.9995:
        return qnorm(tuple(x + (y - x) * t for x, y in zip(a, b)))
    theta = math.acos(dot)
    s = math.sin(theta)
    wa, wb = math.sin((1 - t) * theta) / s, math.sin(t * theta) / s
    return tuple(wa * x + wb * y for x, y in zip(a, b))


def qaxis(axis, degrees):
    h = math.radians(degrees) / 2
    n = math.sqrt(sum(c * c for c in axis))
    return tuple(c / n * math.sin(h) for c in axis) + (math.cos(h),)


# --- 4x4 matrices, row-major lists ----------------------------------------------------------------

def trs_matrix(t, r, s):
    x, y, z, w = qnorm(r)
    m = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[m[0][0] * s[0], m[0][1] * s[1], m[0][2] * s[2], t[0]],
            [m[1][0] * s[0], m[1][1] * s[1], m[1][2] * s[2], t[1]],
            [m[2][0] * s[0], m[2][1] * s[1], m[2][2] * s[2], t[2]],
            [0.0, 0.0, 0.0, 1.0]]


def matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def node_rest(node):
    if "matrix" in node:
        raise ValueError(f"node {node.get('name')!r} uses a matrix; clips must use TRS")
    return (tuple(node.get("translation", (0.0, 0.0, 0.0))), tuple(node.get("rotation", (0.0, 0.0, 0.0, 1.0))),
            tuple(node.get("scale", (1.0, 1.0, 1.0))))


class Animation:
    """One glTF animation, sampled per node and path."""

    def __init__(self, doc, binary, index):
        self.doc = doc
        anim = doc["animations"][index]
        self.name = anim.get("name", f"animation_{index}")
        self.extras = anim.get("extras", {})
        self.channels = {}  # (node, path) -> (times, values, interpolation)
        for ch in anim["channels"]:
            sampler = anim["samplers"][ch["sampler"]]
            interp = sampler.get("interpolation", "LINEAR")
            if interp not in ("LINEAR", "STEP"):
                raise ValueError(f"{self.name}: {interp} interpolation is not supported by the checks")
            times = [t[0] for t in accessor(doc, binary, sampler["input"])]
            values = accessor(doc, binary, sampler["output"])
            self.channels[(ch["target"]["node"], ch["target"]["path"])] = (times, values, interp)

    def duration(self):
        return max((ts[-1] for ts, _, _ in self.channels.values()), default=0.0)

    def start(self):
        return min((ts[0] for ts, _, _ in self.channels.values()), default=0.0)

    def sample(self, node, path, t, rest):
        ch = self.channels.get((node, path))
        if ch is None:
            return rest
        times, values, interp = ch
        if t <= times[0]:
            return values[0]
        if t >= times[-1]:
            return values[-1]
        lo, hi = 0, len(times) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if times[mid] <= t:
                lo = mid
            else:
                hi = mid
        if interp == "STEP":
            return values[lo]
        u = (t - times[lo]) / (times[hi] - times[lo])
        if path == "rotation":
            return qslerp(values[lo], values[hi], u)
        return tuple(a + (b - a) * u for a, b in zip(values[lo], values[hi]))


def node_index(doc, name):
    for i, n in enumerate(doc.get("nodes", [])):
        if n.get("name") == name:
            return i
    return None


def parents(doc):
    out = {}
    for i, n in enumerate(doc.get("nodes", [])):
        for c in n.get("children", []):
            out[c] = i
    return out


def world_matrices(doc, anim, t):
    """Every node's world matrix at time `t` of `anim` (None for the rest pose)."""
    nodes = doc["nodes"]
    par = parents(doc)
    local = {}
    for i, n in enumerate(nodes):
        tr, ro, sc = node_rest(n)
        if anim is not None:
            tr = anim.sample(i, "translation", t, tr)
            ro = anim.sample(i, "rotation", t, ro)
            sc = anim.sample(i, "scale", t, sc)
        local[i] = trs_matrix(tr, ro, sc)
    world = {}

    def resolve(i):
        if i not in world:
            world[i] = local[i] if i not in par else matmul(resolve(par[i]), local[i])
        return world[i]

    for i in range(len(nodes)):
        resolve(i)
    return world


def position(m):
    return (m[0][3], m[1][3], m[2][3])


# --- building small glbs (tests and negative controls) ------------------------------------------

class Builder:
    """Builds a glb from nodes and LINEAR animation channels, for tests."""

    def __init__(self):
        self.doc = {"asset": {"version": "2.0", "generator": "clips test builder"}, "scenes": [{"nodes": []}],
                    "scene": 0, "nodes": [], "animations": [], "accessors": [], "bufferViews": [],
                    "buffers": [{"byteLength": 0}]}
        self.bin = bytearray()

    def node(self, name, parent=None, translation=(0, 0, 0), rotation=(0, 0, 0, 1)):
        i = len(self.doc["nodes"])
        self.doc["nodes"].append({"name": name, "translation": list(translation), "rotation": list(rotation)})
        if parent is None:
            self.doc["scenes"][0]["nodes"].append(i)
        else:
            self.doc["nodes"][parent].setdefault("children", []).append(i)
        return i

    def _accessor(self, rows, kind):
        flat = [float(v) for r in rows for v in r]
        off = len(self.bin)
        self.bin += struct.pack("<%df" % len(flat), *flat)
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(flat) * 4})
        acc = {"bufferView": len(self.doc["bufferViews"]) - 1, "componentType": 5126, "count": len(rows),
               "type": kind}
        if kind == "SCALAR":
            acc["min"], acc["max"] = [min(flat)], [max(flat)]
        self.doc["accessors"].append(acc)
        return len(self.doc["accessors"]) - 1

    def animation(self, name, channels, extras=None):
        """`channels`: list of (node, path, times, values)."""
        anim = {"name": name, "channels": [], "samplers": []}
        for node, path, times, values in channels:
            inp = self._accessor([(t,) for t in times], "SCALAR")
            out = self._accessor(values, "VEC4" if path == "rotation" else "VEC3")
            anim["samplers"].append({"input": inp, "output": out, "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": node, "path": path}})
        if extras is not None:
            anim["extras"] = extras
        self.doc["animations"].append(anim)

    def write(self, path):
        write_glb(path, self.doc, self.bin)
