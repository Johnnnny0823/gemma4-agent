"""Positive/negative control for local verification: which public tasks can we trust?

The subprocess sandbox venv uses system site-packages, so test-only deps missing from the
Kaggle image (inline_snapshot, dirty_equals) are installed on the host from extra_wheels/
by the notebooks before this runs.

For every task, runs the scorer's own Phase 2 (`swegemma.harness.verification.verify_task`)
twice in a fresh sandbox:
  * empty patch  -> must NOT resolve (otherwise the task is free / the env shadows /workspace)
  * gold `patch` -> must resolve     (otherwise the env is missing deps or is broken)
Only tasks passing both go into experiments/valid_tasks.json; local experiments should run
with `run_eval.py --task-list experiments/valid_tasks.json`.

Needs no GPU or model: run it in a CPU Kaggle notebook after the wheelhouse install cell.
Results are appended per task to experiments/gold_check.jsonl, so re-running resumes.

Usage (from the project root):
    python local_eval/gold_check.py --limit 6          # smoke test
    python local_eval/gold_check.py                    # all 129 tasks (~2 verifications each)
    python local_eval/gold_check.py --summarize-only   # rebuild valid_tasks.json from the jsonl
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

KAGGLE_DATA = Path("/kaggle/input/competitions/gemma-4-developer-agent")
MISSING_MODULE_RE = re.compile(r"No module named '([^']+)'")
SITE_PACKAGES_RE = re.compile(r"/(?:dist|site)-packages/(requests|httpx|fastapi|rich|starlette)/")


def classify_failure(output: str, error: str | None) -> str:
    """Short reason for a failed gold run (or a passing empty run)."""
    text = f"{error or ''}\n{output}"
    if m := MISSING_MODULE_RE.search(text):
        return f"missing module: {m.group(1).split('.')[0]}"
    if m := SITE_PACKAGES_RE.search(text):
        return f"installed {m.group(1)} shadows /workspace"
    if "Failed to apply" in text:
        return "patch did not apply"
    if "timed out" in text.lower() or "TimeoutExceeded" in text:
        return "timeout"
    if "JUnit" in text or "no passing tests" in text:
        return "junit validation"
    if re.search(r"\b\d+ failed\b", text):
        return "tests failed"
    if "error" in text.lower():
        return "collection/other error"
    return "unknown"


def load_rows(jsonl: Path) -> list[dict]:
    if not jsonl.is_file():
        return []
    return [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(rows: list[dict], out_json: Path) -> dict:
    valid = sorted(r["task_id"] for r in rows if r["gold_resolved"] and not r["empty_resolved"])
    gold_fail = [r for r in rows if not r["gold_resolved"]]
    empty_pass = sorted(r["task_id"] for r in rows if r["empty_resolved"])
    by_repo: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        by_repo[r["repo"]][0] += r["task_id"] in valid
        by_repo[r["repo"]][1] += 1
    reasons = Counter(r["gold_reason"] for r in gold_fail)
    data = {
        "valid": valid,
        "gold_fail": {r["task_id"]: r["gold_reason"] for r in gold_fail},
        "empty_pass": empty_pass,
        "summary": {"checked": len(rows), "valid": len(valid),
                    "by_repo": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_repo.items())},
                    "gold_fail_reasons": dict(reasons.most_common())},
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"\nvalid: {len(valid)}/{len(rows)} checked tasks -> {out_json}")
    for repo, frac in data["summary"]["by_repo"].items():
        print(f"  {repo:<20} {frac}")
    if reasons:
        print("gold failures:", ", ".join(f"{k} x{v}" for k, v in reasons.most_common()))
    if empty_pass:
        print(f"empty patch passed (task gives no signal): {', '.join(empty_pass)}")
    return data


async def verify_once(verify_task, sandbox, cfg, task, paths, patch: str) -> tuple[bool, str, str | None, float]:
    snap, base, patch_path = paths
    t0 = time.perf_counter()
    res = await verify_task(sandbox, cfg, task, snap, base_snapshot_path=base, patch_path=patch_path,
                            agent_patch=patch, start_time=t0)
    return bool(res.resolved), res.test_output or "", res.error, time.perf_counter() - t0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=KAGGLE_DATA)
    ap.add_argument("--work-dir", type=Path, default=Path("/kaggle/working/gold_check"))
    ap.add_argument("--jsonl", type=Path, default=Path("experiments/gold_check.jsonl"))
    ap.add_argument("--out", type=Path, default=Path("experiments/valid_tasks.json"))
    ap.add_argument("--task-ids", nargs="+")
    ap.add_argument("--limit", type=int, help="check only the first N unchecked tasks")
    ap.add_argument("--sandbox", choices=["subprocess", "docker"], default="subprocess")
    ap.add_argument("--verification-timeout", type=int, default=300, help="scorer uses 300 s")
    ap.add_argument("--summarize-only", action="store_true")
    ap.add_argument("--recheck-failed", action="store_true",
                    help="drop rows that are not valid and check those tasks again (e.g. after adding test deps)")
    args = ap.parse_args()

    rows = load_rows(args.jsonl)
    if args.recheck_failed and rows:
        keep = [r for r in rows if r["gold_resolved"] and not r["empty_resolved"]]
        print(f"--recheck-failed: keeping {len(keep)} valid rows, re-checking {len(rows) - len(keep)}")
        args.jsonl.write_text("".join(json.dumps(r) + "\n" for r in keep), encoding="utf-8")
        rows = keep
    if args.summarize_only:
        summarize(rows, args.out)
        return 0

    from adk_submission import ModelRegistry
    from swegemma.config import EvalConfig
    from swegemma.deduplication import resolve_task_snapshot_paths
    from swegemma.evaluate import Evaluator
    from swegemma.harness.verification import verify_task
    from swegemma.models import load_tasks

    if args.sandbox == "subprocess":
        sys.path.insert(0, str(Path(__file__).parent))
        import subprocess_deps
        subprocess_deps.patch()  # per-task dependency pins (see module docstring)

    args.work_dir.mkdir(parents=True, exist_ok=True)
    cfg = EvalConfig(
        tasks_path=args.data_dir / "tasks.jsonl", snapshots_dir=args.data_dir / "snapshots",
        results_dir=args.work_dir, submission_dir=args.work_dir, models=ModelRegistry(),
        sandbox=args.sandbox, wheels_dir=args.data_dir / "wheels",
        verification_timeout_seconds=args.verification_timeout, display_mode="quiet",
    )
    sandbox = Evaluator(cfg).docker  # same SubprocessManager / ContainerManager the evaluator uses

    done = {r["task_id"] for r in rows}
    tasks = [t for t in load_tasks(cfg.tasks_path)
             if t.instance_id not in done and (not args.task_ids or t.instance_id in args.task_ids)]
    if args.limit:
        tasks = tasks[: args.limit]
    print(f"{len(tasks)} tasks to check, {len(done)} already in {args.jsonl}")

    args.jsonl.parent.mkdir(parents=True, exist_ok=True)
    for i, task in enumerate(tasks, 1):
        paths = resolve_task_snapshot_paths(cfg.snapshots_dir, task.instance_id, task.repo)
        e_ok, e_out, e_err, e_s = asyncio.run(verify_once(verify_task, sandbox, cfg, task, paths, ""))
        g_ok, g_out, g_err, g_s = asyncio.run(verify_once(verify_task, sandbox, cfg, task, paths, task.patch))
        row = {
            "task_id": task.instance_id, "repo": task.repo,
            "empty_resolved": e_ok, "gold_resolved": g_ok,
            "gold_reason": "" if g_ok else classify_failure(g_out, g_err),
            "empty_reason": classify_failure(e_out, e_err) if e_ok else "",
            "gold_seconds": round(g_s, 1), "empty_seconds": round(e_s, 1),
            "gold_output_tail": "" if g_ok else (g_err or "")[:300] + "\n" + g_out[-1500:],
        }
        with args.jsonl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        status = "VALID" if g_ok and not e_ok else ("gold FAIL: " + row["gold_reason"] if not g_ok else "empty PASSES")
        print(f"[{i}/{len(tasks)}] {task.instance_id}: {status}  (empty {e_s:.0f}s, gold {g_s:.0f}s)", flush=True)

    summarize(load_rows(args.jsonl), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
