"""Pure predicates for the runner's two destructive decisions: where it may write, and what it may delete on ai2."""
import re
from pathlib import Path

MKTEMP_DIR = re.compile(r"/tmp/tmp\.[A-Za-z0-9]{10}")


def may_write(out, protected):
    """(allowed, reason). Refuses an output folder that is, is inside, or contains a protected folder (the rig's and the
    table's folders), after resolving symlinks."""
    o = Path(out).resolve()
    for p in protected:
        q = Path(p).resolve()
        if o == q:
            return False, f"output {out} is the protected folder {p}"
        if q in o.parents:
            return False, f"output {out} is inside the protected folder {p}"
        if o in q.parents:
            return False, f"output {out} contains the protected folder {p}"
    return True, "ok"


def may_remove_remote(path):
    """True only for a whole `mktemp -d` path: /tmp/tmp. and ten letters or digits, nothing before or after."""
    return isinstance(path, str) and MKTEMP_DIR.fullmatch(path) is not None
