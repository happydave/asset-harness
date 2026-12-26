"""Cross-field rules for catalog entries that JSON Schema cannot express.

The schema fixes each block's shape; these rules relate the blocks to each other. Stdlib only, pure:
`check(entry)` returns a list of error strings, empty when clean. Each error starts with its rule id
and names the offending value, so a test can assert the rule that fired. Vendored into asset-harness
beside the validator; the TypeScript twin in `src/rules.ts` is held to the same fixtures.

    R1 to R4  rigged-avatar: humanoid, expressions, presets and springs against the rig (WI 1368)
    R5        the clips of a rigged-avatar or a clip-set (WI 2795)
    R6        clip-set: its skeleton and licence against its clips' (WI 2795)
    R7        static-prop: LODs, budget and bounds (WI 2094)

Rules apply only to the blocks that are present: an entry without them (the rigid prototypes)
passes with no errors, and an entry of a class no rule names is not judged at all.

`credits(entry)` lists what a clip-set's clips are owed.
"""

import re

# Characters that print nothing. Spelled out, because Python's strip and JavaScript's trim differ.
_BLANK = re.compile("[\t-\r\x1c- \x85\xa0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f\u3000\ufeff]*")


def _names(values):
    return [v for v in (values or []) if isinstance(v, str)]


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _dict(v):
    return v if isinstance(v, dict) else {}


def _list(v):
    return v if isinstance(v, list) else []


def check(entry):
    if not isinstance(entry, dict):
        return []
    cls = entry.get("class")
    errors = []
    if cls == "rigged-avatar":
        errors += _check_avatar(entry)
    if cls in ("rigged-avatar", "clip-set"):
        clips = _dict(entry.get("clips"))
        for name in sorted(clips):
            if isinstance(clips[name], dict):
                errors += _check_clip(name, clips[name])
    if cls == "clip-set":
        errors += _check_clip_set(entry)
    if cls == "static-prop":
        errors += _check_prop(entry)
    return errors


def _check_clip(name, clip):
    """R5: one clip's frames, contacts, looping, speed, idle variant and credit agree."""
    errors = []

    def bad(text):
        errors.append("R5: clip %r %s" % (name, text))

    start, end = clip.get("frame_start"), clip.get("frame_end")
    ranged = _number(start) and _number(end)
    if ranged and start > end:
        bad("starts at frame %s, after its end %s" % (start, end))
    for e in _list(clip.get("events")):
        frame = _dict(e).get("frame")
        if ranged and _number(frame) and not start <= frame <= end:
            bad("has an event on frame %s, outside %s to %s" % (frame, start, end))
    contacts = _dict(clip.get("contacts"))
    for foot in sorted(contacts):
        for pair in _list(contacts[foot]):
            if not isinstance(pair, list) or len(pair) != 2 or not all(_number(v) for v in pair):
                bad("has a contact of %r that is not a pair: %s" % (foot, pair))
            elif pair[0] > pair[1]:
                bad("has a contact of %r that ends before it starts: %s" % (foot, pair))
            elif ranged and not (start <= pair[0] and pair[1] <= end):
                bad("has a contact of %r outside %s to %s: %s" % (foot, start, end, pair))
    if clip.get("loop") is True and clip.get("one_shot") is True:
        bad("is both a loop and a one-shot")
    if "loop_endpoint" in clip:
        endpoint = clip["loop_endpoint"]
        if isinstance(endpoint, str) != (clip.get("loop") is True):
            bad("has loop_endpoint %r and loop %r" % (endpoint, clip.get("loop")))
    speed, method = clip.get("move_speed_mps"), clip.get("speed_method")
    if method == "none" and "move_speed_mps" in clip and not (_number(speed) and speed == 0):
        bad("has speed_method 'none' and a move speed of %s" % speed)
    elif method is None and _number(speed) and speed > 0:
        bad("has a move speed of %s and no speed_method" % speed)
    idle = _dict(clip.get("idle_variant"))
    low, high = idle.get("min_loops"), idle.get("max_loops")
    if _number(low) and _number(high) and low > high:
        bad("has an idle_variant whose min_loops %s is above max_loops %s" % (low, high))
    licence = _dict(clip.get("licence"))
    text = licence.get("credit_text")
    if licence.get("credit_required") is True and (not isinstance(text, str) or _BLANK.fullmatch(text)):
        bad("requires credit under %r and has no credit text" % licence.get("spdx"))
    return errors


def _check_clip_set(entry):
    """R6: the set has clips, they share its skeleton, and its licence is no wider than theirs."""
    errors = []
    clips = {n: c for n, c in _dict(entry.get("clips")).items() if isinstance(c, dict)}
    if not clips:
        errors.append("R6: the set has no clips")
    skeleton, licence = _dict(entry.get("skeleton")), _dict(entry.get("license_record"))
    for name in sorted(clips):
        clip_skeleton = _dict(clips[name].get("skeleton"))
        for key in ("id", "rig_sha256"):
            ours, theirs = clip_skeleton.get(key), skeleton.get(key)
            if isinstance(ours, str) and isinstance(theirs, str) and ours != theirs:
                errors.append("R6: clip %r has skeleton %s %r, the set %r" % (name, key, ours, theirs))
        clip_licence = _dict(clips[name].get("licence"))
        if (clip_licence.get("standalone_redistribution") is False
                and licence.get("standalone_redistributable") is not False):
            errors.append("R6: clip %r may not be redistributed on its own, and the set says it may" % name)
        spdx = clip_licence.get("spdx")
        if isinstance(spdx, str) and "-NC" in spdx.upper():
            if licence.get("status") == "clean":
                errors.append("R6: clip %r is under %r, and the set is marked clean" % (name, spdx))
            if licence.get("commercial_in_game") is not False:
                errors.append("R6: clip %r is under %r, and the set allows commercial use" % (name, spdx))
    return errors


def _check_prop(entry):
    """R7: triangles fall from LOD to LOD within the budget, the texture is within it, the bounds and
    the matrix have their sizes, and no file is named twice."""
    errors = []
    budget = _dict(entry.get("budget"))
    lods = [l for l in _list(entry.get("lods")) if isinstance(l, dict)]
    counts = [l.get("triangles") for l in lods]
    for i in range(1, len(counts)):
        if _number(counts[i - 1]) and _number(counts[i]) and counts[i] >= counts[i - 1]:
            errors.append("R7: LOD %d has %s triangles, not below LOD %d's %s" % (i, counts[i], i - 1, counts[i - 1]))
    limit = budget.get("triangles")
    if counts and _number(counts[0]) and _number(limit) and counts[0] > limit:
        errors.append("R7: LOD 0 has %s triangles, over the budget of %s" % (counts[0], limit))
    texture, texture_limit = entry.get("texture_px"), budget.get("texture_px")
    if _number(texture) and _number(texture_limit) and texture > texture_limit:
        errors.append("R7: texture_px %s is over the budget of %s" % (texture, texture_limit))
    bounds = _dict(entry.get("bounds"))
    low, high = _list(bounds.get("min")), _list(bounds.get("max"))
    for key, corner in (("min", low), ("max", high)):
        if key in bounds and len(corner) != 3:
            errors.append("R7: bounds.%s holds %d numbers, not 3" % (key, len(corner)))
    if len(low) == 3 and len(high) == 3:
        for axis, a, b in zip("xyz", low, high):
            if _number(a) and _number(b) and a > b:
                errors.append("R7: bounds.min is above bounds.max on %s: %s and %s" % (axis, a, b))
    normalisation = _dict(entry.get("normalisation"))
    if "matrix" in normalisation:
        rows = _list(normalisation["matrix"])
        if len(rows) != 4 or any(len(_list(row)) != 4 for row in rows):
            errors.append("R7: normalisation.matrix is not four rows of four numbers")
    files = [l.get("file") for l in lods] + [_dict(entry.get("collision")).get("file")]
    files = [f for f in files if isinstance(f, str)]
    for f in sorted(set(f for f in files if files.count(f) > 1)):
        errors.append("R7: file %r is named more than once" % f)
    return errors


def credits(entry):
    """What a clip-set's clips are owed: one row for each licence, kit and credit text, with whether
    the licence requires the credit and the names of the clips it covers, all sorted."""
    rows = {}
    if isinstance(entry, dict) and entry.get("class") == "clip-set":
        clips = _dict(entry.get("clips"))
        for name in sorted(clips):
            licence, source = _dict(_dict(clips[name]).get("licence")), _dict(_dict(clips[name]).get("source"))
            key = (str(licence.get("spdx")), str(source.get("kit")), str(licence.get("credit_text") or ""),
                   licence.get("credit_required") is True)
            rows.setdefault(key, []).append(name)
    return [{"spdx": k[0], "kit": k[1], "credit_text": k[2], "credit_required": k[3], "clips": rows[k]}
            for k in sorted(rows)]


def _check_avatar(entry):
    errors = []
    bones = set(_names(entry.get("bones"))) if isinstance(entry.get("bones"), list) else None
    humanoid = entry.get("humanoid") if isinstance(entry.get("humanoid"), dict) else None
    expressions = entry.get("expressions") if isinstance(entry.get("expressions"), dict) else None
    presets = entry.get("presets") if isinstance(entry.get("presets"), dict) else None
    gaze = entry.get("gaze") if isinstance(entry.get("gaze"), dict) else None
    springs = entry.get("springs") if isinstance(entry.get("springs"), dict) else None

    # R1 — humanoid <-> rig: every mapped key is a rig bone; gaze bones are rig bones; gaze slots are mapped.
    if humanoid is not None and bones is not None:
        for our in sorted(humanoid):
            if our not in bones:
                errors.append("R1: humanoid maps %r, which is not in bones" % our)
    if gaze is not None:
        if bones is not None:
            for b in _names(gaze.get("bones")):
                if b not in bones:
                    errors.append("R1: gaze.bones names %r, which is not in bones" % b)
        if humanoid is not None:
            mapped = set(v for v in humanoid.values() if isinstance(v, str))
            for slot in _names(gaze.get("humanoid_slots")):
                if slot not in mapped:
                    errors.append("R1: gaze.humanoid_slots names %r, which humanoid does not map" % slot)

    # R2 — the split: authored and the stubs partition declared; nominal_mm keys are authored.
    if expressions is not None:
        declared = _names(expressions.get("declared"))
        authored = _names(expressions.get("authored"))
        stubs = expressions.get("stubs") if isinstance(expressions.get("stubs"), dict) else {}
        stubbed = []
        for reason, names in sorted(stubs.items()):
            stubbed.extend(_names(names))
        for n in sorted(set(authored) & set(stubbed)):
            errors.append("R2: %r is both authored and a stub" % n)
        for n in sorted(set(authored) | set(stubbed)):
            if n not in set(declared):
                errors.append("R2: %r is authored or stubbed but not declared" % n)
        for n in sorted(set(declared) - set(authored) - set(stubbed)):
            errors.append("R2: %r is declared but neither authored nor given a stub reason" % n)
        if len(set(stubbed)) != len(stubbed):
            dupes = sorted(n for n in set(stubbed) if stubbed.count(n) > 1)
            errors.append("R2: stub names listed under two reasons: %s" % dupes)
        nominal = expressions.get("nominal_mm") if isinstance(expressions.get("nominal_mm"), dict) else {}
        for n in sorted(nominal):
            if n not in set(authored):
                errors.append("R2: nominal_mm names %r, which is not authored" % n)

    # R3 — presets: composed binds only authored shapes; composed and empty_by_design are disjoint;
    # overrides sit on composed presets.
    if presets is not None:
        composed = presets.get("composed") if isinstance(presets.get("composed"), dict) else {}
        empty = _names(presets.get("empty_by_design"))
        authored = set(_names(expressions.get("authored"))) if expressions is not None else None
        for preset, binds in sorted(composed.items()):
            for b in binds if isinstance(binds, list) else []:
                shape = b.get("shape") if isinstance(b, dict) else None
                if authored is not None and shape not in authored:
                    errors.append("R3: preset %r binds %r, which is not authored" % (preset, shape))
        for p in sorted(set(composed) & set(empty)):
            errors.append("R3: preset %r is both composed and empty_by_design" % p)
        overrides = presets.get("overrides") if isinstance(presets.get("overrides"), dict) else {}
        for p in sorted(overrides):
            if p not in composed:
                errors.append("R3: overrides set on %r, which composes nothing" % p)

    # R4 — springs: joints, centers and collider bones are rig bones; groups and colliders resolve;
    # names are unique.
    if springs is not None:
        colliders = [c for c in (springs.get("colliders") or []) if isinstance(c, dict)]
        groups = springs.get("collider_groups") if isinstance(springs.get("collider_groups"), dict) else {}
        chains = [c for c in (springs.get("chains") or []) if isinstance(c, dict)]
        collider_names = [c.get("name") for c in colliders]
        if len(set(collider_names)) != len(collider_names):
            errors.append("R4: collider names are not unique: %s" % sorted(set(n for n in collider_names if collider_names.count(n) > 1)))
        chain_names = [c.get("name") for c in chains]
        if len(set(chain_names)) != len(chain_names):
            errors.append("R4: chain names are not unique: %s" % sorted(set(n for n in chain_names if chain_names.count(n) > 1)))
        if bones is not None:
            for c in colliders:
                if c.get("bone") not in bones:
                    errors.append("R4: collider %r sits on %r, which is not in bones" % (c.get("name"), c.get("bone")))
            for ch in chains:
                for j in _names(ch.get("joints")):
                    if j not in bones:
                        errors.append("R4: chain %r joint %r is not in bones" % (ch.get("name"), j))
                center = ch.get("center")
                if isinstance(center, str) and center not in bones:
                    errors.append("R4: chain %r center %r is not in bones" % (ch.get("name"), center))
        for g, members in sorted(groups.items()):
            for m in _names(members):
                if m not in set(collider_names):
                    errors.append("R4: collider group %r names collider %r, which does not exist" % (g, m))
        for ch in chains:
            for g in _names(ch.get("collider_groups")):
                if g not in groups:
                    errors.append("R4: chain %r references collider group %r, which does not exist" % (ch.get("name"), g))
    return errors
