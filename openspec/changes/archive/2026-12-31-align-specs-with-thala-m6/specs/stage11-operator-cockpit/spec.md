## ADDED Requirements

### Requirement: JOBS panel shows Thala claims
The Stage 11 cockpit SHALL build the JOBS panel from Thala's read-only consumer socket, with one node per claim and its jobs as child rows. Polling MUST run outside the UI thread with an interval of at least 30 seconds. The cockpit MUST NOT write to Thala: `m` opens the read-only Thala browser and `t` only shows the disabled message.

#### Scenario: Open count comes from Thala
- **WHEN** Thala reports 5 open claims while the reply lists only one claim
- **THEN** the border title MUST be `JOBS · 5 open`

#### Scenario: Job rows identify the work and the model
- **WHEN** the operator expands a claim that has a running job
- **THEN** the job row MUST show its stage, persona, and agent model, and MUST show `--` for a value Thala did not provide

#### Scenario: Marks do not hide each other
- **WHEN** a claim is awaiting an answer and also has a running job
- **THEN** the claim MUST carry both marks

#### Scenario: Thala is unavailable
- **WHEN** the socket is not configured, the protocol is incompatible, or a query fails
- **THEN** the panel MUST show a single message with the matching state and the cockpit MUST keep running

### Requirement: JOBS panel groups claims by repo and issue
Open claims SHALL be grouped by repo, and the repo layer MUST be omitted when only one repo is present. Within a repo, claims of the same issue SHALL form an issue group only when at least two of them are open. Groups MUST be ordered by their highest-priority claim. Recently closed claims MUST be collected in one group that is collapsed by default and uses the same repo and issue layers.

#### Scenario: Same project name from different owners
- **WHEN** two repos share a project name but have different owners
- **THEN** their group titles MUST use the full `owner/name`

#### Scenario: Single claim keeps its issue number
- **WHEN** an issue has only one open claim in a repo
- **THEN** the claim MUST be listed directly under the repo and its row MUST show `#<issue>`

#### Scenario: Closed claims stay out of the way
- **WHEN** Thala returns both open and closed claims
- **THEN** closed claims MUST appear after all open groups inside the collapsed group

## MODIFIED Requirements

### Requirement: JOBS panel is collapsible
The Stage 11 cockpit SHALL bind `j` to toggle the JOBS panel between expanded（default）and collapsed. Collapsed height MUST be at most 3 rows and the border title MUST start with `JOBS ▸` followed by the same summary as the expanded title, refreshed on every refresh tick. The toggle MUST be inert while a modal is open. The collapsed state SHALL be in-memory only and reset on restart.

#### Scenario: Toggle collapses and expands
- **WHEN** the operator presses `j` with the JOBS panel expanded
- **THEN** the JOBS panel MUST collapse to at most 3 rows with a border title such as `JOBS ▸ · 3 open`
- **WHEN** the operator presses `j` again
- **THEN** the JOBS panel MUST expand to auto height capped at 12 rows

#### Scenario: Toggle is blocked while a modal is open
- **WHEN** the help modal is open and the operator presses `j`
- **THEN** the JOBS panel state MUST NOT change

## REMOVED Requirements

### Requirement: JOBS panel ingests workflow-run status without losing legacy slice compatibility
**Reason**: JOBS 已不讀 cortex 的 manager status（#393），相關程式已移除。
**Migration**: 由同一規格的「JOBS panel shows Thala claims」與「JOBS panel groups claims by repo and issue」取代。

### Requirement: JOBS panel groups work on project, stage, and agent axes
**Reason**: JOBS 已不讀 cortex 的 manager status（#393），相關程式已移除。
**Migration**: 由同一規格的「JOBS panel shows Thala claims」與「JOBS panel groups claims by repo and issue」取代。

### Requirement: JOBS rows show semantic counts and safe detail lines
**Reason**: JOBS 已不讀 cortex 的 manager status（#393），相關程式已移除。
**Migration**: 由同一規格的「JOBS panel shows Thala claims」與「JOBS panel groups claims by repo and issue」取代。

### Requirement: Missing authority remains unknown in job projections
**Reason**: JOBS 已不讀 cortex 的 manager status（#393），相關程式已移除。
**Migration**: 由同一規格的「JOBS panel shows Thala claims」與「JOBS panel groups claims by repo and issue」取代。
