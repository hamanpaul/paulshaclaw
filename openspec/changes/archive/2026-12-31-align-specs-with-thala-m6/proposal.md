## Why

Thala M6 之後，四份 active spec 仍要求已不存在的行為：`manager-control-plane` 描述 cortex 的檔案契約，`stage7` 要求部署清單包含 manager 範本（現行測試卻禁止），`stage11-operator-cockpit` 的 JOBS 條文仍讀 manager status，`stage8-cost-footer` 仍允許以 token 數估算額度（#408 已移除）。照著實作會把退役的程式加回來。

## What Changes

- **BREAKING** 退役 `manager-control-plane`，共 17 條需求。仍有效的長回覆分段與 `/manager` 行為改列 `stage1-core-runtime`。
- `stage7`：移除 manager systemd 範本需求。
- `stage11-operator-cockpit`：移除 4 條 cortex 版 JOBS 需求，改寫為讀 Thala 的 2 條；收合標題對齊現況。
- `stage8-cost-footer`：移除 Codex、Claude Code 的估算，補上觀測時間規則與 Thala 週額度來源。
- 只讓規格追上已實作並有測試的行為，不改程式。

## Capabilities

### Retired Capabilities

- `manager-control-plane`

### Modified Capabilities

- `stage1-core-runtime`
- `stage7`
- `stage8-cost-footer`
- `stage11-operator-cockpit`

## Impact

- 規格：上列五項。
- 既有驗證：`tests/test_cockpit_thala_jobs.py`、`tests/test_cockpit_jobs_ux.py`、`tests/test_cost_observation_sources.py`、`tests/test_stage8_cost.py`、`tests/test_stage7_deploy_three_plane.py`、`tests/test_m6_write_entrypoints_disabled.py`、`tests/test_truthful_status_projection.py`。
