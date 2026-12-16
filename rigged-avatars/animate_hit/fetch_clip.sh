#!/usr/bin/env bash
# WI 2901, on ai: copy one finished clip's evidence from gtr, check its frames by sha256, and measure it.
#   fetch_clip.sh CLIP DRIVE_FRAMES_DIR
# Frames go to work/gtr/<clip>; the record, the submission and the container's logs to findings/gtr/.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
clip=$1 drive=$2
py=/home/notdave/Documents/projects/asset-harness/2d/cliptools/.venv/bin/python
mkdir -p "$here/work/gtr" "$here/findings/gtr/runs" "$here/findings/gtr/measures"
rsync -a "gtr:wi2901/data/out/$clip" "$here/work/gtr/"
rsync -a "gtr:wi2901/data/runs/$clip.*" "$here/findings/gtr/runs/"
rsync -a --exclude object_info.json --exclude current gtr:wi2901/logs "$here/findings/gtr/"
diff <(ssh gtr "cd wi2901/data/out/$clip && sha256sum *" </dev/null) <(cd "$here/work/gtr/$clip" && sha256sum ./* | sed 's# \./# #')
echo "$clip: $(find "$here/work/gtr/$clip" -name '*.png' | wc -l) frames match by sha256"
"$py" "$here/hit_measure.py" "$here/work/gtr/$clip" "$drive" --json "$here/findings/gtr/measures/$clip.json"
