# stage11-operator-cockpit Specification

## Purpose
Stage 11 operator cockpit: multi-session tmux pane listing, cockpit-session active-slot selection, Enter-to-swap across sessions, and hotkey help.
## Requirements
### Requirement: Cockpit lists panes from all local tmux sessions
The Stage 11 cockpit SHALL enumerate panes from every local tmux session visible to the tmux server. Each pane record MUST include the pane ID, session name, window index, title, command, geometry, and active flag. The cockpit MUST NOT capture pane preview content: a periodic refresh tick SHALL consist of a single `list-panes` invocation plus one bounded `ps` scan shared by minicom and foreground-agent detection across all panes.

#### Scenario: All-session pane scan includes session and window metadata
- **WHEN** the tmux server contains panes in sessions `main` and `work`
- **THEN** the cockpit pane scan MUST include panes from both sessions and MUST preserve each pane's `session_name` and `window_index`

#### Scenario: Refresh tick performs no preview capture
- **WHEN** a periodic refresh tick runs
- **THEN** the cockpit MUST NOT invoke `tmux capture-pane` for any pane

### Requirement: Work list remains flat and identifies pane origin
The Stage 11 cockpit SHALL display a flat work list rather than grouping panes by session. Every visible pane label MUST include the `session:window` prefix, pane ID, and pane title so an operator can identify where the pane came from.

#### Scenario: Candidate list shows session-window context
- **WHEN** the candidate list contains pane `%12` from session `work`, window index `2`, with title `pytest`
- **THEN** the cockpit MUST render a candidate label containing `work:2 %12 pytest`

### Requirement: Work panes identify foreground coding agents
Stage 11 cockpit SHALL 在 candidate 與 active slot 的共用摘要中，以 `[claude]`、`[codex]`、`[copilot]`、`[pi]`、`[agy]` 前綴識別前景 agent。摘要 SHALL 保留可用的 pane title（包含 Claude 原有任務圖示）；title 為空或 hostname 時使用 cwd basename，cwd 亦缺失時只顯示 badge。相同 badge 已在 title 開頭時 MUST NOT 重複加上。

tmux command 直接為 agent 時 SHALL 可直接識別；shell 或 interpreter wrapper 下 SHALL 從同一 tty、`pgid == tpgid > 0` 的行程辨識 agent executable 或已知 Node CLI entrypoint。背景行程、未綁 tty 的行程、參數中僅提及 agent 的非 agent 命令 MUST NOT 產生 badge。

#### Scenario: 共用掃描與查詢失敗時的 fallback
- **WHEN** cockpit 掃描行程以識別前景 agent
- **THEN** 偵測 SHALL 使用與 minicom 共用的單次、1 秒 timeout process scan；查詢失敗 MUST 保留 title／cwd／command fallback 與 tmux 直接回報的 agent 身份，不阻止 refresh。

#### Scenario: Wrapped foreground agent keeps identity
- **WHEN** pane command 為 `node`，title 是 hostname，cwd 為 `/projects/repo`，該 tty 的前景 process group 包含 Copilot CLI entrypoint
- **THEN** candidate 與 active slot 的摘要 MUST 為 `[copilot] repo`

#### Scenario: Background agent does not label the foreground editor
- **WHEN** tty 上有背景 Codex 行程，而 editor 位於另一個前景 process group
- **THEN** cockpit MUST NOT 因該背景 Codex 行程替 pane 加上 `[codex]`

#### Scenario: Many panes share one process scan
- **WHEN** refresh 掃描多個 agent、minicom 與一般 shell panes
- **THEN** cockpit MUST 僅執行一次 `ps`，各 pane 依自己的 tty 取得摘要，不逐 pane fork

### Requirement: Active slot selection is scoped to the cockpit session
The Stage 11 cockpit SHALL derive the cockpit session from the cockpit pane record at startup. Startup active-slot selection MUST exclude the cockpit pane itself and MUST choose only from panes whose `session_name` matches the cockpit session.

#### Scenario: Larger pane in another session is not selected as active slot
- **WHEN** the cockpit pane is in session `main`, pane `%9` in session `work` is larger than every `main` session candidate, and pane `%4` is the largest non-cockpit pane in session `main`
- **THEN** the cockpit MUST select `%4` as the active slot and MUST NOT select `%9`

### Requirement: Active-slot refresh ignores matching geometry in other sessions
The Stage 11 cockpit SHALL reconcile active-slot existence only against panes in the cockpit session. A pane in another session with the same geometry as the active-slot anchor MUST NOT be treated as the active slot.

#### Scenario: Other-session anchor collision does not preserve active slot
- **WHEN** the active-slot anchor was recorded from session `main` and pane `%20` in session `work` has the same left/top geometry after refresh
- **THEN** the cockpit MUST NOT treat `%20` as the active slot for session `main`

### Requirement: Candidate section includes all non-cockpit non-active panes
The Stage 11 cockpit SHALL list every pane in the cockpit session that is neither the cockpit pane nor the cockpit-session active slot as a candidate, sorted by `(session_name, window_index, pane_id)`. Panes in other sessions MUST still be enumerated（requirement「lists panes from all local tmux sessions」）and counted in the banner session summary, but MUST NOT appear as candidates（truth-up：#249「WORK 收斂自身 session」已出貨行為，原 spec 文字未同步）.

#### Scenario: Candidate section is scoped to the cockpit session
- **WHEN** the cockpit session `main` contains non-active candidate panes `%2` and `%3`, and session `work` contains pane `%7`
- **THEN** the candidate section MUST include `%2` and `%3` sorted by `(session_name, window_index, pane_id)` and MUST NOT include `%7`

### Requirement: Enter swaps selected pane with active slot across sessions
The Stage 11 cockpit SHALL provide exactly two equivalent swap triggers: pressing `Enter` on a selected candidate, and double-clicking a candidate row (see the double-click requirement). Both triggers MUST route through the same activation sequence: restore-before-swap pre-step (see the restore requirement), then the existing layout action service swap with the selected pane ID and active-slot pane ID, then a rebuild of cockpit state from a fresh tmux scan.

#### Scenario: Candidate scope and pane addressing
- **WHEN** the cockpit determines which panes can be swapped
- **THEN** Candidates are scoped to the cockpit session（見 candidate-section requirement）；the swap mechanism itself remains session-agnostic（pane id 定址）.

#### Scenario: Keyboard path has a single action authority
- **WHEN** the work list handles the `enter` key
- **THEN** The keyboard path MUST have a single action authority: the work-list widget's own `enter` binding delegates to the app swap action, and the app MUST NOT keep a duplicate `on_key` enter special-case.

#### Scenario: Selected candidate swaps into active slot
- **WHEN** the active slot is `%4`, the selected candidate is `%12`（cockpit session）, and the operator presses `Enter`
- **THEN** the cockpit MUST invoke a swap from `%12` to `%4` and MUST refresh pane state from tmux after the swap

#### Scenario: Enter triggers exactly one swap
- **WHEN** the work list is focused and the operator presses `Enter` once on a selected candidate
- **THEN** the layout action service MUST receive exactly one swap invocation

### Requirement: Startup fails when cockpit pane cannot identify its session
The Stage 11 cockpit SHALL preserve the existing missing-cockpit-pane startup failure behavior. If the cockpit pane ID cannot be found in the all-session pane scan, startup MUST print the existing error path and exit with status `1`.

#### Scenario: Missing cockpit pane keeps existing failure path
- **WHEN** the cockpit starts with cockpit pane ID `%0` and the all-session tmux scan contains no pane `%0`
- **THEN** the cockpit MUST exit with status `1` and MUST NOT guess a cockpit session

### Requirement: Cockpit provides footer and modal hotkey help
The Stage 11 cockpit SHALL provide short descriptions for visible bindings in the footer and SHALL bind `?` to a modal help screen. The modal MUST list the cockpit bindings — including `j`（JOBS 收合）and the double-click swap trigger — and explain the multi-session pane-listing and swap behavior. Pressing `Esc` in the modal MUST dismiss it.

#### Scenario: Question mark opens and escape dismisses help
- **WHEN** the cockpit is running and the operator presses `?`
- **THEN** the cockpit MUST show the help modal
- **WHEN** the operator presses `Esc` while the help modal is active
- **THEN** the cockpit MUST dismiss the help modal and return to the cockpit screen

#### Scenario: Help content covers new interactions
- **WHEN** the operator opens the help modal
- **THEN** the modal MUST describe the `j` JOBS toggle and the double-click swap trigger

### Requirement: Work list identifies minicom panes even under a wrapper process
The Stage 11 cockpit SHALL label a pane that is running `minicom` by its serial console identity (e.g. `minicom COM0`) even when `minicom` was launched indirectly through a wrapper process, such that tmux reports the pane's current command as a shell (`bash`/`sh`/`zsh`/`dash`/`ash`/`fish`) rather than `minicom`.

#### Scenario: Shell pane without a usable title
- **WHEN** the cockpit derives the label of a pane
- **THEN** When a pane has no usable title (empty, or equal to the host short name) and its tmux command is a shell, the cockpit SHALL attempt tty-based minicom detection (scanning the pane's tty for a `minicom` process and reading its COM port from its arguments) and, when a minicom process is found, SHALL use the derived `minicom COMx` label. When no minicom process is found on that tty, the cockpit SHALL fall back to the existing current-path (cwd basename) label. Panes whose tmux command is already `minicom` MUST keep their existing direct detection behavior unchanged.

#### Scenario: Detection matches the binary and stays bounded
- **WHEN** the cockpit scans processes for `minicom`
- **THEN** Detection MUST identify the minicom **binary** (the process whose command name is `minicom`), not any process whose arguments merely contain the substring `minicom`; a benign process such as `man minicom` or an editor opening a `serialwrap-minicom` script MUST NOT be labeled as a minicom session. The per-refresh scan MUST be bounded — the cockpit MUST NOT issue an unbounded, per-pane process query on every refresh — and MUST fail soft (a slow, absent, or undecodable process query yields no label rather than blocking or raising).

#### Scenario: Wrapped minicom pane is labeled by its COM port
- **WHEN** a candidate pane has an empty title, its tmux `pane_current_command` is `bash` (a `serialwrap-minicom` wrapper), and a `minicom` process bound to `COM0` is running on that pane's tty
- **THEN** the cockpit MUST derive the pane summary as `minicom COM0` and MUST NOT fall back to the current-path basename

#### Scenario: Non-minicom shell pane still falls back to current path
- **WHEN** a candidate pane has an empty title, its tmux `pane_current_command` is `bash`, and no `minicom` process is running on that pane's tty
- **THEN** the cockpit MUST fall back to the current-path basename for the pane summary

#### Scenario: Directly launched minicom keeps existing detection
- **WHEN** a candidate pane has an empty title and its tmux `pane_current_command` is `minicom`
- **THEN** the cockpit MUST derive the pane summary from the existing minicom detection path unchanged

#### Scenario: Benign process containing the minicom substring is not mislabeled
- **WHEN** a candidate pane has an empty title, its tmux `pane_current_command` is a shell, and the only `minicom`-containing process on its tty is a benign command such as `man minicom` or an editor opening a `serialwrap-minicom` script (no actual `minicom` binary)
- **THEN** the cockpit MUST fall back to the current-path basename and MUST NOT label the pane as minicom

### Requirement: Cockpit renders a three-layer vertical layout without a detail panel
The Stage 11 cockpit SHALL render, top to bottom: brand banner, WORK pane list, and JOBS panel. The cockpit MUST NOT render a `#pane-detail` widget. The WORK list SHALL flex to fill remaining height（`1fr`）with a minimum of 5 rows; the JOBS panel SHALL auto-size to content with a maximum height of 12 rows including its border.

#### Scenario: Three layers in order and no detail widget
- **WHEN** the cockpit mounts
- **THEN** the widget tree MUST contain banner, work list, and jobs panel in that vertical order and MUST NOT contain `#pane-detail`

#### Scenario: Small terminal preserves WORK minimum height
- **WHEN** the cockpit runs in an 80×15 terminal
- **THEN** the WORK list MUST retain at least 5 rows and the JOBS panel MUST be clipped from the bottom first

### Requirement: Double-click on a work-list candidate triggers the swap action
The Stage 11 cockpit SHALL treat two `ListView.Selected` events on the same candidate `pane_id` within 0.4 seconds as a double-click and MUST invoke the same swap action as `Enter`. Detection state SHALL be keyed by `pane_id`（not row index）with an injectable clock. A successful swap trigger（any source）MUST clear the pending first click. The keyboard `enter` path MUST NOT emit `Selected`（the work-list widget overrides `action_select_cursor` to delegate directly to the swap action）.

#### Scenario: Events that interrupt or do not belong to the gesture
- **WHEN** the handler receives a `Selected` event
- **THEN** The handler MUST ignore `Selected` events whose list view is not the work list（without touching gesture state）, and MUST treat a work-list click on the ACTIVE row or on an item without `pane_id` as gesture interruption（clearing the pending first click）.

#### Scenario: Double-click within threshold swaps
- **WHEN** the operator clicks candidate `%12` twice within 0.4 seconds
- **THEN** the cockpit MUST invoke the swap action for `%12` exactly once

#### Scenario: Slow second click does not swap
- **WHEN** the operator clicks candidate `%12` twice with more than 0.4 seconds between clicks
- **THEN** the cockpit MUST NOT invoke the swap action and MUST record the second click as a new first click

#### Scenario: Intervening ACTIVE-row click interrupts the gesture
- **WHEN** the operator clicks candidate `%12`, then the ACTIVE row, then candidate `%12` again, all within 0.4 seconds
- **THEN** the cockpit MUST NOT invoke the swap action and MUST treat the third click as a new first click

#### Scenario: Double-click on the ACTIVE row is a no-op
- **WHEN** the operator double-clicks the ACTIVE row
- **THEN** the cockpit MUST NOT invoke the swap action

### Requirement: Restore-before-swap bounds pane displacement
The Stage 11 cockpit SHALL maintain a single in-memory displacement record `(occupant_pane_id, displaced_pane_id)` and SHALL run every activation through the sequence: if a record exists and both panes are present in the latest snapshot, first swap the occupant back with the displaced pane（restore）.

#### Scenario: Outcomes of the restore pre-step
- **WHEN** the restore pre-step is evaluated for an activation
- **THEN** on restore success where the activation target equals the displaced pane, the activation is complete without a further swap; on restore failure the cockpit MUST clear the record, notify, and abort the activation without performing the main swap; if either recorded pane is absent the record is dropped silently.

#### Scenario: Record and re-scan after an activation
- **WHEN** an activation finishes or the cockpit starts up
- **THEN** The main swap on success MUST set the record to the new pair; on failure the record stays cleared and the cockpit notifies. Every terminal outcome MUST be followed by a fresh tmux re-scan. The record MUST reset to empty on cockpit startup.

#### Scenario: Second activation restores the first displaced pane
- **WHEN** the operator activates `%12`（displacing `%4`）and then activates `%15`
- **THEN** the cockpit MUST first swap `%12` back with `%4` and then swap `%15` into the active slot, leaving at most one displaced pair

#### Scenario: Activating the displaced pane completes via restore only
- **WHEN** the displacement record is `(%12, %4)` and the operator activates `%4`
- **THEN** the cockpit MUST perform exactly one swap（the restore）, MUST NOT perform a self-swap, and MUST clear the record

#### Scenario: Restore failure aborts the activation
- **WHEN** the restore swap fails with an error
- **THEN** the cockpit MUST clear the record, notify the operator, MUST NOT perform the main swap, and the next activation MUST proceed as a plain swap

#### Scenario: Missing recorded pane drops the record
- **WHEN** either recorded pane is absent from the latest snapshot and the operator activates a candidate
- **THEN** the cockpit MUST drop the record without notification and perform the main swap directly

### Requirement: JOBS panel is collapsible
The Stage 11 cockpit SHALL bind `j` to toggle the JOBS panel between expanded（default）and collapsed. Collapsed height MUST be at most 3 rows and the border title MUST show `JOBS ▸ N slices` with `N` refreshed on every refresh tick. The toggle MUST be inert while a modal is open. The collapsed state SHALL be in-memory only and reset on restart.

#### Scenario: Toggle collapses and expands
- **WHEN** the operator presses `j` with the JOBS panel expanded
- **THEN** the JOBS panel MUST collapse to at most 3 rows showing `JOBS ▸ N slices`
- **WHEN** the operator presses `j` again
- **THEN** the JOBS panel MUST expand to auto height capped at 12 rows

#### Scenario: Toggle is blocked while a modal is open
- **WHEN** the help modal is open and the operator presses `j`
- **THEN** the JOBS panel state MUST NOT change

### Requirement: JOBS panel ingests workflow-run status without losing legacy slice compatibility
The Stage 11 cockpit SHALL ingest JOBS data from both legacy slice-style manager status entries and the
workflow-run status plane. When a manager entry lacks `slice_id`, `id`, `name`, or `title` but carries
`work_id` or `run_id`, the cockpit MUST still surface the row. For workflow-run rows the cockpit MUST
preserve `repo`, `current_phase`, `run_id`, and the human-readable `blocking_reason.detail` when present.

#### Scenario: Legacy and unclaimed entries stay supported
- **WHEN** manager status contains legacy `slice` entries or lacks `not_claimable`
- **THEN** The cockpit SHALL continue to accept legacy `slice` entries unchanged. `status.not_claimable` entries MUST surface as a synthetic `未認領` phase, and a missing `not_claimable` key MUST be treated as an empty list.

#### Scenario: workflow-run rows without legacy identifiers are still shown
- **WHEN** manager status `in_flight` or `attention` contains `workflow_run` entries with `work_id`,
  `current_phase`, `run_id`, and `blocking_reason`, but without `slice_id`, `id`, `name`, or `title`
- **THEN** the JOBS panel MUST render those entries instead of dropping them
- **AND** the rendered reason MUST prefer `blocking_reason.detail` over machine `reason` when both are present

#### Scenario: not_claimable rows become an unclaimed phase
- **WHEN** manager status includes `not_claimable` items with `work_id` and `next_step_hint`
- **THEN** the JOBS panel MUST render them as phase `未認領`
- **AND** absence of the `not_claimable` key MUST NOT fail rendering

### Requirement: JOBS panel groups work on project, stage, and agent axes
The Stage 11 cockpit SHALL provide three JOBS grouping axes: `project`, `stage`, and `agent`. Pressing `g`
MUST cycle them in the order `project → stage → agent → project`, and the JOBS border subtitle MUST show
`[by <axis>]` for the active axis. The project axis SHALL group by repo, the stage axis by `current_phase`,
and the agent axis by the derived persona mapping (`claim` / `ship` → manager, `define` / `plan` → planner,
`build` → builder, `verify` / `review` → reviewer).

#### Scenario: Sorting and expansion state across axes
- **WHEN** the JOBS panel renders groups on any axis
- **THEN** Group sorting MUST surface human-actionable or in-flight work before `claim` backlog, `recent_done`, and `未認領` rows. Expansion state MUST be preserved per axis within the running cockpit session.

#### Scenario: operator cycles axes without losing per-axis expansion
- **WHEN** the operator presses `g` three times while the JOBS panel is open
- **THEN** the cockpit MUST cycle the subtitle through `[by stage]`, `[by agent]`, and back to `[by project]`
- **AND** groups expanded on one axis MUST still be expanded when the operator returns to that axis

#### Scenario: claim backlog stays below active pipeline work
- **WHEN** the JOBS data contains in-flight rows, `claim` rows, `recent_done` rows, and `未認領` rows
- **THEN** groups containing human-actionable or in-line pipeline work MUST sort before claim backlog
- **AND** `recent_done` groups MUST sort below active pipeline work
- **AND** `未認領` groups MUST sort last

#### Scenario: project axis keeps recent_done rows inside their repo group
- **WHEN** workflow-run rows and legacy `recent_done` rows from the same repo appear together on the project axis
- **THEN** the cockpit MUST keep those `recent_done` rows inside the repo group instead of splitting them into
  standalone `wf-*` groups

### Requirement: JOBS rows show semantic counts and safe detail lines
The Stage 11 cockpit SHALL render the JOBS border title as `JOBS · N 件` with non-zero suffix counts for
`在管線`, `待認領`, and `不可認領`. JOBS tree rows that carry actionable detail MUST keep that detail in child
rows, but those detail rows MUST be collapsed by default to preserve the 12-line viewport. Workflow-run detail
rows MUST show the available `next_actions` and `run_id` instead of emitting a `cortex slice-action` command
that lacks fail-closed parameters.

#### Scenario: Claim row awaiting dispatch
- **WHEN** a `claim` row has not been dispatched
- **THEN** A `claim` row awaiting dispatch MUST state `尚未派工`.

#### Scenario: workflow-run detail avoids invalid slice-action commands
- **WHEN** a `workflow_run` row is `needs_human` and carries `next_actions=["retry-build","abandon"]` plus
  `run_id="run-xyz"`
- **THEN** its detail row MUST include `retry-build|abandon` and `run-xyz`
- **AND** the detail row MUST NOT render a `cortex slice-action` command

#### Scenario: needs-human detail rows start collapsed
- **WHEN** a group or row with actionable detail is mounted in the JOBS tree
- **THEN** the detail child MUST exist
- **AND** that detail child MUST be collapsed until the operator expands it

#### Scenario: claim rows identify undispatched work
- **WHEN** a `claim` row requires human attention before a run exists
- **THEN** its detail MUST state `尚未派工`
- **AND** the cockpit MUST NOT render a workflow action command for that row

### Requirement: Missing authority remains unknown in job projections
The cockpit SHALL preserve supplied submitted, running, blocked, failed and completed states.
Absent, blank, null or non-text state fields MUST render as unknown rather than infer running
from in_flight/slices membership or success from recent_done membership. Recent failures MUST
remain distinguishable from successful completions. An archived lifecycle marker MUST remain
visible alongside its independent gate outcome; recent_done history MUST NOT count as live work.

#### Scenario: Missing state is not promoted to execution or completion
- **WHEN** an in_flight, workflow_run, slices or recent_done item has no usable state
- **THEN** its state and visible status SHALL remain unknown with neutral styling

#### Scenario: Archived failed work remains historical failure
- **WHEN** a recent_done item carries a failed gate outcome or archived run_status
- **THEN** the projection SHALL preserve failure or archived respectively, retaining both when supplied
- **AND** it SHALL exclude that historical row from the active job count
