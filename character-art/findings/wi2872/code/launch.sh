setsid -f sh -c 'ps -o pid=,args= -p $$ > ~/wi2872/logs/batch.pid; bash ~/wi2872/code/run_batch.sh' > ~/wi2872/logs/launch.log 2>&1 < /dev/null
