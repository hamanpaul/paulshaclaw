# Thala 的 integration gate

`integration` 在每個 ship candidate 上執行。它使用 `worktree-exec` 的 Python 3.12，在同一個程序載入本次 worktree 的 `paulshaclaw`、檢查 CI 的必要匯入與匯入邊界，再用 `pytest.main` 收集 `tests/` 和 `custom-skills/bro/tests/`。

## 本機核對

由部署者提供與候選相容的唯讀相依環境，將 `PSC_GATE_DEPS` 設為其根目錄的絕對路徑。根目錄下須有 `v1/manifest.json` 與 `v1/lib/python3.12/site-packages`。清單記錄 `python`、`platform`、`dependencies` 和套件名稱到版本的 `versions`。不在這個環境安裝 paulshaclaw。從候選根目錄執行下列命令。

```sh
python3 -B .thala/gates/integration/run.py
```

入口會建立獨立的暫存家目錄，隔開設定與 tmux，停用 pytest 外掛自動載入和快取。直接執行可驗證測試結果。正式 evidence 由 runner 核對實際載入位置、入口內容及子程序後產生。

## 覆蓋範圍

新測試預設納入。初版收集 1,418 項，納入 1,301 項。v0.0.4 將另開 Python 或直接啟動 Bash 都判為可能在其他 Python 程序執行候選，因此這些測試逐項記在 [排除清單](../.thala/gates/integration/exclude.txt)，每行以定位字元隔開 pytest node ID 與原因。Git、tmux 等原生子程序仍在測試範圍內。

至少須收集 1,350 項並納入九成。收集下限用來攔截大量漏收，保留正常移除少數過時測試的空間。排除項目重複、缺少原因或已不存在也會失敗。維護清單前，先用 runner 的子程序紀錄核對每個項目。更改 gate 定義或實作時一併提高 revision。

## 核准前

在獨立 checkout 重新驗證同一份候選，依 [Tests](../.github/workflows/tests.yml) 執行全套 pytest（包含排除清單中的測試）、建置並檢查 wheel 和 sdist。送 PR 後仍須通過 CI 的安裝、部署回歸和政策檢查。
