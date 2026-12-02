"""Check that ~120 hidden tasks finish inside the 12-hour scoring limit.

Confirmed by Kaggle staff (discussion "Scoring-run questions", 2026-09):
  * tasks run SEQUENTIALLY;
  * eval_config fields that are omitted have NO limit;
  * exceeding 12 h currently errors the whole submission (score 0).
So the worst case (every task hits max_time_minutes) is what must fit.

The 12 h covers one-time vLLM startup + per-task sandbox setup + agent time;
Phase 2 grading is excluded.

Usage:
    python scripts/estimate_budget.py                          # worst case + stats from experiments/results.csv
    python scripts/estimate_budget.py --experiment-id exp03 --lora
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
from pathlib import Path

import yaml

N_TASKS = 120
SETUP_SECONDS = 30       # per-task setup: measured 3-9 s (subprocess); headroom for Docker on the scorer
OVERHEAD_MINUTES = 7     # one-time vLLM startup: measured 380 s for 31B on L4x4 (2026-10-15)
LIMIT_HOURS = 12.0
MARGIN_HOURS = 1.0
LORA_SLOWDOWN = 1.11
Z_99 = 2.33


def total_hours(per_task_s: float, n_tasks: int = N_TASKS, setup_s: float = SETUP_SECONDS,
                overhead_min: float = OVERHEAD_MINUTES) -> float:
    return (overhead_min * 60 + n_tasks * (per_task_s + setup_s)) / 3600


def safe_cap_minutes(limit_h: float, n_tasks: int = N_TASKS, setup_s: float = SETUP_SECONDS,
                     overhead_min: float = OVERHEAD_MINUTES) -> float:
    """Largest max_time_minutes whose worst case fits within limit_h."""
    return ((limit_h * 3600 - overhead_min * 60) / n_tasks - setup_s) / 60


def load_eval_config(path: Path) -> dict:
    if not path.is_file():
        return {}
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("evaluation", {}) or {}


def load_times(path: Path, experiment_id: str | None) -> tuple[list[float], list[float]]:
    """(agent seconds per task, setup seconds per task) from local_eval/run_eval.py's CSV.

    Falls back to the total `seconds` column (which also includes Phase 2 verification,
    so it over-estimates) for rows written before agent_seconds existed.
    """
    if not path.is_file():
        return [], []
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if experiment_id:
        rows = [r for r in rows if r.get("experiment_id") == experiment_id]
    agent = [float(r.get("agent_seconds") or r["seconds"]) for r in rows if r.get("agent_seconds") or r.get("seconds")]
    setup = [float(r["setup_seconds"]) for r in rows if r.get("setup_seconds")]
    return agent, setup


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--eval-config", type=Path, default=Path("submission/eval_config.yaml"))
    ap.add_argument("--results", type=Path, default=Path("experiments/results.csv"))
    ap.add_argument("--experiment-id", help="only use rows of this experiment from results.csv")
    ap.add_argument("--tasks", type=int, default=N_TASKS)
    ap.add_argument("--setup-seconds", type=float,
                    help=f"per-task setup; default: measured mean from results, else {SETUP_SECONDS}")
    ap.add_argument("--overhead-minutes", type=float, default=OVERHEAD_MINUTES)
    ap.add_argument("--limit-hours", type=float, default=LIMIT_HOURS)
    ap.add_argument("--margin-hours", type=float, default=MARGIN_HOURS)
    ap.add_argument("--lora", action="store_true", help="apply the ~11%% LoRA generation slowdown to measured times")
    args = ap.parse_args()

    ev = load_eval_config(args.eval_config)
    seconds, setups = load_times(args.results, args.experiment_id)
    if args.setup_seconds is None:
        # Use a high percentile, not the mean: setup is added to every task in the worst case.
        args.setup_seconds = (statistics.quantiles(setups, n=10)[-1] if len(setups) >= 10
                              else max(setups) if setups else SETUP_SECONDS)
    common = dict(n_tasks=args.tasks, setup_s=args.setup_seconds, overhead_min=args.overhead_minutes)
    safe_h = args.limit_hours - args.margin_hours
    print(f"assumptions : {args.tasks} tasks sequential, setup {args.setup_seconds:.0f}s/task, "
          f"one-time overhead {args.overhead_minutes:g} min, hard limit {args.limit_hours:g}h (target {safe_h:g}h)")
    print(f"safe cap    : max_time_minutes <= {safe_cap_minutes(safe_h, **common):.2f} (target), "
          f"<= {safe_cap_minutes(args.limit_hours, **common):.2f} (hard limit)\n")

    if "max_time_minutes" not in ev:
        print(f"FAIL: {args.eval_config} has no evaluation.max_time_minutes -> scorer applies NO per-task limit; "
              f"one stuck task can blow the 12 h budget.")
        return 1
    cap_s = float(ev["max_time_minutes"]) * 60
    worst_h = total_hours(cap_s, **common)
    print(f"max_time_minutes={cap_s / 60:g}: worst case (every task hits the cap) = {worst_h:.2f}h")

    if seconds:
        scaled = [min(s * (LORA_SLOWDOWN if args.lora else 1.0), cap_s) for s in seconds]
        mean = statistics.mean(scaled)
        sd = statistics.stdev(scaled) if len(scaled) > 1 else 0.0
        hit = sum(s >= cap_s * 0.98 for s in scaled) / len(scaled)
        exp_h = total_hours(mean, **common)
        p99_h = exp_h + Z_99 * sd * args.tasks**0.5 / 3600
        print(f"measured    : {len(scaled)} tasks, agent mean {mean:.0f}s, sd {sd:.0f}s, {hit:.0%} hit the cap"
              + (f"; setup {args.setup_seconds:.0f}s (p90, or max if <10 of {len(setups)} rows)" if setups else "")
              + (" [LoRA x1.11]" if args.lora else ""))
        print(f"              expected {exp_h:.2f}h, ~99th percentile {p99_h:.2f}h "
              f"(assumes hidden tasks behave like local ones; they come from private repos)")
    else:
        print(f"measured    : no rows in {args.results}; run local eval to get the real time distribution")

    if worst_h > args.limit_hours:
        print(f"\nFAIL: worst case {worst_h:.2f}h exceeds the {args.limit_hours:g}h hard limit -> possible score 0.")
        return 1
    if worst_h > safe_h:
        print(f"\nWARN: worst case {worst_h:.2f}h is inside the {args.margin_hours:g}h safety margin.")
    else:
        print("\nOK: worst case fits with margin.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
