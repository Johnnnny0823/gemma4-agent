# CLAUDE.md — Gemma 4 Developer Agent 比賽專案

> 給 Claude Code 的專案說明。請先完整讀完本檔，再依「任務清單」順序執行。
> 2026-10-14 已對照 Kaggle Overview／Data／Rules 頁與官方 `reference/HARNESS_README.md` 查證；仍未解的項目標 ❓。
> **技術細節以 `reference/HARNESS_README.md` 為準**，本檔只摘要。

---

## 1. 專案目標

參加 Kaggle 比賽 **Google - The Gemma 4 Developer Agent Competition**
- 主賽：https://www.kaggle.com/competitions/gemma-4-developer-agent
- 論文賽：https://www.kaggle.com/competitions/gemma-4-developer-agent-paper

**目標（使用者，2026-10-20）：公開榜 0.25 以上**（當時第一名 0.24，我們最好是 v3 的 0.17，差約 5 題／60 題）。

我們要做三件事：
1. 產出一份合規的 `submission.zip`（agent 設定檔，不是程式）。
2. 建立**本地評測**：在 129 題公開練習集上自己跑分，取代每天只能送 1 次、雜訊又大的公開榜。
3. 系統性做實驗並記錄結果，作為論文賽素材。

## 2. 時程

| 日期 (2026, UTC 23:59) | 事項 |
|---|---|
| 11/12 | 論文賽截止 |
| 11/25 | 主賽報名（需接受規則）／組隊合併截止 |
| 12/2 | 主賽最終提交 |

## 3. 比賽規則摘要

### 任務
- 每題是一個真實 Python 專案的 issue（bug 修復或功能需求）。
- Agent 在 `/workspace`（Container A）修改程式碼 → `git add -N . && git diff --binary` 產生 patch → 在乾淨的 Container B 套用 → 套 `test_patch` → 跑 pytest。
- **pytest exit 0 且 JUnit XML 無 failure／error、目標測試全部通過且未被 skip 才得分**；沒有部分分數；空 patch = 0 分。
- 公開練習集：129 題（fastapi 67、rich 48、requests 13、httpx 1）。
- 隱藏測試集：約 120 題，來自私有專案，公開榜／私人榜各半。

### 練習集資料（已確認，`data/tasks.jsonl`）
- 欄位：`instance_id`、`repo`、`base_commit`、`problem_statement`、`hints_text`、`patch`、`test_patch`、`created_at`。**沒有 FAIL_TO_PASS 欄位**，目標測試從 `test_patch` 取得。
- 129 題的 `hints_text` 全部為空。patch 是 `--- a/` 格式（無 `diff --git` 標頭）。
- 其他資料（需在 Kaggle 下載）：`snapshots/<instance_id>.tgz`、`graphs/`、`embeddings/`、`wheels/`、`docker/`、`sandbox/setup.py`。
- 依規則 2.4.b，比賽資料**不可提供給未參賽者**：`data/` 不得推到公開 repo。

### 送出格式（已確認）
- `submission.zip` 根目錄要有**恰好一個** `agent.yaml`（或 `agent.yml`／`root_agent.yaml`／`root_agent.yml`）。
- 副檔名白名單：`.yaml .yml .md .txt .py .json .safetensors`（**`.json` 是 LoRA 的 `adapter_config.json` 必需**；不含 `.sh`）。
- 解壓後 < 3 GiB；不可有 symlink；`!include` 相對於**所在檔案**解析，不可跳出送出檔根目錄（官方範例在子目錄用 `../prompts/x.md` 是合法的）。
- agent 類型：`LlmAgent`（預設）、`SequentialAgent`、`ParallelAgent`、`LoopAgent`。
- LoRA：`adapters/<名字>/adapter_config.json` + `adapter_model.safetensors`，`agent.yaml` 寫 `adapter: <名字>`；rank ≤ 128。
- `generate_content_config` 不可含 `tools`、`system_instruction`、`http_options`、`safety_settings`、`response_schema`。
- **instruction 中的 `{識別字}` 會被當成 session state 變數**：只有 `{problem_description}` 一定存在；`{hints}` 只在有提示時存在，必須寫 `{hints?}`；其他 `{name}` 會在執行時出錯。

### 模型與評分環境
- 模型：**`gemma-4-31b-it-qat-w4a16-ct`**。所有 agent 必須用同一個基礎模型。
  - ❓ 來源互相矛盾：Overview 頁寫「目前只支援 31B」；但 HARNESS_README 和官方人員的 Getting Started notebook 都列了 4 個允許的模型，那份 notebook 甚至**預設用 12B**。12B 生成比較快，同樣時間能做更多步，策略上值得考慮。→ 在討論區問清楚或找人實測。確認前，`build_submission.py` 預設只允許 31B（加 `--allow-other-models` 可以放寬）。
- 4 × L4，vLLM `max_model_len=32768`（提示 + 思考 + 輸出）。
- 有自動 context 壓縮：每 15 個事件、超過 14,336 token 時觸發。
- **12 小時**限制含 vLLM 啟動、每題 sandbox 準備時間，**不含** Phase 2 驗證時間。`max_time_minutes` 只計 agent loop 時間，不含容器準備。
- ✅ **以下由 Kaggle 官方人員 Ryan Holbrook 在討論區「Scoring-run questions」確認**：
  - 題目**循序執行**。
  - 評分機**只讀** `eval_config.yaml` 的 4 個欄位；**沒填的欄位沒有上限**（不是 README 寫的 60 分鐘／100 次）。
  - **超過 12 小時目前整份送出會報錯（0 分）**。原本規劃改成「沒跑完的題目算 0 分」，但 7 天前他說要重新考慮，因為公開和私人題目是在同一次 12 小時評測裡一起跑的。另有參賽者回報：超過 12 小時有時仍有分數、有時報錯，行為不一致。
  - → **規則：最壞情況（每題都用滿 `max_time_minutes`）必須在 12 小時內跑完。** `build_submission.py` 會強制檢查這點。
- 每天只能送 1 次，最終可選 2 份。

### 工具（已確認 9 個）
`run_command`、`read_file`、`edit_file`、`write_file`、`get_status`、`submit_patch`，加上 `get_code_neighbors`、`search_similar_code`、`get_code_subgraph`。
- `submit_patch`、`get_status` 不算工具次數。
- `read_file` 每次最多 150 行／10,000 字元；指令輸出上限 5,000 字元；單一指令逾時預設 300 秒。
- 工具次數 ≥ 20 且剩 ≤ 10 次時，每個工具回應都會自動附上 `budget_warning`。
- 沒呼叫 `submit_patch` 就結束時，harness 會自動擷取 diff 並照常評分。
- 每輪結束時若沒有工具呼叫也沒送出，會注入繼續提示（nudge）；連續 3 次後結束該題。

### 自動處理（不必靠 prompt 防範，但仍浪費預算）
- patch 中對測試檔（`test_*.py`、`*_test.py`、`tests/` 等）和 `conftest.py`、`pytest.ini`、`pyproject.toml`、`setup.cfg` 等設定檔的修改會**被剝除**（不會導致失格，但那部分修改等於白做）。
- **若修正必須改 `pyproject.toml`／`setup.cfg`，這些改動會被丟掉。**
- `/workspace` 裡的暫存檔**會**進 patch（非測試檔不會被剝除）→ 一律放 `/tmp`。

## 4. 已知有效做法（公開榜 0.18 → 0.22／0.24）

來源：Kaggle 公開 notebook（verracodeguacas「Budget-Fit Single Agent」、honghanhhh「Gemma 4 Baseline | LB 0.24」、hitarthjain0「What Took LB 0.12 → 0.24」）與討論區 746250。

1. **單一 agent**：加分析用子 agent 實測只多 1 題。
2. **時間多、工具次數少**：每題 8 分鐘、28 次工具。⚠️ 循序執行下 8 分鐘最壞情況約 18 小時，那些 notebook 沒超時是因為大多數題目提早結束，或是剛好遇到超時不報錯的情況。我們目前用 4 分鐘，詳見第 6 節。
3. **第 12 次工具前一定要改檔**：到第 12 次還沒改的有 87% 失敗（注意：這是相關，非因果，值得做消融實驗）。
4. `max_output_tokens: 8192`（官方範例 16384 會撞 32k 上限）。
5. **思考要開**，`include_thoughts: true`；關掉解題數少一半。
6. **不註冊 3 個圖搜尋工具**（幾乎都回空），改用 `git grep`。（HARNESS_README 說名稱會做 4 層模糊比對，「要完全一樣的名稱才查得到」可能不完全成立，值得做消融實驗。）
7. 題目要求的名稱、錯誤訊息、狀態碼**一字不差照抄**（隱藏測試逐字比對）。
8. 改完就送，不等本地測試變綠。

### 雜訊警告
同一份送出重送 4 次得到 0.17、0.15、0.13、0.15。公開榜 0.22 與 0.24 只差約 1 題，**在雜訊範圍內**。不要用公開榜判斷單次修改是否有效。

## 5. 目錄結構

```
gemma4-agent/
├── CLAUDE.md
├── reference/                # 官方原檔，不要改
│   ├── HARNESS_README.md
│   └── sample_submission/    # 官方範例（含 2 個 r=4 的示範 LoRA）
├── data/                     # 比賽資料，不可公開
│   └── tasks.jsonl           # snapshots/ graphs/ embeddings/ wheels/ 尚未下載
├── submission/               # 打包進 zip 的內容（根目錄 = zip 根目錄）
│   ├── agent.yaml
│   ├── eval_config.yaml
│   ├── prompts/system.md
│   └── configs/sampling.yaml
├── scripts/
│   ├── build_submission.py   # 驗證 + 打包 → dist/submission.zip
│   └── estimate_budget.py    # 12 小時預算檢查
├── dist/                     # 打包產出
├── local_eval/
│   ├── gold_check.py         # 參考解答／空 patch 對照 → experiments/valid_tasks.json
│   ├── run_eval.py           # 跑 agent → experiments/results.csv
│   ├── supervise.py          # process 外的看門狗（notebook 端）
│   └── analyze_traces.py     # trace → 每題生成 token／速度／首次改檔／結束原因
├── experiments/
│   ├── configs/              # 實驗變體（每個是一份完整的 submission 目錄）
│   ├── gold_check.jsonl / valid_tasks.json
│   └── results.csv
├── paper/
│   ├── draft.md              # 論文規劃：章節要點、§9 GPU 實驗排程
│   └── paper.md              # Writeup 全文（英文；已有數據的章節已寫完，待實驗處標 [TODO-EXP]）
└── notebooks/
    ├── kaggle_gold_check.ipynb  # CPU，先跑這個
    └── kaggle_local_eval.ipynb  # L4x4
```

## 6. 設定（已依官方範例核對）

實際內容見 `submission/`，語法與 `reference/sample_submission/` 一致。和官方範例的差異：

| 項目 | 官方範例 | 我們 | 理由 |
|---|---|---|---|
| 子 agent | `code_analyzer` (AgentTool) | 無 | 第 4 節第 1 點 |
| LoRA | `main_lora`／`tool_lora`（r=4，只動第 0 層，示範用） | 無 | 示範用的 LoRA 沒有實際效果，還會讓生成變慢約 11% |
| 圖工具 | 3 個都註冊 | 不註冊 | 第 4 節第 6 點 |
| `max_output_tokens` | 16384 | 8192 | 第 4 節第 4 點 |
| `eval_config` | 60s／10 次／1 分／50 輪 | 180s／28 次／**4 分**／80 輪 | 循序執行下 4 分鐘的最壞情況約 10.25 小時 |
| system.md 裡的預算數字 | — | 不寫死 | harness 會在第一則訊息的「Task Budget」段落附上實際預算，避免兩邊數字不一致 |

`eval_config.yaml` 的 `timeout_seconds` **只限制 Phase 1 的單一 `run_command`**；Phase 2 評分用的 pytest 在評分機上固定 300 秒，不受此值影響。

**時間上限的取捨**：4 分鐘是「最壞情況也保證跑完」的保守值。最壞情況的估算用了兩個猜測值：每題容器準備 60 秒、vLLM 啟動 15 分鐘，**都要用本地評測實測取代**。如果實測顯示大多數題目提早結束，可以改用統計估計（`estimate_budget.py` 的第 99 百分位）放寬時間上限，但上限一定要設，而且最壞情況仍不可超過 12 小時。

## 7. 任務清單（依序執行）

### 任務 1：查證 ⚠️ 項目 — ✅ 完成（2026-10-14）
平行／循序已由官方人員確認為循序，見第 3 節。

### 任務 2：`submission/` 與打包腳本 — ✅ 完成
`python scripts/build_submission.py` 會檢查：唯一的根設定檔、副檔名白名單、symlink、大小與檔案數、YAML 語法、`!include` 存在且不跳出根目錄（含循環與深度檢查）、子 agent／`agent_tool` 遞迴、模型唯一且在允許清單內、工具名稱、`generate_content_config` 的禁用欄位與上限、LoRA 檔案與 rank、instruction 的 `{}` 變數、`eval_config.yaml` 的欄位。之後輸出 `dist/submission.zip`，並回讀確認 zip 根目錄有 `agent.yaml`。
- 常用參數：`--src <dir>`、`--check-only`、`--strict`（警告視為錯誤）、`--allow-other-models`。
- 已驗證：我們的送出檔和官方範例都能通過；13 種故意弄壞的情況都會被擋下。

### 任務 3：預算檢查腳本 — ✅ 完成
`python scripts/estimate_budget.py [--experiment-id X] [--setup-seconds 60] [--overhead-minutes 15] [--lora]`
- 計算循序執行下的最壞情況：vLLM 啟動 + 120 ×（`max_time_minutes` + 容器準備）。超過 12 小時以 exit 1 結束，落在最後 1 小時的安全餘裕內會警告。也會印出「安全的時間上限」。
- 有 `experiments/results.csv` 時，另外印出實測的平均、標準差、用滿時間上限的比例、期望總時長和約第 99 百分位。
- `--setup-seconds`（60）和 `--overhead-minutes`（15）都是猜的，**要用本地評測實測值取代**（改程式裡的常數，`build_submission.py` 也會一起套用）。
- `build_submission.py` 共用同一套計算：沒有 `eval_config.yaml`、沒寫 `max_time_minutes`，或最壞情況超過 12 小時，都會直接拒絕打包。

### 任務 4：本地評測（核心）— 程式已寫好並對照原始碼核對，尚未在 Kaggle 上實跑
**官方 harness 的取得方式（已確認）**：
- 套件來源：Kaggle dataset `metric/gemma-4-developer-agent-wheelhouse`，共 41 個 wheel。這三個套件都不在 PyPI 上：使用者下載到的是 `swegemma` **0.2.11**、`adk-submission` 0.2.13、`adk-eval-core` 0.1.0（討論區多數人提到的是 0.2.7，代表 dataset 有更新過）。掛載路徑是 `/kaggle/input/datasets/metric/gemma-4-developer-agent-wheelhouse`。
- **對照原始碼確認的事實**（解開後放在 `%TEMP%\g4whl\`，只讀不執行）：
  - `TaskResult.duration_seconds` 從 Phase 1 開始一路算到 Phase 2 結束，**包含驗證時間**。12 小時限制不計驗證時間，所以 `run_eval.py` 改成傳入自己建立的 `SwegemmaContext`，分別記錄 `setup_seconds`（容器準備）和 `agent_seconds`（agent 執行），`estimate_budget.py` 用這兩欄估算。
  - trace 格式是 ATIF v1.7：`steps[].tool_calls[].function_name`，`first_edit_call` 照這個結構精確解析。
  - `!include` 可以用 `..`，只要最後落在根目錄內；但 `config_path`（子 agent 和 agent_tool）**完全不能出現 `..`**。`build_submission.py` 已補上這項檢查。
  - `verify_task(sandbox, config, task, snapshot_path, *, agent_patch=...)` 就是評分機的 Phase 2，可以直接拿來做參考解答對照。
  - 0.2.11 的 `_ensure_container_site_packages` **仍會把 repo 自己已發行的套件注入 site-packages**，而且路徑寫死成 `python3.13`。所以「已安裝套件蓋過 `/workspace`」的問題還在。
- 唯一可信的 API 用法參考：官方人員的 notebook「Getting Started - Gemma 4 Developer Agent」（https://www.kaggle.com/code/ryanholbrook/getting-started-gemma-4-developer-agent）。它的做法：安裝 wheel → `VllmServer` → `EvalConfig(sandbox='subprocess', ...)` → `Evaluator.evaluate_task(task=, task_index=, total_tasks=)`（async）。結果物件有 `resolved`、`test_exit_code`、`agent_patch`、`tool_calls`、`duration_seconds`。
- 模型路徑：`/kaggle/input/models/google/gemma-4/other/<model>/2`。

**`local_eval/run_eval.py`**：照官方 notebook 的呼叫方式寫成。
- 參數：`--subset N`（用固定的抽樣種子，所以每個實驗跑到的題目相同）、`--task-ids`、`--task-list`、`--seed`（寫進 sampling YAML 的 `seed:`）、`--experiment-id`。
- 每跑完一題就寫一行 CSV；同一組 experiment_id + seed 重跑時會跳過已完成的題目，可以接續中斷的 session。
- 會印出 vLLM 啟動花了幾秒，用來取代 `estimate_budget.py` 裡猜的 `OVERHEAD_MINUTES`。
- 本機已測過不依賴 harness 的部分：seed 寫入、config hash、抽題、ATIF 解析、CSV 接續、摘要，以及 `estimate_budget.py` 讀取新增的計時欄位。
- ❓ 只能在 Kaggle 上確認：harness 本身的實際執行情況。

**⚠️ 本地分數的可信度問題**（討論區，官方人員已回覆）：Kaggle 上沒有 Docker，只能用 subprocess sandbox，而它會讓部分參考解答（gold patch）驗證失敗。有人抽 6 題測試只通過 2 題，原因有兩個：
1. 缺少測試依賴：`dirty_equals`、`inline_snapshot`、`typing-inspection`、`pytest-httpbin`。
2. 系統已安裝的 requests／httpx 蓋過了 `/workspace` 的原始碼。

官方人員說 Docker sandbox 沒有這個問題，私人評分用的是 Docker，依賴也不同。→ **`local_eval/gold_check.py` + `notebooks/kaggle_gold_check.ipynb`**（CPU，不需要 GPU 和模型）：每題用 `verify_task` 跑兩次，空 patch 應該失敗、參考解答應該通過。兩者都符合預期的題目寫進 `experiments/valid_tasks.json`，之後所有實驗都用 `run_eval.py --task-list experiments/valid_tasks.json`。每題結果會即時寫入 `gold_check.jsonl`，中斷後可以接續；失敗原因會自動分類（缺哪個模組、被已安裝套件蓋過、patch 套不上、測試失敗）。**這是在 GPU 上跑任何實驗之前要先做的事。**

**⚠️ Kaggle 環境是 Python 3.13（2026-10-15 實測）**：新建 notebook 的 Python 是 3.13，但 wheelhouse 有 9 個只支援 cp312 的 wheel（apache_tvm_ffi、cbor2、ijson、msgspec、nvidia_cudnn_frontend、outlines_core、pybase64、setproctitle、xgrammar），全部是 vLLM 執行時的依賴，所以 pip 會整批失敗。
- 兩個 notebook 的安裝格都改成依 wheel 標籤篩選。gold check（`ALLOW_SKIP = True`）跳過這 9 個，不影響，而且評分機 sandbox 本身也是 Python 3.13（`Dockerfile.sandbox`、`container_setup.py` 寫死 `python3.13`），所以 3.13 反而更接近評分環境。
- **GPU 評測必須用 Python 3.12**：對官方人員的「Getting Started」notebook 按 **Copy & Edit**，複本會沿用它鎖定的舊環境，再把 `kaggle_local_eval.ipynb` 的格子貼進去。`kaggle_local_eval.ipynb` 的 `ALLOW_SKIP = False`，環境不對時會直接報錯並說明。

**用 Kaggle CLI 操作（使用者偏好，2026-10-15）**：`pip install kaggle`（已安裝 2.2.4），登入用 `kaggle auth login`（OAuth，由使用者自己執行，Claude 不經手憑證）。`scripts/kaggle_push.py` 會先把要上傳的內容放進 `build/kaggle/`，確保 `data/`、`reference/` 不會被上傳：
- `python scripts/kaggle_push.py dataset -m "msg"`：上傳新版本的 `<user>/gemma4-agent-code`；第一次上傳要加 `--create`，只想看會上傳什麼就加 `--dry-run`。
- `python scripts/kaggle_push.py kernel gold --set LIMIT=6`：推送並執行 gold check notebook，`--set` 可以改 notebook 裡 `NAME = value` 形式的參數。
- `python scripts/kaggle_push.py fetch gold`：查看執行狀態，下載輸出，並把 `gold_check.jsonl` 和 `valid_tasks.json` 放進 `experiments/`。
- 因為 dataset 會連同 `experiments/` 一起上傳，下次執行時 gold check 會接續上次的進度。

**執行紀錄**
- 2026-10-15 gold check 第一批 6 題：4 題可用，2 題失敗（`inline_snapshot` 缺失，`fastapi_15030`、`fastapi_14962`）。每題約 13 秒（gold 約 4 秒、empty 約 9 秒），所以全部 129 題大約 30 分鐘。之後已推送 v2（`LIMIT=None`）跑全部題目。
- GPU 的 Python 3.12 問題：官方 notebook 的 metadata（`kaggle kernels pull ryanholbrook/getting-started-gemma-4-developer-agent -m`）裡有 `docker_image: gcr.io/kaggle-private-byod/python@sha256:37c64f…`，以及 `machine_shape: NvidiaL4`（就是 L4x4）。`kaggle_push.py` 的 eval kernel 會帶上同一個 `docker_image`，用來鎖定 3.12 環境。模型路徑的 framework 是 `Other`。
- gold check 全部 129 題：**48 題可用**（rich 39/48、fastapi 9/67、requests 0/13、httpx 0/1）。失敗原因：缺 `inline_snapshot` 27 題、缺 `dirty_equals` 7 題、collection error 24 題（requests 多半是缺 httpbin fixture）、tests failed 17 題（rich 的語法高亮輸出不同，疑似 Pygments 版本差異）。另有 4 題空 patch 也會通過（fastapi_14873、requests_7309/7315/7427），這些題目無法提供訊號。
- 補測試依賴：subprocess sandbox 的 venv 用 `system_site_packages=True`，會沿用主機上已安裝的套件，所以 `extra_wheels/` 裡的 wheel 由 notebook 用 `pip --no-deps` 裝到主機上。**踩過的坑**：`inline_snapshot` 是 pytest 外掛，裝上後每次 pytest 啟動都會載入它，而它依賴的 `executing` 在 Kaggle 的 3.13 映像上不存在，第一次重測因此 81 題全部失敗。已補上 `executing` 和 `asttokens`。重測要用 `--set RECHECK_FAILED=True`。
- **12B 冒煙測試已成功（2026-10-15）**：`kernel eval --model 12b --set SUBSET=3 --set "SUBMISSION_DIR = 'experiments/configs/smoke_12b'"`。`NvidiaL4X1` 會直接 ERROR（log 是空的），改用 `NvidiaL4`（L4x4）才能跑。鎖定的 `docker_image`（Python 3.12）有效。3 題通過 1 題（rich_3518）；三題都用滿 240 秒；每題準備時間只要 3–4 秒（subprocess）；`first_edit_call`、trace、CSV 都正確寫出。Kaggle 下載的 kernel log 常常是空的，所以 vLLM 啟動時間改寫進 `<run_dir>/vllm_startup_seconds.txt`。

- 補完 `executing`、`asttokens` 後重測：可用題目 **48 → 54**（fastapi 9 → 15）。剩下的 fastapi 失敗有 53 次是同一個錯誤 `Router.__init__() got an unexpected keyword argument 'on_startup'`：Kaggle 映像的 Starlette 是 1.6，太新了。比賽 `wheels/` 有 starlette 0.19–1.6 各版本。官方的 `sandbox/setup.py`（已下載到 `build/compdata/`）只會挑最新版，所以它也不會替舊題目選舊版。
- `local_eval/subprocess_deps.py`：在 subprocess 模式下替換 harness 的 `install_test_dependencies`，依每題 `pyproject.toml` 的 `[project].dependencies` 範圍，從比賽 wheels 挑版本，用 `pip --no-deps --no-index` 裝進該題 sandbox 的 venv。**第一版沒生效**：診斷紀錄（`/kaggle/working/pin_log.jsonl`）顯示 sandbox 裡沒有 `/wheels`，因為 subprocess 不會把 wheels 放進 sandbox。已改成用主機上的絕對路徑；sandbox 的路徑改寫規則 `(?<![\w.-])/wheels` 不會動到 `.../agent/wheels`，所以安全。**這個修正版的診斷已經送出（TASK_IDS = fastapi_14786、fastapi_14962），但還沒抓到結果，CLI 的登入就過期了。**
- **Kaggle CLI 的 OAuth token 幾小時就會過期**，症狀是 `kernels.get` 被拒、`datasets list -m` 空白。需要使用者重新執行 `kaggle auth login`。
- 時間上限實驗設定 `experiments/configs/cap3|cap4|cap6|cap8`：cap6 和 cap8 過不了送出檢查（最壞情況超過 12 小時），只用來在本地量測。實測每題準備只要 3–4 秒（subprocess），如果評分機的 Docker 也差不多，安全上限約 5 分鐘，但還沒證實，所以維持 4 分鐘。

- **改用主機路徑的版本固定已生效（2026-10-15）**：TASK_IDS 診斷顯示 fastapi_14786（原本是 Starlette 錯誤）變成 VALID。完整重測後可用題目 **54 → 100/129**（fastapi 61/67、rich 39/48、requests 0/13、httpx 0/1）。剩下的失敗：tests failed 14、collection 8、unknown 2、requests 被已安裝套件蓋過 1。另有 4 題空 patch 也會通過（fastapi_14077、requests_7309/7315/7427）。每題 gold check 約 23 秒（每次都要在 sandbox 裡 pip install）。
- Kaggle 下載輸出時偶爾會出現暫時性的 502，檔案內容會變成 HTML 錯誤頁。遇到時隔 30 秒重抓；kernel log（`*.log`）有時有內容，可以拿來當備援。
- **GPU 配額**：L4x4 每週約 30 小時、以 2 倍計算 → 實際約 15 小時。31B 每題約 4 分鐘加上驗證時間，所以每次實驗固定抽 **40 題**（約 3 小時、消耗約 6 小時配額），使用者已同意。
- 2026-10-15 已送出 31B cap4 baseline：`kernel eval --model 31b --set "SUBMISSION_DIR = 'experiments/configs/cap4'" --set "SEEDS = [0]" --set "SUBSET = 40" --set "TASK_LIST = 'experiments/valid_tasks.json'"`（kernel version 3）。

- **2026-10-15 31B cap4 第一次執行失敗**（kernel v3，13:35→17:10 ERROR）：**Kaggle 背景執行只要 ERROR，就完全不保留輸出和 log**，等於白花約 7 小時配額。當時 GPU 配額還剩 22/30 小時，所以不是配額用完，推測是某一題拋出例外，`check=True` 讓整個 notebook 失敗。已修正：`run_eval.py` 每題各自捕捉例外，出錯的題記為失敗並寫入 `task_errors.log`；notebook 不再用 `check=True`，並且一定會把 `results.csv`、`*_task_errors.log`、`*_vllm_startup_seconds.txt` 輸出。修正後已重跑（v4）。
- GPU 配額在哪裡看：kaggle.com/code 頁面最上方或個人頁面的 Quotas 區塊（Kaggle GPU x / 30 hrs）。

- **2026-10-18 v4base 本地執行又在第 2 題凍住 12 小時**（fastapi_13537，這題上一次執行是正常通過的 → 凍住是隨機發生的）。這次連 `run_eval` 自己的看門狗執行緒都沒有任何輸出，代表**整個 process 都卡住了**（推測是某個 C 層的呼叫一直不釋放 GIL；確切原因不明。另外已排除 `edit_file` 的 regex 層：token 都是字面值，不會發生災難性回溯）。教訓：**同一個 process 裡的看門狗不可靠**。修正：`local_eval/supervise.py` 改從 notebook kernel 的 process 監看 `<run_dir>/current_task.json`，超過「時間上限 + 900 秒」就 kill 整個 process group，並 `pkill vllm`、`pkill swegemma_sandbox`，然後重新啟動；`run_eval.py` 重啟時看到殘留的 marker，就把那題記為失敗並接著跑下一題。另外加了 10.5 小時的總期限，時間到會主動停止，讓 notebook 還來得及存輸出（被 Kaggle 在 12 小時取消的話什麼都不會留下）。本機已用一個故意卡住 GIL 的假任務做端到端測試，結果正確。
- 那次執行唯一有結果的是第 1 題：fastapi_11194 通過（tools 33、第 27 次才第一次改檔、257 秒）。vLLM 啟動 357 秒。

- **2026-10-18 第三次凍住（20 題、DEADLINE_HOURS=2.3）**：從 20:12 開始，到 00:30 還是 RUNNING，**連 supervisor 的總期限都沒有觸發**，GPU 配額用到 **32:38 / 30**，超額了，這週不能再用 GPU。推測 supervisor 卡在 `_kill_tree` 裡沒有設 timeout 的 `proc.wait()`／`pkill`：如果子程序卡在不可中斷的狀態（例如 GPU／NCCL 等待），SIGKILL 也殺不掉，supervisor 就會跟著卡死。已修正：`wait(timeout=60)`、`pkill` 加 timeout=30；supervisor 每 5 分鐘寫一次心跳到 `/kaggle/working/supervisor.log`；`run_eval` 每題開始時用 `faulthandler.dump_traceback_later(cap+300s)` 設定時，時間到會把所有執行緒的 stack 寫進 `<run_dir>/stacks.log`（這是 C 層的 timer，就算 GIL 被佔住也照樣能寫；本機已實測）。**下一次 GPU 執行只跑 5 題，目的是抓出凍住的原因**，用 `stacks.log` 判斷卡在哪一行。
- **被取消後還是有留下部分輸出（2026-10-19）**：v4base 共 8 題、通過 2 題（fastapi_14349、14616），5/8 用滿 270 秒，agent 平均 232 秒；第一次改檔落在第 10、29、14、15、11 次，另有一題沒改 → **prompt 寫的「第 8 次前改檔」大多沒被遵守**。vLLM 啟動 427 秒。卡住的是 `fastapi_15280`：**in-process 看門狗其實有觸發**（`task_errors.log` 有 TaskHardTimeout），但 `current_task.json` 沒被刪除，也就是主執行緒卡在寫完 log 之後的下一行 `print()`。**新的根因假設：stdout 管道被塞滿而阻塞**。子程序繼承了 notebook kernel 的 stdout，harness 的 rich live display 又大量輸出；管道一旦沒人讀，所有執行緒的 print 都會永久卡住。這跟之前看到的「輸出停在半行（`ModelField represe`）」、「好幾小時沒有任何輸出」都吻合。**修正**：supervisor 把子程序的 stdout／stderr 寫進 `/kaggle/working/run_eval_attemptN.log`（也順便解決 log 拿不到的問題）；`EvalConfig(display_mode="quiet")`。
- **Kaggle 網頁的 Logs 分頁預設顯示的是最後一次「成功」的版本**（使用者截圖兩次都是 version 2 的 12B 冒煙測試），不是正在跑的那個版本；要用版本選單切換。
- **2026-10-19 trace 分析（`local_eval/analyze_traces.py`，報告在 `experiments/analysis_v4base.md`）**：
  - **agent 時間幾乎全花在生成 token**：31B 在 L4x4 約 **31 tok/s**（25–35），工具執行和 prefill 可忽略。4.5 分鐘上限 ≈ 每題只能生成約 8k token。所以「省 token」等於「多做幾步」。
  - 每題最大的 3 個回合平均佔 52% 的生成量（單回合可到 2–4k token）。
  - **生成文字中 32% 是 ``` 程式碼區塊**：模型在推理裡大段照抄剛讀過的程式碼，或先打草稿再在 `edit_file` 裡重寫一次。8 題共出現 171 次 "Wait"（約每回合 1 次）。→ v5 的 prompt 改動依據。
  - 結束原因（8 題）：submit 3、工具次數用完 2、時間用完 3。工具次數用完的題目都是用 `read_file` 一段段翻 fastapi 的超長檔（`applications.py` 約 4600 行，大多是 `Doc()` 說明文字）。「第 8 次前改檔」仍沒被遵守（首次改檔在第 2、5、10、11、14、15、29 次）。
- supervisor 的 stdout 修正已在本機測過：子程序輸出 50 MB 寫進 log 檔，1 秒跑完，沒有阻塞。
- **2026-10-19 防卡死改成多層，每一層都不依賴內層還活著**（使用者要求「不要再卡住耗掉 GPU」）：
  1. notebook 執行格只會 `sleep` + `poll()`（`supervise.run_detached`），沒有任何會阻塞的呼叫，也不經過 kernel 的 stdout pipe；時間到就 `killpg` + `pkill`（不等待）然後往下走，保證能存輸出。**第三次 12 小時超時的推測原因**：之前 supervisor 跑在 notebook kernel 裡，kernel 本身卡住，它的期限就跟著失效。
  2. supervisor 改成獨立 process，外面包一層 coreutils `timeout -s KILL`（期限 + 15 分鐘）。
  3. supervisor：任務 marker 超過「上限 + 900 秒」就殺掉重啟；**vLLM 啟動超過 1800 秒就直接放棄**（`run_eval` 啟動時會寫 `__vllm_startup__` marker；重啟只會再卡一次）。結束時一律清掉殘留的 vLLM／sandbox。
  4. `run_eval` 自己的 thread 看門狗 + faulthandler。
  - **總期限依題數自動計算**：(0.35 h + 題數 ×（上限 + 3 分鐘）) × 1.25，不超過 `DEADLINE_HOURS`。5 題約 1.2 小時、40 題約 6.7 小時。異常結束（rc 不是 0 或 2）就不再跑下一個 seed。安裝格加了 timeout，卡住時會提早報錯，不會一直燒時間。
  - 結束碼：0 正常、2 到期限、3 vLLM 啟動卡住、None 被最外層殺掉。紀錄在 `/kaggle/working/supervisor.log`、`supervisor_stdout.log`、`run_eval_attempt*.log`。
  - **踩過的坑**：supervisor 裡不能 `pkill -f run_eval.py`，因為 supervisor 自己的命令列就含這個字串，會把自己殺掉。
  - 已在 WSL Ubuntu（真的 Linux）用假的 run_eval 測過 5 種情境，全部正確收尾、沒有殘留 process：正常、某題卡住（同時狂印 stdout 並忽略 SIGTERM）、vLLM 啟動卡住、某題永遠卡住、supervisor 本身被 SIGSTOP（由 `timeout` 層在期限 + 10 秒收掉）。測試腳本在 session scratchpad，沒放進專案。

**正式送出紀錄**（`kaggle competitions submit gemma-4-developer-agent -f dist/submission.zip -m "..."`；使用者授權「適合的時候可以送出」）

| 日期 | ref | 內容 | 公開榜 | 備註 |
|---|---|---|---|---|
| 2026-10-15 | 57218462 | v1：單一 agent、4 分鐘／28 次、無圖工具、max_out 8192 | **0.12** | 沒有超時。比公開 notebook（8 分鐘）的 0.22–0.24 低，時間上限可能是主因 |
| 2026-10-16 | 57255123 | v2：上限 4.5 分鐘；prompt 加上「禁止啟動伺服器／背景程序」和「`submit_patch` 後不再呼叫工具」 | **0.15** | 比 v1 多 0.03（約 2 題），但在雜訊範圍內。從送出到出分約 13.8 小時 |
| 2026-10-17 | 57287899 | v3：v2 加上「第 8 次工具呼叫前一定要改檔」，以及「剩不到一半時間又還沒改檔就立刻改」。zip 存成 `dist/submission_v3.zip` | **0.17** | 依據：本地 31B 有 2/6 題到 240 秒都沒改檔，空 patch 必然 0 分。v1→v3 連續三次上升，但每一步都在雜訊範圍內 |
| 2026-10-18 | 57330454 | v4：v3 加上 `max_tool_calls` 28→36（`dist/submission_v4.zip`） | **0.15** | 比 v3 低約 1 題，在雜訊範圍內；看不出提高工具次數有幫助。**目前最好的是 v3（0.17）**。公開榜頂端是 0.24，大量隊伍在 0.22 |
| 2026-10-19 | 57373376 | v5：v3（28 次）加上 prompt「推理只寫幾句、不照抄工具結果裡的程式碼（用 `file:line`）、新程式碼只在 `edit_file` 裡寫一次」（`dist/submission_v5.zip`、`experiments/configs/v5`） | **0.10** | 依據：生成速度是瓶頸，32% 的生成是程式碼區塊。未經本地評測（GPU 配額本週已超額）。**比 v3 低 0.07（約 4 題），超出同一份送出重送的波動範圍（0.13–0.17，sd≈0.016）→ 很可能真的變差**。推測：那些「看起來浪費」的程式碼引用和長推理其實是模型的工作記憶，壓短推理的效果類似關掉思考（第 4 節第 5 點：關掉思考解題數少一半）。2026-10-19 已把 `submission/` 還原成 v3（`experiments/configs/v3` 也是 v3）；v5 只保留在 `experiments/configs/v5`，作為論文的對照組 |
| 2026-10-20 | 57413560 | **v6：v3 只把 `max_time_minutes` 4.5→8**（`experiments/configs/v6cap8`、`build/v6/submission.zip`） | **0.17** | **沒有超時報錯**（送出到出分約 17.2 小時，含排隊）→ 8 分鐘在評分機上實際跑得完。分數和 v3 一樣，在雜訊範圍內：**時間加倍沒有明顯幫助**。原本的設計：**刻意的時間實驗**（使用者同意「先 8 分鐘看看」；GPU 配額用完，所以直接用正式評分測）。最壞情況 17.1 小時，必須靠大部分題目提早結束才能在 12 小時內跑完；報錯就代表 8 分鐘太長。打包要加 `--allow-overtime`（預設仍會擋）。依據：本地 31B 約 31 tok/s，4.5 分鐘 ≈ 每題只能生成 8k token；v5 壓縮推理反而掉分 → 時間才是瓶頸 |
| 2026-10-21 | 57457151 | **v7：v6（8 分／28 次）+ prompt 改正確性**（`experiments/configs/v7`、`build/v7/submission.zip`）：多個獨立搜尋合併成一次指令、用 `sed -n` 一次讀多段、看一個呼叫端或測試、功能題照抄最近的同類寫法（含 `__all__` 等註冊處）、平行實作（sync／async、Client／AsyncClient）都要改、未提及的輸入維持原行為、`edit_file` 失敗的處理、驗證改成先重跑 issue 範例再跑**整個**對應測試檔（`timeout 150 … -x -q`，最多 3 次） | **0.15** | **沒有超時**（送出到出分約 17.2 小時）。比 v6 低 1 題，在雜訊範圍內，看不出 prompt 改動有幫助。目前 v3＝v6＝0.17 仍是最好。依據：公開榜 0.24 的 notebook（honghanhhh，8 分／28 次，只改 prompt）主打這幾點。評分機會跑整個測試檔，所以「改壞既有行為」也是 0 分。v3／v6 的「第 8 次前改檔」保留 |
| 2026-10-22 | 57501376 | **校準：honghanhhh「Gemma 4 Baseline \| LB 0.24」的 submission.zip 原封不動**（`build/nb024/submission.zip`） | **0.13** | **結論：它當初的 0.24 主要是運氣（或是不同版本）**。同一份設定在我們手上只拿 0.13（約 7–8 題 vs 14 題）。送出到出分約 15 小時、沒有超時。→ 公開榜幾乎無法分辨這類設定；我們的 v3／v6（0.17）並不比「0.24 notebook」差。要提高平均只能靠本地評測。目的：看 0.24 是不是運氣。v7 幾乎一樣、拿 0.15。若再拿 ≥0.22 → 它比 v7 多的東西（註冊圖工具、每次呼叫計畫）值得逐一測；若 ≈0.15–0.17 → 公開榜分不出這些設定 |
| 2026-10-23 | 57544675 | **v6 重送第 2 次**（和 57413560 同一個檔案，`build/v6/submission.zip`，SHA-256 開頭 8e1d2f1c4f5377b8） | **0.15** | **v6 兩次：0.17、0.15，平均 0.16（約 9 題／58 題）**。送出到出分約 14 小時、沒有超時。和公開 budget-fit 設定送 7 次的平均（約 10 題）差不多。UTC 01:33 才送出（排程在 00:02，電腦睡眠延後） |

- **2026-10-22 校準實驗準備**（使用者決定）：明天原封不動送出公開 notebook `honghanhhh/gemma-4-baseline-lb-0-24` 的 `submission.zip`（`kaggle kernels output` 下載，存在 `build/nb024/submission.zip`，SHA-256 開頭 bd9ff917147d37ae），看它的 0.24 是不是運氣。內容：8 分／28 次／`timeout_seconds` 240、有註冊 3 個圖工具但 prompt 叫模型不要用、prompt 和我們的 v7 幾乎一樣（v7 就是參考它寫的），另有明確的每次呼叫計畫（第 1–8 次讀、第 12 次前一定要改）。⚠️ 那份 notebook 10/20 有重跑過，無法確認現在的版本就是當初拿 0.24 的那版。
- **公開榜只有 58 題（2026-10-20 讀 dmitriigluzdov「Public Agent Ideas and Evidence」）**：1 題 ≈ 0.017。**完全相同的檔案重送，解題數可以差到 6 題**（例：7／7／9／11／13）；budget-fit 參考設定送 7 次是 8–11 題，平均約 10 題（≈0.17）。→ 0.24（14 題）主要是運氣好的那一次；我們的 v3／v6 0.17 ≈ 平均水準。**要到 0.25 需要平均往上推再加運氣：好設定要重複送**。v5 的 0.10（6 題）也可能有一部分是雜訊。
- **2026-10-22 公開榜快照（內建瀏覽器，未登入也能看）**：第一名仍是 0.24（4 隊同分），接著一長串 0.22，還沒有人到 0.25。
- **2026-10-24 使用者決定：暫停每日送出**，等 GPU 本地評測有結果再決定送什麼。所有設定的公開榜都落在 0.13–0.17（約 8–10 題），小調整已到天花板；要到 0.25 需要平均多 5 題，得靠本地評測找出真正有效的改動，或 LoRA 微調。
- **GPU 配額每週六 UTC 00:00（台灣週六 08:00）重置**（2026-10-24 使用者確認）。不是滾動 7 天：10/22、10/23 都停在 30:16 / 30。
- 2026-10-24 台灣 00:57（UTC 週五 16:57）推送 5 題診斷被拒：「Maximum weekly GPU quota of 30.00 hours reached」→ **台灣已過午夜不代表 UTC 已到週六**，要等台灣 08:00。已設背景排程在 UTC 00:05 自動推送（`v6cap8`、SUBSET=5、valid_tasks、seed 0），被拒會每 10 分鐘重試，跑完自動 `fetch eval`。私有 dataset 已在 10/24 更新（含 v6cap8、v7）。
- **那個背景排程沒有成功**（離開碼 4、沒有任何輸出，推測是等待中被電腦睡眠或 App 重啟中斷）。**2026-10-24 UTC 05:51 手動推送成功：kernel 第 7 版**，5 題診斷（v6cap8），依題數自動算出的總期限約 1.6 小時。
- **5 題診斷結果（2026-10-24，kernel v7，COMPLETE）**：**防卡死正常**：排隊 15 分鐘、實際執行約 26 分鐘，supervisor 心跳正常、run_eval 離開碼 0、沒有任何一題被強制終止、`stacks.log` 沒觸發。消耗配額約 1 小時。vLLM 啟動 355 秒。
  - **2/5 通過**：rich_3006、rich_3718 通過（第 5、6 次工具就改檔）；fastapi_14266、14306、15280 都沒過。
  - **8 分鐘上限一次都沒用到**（agent 最長 366 秒）。fastapi 三題都把 **28 次工具用光**：14266 完全沒改檔（v4base 時也一樣，36 次都沒改），15280 第 29 次才想改（已超過預算），14306 第 18 次才改。→ **在 v6 設定下，綁住表現的是工具次數，不是時間**，這解釋了為什麼 v6（8 分）和 v3（4.5 分）的公開榜一樣。
  - 單回合最大 4107 token 出現兩次 ≈ `thinking_budget` 4096 的上限，代表有回合把思考預算整個用完。
  - 程式碼區塊佔生成文字 20%（v4base 是 30%）。trace 分析在 `experiments/analysis_v6cap8_diag.md`；結果已合併進 `experiments/results.csv`。
  - `analyze_traces.py` 修正：用完工具次數後模型常會再呼叫一次免費的 `submit_patch`，結束原因要算成「工具次數用完」。
- **2026-10-24 40 題配對比較（使用者同意）**：`experiments/configs/v6c40` ＝ v6 只把 `max_tool_calls` 28→40。背景腳本（session scratchpad 的 `chain40.sh`）依序跑：**v6cap8 40 題（kernel v8，UTC 07:11 推送）→ 跑完下載、合併 → v6c40 40 題**，兩組都用 `valid_tasks.json` 抽 40 題（同一批）、seed 0、`DEADLINE_HOURS = 5.5`（兩組最壞共約 22 小時配額）。每組輸出另存在 `build/kaggle/output/eval_v6_40`、`eval_v6c40_40`，結果自動合併進 `experiments/results.csv`（以 experiment_id＋task＋seed 去重）。v6cap8 的實驗 id 和 5 題診斷相同，重疊的題目會直接沿用、不重跑；比較時要只取這 40 題。
  - 40 題清單存在 `experiments/subset40.json`（用 run_eval 同樣的抽題方式重現：`data/tasks.jsonl` 順序、`random.Random(0).sample(valid, 40)`）。
  - **v6 40 題結果（kernel v8，UTC 07:16→10:15，約 3 小時，正常結束、沒有重啟）：通過 19/40（47.5%）**，fastapi 10/23、rich 9/17。agent 平均 270 秒、中位數 259 秒、最長 480 秒；4 題用滿 8 分鐘、12 題用光 28 次工具、7 題空 patch。vLLM 啟動 364 秒。trace 分析在 `experiments/analysis_v6_40.md`：31 tok/s、每題平均 8.0k token、程式碼區塊 29%。
  - **結束原因 vs 通過**：主動送出 18/30、**工具次數用完 0/6**、時間用完 1/4。**第一次改檔 vs 通過**：第 8 次以內 10/15（67%）、第 9–16 次 7/14（50%）、第 17 次以後 2/9（22%）、沒改 0/2。→ 用完工具次數的題目全軍覆沒，早改檔的題目通過率高（相關，非因果）。
  - **v6c40 40 題結果（kernel v9，UTC 10:27→13:58，約 3.5 小時，正常結束）：通過 18/40**，和 v6 的 19/40 **沒有差別**。配對：只有 v6 過 3 題（fastapi_14616、rich_3506、rich_3718）、只有 v6c40 過 2 題（fastapi_9753、rich_4075），exact McNemar p = 1.0。v6 的 6 題「工具次數用完」在 v6c40 只救回 1 題（rich_4075）。agent 平均 290 秒（v6 270）、6 題用滿 8 分鐘（v6 4 題）、平均工具 23.5 次（v6 20.9）、空 patch 4（v6 7）、40 題都有改檔。trace 分析在 `experiments/analysis_v6c40_40.md`。
  - **結論：多給工具次數沒有幫助**（和公開榜 v4 的結果一致）。用完次數的題目不是「差一點就解出來」，而是根本沒找對地方。**同一個 seed 重跑也有約 5 題翻轉**（3＋2），代表本地 40 題×1 seed 只看得出差 5 題以上的效果；小改動要比較需要更多 seed 或更多題。
  - 這週 GPU 配額已用約 14 小時（診斷約 1 小時＋兩組約 13 小時），剩約 16 小時。
- **2026-10-24 失敗題目離線分析**（報告 `experiments/failure_analysis_v6_40.md`，逐題表 `experiments/failures_v6_40.md`，工具 `local_eval/analyze_failures.py`：對照參考解答改的檔案和 agent 的 `edit_file`）：
  - 兩組 80 次解題的失敗分類：沒改檔 2、沒找到該改的檔案 4、看過卻改了別的 9、只改部分檔案 12（其中 4 題要新增 `docs_src/` 範例檔，幾乎猜不到）、**改對檔案但測試沒過 16（最大宗）**。
  - 改對檔案卻失敗的原因（5 題細看）：**畫蛇添足**（fastapi_14791 多加一個 schema key，逐字比對失敗）、**漏隱含行為**（rich_3052 該回傳正規選項）、**issue 只有標題＋連結時猜錯方向或治標**（rich_3470、3772、3953）。
  - **標題型 issue（去掉連結後 < 25 字）通過率 4/15（27%），描述完整的 15/25（60%）**；agent 離線看不到連結內容。
  - 9/40 題有回合用滿 4096 思考預算，其中只過 3 題。
  - 下一個實驗候選：A. 思考預算 4096→8192（`max_output_tokens` 8192→12288）；B. prompt：最小改動＋標題型 issue 先讀既有測試／CHANGELOG 推斷行為；C. v6 seed 1 量雜訊。
- **2026-10-25 實驗 A（使用者選）**：`experiments/configs/v6t8k` ＝ v6 只改 `thinking_budget` 4096→8192、`max_output_tokens` 8192→12288（兩者一起改，否則思考會擠掉工具呼叫）。v6／v6c40 的 2076 個回合 prompt 最長 19.2k token，加 12.3k 輸出仍在 32.7k 內。同一批 40 題、seed 0、`DEADLINE_HOURS = 5.5`，背景用 scratchpad 的 `run_one.sh v6t8k v6t8k_40` 跑（推送→監看→下載到 `build/kaggle/output/eval_v6t8k_40`→合併進 results.csv）。
  - **實驗 A 結果（kernel v10，UTC 16:20→19:42，3.4 小時，正常結束）：通過 18/40，和 v6 的 19/40 沒有差別**。配對：只有 v6 過 3 題（fastapi_14430、14616、rich_3777）、只有 v6t8k 過 2 題（fastapi_14791、9425），McNemar p = 1.0。agent 平均 276 秒（v6 270），3 題用滿 8 分鐘，空 patch 9。**原本用滿 4096 思考預算的 9 題，結果和 v6 完全一樣**（過的仍過、沒過的仍沒過）。新設定下只有 4/933 回合用滿 8192；prompt 最長 18.7k，沒有撞 32k。失敗分類：沒改檔 3、沒找到 3、看過卻改別的 6、只改部分 5、改錯 5。
  - **三組（v6／v6c40／v6t8k）合起來**：40 題中**至少一組通過 23 題、三組都通過 14 題** → 約 9 題是「看運氣」的題目。每組平均約 18–19 題。
  - **結論：時間（4.5→8 分）、工具次數（28→40）、思考預算（4096→8192）三個旋鈕都沒有效果**，表現卡在本地約 46% 的平台。「三組任一通過 23 題」代表如果能從多次嘗試中挑出對的那次，最多可再多約 5 題，但比賽每題只跑一次，需要 agent 自己在一次執行裡驗證、重試。
  - 本週 GPU 配額已用約 21 小時（診斷 1＋三組各約 7），剩約 9 小時。
- **2026-10-25 實驗 B（使用者說「開始吧」，理解為選 B）**：`experiments/configs/v6b` ＝ v6 的 prompt 只加 3 行：Step 1 加「issue 只有標題或打不開的連結時，先讀受影響函式的既有測試、docstring、CHANGELOG 推斷預期行為，用一句話寫下來再動手」；Step 3 加「只做 issue 要求的事，不加沒提到的欄位／參數／行為（測試逐字比對）」和「在錯誤產生的地方修，不用 try/except 蓋掉錯誤、不刪掉 issue 提到的功能」。其他設定和 v6 完全相同。同一批 40 題、seed 0、`DEADLINE_HOURS = 5.5`，背景 `run_one.sh v6b v6b_40`。比較時特別看 15 題標題型 issue（v6 只過 4 題）。
  - ⚠️ 用 Python 在 Windows 寫檔會把 LF 換成 CRLF（v6b 的 prompt 第一次就這樣），寫完要 `sed -i 's/$//'` 或用 `newline=''`。
  - **實驗 B 狀態（2026-10-25 UTC 11:25，換對話時）**：kernel v11 已 COMPLETE（UTC 08:10 推送，約 3 小時跑完）。**結果已下載到 `build/kaggle/output/eval_v6b_40/`，40 筆已合併進 `experiments/results.csv`（UTC 11:3x 確認）**，接手時可跳過步驟 1–2，直接做步驟 3 的分析。新對話接手步驟：
    1. 檢查 `build/kaggle/output/eval_v6b_40/` 存在、`grep -c '^v6b,' experiments/results.csv` 是 40。
    2. 如果沒有：`python scripts/kaggle_push.py fetch eval`（要 `PYTHONIOENCODING=utf-8`），把 `build/kaggle/output/eval` 複製成 `eval_v6b_40`，再 `python -I local_eval/merge_results.py build/kaggle/output/eval/results.csv experiments/results.csv v6b`。⚠️ fetch 會覆蓋 `build/kaggle/output/eval`，所以 **先確認舊對話的下載已結束**（`eval_v6b_40` 存在就代表完成了）。
    3. 分析：`python local_eval/analyze_traces.py build/kaggle/output/eval_v6b_40/eval/v6b_seed0/results/traces --results experiments/results.csv --experiment-id v6b --out experiments/analysis_v6b_40.md`；`python local_eval/analyze_failures.py` 加上四組 `--run`（v6cap8／v6c40／v6t8k／v6b，trace 路徑同上格式）、`--task-list experiments/subset40.json`；用 `experiments/subset40.json` 做 v6 對 v6b 的配對比較（exact McNemar），並**分開看 15 題標題型 issue**（去掉連結後 < 25 字；v6 只過 4/15）和 fastapi_14791（畫蛇添足）、rich_3772（治標）。
    4. 結果記進本節，再決定下一步：B 有效（多 5 題以上，或標題型明顯改善）→ 考慮用每日送出測；無效 → 先寫論文（三個旋鈕＋prompt 都沒效、雜訊量化、失敗分類）。
  - **實驗 B 結果（2026-10-25，kernel v11）：v6b 通過 15/40，v6 為 19/40，沒有變好**。配對：只有 v6 過 4 題（fastapi_11194、14430、rich_3506、3777），只有 v6b 過 0 題，exact McNemar p = 0.125（方向偏差，但 n 太小不顯著）。fastapi_14791（畫蛇添足）、rich_3772（治標）兩題仍失敗。標題型 issue：用「去連結後 ≤80 字」只有 10 題（v6 過 2、v6b 過 1），無法重現先前「15 題」的切法，結論是 prompt 加長沒有幫助標題型。v6b：首次改檔中位約第 12 次、27 題主動送出、9 題工具次數用完、4 題時間用完；33% 生成是程式碼區塊，31 tok/s（`experiments/analysis_v6b_40.md`）。**結論：prompt 加規則（B）無效甚至可能略差**，連同三個旋鈕，本地 5 組設定都落在 15–19/40。下一步建議：停止調 prompt／旋鈕，轉為寫論文（雜訊量化、失敗分類、旋鈕無效、v5 變差），GPU 配額（剩約 2–3 小時，10/31 重置）留給論文需要的少量補跑。
  - **2026-10-25 論文已補完實驗結果**：`paper/paper.md` 的 §5 重寫為 5.1–5.5（v6 解剖、旋鈕表 Table 3、v5 輸出節省、v6b prompt、噪音與失敗分類），摘要與貢獻同步改成「四個旋鈕都無效」；`[TODO-EXP]` 已清空，全文約 2,900 字（含表格，上限 3,000）。備份在 `~/.claude/backups/2026-10-25/paper.md`。作者署名已加（Kaggle 帳號 johnsnowmanyoyoyo）、Table 1 已補 v6/v7、引用早已查證（無 `[TODO-CITE]`）。仍待：Code 連結（待使用者決定公開時機與平台，建議定稿後發布成公開 Kaggle dataset，不得含 `data/`、`reference/`）、v3 vs v5 本地配對未做（論文已如實說明沒跑）。
  - **可重複使用的腳本已搬進專案**（原本在 session scratchpad）：`scripts/run_one.sh <config 目錄名> <標籤>`（推送 40 題→監看→下載到 `build/kaggle/output/eval_<標籤>`→合併；參數寫死 SUBSET=40、seed 0、`DEADLINE_HOURS = 5.5`），`local_eval/merge_results.py`（依 experiment_id＋task＋seed 去重合併）。
  - 本週（UTC 10/24 起）GPU 配額已用約 27–28 小時（診斷 1＋四組各約 6–7），**剩約 2–3 小時，下一次重置是台灣 10/31（六）08:00**。
- **公開榜 ≠ 最終名次**：最終看私人榜（另一半題目）。同一份設定重送碰到好運，只會讓公開榜好看，不會讓私人榜變好；最後選的 2 份送出要看「平均」表現（本地評測＋多次送出的平均），不要挑公開榜最高的那一次。
- **kaggle CLI 2.2.4 會在輸出最前面印「outdated version」警告**（2026-10-23 起），用 `--csv` 解析前要先 `sed -n '/^ref,/,$p'` 跳過標題前的行，不然會讀不到欄位。
- 背景排程（sleep 迴圈）在電腦睡眠時會被延後：10/23 預定 UTC 00:02 送出，實際 01:33 才送。
- Kaggle CLI 登入過期時，`~/.kaggle/credentials.json` 的修改時間不會更新，可以用這個判斷使用者有沒有真的重新登入成功。
- **送出檔名必須剛好是 `submission.zip`**：用 `submission_v3.zip` 送出時，上傳會成功，但 CreateSubmission 回 400 Bad Request。保存版本時可以用別的檔名，但送出前要複製成 `<目錄>/submission.zip`。每日名額在 UTC 00:00 重置（2026-10-17 00:07 送出成功）。

- **2026-10-15 31B cap4 第二次執行（v4）卡死 12 小時**：前 6 題正常（通過 2 題：fastapi_13537、fastapi_14349；6 題中 4 題用滿 240 秒），第 7 題 `fastapi_14361` 在 agent 開始後就沒有任何輸出，直到 12 小時上限被取消，這週的 GPU 配額大概用光了。推測是 agent 啟動了不會結束的程序（例如 uvicorn），而 subprocess 讀取 pipe 一直等不到結束。**修正**：`run_eval.py` 加上 `run_with_watchdog`（每題放在 daemon thread 裡，超過「時間上限 + 600 秒」就放棄）；notebook 改用 `python -u`（之前 stdout 被緩衝，log 裡看不到每題的進度）；prompt 禁止啟動伺服器和背景程序。
- **實測值**：31B 的 vLLM 啟動需要 380 秒（12B 是 329 秒）；每題準備 6–9 秒（31B 執行時）。`estimate_budget.py` 的預設值改成 `OVERHEAD_MINUTES=7`、`SETUP_SECONDS=30`（保留空間給評分機的 Docker）。
- **之前 kernel log 都是空的，真正原因**：Windows 用 cp950 編碼，kaggle CLI 寫入 log 時遇到 emoji 就中斷。設定 `PYTHONIOENCODING=utf-8` 後就正常（`kaggle_push.py` 已經內建）。另外，跑 Python 加了 `-I` 會忽略這個環境變數。
- 12B 的 log 裡看到：agent 在第 172 秒就 `submit_patch`，但之後又呼叫 `get_status`，一直等到 240 秒逾時才結束 → prompt 已加上「`submit_patch` 後只回一句話」。

**下一步（依序）**
0. （2026-10-19 更新）GPU 配額重置後，第一次執行用 `experiments/configs/v5` 跑 5 題：同時確認凍住問題已解決（看 `/kaggle/working/run_eval_attempt*.log`、`supervisor.log`、`stacks.log`），並用 `analyze_traces.py` 確認程式碼區塊比例和每題生成量是否下降。沒問題再做 v3 對 v5 的 40 題比較。
1. 抓 cap4 seed 0 的結果（`fetch eval`）→ 用 `estimate_budget.py --experiment-id cap4` 看實測時間，並讀 `<run_dir>/vllm_startup_seconds.txt`，用實測值取代 `OVERHEAD_MINUTES`。
2. cap4 seed 1，接著 cap3、cap6、cap8，都用同樣的 40 題；每週配額大約夠跑 2 組。
3. 比較表的格式：每個設定的通過數 ± seed 間差距、用滿時間上限的比例、第一次改檔的分布。

**用 GPU 的順序（使用者同意）**：CPU 跑 gold check → 小模型（12B）做一次端到端冒煙測試，確認流程能跑通 → **31B 跑正式實驗**。小模型的結果不能用來比較設定，時間估算也不能套用。T4 可能不支援 W4A16 量化，所以小模型改用 `--accelerator NvidiaL4X1`（單張 L4）。`eval` kernel 尚未測試，仍然受 Python 3.12 的限制。

### 任務 5：Kaggle notebook — 已寫好，尚未實跑
`notebooks/kaggle_local_eval.ipynb`：安裝格照抄官方 notebook，之後複製專案、對每個 seed 跑 `run_eval.py`、跑 `estimate_budget.py`，最後輸出 `results.csv`。
- 環境：**L4x4、網路關閉**。輸入要掛：比賽資料、wheelhouse dataset、模型 `google/gemma-4`（31B qat，版本 2），以及這個專案上傳成的 **private** dataset（不含 `data/`、`reference/`）。
- vLLM 參數和評分機一致：`tensor_parallel_size=4`、`gpu_memory_utilization=0.90`、`max_model_len=32768`、`tool_call_parser=gemma4`、`reasoning_parser=gemma4`。
- L4x4 消耗 GPU 配額是 T4x2 的兩倍，預設先跑 `SUBSET = 20`。

### 論文賽（11/12 截止）— 草稿已開始（2026-10-19）
- 規則（Overview 頁已讀）：Kaggle Writeup，**最多 3,000 字**，要有標題／副標題、摘要、introduction、方法與實驗、related work 與引用。五項評分各 0–5 分、取平均：Novelty、Quality（能否推廣到比賽以外）、Relevance、Verifiability、Clarity。獎項：最佳論文 $15k、最佳新資源 $10k、最佳新應用 $10k。可以附公開 notebook 或 arXiv 格式的 PDF。
- 主軸：「在牆鐘時間預算下，本地 agent 的瓶頸是生成 token，而不是工具」+ 不靠 Docker 的可靠本地評測（48 → 100 題）+ 防卡死設計。草稿在 `paper/draft.md`，已有數據標 [HAVE]，待實驗的標 [TODO-EXP]，引用全部標 [TODO-CITE]，送出前要逐一查證。
- GPU 排程在草稿 §9：v5 跑 5 題 → v3／v5 各 40 題 × 2 seeds → cap 3／6／8 → 36 次工具。數據凍結日 11/08，11/11 前送出。
- **使用者決定（2026-10-19）：Writeup 可以完整公開、寫出全部細節**（即使會在主賽截止前透露做法）。公開程式碼仍然不可包含 `data/`（規則 2.4.b）。作者／隊名還沒定。
- **2026-10-19 `paper/paper.md` 全文初稿完成**：正文約 2,510 字（不含參考文獻），**實驗結果只剩約 490 字的空間**，§5.2–5.4 的結果要寫得精簡，必要時壓縮 §4、§6。12 篇參考文獻都已上網查證（arXiv 編號、作者、會議都對得上；Gemma 4 Technical Report 是 arXiv:2607.02770）。
- v5 的公開榜 0.10 是論文的重要素材：「省 token」的直覺改動反而讓表現變差，需要本地 v3 對 v5 的配對比較來確認，並用 trace 看機制。

### 任務 6：實驗框架
- `experiments/configs/` 中每個實驗只改**一個變數**（例：**時間上限 3/4/6/8 分鐘（最優先，直接決定能否放寬預算）**、強制改檔門檻 8/12/16、工具次數 20/28/36、思考預算、要不要圖工具）。
- 每個實驗都要記錄每題實際花費的秒數，作為 `estimate_budget.py` 的輸入。
- 每個設定至少跑 2 個 seed，報告平均與差距。
- 產生一張比較表（Markdown），供論文賽使用。

## 8. 工作原則
- 練習集來自公開專案，模型可能看過 → 本地分數會偏高；**看設定之間的相對差異，不看絕對值**。
- 只有本地評測明顯變好的設定才用每天那 1 次送出。送出前一定要跑 `build_submission.py` 和 `estimate_budget.py`。
- 最終可選 2 份送出：一份本地最穩、一份上限較高。不要依公開榜選。
- LoRA 微調為選做，前面任務完成後再評估（掛 LoRA 生成約慢 11%，用 `estimate_budget.py --lora` 重算預算）。

- **2026-11-02 實驗 v8（兩組各 40 題、seed 0、同一批題目，kernel v12／v13）**：`experiments/configs/v8repro`（v6cap8＋Step 4 改成寫 `/tmp/repro.py` 重現 issue、修前修後各跑、再跑對應測試檔）和 `v8graph`（v6cap8＋註冊 3 個圖工具並在 prompt 建議早用）。結果：**v8repro 18/40、v8graph 19/40，v6 為 19/40，都沒有差別**（v8repro：只有 v6 過 3、只有它過 2；v8graph：3／3；McNemar p=1.0）。v8repro 平均 287 秒／23.1 次工具／空 patch 8；v8graph 259 秒／20.4 次／空 patch 7，11 題工具次數用完，首次改檔中位約第 9 次（比 v6 早）。六組設定合計：至少一組通過 23 題、六組都通過 12 題。**結論：再加兩個方向（重現腳本驗證、圖工具）仍無效，本地平台約 18–19/40；停止調 prompt／旋鈕。** trace 分析：`experiments/analysis_v8graph_40.md`。本週 GPU 配額已再用約 14 小時。

- **2026-11-04 使用者恢復每日送出**（「也請你每天都要發送評分」，推翻 10/24 的暫停）。UTC 13:14 已手動送出 v6 第 3 次（`build/v6/submission.zip`，SHA-256 開頭 8e1d2f1c4f5377b8，同一個檔案）。已建立排程任務 `daily-kaggle-submit`（台灣每天 08:10，即 UTC 00:10，每日名額重置後；app 開著才會跑，沒開會在下次啟動補跑）：只送這個 v6 檔，目的是累積同一設定的平均分數；不要改送別的檔，除非使用者另有指示。
- **2026-11-04 論文 §5 已補 v8**：Table 3 加 v8repro（18，3/2，p=1.0）、v8graph（19，3/3，p=1.0），§5.4 加兩句，摘要／貢獻改成六個介入，§5.5 改成六組設定（12 全過、17 全沒過、11 有時過、聯集 23）。備份 `~/.claude/backups/2026-11-04/paper.md`（內容是補之前的版本）。
- **2026-11-05 UTC 00:14 排程送出失敗**：上傳成功但 CreateSubmission 回 400 Bad Request（重試一次相同；檔名正確、hash 正確、登入有效）。當時前一次送出 57985831（11/04 13:14 UTC）仍是 PENDING。推測：**同時只能有 1 個評分中的送出**，或每日名額是滾動 24 小時而非 UTC 00:00 重置（未證實）。下次排程若再遇到，等 57985831 出分後再送。
- **2026-11-05 v3／v5 本地 40 題（kernel v14／v15，各約 3 小時，正常結束）**：**v3 通過 16/40、v5 通過 17/40，沒有差別**（只有 v3 過 1 題 rich_3777、只有 v5 過 2 題 fastapi_14791／9753，p=1.0）；agent 時間 222／223 秒、工具 19.0／19.1 次、空 patch 都是 12。→ **v5 在公開榜的 0.10 很可能是雜訊，不是真的變差**（推翻 10/19 的「很可能真的變差」推測）。v3 對 v6：16 vs 19（只有 v3 過 1、只有 v6 過 4，p=0.375），8 分鐘比 4.5 分鐘多約 3 題但不顯著。論文 §5.3 已改寫、§4.3 一句話已調整（備份 `~/.claude/backups/2026-11-04/paper_before_v3v5.md`）。本週 GPU 配額再用約 14 小時（累計約 27–28 小時，11/7 重置）。
- **2026-11-05 使用者要求「提升推理強度」**：README 有 `thinking_config.thinking_level`（MINIMAL／LOW／MEDIUM／HIGH／NONE，對應 OpenAI `reasoning_effort`），**我們從沒試過**（之前只調過 `thinking_budget`，4096→8192 無效，而且新設定下只有 4/933 回合用滿預算，所以預算不是限制）。README 警告用 vLLM 時建議省略 `thinking_level`，且 litellm 設了 `drop_params=True`，可能被直接丟掉而無效。`experiments/configs/v9high` ＝ v6cap8 ＋ `thinking_level: HIGH`、`thinking_budget` 8192、`max_output_tokens` 12288（`build_submission.py --check-only` 通過，只有預期的警告）。**已推送 5 題診斷（kernel v16，和 v6cap8 的 5 題診斷同一批題目）**，看每回合思考 token 有沒有變多；若有明顯差異，11/7 配額重置後再跑 40 題。
- **2026-11-05 v9high 第一次推送失敗（kernel v16）**：新 config 沒進私有 dataset，notebook 啟動 70 秒就 `FileNotFoundError: experiments/configs/v9high/eval_config.yaml`，沒耗配額。**新增 `experiments/configs/` 下的目錄後，推 kernel 前要先 `python scripts/kaggle_push.py dataset -m "..."` 更新 dataset 並等 `kaggle datasets status` 變 ready**（`run_one.sh` 不會做這步）。已更新後重推：kernel v17，RUNNING。
- **2026-11-06 v9high 5 題診斷結果（kernel v17，COMPLETE）**：**2/5 通過，和 v6cap8 的 5 題診斷完全一樣**（rich_3006、3718 過；fastapi_14266、14306、15280 都用光 28 次工具沒過）。平均每題生成 7,004 token（v6cap8 診斷是 6,741，+4%），程式碼區塊 25%（20%），速度 31.0 tok/s。**`thinking_level: HIGH` 沒有讓思考明顯變長或結果改變**（最大單回合 6.6k token 來自 8192 預算放寬，不是等級）；可能被 litellm 丟掉，也可能模型本來就不吃這個參數。未跑 40 題，不值得花配額。分析：`experiments/analysis_v9high_diag.md`。每日送出：57985831（11/04 v6 第 3 次）公開榜 **0.15**；v6 三次 0.17、0.15、0.15，平均 0.157。
- **2026-11-06 「單次執行內自我驗證」方向評估（用 v8repro 的 trace，不花配額）**：v8repro 其實就是這個方向的實測。40 題中 **26 題寫了重現腳本並至少跑兩次（修前修後），通過 13/26（50%）**；13 題沒寫，通過 5/13（38%）；整體 18/40 與 v6 的 19/40 相同。→ agent 照做了自我驗證，**分數沒有進步**（差異在雜訊內）。「聯集 23 題」的上限需要能判斷哪次嘗試是對的，但評分用的隱藏測試看不到，模型只能靠自己寫的重現腳本，而它對「看似對、實際不對」的 16 類失敗無法分辨。結論：不建議再投入「驗證／重試」方向。

- **2026-11-07 實驗 v10deep（kernel v19，UTC 07:54→12:23，約 4.5 小時，正常結束）**：`experiments/configs/v10deep` ＝ v6cap8 ＋ 12 分鐘上限、40 次工具、thinking_budget 8192、max_output 12288、`thinking_level: HIGH`，且 prompt 全改成「改檔前深思」（契約→根因一句話→至少兩個候選修法並檢查會弄壞什麼→改完 git diff 對照；寫 /tmp 重現腳本、跑整個測試檔）。同一批 40 題、seed 0。**通過 21/40（v6 為 19）**：只有 v10deep 過 2 題（fastapi_14791、rich_4075）、**v6 過而它沒過 0 題**，exact McNemar p=0.5，不顯著，但是八組以來最高、也是第一組沒有任何退步。生成量每題 11.0k token（v6 8.0k，+37%），agent 平均 368 秒（v6 270）、工具 30.3 次（20.9）、空 patch 3（7），9 題工具次數用完、2 題時間用完。分析：`experiments/analysis_v10deep_40.md`。不可直接送出（最壞情況 25 小時）。⚠️ 這次不小心推送了兩次（kernel v18、v19，第一次的背景腳本 log 被覆蓋），v18 是否也跑了、多耗多少配額未確認。

- **2026-11-08 v10sub（深思 prompt＋8 分／28 次，可送出版；kernel v21，UTC 12:45→16:24）：通過 18/40**，和 v6（19）無差別（只有 v6 過 4 題、只有 v10sub 過 3 題，p=1.0）；v10deep（21）對 v10sub 也 p=0.45。agent 平均 292 秒、工具 23.1 次、空 patch 12、14 題工具次數用完、7 題用滿 8 分鐘；實測估 120 題約 10.0 小時（在 12 小時內）。→ **v10deep 的 21 題很可能主要來自 12 分／40 次的寬鬆上限＋雜訊**，深思 prompt 本身在 8 分／28 次下沒有增益。v10sub 的 zip：`build/v10sub/submission.zip`（sha256 開頭 85ca1077a16d2a36）。使用者要求「不管怎樣都送出」：已改排程任務，**明天 UTC 00:10 送 v10sub**，之後回到 v6。⚠️ v10deep seed 1 第一次推送（kernel v20）沒有產出（被緊接著推的 v21 蓋掉，status 輪詢也讀到舊的 COMPLETE），已重推。

- **2026-11-08 v10deep seed 1（kernel v23，UTC 16:40→21:35）：通過 18/40**（seed 0 為 21，v6 為 19）→ **v10deep 兩個 seed 平均 19.5，和 v6 沒差別，21 是運氣**。seed 0 對 1 翻 5 題（只有 s0 過 4、只有 s1 過 1）。agent 平均 402 秒、工具 31.0 次、空 patch 12。深思 prompt／12 分／40 次／HIGH 全無效。論文 Table 3 已加 v10sub、v10deep 兩列和一句話。⚠️ `scripts/run_one.sh` 的 `run()` 之前吃不到第 3、4 個參數（總期限、seed 永遠是預設），已修正（v10deep、v10sub 的期限因此是 5.5 而非 7，不影響結果）；status 輪詢也可能讀到舊版的 COMPLETE。
- **2026-11-08 每日送出紀錄**：v6 重送 58039383（11/06）公開榜 **0.18**、58084771（11/07）**0.18**；v6 五次 0.17、0.15、0.15、0.18、0.18，平均 0.166。UTC 00:14 已送出 v10sub（`build/v10sub/submission.zip`，sha256 85ca1077a16d2a36），之後排程回到 v6。
- **2026-11-08 論文 §5.5 跨組統計改成八組**（v6、v6c40、v6t8k、v6b、v8repro、v8graph、v10sub、v10deep seed 0）：全過 11、全沒過 17、有時過 12、聯集 23（原六組：12／17／11／23）。

- **2026-11-09 論文依評估修改**（備份 `~/.claude/backups/2026-11-09/paper.md`）：摘要與貢獻改成「no detectable effect」；加九次執行彙整（18.2 ± 1.6，範圍 15–21）；§4.3 的雜訊證據改用自己的資料（v6 重送 5 次 0.17/0.15/0.15/0.18/0.18、公開 notebook 0.24→0.13）；「標題型 issue」定義為去連結後 < 25 字（15 題，v6 過 4、其餘 25 題過 15，已用 tasks.jsonl 重現）；刪 §5.3 突兀句、壓縮 §4.1/§6/§7/§8。字數含參考文獻 2,986（≤3,000）。**仍待：Code 連結（需使用者同意才上傳 `build/public_code/`，上傳前要更新其中的 paper.md 與 results.csv）**；摘要寫「All code is public」，連結補上前不可送出。
- **2026-11-09 Code dataset 已上傳為私有**：johnsnowmanyoyoyo/tokens-not-tools-code（121 KB）。論文 Code 段已填連結；**送出論文前要把 dataset 改成公開**（使用者自己在 Kaggle 網頁改）。v10sub 送出（58108928）狀態 COMPLETE 但沒有分數（疑似評分失敗，最壞情況 17 小時可能超時；v6 同設定曾有分）。11/09 的 v6 每日送出 58145163 為 PENDING。
- **2026-11-10 每日送出**：v6 重送 58145163（11/09）公開榜 **0.15**；v6 六次 0.17、0.15、0.15、0.18、0.18、0.15，平均 0.163。UTC 00:13 已送出 v6 58179319（PENDING）。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
- **2026-11-12 每日送出**：v6 重送 58179319（11/10）公開榜 **0.15**；v6 七次 0.17、0.15、0.15、0.18、0.18、0.15、0.15，平均 0.161。11/11 沒有送出（排程沒跑，推測 app 未開）。UTC 00:14 已送出 v6 58254614（PENDING）。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
- **2026-11-13 每日送出**：v6 重送 58254614（11/12）公開榜 **0.17**；v6 八次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17，平均 0.163。UTC 00:14 已送出 v6 58289151（PENDING）。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
- **2026-11-12 論文 Code 段的私有提醒已刪**（使用者已把 dataset 改公開）；字數含參考文獻約 2,980。待使用者在論文賽頁面貼上 Writeup 送出（截止 UTC 11/12 23:59）。
- **2026-11-12 論文已在論文賽送出（Submitted）**。Writeup URL：https://www.kaggle.com/competitions/gemma-4-developer-agent-paper/writeups/tokens-not-tools-anatomy-of-a-wall-clock-bound-s （截止前僅作者可見，Viewable at Hackathon close）。平台標題欄上限 80 字，原標題在「Agent on a」被截斷，建議改成短標題並重新 Submit（截止台灣 11/13 07:59）。封面圖 `paper/cover_1280x720.png`（產生器 `paper/make_cover2.py`）。資料集已公開。
- **2026-11-14 每日送出**：v6 重送 58289151（11/13）公開榜 **0.18**；v6 九次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18，平均 0.164。UTC 01:40 已送出 v6（PENDING，ref 待下次查）。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
- **2026-11-15 每日送出**：v6 重送 58327780（11/14）公開榜 **0.15**；v6 十次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18、0.15，平均 0.163。UTC 04:07 已送出 v6 58368242（PENDING）。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。

- **2026-11-17 每日送出**：v6 重送 58368242（11/15）公開榜 **0.18**；v6 十一次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18、0.15、0.18，平均 0.165。11/16 沒有送出（排程沒跑，推測 app 未開）。UTC 00:15 已送出 v6 58449324（PENDING）。results.csv 有新資料（v11m12、v6 seed 1），已更新 public_code 並推新版 dataset。
- **2026-11-15 實驗 v11m12（12B 模型，其他同 v6cap8；kernel v25，UTC 04:08→08:07，約 4 小時，正常結束；`experiments/configs/v11m12`）：通過 9/40，v6（31B）為 19/40，顯著較差**（只有 31B 過 11 題、只有 12B 過 1 題 fastapi_9753，exact McNemar p=0.006）。12B 並沒有比較快完成：agent 平均 333 秒（31B 270）、14 題用滿 8 分鐘（4）、空 patch 15（7）、首次改檔平均第 15.8 次（12.0，且 14 題完全沒改）。vLLM 啟動 255 秒（31B 約 360）。→ **12B 不是槓桿，不要再投入**（官方是否允許 12B 的 ❓ 也不用查了）。⚠️ 這次不小心推了兩次（kernel v24、v25；兩個背景鏈互相搶 `eval_v11m12_40` 目錄，cp 噴錯但 results.csv 已正確合併 40 筆）；`scripts/run_one.sh` 新增環境變數 `MODEL`（預設 31b）。啟動背景腳本只能用 `run_in_background` 一次，不要再包 `nohup … &`。
- **2026-11-15 v6 seed 1（kernel v26，UTC 08:12→11:3x，約 3.3 小時，正常結束）：通過 17/40**（seed 0 為 19）→ **v6 兩個 seed 平均 18.0**（只有 s0 過 3 題、只有 s1 過 1 題）。和其他設定（九次執行平均 18.2 ± 1.6）無差別，確認本地基準約 18/40。已合併進 results.csv（experiment_id v6cap8、seed 1）。
- **2026-11-17 自動迭代迴圈第 1 輪 v12batch（v6cap8＋Step 2 改成「多個搜尋合併成一次指令、sed 一次讀多段、找最近的同類寫法」；kernel v27，UTC 04:27→08:03）：通過 17/40，v6 為 19**（只有 v6 過 4 題、只有 v12batch 過 2 題，p=0.69）。agent 279 秒（270）、工具 21.6 次（20.9）、首次改檔中位 11.9（12.0）、空 patch 10（7）。→ **未達保留門檻（+4），放棄**；批次探索沒有減少用光工具次數的情況。第 2 輪尚未決定。
- **2026-11-18 自動迭代第 2 輪 v12sib（v6cap8＋第一次改檔後用 git grep 找同名／同類的其他位置套用同樣修改；kernel v28）：通過 16/40，v6 為 19**（只有 v6 過 4 題、只有 v12sib 過 1 題，p=0.375）。agent 265 秒、工具 21.2 次、首次改檔 12.0、空 patch 7，都和 v6 相同。→ **放棄**。兩輪（v12batch 17、v12sib 16）都沒達 +4 門檻，連同先前十組設定，本地仍約 18/40。本週 GPU 配額剩約 1 小時，第 3 輪等 11/22 重置。
- **2026-11-18 每日送出**：v6 重送 58449324（11/17）公開榜 **0.15**；v6 十二次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18、0.15、0.18、0.15，平均 0.163。UTC 00:14 已送出 v6 58486834（PENDING）。results.csv 有新資料（v12batch、v12sib），已更新 public_code 並推新版 dataset。
- **2026-11-19 每日送出**：v6 重送 58486834（11/18）公開榜 **0.13**；v6 十三次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18、0.15、0.18、0.15、0.13，平均 0.161。UTC 00:14 已送出 v6 58531490（PENDING）。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
- **2026-11-20 每日送出**：v6 重送 58531490（11/19）公開榜 **0.20**（v6 最高）；v6 十四次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18、0.15、0.18、0.15、0.13、0.20，平均 0.164。UTC 00:14 送出回 400 Bad Request（當時 58531490 仍 PENDING）；UTC 00:25 背景重試時 58531490 已出分，送出成功 58586235（PENDING）→ **證實：前一次還在評分時 CreateSubmission 會回 400，等它出分就能送**。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
- **2026-11-21 每日送出**：v6 重送 58586235（11/20）公開榜 **0.17**；v6 十五次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18、0.15、0.18、0.15、0.13、0.20、0.17，平均 0.164。UTC 01:45 已送出 v6 58645000（PENDING）。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
- **2026-11-22 自動迭代第 3 輪 v12temp（v6cap8＋temperature 0.2→1.0、top_k 64，即 Gemma 建議的取樣；kernel v29，UTC 01:24→04:57，約 3.5 小時，正常結束）：通過 17/40，v6 為 19**（只有 v6 過 5 題 fastapi_14349／14430／14616／5624、rich_2943；只有 v12temp 過 3 題 fastapi_14791／9425／9753；exact McNemar p=0.73）。agent 平均 278 秒（v6 270）、工具 20.3 次（20.9）、首次改檔平均 13.5／中位 11（12.0／11.5）、沒改檔 1（2）、空 patch 4（7）、5 題用滿 8 分鐘（4）；31.3 tok/s、每題 8.5k token、程式碼區塊 29%；結束原因 submit 30、工具用完 6、時間 4（`experiments/analysis_v12temp_40.md`）。→ **未達 +4 門檻，放棄**。三輪（v12batch 17、v12sib 16、v12temp 17）都無效，本地仍約 18/40。本週 GPU 配額已用約 7 小時。
- **2026-11-22 每日送出未成功**：UTC 01:24 送出回 400 Bad Request，因為 58645000（11/21 01:45）仍是 PENDING；背景每 10 分鐘重試到 UTC 05:39（4 小時）仍 PENDING，放棄。這次評分已超過 28 小時（平常 14–17 小時），比平常久很多。dataset 不需更新（paper.md／results.csv 與 public_code 相同）。
- **2026-11-23 每日送出**：v6 重送 58645000（11/21）公開榜 **0.17**（評分超過 28 小時才出分）；v6 十六次 0.17、0.15、0.15、0.18、0.18、0.15、0.15、0.17、0.18、0.15、0.18、0.15、0.13、0.20、0.17、0.17，平均 0.164。11/22 沒送成（前一次仍 PENDING）。UTC 08:37 已送出 v6 58769231（PENDING）。results.csv 有新資料（v12temp），已更新 public_code 並推新版 dataset。
- **2026-11-25 每日送出補送**：11/24 沒有送出（排程沒跑）、11/25 排程也沒送，使用者問後 UTC 13:00 手動送出 v6（hash 正確，前一次 58769231 已出分 0.15）。11/23 那次 58769231 公開榜 **0.15**；v6 十七次平均約 0.163。**排程任務在 11/22–11/25 連續漏送，原因未查（app 雖開著）；下次要檢查 `list_task_runs`。**
- **2026-11-26 自動迭代第 4 輪 v13pin（v6cap8＋system prompt 結尾釘住 `{problem_description}`／`{hints?}`，防 context 壓縮丟掉題目；kernel v30，UTC 13:22→17:01，正常結束）：通過 16/40，v6 為 19**（只有 v6 過 4 題 fastapi_14430／14616、rich_2943／3777；只有 v13pin 過 1 題 fastapi_9425；exact McNemar p=0.375）。agent 289 秒（270）、工具 20.9 次（20.9）、空 patch 6（7）。→ **未達 +4 門檻，放棄**。四輪（v12batch 17、v12sib 16、v12temp 17、v13pin 16）全無效，本地仍約 18/40。
- **2026-11-26 查出 11/24–25 排程漏送的原因**：`list_task_runs` 顯示兩次都是 failed，錯誤是「You've hit your weekly limit」（Claude 帳號自己的用量上限，11/25 台灣 13:00 重置），不是 app 沒開。Claude 用量用完時排程任務一定跑不起來；補救方式是手動送出（11/25 UTC 13:00 已補送 58888535，PENDING）。
- **2026-11-26 排程送出未成功**：UTC 時刻送出回 400 Bad Request，因為前一次 58888535（11/25 13:00 UTC）仍是 PENDING（等它出分才能再送，見 11/20 的規律）。dataset 檢查：`paper.md`、`experiments/results.csv` 與 `build/public_code/` 完全相同，未更新。下次排程（或下次有人手動檢查）應先看 58888535 是否已出分，出分後再補送一次。
- **2026-11-26 public_code dataset 已推新版**（含 v12batch／v12sib／v12temp／v13pin 結果的 results.csv）。從 build/public_code 目錄內執行 `kaggle datasets version -p . -m ... --dir-mode zip`（用 `-p build/public_code` 會因路徑出錯）。
- **2026-11-27 每日送出**：v6 重送 58888535（11/25 補送）公開榜 **0.13**；11/26 的 58769231 為 0.15。UTC 00:14 已送出 v6 58972415（PENDING）。public_code 與專案相同，dataset 未更新。
- **2026-11-28 每日送出未成功**：UTC 00:14 送出回 400 Bad Request，因為 58972415（11/27 00:14 UTC）仍是 PENDING；背景每 10 分鐘重試到 UTC 05:17（5 小時、30 次）仍 PENDING，放棄。58972415 已 PENDING 約 29 小時（比平常 14–17 小時、甚至 11/22 的 28 小時都久，評分佇列疑似卡住或塞車）。今天沒有送出成功；下次排程（11/29 UTC 00:10）前 58972415 應已出分，屆時再補。dataset 不需更新（paper.md 的實際位置是 `build/public_code/paper.md`，與專案相同；排程檔 cmp 的 `paper/paper.md` 路徑會誤報 DIFFERS，值得修正）。
- **2026-11-28 最終送出已在網頁勾選（使用者截圖確認）**：v3（57287899，0.17）＋v6（58531490，0.20）。計畫見 FINAL_SUBMISSION_PLAN.md。截止台灣 12/3 07:59 前可改；12/2 前再確認一次只選了這兩份。
- **2026-12-02 每日送出**：v6 重送 58972415（11/27）公開榜 **0.18**。11/28 另有一筆 v10sub 單次測試 59043538（COMPLETE 但沒有分數，和 11/08 那次一樣，疑似超時評分失敗）；11/29–12/1 沒有每日送出紀錄。UTC 05:22 已送出 v6 59238469（PENDING）。最終選擇（v3＋v6）不受影響。public_code 的 paper.md／results.csv 與專案相同，dataset 未更新。
