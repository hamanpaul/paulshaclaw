# stage7 Specification

## Purpose

Stage 7 SHALL 建立三分部署 baseline，將部署物拆成 `core`、`state`、`secret` 三個 plane，並以最小可驗證流程提供 `install` / `upgrade` / `uninstall` 命令骨架、template rename 規則、state/secret 權限檢查、secret install 互動步驟，以及 rollback 檢查點與還原策略。

## Requirements

### Requirement: 三分部署命令骨架

Stage 7 MUST 提供 `install`、`upgrade`、`uninstall` 三個命令骨架。每個命令 MUST 產生可檢查的部署 plan，至少包含：`command`、`instance_name`、`root_dir`、`templates`、`steps`、`rollback_checkpoints`、`rollback_actions`。  
`upgrade` 與 `uninstall` MUST 明確標示 `preserve-state` 與 `preserve-secret`，避免覆寫或刪除非 core plane。

#### Scenario: CLI 可輸出 install/upgrade/uninstall plan

- **WHEN** 操作者執行 `python3 -m paulshaclaw.deploy install --instance demo-agent --root-dir /tmp/demo`、`upgrade` 與 `uninstall`
- **THEN** 每個命令 MUST 成功輸出 JSON plan，且 plan 內 MUST 包含 templates 與 rollback checkpoints

### Requirement: Template 檔清單與 rename 規則

Stage 7 MUST 維護三分部署 template 清單，至少覆蓋：
- core systemd unit
- core env
- Telegram systemd unit
- Telegram runtime env
- state config
- secret bootstrap env
- Telegram secret env

Template rename 規則 MUST 支援 `__INSTANCE__` 取代為實例名，且 MUST 移除 `.tmpl` 後綴，讓目標檔名可直接落到部署目錄。Telegram systemd unit 的目標檔名 MUST 使用 `<instance>-telegram.service`，以便獨立 restart bot listener 而不重啟 core service。

#### Scenario: template 資產涵蓋 core/state/secret 與 Telegram service

- **WHEN** 操作者執行 `python3 -m unittest tests.test_stage7_deploy_three_plane.TemplateMappingTests -v`
- **THEN** 測試 MUST 驗證 template 清單至少含七個檔案、plane 集合為 `core/state/secret`，且每個 template 實體檔案存在

#### Scenario: rename 規則可產生最終目標檔名

- **WHEN** 操作者以 `core/systemd/__INSTANCE__.service.tmpl` 套用 instance `demo-agent`
- **THEN** 目標路徑 MUST 轉成 `core/systemd/demo-agent.service`

#### Scenario: Telegram unit rename 規則產生獨立 service 名稱

- **WHEN** 操作者以 `core/systemd/__INSTANCE__-telegram.service.tmpl` 套用 instance `demo-agent`
- **THEN** 目標路徑 MUST 轉成 `core/systemd/demo-agent-telegram.service`

### Requirement: state 與 secret 權限檢查

Stage 7 MUST 對 `state` 與 `secret` plane 提供 fail-closed 權限檢查。  
`state` plane MUST 拒絕 group writable 與任何 other 權限。  
`secret` plane MUST 僅允許 owner 權限，基線為 `0700/0600`。

#### Scenario: 不安全權限會被拒絕

- **WHEN** 操作者驗證 `state=0777` 或 `secret=0750`
- **THEN** 檢查結果 MUST 回傳 `allowed=false`，且 reason MUST 指出對應 plane 與拒絕原因

#### Scenario: 安全權限可通過

- **WHEN** 操作者驗證 `state=0750` 與 `secret=0700`
- **THEN** 檢查結果 MUST 回傳 `allowed=true`

### Requirement: secret install 互動步驟

Stage 7 MUST 定義最小可驗證的 secret install 互動流程，至少包含：
- 輸入 secret 來源（私有 repo 或離線封裝）
- 確認 secret plane 目標目錄
- 確認將以 `0700/0600` 權限建立

流程完成後 MUST 回傳 `secret-preflight` 與 `secret-installed` 兩個 checkpoint。若未確認權限，流程 MUST 拒絕繼續。

#### Scenario: 未確認權限時 secret install 失敗

- **WHEN** 操作者提供 `permission_ack=no`
- **THEN** 流程 MUST 拋出錯誤並指出需確認 `0700/0600` 權限

#### Scenario: 私有 repo secret install 產生 checkpoint 摘要

- **WHEN** 操作者提供私有 repo source、目標路徑與 `permission_ack=yes`
- **THEN** 回傳摘要 MUST 包含 `source_kind=private-repo`、`plane=secret`、`secret-preflight` 與 `secret-installed`

### Requirement: rollback 還原策略與檢查點

Stage 7 MUST 為 `install`、`upgrade`、`uninstall` 三個命令定義 rollback checkpoint 與 restore 動作。  
`install` MUST 包含至少 `pre-install`、`post-core-render`、`post-state-init`、`post-secret-install`。  
`upgrade` MUST 在還原策略中保留 `preserve-state` 與 `preserve-secret`。  
`uninstall` MUST 只移除 core plane，並以 rollback plan 保留 `state`/`secret`。

#### Scenario: 三個命令都具有 rollback baseline

- **WHEN** 操作者執行 `python3 -m unittest tests.test_stage7_deploy_three_plane.CommandPlanTests -v`
- **THEN** 測試 MUST 驗證三個命令皆至少有一個 checkpoint 與 restore 動作，且 `upgrade` / `uninstall` 的 rollback action 內含 `preserve-state` 與 `preserve-secret`

### Requirement: Stage 7 證據與文件收斂

Stage 7 MUST 將 red/green/final 測試輸出保留在 `docs/superpowers/workstreams/stage7-deploy-three-plane/evidence/`，並同步更新 `task.md`、`plan.md`、`todo.md`、`review.md` 以反映完成狀態、風險與 handoff。  
Stage 7 文件 MUST 不修改 Stage 5 專屬的 `docs/ops/recovery.md`。

#### Scenario: TDD 證據存在且可追溯

- **WHEN** 審查者檢查 Stage 7 evidence 目錄
- **THEN** 目錄 MUST 至少包含 red、green 與 final discover 三類輸出，以及 TDD 摘要

### Requirement: Local startup applies Stage 8 cost footer

Stage 7 SHALL ensure local startup can apply the Stage 8 cost footer to the current tmux session before launching the Stage 11 cockpit. The startup path MUST use session-local tmux options, MUST set `status-interval` to the configured Stage 8 refresh interval, MUST preserve any existing `status-right` value, and MUST NOT modify global `~/.tmux.conf`.

#### Scenario: Startup preserves existing status-right

- **WHEN** `scripts/start.sh` runs inside tmux and the current session already has a `status-right` value
- **THEN** the script MUST append or wrap the Stage 8 footer command without discarding the existing value

#### Scenario: Startup avoids global tmux config

- **WHEN** `scripts/start.sh` applies the Stage 8 footer
- **THEN** it MUST use session-local tmux settings rather than global `tmux set-option -g`
- **THEN** it MUST NOT write to `~/.tmux.conf`

### Requirement: dream 常駐部署移交 paulsha-hippo installer
拆包後 dream 常駐（service/timer 或 supervisor 模式）之安裝與生命週期 MUST 由 `hippo install service` 擁有：systemd user session 可用時產 `paulsha-hippo-dream.service/.timer` user units；不可用時指引 `hippo dream supervise` 前景模式。主 repo deploy planner MUST NOT 再產出 dream 相關 unit。

#### Scenario: 部署面不再擁有 dream unit
- **WHEN** 操作者列出主 repo `install` plan 的 template 資產
- **THEN** assets MUST NOT 含 dream 相關 service/timer 範本；dream 部署指引 MUST 指向 hippo installer

### Requirement: start.sh dream 段 cutover
`scripts/start.sh` 之 dream supervisor 段 MUST 改為：PATH 偵測 `hippo` 命令，存在則以等價 interval 與 require-idle 語意呼叫 `hippo dream supervise`，不存在則跳過並輸出警告。該段 MUST NOT 呼叫 `python -m paulshaclaw.memory.cli`。回滾 MUST 可藉還原 start.sh 該段 + revert 遷移 PR 達成。

#### Scenario: hippo 未安裝時安全跳過
- **WHEN** 主機未安裝 paulsha-hippo 且執行 start.sh
- **THEN** dream 段 MUST 輸出警告後跳過，其餘常駐啟動流程 MUST 不受影響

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
