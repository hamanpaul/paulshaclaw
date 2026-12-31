# 使用說明

啟動與停止見[安裝與啟動](install.md)，用量數字的來源見[用量 footer](cost-footer.md)。

## Cockpit

| 按鍵 | 作用 |
|---|---|
| 雙擊或 enter | 把選中的 pane 換到面前；單擊只移動游標 |
| `m` | 開啟全畫面 Thala 瀏覽器 |
| `j` | 收合或展開 JOBS |
| `c` | 回 cockpit |
| `?`、`q` | 按鍵說明、離開 |
| `t` | 已停用，只顯示停用訊息 |

### JOBS

- 未結案 claim 依 repo 分群。群標題列出 project 名稱與未結案數，有待回答、需處理、執行中時一併列出。
- 同名 project 來自不同 owner 時，標題用完整 `owner/name`；只有一個 repo 時不畫 repo 層。
- 同一 repo 內，同一 issue 有兩張以上未結案才另成 issue 群（標題是 `#編號` 與張數），其餘直接列在 repo 之下。
- 單張的列尾優先顯示 `#編號`，再顯示未分群時的 project 和分支。issue 群內只顯示分支，窄面板優先保留推導時間。
- 各群依其中最優先的 claim 排序。
- 最近結案（至多 50 件，新到舊）收成一個預設收合的群，展開後同樣依 repo、issue 分群。
- 展開 claim 可看每個 job 的 stage、persona 與模型。

### Thala 瀏覽器（`m`）

一棵樹，展開才查詢。enter 看全文，`r` 重查該節點，esc 返回。JOBS 的游標停在某個 claim 上時，會直接開到該 claim。

| 節 | 內容 |
|---|---|
| 執行環境 | `runtime_status` |
| 診斷 | `doctor`。monitor 不計算的欄位標示「未計算」 |
| 待回答 | decision queue |
| 未結案 claim、已結案 claim | 已結案的列出全部，每頁 100 件 |
| 資料表 | Thala 的所有資料表與筆數 |

- 診斷節第一列會列出 monitor 不做的資料完整性檢查：state witness、未經 store 的變更、稽核觸發器、ops 簽收、break-glass、merge queue 內已結案的 claim。這些要用 Thala 的 `doctor` 指令查。
- 展開 claim 可看所有欄位與它的每次 job attempt，再展開 job 看輸入、結果、用量與選模紀錄。job 載入後，該列最前面是 completed 或失敗類別與結束碼。
- 展開一張資料表看最新的列，「載入更舊」往前翻，展開一列看所有欄位。NULL 顯示為 `NULL`；有值但 Thala 沒有傳回的標示「未提供」。
- claim 與每次 job attempt 底下也各有一個「資料表」，只列屬於它的資料列：依欄名找出所有帶 `claim_id`（或 `job_id` 加 `attempt`，含 `origin_job_id` 這類帶前綴的）的表，再加上以其他識別碼關聯的規格、預算帳、決定時間、worktree 事件等。沒有資料的表不列。
- 資料表需要 Thala 支援唯讀查詢 `tables` 與 `table_rows`（v0.0.2 起，協定仍為 3）。較舊的 Thala 在這些節點顯示「此版 Thala 不支援資料表查詢，或查詢失敗」，claim 底下只列得出回覆提到的 job，其他各節不受影響。

### Work Panes

前景的 Claude、Codex、Copilot、pi 與 agy 會顯示 `[agent] 任務標題`；沒有可用標題時顯示 `[agent] 工作目錄`。shell／Node wrapper 透過同一 tty 的前景 process group 辨識，背景 agent 不會把一般 pane 誤標。每次 refresh 與 minicom 共用一次有 timeout 的行程掃描；查詢失敗時保留既有摘要與直接回報的 agent 名稱，不讀取 pane 內容或私人任務紀錄。

## Telegram

| 指令 | 作用 |
|---|---|
| `/status` | 列出 agent 名稱、目錄名稱、pane ID 與位置 |
| `/agent start\|startf\|attach\|detach\|stop\|status` | 管理要對話的 agent |
| `/dispatch %<pane> <訊息>` | 送訊息到指定的 tmux pane |
| `/manager status` | 查 Thala：open claim 數、待回答、需處理、執行中的 job |
| `/tmate` | 管理 tmate 遠端連線 |

`/manager tick` 與 `/dispatch <task_id>` 已停用；送件與決策請直接操作 Thala。

### 一般訊息送給誰

- 只送到確認仍是同一個 pane 且有 agent 在跑的目標。
- agent 清單取啟動指令符合與 cockpit 前景辨識（Claude、Codex 等）的聯集，自動選取、`/agent stop`／`status`、`/status` 與送字前檢查共用同一份清單。
- 偵測到多個 agent 且未 attach 時不自動選，回覆候選清單與 `/agent attach %N`。
- `/agent start` 成功後該 pane 即 attach；指定的 pane 已在跑 agent 時同樣 attach 並保存。
- 送出啟動指令後有 60 秒寬限，期間 agent 尚未出現（pane 仍是 shell）不視為失效，訊息暫不送出也不排隊，agent 就緒後照常送；寬限期過仍沒有 agent 才標示失效。
- attach 對象（pane ID 與 pane PID）存於 `agent-attach.json`，重啟後沿用；失效後不改送其他 agent，需重新 attach。
- `/agent stop` 有 attach 時只停該 pane。
- 佇列訊息記錄入列時的 pane PID，PID 不符或無紀錄的訊息不送，並由 listener 告知移除筆數。

對接 Codex 的細節見 [telegram-codex-delivery](telegram-codex-delivery.md)。

## 主動告警

掛在 bot listener 既有的 polling 迴圈，bot 沒啟動就不會告警；只通知，不做容量治理。

| 告警 | 條件 | 設定 |
|---|---|---|
| 回覆佇列積壓 | 超過 600 秒未消化 | `PSC_BRO_QUEUE_ALERT_THRESHOLD_SECONDS` |
| 記憶體不足 | `MemAvailable` 低於 3072 MB，附 RSS 用量前幾名；回到 4096 MB 以上送恢復通知 | `PSC_MEM_ALERT_LOW_MB`、`PSC_MEM_ALERT_RECOVER_MB`；`PSC_MEM_ALERT_DISABLED=1` 關閉 |
| 磁碟空間不足 | 每 20 分鐘檢查 `/`，低於 100／50 GiB 分級通知，回到 120 GiB 解除 | `PSC_SPACE_WARN_GB`、`PSC_SPACE_CRITICAL_GB`、`PSC_SPACE_RECOVER_GB`；`PSC_SPACE_DISABLED=1` 停用 |

磁碟監控的掃描範圍、清理建議與其他環境變數見 [space-monitor](ops/space-monitor.md)。它不會自動刪除任何東西。

## 已退役的指令

- `psc coordinator`、`psc deck`、`psc monitor`：隨舊治理平面退役，只印替代做法。
- `psc memory`：記憶功能已移到 [paulsha-hippo](https://github.com/hamanpaul/paulsha-hippo)，只印指引。
