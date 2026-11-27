"""Output frame k -> source time, for a target fps F against the clip's source fps S over frames a..b."""


def source_time(k, a, b, src_fps, fps, loop=True):
    if b <= a:
        raise ValueError(f"clip {a}..{b} is shorter than one source frame")
    step = k * src_fps / fps
    if loop:
        return a + step % (b - a)
    return min(a + step, b)


def source_times(n, a, b, src_fps, fps, loop=True):
    return [source_time(k, a, b, src_fps, fps, loop) for k in range(n)]
