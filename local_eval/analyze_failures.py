"""Classify each task of a run by how far the agent got, comparing its edits with the gold patch.

Categories (first match wins):
  passed          the hidden tests passed
  no_edit         the agent never edited a file (empty patch)
  never_found     it never opened/searched any file the gold patch changes
  found_not_edit  it looked at a gold file but edited only other files
  partial_files   it edited some gold files but not all of them
  wrong_fix       it edited every gold file, yet the tests failed (wrong logic or a regression)

The gold patch is only one valid fix, so "never_found"/"found_not_edit" can occasionally be a valid
fix in another place; read the trace before drawing conclusions about a single task.

Usage:
    python local_eval/analyze_failures.py --tasks data/tasks.jsonl --results experiments/results.csv \
        --run v6cap8=build/kaggle/output/eval_v6_40/eval/v6cap8_seed0/results/traces \
        --run v6c40=build/kaggle/output/eval_v6c40_40/eval/v6c40_seed0/results/traces \
        --task-list experiments/subset40.json --out experiments/failures_v6_40.md
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

EDIT_TOOLS = {"edit_file", "write_file"}
FREE_TOOLS = {"submit_patch", "get_status"}
ORDER = ["passed", "no_edit", "never_found", "found_not_edit", "partial_files", "wrong_fix"]


def gold_files(patch: str) -> set[str]:
    return {m.group(1) for m in re.finditer(r"^\+\+\+ b/(\S+)", patch, re.M)}


def trace_summary(path: Path, gold: set[str]) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    calls, edited, first_seen, first_edit = 0, set(), None, None
    for step in data.get("steps", []):
        for tc in step.get("tool_calls") or []:
            name, args = tc.get("function_name", ""), tc.get("arguments") or {}
            if name not in FREE_TOOLS:
                calls += 1
            text = json.dumps(args, ensure_ascii=False)
            if first_seen is None and any(g in text for g in gold):
                first_seen = calls
            if name in EDIT_TOOLS and args.get("filepath"):
                edited.add(str(args["filepath"]).removeprefix("/workspace/").removeprefix("./"))
                first_edit = first_edit or calls
            # in-place edits through the shell
            if name == "run_command" and re.search(r"sed -i|> *\S+\.py|open\([^)]*['\"]w", text):
                edited |= {g for g in gold if g in text}
        obs = str((step.get("observation") or {}).get("content", ""))
        if first_seen is None and any(g in obs for g in gold):  # e.g. a grep result naming the file
            first_seen = calls
    return {"calls": calls, "edited": edited, "first_seen": first_seen, "first_edit": first_edit}


def classify(passed: bool, s: dict, gold: set[str]) -> str:
    if passed:
        return "passed"
    if not s["edited"]:
        return "no_edit"
    hit = s["edited"] & gold
    if not hit:
        return "found_not_edit" if s["first_seen"] is not None else "never_found"
    return "wrong_fix" if gold <= s["edited"] else "partial_files"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", type=Path, default=Path("data/tasks.jsonl"))
    ap.add_argument("--results", type=Path, default=Path("experiments/results.csv"))
    ap.add_argument("--run", action="append", required=True, metavar="EXPERIMENT_ID=TRACE_DIR")
    ap.add_argument("--seed", default="0")
    ap.add_argument("--task-list", type=Path)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    tasks = {t["instance_id"]: t for t in map(json.loads, args.tasks.read_text(encoding="utf-8").splitlines())}
    rows = list(csv.DictReader(args.results.open(encoding="utf-8")))
    wanted = json.loads(args.task_list.read_text()) if args.task_list else None
    runs = [r.split("=", 1) for r in args.run]

    table: dict[str, dict[str, tuple[str, dict]]] = {}
    for exp, tdir in runs:
        res = {r["task_id"]: r for r in rows if r["experiment_id"] == exp and r["seed"] == args.seed}
        for tid, r in res.items():
            if wanted and tid not in wanted:
                continue
            trace = Path(tdir) / f"trace_{tid}.json"
            gold = gold_files(tasks[tid]["patch"])
            s = trace_summary(trace, gold) if trace.is_file() else {"calls": 0, "edited": set(), "first_seen": None, "first_edit": None}
            table.setdefault(tid, {})[exp] = (classify(r["passed"] == "1", s, gold), s)

    lines = ["| category | " + " | ".join(e for e, _ in runs) + " |", "|---|" + "---|" * len(runs)]
    counts = {e: Counter(v[e][0] for v in table.values() if e in v) for e, _ in runs}
    for c in ORDER:
        lines.append(f"| {c} | " + " | ".join(str(counts[e][c]) for e, _ in runs) + " |")
    lines += ["", "| task | gold files | " + " | ".join(f"{e} (category, first saw gold @call, first edit @call, edited)" for e, _ in runs) + " |",
              "|---|---|" + "---|" * len(runs)]
    for tid in sorted(table):
        gold = sorted(gold_files(tasks[tid]["patch"]))
        cells = []
        for e, _ in runs:
            if e not in table[tid]:
                cells.append("-")
                continue
            c, s = table[tid][e]
            cells.append(f"{c}, {s['first_seen'] or '-'}, {s['first_edit'] or '-'}, {', '.join(sorted(s['edited'])) or '-'}")
        lines.append(f"| {tid} | {', '.join(gold)} | " + " | ".join(cells) + " |")
    report = "\n".join(lines) + "\n"
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
