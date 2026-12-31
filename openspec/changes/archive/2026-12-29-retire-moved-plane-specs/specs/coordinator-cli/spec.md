## REMOVED Requirements

### Requirement: Job registry 持久化、確定性 job_id 且 corrupt fail-closed
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: 副作用 seam 為 Protocol 且真實作鏡射既有零件
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Dispatcher 建 worktree、送命令、記 job 並可並行
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Coordinator CLI 提供 dispatch/jobs/stat 且 main(argv) 可注入測試
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: Autonomy frontmatter 解析預設 HOLD 且支援 depends_on
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: scan_specs 確定性掃描 spec 目錄
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: depends_on 循環相依偵測並 refuse
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: ready_units 三條件就緒判定且 is_satisfied 可注入
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: fan-out reuse Phase 2 Dispatcher 派出就緒集
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: CLI 提供 ready/fanout 子命令且 main(argv) 可注入
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: 派工指令攜帶 persona 契約（強制點 ①）
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: fan-out 派出真契約指令而非佔位
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: CLI `complete` 子命令觸發完成側 tick
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: CLI `tick` 子命令觸發完整 manager tick
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: tick/fanout 支援 --allow-unsafe 與 --model
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。

### Requirement: --allow-unsafe fail-closed 綁定就緒集大小
**Reason**: 舊治理平面已隨 `paulsha-cortex` 於 Thala M6 退役，主 repo 沒有對應程式。
**Migration**: 編排改由 `paulsha-thala` 負責，主 repo 只經唯讀 consumer socket 查詢狀態（`paulshaclaw/thala/`）。
