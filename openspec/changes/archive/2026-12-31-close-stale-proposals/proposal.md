## Why

5 個舊提案長期停在未完成，但對應的工作早已完成、移走或被取代。其中兩個照原樣套用，還會把現行規格改回舊版。

## What Changes

- 移除 `stage1-telegram-service-lifecycle-v2` 與 `stage11-multi-session-pane-listing-v2`：內容與已封存的 `2026-04-30-stage1-telegram-service-lifecycle`、`2026-04-28-stage11-multi-session-pane-listing` 相同，差別只在 `tasks.md` 的勾選被清空，以及 Telegram 那份少了一段驗證註記；功能都已實作，現行規格也比它們新。
- 封存 `cockpit-jobs-recent-done-history`：#369 已完成並關閉；JOBS 改讀 Thala 後，相關程式已於 #395 移除。
- 封存 `g5-hook-install`，不套用 delta：#128 已完成並關閉。hook 由 `paulsha-hippo` 的 `hippo install hooks` 安裝，`hippo doctor` 會比對建置紀錄並回報不一致。
- 封存 `g3-systemd-services`，不套用原 delta：#126 已完成並關閉。
  - 已實作且有測試的部分（重啟設定、linger、部署驗證）改寫後併入 `stage7`。
  - 不再進行：manager 服務已退役；dream 服務由 `hippo install service` 管理；四服務逐一切換與冷啟動驗證，已由 `psc` 啟動入口（#288）取代。

只動規格，不改程式。

## Capabilities

### Modified Capabilities

- `stage7`

## Impact

- 規格：`stage7` 新增 2 條需求。
- 既有驗證：`tests/test_stage7_deploy_install.py`、`tests/test_stage7_deploy_three_plane.py`。
