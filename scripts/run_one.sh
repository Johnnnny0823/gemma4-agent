#!/bin/bash
# Run two 40-task local evals one after another on Kaggle, fetch and merge each.
set -u
cd /c/Users/xnikz/gemma4-agent
export PYTHONIOENCODING=utf-8
K=johnsnowmanyoyoyo/gemma4-local-eval
log() { echo "$(date -u +%m-%dT%H:%M) $*"; }

run() {  # $1 = config dir name, $2 = label
  local ok=""
  for i in 1 2 3; do
    out=$(timeout 180 python scripts/kaggle_push.py kernel eval --model ${MODEL:-31b} \
      --set "SUBMISSION_DIR = 'experiments/configs/$1'" --set "SEEDS = [${4}]" --set "SUBSET = 40" \
      --set "TASK_LIST = 'experiments/valid_tasks.json'" --set "DEADLINE_HOURS = ${3}" 2>&1)
    if echo "$out" | grep -q "successfully pushed"; then ok=1; log "$2 pushed: $(echo "$out" | grep -o 'Kernel version [0-9]*')"; break; fi
    log "$2 push attempt $i failed: $(echo "$out" | grep -iE 'error|quota' | head -1)"; sleep 600
  done
  [ -z "$ok" ] && return 1
  sleep 120
  local st=""
  for i in $(seq 1 90); do  # up to 7.5 h; the notebook itself stops at 5.5 h
    st=$(timeout 60 kaggle kernels status $K 2>&1 | tail -1)
    case "$st" in *COMPLETE*|*ERROR*|*CANCEL*) break;; esac
    sleep 300
  done
  log "$2 status: $st"
  sleep 30
  for i in 1 2 3; do
    timeout 900 python scripts/kaggle_push.py fetch eval > "build/kaggle/output/fetch_$2.log" 2>&1 && break
    sleep 60
  done
  rm -rf "build/kaggle/output/eval_$2"; cp -r build/kaggle/output/eval "build/kaggle/output/eval_$2"
  python -I local_eval/merge_results.py build/kaggle/output/eval/results.csv experiments/results.csv "$1"
  log "$2 fetched into build/kaggle/output/eval_$2"
}

run "$1" "$2" "${3:-5.5}" "${4:-0}"
log "CHAIN DONE"
