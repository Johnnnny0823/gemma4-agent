# Tokens, Not Tools: Anatomy of a Wall-Clock-Bound Software-Engineering Agent on a 4-bit 31B Open Model

**Author: johnsnowmanyoyoyo (Kaggle)**

*What limits a local Gemma 4 agent under a fixed time budget, how to evaluate it reliably without the official infrastructure, and how to keep unattended evaluation from silently burning compute.*

## Abstract

Software-engineering (SWE) agent papers usually report how many issues an agent resolves; they rarely
report where its budget goes. We study a single-agent Gemma 4 31B (W4A16) SWE agent under the
constraints of the Gemma 4 Developer Agent Competition: four NVIDIA L4 GPUs, a 32k-token context and a
12-hour budget for about 120 tasks run sequentially, graded by hidden all-or-nothing tests. From execution traces we find that the agent loop is almost entirely bound by token generation (≈31
tokens/s), yet relieving each resource has no detectable effect: on 40 validated tasks, doubling the time cap,
raising the tool budget by 43%, doubling the reasoning budget, adding prompt rules, a reproduction-script check, graph tools and a deliberation prompt none gives a detectable
gain: nine runs of eight configurations solve 18.2 ± 1.6 of 40 tasks (range 15–21, paired p ≥ 0.125), no wider than one
configuration's re-run, which flips about five tasks.
Failures are mostly misdirected edits, not exhausted budgets. We also show that running the official
grader outside its container validates only 48 of 129 reference patches, and that per-task dependency
pinning restores 100; and we document three failure modes that froze unattended GPU runs for up to 12
hours, with a layered watchdog that bounds the cost of any freeze. All code is public.

## 1. Introduction

Coding agents built on large hosted models now resolve a large share of real GitHub issues
[Jimenez et al., 2024; Yang et al., 2024; Wang et al., 2025]. Running one locally changes the
problem: the model is smaller and quantized, the hardware is fixed, and the budget is wall-clock time
rather than dollars. The Gemma 4 Developer Agent Competition makes this explicit. Every submission is a configuration (prompt, sampling, tool and time
budgets) for one model, `gemma-4-31b-it-qat-w4a16-ct`, served by vLLM on 4×L4; roughly 120 hidden
tasks run one after another inside a 12-hour limit, and a task scores only if every hidden test passes.

The obvious knobs are the tool-call budget, the time cap, the reasoning budget and the prompt.
Public notebooks tune them by leaderboard score, but a score on ≈60 tasks moves by about one task
between identical resubmissions (§4.3), as much as most compared changes. We therefore ask: **what is the binding resource
of a local SWE agent under a wall-clock budget, and which interventions buy more useful work per
second?**

Our contributions:

1. **A budget anatomy from traces.** Generation dominates; a few long turns and re-quoted code hold
   most of the tokens; prompt rules about *when* to edit are weakly followed (§5.1).
2. **Seven controlled interventions on validated tasks** (time cap, tool budget, reasoning budget,
   prompt rules, reproduction check, graph tools, deliberation prompt) with paired tests: none has a detectable effect. Budget is not binding once moderate;
   localization and intent look like the limits (§5.2–5.5).
3. **A reliable local-evaluation recipe without Docker**: gold/empty-patch validation and per-task
   dependency pinning (48 → 100 usable tasks), plus a noise estimate for leaderboard deltas (§4).
4. **Failure modes of unattended GPU evaluation** and a layered watchdog that bounds their cost (§6).

## 2. Setting

**Tasks.** Each task is a real Python repository at a base commit plus an issue text. The agent edits
`/workspace`; the harness takes `git diff`, applies it in a clean container together with a hidden
test patch, and runs pytest. A task counts only if pytest exits 0 with no failures, errors or skips in
the target tests; edits to test and configuration files are stripped from the patch. The public
practice set has 129 tasks (fastapi 67, rich 48, requests 13, httpx 1); the hidden set has ≈120 tasks
from private repositories, half on the public and half on the private leaderboard.

**Model and serving.** vLLM with tensor parallelism 4, `max_model_len` 32,768 (prompt, reasoning and
output together) and the Gemma 4 tool-call and reasoning parsers [Kwon et al., 2023; Gemma Team,
2026]. The harness compacts context past 14,336 tokens.

**Tools.** `run_command`, `read_file` (≤150 lines per call), `edit_file`, `write_file`, and the free
`get_status` and `submit_patch`; three code-graph tools are optional and unregistered by default.

**Budget rule.** Organizers confirmed that tasks run sequentially and that exceeding 12 hours currently
errors the whole submission. We therefore require the *worst case*, every task using its full cap, to
fit: with 427 s of model start-up and a conservative 30 s of setup per task, a 4.5-minute cap gives
10.1 h for 120 tasks. Our packaging script refuses any configuration that violates this.

## 3. Agent

We use a single ReAct-style tool-calling agent [Yao et al., 2023] with no sub-agents and no adapter:
thinking enabled (per-turn thinking budget 4,096 tokens, thoughts kept in context), at most 8,192
output tokens per turn, temperature 0.2. The system prompt asks the agent to (1) list the exact names,
messages and status codes the issue requires, copied verbatim; (2) locate code with one targeted
`git grep` and short reads; (3) edit early; (4) run at most one targeted check, revert any test-file
change and submit. It forbids servers, background processes, full test-suite runs and `pip`.
Table 1 lists our submissions; each changes one thing.

*Table 1. Submitted configurations (public leaderboard, ≈60 hidden tasks).*

| Version | Change from previous | Public score |
|---|---|---|
| v1 | single agent, 4 min, 28 tool calls, no graph tools | 0.12 |
| v2 | 4.5 min; no servers/background processes; stop after submitting | 0.15 |
| v3 | edit before tool call #8; edit at once if half the time is gone | 0.17 |
| v4 | v3 with 36 tool calls | 0.15 |
| v5 | v3 with output economy (§5.3) | 0.10 |
| v6 | v3 with 8-minute cap (two submissions) | 0.17, 0.15 |
| v7 | v6 plus correctness-oriented prompt (batched search, run the issue example, whole test file) | 0.15 |

## 4. Evaluating locally without the official infrastructure

The official grader runs each task in Docker. Kaggle notebooks, where the GPUs are, cannot, so the
harness falls back to a subprocess sandbox sharing the notebook's Python environment. Can it grade at all?

### 4.1 Gold and empty patches

For each of the 129 tasks we ran the official verification twice: with the empty patch (must fail)
and the reference patch (must pass). Only tasks meeting both are usable; out of the box most fail (Table 2).

*Table 2. Usable tasks under the subprocess sandbox.*

| Configuration | Usable / 129 | Dominant failure |
|---|---|---|
| As shipped | 48 | missing test-only packages (`inline_snapshot` 27, `dirty_equals` 7); collection errors 24 |
| + test-only wheels and their dependencies | 54 | fastapi tasks vs. Starlette 1.6 (`on_startup` removed): 53 failures |
| + per-task dependency pinning | **100** | rich output differences (Pygments version), requests' httpbin fixture |

Pinning reads each repository's `[project].dependencies` ranges at its base commit and installs the
newest matching version from the competition's offline wheels into that task's sandbox, instead of the
environment's latest. Afterwards 61/67 fastapi and 39/48 rich tasks are usable; requests (0/13) and
httpx (0/1) are not, mostly from a missing httpbin fixture. Four tasks pass even with an empty patch
and carry no signal.

The lesson: **an SWE benchmark run outside its container quietly becomes a dependency-resolution
benchmark**. Validating gold and empty patches costs ≈23 s per task and should precede any comparison.

### 4.2 Timing what the budget rule needs

The harness's per-task duration includes verification, which the 12-hour limit excludes, so we time
container setup and the agent loop separately. On Kaggle: model start-up 380–427 s; setup 3–9 s per task.

### 4.3 How noisy is the leaderboard?

Five identical submissions of our v6 scored 0.17, 0.15, 0.15, 0.18 and 0.18 (sd ≈0.015, about one
task), and a public notebook's configuration that had scored 0.24 scored 0.13 when we resubmitted it
unchanged. Our v1–v4 differences are within this range; v5's drop of 0.07 (≈4 tasks) is not, yet it
did not replicate locally (§5.3). Locally we run every configuration on the same 40 validated tasks
(seed 0) and test paired outcomes with an exact McNemar test.

## 5. Where does the budget go, and what helps?

All runs below use the same 40 tasks drawn from the 100 validated ones, one seed, with a base
configuration "v6" (v3's prompt, 8-minute cap, 28 tool calls, 4,096-token thinking budget). Each
variant changes one thing.

### 5.1 Anatomy of a time-capped run

We parsed ATIF traces (timestamps, token counts, tool calls) of the 40 v6 runs.

**Generation is the bottleneck.** Completion tokens accumulate linearly with wall time at 31
tokens/s (25–35 per task); prefill and tools are negligible. A time cap is effectively a completion
token cap: 4.5 minutes ≈ 8k tokens. v6 tasks used 8.0k tokens on average; the three longest turns held
about half, and 29% of the text was fenced code, re-quoted from tool results or drafted twice.

**Rules about when to edit are weakly followed.** Despite "edit before call #8", only 15 of 40
first edits came by call 8. Early editing correlates with success (pass rate 67% for first edit ≤ 8,
50% for 9–16, 22% from 17 on, 0 of 2 with no edit), though the direction of causation is unclear.

**Exhausted budgets mean failure.** Of 40 runs, 30 ended by submitting (18 passed); the 6 that used
all tool calls failed, as did 3 of 4 that ran out of time, mostly paging through long modules (one has
4.6k lines) rather than searching.

### 5.2 Interventions on budget

If time were the constraint, the 8-minute cap would help, yet median agent time was 259 s and only 4
of 40 runs hit the cap; on the leaderboard it scored 0.17 and 0.15 against 0.17 at 4.5 minutes. Raising tool calls from 28 to 40 rescued one of the six exhausted runs
and lost others. Doubling the thinking budget (with a matching output limit) left the nine runs whose
turns had filled the old limit unchanged (Table 3).

*Table 3. 40 validated tasks, one seed, paired against v6.*

| Variant | Change from v6 | Solved | Only v6 / only variant | McNemar p |
|---|---|---|---|---|
| v6 | — | 19 | — | — |
| v6c40 | 40 tool calls | 18 | 3 / 2 | 1.0 |
| v6t8k | thinking 8,192, output 12,288 | 18 | 3 / 2 | 1.0 |
| v6b | 3 prompt rules (§5.4) | 15 | 4 / 0 | 0.125 |
| v8repro | reproduction-script check (§5.4) | 18 | 3 / 2 | 1.0 |
| v8graph | graph tools registered (§5.4) | 19 | 3 / 3 | 1.0 |
| v10sub | deliberation prompt, v6 limits (§5.4) | 18 | 4 / 3 | 1.0 |
| v10deep | same prompt, 12 min, 40 calls, HIGH | 21 / 18 (2 seeds) | 0 / 2 and 2 / 1 | 0.5, 1.0 |

Pooled, the nine runs solve 18.2 ± 1.6 tasks (sd), comparable to the gap between one configuration's two seeds (21
vs 18). Configurations are thus indistinguishable from re-run noise: no detectable effect, not proof
of equality.

### 5.3 Output economy

If time is tokens, removing redundant tokens should buy steps. v5 added to v3 a rule to keep
reasoning to a few sentences, never copy code from tool results (cite `file:line`), and write new code
once. On the public leaderboard v5 scored 0.10 against v3's 0.17, larger than resubmission noise, which
suggested that shorter reasoning hurts [Han et al., 2024; Chen et al., 2024]. Locally the paired result
disagrees: v3 solved 16 of the 40 tasks and v5 17 (only v3 solves one, only v5 two; p = 1.0), with
identical agent time (222 vs 223 s) and tool calls (19.0 vs 19.1). The leaderboard drop is therefore
most likely noise, a reminder of §4.3.

### 5.4 Prompt rules and verification

Failures with correct files were the largest class (§5.5), so v6b adds three rules to v6: infer
expected behaviour from existing tests and the changelog when the issue is only a title or dead link;
do only what the issue asks (hidden tests compare strings exactly); fix errors at their source, not
with `try`/`except`. It solved 15 tasks, four fewer than v6 and none uniquely: no benefit, not proof of harm. Two more variants changed nothing: v8repro reproduces the issue in a script before and after the edit; v8graph registers the graph tools (called only three times in 40 tasks). A prompt that forces deliberation before each edit (root cause, two candidate fixes, diff check) made little difference: v10sub (v6 limits) solved 18, and v10deep with a 12-minute cap, 40 calls and `thinking_level: HIGH` generated 37% more tokens yet solved 21 on seed 0 and 18 on seed 1.

### 5.5 What actually limits the agent

**Noise is large.** Re-running v6 flips about five tasks. Across eight configurations 11 tasks pass in
all, 17 in none and 12 in some; 23 pass at least once. The best of several attempts would add
four tasks, but the competition allows one attempt.

**Failures are about direction, not budget.** For the 80 v6 and v6c40 runs we compared the agent's
edited files with the reference patch. 2 runs never edited; 4 never found the right file; 9 read it
and edited elsewhere; 12 edited only some of the needed files (4 needed new example files that cannot
be guessed); and **16 edited the right files but failed the tests**. In five we read, the causes
were additions beyond the request (an extra schema key), missed implied behaviour, and title-and-link
issues where the agent guessed the intent or patched the symptom. Issues of under 25
words once links are removed (15 tasks) passed 4 times in v6, against 15 of the other 25. None of our budget or prompt changes
targets these.

## 6. Keeping unattended evaluation from burning compute

Kaggle offers about 30 GPU-hours a week, and 4×L4 sessions count double. Three of our runs froze;
a session that errors or hits the 12-hour limit keeps no outputs, and together they exhausted a
week's quota. Each had a different cause:

1. **A task never returned**, probably because of a process that never exits. Fix: run each task in
   a thread with a hard timeout.
2. **The whole process stopped**, including that watchdog thread. Partial outputs from a later run
   showed the watchdog *had* fired and then blocked on the next `print`. The child process had
   inherited the notebook's stdout pipe, which nobody drained, and the harness's live progress display
   filled it. Fix: send child output to files and switch the display to quiet mode.
3. **The supervisor's own deadline never fired.** It ran inside the notebook kernel, which could
   block in the same way.

Our final design rests on one principle: **a watchdog must live outside the failure domain it
guards**. Each layer works even if every layer inside it is frozen: (i) the notebook cell only sleeps
and polls a detached process, then kills it by process group and saves outputs; (ii)
`timeout -s KILL` wraps the supervisor; (iii) the supervisor restarts the run when a task overruns
its cap by 15 minutes, gives up if model start-up exceeds 30 minutes (a restart would hang again) and
removes leftover inference and sandbox processes; (iv) inside the run, a per-task thread timeout and
`faulthandler` stack dumps show where a hang occurred. The overall deadline scales with the task
count (1.2 h for 5 tasks), so even a total freeze costs bounded quota. We injected five faults on Linux (a hung task flooding stdout and ignoring SIGTERM, a hung model
start, a task that never ends, a SIGSTOPped supervisor, and a clean run); every run ended on time with
no processes left behind.

## 7. Related work

SWE-bench [Jimenez et al., 2024] grades issue resolution by hidden tests; SWE-bench Verified
[OpenAI, 2024] filters it by human review. Our gold/empty validation is a cheap analogue that removes
tasks the *grading environment* cannot judge. SWE-agent [Yang et al., 2024] and OpenHands
[Wang et al., 2025] study interface and platform design; Agentless [Xia et al., 2024] shows a fixed
localize–repair–validate pipeline can rival agents. Test-time compute [Snell et al., 2024;
Muennighoff et al., 2025] and overthinking or token-budget work [Chen et al., 2024; Han et al., 2024]
study accuracy versus tokens, mostly on math. We take the systems view: on fixed local hardware a
wall-clock budget *is* a token budget.

## 8. Limitations

The practice repositories are public and may have been seen in pre-training, so we compare
configurations, not absolute rates. The subprocess sandbox is not the official Docker one, and two
repositories drop out of validation. With 40 tasks and one seed, only effects of
five or more tasks are detectable (a repeat differs by that much), so null results mean "no
detectable effect". Leaderboard figures come from ≈58 tasks. The validation and watchdog recipes apply
to any containerized benchmark run on shared or preemptible compute.

## Code

https://www.kaggle.com/datasets/johnsnowmanyoyoyo/tokens-not-tools-code (`local_eval/`, `scripts/`, `submission/`; competition data is not redistributed).

## References

- Chen, X., Xu, J., Liang, T., et al. (2024). Do NOT Think That Much for 2+3=? On the Overthinking of o1-Like LLMs. arXiv:2412.21187.
- Gemma Team, Google DeepMind (2026). Gemma 4 Technical Report. arXiv:2607.02770.
- Han, T., Wang, Z., Fang, C., Zhao, S., Ma, S., & Chen, Z. (2024). Token-Budget-Aware LLM Reasoning. arXiv:2412.18547.
- Jimenez, C. E., Yang, J., Wettig, A., Yao, S., Pei, K., Press, O., & Narasimhan, K. (2024). SWE-bench: Can Language Models Resolve Real-World GitHub Issues? ICLR 2024. arXiv:2310.06770.
- Kwon, W., Li, Z., Zhuang, S., et al. (2023). Efficient Memory Management for Large Language Model Serving with PagedAttention. SOSP 2023. arXiv:2309.06180.
- Muennighoff, N., Yang, Z., Shi, W., et al. (2025). s1: Simple test-time scaling. arXiv:2501.19393.
- OpenAI (2024). Introducing SWE-bench Verified. https://openai.com/index/introducing-swe-bench-verified/
- Snell, C., Lee, J., Xu, K., & Kumar, A. (2024). Scaling LLM Test-Time Compute Optimally can be More Effective than Scaling Model Parameters. arXiv:2408.03314.
- Wang, X., et al. (2025). OpenHands: An Open Platform for AI Software Developers as Generalist Agents. ICLR 2025. arXiv:2407.16741.
- Xia, C. S., Deng, Y., Dunn, S., & Zhang, L. (2024). Agentless: Demystifying LLM-based Software Engineering Agents. arXiv:2407.01489.
- Yang, J., Jimenez, C. E., Wettig, A., Lieret, K., Yao, S., Narasimhan, K., & Press, O. (2024). SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering. NeurIPS 2024. arXiv:2405.15793.
- Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). ReAct: Synergizing Reasoning and Acting in Language Models. ICLR 2023. arXiv:2210.03629.
