> 2026-12-31 封存：#369 已完成並關閉，對應程式已於 #395 隨 cortex 版 JOBS 移除。原因見 `close-stale-proposals`。

## 1. cockpit-jobs-recent-done-history

- [x] T1 (RED): Add fixture status data reproducing `recent_done` jobs and write a failing test asserting exclusion from active counts / collapsed UI state, confirming current behavior fails before implementation.
- [x] T2: Implement `JobRow.is_recent_done` and state-mapping logic in `models.py`.
- [x] T3: Update ingestion and `jobs_panel.py` to apply collapsed default view and tolerant handling of optional fields (`exited_at`, `run_status`).
- [ ] T4: Run and verify the existing test suite plus new tests pass with zero regressions.
- [ ] T5: Finalize governance deliverables:
  - [x] Add changelog fragment `changelog.d/369-cockpit-jobs-recent-done-history.md`.
  - [ ] Include `Closes #369` in PR metadata.
  - [x] Ensure `policy_check` passes with zero failures before merge.
