## Why

Thala M6（WP-C6～C10）移除了 `paulsha-cortex` 依賴、`psc coordinator|deck|monitor` 轉發與所有派工寫入入口，但三份 active spec 仍以 MUST 要求它們存在。照 spec 實作會把舊依賴或轉發加回來，並被現行的依賴閉包與 import 面檢查擋下。

## What Changes

- **BREAKING** 退役 `cortex-consumer`：主 repo 不再依賴、import、安裝或啟動 `paulsha-cortex`，七項需求全數移除。
- `psc-cli-entry`：`psc coordinator|deck|monitor` 由轉發改為只印退役指引（exit code 2）；補上 `psc` 不帶參數等同 `paulshaclaw up`。
- `stage1-core-runtime`：`/dispatch <task_id>` 一律回停用訊息；移除 coordinator seam 與 backend 選擇；`scripts/start.sh` 不再啟動 monitor。
- 只讓規格追上 M6 已實作並有測試的行為，不改程式。

## Capabilities

### Retired Capabilities
- `cortex-consumer`：依賴對象已退役。

### Modified Capabilities
- `psc-cli-entry`
- `stage1-core-runtime`

## Impact

- 規格：上列三項。
- 既有驗證：`tests/test_runtime_dependency_packaging.py`、`tests/test_psc_cli_shim.py`、`tests/test_m6_write_entrypoints_disabled.py`、`tests/test_m6_no_legacy_orchestration_entrypoints.py`、`tests/test_telegram_listener.py`、`tests/test_stage1_smoke.py`、`scripts/check_import_surface.py`。
- 非目標：其他仍描述舊治理平面的 spec（例如 `manager-control-plane`、`stage11-operator-cockpit` 的 JOBS 段落、`coordinator-*`、`deck-*`），以及 Thala consumer 自己的 capability spec，另開 change 處理。
