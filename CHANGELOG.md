# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to Semantic Versioning.

## [Unreleased]

## [0.6.1] - 2026-12-31

需要的 Thala 版本不變：v0.0.2 以上。沒有 Thala 也能使用，JOBS 會顯示未設定。

### Changed
- 封存最後 6 個停滯的 OpenSpec 提案。已上線但沒有規格的行為補進現行規格：安裝回歸測試、部署範本封裝、launcher 啟動形式、Telegram listener 的例外隔離與重啟。
- 結清 5 個停滯的 OpenSpec 提案：移除 2 個與已封存版本重複的 `-v2` 提案，封存 3 個已完成或已移走的提案；`stage7` 補上常駐 unit 重啟設定與部署驗證兩條需求。
- OpenSpec 更正 agy 估算值的標示方式（`agy ~120`，不是 `agy?`）；`docs/research/` 的 7 份早期研究與驗收紀錄加上歷史說明，並指向架構總覽。
- 版號規則調整：`0.x.y` 階段的小功能也只跳最後一碼，`MINOR` 只用於不相容變更或一組大功能完成。

### Fixed
- Mem 的用量與百分比改依 `MemAvailable` 計算，系統快取不再算成已使用，與 Telegram 記憶體告警的標準一致。

## [0.6.0] - 2026-12-31

需要的 Thala 版本：v0.0.2 以上（monitor 協定 3、唯讀 consumer socket，以及 `tables` 與 `table_rows` 查詢），已用 v0.0.5 實測；v0.0.1 連不上。沒有 Thala 也能使用，JOBS 會顯示未設定。

### Added
- JOBS 面板的未結案 claim 改依 repo 分群（標題列 project 名稱與未結案數），同 repo 內同一 issue 有兩張以上未結案才另成 issue 群；最近結案群展開後同樣分群。單張優先顯示 issue 編號再列分支，不重複群組標題。只有一個 repo 時省略 repo 層，窄面板仍優先保留推導時間。
- 新增 Thala 的 integration gate，從候選 worktree 檢查 Python 匯入與兩個測試目錄。逐項列出 runner 無法採信的子程序測試，並在收集數不足或排除清單過期時阻止通過。

### Changed
- 新增 JOBS 回歸測試，確認不同 repo 使用同名分支時，各列只顯示自己的 claim、工作與受阻原因。
- README 從 473 行縮為約 120 行，只留定位、架構圖、成績、安裝與常用指令；安裝、使用、用量 footer、部署移到 `docs/install.md`、`docs/usage.md`、`docs/cost-footer.md`、`docs/deploy-runbook.md`。
- README 加入記憶平面 `paulsha-hippo` 的離線重排成績與限制。
- 架構總覽與依賴圖對齊 Thala M6：Stage 2、3 已移到 hippo，Stage 4、9 已退役；所需的 Thala 版本更正為 v0.0.2 以上。
- OpenSpec 退役 `manager-control-plane`，JOBS、部署範本與用量規格改為描述現行行為。

### Removed
- 退役 19 份程式已不在本 repo 的 OpenSpec 規格（記憶規格改以 `paulsha-hippo` 為準，coordinator／deck／persona 規格隨 `paulsha-cortex` 退役），封存 4 個只針對它們的提案，並整理其餘規格，讓 `openspec validate --all --strict` 通過。

### Fixed
- Telegram 對接 Codex 時保留多行輸入，略過年度回顧選單，以新提交紀錄確認收件，並指定 bro 回覆來源使用者。
- cockpit 與 footer 的 harness 用量改用觀測時間判斷新舊：Codex 本機來源只讀 session 檔尾端，並以 token_count 紀錄的時間戳取最新一筆（不再以檔案修改時間代表）；Claude sidecar 每個視窗帶 `observed_at`。超過 30 分鐘標為舊值並顯示多久以前，超過 6 小時顯示 `--`，carry_forward 同樣受 6 小時限制。
- 重置時間已過且之後沒有新觀測時顯示「已重置待更新」，不再推定為 0%；Codex 網路備援依視窗長度分類，只有週額度也能成立。
- 新增 Thala `runtime_status.subscription_quotas` 作為 Claude、Codex、agy 週額度的另一來源（已用 = 100 − `weekly_remaining_pct`），與本機來源比較觀測時間後採較新者；Thala 不可用或欄位缺漏時不影響其他來源。
- 移除以 `tokens // 10000` 換算百分比的估算；`python -m paulshaclaw.cost` 在 Claude sidecar 不存在時說明原因與設定方式。
- WORK 清單單擊不再被當成雙擊而直接換 pane：點擊只移動游標，0.4 秒內雙擊同一列才切換；點到已移除的列不再冒泡。首列（active pane）移除 ACTIVE 字樣、改以綠色 ● 標示並與其他列對齊，底部 panes 數量包含首列。
- 切換 pane 後 Telegram 訊息不再送到別的 agent：`/agent attach` 對象持久化（記 pane ID 與 pane PID）並於重啟後沿用；attach 失效（pane 消失、退回 shell、pane ID 被重用）時不送、不排隊並請使用者重選，不改送其他 agent。
- agent 清單統一：符合啟動指令的 pane 與 cockpit 前景 agent 辨識認得出來的 pane（Claude、Codex 等）取聯集、依 pane 去重，排除 cockpit 自己的 pane。自動選取、`/agent stop`、`/agent status`、`/status` 清單與送字前檢查共用這一份清單。沒有 attach 且清單有兩個以上時一律不自動選，回覆候選清單與 `/agent attach %N`，訊息不送出也不排隊；只有一個時自動使用。
- `/agent start`、`startf` 成功後，該 pane 視為已 attach 並保存；指定的 pane 已在跑 agent 時（回報 `already_running`）同樣 attach 並保存。之後其他 agent 存在時一般訊息仍送往該 pane，重啟後相同。`/agent start` 不帶 pane 時，清單有多個 agent 不替使用者選。
- 啟動寬限：剛送出啟動指令時 agent 可能尚未出現（pane 仍是 shell）。此時 attach 不因「沒有 agent」被標記失效，有 60 秒寬限；寬限內一般訊息與 `/agent stop` 暫不動作（不送字、不送 `exit`），agent 就緒後照常送往該 pane。寬限期過仍沒有 agent 才標示失效、需重選。
- 佇列每筆訊息記錄入列時的 pane PID。一般送出、Codex 投遞、閒置補送與 agent 的 Stop hook 在實際送字前比對目前 PID，不符（pane ID 被重用）或沒有紀錄（舊格式）的訊息一律不送。Stop hook 遇到這類訊息只停下、不移除；移除由 daemon 與 listener 共用同一個函式執行，listener 每輪告知一次移除筆數，告知不含訊息內容。
- 一般訊息（attach、reply-to、自動偵測）送出前都確認目標仍是同一個 pane 且有 agent 在跑；送出時被擋下的訊息會撤回剛入列的那一筆，不留在佇列。attach 的 Codex 佇列清理同樣先確認 pane PID。agent 結束後 pane 改跑 vim、less 等非 shell 程式時也視為沒有 agent，不送字。reply-to 對應表記錄 pane PID 並遵守 TTL，舊格式仍可讀。
- `/agent stop` 有 attach 時只停該 pane；沒有 attach 且多個 agent 時不動作。`/status` 的 agent 清單顯示名稱、目錄名稱、pane ID 與位置並標示 attach 對象。
- `/agent stop` 送出 `exit` 後最多等 3 秒確認結束，agent 正在收尾時不再立刻回報仍在執行。
- 由 node 等啟動器執行的 Codex 與候選清單採用同一套辨識，訊息同樣走 Codex 專用投遞。關閉的 pane 留下的佇列由 listener 清理並告知筆數，tmux 無法查詢時保留。`/agent status` 不再以 pane 的根行程 PID 代替 agent 的 PID。
- 沒有終端機的服務執行 `ps` 時，指令會被截成 80 個字而認不出路徑較長的 agent。改為讀取完整指令。
- start lock 所在目錄不存在或無權限時（例如 WSL 開機未完成、`/run/user/<uid>` 尚未建立），`paulshaclaw`／`psc` 與 `scripts/start.sh` 不再誤報「start lock 被持有但 metadata 無法解讀」，改為說明真正原因；仍 fail-closed，且不會先停掉既有的操作面 units。`paulshaclaw status` 此時的 `held` 為 `null` 並附 `error`。

## [0.5.0] - 2026-12-24

需要的 Thala 版本：
- 與先前相同，Thala 要支援 monitor 協定 3 與唯讀 consumer socket（README §E）；已發布的 Thala v0.0.1 是協定 2，連不上。
- 看所有資料表與完整的 job 清單，另外需要唯讀查詢 `tables` 與 `table_rows`。支援協定 3 但沒有這兩個查詢的 Thala，「資料表」會顯示「此版 Thala 不支援資料表查詢，或查詢失敗」，claim 底下只列得出回覆提到的 job，其他功能照常。

### Added
- cockpit 的 Thala 瀏覽器（`m`）可以看到 Thala 資料庫的所有資料表：
  - 新的「資料表」一節列出每張表與筆數；展開看最新的列，「載入更舊」往前翻，展開一列看所有欄位。NULL 與「未提供」（有值但 Thala 沒有傳回，例如過大或不公開的欄位）分開標示。
  - 展開 claim 會列出它的每次 job attempt（原本只有回覆提到的）；claim 與每次 attempt 底下的「資料表」列出屬於它的資料列，包括授權、證據、決定、Git 操作與預算帳（規格列在 claim 底下）。要查哪些表由 Thala 回覆的欄名決定，Thala 新增的表不必改程式就看得到。

### Fixed
- 讀取 job 執行內容失敗時（例如輸出超過單行上限、逾時或查詢中途斷線），仍可從它底下的「資料表」看到紀錄；Thala 完全連不上時看不到。

## [0.4.0] - 2026-12-23

### Added
- cockpit 按 `m` 開全畫面的 Thala 瀏覽器，取代原本的狀態摘要卡：一棵樹、展開才查詢，enter 看唯讀全文、`r` 重查該節點、esc 返回；未知欄位照樣列出。
  - 執行環境與診斷：monitor 不計算的欄位標示「未計算」，monitor 不做的資料完整性檢查另外列出；Core 超過 3 分鐘沒有 tick 時加上警告。
  - 待回答、未結案與已結案的 claim（已結案為全部，每頁 100 件，可往前翻）；展開 claim 看所有欄位與它提到的 job，再展開 job 看輸入、結果、用量與選模紀錄。
  - JOBS 的游標停在 claim 上時，`m` 直接開到該 claim。
- `PSC_THALA_CONSUMER_SOCKET` 與 `THALA_HOST_ROOT` 都沒設時，若同 UID 直接部署的標準位置 `$XDG_RUNTIME_DIR/thala-default/consumer/monitor.sock` 在啟動當下存在、是 socket（不接受 symlink）且屬於目前帳號，就直接使用；否則維持「未設定」。

### Changed
- JOBS 的結案群改標示「最近結案 N 件（全部：m）」，依結案時間由新到舊排列；`/manager status` 的件數用同一個名稱。

### Fixed
- 按 `j` 收合 JOBS 後不再殘留一列。
- WORK 清單重建中途失敗時，之後的刷新會重試，不再停在舊清單。

尚未提供：claim 的完整 job 歷程，以及規格、證據、Git 操作、預算、稽核等資料表，需等 Thala 提供新的唯讀查詢。

## [0.3.0] - 2026-12-23

升級前請先看：
- 仍靠 cortex 派工的機器，升級後會失去派工功能；本 repo 不提供替代的派工入口。
- JOBS 與 `/manager status` 需要支援 monitor 協定 3 且提供唯讀 consumer socket 的 Thala，較早的版本查不到狀態，其餘功能照常（README §E）。
- 升級不會停用舊的 cortex systemd user units，也不會移除 `paulsha-cortex`；裝過舊版的機器請先依 README §D 停用並移除，否則舊 manager 可能繼續在背景派工。

### Added
- cockpit JOBS 與 Telegram `/manager status` 改讀 Thala 的唯讀 consumer socket（`PSC_THALA_CONSUMER_SOCKET`），以 claim 為父節點列出 job、受阻原因與推導時間；標題列出待回答、需處理與執行中的 claim 數，資料過時或部分查詢失敗時會提示。
- `/manager status` 的整體期限可用 `PSC_THALA_STATUS_DEADLINE_SECONDS` 調整（預設 3 秒，上限 30 秒）。
- `custom-skills/add-new-harness/`：把新 harness 接進用量監控時要對齊的契約（週池 formatter、footer 選擇、測試不得讀本機活日誌）。

### Changed
- `/dispatch <task_id>`、`/manager tick` 與 cockpit 的 `t` 停用，只回停用訊息，不產生任何請求；`/dispatch %<pane> <訊息>` 照常可用。
- 發行檢查改為驗證依賴閉包不含 `paulsha-cortex`。

### Removed
- `paulsha-cortex` 依賴，以及啟動時安裝、偵測、啟動 cortex 服務的步驟。
- `psc coordinator|deck|monitor` 的轉發與 `scripts/cutover-to-planes.sh` 的功能，執行時只印替代做法。
- cockpit JOBS 的 `g` 鍵與 project／stage／agent 分組，由以 claim 為中心的樹取代。

### Fixed
- cockpit 的 `m`／`?` 視窗開著時遇到 30 秒週期刷新，不再結束整個 app。
- GitHub release notes 的第一行不再多出一個只有日期的項目。

## [0.2.12] - 2026-10-15

### Fixed
- Cockpit 用量列改依內容寬自動換行，完整保留 cdx／cc／cpt／agy 的用量與重置時間；移除預先截斷與固定寬度分流，縮放視窗不再遺失尾端資訊。cpt 維持主帳號單值顯示。

## [0.2.11] - 2026-10-15

### Fixed
- 恢復 cpt 單值呈現：footer/cockpit 只顯示第一個 enabled 帳號的已用用量，不顯示帳號名或多行明細；次帳號 unknown/stale/critical 不再取代主帳號。保留逐帳號收集與 cache，主帳號缺資料與 stale 仍誠實標示。

## [0.2.10] - 2026-10-15

### Added
- 新增獨立部署 TestPilot 子專案：固定 v0.2.7 歷史 README／wheel，在 Docker
  保留缺 git 安裝 RED、entry-point 與雙 Ubuntu git 控制組 GREEN；每步結果與
  container 清理均有原始報告，preflight 和 CI 分別驗證 plugin 與真實 Docker 矩陣。
- Work Panes 為前景 Claude、Codex、Copilot、pi、agy 加上統一的 agent badge，保留任務標題或工作目錄；以單次行程掃描識別 wrapper 下的 agent，並排除背景行程與僅在參數中提及 agent 的命令。
- Copilot 多帳號 footer 改採告警優先並標示所選帳號；cockpit 展開所有啟用帳號的完整配額與來源狀態。逐帳號保存 stale 舊值，避免次要帳號失敗被主帳號 fresh 掩蓋；cache 呈現同步當前設定順序、標籤與停用狀態。
- Telegram bot listener 每輪 polling 會檢查主機 `MemAvailable`：低於 `PSC_MEM_ALERT_LOW_MB`（預設 3072 MB）時對已綁定 chat 推一則告警，附 RSS 用量前幾名（依程序名稱彙總）；回到 `PSC_MEM_ALERT_RECOVER_MB`（預設 4096 MB）以上才解除並送恢復通知，同一次低水位只告警一次。只做通知、不做容量治理，`PSC_MEM_ALERT_DISABLED=1` 可關閉。
- 新增 WSL 磁碟容量監控：listener 每 20 分鐘量測、三級 Telegram 遲滯告警、原子 JSON 狀態與有界目錄掃描；輸出四類唯讀回收建議，保守排除 busy／未知行程與不完整 Git 證據。支援環境變數設定，預設且永遠不執行自動刪除。
- 新增 `/agent attach %pane` 與 `/agent detach`：可把既有、正在跑 agent 的 tmux pane（例如 Claude Code session）固定為控制 agent，非 reply 的 Telegram 訊息改送進該 pane，優先於 claude-gemma4 自動偵測；reply-to 指定的 pane 仍最優先。attach 目標為 idle shell 或不存在時拒絕；attach 後若 pane 消失或 agent 退回 shell，訊息不送出並提示重新 attach 或 detach。attach 只存在 daemon 記憶體，listener 重啟後需重新 attach。

### Changed
- 發行 artifact 安裝前需 Python 3.10 以上與系統 `git`；請先驗證 `checksums-sha256.txt`，再以 pip／pipx 安裝 wheel。外部依賴維持原有不可變 SHA pin。
- Copilot footer 維持精簡單值；多帳號時改採告警優先並帶帳號標籤，完整逐帳號資訊由 cockpit 展開。

### Fixed
- cockpit 缺少權威狀態時維持 unknown，歷史失敗與 archived 狀態不再混成完成。
  bot manager 摘要補齊 attention 的原因、可選動作與上游提示，空 tick 結果不再顯示 done；
  較長回覆依 Telegram 長度限制分段保留純文字。補齊已安裝 runtime 身分、唯讀 smoke
  與薄操作層效益量測，維持不擴張平台責任的停止條件。
- Cockpit JOBS 的 `recent_done` 歷史群預設收合且不計入 active 件數；保留失敗、archived 與 unknown 的實際語意，避免歷史紀錄冒充仍在執行。
- Cockpit WORK 清單在 `_refresh_widgets()` clear/append 重建後，若舊 `WorkItem` 的 child-click 事件晚到，現在會先停掉 stale 事件而不再對已移除列做 index 查找，避免偶發 `ValueError` 崩潰，同時保留現役列的單擊選取、雙擊 swap 與 enter swap 行為。
- Stage 8 cost 的 cdx（Codex）本地 quota 讀取改依 `rate_limits.*.window_minutes` 分類視窗（300→5h、10080→weekly），不再靠 `primary`／`secondary` 的槽位位置猜。實際 session 紀錄有兩種形狀：舊式 `primary=300 + secondary=10080`，以及目前主流（plan_type=prolite）的 `primary=10080 + secondary=null`；後者先前被位置對應誤標成 `5h:78%`、`wk:--`，footer 與 cockpit 同時錯（兩者共用同一份 provider snapshot）。缺 `window_minutes` 的舊紀錄維持位置對應；`window_minutes` 為未知長度時該槽跳過而非誤標。
- `test_preflight_uses_system_python_when_worktree_has_no_operator_venv` 未剝除呼叫端的 `VIRTUAL_ENV`，而 `start.sh` 依設計優先用 `$VIRTUAL_ENV/bin/python`；在 cortex gate（`cortex-manager.env` 帶 `VIRTUAL_ENV=<repo>/.venv`）下會跑到真 pytest 回 rc 5 而非假 `python3`，使任何派進本 repo 的 cortex build 在 worktree-isolation 卡即 `GateContradictionError`。測試改為同時 `env.pop("VIRTUAL_ENV")`，本機與 gate env 皆綠。

## [0.2.9] - 2026-09-14

### Changed
- `custom-skills/bro` 收斂為單一真相源：本 repo 目錄為 canonical（CI 跑 `custom-skills/bro/tests/`），runtime 載入點 `~/.agents/skills/bro` 改為指向 repo checkout 的 symlink，不再維護第二份實體副本或靠 hardlink 同步。把先前只存在於 runtime 副本的 `scripts/notify.py`（單向通知：max gateway 優先、直打 Telegram fallback）、`tests/test_notify.py` 與 SKILL.md 的 notify 段併回 repo，讓 runtime 同時取得 repo 側 #90 之後的 reply_bridge 修正（檔案鎖、`send_message`、message-pane-map 預設路徑）。新增 `tests/test_runtime_copy_drift.py`：本機若 `~/.agents/skills/bro` 指向另一份實體副本且與 repo 不一致即紅燈並列出漂移檔，CI／乾淨 clone 無該路徑時跳過。
- `psc` 不帶參數時不再印 usage 並以 exit 2 結束，改為等同 `paulshaclaw`（`up`）啟動 operator shell，讓 CLI 短名可直接啟動；回傳值逐字透傳 launcher。dispatcher 語意不變：`psc coordinator|deck|monitor …` 仍 shim 到 cortex CLI、`psc memory` 仍印 hippo tombstone、未知子命令仍印 usage 並 exit 2（usage 補一行說明無參數＝啟動）。`down`／`status`／`--no-cockpit` 不併入 `psc`，仍只屬 `paulshaclaw`。README §A 的安裝確認步驟改用 `paulshaclaw --version`，不再依賴「psc exit 2 屬正常」的語意。

### Fixed
- README §A end-user 安裝補上系統前置段，明列 `python3`、`python3-venv`、`git`（Ubuntu／Debian 給 `sudo apt install` 一行）並說明 git 是因為 wheel 的 hippo／cortex 依賴為 `git+https://…@<SHA>` direct reference、pip 解析時必須呼叫系統 git；step 5「確認」補排解（`pip install` 非零就停、`ls venv/bin/paulshaclaw`、stderr 含 `Cannot find command 'git'` 即缺 git）；pipx 段補 pipx 本身怎麼裝、`pipx ensurepath` 後要開新 shell、同樣需要 git。`docs/release-contract.md` §5.1 補「end-user 系統前置含 git」條款。此為 2026-08-26 Docker 四容器重現（ubuntu 24.04／22.04、Python 3.12／3.10）證實的安裝故障：無 git 的機器照 README 字面安裝 v0.2.7 會在 step 4 exit 1、`paulshaclaw` 指令不存在。
- `scripts/preflight-tests.sh` 在沒有 `.venv` 的 checkout（Cortex preflight worktree、乾淨 clone）會選到只有 pytest、缺 repo runtime 的系統 python3，讓 11 個 collection error 淹沒真正原因。`preflight_python_has_runtime()` 改為一次驗 `import pytest, paulsha_cortex, textual`，驗不過就換下一個候選；候選順序在 `PSC_PYTHON` 之後、repo `.venv` 之前加入 `$VIRTUAL_ENV/bin/python`（僅 `VIRTUAL_ENV` 非空時），治理引擎 sanitized env 只放行 `VIRTUAL_ENV` 也能指到 operator runtime。全部候選都不合格時 `resolve_preflight_python` 會把試過的每個候選與各自缺的模組印到 stderr，`preflight-tests.sh` 的錯誤訊息改為明講所需模組並提示可設 `VIRTUAL_ENV` 或 `PSC_PYTHON`。
- `install --apply`／`upgrade --apply` 的互動式 footer 選擇在缺 `textual` 套件的環境，先前會因 noop stub 的 `App.run()` 回 `None` 而被誤判成使用者按 esc，report 寫成 `footer_selection.mode == "cancelled"` 靜默取消。現改為在進 TUI 前依模組旗標明確判斷：report 回報 `{"mode": "skipped", "reason": "textual-missing"}`（與既有 `plan-only`／`no-tty` 的 skipped 條目同形狀），stderr 提示「請安裝 textual 或改用 `--footer <spec>`」，config 不動、exit code 維持 0（install 本身未失敗）。

## [0.2.8] - 2026-09-13

### Added
- Stage 8 cost footer 的 agy 用量來源改讀 print-mode 唯讀 slash command（`agy -p "/usage" --output-format json`）：不起 agent turn、零 token、不讀任何 credential 檔，比 `local_fallback` 讀 `~/.gemini/antigravity-cli/state.json`（agy 1.2.0 已不存在）更可信。
- 單次呼叫耗時 2.5～4s，故以 `cost.providers.agy.refresh_seconds`（預設 300s）節流：owner-only sidecar `~/.agents/state/cost/agy_usage.json`（只存 `attempted_at`／`fetched_at`／`note`／`windows`，不存 CLI 原始輸出；`windows` 只存 CLI 的原始解析值，絕不在寫入前 roll-forward）。一輪只有兩種結果：兩個視窗都解析成功 → 整塊替換 `windows`／`fetched_at`＝now／`note`＝null；其餘任何情況（timeout／nonzero／invalid-json／status-not-success／group-missing／window-unparsed／cli-missing，PATH 上找不到 `agy` 也算一次失敗嘗試）→ 只更新 `attempted_at`／`note`，`windows`／`fetched_at` 原樣不動——不再 merge、不再有 per-window `fetched_at`（收斂第三輪逐視窗新鮮度設計，減少活動零件）。`attempted_at` 只決定要不要節流；`fresh`／`stale` 只看 `fetched_at` 是否落在 `refresh_seconds` 內。過期視窗只在 `fresh` 時才於呈現層 roll-forward（不影響 sidecar 內容），避免連續失敗數小時後誤報「已重置」；`stale` 的過期視窗改印 `(exp)` 而非過去的時鐘時間或假造的 `0%`。新增 `stale_max_age_seconds`（預設 3600）：`fetched_at` 比它更舊時該輪不輸出視窗（sidecar 檔仍保留），落到既有 `local_fallback` 或 `unknown`，`note` 保留最後失敗原因。讀到升級前的舊格式 sidecar（第三輪的 per-window `fetched_at`，或更早只有單一頂層 `fetched_at` 的版本）不會炸：取可得的最舊 `fetched_at`（或視為無 `fetched_at`），下一次實際寫入即升級為現行格式。
- 新增 `group`（預設 `gemini`，可設 `3p`）依 bucket id 前綴選取 5h／weekly 視窗、`timeout_seconds`、`cli_path`、`stale_max_age_seconds` 設定欄，並補上 `paulshaclaw.sample.yaml` 與 README 說明。
- formatter：`windows` 非空時 agy 比照 `cdx`／`cc` 走 `_format_window_provider`（tmux footer 與 cockpit 皆是），呈現 `agy 5h:N%(reset) wk:N%(reset)`；無視窗資料時維持原本 accounts 型 `agy N%`／`?` 呈現。
### Changed
- JOBS 面板補齊 #322 的交付說明：workflow-run 條目現在會正確顯示 project／stage／persona 三軸資訊，`recent_done` 仍留在對應 repo 群底下，單列 detail 預設收合以保住 12 行視野。
- `cost.providers.agy.accounts[]` 比照 copilot 開放多帳號宣告（`{id, label, enabled}`），但只承接使用者的顯式宣告（yaml 或 `--footer agy:<label>[:<label>...]`）——絕不主動枚舉或讀取 `~/.gemini/google_accounts.json` 等任何帳號檔，#341 R4 零讀取守衛不變。`agy -p "/usage"` 本身不含帳號識別，故多帳號模式下的用量一律附掛到第一個 enabled 帳號（`active_account`）；`accounts[]` 非空但全部 disabled 時 agy 視為未生效，不 collect、不出現在 footer，即使頂層 `enabled: true`。footer／cockpit 呈現：宣告 `accounts[]` 後 segment 名稱從 `agy` 換成 `agy/<active 帳號 label>`，未宣告時逐字元不變仍是 `agy`。install TUI 與 `--footer agy:<label>` 對齊 copilot 語法，但與 copilot 不同的是——遇到尚未宣告的 label 會直接新建一筆 `{id, label, enabled: true}` 條目而非報錯；TUI 本身在 `agy` 父列下展開既有帳號子列，只能 toggle、不會新建。JSON report 的 `footer_selection.enabled.agy`：`accounts[]` 非空時改成 `{<account_id>: bool}`（與 `enabled.copilot` 同形狀），未宣告時維持既有的 bool 不變。
- `paulsha-cortex` pin 由 7ced8df（v0.1.9，2026-08-26）升到 739cde17（v0.1.10+78，origin/main 2026-09-10）：舊 pin 讀不了現行 cortex runtime 寫出的 `coordinator-cortex/jobs.json`（`next_step_hint` 等新欄位，fail-closed），`paulshaclaw` release 路徑的 cortex local fallback manager／monitor 一起就死；升版後可正常載入現行狀態檔。operator-shell 實際 import／spawn 的 cortex 介面（`control/`、`cli.py`、`persona/contract.py`、`config/paths.py`、`deck/schema.py`＋`cards.yaml`、`coordinator/{workflow,manager_daemon,registry}.py`、`monitor/`、`trust_root/selfcheck.py`）自 7ced8df 以來零變動；唯一相關的行為變動是 manager status 多輸出 `next_step_hint` 鍵，cockpit 早已容錯讀取。
- `docs/release-contract.md` §5.2 實測依據的 `Requires-Dist` 範例不再綁具體 pin SHA（原值 hippo eb2ccb86／cortex 3dfea79f 早已過期），改為 `<40 字元 SHA>` 佔位並註明以 `pyproject.toml` 為準。
- 補齊 Stage 11 JOBS 三軸 closeout 的 docs-only bookkeeping artifacts：回寫 Stage 11 todo 記錄 PR #329 已合併與 issue #322 已關閉，補齊 `openspec/changes/archive/2026-08-29-cockpit-jobs-three-axis-closeout/` 的 archive metadata 與 closeout changelog fragment；原始 implementation 維持不變，#330 會在 closeout PR 以 `Closes #330` merge 後由 GitHub 自動關閉。
- 正式化 `cockpit-jobs-three-axis` 的 pre-archive 交付：補上與 change slug 同名的 changelog fragment，並保留既有 `322-cockpit-jobs-three-axis.md` 作為已核准的 #322 JOBS 三軸交付紀錄。
- deploy install / upgrade 新增 footer agent/account 選擇：支援 `--footer codex,claude,copilot[:label...],agy,none`、SelectionList TUI、`detected_agents` / `footer_selection` JSON report，以及只改 `enabled` 的 config write-back / backup / sample fallback。
- Stage 8 cost footer 新增 agy provider 骨架與 `enabled` flags：`cost.providers.agy`、Claude provider `enabled`、Copilot account `enabled` 均可由 config 控制，agy 啟用後會依 snapshot 顯示 `N%` / `~N` / `?` / `∞`。
- policy engine 從 1.0.15 升版至 1.0.17（`.project-policy.yml`、`.github/workflows/policy-check.yml` 的 `uses:`／`policy_engine_ref` 雙鎖定 SHA 改為 `9e7fabbf0b5eea9ad933fa6798764b723934a0b7`、四份 agent 慣例檔 `CLAUDE.md`/`AGENTS.md`/`GEMINI.md`/`.github/copilot-instructions.md` 同步、內容位元組相同）。1.0.16／1.0.17 對下游 repo 未新增或變更任何規則，純為上游引擎自身的 distribution identity、runtime bundle 與 release workflow 修正；其中 1.0.16 引入的引擎版本 gate（執行中引擎版本與 repo 宣告的 `policy_version` 不符即 fail-loud）要求 pin SHA 與 `policy_version` 必須同 PR 原子更新，是本次同步的實益所在——版本對齊後，本機 `policy_check` 預檢才能與 CI 判定一致。本 repo `tests.yml` 已無條件執行 pytest（無 R-19 條件式 detect skeleton 需移除），故本次未涉及 workflow gate 結構調整。
- 模板打包 e2e 測試不再對 installer 硬編碼 `--version 0.2.7`，改讓乾淨 venv 內的 `detect_installed_version()` 自動偵測並斷言 install record 的版本等於 checkout 的 `VERSION`，補上 checkout 之外靠 `importlib.metadata` 取版本這條路徑的覆蓋。
### Fixed
- deploy templates now pass one shared source/wheel/sdist artifact gate; install and upgrade preflight and render all templates before host-side writes, with single-JSON template failures and honest partial-I/O reports.
- packaging acceptance tests now install the `build` frontend before pytest; recursive template data requires `setuptools>=62.3`, and the source checker distinguishes truly empty directories from non-template files.
- 修復 pipx release wheel 未包含 `core/commands.json`、launcher 未辨識 Cortex nested manager lock，以及頂層 `paulshaclaw --no-cockpit` 參數不相容，並補齊 installed runtime 從非 repo 目錄啟動與乾淨停止的驗證證據。
- `paulshaclaw` 指令（release 啟動路徑）的 cortex fallback（monitor／manager）若起不來、或啟動前就退出，不再 fail-closed 擋下整個 cockpit：改為記錄 degraded 啟動、於 stderr 印出警告與對應 log 路徑（`cortex-monitor.log`／`cortex-manager.log`），cockpit 退出後再印一次摘要（避免被 TUI 全螢幕蓋掉），cockpit（或 `--no-cockpit` 下常駐前景的 operator shell）仍照常啟動。僅限 release 路徑：dev 路徑 `scripts/start.sh` 的 `verify_cortex_fallback_alive` 未變、仍 fail-closed。release 路徑其他 fail-closed 條款（start lock 接管、telegram 半套設定、`run_cockpit` 缺 TMUX_PANE）不變。

## [0.2.7] - 2026-08-12

### Fixed
- JOBS 的「白色」改用終端預設前景（rich 空 style）消除與 banner 的色差（#317）：name 欄、trailer、phase 子行與五桶的 wait-for-start 白不再指定 `#E2E8F0`，其餘四桶（綠紅橘灰）不動。README end-user 安裝補 pipx 段——`pipx install <wheel>` 後 `paulshaclaw`／`psc` 直接於 PATH 可用，不需進 venv。

## [0.2.6] - 2026-08-12

### Fixed
- 多 phase 群組列的 branch 從 name 欄移到 **trailer 欄**（#314，owner 圖示規格）：`feat/...` 串在單列與群組列同一垂直欄對齊，群組列 name 欄留白；無 branch 的群組列 trailer 退回 workflow_id（#305 的身分後備語意搬到 trailer）。`_layout_columns` 的 name 自然寬只量單列。狀態顏色僅第一欄、其後白色（#311）維持。

## [0.2.5] - 2026-08-12

### Fixed
- JOBS 面板對齊與配色修正（#311，owner 截圖回饋）：(1) 頂層無子列首段補兩格前綴，與 Tree 箭頭列／phase 子列的起點齊——三種列的 `•`／state／name／trailer 四欄同 x 起點（`_layout_columns` 可用寬同步 -2）。(2) trailer 改回白色 `#E2E8F0`（feat 串不上暗色），灰階只留給 state 欄語意。(3) finished 灰提亮 `#64748B`→`#94A3B8`，未知狀態退 `#64748B` 不撞色。

## [0.2.4] - 2026-08-12

### Added
- JOBS 面板三合一（#308，owner 指定）：(1) **整列寬度自適應**——state／name 欄依本批 rows 自然寬伸縮（state 6..20、name 下限 12），剩餘全給 trailer，寬面板全名不省略、省略號成為最後手段；`JobsPanel` 快取 groups 並新增 `on_resize`，resize 立即以新寬度重排不等 status tick；欄間距由模板固定空格保證。(2) 狀態 label `N phase` → `N ph`。(3) `status_style` 改五桶制、glyph 統一 `•`：wait-for-start 白／working 綠／broke 紅／wait-confirm 橘／finished 灰，未知維持中性藍灰；WORK／DETAIL 共用同一純函式一併統一。

## [0.2.3] - 2026-08-12

### Added
- JOBS 面板去 wf-hash（#305）：多 phase 群主欄改放 branch（`feat/` 縮寫＋中段省略；無 branch 才退回 workflow id），單列 trailer 的 workflow_id 改為「有 branch 就不顯示、無 branch 才當最後身分」，job_id 一律退場。機器 id 對 operator 是噪音；對帳用的原始 slice_id 仍在 needs_human detail 行的可複製命令裡。取捨：同 branch 的兩次 workflow run 在面板上不再可區分，精確對帳走 detail 與 manifest。

## [0.2.2] - 2026-08-12

### Added
- JOBS 面板顯示層去贅詞（#302，owner 指定字面）：`workflow-tracked` → `[wf]-tracked`、`subagent-build` → `[sub]-build`（單列主欄、多 phase 群狀態列、phase 子行一體適用）、branch 前綴 `feature/` → `feat/`（於 `_fit_trailer` 寬度計算前替換，省下的欄位實際回收）。縮寫表集中於 `_LABEL_ABBREVS` 一處；model 層屬性、style key 與 detail 行的可複製命令維持原始字串，cortex 資料契約零變更。

## [0.2.1] - 2026-08-12

### Fixed
- JOBS trailer 退讓到只剩最重要一項仍塞不下時，改用 `_ellipsize_middle` 縮進預算顯示（頭尾都保，branch 的 issue 編號在頭段），不再整項丟棄留白（#299）——窄面板下 #292 的 branch 曾把 wf-hash 擠掉後自己也被丟掉，trailer 全空比修之前更糟。預算低於 8 顯示欄維持留白（一小截沒資訊量）。

## [0.2.0] - 2026-08-12

### Added
- JOBS 面板 workflow job 的次要欄（trailer）新增 **branch**（#292）：排在 project 之後、workflow id 之前，`recent_done`／`attention` 條目的 `feature/<N>-<slug>` 分支名直接可見，operator 不用開 handoff manifest 就能辨識 job 屬於哪個 issue——上游 `repo` 因 hamanpaul/paulsha-cortex#465 目前全為 null，branch 是唯一的歸屬線索。多 phase 群組 lead 優先、lead 沒值（in_flight／ready／held 上游不帶 branch）時取第一個有值的 phase；寬度不足時沿用 `_fit_trailer` 既有「從尾端整項丟棄、標示省略」語意，不硬切分支名。cortex#465 落地後同列 project 欄自動補上 repo 名，兩者互不衝突。
- 新增 `paulshaclaw` console script 作為**正式啟動路徑**（#288）：安裝 release wheel 後即可在全新機器啟動 operator shell，行為與 `scripts/start.sh` 對等（cost／telegram／dream／cortex fallback／cockpit），執行期鎖定自身安裝版本、不讀取 repo 工作樹。
  - systemd unit 模板 `ExecStart` 改為 `__PYTHON__ -m paulshaclaw.launcher.services <role>`（render 時代入安裝 venv 直譯器），release artifact 不再依賴 repo `scripts/`。
  - 兩條啟動路徑共用 `paulshaclaw-start.lock` 互斥、**後起的為主**：新啟動方自動停掉既有 operator shell（process 持有者送 SIGTERM；systemd unit 持有者走 `systemctl --user stop`），停不掉即 fail-closed 明確報告；接管邊界僅及操作面自身行程與 units，不波及 cortex／hippo 常駐服務。
  - `scripts/start.sh` 維持開發驗證路徑定位，偵測到既有實例由「拒絕啟動」改為「接管」。
  - `paulshaclaw.launcher.__version__` 提供可查版本字串（`importlib.metadata`，未安裝時 `0+unknown`），release-contract §6 的回滾步驟自此可直接查版本。

### Fixed
- `paulsha-cortex` pin 改指向正式 release **v0.1.4** 的 SHA（`b868760`），取代前一輪暫時指向的未發版 main commit `ea4cd53`；內容相同（v0.1.4 即該 commit 的發版），此變更是讓 pin 對齊「部署以 release 為主」，本機 pipx 亦已升到 v0.1.4，pin 與部署版本自此一致。`paulsha-hippo` 本輪不動、續留 main SHA `96513bc`（詞彙聯集已進 hippo main 但尚未收進 tag），已在 `pyproject.toml` 註明下次 hippo 發版時改指向該 tag 的 SHA。
- 兩個平面 pin 成對升級並修掉 lifecycle 詞彙分歧：`paulsha-cortex` `3dfea79` → `ea4cd53`（原 pin 落後 main 613 個 commit），`paulsha-hippo` `eb2ccb8` → `96513bc`。cortex 於 `ae4bc43` 把 lifecycle 首階段由 `research` 改名為 `claim` 而 hippo 未跟進，使 `tests/test_cortex_alignment.py::test_cortex_phases_match_hippo_schema` FAIL；上游採詞彙聯集而非任一側改名（cortex#376、hippo#126），兩邊 `PHASES` 現同為 8 個。因兩平面之間刻意零 import 依賴、相等性僅靠本 repo 這條對齊測試守，pin 必須成對移動，已在 `pyproject.toml` 註記。同步調整兩處測試：`test_stage3_lifecycle_mvp.py` 的 `artifact_kind_by_phase` 補 `claim → task`（迭代 `schema.PHASES` 缺鍵會 `KeyError`）；`test_stage11_operator_cockpit.py` 的假 pid 改為 `os.getpid()`，因 cortex v0.1.3 起 `read_status()` 會把「有 pid 但 pid 不存活」判為 `degraded="dead"`。另順帶修掉一個既有的 R-21 structural finding（非本次引入）：`test_start_sh_cortex_cutover.py` 的 fixture 寫死一個家目錄形式的絕對路徑字面值，本 repo 為 public 且未宣告 `tier`，該樣式被判為個人絕對路徑；改用 `tmp_path` 底下的假路徑。
- 移除孤兒 hook `scripts/gemma4-hooks/psc-bro-return.py` 與其專屬測試（#289）。forensics 證實它不存在於任何 hook 註冊表（claude/codex/copilot/gemini），`~/.agents/log/bro-hook.log` 的 203 筆 `本輪回覆讀不到` 失敗全部是測試套件副作用——`tests/test_psc_bro_return.py` 的 reply=None 案例以未隔離的真實 log 路徑寫入，每跑一次全套測試就多一筆，從無任何生產呼叫。
  - Telegram 回程的 live 管線不變：Claude 走 `bro_in.py`/`bro_out.py`（launcher 注入），cortex 派工走 `psc-relay-hook.sh` → `reply_bridge.py`；`paulsha-cortex` 早已在 hook 模板移除 psc-bro-return glue，本次把留在本 repo 的殘骸拔掉。
  - 同步刪除 live spec 中 mandate 此 hook 的 Requirement 區塊（`openspec/specs/agent-conversation-routing/spec.md`），並修正 `custom-skills/bro/tests/test_reply_bridge.py` docstring 的過期引用（測試本體保留，仍守護「呼叫端不傳路徑」的現役行為）。runtime 側 `bro-hook.log` 於部署時歸檔，寫入者歸零後不再累積。
- `paulsha-cortex` pin 升到正式 release **v0.1.8** 的 SHA（`dc8a968`），取代 v0.1.4（`b868760`）。v0.1.8 收進 repo 歸屬鏈全通（cortex#465 workflow-lane manifest、cortex#469 slice-lane 顯式宣告）等四個 fix，本機 pipx 部署已同步升至 v0.1.8 並重啟 manager/monitor units，pin 與部署版本一致。
  - `paulsha-hippo` 本輪仍**不動**（成對升級原則下先驗證 `persona/contract.py` 的 `PHASES` 於 v0.1.4→v0.1.8 零變更，`tests/test_cortex_alignment.py` 不受單升影響）。


## [0.1.0] - 2026-08-07

### Added
- G3 常駐服務 systemd 化（#126）：四 loop 抽成 `scripts/service-{bot,cost,dream,manager}.sh`（行為零變更，保 #211 deident env／manager --specs-dir／#205 respawn）；deploy 平面補 `-dream`/`-cost` unit 模板與 planner 接線、install/verify（假 $HOME 綠）；`adr-001-always-on-deployment` 補寫（實測依據＋選路＋rollback）；dream unit 標 will-migrate-to-hippo（#125）
- **`copilot-local-vllm`（co-gem）BYOK launcher 收進 repo**：原本只存在本機 `~/.local/bin`、未進版控。新增三檔補齊，對齊 `claude-gemma4` 慣例：`scripts/copilot-local-vllm`（載入 secret env → export `COPILOT_PROVIDER_*` / `COPILOT_MODEL` → exec 真正的 `copilot`，讓 Copilot CLI 走本機 vLLM 而非 GitHub 模型；內建 WSL PATH 修補與「找真 copilot、絕不遞迴自己」的解析，並在缺 `COPILOT_PROVIDER_API_KEY` 時報錯不靜默 fallback）、`scripts/install-copilot-local-vllm`（symlink 進 `~/.local/bin`，repo=runtime 免 stale drift）、`config/copilot-local-vllm.env.tmpl`（範本；host 用 RFC 5737 文件位址、key 為 placeholder，真實 env 留本機由 `.gitignore` 擋）。等同 `claude-gemma4` 的 Copilot 版，但 Copilot BYOK 原生吃 env，故不需 proxy 亦無 settings.json。
- bro-queue 積壓超時主動回 Telegram 告警（#275，#88 follow-up）：
  - `paulshaclaw/core/bro_queue.py` 新增唯讀 API `list_backlogs()` 與 `PaneBacklog`：逐一列舉 `bro-queue/` 下各 pane 佇列檔，取跨程序鎖讀內容，算出最前筆 `pending_seconds`，不改動任何佇列檔、不呼叫 `flush()`。
  - 新增 `paulshaclaw/core/bro_queue_alert.py`：`BroQueueAlerter.check_and_alert()` 做門檻判斷、去重與告警文字組裝。門檻由 `PSC_BRO_QUEUE_ALERT_THRESHOLD_SECONDS` 設定，預設 600 秒（10 分鐘）；以佇列最前筆 `(pane_id, queued_at)` 為去重識別，同一筆積壓只告警一次，佇列前進或清空後自動重置，新最前筆累積超過門檻才會再告警。讀佇列、送出、查綁定的例外一律吞掉 + log，絕不中斷 listener。
  - `paulshaclaw/bot/listener.py` 的 polling 迴圈只掛一個 `_check_queue_backlog()` 呼叫（在 `run_once()` 末段），邏輯全在模組裡；`build_listener()` 組裝 alerter 並注入。`process_update` / `send_message` / `_safe_send` 未動。不新增常駐進程。
  取捨：門檻預設 10 分鐘（長回合中不易誤觸發）；同一筆積壓不重複告警、不做「每 M 分鐘再提醒」（預設不要吵，需要時再擴）。
- 實作 issue #280 的 E 節 artifact-driven deployment：`install` / `upgrade` 加上 `--version` / `--artifact` / `--artifact-sha256` 並將安裝來源（版本、來源、SHA-256、套用時間）寫入 `~/.agents/state/config/<instance>.install-record.json`，新增 `status` 查詢入口；artifact 不存在或 checksum 不符一律 fail-closed（exit 2）。`upgrade` 加 `--apply` / `--verify`，依 planner 既有 steps 落實 snapshot core → render（沿用 `_asset_is_overwritable()` 的 create-only 規則，只有 systemd unit 被覆寫）→ 保留 state/secret → restart unit → verify，途中失敗自動從 `~/.agents/deploy-checkpoints/<instance>/` 的 checkpoint 還原 core。`uninstall` 加 `--apply`：disable/stop unit → 移除 core plane，預設保留 state 與 secret，只有 `--purge-state` / `--purge-secret` 才清除。新增 `rollback` 命令從最新 checkpoint 還原 core。三命令皆輸出沿用 `run_install()` 形狀擴充的 machine-readable JSON report。新增 `tests/test_stage7_deploy_artifact.py` 覆蓋來源記錄、fail-closed、state/secret 逐字保留、snapshot/restore roundtrip、uninstall purge 預設值。`docs/release-contract.md` 補 §8，README 補 upgrade / rollback / uninstall runbook。
- 正式版本發布與 artifact-driven deployment lifecycle 第一階段（#280 A/B/C/D/F）。
  新增 release 一致性 gate `scripts/check-release-consistency.py`：比對 `VERSION`／`pyproject.toml`／CHANGELOG release section／`vX.Y.Z` tag／source revision，任一不一致即 fail-closed；附 `--extract-notes` 輸出 CHANGELOG section 供 release notes。新增本機 release dry-run 入口 `scripts/release-artifacts.sh`：以 `python -m build` 產 wheel+sdist，做 metadata/package-content 檢查（含 `cockpit.tcss` package data 與 entry point），並在乾淨 venv 從 wheel 安裝執行 smoke test（`import paulshaclaw`、`psc --help`、hippo/cortex runtime import closure、`cockpit.tcss` 隨安裝）。新增 tag-driven release workflow `.github/workflows/release.yml`：`vX.Y.Z` tag 觸發，先跑一致性 gate 再 build，建立 GitHub Release 附 wheel/sdist/SHA-256 checksums；權限最小化為 `contents: write`，一般 main push 不發布，既有 release 不得以 `--force` 覆寫。`workflow_dispatch` 提供 dry-run 入口。裁決 distribution strategy 為「GitHub Release artifacts 為第一階段唯一 distribution authority」並以實測依據寫入 `docs/release-contract.md`：`paulsha-hippo`／`paulsha-cortex` 為 `git+<url>@<SHA>` direct reference，built wheel 的 METADATA 帶 direct URL `Requires-Dist`，PyPI 上傳政策不接受，故現階段無法上 PyPI；嚴禁為上 PyPI 偷改 plane pin 為浮動 ref。README 新增 end-user release artifact 安裝、版本查詢與 release recovery／撤回指引，明確區分 developer editable install 與 end-user release install。新增 `tests/test_release_consistency.py` 覆蓋各種不一致 FAIL 與 workflow 結構（tag 觸發、最小權限、無 main push 發布、fail-closed）。E 節（artifact-driven deployment）依序須在 artifact 邊界建立後再做，本次未碰 `paulshaclaw/deploy/`；未升版號（維持 0.1.0）。
- Telegram reply 路由回來源 pane：PaulShiaBro 送出 agent 回覆時記錄 Telegram
  message_id → pane_id 對應（pane_id 取自 TMUX_PANE），listener 收到 reply
  引用時查表路由回該 pane，查無對應 fallback 原自動偵測。對應表為檔案型 state
  （~/.agents/state/telegram-message-pane-map.json），flock 序列化，7 天 TTL
  與 500 筆上限。reply_bridge.py（standalone）與 reply.py（repo）各自維護
  副本，路徑一致性由 test_default_paths_match_facade 把關。
- **Claude Code statusline sidecar writer（補齊 footer `cc` trusted 來源）**：新增 `paulshaclaw/cost/statusline_sidecar.py`，掛在 Claude Code 的 statusLine command 上，從 stdin 擷取其 `rate_limits.{five_hour,seven_day}.{used_percentage,resets_at}` 並原子寫入 footer 讀取的 sidecar JSON（預設 `~/.agents/state/cost/claude_rate_limits.json`）——先前無人寫此檔，`cc` 一直顯示 `--`（見前一版 CHANGELOG「cdx 數值終於顯示」註記的待補項）。writer 只保留 footer 要的兩個視窗、無可用百分比時回傳 `None` 不覆蓋既有 sidecar，`main()` 吞掉所有錯誤永遠 exit 0 以免拖垮 statusline。同步讓 footer 的 `resets_at` 解析（`providers._parse_reset_value`）同時接受 ISO8601（Claude Code 的格式）與 epoch；`paulshaclaw.sample.yaml` 的 `claude` 來源補上 sidecar 形狀說明、`max_age_seconds` 與現成 writer 用法。
- **Stage 2 記憶內容擷取（Phase 1）**：修復「部署完成但功能空心」——三家 adapter（claude/codex/copilot）改為實際讀 `transcript_path`/history 擷取 prompts/touched_files；import 時用本機 gemma4 產每 session ≤20 字繁中標題（gemma4 離線以 TCP 快速可達性檢查瞬間 fallback、不阻塞 import）；atomizer 新增 `sanitize_project_component` 消毒含斜線 project，不再 skip URL 形專案（`atomize.slices:0` 根因）；新增 `importer/backfill.py` 三家強制回填（繞 checksum、`--dry-run`、可重入）。promoter→LLM 蒸餾留 Phase 2。
- **新增 pytest CI workflow（`.github/workflows/tests.yml`）**：PR 與 main push 時於 GitHub Actions（ubuntu, Python 3.12）執行完整測試套件——`tests/` + `paulshaclaw/memory/tests/`（1042 tests + 112 subtests）。live LLM 測試維持 `PSC_ATOMIZE_LIVE` guard 自動跳過；依賴自 `requirements-stage9.txt` + `requirements-stage11.txt` 安裝。在此之前 CI 僅跑 policy check，測試從未在 PR gate 上執行。
- `paulshiabro-telegram-reply` skill 升級：新增 `scripts/reply_bridge.py` standalone 橋接工具與對應測試，移除對 repo venv 的依賴
- `tmate.start()` 加入 `_wait_until_ready()`：呼叫 `tmate wait tmate-ready` 確保連結就緒，timeout 回傳 pending 狀態
- 初始骨架：`.paul-project.yml`、`README.md`、`CHANGELOG.md`、`VERSION`
- Agent convention files：`CLAUDE.md`、`AGENTS.md`、`GEMINI.md`、`.github/copilot-instructions.md`
- CI workflow：`.github/workflows/policy-check.yml`（雙鎖定 paulsha-conventions SHA）

### Changed
- **BREAKING（#125 Phase 1 主 repo 刀）**：`paulshaclaw/memory/**`、`paulshaclaw/lifecycle/**` 遷出至 [paulsha-hippo](https://github.com/hamanpaul/paulsha-hippo)，pyproject 以 commit SHA pin 引回；`psc memory` 子樹移除（指引改用 `hippo`）；`core/daemon.py` agent argv 解耦為 `PSC_AGENT_COMMAND` env + wrapper 絕對路徑預設；`service-dream.sh` cutover 為呼叫 `paulsha_hippo.cli`（未裝則跳過+警告）；deploy 面 dream unit/env 退役移交 hippo installer；新增 hippo-consumer 契約測試（import 面限定 `paulsha_hippo.lib.*`）
- **cockpit 三層直排版面**：移除 DETAIL window 與整條 preview 鏈（`capture-pane` 不再被呼叫，refresh 恆為單次 `list-panes`），版面改上到下三層 banner / WORK / JOBS；WORK `1fr`（min 5 行）、JOBS 隨內容自高（上限 12 行）並支援 `j` 鍵收合（`JOBS ▸ N slices` 一行摘要）。
  **WORK 滑鼠雙擊 swap**：`WorkListView` 覆寫 `action_select_cursor` 使 `ListView.Selected` 成純滑鼠訊號；app 層 0.4s/pane_id 手動計時偵測雙擊（ownership／mismatch guard、手勢中斷語意），與 Enter 走同一 swap 路徑（單一 action 權威，移除 `on_key` enter 特判）。
  **restore-before-swap 自動歸位**：`_displacement` 單槽記錄，activate 前先把上一個被換走的 pane 歸位（終點 A/B/C/D 全失敗路徑定義），追蹤中錯位任何時刻至多一筆；spec `stage11-operator-cockpit` 同步 3 MODIFIED＋3 ADDED requirements（含 #249「WORK 收斂自身 session」spec 漂移 truth-up）。
- cockpit JOBS 面板改以 workflow 分組摘要顯示（#264）：現場資料天然是 `project → workflow → phase` 三層，攤平後同一個 workflow 的 3~4 個 phase 各佔一列，把面板行數吃光——實測 51 列其實只有 22 群、11 筆 `needs_human` 只代表 6 件事，收攏後 10 行預算裝得下全部要人動手的群。多 phase 群顯示為 `4 phase 全待裁決`，phase 明細與共同原因移到細節行；`held` 這類會自己解開的不佔細節行（其 reasons 攤開實測可達 500+ 字）；缺 reason 以次要欄附註標示而非獨佔一行。另補上 `needs_human` 缺失的狀態樣式——最該亮起來的狀態先前是中性灰點。
  cockpit JOBS 面板現在標示每筆 job 屬於哪個 project（#264）：manager 是跨 repo 派工的，同一個面板會混進別的 repo 的 workflow——現場 10 筆 `needs_human` 全屬 `paulsha-cortex`、paulshaclaw 一筆都沒有，但畫面上完全看不出來。`repo` / `workflow_repo` 以前向相容方式讀取並顯示為次要欄首位；上游未提供時留白，不猜歸屬。
  cockpit JOBS 面板改以「要人動手的先講」排序並帶出可執行下一步（#264）：`needs_human` 排到最前面（現場 51 列 / 11 列等人工時，原本一列都露不出來）、attention 與 held 本來就有的 `reason` / `next_actions` / `job_id` / `branch` 不再被丟棄、`recent_done • needs_human` 標示為「待裁決」而 attention 標示為「阻塞中」以區分兩種語意、`wf-<hash>-` 執行環境前綴降為次要欄。有 `next_actions` 時直接給可複製執行的 `cortex slice-action … --actor $USER`；上游未帶 reason／action 時明說是契約缺口，不留無意義狀態列；被行數預算截掉的列數也會顯示出來。
- 遷移至 `.project-policy.yml`，並以 repo operator runtime 執行可重現的 preflight 測試。
- reply_bridge 路徑常數漂移把關（#90）：`custom-skills/bro/scripts/reply_bridge.py`（standalone 工具，不可 `import paulshaclaw.*`）的三個字面預設路徑常數，與 `paulshaclaw/bot/reply.py` 的 `default_config_path()` / `default_secret_env_path()` / `default_bindings_path()` facade 本是同一組慣例路徑的獨立副本，先前漂移只能肉眼發現（#91 已解的 `memory_root()` 三份重複是同類根因的另一半）。兩邊互相加註解指向對方，並新增 `test_default_paths_match_facade` 於 CI 把關一致性，另補優先序（CLI 參數 > `PSC_*` env > 內建預設）與「呼叫端不傳路徑時仍能正確解析」的回歸測試（對應 `scripts/gemma4-hooks/bro_out.py` / `psc-bro-return.py` 目前的實際呼叫方式）。
- env-path facade（#91）：新增 `paulshaclaw/config/paths.py`——唯一 `Path.home()` 呼叫點，全 root `PSC_*` env 覆寫鏈（repo/agents/memory/config/control/copilot/claude/codex…）；43 檔散落路徑遷移經 facade（facade 外 grep-zero）；收編 `PSC_EXTRA_CORPUS_ROOT`；`agent_exec.upstream_url` 讀取集中 config 層
- bump `paulsha-hippo` pin 至含 dream 資源治理（hamanpaul/paulsha-hippo#22）的 main SHA：`hippo dream --require-idle` 加記憶體 headroom 閘（`--min-avail-mem-pct`，預設 20%）、`dream supervise` 對 systemd timer 讓位、dream systemd timer 改 hourly + 可攜 cgroup 上限（`CPUWeight=20`/`MemoryHigh=20%`/`MemoryMax=30%`/`TasksMax=256`）。
- 將 `paulsha-hippo` immutable dependency pin 更新至 `v0.1.1` 對應 commit，取得 external CLI agent tiers/fallback、canonical atomization、可逆 recovery/upgrade 與安全 `--force` install flow。
- **JOBS 面板 Tree 化**：`#global-jobs` 從 Static 換成新模組 `jobs_panel.JobsPanel(Tree)`——可 focus（綠框）、原生滾輪／橫向捲動、多 phase 群展開收合（needs_human 群預設展開並掛黃色 ↳ detail child，命令不截斷）；`build_jobs_nodes` 純函式產出節點、純文字投影 diff 去閃爍、重建後保留使用者展開狀態／cursor／scroll；共用 helpers（`status_style` 等）移駐 `jobs_panel.py`，app.py re-export 保持相容。
  **行預算截斷移除**：`_JOBS_LINE_BUDGET`／「… 另 N 群未顯示」硬截斷刪除，改由 Tree 捲動承載全部群組；degraded／0 slices 走 `set_message` 單行訊息，收合語意（`j`、max_height 3）不變。
  **快速鍵與 help 現代化**：App 層 up/down/enter 綁定移除，改由 focused widget 原生處理（WORK=ListView、JOBS=Tree），新增 `tab` 切換面板；footer 文案簡化，help modal 重寫為「面板」分段說明。
- policy engine 從 1.0.14 升版至 1.0.15（`.project-policy.yml`、`.github/workflows/policy-check.yml` 的 `uses:`／`policy_engine_ref` 雙鎖定 SHA、四份 agent 慣例檔 `CLAUDE.md`/`AGENTS.md`/`GEMINI.md`/`.github/copilot-instructions.md` 同步、內容位元組相同）。本 repo 為 public 且未宣告 `tier`，R-21 機密掃描的 structural／credential 偵測器實際上綁定 repo visibility（public/unknown 即 FAIL），非僅 `tier: shareable` 才啟用；升版前以 1.0.15 engine 對照 PR context 實測即已 FAIL（427 structural 命中行 / 58 檔、5 credential 命中）。處理方式：(1) 對 `docs/superpowers/**`、`docs/research/**`、`openspec/changes/archive/**` 等歷史紀錄型文件，於 `.project-policy.yml` 新增 `secret_scan.allow` 白名單（改寫等同竄改決策紀錄）；(2) 對 live 內容實際去識別化——`tests/test_claude_gemma4_packaging.py`／`test_reap_codex_brokers.py`／`test_stage11_operator_cockpit.py`／`test_stage1_smoke.py` 的個人絕對路徑 fixture 改為非 `/home` 路徑（`/opt/...`），`tests/test_ops_companion_security.py` 的假 GitHub token fixture 改用不命中 `{20,}` 長度門檻的 `github_pat_` 短後綴（仍觸發受測模組的 github-token 判定規則）；`scripts/using-git-worktrees.sh` 的 `WT_ROOT` 預設值改用 `$HOME` 而非硬寫個人帳號路徑（同步更新 `openspec/specs/stage0-tooling/spec.md` 對應描述，避免 R-22 語意陳舊）；`custom-skills/bro/SKILL.md` 為現行 live skill 文件（非歷史紀錄），改用 `~/.agents/skills/bro/scripts/reply_bridge.py`，並修正對應 Python heredoc 範例改用 `os.path.expanduser` 以維持指令實際可執行。
- **本機 vLLM 對外模型名稱統一為 `vllm`**：更新 Copilot BYOK 範本與 claude-gemma4 launcher/settings，避免呼叫端繼續送出舊 checkpoint 別名。
- **README 從「專案評估」改寫為「架構與說明」文件**：移除「誠實狀態表」（完成度評分 + LOC）、「What it is / isn't」期待值校準、以及戒灌水 / 測試數強調；改以「三大支柱環繞 agent」為心智模型重構——記憶明確定位為跨 vendor 蒸餾的**經驗筆記**（非專案狀態）並附系統總覽與記憶 pipeline 兩張 mermaid；`manager`（coordinator daemon + `control` 檔案契約控制面）與 `persona`（契約 + guardrail + CI scope 檢查，enforcement 現為 shadow）各自成節；介面層（core/bot/cockpit）與橫切能力（cost/monitor/lifecycle/observability/security/deploy）改以架構角色列表呈現，不再列完成度評分。保留環境前提 / Install / 設計文件連結；所有內部引用路徑經驗證存在（符合 R-22 doc-reference gate）。
- **`/agent start` 改吃 pane id 參數**：`/agent start %pane` / `/agent startf %pane` 在呼叫端指定的既有 pane 啟動 claude-gemma4 agent（取代原本 `split-window` 切新 pane）。啟動前驗證該 pane 為 idle shell——非 shell 或被 claude/minicom 等佔用、pane id 未以 `%` 開頭、帶多個 pane id 皆拒絕並回報原因。修正先前切新 pane「不 work」、agent 未穩定常駐導致 Telegram 回覆斷線的問題。
- **同步 policy 1.0.2**：`policy_version` 1.0.1 → 1.0.2（`.paul-project.yml` + 四份 agent 檔 + `managed-by@v1.0.2`），caller `policy-check` workflow 的 `uses:` 與 `policy_engine_ref` 重新雙重釘選至 `hamanpaul/paulsha-conventions@98487868a098e22647074c677a58633ce4fa19be`，並在 agent 檔追加 R-19 / R-20（CI 測試要求與 workflow `policy_version` 同步規則）。
- **同步 policy 1.0.1**：`policy_version` 1.0.0 → 1.0.1（`.paul-project.yml` + 四份 agent 檔 + `managed-by@v1.0.1`），caller `policy-check` workflow 的 `uses:` 與 `policy_engine_ref` 重新雙重釘選至 `hamanpaul/paulsha-conventions@4ff59b6c35a46a87af3c3e641975743ee8fa0858`（含 R-17 / R-18）；agent 檔追加 R-17 / R-18 與語言規範說明

### Fixed
- 修復 operator shell 啟動與既有機器 cutover（#243）：Python resolver 以 repo `PYTHONPATH` 驗證 cortex CLI、PyYAML cost config 與 Textual cockpit 的完整 closure，並讓 repo `.venv` 優先於 system Python；standalone service scripts 共用同一 resolver。安裝提示與 README 改為 PEP 668-safe repo `.venv`，cutover 以 `--upgrade --force-reinstall` 對齊 pyproject pins；operator/plane/hippo 安裝、monitor config 寫入、legacy unit 除役及 systemd restart/settled-active gates 全部改為 fail-closed。
- operator shell 現在直接宣告 PyYAML 與 Textual runtime dependencies（#244）；fresh editable install 不再依賴外部 plane 的 transitive dependency 或 CI 額外 stage requirements 才能啟動 cost 與 cockpit。
- **cockpit WORK 清單辨識 wrapper 底下的 minicom**：`serialwrap-minicom` wrapper 啟動的 minicom 使 tmux `#{pane_current_command}` 回報 `bash`，`derive_summary` 的 minicom guard 失效、pane 標籤退回 cwd basename。改為 title 不可用的 shell pane 走 tty-based 偵測（穿透 wrapper）標為 `minicom COMx`；偵測只認 minicom binary（argv0 basename，`man minicom` 等子字串不再偽陽性）；每次 refresh 以單一 `ps -e` 掃描建 tty→label map 取代 per-pane fork（不再有多 pane 同步 `ps` 阻塞 UI 的尾風險）；`ps` 呼叫 bounded（1s timeout）且 fail-soft（timeout／decode 錯誤皆回無標籤，不冒泡 refresh 路徑）。spec `stage11-operator-cockpit` 同步新增 wrapper 偵測 requirement 與偽陽性邊界 scenario。
- cockpit JOBS 面板修正 CJK 欄位錯位與主行折行（#264 部署後實測發現）：狀態欄用 `len()` 補寬，但 `4 phase 全待裁決` 的顯示寬是 16 而非 12，整欄對不齊；主行超過面板寬度時被 Textual 折行，折出來的行不計入行預算，實際顯示的群數比算的少。改以顯示寬度（`east_asian_width`）排版，次要欄依重要性排序並在塞不下時整項丟棄（不硬切字元，免得 `paulsha-cortex` 變半個名字），欄寬依 widget 實際寬度計算。細節行維持不截斷——它帶著可貼進終端執行的命令，截了就沒用了——改為把折行成本算進預算。單筆 `needs_human` 的狀態欄改顯示「待裁決／阻塞中」，不再與次要欄的同義標籤重複佔空間。
- 修復 deploy 測試逃逸 HOME 隔離寫進真實 host，以及 `start.sh` 劫持他人 cortex instance（#285）。**問題 A**：`paths.home_root()` 原本是裸的 `Path.home()`，是 facade 中唯一沒有 `PSC_*` 覆寫點的 root，且 deploy CLI 無 `--home-dir` 參數——隔離百分之百依賴呼叫端自己記得換 `HOME`，漏一次就直接寫進真實家目錄（現場實際產生了三平面共 9 個 `demo-agent` 檔案，systemd unit 內燒著測試 fixture 專用的 `/srv/paulshaclaw`）。修法：`home_root()` 加 `PSC_HOME_ROOT` 覆寫（仿 `repo_root()` 慣例）、五個 deploy 子命令加 `--home-dir`、`tests/conftest.py` 以 session autouse fixture 把 `PSC_HOME_ROOT` 導向 pytest tmp 作為第二道防線（各 stage7 測試的 `deploy_env()` 同步顯式覆寫回自己的假 HOME，否則 subprocess 會繼承 conftest 的 tmp 而讓斷言找不到檔案）；新增反例測試 `tests/test_home_isolation.py`——其 CLI 案例刻意把 `HOME` 導向誘餌 tmp 而非保留真實值，這樣 `--home-dir` 失效時檔案落在誘餌、斷言照樣抓得到，但不會重演事故本身。**問題 B**：`scripts/start.sh` 的 `cortex_instance()` 預設 `cortex`，而 cortex 的 `install service` 會就地覆寫 `<instance>-manager.env` 的 managed keys（含 `PSC_REPO_ROOT`／`PY`）——同時裝了兩個 repo 的機器上會劫持對方的 instance，症狀是 cortex 所有 work-action 掛住且潛伏到下次重啟才爆。改為覆寫前檢查：既有 env 的 `PSC_REPO_ROOT` 指向別的 repo 時跳過 install service、印警告、改走 local fallback 並繼續啟動（不中止，沿用 #277 精神）；不改預設 instance 名，因為那會讓機器上同時存在兩個 manager。**順帶**：`restore_core_from_checkpoint()` 繞過 create-only 判準一事裁決為刻意例外（rollback 還原的是使用者自己在 checkpoint 當下的內容，不是模板 placeholder），於 docstring 與 release-contract §8.4 明確記錄並由測試守住；`ApplyInstallPlanCreateOnlyTests` 的 `if True:` 補回 `try/finally` 清理；`.test-artifacts/` 加入 `.gitignore` 並移出版控（該批測試產物於 #125 遷移刀誤入 repo，導致每次跑測試 git status 都髒）。真實家目錄的殘留產物清理指令記於 release-contract §8.8，**本 repo 不自動刪除使用者任何檔案**。
- `daemon.route_to_agent()` 的去程 `tmux send-keys` 不再是無 ack、無 queue、無重試的 fire-and-forget（#88）：改走 `paulshaclaw/core/bro_queue.py` 單一序列化出口——訊息先落地成 per-pane JSONL 佇列，send-keys 後用 `tmux capture-pane -J` 驗證文字真的出現才視為送達；沒驗到就整批保留（不越級），交由下一則訊息或 agent Stop hook（`scripts/gemma4-hooks/bro_out.py`）結束當下重試消化。實測 claude/gemma4 這類 TUI 畫面尾行恆是自己的 footer、不會以 `$`/`>` 結尾，「送前偵測 busy」不可靠，因此改採「送後驗證」而非猜測。`route_to_agent` 簽章新增 `pane_id: str | None = None`（未給時維持既有自動偵測），為 #34 的多 pane 路由預留落點。
- CI 與 `scripts/preflight-tests.sh` 補跑 `custom-skills/bro/tests/`（#90）：該目錄是 repo 內唯一不在 `tests/` 底下的測試，兩處 gate 都只跑 `tests/`，導致 reply_bridge 與 facade 的路徑漂移把關雖然寫了卻從未執行——測試綠燈只代表它沒被跑到。
- 修正 `changelog.d/` 內 19 個既有（早於本次升版 PR 即存在）不合法 fragment：18 個缺 YAML frontmatter（直接沿用手寫 CHANGELOG.md 區段格式，含 `### Changed`/`### Added`/`### Fixed` 標題與條列 `-` 前綴，`collate` 會在 `parse_fragment()` 階段就對第一個命中的檔案拋出 `FragmentError` 而擋住整個 release）、另 1 個（`48-project-policy-manifest.md`）宣告 `type: chore`（非法 type，會在 `render_section()` 階段拋錯）。逐檔依原有 `### <Section>` 標題或內容語意，改標成 `change`/`feat`/`fix` 之一（合法 type 僅 `change`/`deprecate`/`feat`/`fix`/`perf`/`refactor`/`remove`/`security`），移除多餘的 `### <Section>` 標題與條列 `-` 前綴（`render_section()`/`_bullet()` 會依 `type` 自動分節與加 bullet，原標題／前綴屬冗餘結構、非描述內容，內文文字本身逐字未動）；能從檔名數字前綴與內文自身 `#N` 對應者一併補 `issue:` frontmatter。已以 `policy_check.changelog.collate` 對 19 個 fragment 乾跑驗證可正確產出分節後的 Keep-a-Changelog 區段。
- operator shell（`scripts/start.sh` 與 `service-*.sh`）不再硬預設 repo `.venv` 的 python——改為優先挑能 `import paulsha_cortex` 的直譯器（`PSC_PYTHON` 可覆寫，預設系統 `python3`＝planes 裝在 `~/.local`），找不到 planes 時 fail-fast 給安裝指引，避免 `.venv` 缺 `paulsha_cortex`/`paulsha_hippo` 時 bot 於 `import` 崩潰、telegram readiness timeout。
- `scripts/start.sh` 不再因為「cortex manager 已經在跑」而中止啟動。實際情境：systemd user session 活著且 `cortex-manager.service` 常駐，但發動 start.sh 的非 login shell 沒有 `XDG_RUNTIME_DIR`，`systemctl --user` 便以 `Failed to connect to bus` 失敗、被判成 systemd 不可用而走 local fallback；fallback 起的第二份 manager daemon 搶不到 `~/.agents/control/manager.lock`（`manager_daemon.run_loop` 拿不到 flock 就 `return False`，靜默退出、log 為空），cockpit 前的 gate 因而判定啟動失敗 `exit 1`，cockpit / telegram / dream / cost 全被 trap 清掉。兩處各自修補：新增 `ensure_xdg_runtime_dir()` 在 `start_lock` 之前補回 `/run/user/$(id -u)`（`start_lock` 也吃這個變數，晚補會讓同一台機器出現兩個 lock 路徑而破壞 single-instance）；fallback 起 daemon 前先以 `cortex_manager_lock_is_held()`（`flock -n -E 100` 探測，以 kernel 鎖狀態為準，陳舊 lock 檔仍判為 free）與 `cortex_monitor_is_running()` 判斷該角色是否已有人承擔，是則跳過且不設對應 PID。cockpit 前的兩個 gate 抽成 `verify_cortex_fallback_alive()`，只檢查本輪 fallback 自己起的進程——PID 未設代表刻意跳過，不是啟動失敗。順帶讓 fallback monitor 不再與既有 monitor 疊起來搶同一份 state。
- **per-session 標題 surface 到 MOC / wake-up**：gemma4 標題原只在 summary 切片 body，MOC/wake-up 顯示的還是 facet 檔名（`prompts--sl-…`）。改為把 session 標題沿 atomize 鏈傳播成切片 `session_title` frontmatter（splitter→\_render\_fragment→\_read\_fragment→slice\_frontmatter），moc\_builder 與 wakeup.build\_brief 以它當 wikilink alias 顯示（`[[stem|修復 serialwrap MCU 韌體]]`，無標題時維持原檔名故不影響既有測試）。標題為自由文字，故雙重消毒：寫入 fragment/slice frontmatter 時以 `json.dumps` 包成 quoted scalar（容任意 YAML 指示字元），當 wikilink alias 時把 `|`/`]` 換全形（`alias_link` helper，moc/wakeup 共用）。
- **補完 atomize 斜線消毒（moc / wakeup）**：sanitize 還漏兩處——`moc_builder` 用 rich project（含斜線）寫 `knowledge/{project}-moc.md` → 父目錄不存在 → `FileNotFoundError` 使整個 MOC pass 失敗、wake-up 不更新；`wakeup.build_brief` 同樣以 rich project 讀 per-project MOC 與 knowledge 目錄。兩處改用 `sanitize_project_component`，並補 `_write_moc` 的 parent mkdir。補 build_mocs 斜線 project 回歸測試。
- **補完 atomize 斜線消毒 + 標題無內容處理**：(1) `pipeline._read_fragment` 仍用 `is_safe_path_component` 檢查含斜線的 rich project（如 `github.com/owner/repo`、`.codex/memories`）→ 回 None → promote 讀不到 fragment、`atomize.slices:0`、backfill 內容進不了 knowledge；改為只檢 agent/session（project 為 metadata，僅在當路徑時才消毒）。(2) `title.generate_title` 對 prompt+summary 皆空的 session 不再打 gemma4（會回「由於您尚未提供…」抱怨被當標題存），改回中性 `(無內容)`。補一個 split→promote→knowledge 整鏈回歸測試擋此類遺漏。
- **修正 per-session 標題 gemma4 可達性誤判**：`title._gemma4_reachable()` 原硬寫檢查 `127.0.0.1:8001`（該處無服務），導致即使 gemma4 上線（upstream `192.0.2.10:8001` / 本機 proxy `127.0.0.1:18080`）標題仍全走 fallback。改為解析 `PSC_CLAUDE_GEMMA4_UPSTREAM_URL`（與 `claude-gemma4-proxy` 同預設）檢查真實 upstream host:port。實測產出真標題「修復 serialwrap MCU 韌體」（20 字、source=gemma4）。
- **cockpit TUI 退出路徑與 help modal guard 補強（#9 / #11 review follow-up）**：`q` / `Ctrl+Q` 保留單一路徑，不再因 app `BINDINGS` 與 `on_key` 重複 dispatch 觸發兩次 `exit()`；help modal 開啟期間會攔下 `c` / `Enter` / `q` / `Ctrl+Q` 等背景操作，關閉時再補跑一次 light refresh，避免 modal 期間錯過 tick 後最長 stale 30 秒。
- **work list 選取/高亮保持一致（#10 review follow-up）**：`ListView` 的 highlight 與 `CockpitState.selected_pane` 持續同步；若誤把 highlight 落到 `[ACTIVE]` 列，游標會回到原本選取的 candidate，而不是固定跳回第一個候選；pane refresh 重新排序時，只要原本選取的 pane 還在，選取就會依 pane id 保留下來，右側 detail / preview 也維持對齊。
- **OOM 啟動鏈加固（#82，F1–F10 + review follow-up）**：`start.sh` 新增 singleton lock、dream 首輪延後與 monitor/telegram/cockpit 啟動 stagger；monitor socket 改成先探測 live/stale 再決定是否接管，watch 範圍收斂為 project root 非遞迴 + git control paths、補 HEAD lockfile rename 偵測與 timeout 視為 live 的保守拒絕；MOC index 改分批寫入並重用單次 lifecycle events、wake-up brief 補 frontmatter 64KB 上限/`stat()` fail-open/剩餘 budget 讀取夾限、atomizer inbox oversize skip 改為首輪記錄後靜默略過重跑；Claude/Codex 本地成本掃描補 64MB/mtime 邊界；dream 排程與 wrapper 釘死 `--promoter identity`，`claude-gemma4` 預設加上 3GB Node heap cap。
- **cockpit TUI 即時更新 + 工作摘要修正**：(1) cockpit 先前只在啟動時抓一次 pane 快照、之後僅在按 Enter（swap）才重載，新開/改名的 pane 不會出現；改為每 `REFRESH_INTERVAL_SECONDS`(30s) 定時重抓 pane 清單；且**清單內容（標籤＋選取游標）沒變就不重建 ListView**，idle 重抓不會閃爍（detail/preview 仍每輪更新）。每輪 bounded——一次 `list-panes` + 僅對無標題 minicom pane 跑短 timeout 的 `ps`，preview 只抓選取中的 pane（與 footer 那次無邊界掃描當機相反，刻意維持小而固定）。(2) 工作摘要先前只用 `pane_title`，minicom 不設標題故一片空白；新增 `derive_summary` fallback：無標題的 minicom 從其 argv（`-C …/mini_COM<N>_…`／`-D <device>`）解析出 `minicom COM0`/`COM1`，其他無標題 pane 顯示 `[command]`。
- **footer cpt 改顯示 plan 用量百分比**：copilot 帳號改讀 GitHub Copilot plan-quota endpoint（`/copilot_internal/user` 的 `quota_snapshots.premium_interactions`，與 Copilot CLI statusline 同源），footer 顯示 `haman:21%`，business/enterprise 無上限顯示 `arc:∞`。單次便宜 HTTP GET、**不掃任何本地 log**，取代先前從 `events.jsonl` 累加 AIU/premium 計數的作法（計數路徑保留為離線後備）。
- **防止 footer 掃描拖垮 WSL（OOM 當機）**：tmux footer 改以 `--no-refresh` 純讀快取（不在每次 `#()` render 重建 snapshot）；snapshot 由 `start.sh` 中隨生命週期收束的 cost refresh loop 節流重建（`PSC_COST_REFRESH_DISABLED=1` 可停）。`events.jsonl` 後備掃描加上邊界：依 mtime 跳過目標月份以前的舊檔（先前 3.3GB、單檔上看 442MB 的歸檔全部跳過）、單檔超過 64MB 直接略過——即使後備路徑被觸發也不會 OOM。
- **footer 長度被裁切**：`apply_stage8_footer` 設定 `status-right-length 200`（tmux 預設 40 會把 footer 從中間切掉，如 `cc~ 5h:82%`）。
- **footer cdx 數值（codex 5h/weekly）終於顯示**：codex 的可信額度改讀本地最新 session 的 `payload.rate_limits`（network endpoint 常回 403），並修正兩個解析錯誤——auth token 在 `tokens.{access_token,account_id}` 巢狀層（auth_mode=chatgpt），本地 token 統計在 `info.total_token_usage.total_tokens`。已重置的視窗（`resets_at` 過期）會略過而非顯示過時值。（cc 仍需 statusline sidecar writer 才有 trusted 來源；arc 需真實 org/token。）
- **測試不再污染 live footer**：`tests/test_start_sh.py` 的 `_run_lifecycle_test` 改為隔離 tmux（fake `tmux` 上 PATH + 私有 `TMUX` socket），避免在 tmux session 內跑 `pytest tests/` 時，真實 `start.sh` 的 `apply_stage8_footer` 覆蓋使用者的 `status-right`。
- **bro 回覆 off-by-one**：`bro_out` Stop hook 先前抓「transcript 最後一則 assistant 文字」，但當下這輪的 assistant 記錄常還沒寫入 transcript，使 Telegram 收到「前一次的回覆」。改為擷取「最後一筆 user 記錄之後」的 assistant 文字（即本輪回覆），尚未 flush 時短暫輪詢等待（`current_turn_reply` + poll）。
- **claude-gemma4 skill 鏡像支援「容器目錄」攤平**：launcher 先前把 `~/.agents/skills/<容器>`（如 superpowers，真正的 skill 在子層）整包鏡像成單一 `skills/<容器>`，因頂層無 `SKILL.md` 無法被 Claude Code 載入 → gem「找不到」brainstorming 等 superpowers skill。改為偵測無頂層 `SKILL.md` 的容器，把其下每個含 `SKILL.md` 的子 skill 攤平成扁平 user skill（同名跳過）。
