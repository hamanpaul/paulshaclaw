# stage1-core-runtime Specification

## Purpose
Define the operator shell core: configuration loading, the daemon command registry, the Telegram listener with its authorization and identity checks, the managed tmate session, and the local integrated startup.

## Requirements

### Requirement: Daemon status command

The PaulShiaBro daemon SHALL expose a `/status` command that returns a JSON object describing the current runtime snapshot. The JSON payload MUST contain exactly the keys `ok`, `daemon`, `project`, `pane_count`, and `allowed_user_count`. `ok` MUST be boolean; `daemon` and `project` MUST be strings derived from the loaded config; `pane_count` MUST be the integer length of the configured pane assignments; `allowed_user_count` MUST be the integer length of the Telegram authorization whitelist.

#### Scenario: Status returns configured snapshot

- **WHEN** a caller invokes `/status` on a daemon loaded with a config that declares a `daemon_name`, `default_project`, three pane assignments, and two allowed user ids
- **THEN** the returned JSON MUST satisfy `{"ok": true, "daemon": <daemon_name>, "project": <default_project>, "pane_count": 3, "allowed_user_count": 2}`

### Requirement: Config loader precedence

The config loader SHALL resolve the config file path using a fixed precedence: the explicit `--config` CLI flag first, then the `PSC_STAGE1_CONFIG` environment variable, and finally a validation error if neither is provided. The loader MUST parse JSON, reject non-object payloads, and MUST validate that the top-level object contains `daemon_name`, `default_project`, `coordinator`, and `pane_assignments`. Missing required fields MUST produce an error that names the missing field path.

#### Scenario: Explicit flag overrides environment

- **WHEN** both `--config /path/a.json` is passed AND `PSC_STAGE1_CONFIG=/path/b.json` is set in the environment
- **THEN** the loader MUST read `/path/a.json` and MUST NOT read `/path/b.json`

#### Scenario: Environment fallback when flag absent

- **WHEN** `--config` is not passed AND `PSC_STAGE1_CONFIG=/path/c.json` is set
- **THEN** the loader MUST read `/path/c.json`

#### Scenario: Missing required field is reported

- **WHEN** the loaded JSON lacks the `pane_assignments` key
- **THEN** the loader MUST raise a validation error whose message contains `config.pane_assignments`

### Requirement: CLI entry point

The daemon SHALL be invocable as a CLI via `python -m paulshaclaw.core.daemon --config <path> --command <command>`. The CLI MUST print the JSON result to stdout on success with exit code 0. On a validation error, a missing file, or an unsupported command, the CLI MUST print the error message to stderr and exit with code 1; no Python traceback MUST leak to stderr.

#### Scenario: Success prints JSON to stdout

- **WHEN** the CLI is invoked with a valid `--config` and `--command /status`
- **THEN** stdout MUST contain a JSON line matching the `/status` shape and the process MUST exit 0

#### Scenario: Invalid command exits cleanly

- **WHEN** the CLI is invoked with `--command /unknown`
- **THEN** stderr MUST contain a short error message (no Python traceback) and the process MUST exit 1

### Requirement: Telegram authorization gate

The Telegram bot router SHALL reject inbound commands whose user id is not present in `config.allowed_user_ids`, returning a refusal message and MUST NOT invoke the daemon. For authorized user ids, the router MUST forward the normalized command to the daemon and surface the daemon response (success) or the daemon's validation error (failure) to the caller.

#### Scenario: Unauthorized user is rejected

- **WHEN** a Telegram update arrives from user id `9999` while `allowed_user_ids = (1001,)`
- **THEN** the router MUST return a refusal message identifying the user as unauthorized, and the daemon's `handle_command` MUST NOT be called

#### Scenario: Authorized user is routed

- **WHEN** a Telegram update arrives from user id `1001` with text `/status` while `allowed_user_ids = (1001,)`
- **THEN** the router MUST call the daemon's `handle_command("/status")` exactly once and MUST surface the returned snapshot to the caller

### Requirement: Telegram long-poll listener entrypoint

Stage 1 SHALL provide a Telegram listener entrypoint invocable as `python -m paulshaclaw.bot.listener`. The listener MUST use Telegram Bot API long polling, MUST load Stage 1 config through `--config` or `PSC_STAGE1_CONFIG`, MUST route text commands through `TelegramCommandRouter`, and MUST reply through Telegram `sendMessage`. The listener MUST NOT call coordinator APIs directly.

#### Scenario: Authorized text command is routed through router

- **WHEN** the listener receives a Telegram update whose sender user id is listed in `allowed_user_ids` and whose text is `/status`
- **THEN** the listener MUST call `TelegramCommandRouter.handle_message(user_id=<sender_id>, text="/status")` exactly once and MUST send the returned message through Telegram `sendMessage`

#### Scenario: Non-text update does not dispatch

- **WHEN** the listener receives a Telegram update without `message.text`
- **THEN** the listener MUST NOT call `PaulShiaBroDaemon.dispatch` and MUST either ignore the update or reply with `目前只支援文字命令`

### Requirement: Telegram bot secret and identity checks

The Telegram listener SHALL require `PSC_TELEGRAM_BOT_TOKEN` from the environment. The listener MUST support optional `PSC_TELEGRAM_EXPECTED_USERNAME` and `PSC_TELEGRAM_EXPECTED_BOT_ID` checks. On startup, the listener MUST call Telegram `getMe`; if an expected username or bot id is configured and does not match the `getMe` result, startup MUST fail closed with a non-zero exit code.

#### Scenario: Missing token fails startup

- **WHEN** `PSC_TELEGRAM_BOT_TOKEN` is absent and the operator starts `python -m paulshaclaw.bot.listener`
- **THEN** the process MUST exit non-zero and MUST print a clear error identifying the missing token

#### Scenario: Bot identity mismatch fails startup

- **WHEN** `PSC_TELEGRAM_EXPECTED_USERNAME=expected_bot` is set and Telegram `getMe` returns username `other_bot`
- **THEN** the listener MUST exit non-zero before polling updates

### Requirement: Local integrated startup includes Telegram service

The repository SHALL provide `scripts/start.sh` as a local integrated startup script that launches the Telegram listener (when configured) and the other operator-shell services in the background, then runs the cockpit TUI. It MUST NOT install, detect, or start any orchestration-plane service. When the cockpit exits normally, receives Ctrl+C, or the script receives TERM, the script MUST terminate and wait for every background service it started.

#### Scenario: Telegram listener log location

- **WHEN** `scripts/start.sh` starts the Telegram listener
- **THEN** Telegram listener logs MUST be written to `~/.agents/log/telegram.log`.

#### Scenario: Ctrl+C terminates background services

- **WHEN** `scripts/start.sh` has started the Telegram listener in the background and the cockpit receives Ctrl+C
- **THEN** the script MUST terminate every background service it started before exiting

#### Scenario: Normal cockpit exit terminates Telegram listener

- **WHEN** the foreground cockpit process exits with status 0
- **THEN** `scripts/start.sh` MUST terminate the Telegram listener background process before returning

### Requirement: Telegram listener tests avoid real network

Stage 1 SHALL test Telegram listener behavior without calling the real Telegram API. Tests MUST use fake HTTP openers, fake update payloads, or injected client objects to verify `getMe`, `getUpdates`, `sendMessage`, authorization routing, non-text handling, and single-send behavior.

#### Scenario: Listener test suite runs offline

- **WHEN** an operator runs the Stage 1 Telegram listener tests without network access
- **THEN** the tests MUST complete without DNS or Telegram API calls

### Requirement: TUI pane and task listing

The TUI SHALL render a view listing every configured pane assignment and its current task id and status. The renderer MUST be deterministic for a given config (stable ordering, no hidden state). The renderer MUST NOT require a real tmux session — it operates over the `PaneAssignment` tuples from the loaded config.

#### Scenario: Renderer enumerates configured panes

- **WHEN** the TUI view is rendered for a config with pane assignments `[{id:"0", title:"stage1", task:"T-1", status:"active"}, {id:"1", title:"stage2", task:"T-2", status:"idle"}]`
- **THEN** the rendered output MUST contain both pane ids, both titles, both task ids, and both status values, with the two panes appearing in the configured order

### Requirement: Sample config schema

The repository SHALL provide `config/paulshaclaw-stage1.sample.json` as a loadable sample that validates against the config loader contract. The sample MUST declare all required top-level fields (`daemon_name`, `default_project`, `coordinator`, `pane_assignments`) and MUST parse successfully via `load_config` without further modification.

#### Scenario: Sample config loads

- **WHEN** a caller invokes `load_config(config_path="config/paulshaclaw-stage1.sample.json")`
- **THEN** the call MUST return an `AppConfig` instance with non-empty `daemon_name`, `default_project`, and at least one `pane_assignments` entry

### Requirement: Smoke test harness

Stage 1 SHALL ship a smoke test suite at `tests/test_stage1_smoke.py` that collectively exercises: config loader happy path, config loader env fallback, config loader missing-field rejection, daemon `/status`, daemon `/dispatch <task_id>` returning the disabled reply, TUI pane listing, Telegram router authorized route, Telegram router unauthorized rejection, Telegram router invalid-command surface, CLI success path, CLI clean-error path, and CLI env-config path.

#### Scenario: Smoke cases run through unittest discovery

- **WHEN** the Stage 1 smoke cases are executed
- **THEN** All cases MUST be executable via `python -m unittest discover -s tests` and MUST exit with zero failures.

#### Scenario: Smoke suite passes on merged main

- **WHEN** an operator runs `python -m unittest discover -s tests -v` from the repo root on main
- **THEN** the suite MUST report all Stage 1 smoke cases as `ok` and exit zero

### Requirement: Runtime command registry

The Stage 1 daemon SHALL load runtime command metadata from `paulshaclaw/core/commands.json`. The registry MUST declare `/help`, `/status`, `/dispatch`, and `/tmate` with non-empty `usage`, `summary`, `telegram_menu`, and `func_call` metadata. The daemon MUST dispatch commands through the registry while preserving existing `/status` and `/dispatch` behavior.

#### Scenario: Malformed registry metadata is rejected

- **WHEN** the daemon loads the command registry
- **THEN** Invalid registry JSON, duplicate command names, unsupported `func_call.type`, unknown Python handler targets, invalid shell argv definitions, or invalid Telegram menu metadata MUST fail before command polling starts.

#### Scenario: Registry dispatch preserves status

- **WHEN** a caller invokes `/status` on a daemon loaded with the default command registry
- **THEN** the daemon MUST resolve `/status` from `commands.json` and return the same status snapshot shape as the existing Stage 1 `/status` command

#### Scenario: Invalid registry fails startup validation

- **WHEN** the command registry contains duplicate command names or a Telegram menu command containing `/`
- **THEN** registry loading MUST raise a validation error before Telegram long polling starts

### Requirement: Generated help command

The Stage 1 daemon SHALL expose `/help` from the command registry. `/help` MUST list the usage and summary for each registered Stage 1 runtime command. `/help <command>` MUST accept command names with or without a leading slash and return the selected command's usage and summary. Help output MUST be generated from `commands.json`; no separate Stage 1 runtime help document may be required to keep `/help` accurate.

#### Scenario: Help lists registered commands

- **WHEN** an authorized user sends `/help`
- **THEN** the reply MUST include `/help`, `/status`, `/dispatch`, and `/tmate` with their registry-defined usage and summary

#### Scenario: Help accepts slashless command names

- **WHEN** an authorized user sends `/help tmate`
- **THEN** the reply MUST include the `/tmate [status|start|stop]` usage from the registry

### Requirement: Safe shell func call

The command dispatcher SHALL support registry entries whose `func_call.type` is `shell`. Shell entries MUST execute only a non-empty argv array with `shell=False`, MUST apply only explicit placeholder substitutions such as `{arg0}` and `{args}`, MUST reject unknown placeholders during registry validation, and MUST enforce a command timeout from the command entry or registry defaults.

#### Scenario: Shell command uses argv without shell interpolation

- **WHEN** a registry entry declares `{"type": "shell", "argv": ["printf", "{arg0}"], "timeout_seconds": 10}` and the caller invokes it with argument `hello`
- **THEN** the dispatcher MUST call subprocess execution with argv `["printf", "hello"]`, `shell=False`, and timeout `10`

#### Scenario: Unknown shell placeholder is rejected

- **WHEN** a registry entry declares a shell argv containing `{unsafe}`
- **THEN** registry loading MUST fail before the command can run

### Requirement: Telegram command menu sync

The Telegram listener SHALL derive Bot API command-menu entries from registry commands whose `telegram_menu.enabled` value is true. During startup, after successful `getMe` identity validation and before long polling, the listener MUST call Telegram Bot API `setMyCommands` with the derived commands. If `setMyCommands` fails, listener startup MUST fail closed before polling updates.

#### Scenario: Derived command names meet Bot API constraints

- **WHEN** the listener derives menu entries from the registry
- **THEN** The derived Telegram command names MUST omit the leading slash and satisfy Telegram Bot API `BotCommand.command` constraints.

#### Scenario: Listener syncs commands before polling

- **WHEN** the Telegram listener starts with a valid registry and valid bot identity
- **THEN** it MUST call `setMyCommands` with `help`, `status`, `dispatch`, and `tmate` before calling `getUpdates`

#### Scenario: Menu sync failure stops listener startup

- **WHEN** Telegram Bot API rejects `setMyCommands`
- **THEN** the listener MUST exit non-zero before polling updates

### Requirement: Tmate command lifecycle

The Stage 1 daemon SHALL expose `/tmate`, `/tmate status`, `/tmate start`, and `/tmate stop` through the registry dispatcher. Bare `/tmate` MUST behave as `/tmate status`. `/tmate start` MUST create or reuse one managed tmate session, return read-write and read-only SSH/Web links when links are ready, and store runtime state under `~/.agents/` rather than the repository. `/tmate stop` MUST kill the managed session and clear managed state.

#### Scenario: Managed subprocess environment excludes the parent tmux

- **WHEN** the daemon spawns a managed tmate subprocess
- **THEN** Managed tmate subprocesses MUST clear inherited `TMUX` from the child environment so `/tmate start` works even when PaulShiaBro itself is running inside tmux.

#### Scenario: Status reports the managed session state

- **WHEN** an authorized user sends `/tmate status`
- **THEN** `/tmate status` MUST report whether the managed session is stopped, pending, or running.

#### Scenario: Bare tmate returns status

- **WHEN** an authorized user sends `/tmate`
- **THEN** the daemon MUST process it as `/tmate status`

#### Scenario: Start returns managed session links

- **WHEN** an authorized user sends `/tmate start` and tmate reports ready SSH/Web link formats
- **THEN** the reply MUST include read-write SSH, read-write Web, read-only SSH, and read-only Web links for the managed session

#### Scenario: Start ignores parent tmux nesting state

- **WHEN** PaulShiaBro is running inside tmux and an authorized user sends `/tmate start`
- **THEN** the managed tmate executor MUST clear inherited `TMUX` before spawning `tmate`, avoiding nested-session startup failure

#### Scenario: Stop clears managed session

- **WHEN** an authorized user sends `/tmate stop`
- **THEN** the daemon MUST kill the managed tmate session and remove or mark the managed state as stopped

### Requirement: Tmate idle timeout

The managed tmate session SHALL automatically stop after the configured timeout when `session_attached == 0` continuously for that timeout. The default timeout MUST be 3600 seconds from the `/tmate` registry entry. When `session_attached > 0`, idle tracking MUST reset. Cleanup MUST run during `/tmate` command handling and once per Telegram listener polling loop.

#### Scenario: No-client session expires

- **WHEN** the managed tmate session exists, `session_attached == 0`, and `last_no_client_at` is at least 3600 seconds in the past
- **THEN** cleanup MUST kill the managed tmate session and mark it stopped

#### Scenario: Attached client resets idle timer

- **WHEN** the managed tmate session exists and `session_attached > 0`
- **THEN** cleanup MUST clear `last_no_client_at` and MUST NOT stop the session

### Requirement: Tmate link redaction

The Telegram listener and daemon logging paths MUST NOT write bot tokens or full tmate connection links to normal logs. Telegram replies MAY include tmate links after the existing Telegram authorization gate accepts the user. Log entries for outbound `/tmate start` responses MUST redact URL/token-like values.

#### Scenario: Outbound tmate response is redacted in logs

- **WHEN** `/tmate start` produces SSH/Web links and the listener sends them to an authorized Telegram chat
- **THEN** the Telegram reply MAY contain the links, but the listener log entry MUST redact the link values

### Requirement: Offline registry and tmate tests

Stage 1 tests SHALL cover command registry loading, generated help, Telegram command-menu sync, safe shell argv dispatch, tmate command lifecycle, no-client idle cleanup, and tmate link redaction without calling the real Telegram API or creating real tmate network sessions.

#### Scenario: Test suite avoids external services

- **WHEN** an operator runs the Stage 1 unit tests without network access
- **THEN** tests for Telegram command-menu sync and tmate lifecycle MUST use fake clients or fake command executors and MUST complete without DNS, Telegram API, or tmate.io calls

### Requirement: Daemon dispatch by task id is disabled

The daemon SHALL keep the `/dispatch` command name, but `/dispatch <task_id>` is disabled since Thala M6: it MUST return a JSON object with `ok=false`, `kind="disabled"`, `entrypoint="dispatch"`, the supplied `task_id`, and a `text` explaining that dispatch is disabled. It MUST NOT create a job or a request, start a process, or contact any orchestration backend. `/dispatch %<pane> <message>` MUST still send the message to that tmux pane.

#### Scenario: Dispatch without arguments is rejected

- **WHEN** a caller invokes `/dispatch` without arguments
- **THEN** A `/dispatch` without arguments MUST raise a validation error.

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

### Requirement: Manager command is read-only
`/manager status`（以及不帶參數的 `/manager`）SHALL query Thala through the read-only consumer socket. `/manager tick` is disabled since Thala M6 and MUST only return the disabled message without creating any request.

#### Scenario: Tick is disabled
- **WHEN** a caller invokes `/manager tick`
- **THEN** the reply MUST be the disabled message with `ok=false`, and no request, job, or subprocess MUST be created

### Requirement: Long Telegram replies are split without losing text
The Telegram listener SHALL split a plain-text reply that exceeds the Telegram message limit into bounded chunks. The chunks MUST preserve every Unicode code point and the text order, and MUST be sent as plain text without HTML or Markdown interpretation.

#### Scenario: Long operator reply fits the transport contract
- **WHEN** a plain-text status reply exceeds a Telegram message limit
- **THEN** the listener SHALL send bounded chunks whose concatenation equals the original text

### Requirement: Release launcher supports the documented no-cockpit form

The `paulshaclaw` console entry point MUST accept both
`paulshaclaw --no-cockpit` and `paulshaclaw up --no-cockpit`. Both forms MUST call
the same foreground supervisor with `no_cockpit=True`. The launcher MUST retain
the existing implicit `up`, explicit `up`, `down`, and `status` behavior and MUST
NOT add lifecycle-state words as commands.

#### Scenario: Top-level no-cockpit uses the default up command

- **WHEN** an operator runs `paulshaclaw --no-cockpit`
- **THEN** the launcher MUST invoke the release supervisor with
  `no_cockpit=True`

#### Scenario: Explicit up remains compatible

- **WHEN** an operator runs `paulshaclaw up --no-cockpit`
- **THEN** the launcher MUST invoke the same release supervisor with
  `no_cockpit=True`

### Requirement: Release launcher does not depend on the repository
The installed launcher SHALL run from any directory. Its sources MUST NOT read the repository working tree or inject a module search path.

#### Scenario: Launcher sources stay independent of the checkout
- **WHEN** the launcher sources are scanned
- **THEN** they MUST NOT reference `PYTHONPATH` or `PSC_REPO_ROOT`

### Requirement: Listener isolates command handler failures
The Telegram listener SHALL isolate every command handler behind an outermost exception boundary. When a handler raises any `Exception`, the listener MUST log the full traceback, reply with a single line that names only the exception class, and keep polling. `KeyboardInterrupt` and `SystemExit` MUST propagate.

#### Scenario: Handler raises an unexpected exception
- **WHEN** a handler raises `ValueError` for one message and another message follows
- **THEN** the first reply MUST be `指令執行失敗：ValueError` without a traceback or internal path
- **THEN** the second message MUST still be handled and the update offset MUST advance past both

#### Scenario: Operator interrupt
- **WHEN** a handler raises `KeyboardInterrupt`
- **THEN** the listener MUST NOT swallow it

### Requirement: Telegram listener is restarted with backoff
The process that starts the Telegram listener SHALL restart it when it exits with a non-zero status or does not become ready in time. The first delay MUST default to 5 seconds and MAY be set with `PSC_BOT_BACKOFF_BASE`. Each following delay MUST be six times the previous one, and no delay may exceed 120 seconds. Each restart MUST be recorded. A clean exit MUST NOT trigger a restart.

#### Scenario: Listener keeps failing
- **WHEN** `PSC_BOT_BACKOFF_BASE` is unset or 5 and the listener exits with a non-zero status four times in a row
- **THEN** the delays between attempts MUST be 5, 30, and 120 seconds
