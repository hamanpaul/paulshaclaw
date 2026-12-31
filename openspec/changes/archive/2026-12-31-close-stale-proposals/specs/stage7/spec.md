## ADDED Requirements

### Requirement: 常駐 unit 的自動重啟設定
Stage 7 部署的 telegram 與 cost user unit SHALL 設定 `Restart=on-failure`、`RestartSec=10`、`StartLimitIntervalSec=300`、`StartLimitBurst=5` 與 `KillMode=control-group`，並以執行部署的 Python 直譯器啟動 `paulshaclaw.launcher.services`。除 `ExecStart` 外，unit MUST NOT 寫死家目錄。

#### Scenario: 安裝後的 unit 帶有重啟與防風暴設定
- **WHEN** 操作者以 instance `demo-agent` 執行 `install --apply`
- **THEN** `demo-agent-telegram.service` MUST 含上述五項設定，且 `ExecStart` MUST 指向該直譯器的 `-m paulshaclaw.launcher.services telegram`

#### Scenario: linger 只啟用一次
- **WHEN** 操作者連續執行兩次 `install --apply`
- **THEN** 兩次都 MUST 成功，且 `loginctl enable-linger` 只在第一次執行

### Requirement: 部署驗證指出缺少的檔案與鍵
`install --verify` SHALL 檢查必要的 unit、env、secret、state 檔與鍵是否存在。缺少任何一項時 MUST 以非零碼結束並指名該檔或該鍵，且輸出 MUST NOT 包含鍵的值。

#### Scenario: 缺檔或缺鍵
- **WHEN** 必要的 unit 或 env 檔不存在，或檔案存在但缺少必要的鍵
- **THEN** 驗證 MUST 失敗並列出檔名與鍵名，且 MUST NOT 印出任何值

#### Scenario: 沒有 systemd user session
- **WHEN** 主機沒有 `systemd-analyze` 或 systemd user session
- **THEN** unit 檢查 MUST 回報 `on-host-only`，不得宣稱已通過
