"""The decision whether the tool may write under an output folder: a pure predicate, separate from any write."""
import os
import stat
from pathlib import Path


def _resolve(path):
    try:
        return Path(path).resolve(), None
    except (RuntimeError, OSError) as e:
        return None, f"{path} cannot be resolved ({e})"


def may_write(out, protected, reads=()):
    """(allowed, reason). Refuses an output path that is, is inside, or contains any protected folder (the input clip
    folders and the anchor's folder), after resolving symlinks. `out` is the output folder, or the file itself for a
    command that writes one named file. Also refuses a path that cannot be resolved (a symlink loop), an existing file
    with more than one hard link (writing it would rewrite the file under its other names too), and an `out` that one of
    `reads`, the files the command read, resolves to. Reads the file system only to resolve and stat paths."""
    o, err = _resolve(out)
    if err:
        return False, err
    for p in protected:
        q, err = _resolve(p)
        if err:
            return False, err
        if o == q:
            return False, f"output {out} is the protected folder {p}"
        if q in o.parents:
            return False, f"output {out} is inside the protected folder {p}"
        if o in q.parents:
            return False, f"output {out} contains the protected folder {p}"
    try:
        st = os.stat(o)
    except FileNotFoundError:
        return True, "ok"
    except OSError as e:
        return False, f"{out} cannot be read ({e})"
    if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
        return False, f"{out} is a file with {st.st_nlink} hard links"
    return spares_reads([out], reads)


def may_write_under(out, targets, protected, reads=(), makes=()):
    """(allowed, reason) for writing each of `targets` under the output folder `out`. Refuses when `out` is refused, and
    when any target, resolved, is not strictly inside the resolved `out` (a link leading out, a `..` or absolute name),
    is refused by `may_write` (it reaches a protected folder, is hard-linked, or loops), or resolves to a file in
    `reads`. Also refuses two targets that are one file, an `out` that `mkdir` cannot make, and a target whose folder
    neither exists nor is `out` or one of `makes`, the folders the command creates, and a target the user may not
    write (`can_write`)."""
    ok, reason = may_write(out, protected)
    if not ok:
        return ok, reason
    o, _ = _resolve(out)
    for t in targets:
        r, err = _resolve(t)
        if err:
            return False, err
        if o not in r.parents:
            return False, f"{t} resolves to {r}, outside the output folder {out}"
        ok, reason = may_write(t, protected)
        if not ok:
            return ok, reason
    ok, reason = distinct(targets)
    if not ok:
        return ok, reason
    ok, reason = folders_exist(out, targets, makes)
    if not ok:
        return ok, reason
    for t in targets:
        ok, reason = can_write(t)
        if not ok:
            return ok, reason
    return spares_reads(targets, reads)


def distinct(targets):
    """(allowed, reason). Refuses two targets that resolve to one path: the second write would replace the first."""
    seen = {}
    for t in targets:
        r, err = _resolve(t)
        if err:
            return False, err
        if r in seen:
            also = "" if Path(t) == Path(seen[r]) else f" (also as {seen[r]})"
            return False, f"{t} would be written twice{also}"
        seen[r] = t
    return True, "ok"


def makeable(folder):
    """(allowed, reason). Whether `mkdir(parents=True, exist_ok=True)` can create or keep `folder`: the first of the path
    as given and its parents that exists, even as a link, must be a folder. A dangling link or a file there is refused."""
    for p in (Path(folder), *Path(folder).parents):
        if os.path.lexists(p):
            if os.path.isdir(p):
                return True, "ok"
            return False, f"{folder} cannot be made: {p} is not a folder"
    return True, "ok"


def folders_exist(out, targets, makes=()):
    """(allowed, reason). Refuses an `out` that `mkdir` cannot make, and a target whose folder is not `out`, not a
    folder in `makes` that `mkdir` can make, and not an existing folder. Both the parent of the resolved path and the
    parent of the path as given are checked: resolving folds `sub/..` away, but the write still walks `sub`."""
    ok, reason = makeable(out)
    if not ok:
        return ok, reason
    o, err = _resolve(out)
    if err:
        return False, err
    made, named = {o}, {Path(out)}
    for m in makes:
        if not makeable(m)[0]:
            continue
        q, err = _resolve(m)
        if err:
            return False, err
        made.add(q); named.add(Path(m))
    for t in targets:
        r, err = _resolve(t)
        if err:
            return False, err
        if r.parent not in made and not os.path.isdir(r.parent):
            return False, f"{t} needs the folder {r.parent}, which is not a folder that exists or is made"
        p = Path(t).parent
        if p not in named and not os.path.isdir(p):
            return False, f"{t} needs the folder {p}, which is not a folder that exists or is made"
    return True, "ok"


MAX_LINKS = 40   # Linux's limit on the links one path lookup follows


def may_write_file(path, protected, reads=()):
    """(allowed, reason) for writing one named file. Refuses what `may_write` refuses; a file whose folder is not an
    existing folder: the parent of the resolved path, and the parent of the path as given; a path that is a folder, or
    a link to one; a link, or a link in its chain, whose target's folder as written is not an existing folder (resolving
    folds `gone/..` away, but the write walks `gone`); a chain of more than MAX_LINKS links; and what `can_write`
    refuses."""
    ok, reason = may_write(path, protected, reads)
    if not ok:
        return ok, reason
    r, err = _resolve(path)
    if err:
        return False, err
    for folder in (r.parent, Path(path).parent):
        if not os.path.isdir(folder):
            return False, f"{path} needs the folder {folder}, which is not a folder that exists"
    if os.path.isdir(r):
        return False, f"{path} is a folder"
    hop = str(path)
    for _ in range(MAX_LINKS):
        if not os.path.islink(hop):
            break
        nxt = os.path.join(os.path.dirname(hop), os.readlink(hop))
        folder = os.path.dirname(nxt) or "."
        if not os.path.isdir(folder):
            return False, f"{path} links to {nxt}, whose folder {folder} is not a folder that exists"
        hop = nxt
    else:
        if os.path.islink(hop):
            return False, f"{path} passes through more than {MAX_LINKS} links"
    return can_write(path)


def can_write(path):
    """(allowed, reason). Whether the user may write the file `path`, resolved: an existing file or device must be
    writable; an existing folder is not opened, so it passes; otherwise the file is created, and the first existing
    folder of its parent and their parents, where the file or the missing folders are made, must be writable and
    searchable. A path whose stat fails counts as absent. Reads the file system only to resolve, stat and `access`."""
    r, err = _resolve(path)
    if err:
        return False, err
    if os.path.exists(r):
        if os.path.isdir(r):
            return True, "ok"
        if not os.access(r, os.W_OK):
            return False, f"{path} is not writable"
        return True, "ok"
    for p in r.parents:
        if os.path.exists(p):
            if not os.access(p, os.W_OK | os.X_OK):
                return False, f"{path} needs write permission in {p}"
            return True, "ok"
    return True, "ok"


def spares_reads(targets, reads):
    """(allowed, reason). Refuses when any of `targets`, resolved, is the resolved path of a file in `reads`: the write
    would replace a file the command read, which may be that file's only copy."""
    read = {}
    for p in reads:
        q, err = _resolve(p)
        if err:
            return False, err
        read.setdefault(q, p)
    for t in targets:
        r, err = _resolve(t)
        if err:
            return False, err
        if r in read:
            return False, f"{t} is the file {read[r]} it reads"
    return True, "ok"
