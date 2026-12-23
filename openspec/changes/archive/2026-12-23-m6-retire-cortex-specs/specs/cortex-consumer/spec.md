## REMOVED Requirements

### Requirement: SHA pin 依賴
**Reason**: Thala M6 起主 repo 不再依賴 `paulsha-cortex`。
**Migration**: `pyproject.toml` 不得再宣告此套件；發行檢查與 CI 驗證依賴閉包不含它。

### Requirement: 允許 import 面限定
**Reason**: 主 repo 不再有任何允許的 `paulsha_cortex` import。
**Migration**: `scripts/check_import_surface.py` 拒絕所有舊治理平面 import；編排狀態改經 Thala 的唯讀 consumer socket 查詢（`paulshaclaw/thala/`）。

### Requirement: cortex 零 hippo 依賴
**Reason**: 此需求約束的是已退役的外部套件，主 repo 不再安裝或驗證它。
**Migration**: 無。

### Requirement: 對齊測試以主 repo 為契約交會點
**Reason**: 主 repo 不再同裝 hippo 與 cortex，跨包對齊測試已刪除。
**Migration**: hippo 端契約由 `hippo-consumer` 維持。

### Requirement: path-split 相容與零資料遷移
**Reason**: cortex daemon、CLI 與 control client 已不在使用範圍。
**Migration**: `~/.agents/control`、`~/.agents/specs` 既有資料原地保留，paulshaclaw 不再讀寫。

### Requirement: monitor 監控集 merge 契約
**Reason**: cortex monitor 已退役，主 repo 不再啟動或設定它。
**Migration**: 狀態由 Thala monitor 提供，見 README §E。

### Requirement: systemd cutover 協議
**Reason**: 主 repo 不再安裝、啟用或切換任何編排平面的 systemd 單元。
**Migration**: 裝過舊版的機器依 README §D 手動停用舊單元並移除舊套件。
