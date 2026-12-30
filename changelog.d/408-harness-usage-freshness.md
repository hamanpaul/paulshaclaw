---
type: fix
scope: cost
issue: 408
---
- cockpit 與 footer 的 harness 用量改用觀測時間判斷新舊：Codex 本機來源只讀 session 檔尾端，並以 token_count 紀錄的時間戳取最新一筆（不再以檔案修改時間代表）；Claude sidecar 每個視窗帶 `observed_at`。超過 30 分鐘標為舊值並顯示多久以前，超過 6 小時顯示 `--`，carry_forward 同樣受 6 小時限制。
- 重置時間已過且之後沒有新觀測時顯示「已重置待更新」，不再推定為 0%；Codex 網路備援依視窗長度分類，只有週額度也能成立。
- 新增 Thala `runtime_status.subscription_quotas` 作為 Claude、Codex、agy 週額度的另一來源（已用 = 100 − `weekly_remaining_pct`），與本機來源比較觀測時間後採較新者；Thala 不可用或欄位缺漏時不影響其他來源。
- 移除以 `tokens // 10000` 換算百分比的估算；`python -m paulshaclaw.cost` 在 Claude sidecar 不存在時說明原因與設定方式。
