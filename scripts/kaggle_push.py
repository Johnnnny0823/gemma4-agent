"""Push this project to Kaggle with the official CLI (pip install kaggle; kaggle auth login).

    python scripts/kaggle_push.py dataset -m "msg"            # new version of <user>/gemma4-agent-code
    python scripts/kaggle_push.py kernel gold --set LIMIT=6    # push + run the CPU gold-check notebook
    python scripts/kaggle_push.py kernel eval --set SUBSET=5 --set "SUBMISSION_DIR='experiments/configs/smoke_12b'"
    python scripts/kaggle_push.py fetch gold                   # status, then download outputs into experiments/

Everything is staged under build/kaggle/ first, so the upload never contains data/ or reference/
(competition data must not leave the competition, rule 2.4.b).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "build" / "kaggle"
DEFAULT_USER = "johnsnowmanyoyoyo"  # from the user's Kaggle notebook URL
DATASET_SLUG = "gemma4-agent-code"
EXCLUDE = {"data", "reference", "dist", "build", "__pycache__", ".git", ".codegraph"}
WHEELHOUSE = "metric/gemma-4-developer-agent-wheelhouse"
COMPETITION = "gemma-4-developer-agent"
HOST_IMAGE = ("gcr.io/kaggle-private-byod/python@sha256:"
              "37c64f7dd9c54116ecd1bcc88817c5469b88387388fade02bfa8bf3fc647d461")

KERNELS = {
    "gold": dict(slug="gemma4-gold-check", notebook="notebooks/kaggle_gold_check.ipynb",
                 enable_gpu=False, accelerator=None, models=[]),
    # vLLM needs the wheelhouse's cp312 wheels, so pin the Python 3.12 image the host's
    # "Getting Started" notebook runs on (from `kaggle kernels pull ... -m`, 2026-10-15).
    "eval": dict(slug="gemma4-local-eval", notebook="notebooks/kaggle_local_eval.ipynb",
                 enable_gpu=True, accelerator="NvidiaL4",  # NvidiaL4 = L4 x4, NvidiaL4X1 = one L4
                 models=None, docker_image=HOST_IMAGE),
}
MODELS = {k: f"google/gemma-4/Other/gemma-4-{k}-it-qat-w4a16-ct/2" for k in ("31b", "12b", "e4b", "e2b")}


def spec_accel(name: str) -> str | None:
    return KERNELS[name]["accelerator"]


def kaggle(*args: str) -> int:
    exe = shutil.which("kaggle") or sys.exit("kaggle CLI not found: pip install kaggle, then kaggle auth login")
    print("$ kaggle", " ".join(args), flush=True)
    # UTF-8: on Windows (cp950) the CLI dies mid-write on emoji in kernel logs, leaving them empty.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    return subprocess.run([exe, *args], env=env).returncode


def stage_dataset(user: str) -> Path:
    out = STAGE / "dataset"
    shutil.rmtree(out, ignore_errors=True)
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if p.is_file() and not (set(rel.parts) & EXCLUDE) and p.suffix != ".pyc":
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out / rel)
    (out / "dataset-metadata.json").write_text(json.dumps(
        {"title": DATASET_SLUG, "id": f"{user}/{DATASET_SLUG}", "licenses": [{"name": "other"}]}, indent=1))
    return out


def set_params(nb: dict, assignments: list[str]) -> None:
    """Rewrite `NAME = value` lines in code cells, e.g. --set LIMIT=None."""
    for a in assignments:
        name, _, value = a.partition("=")
        pat = re.compile(rf"^{re.escape(name.strip())}\s*=.*$", re.M)
        hits = 0
        for c in nb["cells"]:
            if c["cell_type"] == "code":
                src = "".join(c["source"])
                new, n = pat.subn(f"{name.strip()} = {value.strip()}", src, count=1)
                if n:
                    c["source"], hits = new.splitlines(True), hits + n
        if not hits:
            sys.exit(f"--set {a}: no line '{name.strip()} = ...' in the notebook")


def stage_kernel(name: str, user: str, assignments: list[str], model: str,
                 accelerator: str | None) -> tuple[Path, dict]:
    spec = KERNELS[name]
    out = STAGE / "kernels" / name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    nb = json.loads((ROOT / spec["notebook"]).read_text(encoding="utf-8"))
    set_params(nb, assignments)
    code_file = Path(spec["notebook"]).name
    (out / code_file).write_text(json.dumps(nb, indent=1, ensure_ascii=False), encoding="utf-8")
    meta = {
        "id": f"{user}/{spec['slug']}", "title": spec["slug"], "code_file": code_file,
        "language": "python", "kernel_type": "notebook", "is_private": True,
        "enable_gpu": spec["enable_gpu"], "enable_internet": False,
        "dataset_sources": [WHEELHOUSE, f"{user}/{DATASET_SLUG}"],
        "competition_sources": [COMPETITION], "kernel_sources": [],
        "model_sources": spec["models"] if spec["models"] is not None else [MODELS[model]],
    }
    if spec.get("docker_image"):
        meta["docker_image"] = spec["docker_image"]
    if accelerator:
        meta["machine_shape"] = accelerator
    (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=1))
    return out, spec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", default=os.environ.get("KAGGLE_USERNAME", DEFAULT_USER))
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dataset", help="stage the project and upload it as a private dataset (version)")
    d.add_argument("-m", "--message", default="update")
    d.add_argument("--create", action="store_true", help="first upload (dataset does not exist yet)")
    d.add_argument("--dry-run", action="store_true")
    k = sub.add_parser("kernel", help="stage a notebook + kernel-metadata.json and push (runs it)")
    k.add_argument("name", choices=KERNELS)
    k.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    k.add_argument("--accelerator", help="override, e.g. NvidiaL4X1 for a single L4")
    k.add_argument("--model", choices=sorted(MODELS), default="31b", help="model input to attach (eval)")
    k.add_argument("--dry-run", action="store_true")
    f = sub.add_parser("fetch", help="show run status and download outputs into experiments/")
    f.add_argument("name", choices=KERNELS)
    args = ap.parse_args()

    if args.cmd == "dataset":
        out = stage_dataset(args.user)
        print(f"staged {sum(1 for p in out.rglob('*') if p.is_file())} files in {out}")
        if args.dry_run:
            return 0
        # dir-mode zip: subfolders (local_eval/, scripts/, ...) are uploaded as archives Kaggle unpacks.
        if args.create:
            return kaggle("datasets", "create", "-p", str(out), "-r", "zip")
        return kaggle("datasets", "version", "-p", str(out), "-m", args.message, "-r", "zip")

    if args.cmd == "kernel":
        accel = args.accelerator or spec_accel(args.name)
        out, spec = stage_kernel(args.name, args.user, args.set, args.model, accel)
        print(f"staged {out}")
        if args.dry_run:
            print((out / "kernel-metadata.json").read_text())
            return 0
        extra = ["--accelerator", accel] if accel else []
        rc = kaggle("kernels", "push", "-p", str(out), *extra)
        if rc == 0:
            print(f"https://www.kaggle.com/code/{args.user}/{spec['slug']}")
        return rc

    ref = f"{args.user}/{KERNELS[args.name]['slug']}"
    kaggle("kernels", "status", ref)
    dest = ROOT / "build" / "kaggle" / "output" / args.name
    rc = kaggle("kernels", "output", ref, "-p", str(dest), "-o")
    # Only this kernel's own products, from the /kaggle/working root (the project copy under
    # gemma4-agent/ holds stale inputs, e.g. the gold_check.jsonl shipped in the dataset).
    own = {"gold": ("gold_check.jsonl", "valid_tasks.json"), "eval": ("results.csv",)}[args.name]
    for extra in dest.glob("*_task_errors.log"):
        print(f"task errors in {extra}")
    for pattern in own:
        for p in dest.glob(pattern):
            target = ROOT / "experiments" / p.name
            if p.name == "results.csv" and target.exists():
                print(f"downloaded {p} (not overwriting {target}; merge it manually)")
                continue
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(p, target)
            print(f"copied {p.name} -> {target}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
