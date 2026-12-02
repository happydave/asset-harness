"""Loop period and gait-phase frame picking over matted RGBA frames."""
from clipio import ClipError
from vendor.comfy_sprite_lab import gait

SIGNALS = {"side": gait.leg_spread, "front": gait.foot_lift, "back": gait.foot_lift}


def even(length, n):
    return [round(i * (length - 1) / n) for i in range(n)]


def pick(frames, n, loop=True, view="side", period=None):
    """Report {period, start, picks, fell_back, signal}. Picks are clip frame indices in phase order.

    A given `period` is used instead of the search, and must be one the search scores: max(4, n // 2) to
    int(0.8 * (m - 1)) for m frames."""
    m = len(frames)
    if period is not None and not loop:
        raise ClipError(f"a period ({period}) applies to a loop, not a one-shot")
    if not loop:
        return {"loop": False, "period": None, "start": 0, "picks": even(m, n), "fell_back": False, "signal": None}
    if view not in SIGNALS:
        raise ValueError(f"unknown view {view!r}; use one of {sorted(SIGNALS)}")
    p, scores, base = gait.period(frames, n)
    if period is not None:
        if period not in scores:
            lo, hi = max(4, n // 2), int(0.8 * (m - 1))
            span = f"{lo}-{hi}" if scores else f"none ({lo}-{hi} is empty)"
            raise ClipError(f"period {period}: a {m}-frame clip with {n} picks can be given periods {span}")
        p = period
    elif p is None:
        return {"loop": True, "period": None, "start": 0, "picks": even(m, n), "fell_back": True, "signal": None,
                "reason": "no period in the search range" if not scores else
                          f"best period scores {min(scores.values()):.3f} > 0.7 x mean pairwise {base:.3f}"}
    signal = [SIGNALS[view](f[..., 3] > 0) for f in frames[:p]]
    start = max(range(p), key=lambda t: signal[t])
    picks = []
    for i in range(n):
        k = start + round(i * p / n)
        picks.append(k - p if k >= m else k)
    rep = {"loop": True, "period": p, "start": start, "picks": picks, "fell_back": False,
           "signal": view, "period_score": scores[p], "mean_pairwise": base}
    if period is not None:
        rep["period_given"] = True
    return rep
