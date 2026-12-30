---
type: fix
scope: bot
issue: 410
---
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
