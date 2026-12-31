# 安裝與啟動

`paulshaclaw` 是 operator shell，記憶平面（`paulsha-hippo`）是**外部 Python 依賴**（public，`pip`/`pipx` 免認證即可安裝；版本由 `pyproject.toml` 的 git+SHA pin 鎖定）。編排（Thala）不是 Python 依賴：paulshaclaw 只經 Thala 的唯讀 consumer socket 連線（見 §E）。

安裝分成兩種情境，請依身分選：

- **End-user 生產安裝**：從 GitHub Release 下載 wheel 安裝，不 clone repo（見 §A）。
- **Developer 開發安裝**：clone repo 後 editable install，含可跑測試的完整 runtime（見 §B）。

完整 release 契約（版本來源一致性、前置 gate、失敗重跑、撤回規則、distribution strategy 裁決）見 [`docs/release-contract.md`](./release-contract.md)。
安裝後的 entrypoint／import origin／Thala 唯讀查詢查核以該文件 §6.1 為準；
[薄操作層驗收紀錄](./research/2026-10-15-thin-shell-acceptance.md) 區分已安裝版本、候選程式與實測限制。

## A. 從 release artifact 安裝（end-user 生產安裝）

正式版本以 GitHub Release artifact 為 distribution authority（裁決見 release-contract §5）。
從對應 `vX.Y.Z` Release 下載 wheel（含 SHA-256 checksums 驗證），在專用 venv 安裝。

**系統前置（#325）**：`python3`、`python3-venv`、**`git`**。`git` 不可省——wheel 的
`paulsha-hippo` 依賴是 `git+https://…@<SHA>` direct reference，pip 解析時必須
呼叫系統 `git` clone；沒有 git 的機器 `pip install` 會在 step 4 以 `ERROR: Cannot find command 'git'`
exit 1，wheel 從未裝上、`paulshaclaw` 指令不存在。

```bash
# 0. 系統前置（Ubuntu / Debian）
sudo apt install python3 python3-venv git

# 1. 建立 end-user venv（不要用系統 Python，PEP 668）
python3 -m venv ~/.venv-paulshaclaw
~/.venv-paulshaclaw/bin/python -m pip install --upgrade pip

# 2. 從 vX.Y.Z Release 下載 wheel 與 checksums
#    https://github.com/hamanpaul/paulshaclaw/releases
#    下載 paulshaclaw-X.Y.Z-py3-none-any.whl 與 checksums-sha256.txt

# 3. 驗證 checksum
sha256sum -c checksums-sha256.txt --ignore-missing

# 4. 從 wheel 安裝（會依 pyproject 的 git+SHA pin 自動拉 hippo）
~/.venv-paulshaclaw/bin/python -m pip install paulshaclaw-X.Y.Z-py3-none-any.whl

# 5. 確認（不要直接打 psc：無參數的 psc 會啟動 operator shell，見下段）
~/.venv-paulshaclaw/bin/paulshaclaw --version
~/.venv-paulshaclaw/bin/python -m pip show paulshaclaw   # 顯示版本與來源
```

step 4 的 `pip install` **非零就停**，不要往下走：先 `ls ~/.venv-paulshaclaw/bin/paulshaclaw`
確認指令是否裝上；stderr 出現 `Cannot find command 'git'` 就是缺 `git`，裝好後重跑 step 4 即可。

> **為何不是 PyPI**：`paulsha-hippo` 是 `git+<url>@<SHA>` direct reference，PyPI 上傳政策不接受 direct URL 參照，故第一階段僅以 GitHub Release 分發。詳見 release-contract §5 的實測依據。

**建議改用 pipx**（指令直接進 PATH，不必進 venv；系統前置同上，**一樣需要 `git`**）：

```bash
sudo apt install pipx git && pipx ensurepath        # pipx 本身；ensurepath 後開新 shell 才看得到 ~/.local/bin
pipx install paulshaclaw-X.Y.Z-py3-none-any.whl   # 之後任何目錄直接打 paulshaclaw / psc
# 從 Thala M6 前的版本升級（手動 venv 亦同）：先做 §D，更新不會停用舊的 cortex units，也不會移除 paulsha-cortex
# 更新時先下載並驗證新 release wheel，再明確替換：
pipx install --force paulshaclaw-X.Y.Z-py3-none-any.whl
```

pipx 會自建隔離 venv 並把 `paulshaclaw`／`psc` 露出到 `~/.local/bin`，與上面手動 venv 流程等價；兩者擇一即可。`pipx install` 非零同樣先看 stderr 有無 `Cannot find command 'git'`。

### 正式啟動（`paulshaclaw` 指令，#288）

裝好 wheel 後，operator shell 的**正式啟動路徑**是 `paulshaclaw` console script——不需要 clone repo：
下例使用手動 venv；若選 pipx，將 `~/.venv-paulshaclaw/bin/paulshaclaw` 改成 PATH 上的
`paulshaclaw`，並先依 release-contract §6.1 核對其實際入口，勿混用兩份安裝。

```bash
# tmux 內啟動（含 cockpit TUI）
~/.venv-paulshaclaw/bin/paulshaclaw

# 無 tmux 的機器：不起 cockpit、常駐前景
~/.venv-paulshaclaw/bin/paulshaclaw --no-cockpit  # 等同 `paulshaclaw up --no-cockpit`

# 停掉現任 operator shell（不啟動新的）／查狀態
~/.venv-paulshaclaw/bin/paulshaclaw down
~/.venv-paulshaclaw/bin/paulshaclaw status
```

兩條啟動路徑職責分離（詳見 [release-contract §9](./release-contract.md)）：

| 路徑 | 定位 | 來源 | 版本 |
|---|---|---|---|
| `scripts/start.sh` | 開發驗證 | repo checkout | 跟著工作樹，隨時可變 |
| `paulshaclaw` | 正式啟動 | 已安裝的 release artifact | 只 pin 該 release 的版本 |

- **二擇一、後起的為主**：兩者共用同一把 start lock，新啟動的那套會先停掉既有的（process 持有者送 SIGTERM、systemd 持有者走 `systemctl --user stop`），**停不掉即 fail-closed** 明確報告、絕不兩套並存。接管邊界僅及操作面自身行程與 units，不波及 hippo 或其他平面的常駐服務。
- 與 `psc` 的區隔：`psc <子命令>` 是相容用的 **dispatcher**（coordinator/deck/monitor 已於 Thala M6 退役，只印指引），`paulshaclaw` 是 operator shell 的**啟動入口**。唯一交集是 **`psc` 不帶參數＝`paulshaclaw up`**（#357，短名直接啟動）；`down`／`status`／`--no-cockpit` 仍只有 `paulshaclaw` 有。
- **子服務起不來時**：Telegram 只設定一半，或 listener 沒有在期限內就緒（預設 40 秒），`paulshaclaw` 印出原因後以 exit 1 結束，不啟動 cockpit。dream 與 cost 提早退出不影響啟動，也不會印警告，只能從 `~/.agents/log/` 裡各自的 log 看到。Thala 不可用時 cockpit JOBS 顯示 degraded，不影響啟動。

## B. 開發安裝（clone + editable install）

```bash
# 1. 取得 operator shell
git clone https://github.com/hamanpaul/paulshaclaw
cd paulshaclaw

# 2. 建立 repo 專用 venv，並依 pyproject 強制刷新完整 operator runtime
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade --force-reinstall -e .
.venv/bin/python -m pip install pytest build
.venv/bin/python -m pytest tests/ -q  # 確認同一 operator runtime 綠
./scripts/preflight-tests.sh  # preflight 同樣使用 repo operator runtime

# 3. 要跑記憶常駐服務，用 pipx 持久安裝 hippo CLI（勿用暫存 venv）
pipx install "git+https://github.com/hamanpaul/paulsha-hippo"
```

Ubuntu 24.04 / Debian 的系統 Python 受 PEP 668 管理，請勿用 `pip install --user -e .` 繞過；上面的 repo `.venv` 流程可直接重跑以刷新 pin。`scripts/start.sh` 依序採用 `PSC_PYTHON`、repo `.venv`、`python3` 中第一個可 import `paulshaclaw` 與 `textual` 的 Python 作為 operator runtime。

## C. 部署常駐服務

```bash
# 記憶平面：dream 蒸餾常駐 + agent host hooks
hippo init && hippo install hooks && hippo install service --enable
hippo doctor          # 記憶側健檢
```

沒有 systemd 的主機改用 `hippo dream supervise`。只有 Codex 時，`hippo init` 要加 `--backend codex-headless`。

- 編排服務由 Thala 自己的部署流程管理（paulsha-thala 的 runbook）；paulshaclaw 不安裝、不啟動它。

## D. 既有機器：停用舊治理平面（Thala M6）

M6 前的 `scripts/start.sh` 與 `scripts/cutover-to-planes.sh` 會安裝並啟用 `paulsha-cortex` 的 systemd user
units。新版不再管理這些 units，也**不會替你停用**：放著不管，舊 manager 可能繼續在背景派工，或因套件已不在
而反覆啟動失敗。裝過舊版的機器請依序執行：

1. 停用舊 units（當時設過 `PSC_INSTANCE` 的話，把 `cortex` 換成該值）：

   ```bash
   systemctl --user disable --now cortex-manager.timer cortex-manager.service cortex-monitor.service
   ```

   若 `~/.agents/core/runtime/cortex-manager.env` 的 `PSC_REPO_ROOT` 指向別的 repo，這組 units 是替那個
   repo 裝的，請先確認再停用。

2. 從裝過舊版的 venv 移除舊套件，或直接刪除並重建該 venv（`pip install --upgrade --force-reinstall`
   不會移除它）。下列指令只需執行符合自己安裝方式的：

   ```bash
   .venv/bin/python -m pip uninstall paulsha-cortex                    # §B 的 repo .venv
   ~/.venv-paulshaclaw/bin/python -m pip uninstall paulsha-cortex      # §A 的手動 venv
   pipx runpip paulshaclaw uninstall paulsha-cortex                    # §A 的 pipx 安裝（paulshaclaw 自己的 venv）
   pipx uninstall paulsha-cortex                                       # 另外用 pipx 裝過 cortex CLI
   ```

   若步驟 1 決定保留那組 units，不要移除它們使用的 cortex 安裝（`cortex-manager.env` 的 `PY` 就是它們用的
   Python，通常屬於 pipx 裝的 cortex CLI），否則 units 下次啟動就會失敗；只清掉其他 venv 裡的套件。

3. 依 §B 刷新 repo `.venv`（或依 §A 換裝新 wheel）、依 paulsha-hippo 文件安裝記憶平面，並依 §E 讓
   paulshaclaw 連上 Thala 的 consumer socket。

`scripts/cutover-to-planes.sh` 已整支退役：執行時只印替代做法、不做任何事、回傳非零。

## E. 連接 Thala monitor（唯讀 consumer，WP-C6／C7）

cockpit（JOBS 與按 `m` 開的瀏覽器）與 Telegram `/manager status` 透過 Thala 的**唯讀 consumer socket**
（monitor 協定 3，一行 JSON 請求／回覆）查詢；不讀 Thala 的 SQLite、不送任何寫入。

**Thala 版本需求**：v0.0.2 以上（monitor 協定 3，並提供唯讀 consumer socket 與資料表查詢），已用 v0.0.5 實測。
v0.0.1 是協定 2，沒有這個 socket，cockpit JOBS 與 `/manager status` 查不到狀態；operator shell 其餘功能不受影響。
socket 與它的 consumer 群組由 Thala 部署端設定，方式見 paulsha-thala 的
[monitor-consumer runbook](https://github.com/hamanpaul/paulsha-thala/blob/v0.0.5/docs/runbook/monitor-consumer.md)，
執行 paulshaclaw 的帳號必須加入該群組。

| 環境變數 | 說明 |
|---|---|
| `PSC_THALA_CONSUMER_SOCKET` | consumer socket 路徑。直接部署：UID 模式 `/run/thala-<instance>/consumer/monitor.sock`、同 UID 模式 `R/consumer/monitor.sock` |
| `THALA_HOST_ROOT` | 容器部署且未設上一項時，使用 `${THALA_HOST_ROOT}/monitor-consumer/sock/monitor.sock`（bind mount 的 consumer socket） |
| `XDG_RUNTIME_DIR` | 上兩項都沒設時，若 `$XDG_RUNTIME_DIR/thala-default/consumer/monitor.sock`（同 UID 直接部署的標準位置）存在且屬於目前帳號就直接使用。只在啟動時判斷一次：Thala 比 paulshaclaw 晚啟動時要重開 paulshaclaw，或明確設定 `PSC_THALA_CONSUMER_SOCKET` |
| `PSC_THALA_POLL_SECONDS` | cockpit 背景輪詢間隔，預設與最小值皆為 30 秒，上限 3600 秒 |
| `PSC_THALA_STATUS_DEADLINE_SECONDS` | Telegram `/manager status` 查詢 Thala 的整體期限，預設 3 秒，上限 30 秒 |
| `PSC_THALA_CURSOR_PATH` | 事件 cursor 與 DB／runtime 身分的保存位置，預設 `~/.agents/state/thala-consumer/cockpit-cursor.json` |

未設定或連不上時，cockpit JOBS 與 `/manager status` 顯示「未設定」或 degraded，不會當掉；協定版本不符時顯示不相容。
`m` 瀏覽器則在展開的那個節點顯示查詢失敗的原因。
cursor 依 M6 §5.3 恢復：cursor 過期（`CursorExpired`）或 DB／runtime 身分改變時丟棄 cursor，重查 status 與 decision queue。
因為協定 3 沒有「取目前通知序號」的查詢，重查後從 `oldest - 1` 接續並重播保留期內的事件（有些已反映在剛重查的 status 裡）；
事件只是提示、處理端冪等，重播不改變結果——這是與規格「從目前的序號接續」的差異，細節見
[`paulshaclaw/thala/consumer.py`](../paulshaclaw/thala/consumer.py) 的模組說明。cursor 檔讀寫失敗只在面板標示警告，不影響顯示。

**安全 / 不入庫**：secret、token、個人狀態一律放 repo 外（`~/.config/...`、`~/.agents/...`）。請勿把任何真實密鑰、內網主機名、客戶 / 專案代號寫進 repo。
