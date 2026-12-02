"""Per-task dependency pinning for swegemma's subprocess sandbox (Kaggle has no Docker).

In subprocess mode swegemma's `install_test_dependencies` is a no-op, so every task runs
against the Kaggle image's packages. Old fastapi snapshots then break on the image's
Starlette 1.x (`Router.__init__() got an unexpected keyword argument 'on_startup'`).

`patch()` swaps in a version that, inside each sandbox, reads /workspace/pyproject.toml and
pip-installs the newest wheel from the competition's wheels/ (host path) that satisfies each
[project].dependencies requirement, into the sandbox venv (--no-deps, --no-index). The venv
has no pip of its own but sees the host's pip through system site-packages.

Call `patch()` before creating the Evaluator / calling verify_task.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# Runs inside the sandbox with the venv's python3; paths are rewritten by the sandbox manager.
_PIN_SCRIPT = r'''
import pathlib, re, subprocess, sys, tomllib
ws, wheels = pathlib.Path("/workspace"), pathlib.Path(__WHEELS__)
pp = ws / "pyproject.toml"
if not pp.exists() or not wheels.is_dir():
    print("skip: pyproject", pp.exists(), "wheels", wheels, wheels.is_dir())
    sys.exit(0)
norm = lambda n: re.sub(r"[-_.]+", "-", n).lower()
have = {norm(w.name.split("-")[0]) for w in wheels.glob("*.whl")}
deps = tomllib.loads(pp.read_text()).get("project", {}).get("dependencies", [])
reqs = []
for d in deps:
    d = d.split(";")[0].strip()
    name = re.match(r"[A-Za-z0-9_.\-]+", d)
    if name and norm(name.group()) in have:
        reqs.append(d)
if not reqs:
    print("skip: no dependency has a wheel")
    sys.exit(0)
base = [sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--no-index", "--find-links", str(wheels)]
if subprocess.run(base + reqs).returncode != 0:
    for r in reqs:  # one bad requirement must not block the others
        subprocess.run(base + [r])
print("pinned:", " ".join(reqs))
'''


PIN_LOG = Path(os.environ.get("PIN_LOG", "/kaggle/working/pin_log.jsonl"))
_PROBE = ("cd /workspace && python3 -c 'import sys, starlette; "
          "print(sys.executable, starlette.__version__, starlette.__file__)' 2>&1 | tail -1")


def _install_for_subprocess(docker, container_id, repo="", *, fast_path=True, config=None):
    # The subprocess sandbox runs on the host and never stages /wheels, so use the host path.
    from swegemma.harness.container_setup import resolve_wheels_dir
    wheels = resolve_wheels_dir(config)
    script = _PIN_SCRIPT.replace("__WHEELS__", repr(str(wheels) if wheels else "/nonexistent"))
    cmd = "cd /workspace && python3 - <<'SWEGEMMA_PIN'\n" + script + "\nSWEGEMMA_PIN"
    res = docker.exec(container_id, cmd)
    if res.exit_code != 0:
        logger.warning("dependency pinning failed for %s: %s", repo, (res.stderr or res.stdout)[-500:])
    probe = docker.exec(container_id, _PROBE) if "fastapi" in repo else None
    try:  # Kaggle kernel logs often come back empty, so keep evidence in a file
        with PIN_LOG.open("a") as f:
            f.write(json.dumps({"repo": repo, "exit": res.exit_code, "stdout": (res.stdout or "")[-800:],
                                "stderr": (res.stderr or "")[-1500:],
                                "probe": probe.stdout.strip() if probe else None}) + "\n")
    except OSError:
        pass


def patch() -> None:
    from swegemma.harness import agent_runner, container_setup, verification

    original = container_setup.install_test_dependencies

    def install_test_dependencies(docker, container_id, repo="", *, fast_path=True, config=None):
        if type(docker).__name__ in {"SubprocessManager", "SubprocessSandbox"}:
            return _install_for_subprocess(docker, container_id, repo, fast_path=fast_path, config=config)
        return original(docker, container_id, repo, fast_path=fast_path, config=config)

    # Callers bound the name at import time, so patch every module that imported it.
    for mod in (container_setup, verification, agent_runner):
        if hasattr(mod, "install_test_dependencies"):
            mod.install_test_dependencies = install_test_dependencies
    import swegemma.evaluate as evaluate
    if hasattr(evaluate, "install_test_dependencies"):
        evaluate.install_test_dependencies = install_test_dependencies
