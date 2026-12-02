# Paper draft — Gemma 4 Developer Agent Paper Track

> Target: Kaggle Writeup, **≤ 3,000 words**, due **2026-11-12 23:59 UTC**.
> Required parts: title + subtitle, abstract, introduction, methods & experiments, related work + citations.
> Judged equally on Novelty, Quality (generality), Relevance, Verifiability, Clarity (0–5 each).
> Status markers: **[HAVE]** = numbers already measured; **[TODO-EXP]** = needs a GPU run (see §9);
> **[TODO-CITE]** = verify the reference before submitting. Word budget per section in brackets.

---

## Title (working)

**Tokens, Not Tools: Anatomy of a Wall-Clock-Bound Software-Engineering Agent on a 4-bit 31B Open Model**

Subtitle: *What actually limits a local Gemma 4 agent under a fixed time budget, how to evaluate it reliably without the official infrastructure, and how to keep unattended evaluation from silently burning compute.*

## Abstract [~180 words]

Draft:

> Competitive SWE-agent benchmarks usually report pass rates; they rarely report where an agent's
> budget goes. We study a single-agent Gemma 4 31B (W4A16) software-engineering agent running under
> the Gemma 4 Developer Agent Competition's constraints: four L4 GPUs, a 32k context and a 12-hour
> sequential budget for ~120 tasks. From execution traces we find that the agent loop is almost
> entirely bound by token generation (~31 tok/s); tool execution and prompt prefill are negligible, so
> a 4.5-minute cap buys only ~8k completion tokens per task. Roughly 30% of those tokens are code the
> model re-quotes in its own reasoning. [TODO-EXP: an output-economy instruction reduces tokens per
> step by X% and changes the pass rate from A to B on N gold-validated tasks.] We also show that naive
> local evaluation misgrades most reference patches (only 48/129 pass), and that per-task dependency
> pinning restores 100/129; and we document three failure modes that froze unattended runs for 12 h,
> with a layered watchdog design that bounds the cost of any freeze. Code is public.

## 1. Introduction [~350 words]

Points to make, in order:
1. Local coding agents matter (privacy, offline, cost) but run under hard compute/time limits; the
   competition makes this explicit: one 31B 4-bit model, 4×L4, 12 h for ~120 tasks run **sequentially**,
   all-or-nothing hidden tests.
2. Under such limits, the natural knobs are *tool budget*, *time cap*, *thinking budget* and *prompt
   policy*. Public notebooks tune them by public-leaderboard score, which is too noisy to rank changes
   (§6.3).
3. Our question: **what is the binding resource for a local SWE agent under a wall-clock budget, and
   which interventions buy more useful work per second?**
4. Contributions (keep to 4 bullets):
   - A budget anatomy of a Gemma 4 agent from ATIF traces: generation dominates; where tokens go
     (code echo, a few long turns, late first edit). [HAVE, extend with TODO-EXP]
   - Controlled ablations on gold-validated tasks with ≥2 seeds: time cap, output economy, tool budget.
     [TODO-EXP]
   - A reliable local-evaluation recipe without Docker: gold/empty-patch validation and per-task
     dependency pinning (48 → 100 valid tasks), plus a noise model for leaderboard deltas. [HAVE]
   - Failure modes of unattended GPU evaluation and a layered watchdog that bounds their cost. [HAVE]

## 2. Setting [~250 words]

- Task format: real Python repo issue → agent edits `/workspace` → `git diff` applied in a clean
  container → hidden `test_patch` → pytest must pass entirely (no partial credit, empty patch = 0).
- Public practice set: 129 tasks (fastapi 67, rich 48, requests 13, httpx 1); hidden set ≈120 tasks
  from private repos. Test-file edits are stripped from patches.
- Model and serving: `gemma-4-31b-it-qat-w4a16-ct`, vLLM, TP=4 on L4, `max_model_len` 32,768,
  automatic context compaction.
- Tools (harness): `run_command`, `read_file` (≤150 lines), `edit_file`, `write_file`, `get_status`,
  `submit_patch`, plus three code-graph tools we do not register.
- Budget rule we impose: worst case (every task hits its cap) must fit 12 h, because overruns error
  the whole submission; with measured vLLM startup ≈7 min and setup ≤9 s/task this allows a cap of
  ≈5.3 min (we use 4.5). [HAVE: estimate_budget.py]

## 3. Agent design (baseline) [~250 words]

- Single `LlmAgent`, no sub-agents, no LoRA, thinking on (`thinking_budget` 4096, `include_thoughts`),
  `max_output_tokens` 8192, temperature 0.2.
- System prompt: contract extraction (copy names/messages verbatim), targeted `git grep`, early edit
  rule, one check, revert test files, submit; prohibitions (no servers, no full test suite, no pip).
- Budgets: v3 = 28 tool calls / 4.5 min; v4 = 36 calls; v5 = v3 + output-economy rule (§5.2).
- Table: config lineage v1→v5 with public LB (below).

| Version | Change | Public LB |
|---|---|---|
| v1 | single agent, 4 min / 28 calls, no graph tools | 0.12 |
| v2 | 4.5 min; no servers/background; stop after submit | 0.15 |
| v3 | + edit before tool call #8; edit if <50% time and no edit | 0.17 |
| v4 | v3 + 36 tool calls | 0.15 |
| v5 | v3 + output economy (brief reasoning, no code echo, write code once) | **0.10** |

## 4. Local evaluation without the official infrastructure [~400 words] — [HAVE]

### 4.1 Gold/empty validation
Each task is verified twice with the official Phase-2 routine (`verify_task`): the empty patch must
fail and the reference patch must pass. Only tasks satisfying both are used.

| Step | Valid tasks / 129 | Main remaining failure |
|---|---|---|
| Kaggle subprocess sandbox, as is | 48 | missing test deps (`inline_snapshot` 27, `dirty_equals` 7), collection errors 24 |
| + test-only wheels (`inline_snapshot`, `dirty_equals`, `executing`, `asttokens`) | 54 | fastapi vs. Starlette 1.6 API drift (53 occurrences) |
| + per-task dependency pinning from each repo's `pyproject.toml` ranges, offline wheels | **100** | rich syntax-highlight diffs (Pygments), requests' httpbin fixture |

By repo after pinning: fastapi 61/67, rich 39/48, requests 0/13, httpx 0/1. Four tasks pass with an
empty patch and carry no signal.
Lesson worth stating generally: **a SWE benchmark harness run outside its intended container silently
turns into a dependency-resolution benchmark**; validating gold *and* empty patches is cheap
(~23 s/task on CPU) and should precede any agent comparison.

### 4.2 Measuring what the budget rule needs
`TaskResult.duration_seconds` includes Phase-2 verification, which the 12 h limit excludes; we time
container setup and the agent loop separately. Measured: vLLM startup 380–427 s (31B), 329 s (12B);
setup 3–9 s/task (subprocess).

### 4.3 How noisy is the leaderboard?
Public LB uses ~60 hidden tasks. Identical resubmissions reported on the forum: 0.17, 0.15, 0.13, 0.15
(sd ≈ 0.016, i.e. ~1 task). Our v1–v4 deltas (≤0.03) are within this. [Add: binomial/paired argument;
local comparisons use paired tasks and McNemar's test.]

## 5. Where does the budget go? [~600 words]

### 5.1 Budget anatomy — [HAVE for 8 tasks, TODO-EXP for 40×2]
From ATIF traces of v4base (31B, 4.5 min, 36 calls), `local_eval/analyze_traces.py`:

- Generation speed 30.9 tok/s (25–35). Short turns (50 tokens) complete in ~2 s including a 14k-token
  prompt, so prefill is cheap; tool execution is milliseconds to seconds.
  → **wall-clock budget ≈ completion-token budget**: 4.5 min ≈ 8.3k tokens.
- Mean 6.6k completion tokens/task; the 3 longest turns hold 52% of them (single turns up to 4.1k).
- ```-fenced code is ~30% of the agent's text: re-quoting code just read, and drafting code that is
  then re-typed inside `edit_file`. "Wait" appears 171 times in 8 tasks (≈1 per turn).
- End reasons: submitted 3, tool budget exhausted 2, time exhausted 3. Tool-budget exhaustion came
  from paging through very long files (fastapi `applications.py` ≈4.6k lines, mostly docstrings)
  100 lines at a time.
- The "edit before call #8" instruction is mostly ignored: first edits at calls 2, 5, 10, 11, 14, 15,
  29; one task never edited.

Figure ideas: (a) per-task stacked bar of tokens by turn type; (b) cumulative tokens vs. wall time
(straight lines ⇒ generation-bound); (c) first-edit call vs. pass.

### 5.2 Intervention: output economy — [TODO-EXP]
Rule added to the prompt (v5): keep reasoning to a few sentences per step; never copy code from a tool
result into reasoning (cite `file:line`); write new code once, inside `edit_file`.
Measure on the same 40 gold-validated tasks × 2 seeds, v3 vs v5: tokens/turn, code share, turns per
task, first-edit call, end-reason mix, pass rate (paired, McNemar).

### 5.3 Time cap scaling — [TODO-EXP]
Caps 3 / 4.5 / 6 / 8 min on the same tasks: pass rate and agent seconds. Expected shape: diminishing
returns; combine with §5.1 to express caps as token budgets. Note 6 and 8 min violate the 12 h worst
case and are measurement-only; report the statistical (p99) runtime alternative.

### 5.4 Tool budget — [partial HAVE]
28 vs 36 calls: LB 0.17 vs 0.15 (noise); locally [TODO-EXP]. Explain the interaction: low-thinking
tasks are bound by calls, high-thinking ones by time.

## 6. Keeping unattended evaluation from burning compute [~350 words] — [HAVE]

Three Kaggle runs froze (two ran into the 12 h kernel limit, which keeps no outputs); together they
exhausted a week's GPU quota (32.6 / 30 h). [TODO: exact per-run hours from the Kaggle version list] Observed modes and fixes:
1. A task blocked forever after the agent started (suspected long-lived process) → per-task thread
   watchdog.
2. The whole process froze, including the in-process watchdog; the last output line was cut
   mid-word → child stdout inherited an unread pipe and the harness's live display filled it; fixed
   by writing child output to files and a quiet display mode.
3. The supervisor's own deadline never fired → it ran inside the notebook kernel, which could block
   too; fixed by a layered design where each layer works even if all inner layers are frozen:
   notebook loop that only sleeps/polls → `timeout -s KILL` → supervisor that restarts stale tasks
   and gives up on a hung model start → in-process watchdog + `faulthandler` stack dumps.
   Deadline is derived from the task count (5 tasks ≈ 1.2 h).
Validated on Linux with injected faults (hung task with stdout flood and ignored SIGTERM, hung model
start, permanently hung task, SIGSTOPped supervisor): all ended on time with no leftover processes.
General lesson: watchdogs must live outside the failure domain they guard.

## 7. Related work [~250 words] — citations verified 2026-10-19 (full list in paper.md)

- SWE-bench (Jimenez et al., ICLR 2024) and SWE-bench Verified (OpenAI, 2024): task format and
  all-or-nothing hidden tests.
- Agent scaffolds: SWE-agent (Yang et al., 2024, agent–computer interfaces), OpenHands (Wang et al.,
  2024), Agentless (Xia et al., 2024: localization–repair without an agent loop).
- ReAct (Yao et al., ICLR 2023): interleaved reasoning and acting.
- Test-time compute and reasoning budgets: Snell et al. (2024) scaling test-time compute;
  s1 / budget forcing (Muennighoff et al., 2025); overthinking in reasoning models (Chen et al., 2024);
  token-budget-aware reasoning (Han et al., 2024).
- Serving: vLLM / PagedAttention (Kwon et al., SOSP 2023); Gemma model reports (Gemma Team).
- Positioning: prior work measures pass@k vs. steps or cost in dollars; we measure a *wall-clock*
  budget on fixed local hardware and show it reduces to a generation-token budget.

## 8. Limitations and generality [~150 words]

- Practice repos are public (possible contamination) → we compare configurations, not absolute rates.
- Subprocess sandbox ≠ official Docker sandbox; requests/httpx excluded by validation.
- Small N (40 tasks × 2 seeds) → report paired tests and intervals, avoid over-claiming.
- Generality: the throughput argument applies to any local agent whose budget is wall-clock and whose
  serving speed is fixed; the evaluation and watchdog recipes apply to any containerised benchmark.

## 9. Experiments still needed (GPU plan) — not part of the paper

Quota ≈ 30 h/week billed 2× on L4x4 ⇒ ≈ 15 wall-hours/week; a 40-task run ≈ 3.5–4 h real
(deadline-capped at 6.7 h). Three quota weeks remain before 11/12.

| Order | Run | Purpose | Section |
|---|---|---|---|
| 1 | v5, 5 tasks | confirm watchdog on Kaggle; code share drops | §6, §5.2 |
| 2 | v3, 40 tasks, seed 0 | baseline | §5.1–5.2 |
| 3 | v5, 40 tasks, seed 0 | output economy | §5.2 |
| 4–5 | v3 & v5, seed 1 | second seed | §5.2 |
| 6–8 | cap 3 / 6 / 8 on the better of v3/v5, seed 0 | time scaling | §5.3 |
| 9 | 36 calls on the better config | tool budget | §5.4 |

Freeze date for numbers: **2026-11-08**; writing/editing 11/08–11/11; submit by 11/11 (one day margin).

## Open questions for the user

- ~~Timing~~ **Decided 2026-10-19: publish in full detail.**
- Code release: a public repo/notebook must exclude `data/` (rule 2.4.b). Release `local_eval/`,
  `scripts/`, `submission/` only.
- Team/author name for the Writeup.
