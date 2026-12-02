"""Summarise where each task's agent time went, from ATIF v1.7 traces written by run_eval.py.

Finding that motivated it (v4base, 31B on L4x4): tool execution is negligible; the agent loop
is bound by token generation at ~30-35 tok/s, so a 4.5 min cap buys only ~8-9k completion
tokens per task, and a few 2-4k-token turns eat a large share of that.

Usage:
    python local_eval/analyze_traces.py <run_dir>/results/traces [--results experiments/results.csv
        --experiment-id v4base] [--out experiments/analysis_v4base.md]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
from pathlib import Path

EDIT_TOOLS = {"edit_file", "write_file"}
FREE_TOOLS = {"submit_patch", "get_status"}


def summarise(trace_path: Path) -> dict:
    data = json.loads(trace_path.read_text(encoding="utf-8"))
    steps = data.get("steps", [])
    agent = [s for s in steps if s.get("source") == "agent"]
    comps = [(s.get("metrics") or {}).get("completion_tokens") or 0 for s in agent]
    texts = [m if isinstance(m := s.get("message") or "", str) else json.dumps(m) for s in agent]
    code_chars = sum(len(b) for t in texts for b in re.findall(r"```.*?```", t, flags=re.S))
    times = [s.get("extra", {}).get("elapsed_s") for s in steps]
    times = [t for t in times if t is not None]
    start, end = (min(times), max(times)) if times else (0.0, 0.0)

    calls, first_edit_call, first_edit_t, tokens_before_edit = 0, None, None, sum(comps)
    submitted = budget_hit = False
    for i, s in enumerate(agent):
        for tc in s.get("tool_calls") or []:
            name = tc.get("function_name", "")
            if name not in FREE_TOOLS:
                calls += 1
            if name in EDIT_TOOLS and first_edit_call is None:
                first_edit_call, first_edit_t = calls, s["extra"].get("elapsed_s")
                tokens_before_edit = sum(comps[:i + 1])
            if name == "submit_patch":
                submitted = True
            obs = str((s.get("observation") or {}).get("content", ""))
            if "BudgetExceeded" in obs:
                budget_hit = True  # a free submit_patch often follows; the budget is still what ended it
    end_reason = "tool budget" if budget_hit else "submitted" if submitted else "time/turns"
    gen_s = end - start
    return {
        "task": trace_path.stem.removeprefix("trace_"),
        "turns": len(agent),
        "tool_calls": calls,
        "completion_tokens": sum(comps),
        "tok_per_s": sum(comps) / gen_s if gen_s > 0 else 0.0,
        "biggest_turn": max(comps, default=0),
        "top3_share": sum(sorted(comps)[-3:]) / sum(comps) if sum(comps) else 0.0,
        "code_share": code_chars / max(sum(map(len, texts)), 1),
        "first_edit_call": first_edit_call,
        "first_edit_s": None if first_edit_t is None else first_edit_t - start,
        "tokens_before_edit": tokens_before_edit,
        "end_reason": end_reason,
        "agent_s": gen_s,
    }


def fmt(v) -> str:
    if v is None:
        return "-"
    return f"{v:.2f}" if isinstance(v, float) and v < 1 else (f"{v:.0f}" if isinstance(v, float) else str(v))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("trace_dir", type=Path)
    ap.add_argument("--results", type=Path, help="results.csv, to add the passed column")
    ap.add_argument("--experiment-id")
    ap.add_argument("--out", type=Path, help="write the Markdown report here instead of stdout")
    args = ap.parse_args()

    passed = {}
    if args.results and args.results.is_file():
        with args.results.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if args.experiment_id in (None, r["experiment_id"]):
                    passed[r["task_id"]] = r["passed"]

    rows = [summarise(p) for p in sorted(args.trace_dir.glob("trace_*.json"))]
    if not rows:
        raise SystemExit(f"no trace_*.json in {args.trace_dir}")
    cols = ["task", "passed", "turns", "tool_calls", "completion_tokens", "tok_per_s", "biggest_turn",
            "top3_share", "code_share", "first_edit_call", "first_edit_s", "tokens_before_edit", "end_reason", "agent_s"]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        r["passed"] = passed.get(r["task"], "?")
        lines.append("| " + " | ".join(fmt(r[c]) for c in cols) + " |")

    tps = statistics.mean(r["tok_per_s"] for r in rows)
    edited = [r for r in rows if r["first_edit_call"] is not None]
    lines += [
        "",
        f"- tasks: {len(rows)}; mean generation speed {tps:.1f} tok/s "
        f"(=> {tps * 60:.0f} completion tokens per minute of max_time_minutes)",
        f"- mean completion tokens/task {statistics.mean(r['completion_tokens'] for r in rows):.0f}; "
        f"3 biggest turns hold {statistics.mean(r['top3_share'] for r in rows):.0%} of them on average; "
        f"``` code blocks are {statistics.mean(r['code_share'] for r in rows):.0%} of the agent's text",
        f"- end reasons: " + ", ".join(f"{k} {sum(r['end_reason'] == k for r in rows)}"
                                       for k in ("submitted", "tool budget", "time/turns")),
        f"- edited: {len(edited)}/{len(rows)}; first edit at tool call "
        f"{sorted(r['first_edit_call'] for r in edited)}",
    ]
    report = "\n".join(lines) + "\n"
    if args.out:
        args.out.write_text(report, encoding="utf-8")
        print(f"wrote {args.out}")
    print(report)


if __name__ == "__main__":
    main()
