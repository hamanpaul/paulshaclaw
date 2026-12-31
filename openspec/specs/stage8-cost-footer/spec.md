# stage8-cost-footer Specification

## Purpose

Stage 8 SHALL provide local cost visibility for Codex, Claude Code, and GitHub Copilot through a provider-neutral snapshot CLI and a non-blocking tmux footer. The capability MUST keep provider credentials out of output, preserve degraded behavior when sources are unavailable, and keep Copilot account handling configuration-driven.

## Requirements

### Requirement: Stage 8 cost snapshot CLI

Stage 8 SHALL provide a cost snapshot CLI invocable as `python -m paulshaclaw.cost --once`. The CLI MUST emit a single JSON object containing generation time, configured timezone, cache status, and provider entries for Codex (`cdx`), Claude Code (`cc`), and GitHub Copilot (`cpt`). The CLI MUST NOT print secrets or credential file contents.

#### Scenario: Snapshot CLI emits provider-neutral JSON

- **WHEN** an operator runs `python -m paulshaclaw.cost --once`
- **THEN** stdout MUST contain valid JSON with `generated_at`, `timezone`, `cache_status`, and `providers`
- **THEN** `providers` MUST be keyed by provider abbreviations such as `cdx`, `cc`, and `cpt`

#### Scenario: Missing credentials degrade without secret leakage

- **WHEN** provider credentials are absent
- **THEN** the snapshot MUST mark the affected provider `source_status` as `unknown` or `error`
- **THEN** stdout and logs MUST NOT contain secret values, tokens, or credential file contents

### Requirement: Tmux footer status command

Stage 8 SHALL provide a tmux footer status command invocable as `python -m paulshaclaw.cost.status`. The command MUST print one line suitable for tmux `status-right`, MUST exit 0 for normal degraded display cases, and MUST preserve tmux responsiveness by reading cache before attempting provider refresh.

#### Scenario: Footer renders the balanced format

- **WHEN** the snapshot contains Codex 5h usage `18` with reset display `15:21`, weekly usage `41` with reset display `3d`, Claude unknown data, and two Copilot accounts `haman=724` and `arc=127`
- **THEN** the footer MUST include `cdx 5h:18%(15:21) wk:41%(3d)`
- **THEN** the footer MUST include `cc 5h:-- wk:--`
- **THEN** the footer MUST include `cpt 724` without account labels

#### Scenario: Stale provider is marked

- **WHEN** a provider is rendered from stale cache
- **THEN** the footer MUST append `~` to that provider abbreviation, such as `cdx~`

### Requirement: Config-driven Copilot accounts

Stage 8 SHALL load Copilot accounts from configuration. Runtime behavior MUST support zero, one, or many accounts and MUST NOT hardcode `hamanpaul`, `org-a`, `haman`, or `arc`. Each account MAY define `id`, `label`, `kind`, `monthly_allowance`, and provider-specific billing scope such as `org` or enterprise identifiers.

#### Scenario: No Copilot accounts omit the cpt segment

- **WHEN** Copilot account config is empty
- **THEN** the footer MUST omit the `cpt` segment

#### Scenario: One Copilot account preserves the compact value

- **WHEN** one enabled account has usage `724`
- **THEN** the footer MUST render `cpt 724` and cockpit summary MUST render `cpt: 724`

### Requirement: Copilot online usage source priority

Stage 8 SHALL treat GitHub Copilot account usage as account-level data, not host-local data. For personal accounts, the adapter MUST prefer GitHub user billing premium request usage reports. For company-managed accounts, the adapter MUST prefer configured organization or enterprise billing/report sources.

#### Scenario: Local session logs are a bounded fallback

- **WHEN** the adapter considers local Copilot session logs
- **THEN** Local Copilot session logs MAY be used only as fallback, MUST be bounded to the current billing month when deriving current-month request usage, and MUST be marked as `local_observed` with estimated provider status.

#### Scenario: Personal account uses user billing source

- **WHEN** a Copilot account is configured with `kind=personal`
- **THEN** the adapter MUST attempt a user-level GitHub billing/report source before local observed logs

#### Scenario: Company account uses organization or enterprise source

- **WHEN** a Copilot account is configured with `kind=company` and an organization or enterprise scope
- **THEN** the adapter MUST attempt that configured organization or enterprise source before local observed logs

#### Scenario: Local fallback is marked partial

- **WHEN** Copilot usage is derived from local session logs
- **THEN** the account snapshot MUST set `source` to `local_observed`
- **THEN** the provider snapshot MUST indicate the value is estimated rather than fresh

#### Scenario: Local fallback is month bounded

- **WHEN** local Copilot session logs include shutdown events from previous months and the current month
- **THEN** Stage 8 MUST count only events belonging to the current billing month for current-month fallback usage

### Requirement: Snapshot cache behavior

Stage 8 SHALL cache snapshots under the agent state tree with a default TTL of 120 seconds. A busy cache lock MUST cause the status command to read an existing cache instead of blocking. Provider refresh failure MUST preserve the previous snapshot when available and mark affected data stale.

#### Scenario: Fresh cache is reused

- **WHEN** a snapshot cache is younger than 120 seconds
- **THEN** the footer status command MUST read the cache instead of refreshing provider sources

#### Scenario: Lock contention does not block tmux

- **WHEN** the snapshot lock is busy and an older snapshot exists
- **THEN** the footer status command MUST render from the older snapshot

#### Scenario: Refresh failure preserves old snapshot

- **WHEN** provider refresh fails after a previous snapshot exists
- **THEN** Stage 8 MUST keep the old snapshot and mark affected provider data stale or error

### Requirement: Footer color thresholds

Stage 8 SHALL apply tmux style coloring by usage threshold. Usage below 70 percent MUST use the low-risk style. Usage from 70 through 84 percent MUST use the warning style. Usage at or above 85 percent MUST use the critical style. Unknown or error data MUST use a neutral or dim style. Estimated data MUST use the estimated style so operators can distinguish fallback estimates from trusted quota values.

#### Scenario: Threshold boundaries are deterministic

- **WHEN** provider usage is 69, 70, 84, and 85 percent
- **THEN** Stage 8 MUST classify them as low-risk, warning, warning, and critical respectively

#### Scenario: Copilot color uses allowance without showing max

- **WHEN** a Copilot account has `used_requests=270` and `monthly_allowance=300`
- **THEN** Stage 8 MUST classify that account as critical
- **THEN** the footer MUST display the used request count without displaying `/300`

#### Scenario: Estimated values use estimated style

- **WHEN** a provider has `source_status=estimated`
- **THEN** the footer MUST render that provider's estimated values using the estimated style instead of low-risk, warning, or critical styles

### Requirement: Claude Code quota source priority
Stage 8 SHALL collect Claude Code (`cc`) quota windows from a configured Claude Code statusline sidecar and MUST NOT estimate them from local transcripts. The collector MUST map Claude Code `five_hour` rate limit data to the `five_hour` footer window and `seven_day` rate limit data to the `weekly` footer window. The collector MUST NOT include local gemma4, vLLM, or OpenAI-compatible local model usage in Claude Code quota output.

#### Scenario: Claude sidecar provides trusted windows
- **WHEN** a Claude Code statusline sidecar contains 5-hour and 7-day `rate_limits` with used percentages and reset timestamps
- **THEN** the `cc` provider snapshot MUST set `source_status` to `fresh`
- **THEN** the `cc` provider snapshot MUST populate `windows.five_hour` and `windows.weekly`

#### Scenario: Claude local model usage is excluded
- **WHEN** local usage records include gemma4, vLLM, or OpenAI-compatible local model calls
- **THEN** Stage 8 MUST NOT count those records as Claude Code (`cc`) quota usage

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

### Requirement: Estimated fallback display
Stage 8 SHALL allow locally observed usage counts of Copilot and agy to be displayed only as estimated fallback when trusted provider data is unavailable. Codex and Claude Code have no estimated fallback. Estimated provider output MUST be visually distinct from fresh and stale trusted output: Copilot appends `?` to the provider abbreviation, agy prefixes the value with `~`, and both use the estimated tmux style.

#### Scenario: Estimated provider is visibly marked
- **WHEN** a provider value is derived from locally observed Copilot or agy usage because the trusted source is unavailable
- **THEN** the provider `source_status` MUST be `estimated`
- **THEN** the footer MUST mark the value as estimated, such as `cpt? 724` or `agy ~120`
- **THEN** the estimated value MUST use the configured estimated style instead of the normal low/warning/critical quota style

#### Scenario: Trusted refresh replaces estimated data
- **WHEN** a provider previously rendered estimated data
- **AND** a later refresh obtains trusted provider data
- **THEN** the new snapshot MUST use the trusted provider data
- **THEN** the footer MUST remove the estimated marker for that provider

### Requirement: Cost cache state permissions
Stage 8 SHALL create and maintain the cost cache directory with owner-only permissions on POSIX systems. Snapshot and lock files MUST NOT require group or world access.

#### Scenario: Cache directory is owner-only
- **WHEN** Stage 8 writes or locks the cost snapshot cache
- **THEN** the cache directory permissions MUST be restricted to the owner on POSIX systems

### Requirement: 本地觀測 premium/AIU 歸屬為 config-driven

Stage 8 SHALL 將本地觀測（local_observed）的 premium-request 與 AIU 用量歸屬到「設定檔中對應 `kind` 的帳號 id」——premium-request → 第一個 `kind: personal` 帳號、AIU → 第一個 `kind: company` 帳號——且 MUST NOT 硬編碼任何帳號識別字。當設定檔缺對應 `kind` 的帳號時，該類本地觀測用量 SHALL 略過（不歸屬到不存在的帳號、不報錯）。

#### Scenario: AIU 歸屬到設定的公司帳號

- **WHEN** 設定檔含一個 `kind: company` 帳號 id `X`，且本地觀測 AIU > 0、無 fresh 來源
- **THEN** footer SHALL 把該 AIU 以 `source=local_observed` 歸屬到帳號 `X`（而非任何硬編碼常數）

#### Scenario: premium 歸屬到設定的個人帳號

- **WHEN** 設定檔含一個 `kind: personal` 帳號 id `Y`，且本地觀測 premium > 0、無 fresh 來源
- **THEN** footer SHALL 把該 premium 歸屬到帳號 `Y`

#### Scenario: 無對應 kind 帳號則略過

- **WHEN** 設定檔無 `kind: company` 帳號，且本地觀測 AIU > 0
- **THEN** 該 AIU SHALL 不被歸屬到任何帳號（略過，不報錯）

### Requirement: Compact primary-account presentation

footer 與 cockpit SHALL 僅顯示設定中第一個 enabled Copilot 帳號的已用用量，不顯示帳號名、id、類型或逐帳號明細。第一個 enabled 的順序 SHALL 由設定決定，不以帳號名稱寫死，不依次帳號告警、工作目錄或最近使用切換。其他啟用帳號 SHALL 繼續收集並保留在 snapshot JSON。

主帳號缺資料 SHALL 顯示 `--`，不得以 0 或其他帳號用量代替；主帳號 stale SHALL 保留 `cpt~` 標記及既有 stale 樣式。次帳號狀態 MUST NOT 影響摘要選擇或標記。讀取 cache SHALL 保持唯讀，不發出網路請求。

逐帳號 source_status 與 cache roundtrip SHALL 繼續保存；部分失敗 SHALL 只按同一 account id 回填舊值並標 stale，成功帳號保持 fresh，停用或刪除帳號不得復活。設定重排 SHALL 決定新的主帳號。AGY 的既有單一 active account 行為不變。

#### Scenario: Secondary unknown does not replace primary

- **WHEN** the first enabled account is 87% and a secondary account is unknown
- **THEN** the footer SHALL render `cpt 87%` and cockpit SHALL render `cpt: 87%`
- **THEN** no account labels or account detail rows SHALL appear in the cockpit banner

#### Scenario: Secondary critical does not replace primary

- **WHEN** the first enabled account is 20% and the secondary is 99%
- **THEN** the footer SHALL render `cpt 20%`

#### Scenario: Primary unavailable does not borrow secondary

- **WHEN** the first enabled account has no usable value and the secondary is 99%
- **THEN** the footer SHALL render `cpt --` and cockpit SHALL render `cpt: --`

#### Scenario: Primary stale remains explicit

- **WHEN** the first enabled account retains its previous 80% as stale
- **THEN** the footer SHALL render `cpt~ 80%` and cockpit SHALL render `cpt~: 80%`

### Requirement: Cockpit cost values remain visible across pane widths

Cockpit SHALL retain the full formatted cost text and wrap it to the banner content width. Border and padding SHALL be excluded from the available width. Resizing SHALL preserve every enabled provider's usage and reset values; formatting SHALL NOT truncate data before layout.

#### Scenario: Cost footer exceeds the current pane width
- **GIVEN** cdx, cc, cpt and agy have usage data whose formatted text exceeds the pane width
- **WHEN** the cockpit is rendered at 68 or 50 columns, or resized between narrow and wide panes
- **THEN** all four providers' usage and reset values SHALL remain visible on wrapped lines
- **THEN** cpt SHALL retain its compact primary-account value without an account label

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
