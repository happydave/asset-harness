"""Bone maps from a source rig onto the target: one entry per target bone, never by name similarity."""

POLICIES = ("map", "aim", "rest", "follow", "root")
FEET_KEYS = ("foot_l", "ball_l", "foot_r", "ball_r")


def validate_map(mapping, target_bones, source_bones):
    """Why `mapping` is unusable, or None. Every target bone is accounted for, every named source bone
    exists, and no source bone feeds two target bones."""
    entries = mapping["bones"]
    missing = sorted(set(target_bones) - set(entries))
    if missing:
        return f"map leaves target bones unaccounted for: {missing}"
    extra = sorted(set(entries) - set(target_bones))
    if extra:
        return f"map names bones the target lacks: {extra}"
    used = {}
    for tgt, e in entries.items():
        if e["policy"] not in POLICIES:
            return f"{tgt}: unknown policy {e['policy']!r}"
        src = e.get("source")
        if e["policy"] in ("map", "aim"):
            if src not in source_bones:
                return f"{tgt}: source bone {src!r} is not in the source rig"
            if src in used:
                return f"source bone {src!r} feeds both {used[src]} and {tgt}"
            used[src] = tgt
    if mapping.get("hips") not in source_bones:
        return f"hips bone {mapping.get('hips')!r} is not in the source rig"
    feet = mapping.get("feet", {})
    for key in FEET_KEYS:
        if feet.get(key) not in source_bones:
            return f"feet[{key!r}] = {feet.get(key)!r} is not in the source rig"
    return None
