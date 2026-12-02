"""Validate a submission directory and package it as submission.zip.

Mirrors the checks described in reference/HARNESS_README.md (§2, §3) so that
a broken submission fails here instead of after a 12-hour scoring run.

Usage:
    python scripts/build_submission.py                       # submission/ -> dist/submission.zip
    python scripts/build_submission.py --src reference/sample_submission --check-only
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

import yaml

import estimate_budget  # sibling module; sys.path[0] is scripts/ when run as a script

ROOT_CONFIG_NAMES = ("agent.yaml", "agent.yml", "root_agent.yaml", "root_agent.yml")
ALLOWED_EXTENSIONS = {".yaml", ".yml", ".md", ".txt", ".py", ".json", ".safetensors"}
# Overview page (2026-10-14): "At present, we only support gemma-4-31b-it-qat-w4a16-ct".
# HARNESS_README lists three more in ALLOWED_NAMES; opt in with --allow-other-models.
ALLOWED_MODELS = {"gemma-4-31b-it-qat-w4a16-ct"}
README_MODELS = ALLOWED_MODELS | {
    "gemma-4-12b-it-qat-w4a16-ct",
    "gemma-4-e4b-it-qat-w4a16-ct",
    "gemma-4-e2b-it-qat-w4a16-ct",
}
HARNESS_TOOLS = {
    "run_command", "submit_patch", "get_status", "read_file", "edit_file", "write_file",
    "get_code_neighbors", "search_similar_code", "get_code_subgraph",
}
AGENT_CLASSES = {"LlmAgent", "SequentialAgent", "ParallelAgent", "LoopAgent"}
FORBIDDEN_GEN_FIELDS = {"tools", "system_instruction", "http_options", "safety_settings", "response_schema"}
EVAL_KEYS = {"timeout_seconds", "max_tool_calls", "max_time_minutes", "max_turns"}
# session.state keys set by the harness; `hints` exists only when hints_text is non-empty.
ALWAYS_STATE = {"problem_description"}
SOMETIMES_STATE = {"hints"}
PROVIDER_PREFIXES = ("openai/", "google/", "hosted_vllm/", "custom/")
ADAPTER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
STATE_PLACEHOLDER_RE = re.compile(r"{+[^{}]*}+")  # same pattern ADK uses for instruction templating

MAX_TOTAL_BYTES = 3 * 1024**3
MAX_FILE_COUNT = 10_000
MAX_YAML_BYTES = 50 * 1024**2
MAX_INCLUDE_DEPTH = 10
MAX_TOKENS = 32_768
MAX_LORA_RANK = 128
SAFE_OUTPUT_TOKENS = 8_192


class SubmissionError(Exception):
    pass


class Validator:
    def __init__(self, root: Path, allowed_models: set[str], allow_overtime: bool = False):
        self.allow_overtime = allow_overtime
        self.root = root.resolve()
        self.allowed_models = allowed_models
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.models: set[str] = set()
        self.agent_count = 0

    # ---------- helpers ----------
    def rel(self, p: Path) -> str:
        return p.resolve().relative_to(self.root).as_posix()

    def inside_root(self, base_dir: Path, ref: str, what: str) -> Path:
        if "\0" in ref or Path(ref).is_absolute() or ref.startswith(("/", "\\")):
            raise SubmissionError(f"{what}: illegal path {ref!r}")
        target = (base_dir / ref).resolve()
        if target != self.root and self.root not in target.parents:
            raise SubmissionError(f"{what}: {ref!r} escapes the submission root")
        if not target.is_file():
            raise SubmissionError(f"{what}: {ref!r} not found (resolved to {target})")
        return target

    def load_yaml(self, path: Path, stack: tuple[Path, ...] = ()) -> object:
        if path in stack:
            raise SubmissionError(f"!include cycle: {' -> '.join(self.rel(p) for p in (*stack, path))}")
        if len(stack) >= MAX_INCLUDE_DEPTH:
            raise SubmissionError(f"!include depth > {MAX_INCLUDE_DEPTH} at {self.rel(path)}")
        validator = self

        class Loader(yaml.SafeLoader):
            pass

        def include(loader: yaml.SafeLoader, node: yaml.Node) -> object:
            ref = loader.construct_scalar(node)
            target = validator.inside_root(path.parent, ref, f"!include in {validator.rel(path)}")
            if target.suffix in (".md", ".txt"):
                return target.read_text(encoding="utf-8")
            if target.suffix in (".yaml", ".yml"):
                return validator.load_yaml(target, (*stack, path))
            raise SubmissionError(f"!include {ref!r}: only .md/.txt/.yaml/.yml can be included")

        Loader.add_constructor("!include", include)
        try:
            return yaml.load(path.read_text(encoding="utf-8"), Loader=Loader)  # noqa: S506 - SafeLoader subclass
        except yaml.YAMLError as e:
            raise SubmissionError(f"YAML syntax error in {self.rel(path)}: {e}") from e

    # ---------- checks ----------
    def check_files(self) -> Path:
        files, total = [], 0
        for p in self.root.rglob("*"):
            if p.is_symlink():
                self.errors.append(f"symlink not allowed: {self.rel(p)}")
                continue
            if not p.is_file():
                continue
            files.append(p)
            size = p.stat().st_size
            total += size
            if p.suffix.lower() not in ALLOWED_EXTENSIONS:
                self.errors.append(f"extension not allowed: {self.rel(p)} (allowed: {sorted(ALLOWED_EXTENSIONS)})")
            if p.suffix in (".yaml", ".yml") and size > MAX_YAML_BYTES:
                self.errors.append(f"YAML file > 50 MiB: {self.rel(p)}")
        if len(files) > MAX_FILE_COUNT:
            self.errors.append(f"{len(files)} files > limit {MAX_FILE_COUNT}")
        if total >= MAX_TOTAL_BYTES:
            self.errors.append(f"unpacked size {total / 1024**3:.2f} GiB >= 3 GiB")
        self.total_bytes, self.file_count = total, len(files)

        roots = [self.root / n for n in ROOT_CONFIG_NAMES if (self.root / n).is_file()]
        if not roots:
            raise SubmissionError(f"no root config in {self.root} (need one of {ROOT_CONFIG_NAMES})")
        if len(roots) > 1:
            raise SubmissionError(f"multiple root configs: {[r.name for r in roots]}")
        return roots[0]

    def check_instruction(self, text: str, where: str) -> None:
        for m in STATE_PLACEHOLDER_RE.finditer(text):
            name = m.group().lstrip("{").rstrip("}").strip()
            optional = name.endswith("?")
            name = name.removesuffix("?")
            bare = name.split(":", 1)[1] if name.startswith(("app:", "user:", "temp:")) else name
            if name.startswith("artifact.") or not bare.isidentifier():
                continue  # ADK leaves non-identifier braces untouched
            if name in ALWAYS_STATE or optional:
                continue
            if name in SOMETIMES_STATE:
                self.errors.append(f"{where}: {{{name}}} raises KeyError when the task has no hints; use {{{name}?}}")
            else:
                self.errors.append(f"{where}: {m.group()} will be treated as a session-state variable and fail; "
                                   f"rephrase or use {{{name}?}}")

    def check_gen_config(self, cfg: object, where: str) -> None:
        if cfg is None:
            self.warnings.append(f"{where}: no generate_content_config (harness default max_output_tokens=16384)")
            return
        if not isinstance(cfg, dict):
            self.errors.append(f"{where}: generate_content_config must be a mapping")
            return
        for k in FORBIDDEN_GEN_FIELDS & cfg.keys():
            self.errors.append(f"{where}: generate_content_config.{k} is not allowed")
        mot = cfg.get("max_output_tokens")
        if mot is not None:
            if not isinstance(mot, int) or not 1 <= mot <= MAX_TOKENS:
                self.errors.append(f"{where}: max_output_tokens={mot!r} must be an int in 1..{MAX_TOKENS}")
            elif mot > SAFE_OUTPUT_TOKENS:
                self.warnings.append(f"{where}: max_output_tokens={mot} > {SAFE_OUTPUT_TOKENS}; long sessions may hit "
                                     f"the 32k prompt+output ceiling")
        tc = cfg.get("thinking_config") or {}
        tb = tc.get("thinking_budget")
        if tb is not None and (not isinstance(tb, int) or not 0 <= tb <= MAX_TOKENS):
            self.errors.append(f"{where}: thinking_budget={tb!r} must be an int in 0..{MAX_TOKENS}")
        if "thinking_level" in tc:
            self.warnings.append(f"{where}: thinking_level maps to reasoning_effort on vLLM; README recommends "
                                 f"thinking_budget + include_thoughts instead")
        if tb == 0 or tc.get("include_thoughts") is False:
            self.warnings.append(f"{where}: thinking disabled or thoughts stripped (public notebooks report ~half the solves)")
        tp = cfg.get("top_p")
        if tp is not None and not 0.0 <= tp <= 1.0:
            self.errors.append(f"{where}: top_p={tp} out of [0,1]")
        t = cfg.get("temperature")
        if t is not None and t < 0:
            self.errors.append(f"{where}: temperature={t} < 0")

    def check_adapter(self, name: str, where: str) -> None:
        if not ADAPTER_NAME_RE.match(name):
            self.errors.append(f"{where}: adapter name {name!r} must match {ADAPTER_NAME_RE.pattern}")
            return
        d = self.root / "adapters" / name
        for f in ("adapter_config.json", "adapter_model.safetensors"):
            if not (d / f).is_file():
                self.errors.append(f"{where}: adapters/{name}/{f} missing")
        cfg_path = d / "adapter_config.json"
        if cfg_path.is_file():
            try:
                r = json.loads(cfg_path.read_text(encoding="utf-8")).get("r")
            except json.JSONDecodeError as e:
                self.errors.append(f"adapters/{name}/adapter_config.json: invalid JSON ({e})")
                return
            if isinstance(r, int) and r > MAX_LORA_RANK:
                self.errors.append(f"adapters/{name}: rank r={r} > max_lora_rank {MAX_LORA_RANK}")
        self.warnings.append(f"{where}: uses LoRA '{name}' (~11% slower generation; re-run estimate_budget.py)")

    def check_agent(self, cfg: object, path: Path, depth: int = 0) -> None:
        where = self.rel(path) if depth == 0 or not isinstance(cfg, dict) else f"{self.rel(path)}:{cfg.get('name', '?')}"
        if depth > 50:
            raise SubmissionError(f"{where}: agent nesting deeper than 50")
        if not isinstance(cfg, dict):
            raise SubmissionError(f"{where}: agent config must be a mapping")
        self.agent_count += 1
        cls = cfg.get("agent_class", "LlmAgent")
        if cls not in AGENT_CLASSES:
            self.errors.append(f"{where}: agent_class {cls!r} not in {sorted(AGENT_CLASSES)}")
        if not cfg.get("name"):
            self.errors.append(f"{where}: missing 'name'")

        if cls == "LlmAgent":
            model = cfg.get("model")
            if not model:
                self.errors.append(f"{where}: LlmAgent missing 'model'")
            else:
                for pre in PROVIDER_PREFIXES:
                    model = model.removeprefix(pre)
                self.models.add(model)
            for key in ("instruction", "global_instruction"):
                if isinstance(cfg.get(key), str):
                    self.check_instruction(cfg[key], f"{where}.{key}")
            self.check_gen_config(cfg.get("generate_content_config"), where)
            if cfg.get("adapter"):
                self.check_adapter(cfg["adapter"], where)
            for tool in cfg.get("tools") or []:
                if isinstance(tool, str):
                    if tool not in HARNESS_TOOLS:
                        self.errors.append(f"{where}: unknown tool {tool!r} (harness tools: {sorted(HARNESS_TOOLS)})")
                elif isinstance(tool, dict) and "agent_tool" in tool:
                    ref = (tool["agent_tool"] or {}).get("config_path")
                    if not ref:
                        self.errors.append(f"{where}: agent_tool without config_path")
                        continue
                    self.check_agent_ref(ref, path, depth)
                elif isinstance(tool, dict):
                    self.check_agent(tool, path, depth + 1)  # inline agent dict
                else:
                    self.errors.append(f"{where}: unsupported tool entry {tool!r}")
            for skill in cfg.get("skills") or []:
                sk = self.root / skill
                if not (sk / "SKILL.md").is_file():
                    self.errors.append(f"{where}: skill {skill!r} has no SKILL.md")
                elif not re.search(r"^---\s*\n(?:.*\n)*?name:\s*\S+", (sk / "SKILL.md").read_text(encoding="utf-8"), re.M):
                    self.errors.append(f"{where}: {skill}/SKILL.md needs YAML frontmatter with name:")
        elif cls == "LoopAgent":
            mi = cfg.get("max_iterations", 500)
            if not isinstance(mi, int) or not 1 <= mi <= 500:
                self.errors.append(f"{where}: max_iterations={mi!r} must be 1..500")

        for sub in cfg.get("sub_agents") or []:
            if isinstance(sub, dict) and "config_path" in sub:
                self.check_agent_ref(sub["config_path"], path, depth)
            elif isinstance(sub, dict):
                self.check_agent(sub, path, depth + 1)
            else:
                self.errors.append(f"{where}: unsupported sub_agents entry {sub!r}")

    def check_agent_ref(self, ref: str, from_path: Path, depth: int) -> None:
        # adk_submission (context.resolve_sub_config_path) rejects any '..' or absolute
        # config_path outright, unlike !include; it then resolves relative to the referencing
        # file's directory if that file exists there, else relative to the submission root.
        parts = ref.replace("\\", "/").split("/")
        if ".." in parts or Path(ref).is_absolute() or ref.startswith(("/", "\\")):
            raise SubmissionError(f"config_path in {self.rel(from_path)}: {ref!r} may not contain '..' "
                                  f"or be absolute (write it relative to the submission root)")
        try:
            target = self.inside_root(from_path.parent, ref, f"config_path in {self.rel(from_path)}")
        except SubmissionError:
            target = self.inside_root(self.root, ref, f"config_path in {self.rel(from_path)}")
        self.check_agent(self.load_yaml(target), target, depth + 1)

    def check_eval_config(self) -> dict:
        p = self.root / "eval_config.yaml"
        if not p.is_file():
            self.errors.append("no eval_config.yaml: the scorer then applies NO per-task time limit and tasks run "
                               "sequentially, so the 12 h limit (whole submission errors) is at risk")
            return {}
        data = self.load_yaml(p) or {}
        ev = data.get("evaluation") if isinstance(data, dict) else None
        if not isinstance(ev, dict):
            self.errors.append("eval_config.yaml: needs an 'evaluation:' mapping")
            return {}
        for k, v in ev.items():
            if k not in EVAL_KEYS:
                self.errors.append(f"eval_config.yaml: unknown key evaluation.{k} (allowed: {sorted(EVAL_KEYS)})")
            elif not isinstance(v, (int, float)) or v <= 0:
                self.errors.append(f"eval_config.yaml: evaluation.{k}={v!r} must be a positive number")
        cap = ev.get("max_time_minutes")
        if cap is None:
            self.errors.append("eval_config.yaml: evaluation.max_time_minutes missing -> no per-task time limit")
        elif isinstance(cap, (int, float)) and cap > 0:
            worst = estimate_budget.total_hours(cap * 60)
            msg = (f"eval_config.yaml: worst case {worst:.2f}h if all {estimate_budget.N_TASKS} tasks hit "
                   f"max_time_minutes={cap:g} (see scripts/estimate_budget.py)")
            if worst > estimate_budget.LIMIT_HOURS:
                if self.allow_overtime:  # deliberate experiment: the run may error out (score 0)
                    self.warnings.append(msg + " > 12 h hard limit (allowed by --allow-overtime: may score 0)")
                else:
                    self.errors.append(msg + " > 12 h hard limit")
            elif worst > estimate_budget.LIMIT_HOURS - estimate_budget.MARGIN_HOURS:
                self.warnings.append(msg + ", inside the 1 h safety margin")
        return ev

    def run(self) -> dict:
        root_cfg = self.check_files()
        self.check_agent(self.load_yaml(root_cfg), root_cfg)
        if self.agent_count > 500:
            self.errors.append(f"{self.agent_count} agents > 500")
        if len(self.models) > 1:
            self.errors.append(f"multiple base models declared: {sorted(self.models)} (exactly one allowed)")
        for m in self.models - self.allowed_models:
            self.errors.append(f"model {m!r} not allowed (allowed: {sorted(self.allowed_models)})")
        return self.check_eval_config()


def build_zip(src: Path, out: Path) -> list[str]:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(src).as_posix())
    tmp.replace(out)
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        bad = zf.testzip()
    if bad:
        raise SubmissionError(f"zip CRC check failed on {bad}")
    if not any(n in ROOT_CONFIG_NAMES for n in names):
        raise SubmissionError(f"zip has no root agent.yaml at top level: {names[:5]}")
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=Path("submission"))
    ap.add_argument("--out", type=Path, default=Path("dist/submission.zip"))
    ap.add_argument("--check-only", action="store_true", help="validate without writing the zip")
    ap.add_argument("--allow-overtime", action="store_true",
                    help="accept a worst case over 12 h (deliberate timing experiments only; the run may score 0)")
    ap.add_argument("--allow-other-models", action="store_true",
                    help="accept the 12b/e4b/e2b models listed in HARNESS_README (Overview says 31B only)")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    args = ap.parse_args()

    if not args.src.is_dir():
        print(f"FAIL: {args.src} is not a directory", file=sys.stderr)
        return 1
    v = Validator(args.src, README_MODELS if args.allow_other_models else ALLOWED_MODELS,
                  allow_overtime=args.allow_overtime)
    try:
        ev = v.run()
    except SubmissionError as e:
        v.errors.append(str(e))
        ev = {}

    for w in v.warnings:
        print(f"WARN: {w}")
    if v.errors or (args.strict and v.warnings):
        for e in v.errors:
            print(f"FAIL: {e}", file=sys.stderr)
        print(f"\n{len(v.errors)} error(s); submission NOT built.", file=sys.stderr)
        return 1

    print(f"OK: {v.file_count} files, {v.total_bytes / 1024**2:.2f} MiB, {v.agent_count} agent(s), "
          f"model={next(iter(v.models), '-')}, budget={ev or 'harness defaults'}")
    if args.check_only:
        return 0
    try:
        names = build_zip(args.src, args.out)
    except SubmissionError as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1
    print(f"Wrote {args.out} ({args.out.stat().st_size / 1024:.1f} KiB): {', '.join(names)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
