"""Record a downloaded kit: its zip's sha256, its extraction beside the zip, its licence `.txt` archived
in `licences/`, and its record in `sources.json`. Reading the licence is a person's or an agent's step,
between `show` and `record`; nothing here decides what a licence says.

    python3 kits.py show ZIP                      extract next to the zip and print every .txt in full
    python3 kits.py record KIT_ID ZIP --txt NAME --licence SPDX --title T --version V --page URL \
        --downloaded YYYY-MM-DD --publisher P --tier T --reading TEXT [--credit TEXT] [--extracted DIR]
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path

import records

HERE = Path(__file__).resolve().parent
STANDALONE = {"CC0-1.0": True, "CC-BY-4.0": True, "LicenseRef-QAL-1.0": False}


def extracted_dir(zip_path):
    return Path(zip_path).parent / "extracted"


def extract(zip_path):
    """Extract the zip beside itself, refusing any member that would land outside the folder."""
    dest = extracted_dir(zip_path)
    dest.mkdir(exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            target = (dest / info.filename).resolve()
            if root not in target.parents and target != root:
                raise ValueError(f"{zip_path}: member {info.filename!r} would land outside {dest}")
        z.extractall(dest)
    return dest


def licence_texts(dest):
    return sorted(p for p in Path(dest).rglob("*") if p.is_file() and p.suffix.lower() == ".txt")


def show(zip_path):
    dest = extract(zip_path)
    print(f"zip sha256 {records.sha256_file(zip_path)}; extracted to {dest}")
    for p in licence_texts(dest):
        print(f"===== {p.relative_to(dest)} =====")
        print(p.read_text(errors="replace"))
    return dest


def record(kit_id, zip_path, txt_name, licence, title, version, page, downloaded, reading, credit="",
           sources=records.SOURCES, root=HERE, extracted=None, publisher="", tier=""):
    """Archive the named licence text and write the kit's record. Refuses a licence outside the
    accepted set, and a `.txt` that is not in the extraction."""
    if licence not in STANDALONE:
        raise ValueError(f"{kit_id}: licence {licence!r} is not one this tool records; held for the owner")
    dest = Path(extracted) if extracted else extracted_dir(zip_path)
    matches = [p for p in licence_texts(dest) if str(p.relative_to(dest)) == txt_name]
    if len(matches) != 1:
        raise ValueError(f"{kit_id}: {txt_name!r} is not a .txt in {dest}")
    archived = Path(root) / "licences" / f"{kit_id}-{version}-{downloaded}.txt".replace(" ", "_")
    archived.parent.mkdir(exist_ok=True)
    shutil.copyfile(matches[0], archived)
    with open(sources) as fh:
        doc = json.load(fh)
    doc["kits"][kit_id] = {
        "publisher": publisher,
        "title": title, "version": version, "tier": tier, "page": page,
        "downloaded": downloaded, "zip_sha256": records.sha256_file(zip_path),
        "extracted": str(dest),
        "licence": licence,
        "licence_files": [{"path": str(archived.relative_to(root)), "sha256": records.sha256_file(archived)}],
        "standalone_redistribution": STANDALONE[licence],
        "credit_required": bool(credit), "credit_text": credit,
        "reading": reading,
    }
    with open(sources, "w") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    return doc["kits"][kit_id]


def main(argv):
    if len(argv) >= 2 and argv[0] == "show":
        show(argv[1])
        return 0
    if len(argv) >= 3 and argv[0] == "record":
        opt = {argv[i].lstrip("-"): argv[i + 1] for i in range(3, len(argv) - 1, 2)}
        missing = [k for k in ("txt", "licence", "title", "version", "page", "downloaded", "publisher", "tier",
                               "reading") if k not in opt]
        if missing:
            print(f"missing options: {', '.join('--' + k for k in missing)}", file=sys.stderr)
            return 2
        rec = record(argv[1], argv[2], opt["txt"], opt["licence"], opt["title"], opt["version"], opt["page"],
                     opt["downloaded"], opt["reading"], opt.get("credit", ""), extracted=opt.get("extracted"),
                     publisher=opt["publisher"], tier=opt["tier"])
        print(json.dumps(rec, indent=1))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
