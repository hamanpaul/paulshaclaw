## Why

19 份 active spec 描述的程式已不在這個 repo：記憶規格由 `paulsha-hippo` 維護同名版本，coordinator／deck／persona 規格隨 `paulsha-cortex` 於 Thala M6 退役。留著會讓人照過期條文實作，也讓 `openspec validate --all --strict` 持續失敗。M6 的 `m6-retire-cortex-specs` 已註明這批另開 change 處理。

## What Changes

- **BREAKING** 退役下列 19 份 capability，共 157 條需求。只動規格，不改程式。
- 封存 4 個只針對這些規格的未完成提案，不套用其 delta：
  - `g2-persona-enforce`：persona 治理已隨 cortex 退役。
  - `g4-complete-tick-idempotency`：對應的 #132 已完成並關閉，程式已隨 cortex 退役。
  - `p1-memory-three-gaps`：對應的 #197 已完成並關閉，程式已移至 hippo。
  - `stage2-memory-importer-mvp-v2`：importer 已在 hippo 維護。
- `stage2-memory-governance` 有一段不屬於任何需求標題的條文（LLM promotion 的輸入視為已遮蔽，log 不得含模型輸出），隨規格一併移除；`paulsha-hippo` 同名規格逐字保留這段。
- `stage3` 規格引用的 Stage 2 記憶規格改指向 hippo。

## Capabilities

### Retired Capabilities

由 `paulsha-hippo` 維護：

- `stage2-knowledge-retitle`
- `stage2-llm-distillation`
- `stage2-memory-governance`
- `stage2-memory-prompt-retrieval`
- `stage2-memory-read-attribution`
- `stage2-memory-readback`
- `stage2-memory-usage-telemetry`
- `stage2-noise-governance`
- `stage2-session-content`

隨 `paulsha-cortex` 退役：

- `coordinator-cli`
- `coordinator-completion-tick`
- `coordinator-headless-dispatch`
- `coordinator-tick`
- `deck-compile`
- `deck-data`
- `deck-schema`
- `deck-verify`
- `persona-skills-binding`
- `stage4`

## Impact

- 規格：上列 19 份與 `stage3` 的一處引用。
- 非目標：`manager-control-plane`，以及 `stage7` 的 manager systemd 範本、`stage11-operator-cockpit` 的 JOBS 條文。它們也描述舊治理平面，但所屬規格仍有效或已通過驗證，另行處理。
