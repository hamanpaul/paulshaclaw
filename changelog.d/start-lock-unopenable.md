---
type: fix
scope: launcher
---
- start lock 所在目錄不存在或無權限時（例如 WSL 開機未完成、`/run/user/<uid>` 尚未建立），`paulshaclaw`／`psc` 與 `scripts/start.sh` 不再誤報「start lock 被持有但 metadata 無法解讀」，改為說明真正原因；仍 fail-closed，且不會先停掉既有的操作面 units。`paulshaclaw status` 此時的 `held` 為 `null` 並附 `error`。
