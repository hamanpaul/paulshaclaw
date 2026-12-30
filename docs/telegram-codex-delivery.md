# Telegram 對接 Codex

在 Telegram 以 `/status` 找出執行 Codex 的 tmux pane（清單列出 agent 名稱、目錄名稱、pane ID 與位置，已 attach 的會標示），再傳 `/agent attach %16`（請替換編號）。以一般訊息測試。回覆舊訊息會優先採用原訊息的 pane 對應。

目標規則（#410）：已 attach 時一般訊息只送到該 pane；沒有 attach 且偵測到多個 agent 時不自動選，訊息不送出，改回覆候選清單與 attach 指令；只有一個 agent 時維持自動使用。候選清單與自動選取、`/agent stop`、`/agent status`、`/status` 及送字前檢查共用同一份清單：啟動指令符合，或 cockpit 的前景 agent 辨識認得出來（Claude、Codex 等），兩者取聯集、依 pane 去重，並排除 cockpit 自己的 pane。`/agent start`（或 `startf`）成功後，該 pane 視為已 attach 並保存；指定的 pane 已在跑 agent 時（`already_running`）同樣處理，其他 agent 存在時一般訊息仍送往該 pane。啟動指令送出後有 60 秒寬限（`ATTACH_START_GRACE_SECONDS`）：期間 pane 仍是 shell、agent 尚未被辨認時，attach 只標示「啟動中」，清理迴圈與一般訊息都不會把它標成失效；訊息暫不送出也不排隊，`/agent stop` 也不會送出 `exit`。agent 出現後寬限即結束；寬限期過仍沒有 agent 才失效。attach 對象（pane ID 與 pane PID）存在 `agent-attach.json`，listener 重啟後沿用。pane 消失、退回 shell，或 pane ID 被重用（PID 對不上）時 attach 即失效，之後須重新 attach，不會改送到其他 agent。每次送字前都會再確認目標仍是同一個 pane 且有 agent 在跑；否則不送、不排入佇列，並說明原因。`/agent stop` 有 attach 時只停該 pane。

Codex CLI 0.180 的收件檢查會辨識淡色空白輸入列，遇到指定的年度回顧選單只按 Escape。其他選單、執行中或已有草稿時保留佇列。整段貼上後核對續行縮排，以 Codex history 新增的完整原文確認提交。提示內指定 bro skill、來源使用者與 pane。bot 回應「…」只表示已確認提交。

若長文折行、不同主題或版本使畫面無法辨識，先檢查輸入列。按下 Enter 前已記錄 history 的讀取位置。確認逾時後只再查紀錄，避免重貼。應讓 listener 與 Codex 使用相同的 CODEX_HOME 並開啟 history。舊版積壓需人工核對，不會自動重送。listener 每輪輪詢會檢查仍 attach 的 Codex 佇列。佇列每筆訊息記錄入列時的 pane PID；一般送出、Codex 投遞、閒置補送與 agent 的 Stop hook 在實際送字前都比對目前 PID，不符（pane ID 被重用）或沒有紀錄（舊格式）的訊息一律不送。Stop hook 遇到這類訊息只停下、不移除；移除與告知由 daemon 與 listener 共用的同一個函式執行，listener 每輪告知一次筆數，告知不含訊息內容。

實機驗收需由已登入的 Telegram 用戶端逐輪送出唯一編號。逐筆比對 listener 收件、Codex 原文提交、bro 的 reply_bridge.py 指定來源呼叫及用戶端收到的回覆。重複、漏回、只有輸入框回顯或只看到 API 成功都不能計入。
