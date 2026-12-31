## REMOVED Requirements

### Requirement: complete_tick 輪詢完成並寫 completion manifest
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: 釋放判定採 exit-code 主導且 shadow gate 僅觀測
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: reconciliation、冪等與 per-job 例外隔離
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。
