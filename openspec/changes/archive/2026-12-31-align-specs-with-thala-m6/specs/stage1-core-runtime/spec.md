## ADDED Requirements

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
