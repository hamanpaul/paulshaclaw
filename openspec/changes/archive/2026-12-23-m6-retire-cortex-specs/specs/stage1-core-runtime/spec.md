## ADDED Requirements

### Requirement: Daemon dispatch by task id is disabled

The daemon SHALL keep the `/dispatch` command name, but `/dispatch <task_id>` is disabled since Thala M6: it MUST return a JSON object with `ok=false`, `kind="disabled"`, `entrypoint="dispatch"`, the supplied `task_id`, and a `text` explaining that dispatch is disabled. It MUST NOT create a job or a request, start a process, or contact any orchestration backend. `/dispatch %<pane> <message>` MUST still send the message to that tmux pane. A `/dispatch` without arguments MUST raise a validation error.

#### Scenario: Dispatch by task id is disabled

- **WHEN** a caller invokes `/dispatch job-42`
- **THEN** the returned JSON MUST contain `ok=false`, `kind="disabled"`, `entrypoint="dispatch"`, and `task_id="job-42"`, and no request, job, or subprocess MUST be created

#### Scenario: Dispatch rejects missing task id

- **WHEN** a caller invokes `/dispatch ` (empty task id)
- **THEN** the daemon MUST raise a validation error

### Requirement: Telegram dispatch by task id is disabled

The integrated Telegram listener SHALL answer every authorized `/dispatch <task_id>` with the disabled message (`/dispatch <task_id> 已停用（Thala M6）…`), whatever `coordinator.backend` in the config or `PSC_COORDINATOR_BACKEND` says. It MUST NOT return a job id or a request id. `/status` MUST continue to work.

#### Scenario: Dispatch through Telegram is disabled

- **WHEN** an authorized user sends `/dispatch sample-task` to the Telegram listener
- **THEN** the reply MUST contain `/dispatch <task_id> 已停用` and MUST NOT contain a job id

#### Scenario: Legacy backend settings do not enable dispatch

- **WHEN** the config sets `coordinator.backend` to `"control"` or `"local"`, or `PSC_COORDINATOR_BACKEND=control` is set, and an authorized user sends `/dispatch sample-task`
- **THEN** the reply MUST be the same disabled message

## MODIFIED Requirements

### Requirement: Local integrated startup includes Telegram service

The repository SHALL provide `scripts/start.sh` as a local integrated startup script that launches the Telegram listener (when configured) and the other operator-shell services in the background, then runs the cockpit TUI. It MUST NOT install, detect, or start any orchestration-plane service. When the cockpit exits normally, receives Ctrl+C, or the script receives TERM, the script MUST terminate and wait for every background service it started. Telegram listener logs MUST be written to `~/.agents/log/telegram.log`.

#### Scenario: Ctrl+C terminates background services

- **WHEN** `scripts/start.sh` has started the Telegram listener in the background and the cockpit receives Ctrl+C
- **THEN** the script MUST terminate every background service it started before exiting

#### Scenario: Normal cockpit exit terminates Telegram listener

- **WHEN** the foreground cockpit process exits with status 0
- **THEN** `scripts/start.sh` MUST terminate the Telegram listener background process before returning

### Requirement: Smoke test harness

Stage 1 SHALL ship a smoke test suite at `tests/test_stage1_smoke.py` that collectively exercises: config loader happy path, config loader env fallback, config loader missing-field rejection, daemon `/status`, daemon `/dispatch <task_id>` returning the disabled reply, TUI pane listing, Telegram router authorized route, Telegram router unauthorized rejection, Telegram router invalid-command surface, CLI success path, CLI clean-error path, and CLI env-config path. All cases MUST be executable via `python -m unittest discover -s tests` and MUST exit with zero failures.

#### Scenario: Smoke suite passes on merged main

- **WHEN** an operator runs `python -m unittest discover -s tests -v` from the repo root on main
- **THEN** the suite MUST report all Stage 1 smoke cases as `ok` and exit zero

## REMOVED Requirements

### Requirement: Daemon dispatch command
**Reason**: `/dispatch <task_id>` 不再轉交 coordinator（Thala M6 WP-C8）。
**Migration**: 改由「Daemon dispatch by task id is disabled」規範。

### Requirement: Telegram production dispatch guard
**Reason**: bot 沒有任何 coordinator backend 可設定，也不再有可注入的假 coordinator。
**Migration**: 改由「Telegram dispatch by task id is disabled」規範。

### Requirement: Coordinator seam
**Reason**: `CoordinatorClient` 與 `LocalCoordinator` 已隨派工入口停用而刪除（Thala M6 WP-C8）。
**Migration**: 送件與派工由主 agent 直接操作 Thala。

### Requirement: coordinator backend selection
**Reason**: `UnavailableCoordinator` 與 `ControlPlaneCoordinator` 已刪除，`/dispatch <task_id>` 固定回停用訊息。
**Migration**: 設定檔的 `coordinator` 區段仍可載入，但 `backend` 不再改變派工行為。
