# Telegram 對接 Codex

在 Telegram 以 `/status` 找出執行 Codex 的 tmux pane，再傳 `/agent attach %16`（請替換編號）。以一般訊息測試。回覆舊訊息會優先採用原訊息的 pane 對應。listener 重啟後需重新 attach。

Codex CLI 0.180 的收件檢查會辨識淡色空白輸入列，遇到指定的年度回顧選單只按 Escape。其他選單、執行中或已有草稿時保留佇列。整段貼上後核對續行縮排，以 Codex history 新增的完整原文確認提交。提示內指定 bro skill、來源使用者與 pane。bot 回應「…」只表示已確認提交。

若長文折行、不同主題或版本使畫面無法辨識，先檢查輸入列。按下 Enter 前已記錄 history 的讀取位置。確認逾時後只再查紀錄，避免重貼。應讓 listener 與 Codex 使用相同的 CODEX_HOME 並開啟 history。舊版積壓需人工核對，不會自動重送。listener 每輪輪詢會檢查仍 attach 的 Codex 佇列。

實機驗收需由已登入的 Telegram 用戶端逐輪送出唯一編號。逐筆比對 listener 收件、Codex 原文提交、bro 的 reply_bridge.py 指定來源呼叫及用戶端收到的回覆。重複、漏回、只有輸入框回顯或只看到 API 成功都不能計入。
