---
type: change
---
- Thala M6（WP-C6～C10）：paulshaclaw 不再依賴 `paulsha-cortex`。新增 `paulshaclaw/thala/`（monitor 協定 3 唯讀 consumer client、§5.3 cursor 恢復契約、claim 中心顯示模型、背景 poller）；cockpit JOBS 與 Telegram `/manager status` 改讀 Thala 的唯讀 consumer socket（`PSC_THALA_CONSUMER_SOCKET`）。
- 停用寫入入口：`/dispatch <task_id>`、`/manager tick`、cockpit `t` 只回停用訊息，不產生任何請求。
- 移除 cockpit JOBS 的 `g` 鍵與 project／stage／agent 分組，改為以 claim 為中心的樹（claim 下列出 job 與原因）。
- 修正 cockpit：`m`／`?` 視窗開著時遇到 30 秒週期刷新會結束整個 app。
- 啟動入口移除舊治理平面：`pyproject.toml` pin、`psc coordinator|deck|monitor` 轉發、`scripts/start.sh` 的 ensure／fallback／存活閘門、launcher supervisor 的對應步驟；`scripts/cutover-to-planes.sh` 整支退役；發行檢查改為驗證依賴閉包不含舊套件。
- 需要支援 monitor 協定 3 且提供唯讀 consumer socket 的 Thala 版本，較早的版本查不到狀態（README §E）。`/manager status` 的整體期限可用 `PSC_THALA_STATUS_DEADLINE_SECONDS` 調整。
- 升級不會停用舊的 cortex systemd user units，也不會移除 `paulsha-cortex`；裝過舊版的機器請先依 README §D 停用並移除，否則舊 manager 可能繼續在背景派工。
