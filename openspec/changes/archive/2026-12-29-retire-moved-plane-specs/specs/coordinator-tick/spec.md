## REMOVED Requirements

### Requirement: run_tick 跑 fanout→complete，idle 只擋 fanout
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: 同一 slice 不被重複派工（冪等）
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: fanout 失敗不連累 complete
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。
