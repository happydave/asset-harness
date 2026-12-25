"""The image-to-3D lane's input is a cut-out: its subject comes from the picture's own alpha, and no model takes part.

`mask_node` is the graph's half: ComfyUI's LoadImage gives `1 - alpha` as its mask, and ImageCropToMask takes the mask of
the subject, so an InvertMask stands between them. `require_cutout` is the check before queueing: a picture with no alpha
gives a mask that counts as all subject once inverted, and nothing downstream would say so.

Make the cut-out with `2d/cliptools/cliptools.py still`. Standard library only, since the hosts that queue have no more.
"""
import json
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib

REMOVAL_NODES = ("LoadBackgroundRemovalModel", "RemoveBackground")
LOAD_IMAGE_MASK = 1   # LoadImage's outputs are the picture and then `1 - alpha`


class NotACutout(Exception):
    """Why a picture cannot be this lane's input."""


def mask_node(image_node):
    """The node that turns `image_node`'s alpha into the subject's mask."""
    return {"class_type": "InvertMask", "inputs": {"mask": [image_node, LOAD_IMAGE_MASK]}}


def _chunks(data):
    i = 8
    while i + 8 <= len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        yield kind, data[i + 8:i + 8 + n]
        i += 12 + n


def _alpha_rows(raw, width, height, step):
    """Each row's alpha bytes. A PNG filter works on one channel at a time, so the others are never decoded."""
    stride, prev = width * step, bytearray(width)
    for y in range(height):
        row = raw[y * (stride + 1):(y + 1) * (stride + 1)]
        if len(row) != stride + 1:
            raise NotACutout("a PNG that ends early")
        kind, a = row[0], bytearray(row[step::step])
        if kind == 1:
            left = 0
            for x in range(width):
                left = a[x] = (a[x] + left) & 255
        elif kind == 2:
            for x in range(width):
                a[x] = (a[x] + prev[x]) & 255
        elif kind == 3:
            left = 0
            for x in range(width):
                left = a[x] = (a[x] + ((left + prev[x]) >> 1)) & 255
        elif kind == 4:
            left = corner = 0
            for x in range(width):
                up = prev[x]
                p = left + up - corner
                pl, pu, pc = abs(p - left), abs(p - up), abs(p - corner)
                left = a[x] = (a[x] + (left if pl <= pu and pl <= pc else up if pu <= pc else corner)) & 255
                corner = up
        elif kind:
            raise NotACutout(f"a PNG with an unknown row filter ({kind})")
        yield a
        prev = a


def refusal(data):
    """Why `data` is not a cut-out this lane can take, or None. Pure."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        kind = ("a JPEG" if data[:3] == b"\xff\xd8\xff" else "a WebP" if data[:4] == b"RIFF" and data[8:12] == b"WEBP"
                else "not a picture this lane knows")
        return f"it is {kind}, and the lane takes a PNG"
    try:
        chunks = list(_chunks(data))
        head = next((body for kind, body in chunks if kind == b"IHDR"), b"")
        width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", head)
        if colour not in (4, 6):
            return "it is " + {0: "a grey PNG", 2: "an RGB PNG", 3: "a palette PNG"}.get(colour, "a PNG") + " with no alpha channel"
        if depth != 8:
            return f"it is a {depth}-bit PNG, and the lane takes 8 bits a channel"
        if interlace:
            return "it is an interlaced PNG"
        raw = zlib.decompress(b"".join(body for kind, body in chunks if kind == b"IDAT"))
        if any(0 in row for row in _alpha_rows(raw, width, height, 4 if colour == 6 else 2)):
            return None
        return "its alpha channel has no transparent pixel, so nothing is cut out"
    except NotACutout as e:
        return f"it is {e}"
    except (struct.error, zlib.error) as e:
        return f"it is a damaged PNG ({e})"


def fetch_input(base, name):
    """The bytes of a picture in the server's input folder, as LoadImage would find it by `name`."""
    folder, _, leaf = name.rpartition("/")
    query = urllib.parse.urlencode({"filename": leaf, "subfolder": folder, "type": "input"})
    with urllib.request.urlopen(f"{base}/view?{query}", timeout=60) as r:
        return r.read()


def stop(message):
    """End the script as a refusal: status 2, as for a graph the server will not validate."""
    print(f"REFUSED: {message}", file=sys.stderr, flush=True)
    raise SystemExit(2)


def require_cutout(base, name):
    """Stop unless the server's input `name` is a cut-out. Call it before queueing."""
    try:
        why = refusal(fetch_input(base, name))
    except (urllib.error.URLError, OSError) as e:
        stop(f"input {name!r}: the server at {base} did not give it ({e})")
    if why:
        stop(f"input {name!r}: {why}. Make it with 2d/cliptools/cliptools.py still PICTURE OUT.png --key KEY --strip-lean")


def require_clean_graph(base, graph):
    """Stop when `graph` removes a background with a model, or reads the alpha of an input that is not a cut-out."""
    for node_id, node in graph.items():
        if node.get("class_type") in REMOVAL_NODES:
            stop(f"node {node_id} is {node['class_type']}: this lane takes a cut-out and loads no background-removal model. "
                 f"Convert the template again with template_to_api.py")
    text = {json.dumps(v) for n in graph.values() for v in n.get("inputs", {}).values() if isinstance(v, list)}
    for node_id, node in graph.items():
        if node.get("class_type") == "LoadImage" and json.dumps([node_id, LOAD_IMAGE_MASK]) in text:
            require_cutout(base, node["inputs"]["image"])
