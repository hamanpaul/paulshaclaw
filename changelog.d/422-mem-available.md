---
type: fix
scope: cockpit
issue: 422
---
Mem 的用量與百分比改依 `MemAvailable` 計算，系統快取不再算成已使用，與 Telegram 記憶體告警的標準一致。
