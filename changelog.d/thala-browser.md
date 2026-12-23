---
type: feat
---
- cockpit 按 `m` 改開全畫面的 Thala 瀏覽器（取代原本的狀態摘要卡）：一棵樹、展開才查詢，enter 看唯讀全文、`r` 重查該節點、esc 返回。目前有「執行環境」（`runtime_status`）與「診斷」（`doctor`）兩節，未知欄位照樣列出；monitor 不計算、固定回 0 的兩個診斷欄位標示「未計算」。
- `PSC_THALA_CONSUMER_SOCKET` 與 `THALA_HOST_ROOT` 都沒設時，若 `$XDG_RUNTIME_DIR/thala-default/consumer/monitor.sock`（同 UID 直接部署的標準位置）存在就直接使用。
- 修正 cockpit：WORK 清單重建中途失敗時，之後的刷新會重試，不再停在舊清單。
