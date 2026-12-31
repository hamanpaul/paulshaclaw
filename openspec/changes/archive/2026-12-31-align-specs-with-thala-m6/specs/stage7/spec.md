## REMOVED Requirements

### Requirement: Manager systemd 範本納入三分部署 catalog
**Reason**: manager 常駐單元已隨舊治理平面退役；`tests/test_stage7_deploy_three_plane.py` 要求部署清單不得包含它們。
**Migration**: 編排服務由 `paulsha-thala` 自己的部署流程管理；舊機器依 `docs/install.md` §D 停用既有 units。
