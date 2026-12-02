"""Run the official swegemma Evaluator on public tasks and append per-task rows to a CSV.

Runs inside a Kaggle L4x4 notebook (internet off) after the wheelhouse install cell of
notebooks/kaggle_local_eval.ipynb. The harness calls mirror the host's notebook
"Getting Started - Gemma 4 Developer Agent" (ryanholbrook) and were checked against the
swegemma 0.2.11 / adk-submission 0.2.13 / adk-eval-core 0.1.0 wheel sources.

Timing columns: `seconds` is TaskResult.duration_seconds (Phase 1 setup + agent + Phase 2
verification). The 12 h scoring limit excludes Phase 2, so estimate_budget.py uses
`setup_seconds` (container A setup) + `agent_seconds` (agent loop) instead.

Usage (from the project root):
    python local_eval/run_eval.py --subset 20
    python local_eval/run_eval.py --experiment-id cap6 --submission-dir experiments/configs/cap6 --seed 1
    python local_eval/run_eval.py --task-list data/valid_tasks.json --seed 2

Rows are appended after every task, so a crashed session can be resumed by re-running the
same command (tasks already recorded for this experiment_id + seed are skipped).
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import faulthandler
import hashlib
import json
import random
import re
import shutil
import statistics
import sys
import threading
import time
import traceback
from collections import defaultdict
from pathlib import Path

KAGGLE_DATA = Path("/kaggle/input/competitions/gemma-4-developer-agent")
KAGGLE_MODELS = Path("/kaggle/input/models/google/gemma-4/other")
CSV_FIELDS = ["experiment_id", "config_hash", "task_id", "repo", "passed", "tool_calls",
              "first_edit_call", "patch_chars", "seconds", "setup_seconds", "agent_seconds", "seed"]
EDIT_TOOLS = {"edit_file", "write_file"}
FREE_TOOLS = {"submit_patch", "get_status"}  # do not count toward the tool budget
SUBSET_SEED = 0  # fixed so every experiment/seed sees the same --subset tasks
HARD_TIMEOUT_EXTRA_S = 600


MARKER_NAME = "current_task.json"
STARTUP_MARKER_ID = "__vllm_startup__"  # supervise.py gives up (no restart) if startup overruns


class TaskHardTimeout(Exception):
    pass


def record_killed_task(run_dir: Path, csv_path: Path, tasks: list, exp: str, chash: str,
                       seed: int | None) -> None:
    """A marker left over from a killed run means that task hung: record it as failed once."""
    marker = run_dir / MARKER_NAME
    if not marker.is_file():
        return
    info = json.loads(marker.read_text(encoding="utf-8"))
    task_id = info.get("task_id", "")
    if task_id == STARTUP_MARKER_ID:
        marker.unlink()
        return
    repo = next((t.repo for t in tasks if t.instance_id == task_id), "")
    if task_id and task_id not in already_done(csv_path, exp, seed):
        print(f"recording {task_id} as failed: the previous run was killed while it was running", flush=True)
        with (run_dir / "task_errors.log").open("a", encoding="utf-8") as f:
            f.write(f"===== {task_id}\nkilled by supervisor (task overran its hard timeout)\n")
        append_row(csv_path, {
            "experiment_id": exp, "config_hash": chash, "task_id": task_id, "repo": repo, "passed": 0,
            "tool_calls": "", "first_edit_call": "", "patch_chars": 0,
            "seconds": round(time.time() - info.get("started", time.time()), 1),
            "setup_seconds": "", "agent_seconds": "", "seed": "" if seed is None else seed,
        })
    marker.unlink()


def run_with_watchdog(fn, timeout_s: float):
    """Run fn() in a daemon thread and give up after timeout_s.

    The harness's own limits stop the agent loop and single commands, but not everything:
    on 2026-10-15 one task (fastapi_14361) blocked forever after its agent started and the
    run burned its full 12 h Kaggle session. A hung thread is abandoned (daemon, so it does
    not block interpreter exit) and the run moves on to the next task.
    """
    box: dict = {}

    def target():
        try:
            box["result"] = fn()
        except BaseException as e:  # re-raised in the caller's thread
            box["error"] = e

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        raise TaskHardTimeout(f"task exceeded hard timeout of {timeout_s:.0f}s; thread abandoned")
    if "error" in box:
        raise box["error"]
    return box["result"]


# ---------- helpers that do not need the harness (unit-testable anywhere) ----------

def config_hash(agent_dir: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(agent_dir.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(agent_dir).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


def prepare_agent_dir(src: Path, dst: Path, seed: int | None) -> Path:
    """Copy the submission and pin generate_content_config.seed in every sampling YAML."""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    if seed is None:
        return dst
    for y in [*dst.rglob("*.yaml"), *dst.rglob("*.yml")]:
        text = y.read_text(encoding="utf-8")
        # A sampling config is a top-level mapping with generation keys (included via !include).
        if re.search(r"^(temperature|top_p|max_output_tokens):", text, re.M) and "instruction:" not in text:
            text = re.sub(r"^seed:.*\n?", "", text, flags=re.M).rstrip("\n") + f"\nseed: {seed}\n"
            y.write_text(text, encoding="utf-8")
    return dst


def select_tasks(tasks: list, subset: int | None, task_ids: list[str] | None, task_list: Path | None) -> list:
    wanted: set[str] | None = None
    if task_ids:
        wanted = set(task_ids)
    elif task_list:
        data = json.loads(task_list.read_text(encoding="utf-8"))
        wanted = set(data if isinstance(data, list) else data["valid"])
    picked = [t for t in tasks if wanted is None or t.instance_id in wanted]
    if subset and subset < len(picked):
        picked = sorted(random.Random(SUBSET_SEED).sample(picked, subset), key=lambda t: t.instance_id)
    return picked


def first_edit_call(trace_path: Path) -> int | None:
    """1-based budget-counted tool-call index of the first edit_file/write_file, or None.

    Traces are ATIF v1.7 (adk_eval_core.tracing.atif): steps[].tool_calls[].function_name.
    """
    if not trace_path.is_file():
        return None
    try:
        data = json.loads(trace_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    names = [tc.get("function_name", "") for step in data.get("steps", []) for tc in step.get("tool_calls", [])]
    n = 0
    for name in names:
        if name in FREE_TOOLS:
            continue
        n += 1
        if name in EDIT_TOOLS:
            return n
    return None


def already_done(csv_path: Path, experiment_id: str, seed: int | None) -> set[str]:
    if not csv_path.is_file():
        return set()
    with csv_path.open(newline="", encoding="utf-8") as f:
        return {r["task_id"] for r in csv.DictReader(f)
                if r["experiment_id"] == experiment_id and r["seed"] == ("" if seed is None else str(seed))}


def append_row(csv_path: Path, row: dict) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    new = not csv_path.is_file()
    with csv_path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def load_eval_section(agent_dir: Path) -> dict:
    import yaml
    cfg = agent_dir / "eval_config.yaml"
    raw = yaml.safe_load(cfg.read_text(encoding="utf-8")) if cfg.is_file() else {}
    return (raw or {}).get("evaluation", raw or {})


# ---------- harness-dependent parts (Kaggle only) ----------

def start_vllm(agent_dir: Path, model_root: Path):
    import torch
    from adk_submission import VllmConfig, VllmServer, discover_adapters
    from adk_submission.discovery import discover_declared_models
    from swegemma.config import ALLOWED_ADAPTER_EXTENSIONS

    models = discover_declared_models(agent_dir)
    assert len(models) == 1, f"expected exactly one declared model, got {sorted(models)}"
    model = next(iter(models))
    model_path = model_root / model / "2"
    assert model_path.exists(), f"model weights not found at {model_path}; attach the model input"

    adapters = discover_adapters(str(agent_dir), adapter_extensions=ALLOWED_ADAPTER_EXTENSIONS)
    adapter_map = getattr(adapters, "adapters", None) or {}
    ranks = [r for a in adapter_map.values() if (r := getattr(a, "rank", None))]
    gpus = torch.cuda.device_count() if torch.cuda.is_available() else 1
    extra = (("--hf-overrides", '{"architectures": ["Gemma4ForCausalLM"], "model_type": "gemma4"}')
             if model == "gemma-4-12b-it-qat-w4a16-ct" else ())
    cfg = VllmConfig(
        model=str(model_path), port=8000, host="127.0.0.1",
        tool_call_parser="gemma4", reasoning_parser="gemma4", max_model_len=32768,
        dtype="bfloat16" if torch.cuda.is_available() and torch.cuda.is_bf16_supported() else "auto",
        gpu_memory_utilization=0.90, enable_auto_tool_choice=True,
        enable_lora=bool(adapter_map), max_loras=max(1, len(adapter_map)),
        max_lora_rank=max(ranks) if ranks else 128, scheduler_reserve_full_isl=False,
        tensor_parallel_size=4 if gpus >= 4 else (2 if gpus >= 2 else 1),
        startup_timeout=60 * 20, extra_args=extra,
    )
    server = VllmServer(cfg, adapter_manifest=adapters)
    server.start()
    registry = server.create_model_registry(aliases=[model], model_prefix="openai/", api_key="EMPTY")
    return server, registry, adapters


def build_evaluator(agent_dir: Path, data_dir: Path, results_dir: Path, registry, adapters, sandbox: str):
    from google.adk.agents.context_cache_config import ContextCacheConfig
    from google.adk.apps._configs import EventsCompactionConfig
    from swegemma.config import EvalConfig, build_submission_limits
    from swegemma.evaluate import Evaluator

    ev = load_eval_section(agent_dir)
    turns = ev.get("max_turns", ev.get("max_llm_calls"))
    limits, gen_constraints = build_submission_limits()
    cfg = EvalConfig(
        tasks_path=data_dir / "tasks.jsonl", snapshots_dir=data_dir / "snapshots",
        results_dir=results_dir, submission_dir=agent_dir, models=registry, sandbox=sandbox,
        # Scorer default is "no limit"; the notebook defaults below only apply if a key is missing.
        timeout_seconds=int(ev.get("timeout_seconds", 300)),
        verification_timeout_seconds=int(ev.get("verification_timeout_seconds", 300)),
        max_time_minutes=float(ev.get("max_time_minutes", 60.0)),
        max_tool_calls=int(ev.get("max_tool_calls", 100)),
        max_turns=int(turns) if turns is not None else None,
        limits=limits, generation_constraints=gen_constraints, adapter_manifest=adapters,
        context_cache_config=ContextCacheConfig(min_tokens=2048, ttl_seconds=1800, cache_intervals=10),
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=15, overlap_size=2, token_threshold=14336, event_retention_size=5),
        graph_dir=str(data_dir / "graphs"), embeddings_dir=str(data_dir / "embeddings"),
        wheels_dir=data_dir / "wheels", verbose=False,
        display_mode="quiet",  # no rich live display: its output volume was implicated in the run freezes
    )
    return Evaluator(cfg)


def summarize(csv_path: Path, experiment_id: str, seed: int | None) -> None:
    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["experiment_id"] == experiment_id
                and r["seed"] == ("" if seed is None else str(seed))]
    if not rows:
        return
    passed = sum(r["passed"] == "1" for r in rows)
    secs = [float(r["agent_seconds"] or 0) + float(r["setup_seconds"] or 0) for r in rows]
    by_repo: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        by_repo[r["repo"]][0] += r["passed"] == "1"
        by_repo[r["repo"]][1] += 1
    edits = [int(r["first_edit_call"]) for r in rows if r["first_edit_call"]]
    print(f"\n=== {experiment_id} seed={seed}: {passed}/{len(rows)} passed ({passed / len(rows):.1%}) ===")
    print(f"setup+agent seconds/task: mean {statistics.mean(secs):.0f}, max {max(secs):.0f} (counts toward 12 h)")
    print(f"empty patches: {sum(r['patch_chars'] == '0' for r in rows)}; "
          f"first edit by call #12: {sum(e <= 12 for e in edits)}/{len(rows)}")
    for repo, (p, n) in sorted(by_repo.items()):
        print(f"  {repo:<20} {p}/{n}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--submission-dir", type=Path, default=Path("submission"))
    ap.add_argument("--experiment-id", help="defaults to the submission dir name")
    ap.add_argument("--seed", type=int, help="pins generate_content_config.seed; repeat runs with different seeds")
    ap.add_argument("--subset", type=int, help="random N tasks (fixed sample across experiments)")
    ap.add_argument("--task-ids", nargs="+")
    ap.add_argument("--task-list", type=Path, help="JSON list (or {'valid': [...]}) of task ids, e.g. gold-validated")
    ap.add_argument("--data-dir", type=Path, default=KAGGLE_DATA)
    ap.add_argument("--model-root", type=Path, default=KAGGLE_MODELS)
    ap.add_argument("--work-dir", type=Path, default=Path("/kaggle/working/eval"))
    ap.add_argument("--csv", type=Path, default=Path("experiments/results.csv"))
    ap.add_argument("--sandbox", choices=["subprocess", "docker"], default="subprocess")
    args = ap.parse_args()

    exp = args.experiment_id or args.submission_dir.resolve().name
    run_dir = args.work_dir / f"{exp}_seed{'none' if args.seed is None else args.seed}"
    agent_dir = prepare_agent_dir(args.submission_dir, run_dir / "agent", args.seed)
    chash = config_hash(args.submission_dir)

    from swegemma.models import load_tasks
    tasks = select_tasks(load_tasks(args.data_dir / "tasks.jsonl"), args.subset, args.task_ids, args.task_list)
    record_killed_task(run_dir, args.csv, tasks, exp, chash, args.seed)
    done = already_done(args.csv, exp, args.seed)
    todo = [t for t in tasks if t.instance_id not in done]
    print(f"experiment={exp} config_hash={chash} seed={args.seed}: {len(todo)} to run, {len(done)} already recorded")
    if not todo:
        summarize(args.csv, exp, args.seed)
        return 0

    from swegemma.context import SwegemmaContext

    if args.sandbox == "subprocess":
        sys.path.insert(0, str(Path(__file__).parent))
        import subprocess_deps
        subprocess_deps.patch()  # per-task dependency pins (see module docstring)

    t0 = time.monotonic()
    startup_marker = run_dir / MARKER_NAME
    startup_marker.write_text(json.dumps({"task_id": STARTUP_MARKER_ID, "started": time.time()}))
    server, registry, adapters = start_vllm(agent_dir, args.model_root)
    startup_marker.unlink(missing_ok=True)
    startup_s = time.monotonic() - t0
    print(f"vLLM startup took {startup_s:.0f}s  (feeds OVERHEAD_MINUTES in scripts/estimate_budget.py)")
    (run_dir / "vllm_startup_seconds.txt").write_text(f"{startup_s:.1f}\n")  # Kaggle logs can come back empty
    try:
        evaluator = build_evaluator(agent_dir, args.data_dir, run_dir / "results", registry, adapters, args.sandbox)
        cfg = evaluator.config
        # Agent budget + generous room for container setup and Phase 2 verification (pytest <= 300 s).
        hard_timeout_s = (cfg.budget.time_minutes or 60) * 60 + HARD_TIMEOUT_EXTRA_S
        stack_dump_after_s = (cfg.budget.time_minutes or 60) * 60 + 300  # before supervise.py's +900 kill
        stacks = (run_dir / "stacks.log").open("a", encoding="utf-8")
        for i, task in enumerate(todo, 1):
            print(f"[{i}/{len(todo)}] {task.instance_id}", flush=True)
            marker = run_dir / MARKER_NAME  # watched by local_eval/supervise.py from another process
            marker.write_text(json.dumps({"task_id": task.instance_id, "started": time.time()}))
            # If this task freezes the process, faulthandler's C-level timer still dumps every
            # thread's stack (works even with the GIL held) -> pinpoints where it hangs.
            stacks.write(f"\n===== armed for {task.instance_id} at {time.strftime('%H:%M:%S')}\n")
            stacks.flush()
            faulthandler.dump_traceback_later(stack_dump_after_s, repeat=True, file=stacks)
            # Same construction as Evaluator.run(); passing it in exposes the agent/setup timers.
            ctx = SwegemmaContext(
                docker_manager=evaluator.docker, container_id="", problem_statement=task.problem_statement,
                hints_text=getattr(task, "hints_text", "") or "", task=task, repo=task.repo,
                graph_dir=cfg.graph_dir, embeddings_dir=cfg.embeddings_dir, budget=cfg.budget, harness=cfg.harness,
            )
            try:
                result = run_with_watchdog(
                    lambda: asyncio.run(evaluator.evaluate_task(task=task, task_index=i, total_tasks=len(todo),
                                                                context=ctx)),
                    hard_timeout_s)
            except Exception:  # one bad or hung task must not lose the whole multi-hour run
                err = traceback.format_exc()
                with (run_dir / "task_errors.log").open("a", encoding="utf-8") as f:
                    f.write(f"===== {task.instance_id}\n{err}\n")
                print(f"  -> EXCEPTION (recorded as failed, see task_errors.log): {err.splitlines()[-1]}", flush=True)
                append_row(args.csv, {
                    "experiment_id": exp, "config_hash": chash, "task_id": task.instance_id, "repo": task.repo,
                    "passed": 0, "tool_calls": ctx.tool_calls_used, "first_edit_call": "", "patch_chars": 0,
                    "seconds": round(time.perf_counter() - ctx.task_start_time, 1), "setup_seconds": "",
                    "agent_seconds": round(ctx.agent_elapsed_seconds, 1),
                    "seed": "" if args.seed is None else args.seed,
                })
                marker.unlink(missing_ok=True)
                faulthandler.cancel_dump_traceback_later()
                continue
            patch = (result.agent_patch or "").strip()
            setup_s = (ctx.agent_start_time - ctx.task_start_time) if ctx.agent_start_time is not None else None
            row = {
                "experiment_id": exp, "config_hash": chash, "task_id": task.instance_id, "repo": task.repo,
                "passed": int(bool(result.resolved)), "tool_calls": result.tool_calls,
                "first_edit_call": first_edit_call(
                    run_dir / "results" / "traces" / f"trace_{task.instance_id.replace('/', '__')}.json") or "",
                "patch_chars": len(patch),
                "seconds": round(result.duration_seconds, 1),
                "setup_seconds": "" if setup_s is None else round(setup_s, 1),
                "agent_seconds": round(ctx.agent_elapsed_seconds, 1),
                "seed": "" if args.seed is None else args.seed,
            }
            append_row(args.csv, row)
            marker.unlink(missing_ok=True)
            faulthandler.cancel_dump_traceback_later()
            print(f"  -> passed={row['passed']} tools={row['tool_calls']} first_edit={row['first_edit_call'] or '-'} "
                  f"patch={row['patch_chars']} setup={row['setup_seconds']}s agent={row['agent_seconds']}s "
                  f"total={row['seconds']}s" + (f" error={result.error[:120]!r}" if result.error else ""), flush=True)
    finally:
        server.stop()
    summarize(args.csv, exp, args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
