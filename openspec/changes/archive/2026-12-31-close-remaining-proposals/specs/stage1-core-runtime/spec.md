## ADDED Requirements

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
