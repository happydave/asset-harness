#!/usr/bin/env python3
"""Tests for template_to_api.py, plain `python3 test_template_to_api.py`, host python3, no pytest.

Fixtures under fixtures/template_to_api/<ComfyUI tag>/: the shipped template, the server's
/object_info trimmed to the template's node types, and the API graphs a run actually used, which
the conversion must reproduce exactly but for the background removal (WI 3626). InvertMask and
CropMask were not in those /object_info files: they are as a v0.46.3 server listed them on 2026-12-25,
with the inputs and outputs the v0.34.6 source declares.
"""
import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import template_to_api as T  # noqa: E402

FIX = HERE / "fixtures" / "template_to_api"
FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def load(tag, name):
    return json.loads((FIX / tag / name).read_text())


def refused(template, oi, **kw):
    try:
        T.convert(template, oi, kw.get("image", "x.png"), kw.get("prefix", "p"), kw.get("overrides", {}),
                  kw.get("defaults", frozenset()))
    except T.ConversionError as exc:
        return str(exc)
    return None


REMOVED = ["192 RemoveBackground.bg_removal_model [link]: converted None reference ['193', 0]",
           "192 RemoveBackground.image [link]: converted None reference ['122', 0]",
           "192 RemoveBackground.mask [link]: converted ['122', 1] reference None",
           "192: class InvertMask != RemoveBackground",
           "193 LoadBackgroundRemovalModel: missing"]


def joined(graph, oi):
    """Links whose output does not exist, or is not of a type the reading input declares."""
    wrong = []
    for k, n in graph.items():
        spec = oi[n["class_type"]]["input"] if n["class_type"] in oi else {}
        declared = {**spec.get("required", {}), **spec.get("optional", {})}
        for name, v in n["inputs"].items():
            if not (isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)) or name not in declared:
                continue
            outs = oi.get(graph[v[0]]["class_type"], {}).get("output") if v[0] in graph else []
            if outs is not None and (v[1] >= len(outs) or outs[v[1]] not in declared[name][0].split(",")):
                wrong.append((k, name, v))
    return wrong


def subjects(graph):
    """{ImageCropToMask id: (the picture it crops, the mask's chain back to its LoadImage)}."""
    out = {}
    for k, n in graph.items():
        if n["class_type"] != "ImageCropToMask":
            continue
        chain, link = [], n["inputs"]["masks"]
        while graph[link[0]]["class_type"] != "LoadImage":
            node = graph[link[0]]
            chain.append((node["class_type"], {s: v for s, v in node["inputs"].items() if s != "mask"}))
            link = node["inputs"]["mask"]
        out[k] = (n["inputs"]["images"], chain, link)
    return out


def main():
    print("template_to_api")
    tpl, oi = load("v0.34.6", "template.json"), load("v0.34.6", "object_info.json")

    # the graphs WI 1761 ran, reproduced
    g = T.convert(tpl, oi, "prop_crate.png", "3d/wi1761_trellis2", {316: "true"})  # overrides arrive as --set strings
    check("v0.34.6 TRELLIS.2 arm equals the graph WI 1761 ran, but for its background removal",
          sorted(T.diff(g, load("v0.34.6", "trellis2_arm.json"))) == REMOVED, T.diff(g, load("v0.34.6", "trellis2_arm.json"))[:8])
    check("its subject is the inverted mask of its own LoadImage",
          subjects(g) == {"312": (["122", 0], [("InvertMask", {})], ["122", 1])}, subjects(g))
    check("every link joins an output and an input of one type", joined(g, oi) == [], joined(g, oi))
    g = T.convert(tpl, oi, "prop_crate.png", "3d/wi1761_pixal3d", {})
    check("v0.34.6 Pixal3D arm (the default) equals the graph WI 1761 ran, but for its background removal",
          sorted(T.diff(g, load("v0.34.6", "pixal3d_arm.json"))) == REMOVED, T.diff(g, load("v0.34.6", "pixal3d_arm.json"))[:8])
    check("its subject is the inverted mask too",
          subjects(g) == {"312": (["122", 0], [("InvertMask", {})], ["122", 1])} and joined(g, oi) == [], subjects(g))
    old = load("v0.34.6", "pixal3d_arm.json")
    check("diff names a node the reference lacks", T.diff({**old, "999": {"class_type": "SaveImage", "inputs": {}}}, old)
          == ["999 SaveImage: not in the reference"])

    fresh = load("v0.34.6", "template.json")      # its switch reads false, so an override would show
    before = json.dumps(fresh, sort_keys=True)
    T.convert(fresh, oi, "prop_crate.png", "p", {316: "true"})
    check("convert leaves the caller's template unchanged", json.dumps(fresh, sort_keys=True) == before)

    # refusals, each naming the node
    t2 = copy.deepcopy(tpl)
    victim = next(n for n in t2["nodes"] if n["type"] == "RemeshMesh")
    victim["widgets_values"] = victim["widgets_values"][:-1]
    msg = refused(t2, oi)
    check("a missing widget value is refused, naming the node", msg is not None and str(victim["id"]) in msg, msg)
    oi2 = {k: v for k, v in oi.items() if k != "UnwrapMesh"}
    msg = refused(tpl, oi2)
    check("a node type the server lacks is refused", msg is not None and "UnwrapMesh" in msg, msg)
    t3 = copy.deepcopy(tpl)
    next(n for n in t3["nodes"] if n["type"] == "DecimateMesh")["mode"] = 4
    msg = refused(t3, oi)
    check("a bypassed node is refused", msg is not None and "mode 4" in msg, msg)

    # v0.37.2: the same single-image template against the newer server
    oi37 = load("v0.37.2", "object_info.json")
    msg = refused(tpl, oi37)
    check("a widget the newer server added stops the conversion, naming --default",
          msg is not None and "--default MoGeInference.refine_steps" in msg, msg)
    filled = []
    g = T.convert(tpl, oi37, "prop_crate.png", "3d/wi1761_pixal3d", {}, frozenset({"MoGeInference.refine_steps"}), filled)
    check("with --default it takes the schema default and reports it",
          g["56"]["inputs"].get("refine_steps") == 3 and len(filled) == 1 and "refine_steps = 3" in filled[0], filled)
    check("and otherwise equals the graph WI 1761 ran",
          sorted(d for d in T.diff(g, load("v0.34.6", "pixal3d_arm.json")) if "refine_steps" not in d) == REMOVED)

    # v0.37.2 multi-view template
    mv = load("v0.37.2", "multi_views_template.json")
    try:
        g = T.convert(mv, oi37, "sheet.png", "3d/mv", {}, frozenset({"MoGeInference.refine_steps"}))
    except T.ConversionError as exc:  # a SystemExit: caught, or it would end the suite
        g = {"refused": str(exc)}
    check("the multi-view template converts", "refused" not in g, g.get("refused"))
    crops = {n["id"]: n["widgets_values"][0] for n in mv["nodes"] if n["type"] == "ImageCropV2"}
    check("each crop region is the template's own dict", crops and all(
        g.get(str(k), {}).get("inputs", {}).get("crop_region") == v for k, v in crops.items()), crops)
    want = {str(c): (["{}".format(k), 0], [("InvertMask", {}), ("CropMask", crops[k])], ["364", 1])
            for c, k in ((312, 338), (349, 341), (350, 342), (352, 345))}
    check("each view's mask is its own crop of the picture's alpha, inverted", subjects(g) == want, subjects(g))
    check("no background-removal node is left", not [k for k, v in g.items() if v["class_type"] in
                                                   ("RemoveBackground", "LoadBackgroundRemovalModel")])
    check("every multi-view link joins an output and an input of one type", joined(g, oi37) == [], joined(g, oi37))
    views = sorted(v["inputs"]["filename_prefix"] for v in g.values() if isinstance(v, dict) and v.get("class_type") == "SaveImageAdvanced")
    check("the view crops keep their labels under the prefix",
          views == ["3d/mv_back_view", "3d/mv_front_view", "3d/mv_left_view", "3d/mv_right_view"], views)
    check("a default-named output takes the prefix itself",
          [v["inputs"]["filename_prefix"] for v in g.values() if isinstance(v, dict) and v.get("class_type") == "Save3DAdvanced"] == ["3d/mv"])
    mv2 = copy.deepcopy(mv)
    next(n for n in mv2["nodes"] if n["type"] == "ImageCropV2")["widgets_values"][1] = "x"
    msg = refused(mv2, oi37, defaults=frozenset({"MoGeInference.refine_steps"}))
    check("unexpected crop component values are refused", msg is not None and "crop component" in msg, msg)

    # what the converter will not guess at, each naming the node
    msg = refused(tpl, oi, overrides={248: "false"})
    check("the template's Remove background switch turned off is refused",
          msg is not None and "node 312 ImageCropToMask" in msg and "marks the ground" in msg, msg)
    for name, template, tag_oi, kw in (("InvertMask", tpl, oi, {}), ("InvertMask", mv, oi37, {}), ("CropMask", mv, oi37, {})):
        msg = refused(template, {k: v for k, v in tag_oi.items() if k != name}, defaults=frozenset({"MoGeInference.refine_steps"}))
        check(f"a server without {name} is refused ({'multi-view' if template is mv else 'single'})",
              msg is not None and f"'{name}'" in msg and "node " in msg and "not on this server" in msg, msg)
    graph = {"1": {"class_type": "LoadImage", "inputs": {"image": "x.png"}},
             "2": {"class_type": "ImageScaleBy", "inputs": {"image": ["1", 0]}},
             "3": {"class_type": "ImageCropV2", "inputs": {"image": ["1", 0], "crop_region": {"x": 1, "y": 2, "width": 3, "height": 4}}},
             "4": {"class_type": "RemoveBackground", "inputs": {"image": ["3", 0], "bg_removal_model": ["5", 0]}},
             "5": {"class_type": "LoadBackgroundRemovalModel", "inputs": {}}}

    def taken(**changes):
        g = copy.deepcopy(graph)
        for k, inputs in changes.items():
            g[k[1:]]["inputs"].update(inputs)
        try:
            T._take_alpha(g, oi37)
        except T.ConversionError as exc:
            return str(exc)
        except Exception as exc:  # noqa: BLE001 - a crash is a result here, not the suite's end
            return f"crashed: {type(exc).__name__}"
        return g
    check("a cropped LoadImage is taken", "4c" in taken() and taken()["4c"]["inputs"] == {"mask": ["1", 1], "x": 1, "y": 2, "width": 3, "height": 4}, taken())
    for what, changes, needle in (
            ("another node between it and the LoadImage", {"n4": {"image": ["2", 0]}}, "node 4 RemoveBackground: reads node 2 ImageScaleBy"),
            ("another node before the crop", {"n3": {"image": ["2", 0]}}, "node 4 RemoveBackground: reads node 3 ImageCropV2"),
            ("a crop box from a link", {"n3": {"crop_region": ["2", 0]}}, "node 3 ImageCropV2: its crop_region ['2', 0]"),
            ("a crop box with a side missing", {"n3": {"crop_region": {"x": 1, "y": 2, "width": 3}}}, "node 3 ImageCropV2")):
        msg = taken(**changes)
        check(f"{what} stops the conversion", isinstance(msg, str) and needle in msg, msg)

    print(f"{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all ok'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
