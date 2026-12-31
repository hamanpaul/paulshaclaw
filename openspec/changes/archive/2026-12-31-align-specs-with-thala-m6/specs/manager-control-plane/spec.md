## REMOVED Requirements

### Requirement: Control-plane file contract root and layout
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Request submission is atomic and uniquely identified
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Daemon writes an idempotent done record per request
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Status rollup is the sole frontend observation source
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Manager daemon drains requests each round
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Manager daemon runs a periodic idle-gated tick
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Single-instance daemon lock
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: A single request failure never topples the loop
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Daemon mounted via start.sh loop replacing the timer
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Headless dispatch preserves existing safety gates
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Frontend controller client never imports coordinator
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Degraded read on missing or stale status
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Cockpit exposes manager status and tick bindings
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: `m` 改開 Thala 瀏覽器、`t` 只顯示停用訊息，見 `stage11-operator-cockpit` 的「JOBS panel shows Thala claims」。

### Requirement: paulshiabro exposes /manager command
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: `/manager status` 改查 Thala，`/manager tick` 只回停用訊息，見 `stage1-core-runtime` 的「Manager command is read-only」。

### Requirement: dispatch request 型別
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: held backlog 可見性
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Operator summaries preserve uncertainty and decision evidence
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 長回覆分段改列 `stage1-core-runtime` 的「Long Telegram replies are split without losing text」；其餘情境的資料來源已不存在。
