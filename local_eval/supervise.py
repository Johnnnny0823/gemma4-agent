"""Out-of-process watchdogs for run_eval.py, so a frozen run can never burn the GPU quota.

History: three runs (2026-10-15, -18, -18) froze mid-task and ran into Kaggle's 12 h cancel,
which keeps no outputs. In the third one even this supervisor's deadline never fired, because
it then ran inside the notebook kernel and the kernel itself got stuck (child output went
through the kernel's stdout pipe; the supervisor's own print()/wait() calls could block too).

Layers, outermost first (each one works even if every layer inside it is frozen):
1. notebook cell -> run_detached(): only sleeps and polls; at the hard end it SIGKILLs the
   process group and fires pkill without waiting, then returns so the notebook can save outputs.
2. coreutils `timeout -s KILL`: kills the supervisor process tree if it overruns its deadline.
3. supervise(): kills + relaunches run_eval when a task's marker goes stale (a stale vLLM
   startup marker means give up, since relaunching would hang the same way), and stops
   everything at the deadline.
4. run_eval.py's in-process thread watchdog and faulthandler stack dumps.

run_eval.py writes <run_dir>/current_task.json when a task (or vLLM startup) starts and
deletes it when done; a relaunched run_eval records the stale task as failed and resumes.

CLI (what the notebook launches):
    python local_eval/supervise.py --work-dir /kaggle/working/eval --hard-timeout 1170 \
        --deadline 3600 -- python -u local_eval/run_eval.py ...
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

STARTUP_MARKER_ID = "__vllm_startup__"  # keep in sync with run_eval.py
# Inside the supervisor never pkill "run_eval.py": the supervisor's own argv contains it.
# run_eval itself dies via killpg; these are its children that started their own sessions.
CHILD_PATTERNS = ("vllm", "swegemma_sandbox")
ALL_PATTERNS = ("supervise.py", "run_eval.py", *CHILD_PATTERNS)  # notebook side only


def _fire_and_forget(args: list[str]) -> None:
    """Start a helper without ever waiting on it (a wait is exactly what can hang)."""
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=(os.name == "posix"))
    except OSError:
        pass


def _killpg(pid: int) -> None:
    try:
        if hasattr(os, "killpg"):
            os.killpg(pid, signal.SIGKILL)
        else:  # Windows (local tests only)
            os.kill(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def kill_leftovers(patterns: tuple[str, ...] = CHILD_PATTERNS) -> None:
    """SIGKILL every process matching patterns, without waiting for anything."""
    if os.name == "posix":
        for pattern in patterns:
            _fire_and_forget(["pkill", "-9", "-f", pattern])


def _kill_tree(proc: subprocess.Popen) -> None:
    _killpg(proc.pid)
    # Bounded wait only: a process stuck in uninterruptible sleep (e.g. a GPU/NCCL wait) does
    # not die on SIGKILL, and an unbounded wait() would freeze this supervisor too.
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        heartbeat("kill: child did not exit within 60s after SIGKILL; continuing anyway")
    kill_leftovers()  # children that started their own sessions (vLLM workers, sandboxes)
    time.sleep(15)  # let the GPUs free their memory before a relaunch


HEARTBEAT = Path(os.environ.get("SUPERVISOR_LOG", "/kaggle/working/supervisor.log"))


def heartbeat(msg: str) -> None:
    """Append-only log in /kaggle/working: survives even if stdout/kernel logs are lost."""
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    try:
        with HEARTBEAT.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def stale_marker(work_dir: Path, hard_timeout_s: float, startup_timeout_s: float) -> dict | None:
    for f in work_dir.glob("*/current_task.json"):
        try:
            info = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        limit = startup_timeout_s if info.get("task_id") == STARTUP_MARKER_ID else hard_timeout_s
        if time.time() - info.get("started", time.time()) > limit:
            return info
    return None


def supervise(cmd: list[str], work_dir: Path, hard_timeout_s: float, max_restarts: int = 8,
              poll_s: float = 30, deadline_s: float | None = None,
              startup_timeout_s: float = 1800) -> int:
    """Run cmd; restart it whenever a task overruns. Returns the final exit code.

    deadline_s: stop everything after this many seconds so the notebook can still save its
    outputs (a kernel cancelled at Kaggle's 12 h limit keeps nothing).
    Exit codes: child's own code, 2 = deadline, 3 = vLLM startup hung, 1 = too many restarts.
    """
    end = time.time() + deadline_s if deadline_s else None
    for attempt in range(max_restarts + 1):
        # Child output goes to a file, never an inherited pipe: on 2026-10-18 the run froze right
        # after a print(), consistent with an unread pipe filling up under the harness's output.
        log_path = HEARTBEAT.parent / f"run_eval_attempt{attempt + 1}.log"
        with open(log_path, "a", encoding="utf-8", errors="replace") as logf:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                                    start_new_session=(os.name == "posix"))
        heartbeat(f"start attempt {attempt + 1} pid={proc.pid}")
        polls, killed = 0, False
        while proc.poll() is None:
            time.sleep(poll_s)
            polls += 1
            if polls % 10 == 0:
                marker = next(iter(work_dir.glob("*/current_task.json")), None)
                try:
                    current = marker.read_text()[:80] if marker else "none"
                except OSError:
                    current = "?"
                heartbeat(f"alive; current={current}")
            if end and time.time() > end:
                heartbeat("deadline reached; stopping so outputs can be saved")
                _kill_tree(proc)
                return 2
            info = stale_marker(work_dir, hard_timeout_s, startup_timeout_s)
            if info and info.get("task_id") == STARTUP_MARKER_ID:
                heartbeat(f"vLLM startup exceeded {startup_timeout_s:.0f}s; giving up (a relaunch would hang too)")
                _kill_tree(proc)
                return 3
            if info:
                heartbeat(f"{info.get('task_id')} exceeded {hard_timeout_s:.0f}s; killing run "
                          f"(restart {attempt + 1}/{max_restarts})")
                _kill_tree(proc)
                killed = True
                break
        if not killed:
            heartbeat(f"run_eval exited with code {proc.returncode}")
            return proc.returncode
    heartbeat("too many restarts, giving up")
    return 1


def run_detached(cmd: list[str], log_path: Path, hard_end_s: float, poll_s: float = 30) -> int | None:
    """Notebook side: run cmd in its own session and return by hard_end_s no matter what.

    The loop only sleeps and calls poll() (a non-blocking waitpid), so nothing a frozen child
    does can block it. Returns the exit code, or None if the run had to be killed.
    """
    end = time.time() + hard_end_s
    with open(log_path, "a", encoding="utf-8", errors="replace") as logf:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                                start_new_session=(os.name == "posix"))
    while proc.poll() is None:
        if time.time() > end:
            _killpg(proc.pid)
            kill_leftovers(ALL_PATTERNS)
            time.sleep(15)
            return None
        time.sleep(poll_s)
    if proc.returncode != 0:  # e.g. `timeout` killed a frozen supervisor: its run_eval may live on
        kill_leftovers(ALL_PATTERNS)
        time.sleep(15)
    return proc.returncode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--hard-timeout", type=float, required=True, help="seconds per task before a kill")
    ap.add_argument("--deadline", type=float, required=True, help="seconds for the whole run")
    ap.add_argument("--startup-timeout", type=float, default=1800)
    ap.add_argument("--poll", type=float, default=30)
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="-- run_eval command")
    args = ap.parse_args()
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    heartbeat(f"supervisor pid={os.getpid()} deadline={args.deadline:.0f}s cmd={' '.join(cmd)}")
    rc = supervise(cmd, args.work_dir, args.hard_timeout, poll_s=args.poll, deadline_s=args.deadline,
                   startup_timeout_s=args.startup_timeout)
    kill_leftovers()  # even after a clean exit: a surviving vLLM worker would block the next seed's GPUs
    time.sleep(10)
    return rc


if __name__ == "__main__":
    sys.exit(main())
