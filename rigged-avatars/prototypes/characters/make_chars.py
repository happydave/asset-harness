"""Write the character files into chars/ (WI 2715; first drawn up for WI 2712). Plain python3.

    python3 make_chars.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def E(colour, x, z, ax, az, mirror=False, alpha=1.0, soft=0.3):
    return {"kind": "ellipse", "colour": colour, "x": x, "z": z, "ax": ax, "az": az, "mirror": mirror,
            "alpha": alpha, "soft": soft}


def F(field, colour, above=None, below=None, soft=0.05):
    d = {"kind": "field", "field": field, "colour": colour, "soft": soft}
    d.update({"above": above} if above is not None else {"below": below})
    return d


def G(cell, groove, dlat, dlon, gap, offset=True, shine=None, rivet=None):
    d = {"kind": "grid", "cell": cell, "groove": groove, "dlat": dlat, "dlon": dlon, "gap": gap, "offset": offset}
    d.update({k: v for k, v in (("shine", shine), ("rivet", rivet)) if v})
    return d


def eyes_and_mouth(lip=0.35, brows=True, line=True):
    out = [F("brow", "brow", below=0.62, soft=0.10)] if brows else []
    out += [F("lid_upper", "liner", above=0.90, soft=0.04), F("lid_lower", "lid_lower", above=0.95, soft=0.03),
            F("lip", "lip", above=lip, soft=0.06)]
    if line:
        out.append(F("lip", "lip_line", above=0.88))
    return out


def human(skin, iris, brow, lip, shape, about):
    return {"about": about, "params": shape,
            "paint": {"palette": {"skin": skin, "iris": iris, "brow": brow, "lip": lip}},
            "props": [{"kind": "nose", "shape": "human", "colour": skin},
                      {"kind": "human_ears", "colour": skin, "inner": [c * 0.88 for c in skin]}]}


RACCOON_PALETTE = {"skin": [0.58, 0.58, 0.61], "mask": [0.14, 0.14, 0.16], "white": [0.95, 0.95, 0.93],
                   "brow": [0.93, 0.93, 0.91], "liner": [0.06, 0.06, 0.07], "lid_lower": [0.10, 0.10, 0.11],
                   "lip": [0.30, 0.26, 0.28], "lip_line": [0.08, 0.07, 0.08], "nose": [0.06, 0.06, 0.07],
                   "iris": [0.42, 0.27, 0.14], "outline": [0.10, 0.10, 0.12], "hair": [0.52, 0.52, 0.55],
                   "blush": [0.80, 0.62, 0.62]}


def raccoon_layers():
    return ([E("white", "0.0", "MOUTH_CZ + 0.012", 0.080, 0.058, soft=0.35),
             E("mask", "EYE_CX + 0.004", "EYE_CZ - 0.004", "EYE_AX + 0.030", "EYE_AZ + 0.016", mirror=True,
               soft=0.25),
             E("mask", "0.0", "EYE_CZ - 0.012", 0.030, 0.020, soft=0.4),
             E("white", "EYE_CX + 0.006", "EYE_CZ + EYE_AZ + 0.026", 0.040, 0.013, mirror=True, soft=0.5),
             E("mask", "0.0", "EYE_CZ + EYE_AZ + 0.050", 0.011, 0.045, alpha=0.85, soft=0.5)]
            + eyes_and_mouth(brows=False))


SHORT_HAIR = {"HAIR_SEG": 0.045, "HAIR_R0": 0.004, "HAIR_R1": 0.002}
RACCOON_PARAMS = {"EYE_AX": 0.046, "EYE_AZ": 0.042, "MOUTH_AX": 0.040, "MOUTH_AZ": 0.022, "MOUTH_CZ": 1.058,
                  **SHORT_HAIR}
RACCOON_EARS = {"kind": "ears", "colour": [0.50, 0.50, 0.53], "inner": [0.16, 0.15, 0.17], "w": 0.046, "h": 0.052}
BLACK_NOSE = {"kind": "nose", "shape": "button", "colour": [0.06, 0.06, 0.07], "w": 0.020, "h": 0.013}

CHARS = {
    "raccoon_glasses": {
        "about": "the owner's avatar: a raccoon in round glasses",
        "params": RACCOON_PARAMS,
        "paint": {"palette": dict(RACCOON_PALETTE, suit=[0.22, 0.40, 0.33]), "layers": raccoon_layers()},
        "props": [RACCOON_EARS, BLACK_NOSE, {"kind": "glasses", "colour": [0.12, 0.10, 0.09], "margin": 0.012}],
    },
    "raccoon_wizard": {
        "about": "raccoon wizard: pointed hat with a star, robe colours, amber eyes",
        "params": RACCOON_PARAMS,
        "paint": {"palette": dict(RACCOON_PALETTE, suit=[0.30, 0.20, 0.52], iris=[0.85, 0.58, 0.12]),
                  "layers": raccoon_layers()},
        "props": [RACCOON_EARS, BLACK_NOSE, {"kind": "wizard_hat", "colour": [0.28, 0.18, 0.50], "band": [0.85, 0.70, 0.25],
                                 "star": [0.98, 0.86, 0.30]}],
    },
    "raccoon_engineer": {
        "about": "raccoon engineer: hard hat, goggles on the hat, hi-vis",
        "params": RACCOON_PARAMS,
        "paint": {"palette": dict(RACCOON_PALETTE, suit=[0.95, 0.52, 0.10]), "layers": raccoon_layers()},
        "props": [RACCOON_EARS | {"z": 0.70, "x": 0.70}, BLACK_NOSE,
                  {"kind": "hard_hat", "colour": [0.98, 0.78, 0.10], "cut": 0.66},
                  {"kind": "goggles", "colour": [0.35, 0.30, 0.26], "glass": [0.45, 0.70, 0.78],
                   "strap": [0.20, 0.17, 0.15], "z": 0.74, "out": 0.026}],
    },
    "corn_person": {
        "about": "corn person: kernels, green husk tails, small mouth",
        "params": {"EYE_AX": 0.040, "EYE_AZ": 0.040, "MOUTH_AX": 0.036, "MOUTH_AZ": 0.020},
        "paint": {"palette": {"skin": [0.98, 0.84, 0.30], "brow": [0.35, 0.45, 0.15], "liner": [0.20, 0.14, 0.05],
                              "lid_lower": [0.55, 0.40, 0.10], "lip": [0.85, 0.45, 0.20],
                              "lip_line": [0.55, 0.25, 0.10], "iris": [0.18, 0.14, 0.10], "suit": [0.38, 0.60, 0.22],
                              "hair": [0.42, 0.66, 0.24], "outline": [0.45, 0.30, 0.05], "blush": [0.98, 0.60, 0.30],
                              "kernel": [0.98, 0.84, 0.30], "groove": [0.80, 0.58, 0.14], "shine": [1.0, 0.97, 0.75]},
                  "layers": [G("kernel", "groove", 7.5, 8.5, 0.18, shine="shine"), E("blush", "EYE_CX + 0.012", "EYE_CZ - EYE_AZ - 0.020", 0.030, 0.016, mirror=True,
                               alpha=0.4, soft=0.9)] + eyes_and_mouth()},
        "props": [{"kind": "straw_hat", "colour": [0.90, 0.76, 0.42], "band": [0.75, 0.18, 0.15]},
                  {"kind": "nose", "shape": "button", "colour": [0.92, 0.62, 0.22], "w": 0.016, "h": 0.012}],
    },
    "steampunk_automaton": {
        "about": "high-fidelity steampunk automaton: brass plates and rivets under PBR, top hat, goggles, monocle",
        "material": "pbr", "metal": 0.8,
        "params": {"EYE_AX": 0.042, "EYE_AZ": 0.036, "MOUTH_AX": 0.046, "MOUTH_AZ": 0.020, "HAIR_R0": 0.010,
                   "HAIR_R1": 0.004},
        "paint": {"palette": {"skin": [0.80, 0.60, 0.30], "brow": [0.30, 0.20, 0.10], "liner": [0.18, 0.12, 0.06],
                              "lid_lower": [0.40, 0.26, 0.10], "lip": [0.45, 0.28, 0.14], "lip_line": [0.20, 0.12, 0.05],
                              "iris": [1.0, 0.62, 0.15], "pupil": [0.35, 0.10, 0.02], "suit": [0.55, 0.32, 0.16],
                              "hair": [0.30, 0.22, 0.15], "outline": [0.20, 0.12, 0.06],
                              "plate": [0.80, 0.60, 0.30], "seam": [0.36, 0.24, 0.10], "rivet": [0.95, 0.80, 0.50]},
                  "layers": [G("plate", "seam", 16, 18, 0.05, offset=False, rivet="rivet")] + eyes_and_mouth()},
        "props": [{"kind": "nose", "shape": "human", "colour": [0.80, 0.60, 0.30]},
                  {"kind": "human_ears", "colour": [0.72, 0.52, 0.26], "inner": [0.40, 0.26, 0.12]},
                  {"kind": "top_hat", "colour": [0.10, 0.08, 0.07], "band": [0.75, 0.55, 0.25], "gear": True},
                  {"kind": "monocle", "colour": [0.85, 0.65, 0.30]}],
    },
    "owl_librarian": {
        "about": "AI persona: owl librarian (a game master's face) — facial disc, beak, square glasses, ear tufts",
        "params": {"EYE_AX": 0.052, "EYE_AZ": 0.050, "MOUTH_AX": 0.030, "MOUTH_AZ": 0.018, "MOUTH_CZ": 1.050,
                   **SHORT_HAIR},
        "paint": {"palette": {"skin": [0.55, 0.40, 0.26], "disc": [0.92, 0.85, 0.70], "rim": [0.35, 0.24, 0.14],
                              "brow": [0.30, 0.20, 0.12], "liner": [0.15, 0.10, 0.06], "lid_lower": [0.45, 0.32, 0.20],
                              "lip": [0.55, 0.40, 0.26], "lip_line": [0.35, 0.24, 0.14], "iris": [0.95, 0.70, 0.10],
                              "suit": [0.30, 0.35, 0.50], "hair": [0.45, 0.32, 0.20], "outline": [0.20, 0.14, 0.08]},
                  "layers": [E("rim", "EYE_CX", "EYE_CZ - 0.004", "EYE_AX + 0.030", "EYE_AZ + 0.030", mirror=True,
                               soft=0.15),
                             E("disc", "EYE_CX", "EYE_CZ - 0.004", "EYE_AX + 0.024", "EYE_AZ + 0.024", mirror=True,
                               soft=0.35)] + eyes_and_mouth(lip=0.6, line=False)},
        "props": [{"kind": "beak", "colour": [0.92, 0.70, 0.20], "dz": 0.004},
                  {"kind": "glasses", "colour": [0.65, 0.45, 0.20], "shape": "square", "margin": 0.008},
                  {"kind": "ears", "shape": "pointed", "colour": [0.45, 0.32, 0.20], "inner": [0.30, 0.20, 0.12],
                   "w": 0.03, "h": 0.08, "x": 0.55, "z": 0.86, "tilt": 18}],
    },
    "robot_host": {
        "about": "AI persona: friendly console-host robot — panel seams, antenna, cyan eyes",
        "params": {"EYE_AX": 0.048, "EYE_AZ": 0.040, "MOUTH_AX": 0.050, "MOUTH_AZ": 0.020, "HAIR_R0": 0.008,
                   "HAIR_R1": 0.004},
        "paint": {"palette": {"skin": [0.78, 0.84, 0.86], "brow": [0.20, 0.28, 0.34], "liner": [0.12, 0.16, 0.20],
                              "lid_lower": [0.40, 0.50, 0.56], "lip": [0.25, 0.32, 0.38], "lip_line": [0.10, 0.14, 0.18],
                              "iris": [0.10, 0.85, 0.95], "pupil": [0.02, 0.25, 0.35], "sclera": [0.10, 0.14, 0.18],
                              "suit": [0.30, 0.36, 0.42], "hair": [0.55, 0.62, 0.66], "outline": [0.12, 0.16, 0.20],
                              "blush": [0.40, 0.80, 0.90], "panel": [0.78, 0.84, 0.86], "seam": [0.45, 0.52, 0.56]},
                  "layers": [G("panel", "seam", 22, 26, 0.04, offset=False), E("blush", "EYE_CX + 0.012", "EYE_CZ - EYE_AZ - 0.022", 0.022, 0.010, mirror=True,
                               alpha=0.7, soft=0.5)] + eyes_and_mouth()},
        "props": [{"kind": "antenna", "colour": [0.50, 0.56, 0.60], "tip": [0.20, 0.90, 1.0]},
                  {"kind": "nose", "shape": "button", "colour": [0.60, 0.66, 0.70], "w": 0.012, "h": 0.009}],
    },
    "frog_bard": {
        "about": "random: frog bard — eyes high and wide, wide mouth, pale throat, spots",
        "params": {"EYE_CX": 0.074, "EYE_CZ": 1.215, "EYE_AX": 0.046, "EYE_AZ": 0.046, "MOUTH_AX": 0.072,
                   "MOUTH_AZ": 0.020, "MOUTH_CZ": 1.075, "HEAD_EYE_BUMP": 0.24, "HEAD_JAW": 0.10},
        "paint": {"palette": {"skin": [0.40, 0.68, 0.32], "pale": [0.85, 0.90, 0.62], "spot": [0.24, 0.45, 0.20],
                              "brow": [0.20, 0.38, 0.16], "liner": [0.10, 0.20, 0.08], "lid_lower": [0.25, 0.45, 0.20],
                              "lip": [0.70, 0.40, 0.35], "lip_line": [0.30, 0.15, 0.12], "iris": [0.85, 0.62, 0.10],
                              "suit": [0.70, 0.22, 0.25], "hair": [0.35, 0.60, 0.28], "outline": [0.12, 0.22, 0.10],
                              "blush": [0.95, 0.55, 0.50]},
                  "layers": [E("pale", "0.0", "MOUTH_CZ - 0.030", 0.090, 0.045, soft=0.4),
                             E("spot", "0.105", "EYE_CZ + 0.055", 0.012, 0.010, mirror=True, soft=0.4),
                             E("spot", "0.045", "EYE_CZ + 0.080", 0.009, 0.008, mirror=True, soft=0.4),
                             E("spot", "0.125", "EYE_CZ - 0.060", 0.010, 0.009, mirror=True, soft=0.4),
                             E("blush", "EYE_CX + 0.020", "EYE_CZ - EYE_AZ - 0.025", 0.026, 0.014, mirror=True,
                               alpha=0.35, soft=0.9),
                             E("spot", "0.010", "MOUTH_CZ + MOUTH_AZ + 0.032", 0.004, 0.003, mirror=True, soft=0.3)]
                            + eyes_and_mouth(brows=False)},
        "props": [],
    },
    "mushroom_sprite": {
        "about": "random: mushroom sprite — red spotted cap, rosy cheeks, a wider head (tests HS)",
        "params": {"HS": [1.05, 0.98, 1.06], "EYE_AX": 0.042, "EYE_AZ": 0.044, "MOUTH_AX": 0.034, "MOUTH_AZ": 0.020,
                   "HAIR_R0": 0.010, "HAIR_R1": 0.004},
        "paint": {"palette": {"skin": [0.97, 0.92, 0.82], "brow": [0.55, 0.40, 0.28], "liner": [0.25, 0.16, 0.10],
                              "lid_lower": [0.60, 0.45, 0.35], "lip": [0.88, 0.48, 0.45], "lip_line": [0.60, 0.25, 0.22],
                              "iris": [0.35, 0.55, 0.30], "suit": [0.80, 0.72, 0.58], "hair": [0.85, 0.80, 0.70],
                              "outline": [0.40, 0.28, 0.20], "blush": [0.98, 0.55, 0.55]},
                  "layers": [E("blush", "EYE_CX + 0.014", "EYE_CZ - EYE_AZ - 0.020", 0.032, 0.018, mirror=True,
                               alpha=0.55, soft=0.9)] + eyes_and_mouth()},
        "props": [{"kind": "mushroom_cap", "colour": [0.85, 0.15, 0.12], "spot": [0.98, 0.96, 0.92],
                   "spots": [[0.0, 0.85], [0.45, 0.55], [-0.45, 0.55], [0.75, 0.15], [-0.75, 0.15]]},
                  {"kind": "nose", "shape": "button", "colour": [0.95, 0.80, 0.68], "w": 0.012, "h": 0.009}],
    },
    "fox_ember": {
        "about": "AI persona: fox — orange fur, white muzzle and cheeks, pointed ears, green eyes",
        "params": {"EYE_AX": 0.046, "EYE_AZ": 0.040, "MOUTH_AX": 0.036, "MOUTH_AZ": 0.020, "MOUTH_CZ": 1.055,
                   "HEAD_MUZZLE": 0.45, "HEAD_MUZZLE_W": 0.38, "HEAD_CHEEK": 0.04, "HEAD_JAW": -0.14},
        "paint": {"palette": {"skin": [0.92, 0.48, 0.16], "white": [0.98, 0.95, 0.90], "dark": [0.25, 0.12, 0.06],
                              "brow": [0.55, 0.24, 0.08], "liner": [0.15, 0.07, 0.03], "lid_lower": [0.45, 0.20, 0.07],
                              "lip": [0.35, 0.20, 0.18], "lip_line": [0.12, 0.06, 0.05], "nose": [0.12, 0.07, 0.06],
                              "iris": [0.35, 0.72, 0.30], "suit": [0.18, 0.22, 0.30], "hair": [0.90, 0.46, 0.15],
                              "outline": [0.28, 0.12, 0.04]},
                  "layers": [E("white", "0.0", "MOUTH_CZ - 0.012", 0.050, 0.040, soft=0.35),
                             E("white", "0.070", "MOUTH_CZ - 0.004", 0.045, 0.032, mirror=True, soft=0.45),
                             E("dark", "EYE_CX + 0.030", "EYE_CZ - 0.004", 0.010, 0.006, mirror=True, alpha=0.8,
                               soft=0.6)]
                            + eyes_and_mouth()},
        "props": [{"kind": "ears", "shape": "pointed", "colour": [0.92, 0.48, 0.16], "inner": [0.25, 0.12, 0.06],
                   "w": 0.05, "h": 0.11, "x": 0.58, "z": 0.80, "tilt": 20},
                  {"kind": "nose", "shape": "button", "colour": [0.10, 0.06, 0.05], "w": 0.018, "h": 0.012}],
    },
    "human_heart": human([0.98, 0.84, 0.74], [0.25, 0.55, 0.35], [0.45, 0.30, 0.18], [0.90, 0.50, 0.50],
                         {"HEAD_CHIN": 0.10, "HEAD_CHEEK": 0.08, "HEAD_JAW": -0.12},
                         "heart-shaped face: pointed chin, wide cheeks"),
    "human_square": human([0.80, 0.60, 0.45], [0.35, 0.22, 0.12], [0.20, 0.13, 0.08], [0.72, 0.42, 0.38],
                          {"HEAD_JAW": 0.20, "HEAD_CHIN": -0.04, "HEAD_CHEEK": 0.03},
                          "square face: wide jaw"),
    "human_long": human([0.62, 0.44, 0.32], [0.22, 0.14, 0.08], [0.12, 0.08, 0.05], [0.55, 0.32, 0.30],
                        {"HEAD_FOREHEAD": 0.16, "HEAD_JAW": -0.14, "HS": [0.95, 0.98, 1.22]},
                        "long face: tall forehead, narrow jaw"),
    "bear_cub": {
        "about": "bear cub: round ears, short muzzle, button nose",
        "params": {"EYE_AX": 0.040, "EYE_AZ": 0.040, "MOUTH_AX": 0.034, "MOUTH_AZ": 0.020, "MOUTH_CZ": 1.055,
                   "HEAD_MUZZLE": 0.16, "HEAD_MUZZLE_W": 0.55, "HEAD_CHEEK": 0.10},
        "paint": {"palette": {"skin": [0.50, 0.33, 0.20], "white": [0.85, 0.72, 0.55], "brow": [0.30, 0.18, 0.10],
                              "liner": [0.12, 0.07, 0.04], "lid_lower": [0.30, 0.18, 0.10], "lip": [0.35, 0.20, 0.16],
                              "lip_line": [0.15, 0.08, 0.06], "iris": [0.30, 0.18, 0.08], "suit": [0.55, 0.20, 0.18],
                              "outline": [0.20, 0.12, 0.06]},
                  "layers": [E("white", "0.0", "MOUTH_CZ + 0.012", 0.060, 0.048, soft=0.35)] + eyes_and_mouth()},
        "props": [{"kind": "ears", "colour": [0.50, 0.33, 0.20], "inner": [0.80, 0.62, 0.45], "w": 0.044, "h": 0.044,
                   "x": 0.66, "z": 0.74},
                  {"kind": "nose", "shape": "button", "colour": [0.10, 0.06, 0.04], "w": 0.020, "h": 0.013}],
    },
    "human_plain": {
        "about": "a plain stylized human: the default face with a nose and ears",
        "paint": {},
        "props": [{"kind": "nose", "shape": "human", "colour": [0.96, 0.80, 0.68]},
                  {"kind": "human_ears", "colour": [0.96, 0.80, 0.68], "inner": [0.86, 0.64, 0.54]}],
    },
}

if __name__ == "__main__":
    out = HERE / "chars"
    out.mkdir(exist_ok=True)
    for name, c in CHARS.items():
        c = dict(c, name=name)
        c.setdefault("hair", "none")              # the spring-bone chains read as dangly ears (owner, 2026-11-22)
        (out / f"{name}.json").write_text(json.dumps(c, indent=1))
    print(f"wrote {len(CHARS)} characters to {out}")
