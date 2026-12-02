#!/bin/bash
# WI 2882: one a2882.py job per call into the running wi2882 container, under WI 2900's guards. The container runs
# with --disable-pinned-memory --disable-async-offload. Each job has a time limit; after each, the server log is
# searched for a model that did not fit ("loaded partially", "offloaded"), and the kernel log for "Bad page", "Oops"
# or "Corrupted page". The text encoder's "Unloaded partially" is allowed under those flags only. On a stall, an error
# or any hit, it stops at once and touches nothing. Run detached; the done file holds the status.
#   run_guarded.sh TAG LIMIT_S ROUTE SEED:NAME [SEED:NAME ...]
set -u
W=$HOME/wi2882; TAG=$1; LIMIT=$2; ROUTE=$3; shift 3
for job in "$@"; do
  seed=${job%%:*}; name=${job#*:}
  echo "$(date +%T) $name: start"
  if ! timeout "$LIMIT" python3 "$W/code/a2882.py" --dir "$W" --route "$ROUTE" --seeds "$seed" --only "$name"; then
    echo "$(date +%T) $name: STALL or error within ${LIMIT}s; stopping, nothing touched"; exit 3
  fi
  hits=$(podman logs wi2882 2>&1 | grep -c -i -w -E "loaded partially|offloaded")
  if [ "$hits" != 0 ]; then
    echo "$(date +%T) $name: $hits partial-load line(s) in the server log; stopping, nothing touched"; exit 5
  fi
  k=$(dmesg | grep -c -i -E "bad page|oops|corrupted page")
  if [ "$k" != 0 ]; then
    echo "$(date +%T) $name: $k kernel line(s) Bad page/Oops/Corrupted page; stopping, nothing touched"; exit 6
  fi
  echo "$(date +%T) $name: guards clear ($(podman logs wi2882 2>&1 | grep -c -i 'unloaded partially') text-encoder partial unloads so far)"
done
echo "$(date +%T) plan done"
