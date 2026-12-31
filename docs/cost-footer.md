# 用量 footer

tmux footer 與 cockpit 顯示各 agent 的用量。設定在 `~/.config/paulshaclaw/paulshaclaw.yaml` 的 `cost` 區段，規格見 [Stage 8](../openspec/specs/stage8-cost-footer/spec.md)。

## 選擇要顯示的 agent 與帳號

- `install` / `upgrade --apply` 在有 TTY 且未帶 `--footer` 時，會以 SelectionList TUI 勾選要顯示的 footer providers/accounts。
- headless / CI / 未帶 `--apply` 不會跳互動式 UI；JSON report 仍會帶 `detected_agents` 與 `footer_selection`。
- 明確指定時可用 `--footer codex,claude,copilot:haman:arc,agy`、`--footer copilot`（啟用目前已設定的全部 copilot accounts）或 `--footer none`。agy 比照 copilot 支援 `--footer agy:<label>[:<label>...]`（多帳號子集）與裸 `agy`（啟用目前已設定的全部 agy accounts）；與 copilot 不同的是，agy 遇到**尚未在 yaml 宣告**的 label 會直接新建一筆 `{id, label, enabled: true}` 條目而非報錯 —— accounts[] 一律只來自這裡的顯式宣告或 TUI／`--footer` 操作，不會主動枚舉或讀取 `~/.gemini/google_accounts.json` 等任何帳號檔。install TUI 有 `accounts[]` 時會在 `agy` 父列下展開各帳號子列可個別勾選，但 TUI 本身只能 toggle 既有條目、不會新建。label 含 `:` 或 `,` 無法經 `--footer` 正確表達（會被切成多個 label，可能新建非預期的垃圾條目）：這類 label 只能用 yaml 直接宣告 `accounts[]`，勿經 `--footer`。
- 寫回只更新 `cost.providers.*.enabled` 與 account 的 `enabled`，其餘 `label` / `monthly_allowance` / `org` 保留；若 `~/.config/paulshaclaw/paulshaclaw.yaml` 尚不存在，會以 bundled sample 建立。agy 例外：`--footer agy:<label>` 遇到未宣告的 label 會新建 `accounts` 條目（`accounts` 鍵原本不存在時也會一併新建），不是純粹的「只更新 enabled」。
- 設定寫回會由 PyYAML 重寫整份 `paulshaclaw.yaml`：key 順序會盡量保留，但 YAML 註解與原始排版不保證保留；原檔會先備份成 `paulshaclaw.yaml.bak-<UTC 時戳>`，同秒重跑也不覆寫既有備份。
- JSON report 的 `footer_selection.enabled.agy`：未宣告 `accounts[]` 時維持既有的 bool；一旦 `accounts[]` 非空，改成 `{<account_id>: bool}`（與 `enabled.copilot` 同形狀）。 例外：宿主沒有 PyYAML（無法讀 yaml、拿不到 account_id）的降級路徑只能以 `--footer` 給的 label 當 key（裸 `agy` 仍回 bool）。

## Copilot 用量呈現

- footer 只顯示設定中第一個 enabled 帳號的已用用量，例如 `cpt 87%`；cockpit 顯示 `cpt: 87%`。不顯示帳號名、不展開帳號明細。
- cockpit 的完整用量列會依視窗寬度自動換行；縮窄視窗時仍保留 cdx／cc／cpt／agy 的全部用量與重置時間，不截斷尾端。
- 次帳號的 unknown、stale 或高用量不會取代主帳號。主帳號缺資料顯示 `--`，不借用其他帳號數值；主帳號 stale 仍保留 `cpt~` 標記。
- 其餘啟用帳號仍收集並保留於 snapshot JSON；逐帳號 cache 與停用／排序設定沿用。完整行為見 [Stage 8 規格](../openspec/specs/stage8-cost-footer/spec.md)。

## agy 用量來源

- `cost.providers.agy` 啟用後優先讀 agy 的 print-mode 唯讀 slash command（`agy -p "/usage" --output-format json`）：不起 agent turn、零 token、不讀任何 credential 檔（`~/.gemini/google_accounts.json`、`oauth_creds.json`、`antigravity-oauth-token` 一律不碰，`accounts[]` 的多帳號設定同樣不改變這條零讀取守衛）。`/usage` 本身不含帳號識別，故多帳號模式下的用量一律附掛到**第一個 enabled 帳號**（`active_account`）；若 `accounts[]` 非空但全部 disabled，agy 視為未生效（不 collect、不出現在 footer），即使頂層 `enabled: true`。
- 單次呼叫耗時約 2.5～4s，故以 `refresh_seconds`（預設 300s）節流：sidecar `~/.agents/state/cost/agy_usage.json`（owner-only，只存 `attempted_at`／`fetched_at`／`note`／`windows`，不存 CLI 原始輸出；`windows` 只存 CLI 的原始解析值，絕不在寫入前 roll-forward）。一輪只有兩種結果：兩個視窗都解析成功時整塊替換 `windows`／`fetched_at`＝now／`note`＝null；其他任何情況（`timeout`／`nonzero`／`invalid-json`／`status-not-success`／`group-missing`／`window-unparsed`／`cli-missing`，PATH 上找不到 `agy` 也算一次失敗嘗試）都只更新 `attempted_at`／`note`，`windows`／`fetched_at` 原樣不動——不再 merge、不再有 per-window `fetched_at`。`attempted_at` 只決定要不要節流；`fresh`／`stale` 只看 `fetched_at` 是否落在 `refresh_seconds` 內。過期視窗只在 `fresh` 時才於**呈現層**（不影響 sidecar 內容）roll-forward；`stale` 狀態下不會被歸零，其 `reset_at` 若已過期，footer 顯示 `(exp)` 而非過去的時鐘時間或假造的 `0%`。新增 `stale_max_age_seconds`（預設 3600）：`fetched_at` 比它更舊時該輪不輸出視窗（sidecar 檔仍保留），落到既有 `local_fallback`（讀本地 state.json）或 `unknown`，`note` 保留最後失敗原因。讀到升級前的舊格式 sidecar（第三輪的 per-window `fetched_at`，或更早、只有單一頂層 `fetched_at` 的版本）不會炸：取可得的最舊 `fetched_at`（或視為無 `fetched_at`），下一次實際寫入即升級為現行格式。
- `group`（預設 `gemini`，可設 `3p`）依 bucket id 前綴（`gemini-*` / `3p-*`）選取 five_hour／weekly 兩個視窗；`cli_path` 未指定時在 PATH 上找 `agy`。
- footer／cockpit 呈現：有視窗資料時 agy 比照 `cdx`／`cc` 顯示 `agy 5h:N%(reset) wk:N%(reset)`；沒有時維持原本 `agy N%` / `agy ?` 呈現。宣告 `accounts[]` 後，segment 名稱從 `agy` 換成 `agy/<active 帳號 label>`（例如 `agy/work 5h:..(..) wk:..`、`agy/work ?`）；沒有 `accounts[]` 時逐字元不變，仍是 `agy`。這只是顯示別名——`/usage` 本身不含帳號識別，實際讀到的用量仍只反映目前登入 agy 的那個帳號，並非真的分帳號查詢。頂層 `label` 與 `accounts[]` 的優先序：宣告 `accounts[]` 後 footer 顯示名一律取第一個 enabled 帳號的 label，頂層 `label` 只在無 `accounts[]` 時生效。

## 用量來源、已用百分比與新舊規則（#408）

- 所有來源（`cdx`、`cc`、`agy`）的 footer／cockpit 數字一律是**已用**百分比。
- 每個視窗都記錄觀測時間（`observed_at`）。超過 **30 分鐘** 的讀數標為舊值並附上「多久以前」（例如 `47m前`）；超過 **6 小時** 顯示 `--`。`carry_forward`（Thala 或某來源暫時拿不到資料時沿用上一輪）同樣不超過 6 小時。
- 視窗的重置時間已過、而之後沒有新觀測時，顯示 `已重置待更新`，**不推定為 0%**。
- `cdx`（本機）：讀取 `~/.codex/sessions` 最近幾個 session 檔的**尾端**（不受檔案大小影響，稀疏或數 GB 的檔案同樣只讀尾端一小段），在 `token_count` 紀錄中以**紀錄自身的時間戳**取最新一筆；檔案修改時間不代表觀測時間。只有週額度的讀數也成立（依 `window_minutes` 分類，不靠欄位位置）。只採方案本身的額度（`limit_id` 為 `codex` 或未提供），沒有額度視窗的紀錄略過。本機沒有讀數時才走網路備援，依 `limit_window_seconds` 以相同規則分類。
- `cc`：Claude Code statusLine 寫入的 sidecar（每個視窗帶 `observed_at`；舊版 sidecar 以檔案時間為觀測時間）。sidecar 不存在時，`python -m paulshaclaw.cost --once` 會在 stderr 與 JSON 的 `cc.note` 說明原因與設定方式（把 `python -m paulshaclaw.cost.statusline_sidecar` 接到 Claude Code 的 statusLine）。
- Thala 週額度：`runtime_status.subscription_quotas` 的 `weekly_remaining_pct` 換算為已用（`100 - weekly_remaining_pct`），以 `weekly_observed_unix` 與本機來源比較後採較新者。同一訂閱有多個模型時取最新的觀測，時間相同取已用較高者。`agy` 只在 `group: gemini` 時採用。只走既有唯讀 consumer socket，有 `timeout_seconds`（預設 1 秒）的總期限；Thala 不可用、逾時或欄位缺漏、為 null 時略過，不影響其他來源。設定見 `cost.providers.thala`。
- **已移除**：以 `tokens // 10000` 把本機 token 數換算成百分比的估算。`local_fallback` 與 `max_age_seconds` 保留給舊設定檔，已不生效。
