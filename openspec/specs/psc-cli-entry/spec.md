# psc-cli-entry Specification

## Purpose
定義 `psc` 指令的行為與套件版號的一致性：不帶參數時啟動 operator shell，已退役的子命令只提供指引，不再轉發到其他平面。

## Requirements

### Requirement: 版號三方一致
`VERSION`、pyproject `project.version` 與最新版本 tag SHALL 以正規化 semver 比對相等（tag 去 `v` 前綴）；一致性由測試套件檢查。

#### Scenario: 版號漂移被測試攔截
- **WHEN** `VERSION` 與 pyproject version 不一致
- **THEN** 一致性測試失敗

### Requirement: psc 啟動入口與已退役子命令
套件 SHALL 提供 console script `psc`。不帶參數時 MUST 等同 `paulshaclaw up` 並透傳其結束碼；`paulshaclaw` 的其他子命令與旗標（`down`／`status`／`--no-cockpit`）MUST NOT 併入 `psc`。`psc coordinator …`、`psc deck …`、`psc monitor …` 已於 Thala M6 退役，MUST 只在 stderr 輸出退役指引（指向 cockpit JOBS 與 Telegram `/manager status`）並以 exit code 2 結束，MUST NOT 轉發，也 MUST NOT import 任何編排平面套件；`psc memory …` 維持 tombstone（輸出遷移指引，exit code 2）。其他子命令輸出 usage 並以 exit code 2 結束。

#### Scenario: 不帶參數啟動 operator shell
- **WHEN** 執行 `psc`
- **THEN** 行為等同 `paulshaclaw up`，並回傳其結束碼

#### Scenario: 已退役的編排子命令
- **WHEN** 執行 `psc coordinator status`、`psc deck …` 或 `psc monitor …` 任一
- **THEN** stderr 輸出「已於 Thala M6 退役」的指引並回 exit code 2，且不 import 任何編排平面套件

#### Scenario: memory 子命令維持 tombstone
- **WHEN** 執行 `psc memory dream status`
- **THEN** stderr 輸出改用 `hippo` 的遷移指引並回 exit code 2

#### Scenario: 未知子命令
- **WHEN** 執行 `psc nosuch`
- **THEN** 輸出 usage 並回 exit code 2
