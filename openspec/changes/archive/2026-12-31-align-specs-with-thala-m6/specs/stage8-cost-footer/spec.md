## ADDED Requirements

### Requirement: Observation time decides freshness
Every quota window SHALL carry the time it was observed. A reading older than 30 minutes MUST be marked as old and show its age. A reading older than 6 hours, or without an observation time, MUST render as `--`. Values carried forward from a previous snapshot MUST follow the same limits.

#### Scenario: Thirty-minute boundary
- **WHEN** a weekly reading of 42% was observed 31 minutes ago
- **THEN** the footer MUST show `wk:42%` with the age `31m前`

#### Scenario: Six-hour boundary
- **WHEN** a reading is more than 6 hours old
- **THEN** the field MUST render as `--`

#### Scenario: Window was reset without a new observation
- **WHEN** the reset time has passed and no newer observation exists
- **THEN** the field MUST render `已重置待更新` and MUST NOT show `0%` or the previous percentage

### Requirement: Thala weekly quota is an additional source
Stage 8 SHALL read `runtime_status.subscription_quotas` through Thala's read-only consumer socket as an additional weekly source for Claude Code, Codex, and agy, converting `weekly_remaining_pct` to the used share. The newer observation MUST win between Thala and the local source. The query MUST have an overall deadline, and a missing, slow, or malformed reply MUST NOT affect other sources.

#### Scenario: Newer observation wins
- **WHEN** the local weekly reading is one hour old and Thala observed 50% used five minutes ago
- **THEN** the weekly window MUST show 50% while the 5-hour window keeps the local reading

#### Scenario: Thala is unavailable
- **WHEN** the consumer socket cannot be reached
- **THEN** the snapshot MUST still be built from the local sources without raising

### Requirement: Quota windows show used share and reset time

Stage 8 SHALL render Codex and Claude Code 5-hour and weekly quota windows when trusted provider data exists. The 5-hour reset display MUST use the configured timezone and `HH:MM` format. The weekly reset display MUST use a relative format such as `3d`. Every percentage MUST be the used share of the window. Stage 8 MUST NOT convert local token counts into a percentage.

#### Scenario: No trusted data

- **WHEN** the footer renders a quota window
- **THEN** If no trusted data is available, the field MUST render as `--`.

#### Scenario: Five-hour reset uses configured timezone

- **WHEN** the configured timezone is `Asia/Taipei` and a provider reset timestamp converts to `15:21`
- **THEN** the footer MUST render the 5-hour window as `5h:<used>%(15:21)`

#### Scenario: Unknown quota window is not estimated

- **WHEN** Codex or Claude Code does not provide trusted 5-hour or weekly quota data
- **AND** only local token counts are available
- **THEN** the corresponding footer field MUST render `--`

## MODIFIED Requirements

### Requirement: Codex quota source priority
Stage 8 SHALL collect Codex (`cdx`) quota windows from the `token_count` records at the tail of recent local session files first, taking the newest record by its own timestamp, and SHALL query the Codex CLI ChatGPT quota source only when no usable local reading exists. Windows MUST be classified by their length, not by their position. If authentication, endpoint access, or response schema validation fails, the collector MUST degrade without interrupting snapshot or footer output.

#### Scenario: Codex endpoint provides trusted windows
- **WHEN** the Codex quota source returns primary and secondary windows with used percentages and reset timestamps
- **THEN** the `cdx` provider snapshot MUST set `source_status` to `fresh`
- **THEN** the `cdx` provider snapshot MUST populate `windows.five_hour` and `windows.weekly`

#### Scenario: Codex trusted source fails safely
- **WHEN** Codex auth is missing, expired, inaccessible, or the quota response is malformed
- **THEN** Stage 8 MUST continue building the snapshot
- **THEN** the `cdx` provider MUST be `unknown` when no other source has a reading, and MUST NOT be estimated from token counts

#### Scenario: Newest record wins over newest file
- **WHEN** an older session file holds a `token_count` record with a later timestamp than the most recently modified file
- **THEN** the collector MUST use the record with the later timestamp

#### Scenario: Weekly-only reading is accepted
- **WHEN** a reading has only the weekly window
- **THEN** the collector MUST populate `windows.weekly` and leave the 5-hour field as `--`

### Requirement: Claude Code quota source priority
Stage 8 SHALL collect Claude Code (`cc`) quota windows from a configured Claude Code statusline sidecar and MUST NOT estimate them from local transcripts. The collector MUST map Claude Code `five_hour` rate limit data to the `five_hour` footer window and `seven_day` rate limit data to the `weekly` footer window. The collector MUST NOT include local gemma4, vLLM, or OpenAI-compatible local model usage in Claude Code quota output.

#### Scenario: Claude sidecar provides trusted windows
- **WHEN** a Claude Code statusline sidecar contains 5-hour and 7-day `rate_limits` with used percentages and reset timestamps
- **THEN** the `cc` provider snapshot MUST set `source_status` to `fresh`
- **THEN** the `cc` provider snapshot MUST populate `windows.five_hour` and `windows.weekly`

#### Scenario: Claude local model usage is excluded
- **WHEN** local usage records include gemma4, vLLM, or OpenAI-compatible local model calls
- **THEN** Stage 8 MUST NOT count those records as Claude Code (`cc`) quota usage

### Requirement: Estimated fallback display
Stage 8 SHALL allow locally observed usage counts of Copilot and agy to be displayed only as estimated fallback when trusted provider data is unavailable. Codex and Claude Code have no estimated fallback. Estimated provider output MUST be visually distinct from fresh and stale trusted output by appending `?` to the provider abbreviation and using the estimated tmux style.

#### Scenario: Estimated provider is visibly marked
- **WHEN** a provider value is derived from locally observed Copilot or agy usage because the trusted source is unavailable
- **THEN** the provider `source_status` MUST be `estimated`
- **THEN** the footer MUST append `?` to the provider abbreviation, such as `cpt?` or `agy?`
- **THEN** the estimated value MUST use the configured estimated style instead of the normal low/warning/critical quota style

#### Scenario: Trusted refresh replaces estimated data
- **WHEN** a provider previously rendered estimated data
- **AND** a later refresh obtains trusted provider data
- **THEN** the new snapshot MUST use the trusted provider data
- **THEN** the footer MUST remove the `?` marker for that provider

## REMOVED Requirements

### Requirement: Provider windows and reset displays
**Reason**: 原條文允許以本機 token 數估算 Codex 與 Claude Code 的額度，該估算已由 #408 移除。
**Migration**: 由「Quota windows show used share and reset time」取代；視窗與重置時間的格式不變。
