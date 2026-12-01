#!/bin/bash
# Run one a2784.py plan detached; the done file holds the exit status.  run.sh TAG ARGS...
tag=$1; shift
d=$HOME/wi2784
cd "$d" || exit 1
setsid -f sh -c "ps -o pid=,args= -p \$\$ > $d/logs/$tag.pid; python3 $d/code/a2784.py --dir $d $* > $d/logs/$tag.log 2>&1; echo \$? > $d/logs/$tag.done.tmp; mv $d/logs/$tag.done.tmp $d/logs/$tag.done" < /dev/null > /dev/null 2>&1
