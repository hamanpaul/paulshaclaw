## Why

最後 6 個舊提案都已沒有要做的工作，但其中 4 個的功能早已上線，需求卻從未寫進現行規格。直接封存會讓這些行為沒有規格可依。

## What Changes

- `deploy-testpilot-case`：已完成，原樣封存並建立 `deploy-testpilot` 規格。
- 封存下列 3 個，已實作且有測試的需求併入現行規格：
  - `deploy-template-packaging`：5 條需求併入 `stage7`。
  - `launcher-anywhere-startup-v2`：wheel 內容、`--no-cockpit` 與不依賴 repo 三條併入 `stage7` 與 `stage1-core-runtime`。重用 Cortex manager 的需求已隨 Thala M6 失效，不保留。
  - `p0-bot-exception-isolation`：#196 已完成並關閉。兩條需求併入 `stage1-core-runtime`，重啟條文同時涵蓋 `psc` 與 `scripts/start.sh`。
- 封存下列 2 個，不套用 delta：
  - `paulshiabro-chat-api-model`：直接呼叫模型 API 的聊天後端已移除，改由 `agent-conversation-routing` 把訊息送到 agent。
  - `p0-deident-mechanism`：#201 Stage A 已完成。公開內容改由上游 policy 引擎的 R-21 掃描，取代原定的自製驗證器（#270 的裁決）。寫入時的警告 hook 沒有實作；改寫 git 歷史已裁決不做（#265）。

只動規格，不改程式。

## Capabilities

### New Capabilities

- `deploy-testpilot`

### Modified Capabilities

- `stage1-core-runtime`
- `stage7`

## Impact

- 規格：上列三項。
- 既有驗證：`tests/test_deploy_template_packaging.py`、`tests/test_launcher_cli.py`、`tests/test_launcher_services.py`、`tests/test_telegram_listener.py`、`testpilot/tests/`。
