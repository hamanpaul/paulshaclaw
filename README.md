> **Fact:** `paulshaclaw` 是整套系統的人類操作與產品入口；它整合 operator-facing surfaces，但不擁有 workflow lifecycle、domain verdict 或 long-term experience authority。

# paulshaclaw

> **一句話**：`paulshaclaw` 現在是個人 agent 作業系統的 **operator shell**——保留 shell / integration / operator-facing surface；**記憶平面**已遷至 [paulsha-hippo](https://github.com/hamanpaul/paulsha-hippo)，**編排**由 [paulsha-thala](https://github.com/hamanpaul/paulsha-thala) 負責（Thala M6 起取代已退役的 paulsha-cortex 治理平面），paulshaclaw 只經 Thala monitor 的**唯讀 consumer socket** 查詢狀態。（對外品牌 PaulShiaBro，吉祥物破蝦哥 🦞。）

![paulshaclaw brag demo：operator shell 接住外部平面（Thala M6 前錄製）](./docs/media/brag.gif)

*24 秒 demo。有聲高畫質版：[▶️ brag.mp4](./docs/media/brag.mp4)。*

這份 README 聚焦 **repo 定位**：哪些能力仍留在 `paulshaclaw`、哪些已拆到 `paulsha-hippo` / `paulsha-thala`，以及 operator shell 如何把三者接成可操作的日常工作面。細節規格與研究文件見 [`docs/`](./docs/) 與 [`openspec/`](./openspec/)。

---

## 心智模型：operator shell 接三個平面

```mermaid
flowchart TB
    subgraph vendors[AI coding agents（跨 vendor）]
        CC[Claude Code]
        CX[Codex]
        CP[Copilot]
    end

    subgraph shell[paulshaclaw / operator shell]
        CORE[core]
        BOT[bot]
        COCKPIT[cockpit]
        COST[cost]
        DEPLOY[deploy]
        SECURITY[security]
    end

    subgraph hippo[paulsha-hippo / memory plane]
        MEM[experience notes\nwakeup / atomize / dream]
    end

    subgraph thala[paulsha-thala / orchestration]
        CORE_T[claims / jobs / decision queue]
        MONC[monitor consumer socket（唯讀，協定 3）]
    end

    vendors -->|transcripts| MEM
    MEM -->|wake-up brief| vendors
    shell -->|operator UX / integration| vendors
    shell -->|唯讀 monitor 查詢| MONC
    shell -->|memory-facing integration| hippo
```

一句話關係：**`paulshaclaw` 是你每天碰到的 operator shell；`paulsha-hippo` 管記憶；`paulsha-thala` 管編排，paulshaclaw 只讀它的 monitor。**

---

## 哪些東西住在哪裡

| 平面 | 現在的 repo | 角色 |
|---|---|---|
| 記憶平面 | [paulsha-hippo](https://github.com/hamanpaul/paulsha-hippo) | transcript importer、atomizer、MOC、wake-up、dream、memory policy / ledger |
| 編排 | [paulsha-thala](https://github.com/hamanpaul/paulsha-thala) | claim／job 編排、decision queue、monitor；paulshaclaw 只連唯讀 consumer 入口 |
| Operator shell | **本 repo `paulshaclaw`** | `core`、`bot`、`cockpit`、`cost`、`deploy`、`security`、shell 腳本、CLI shim、operator-facing integration |

### 已遷移，但本 repo 仍保留的接點

- **記憶平面**：本 repo 透過相依 pin 與 shell/integration 邊界對接 `paulsha-hippo`；`psc memory` 只保留 tombstone 指引。
- **編排（Thala M6）**：本 repo 不 import 任何編排套件；[`paulshaclaw/thala/`](./paulshaclaw/thala/) 以 monitor 協定 3 連 Thala 的唯讀 consumer socket（cockpit JOBS 與 `m` 瀏覽器、Telegram `/manager status`）。`psc coordinator|deck|monitor` 只印退役訊息。
- **寫入入口已停用**：`/dispatch <task_id>`、`/manager tick` 與 cockpit `t` 只回停用訊息，不產生任何請求；送件與決策由主 agent 直接操作 Thala。
- **服務啟動**：[`scripts/start.sh`](./scripts/start.sh) 與 `paulshaclaw` 指令不安裝、不偵測、不啟動任何編排平面服務。

---

## 本 repo 目前聚焦什麼

| 模組 | 角色 |
|---|---|
| [`paulshaclaw/core/`](./paulshaclaw/core/) | 核心 daemon / command surface / control client glue |
| [`paulshaclaw/bot/`](./paulshaclaw/bot/) | Telegram operator 入口 |
| [`paulshaclaw/cockpit/`](./paulshaclaw/cockpit/) | TUI cockpit / pane orchestration UI |
| [`paulshaclaw/cost/`](./paulshaclaw/cost/) | provider usage / cost footer |
| [`paulshaclaw/deploy/`](./paulshaclaw/deploy/) | install / upgrade / uninstall planner |
| [`paulshaclaw/security/`](./paulshaclaw/security/) | operator-facing approval / redaction / audit helpers |
| [`paulshaclaw/observability/`](./paulshaclaw/observability/) | health / recovery baseline |
| [`scripts/`](./scripts/) | operator shell 啟動、hook、service glue |

> `monitor`、`coordinator`、`deck`、`persona`、`control` 已不再是本 repo 的實作子樹；README 不再把它們描述成仍位於 `./paulshaclaw/...` 下的可維護模組。

---

## 架構原則

- **hub-and-spoke**：Thala 持有編排權威；operator shell 只經唯讀 consumer 入口查詢（查詢是 authority，事件只是提示），提供使用者介面與整合入口。
- **artifact-first / event-first**：prompt 文字不是最終真相；canonical state 落在 artifacts、event log、`~/.agents/` 契約檔案。
- **fail-close**：handoff、scope、import surface、記憶 ingestion 任一失真就關閉，不靠隱含慣例放行。
- **最小 import 面**：本 repo runtime 不 import 任何編排平面套件（[`scripts/check_import_surface.py`](./scripts/check_import_surface.py) 守門），與 Thala 只透過版本化的 monitor 協定互動。

---

## 命名與路徑

**命名系統（勿改）**

- `paulshaclaw`：operator shell repo
- `paulsha-hippo`：記憶平面 repo
- `paulsha-thala`：編排 repo（Thala M6 起取代已退役的 `paulsha-cortex` 治理平面）
- `PaulShiaBro`：daemon / bot 對外品牌
- `psc`：CLI / env 短名
- `PoHsiaBro`：字型 / glyph 家族

**path split（三軸分層）**

- `paulshaclaw/`：本 repo code 與範本
- `~/.agents/`：私有 runtime 狀態；`~/.agents/memory` 由 **paulsha-hippo** 消費；`~/.agents/control`、`~/.agents/specs` 是 M6 前舊治理平面的路徑，paulshaclaw 已不再讀寫
- `~/.config/paulshaclaw/`：secret 與機器本地 config

**分階段生命週期（歷史脈絡）**

- Stage 1：`PaulShiaBro` daemon / bot / shell surfaces
- Stage 2：記憶基座已遷至 `paulsha-hippo`
- Stage 3：slash-command artifacts / gates
- Stage 4：persona / manager / control / deck / monitor 治理平面曾遷至 `paulsha-cortex`；Thala M6 起編排改由 `paulsha-thala` 負責
- Stage 5+：可觀測性、安全、部署加固

---

## Install

`paulshaclaw` 是 operator shell，記憶平面（`paulsha-hippo`）是**外部 Python 依賴**（public，`pip`/`pipx` 免認證即可安裝；版本由 `pyproject.toml` 的 git+SHA pin 鎖定）。編排（Thala）不是 Python 依賴：paulshaclaw 只經 Thala 的唯讀 consumer socket 連線（見 §E）。

安裝分成兩種情境，請依身分選：

- **End-user 生產安裝**：從 GitHub Release 下載 wheel 安裝，不 clone repo（見 §A）。
- **Developer 開發安裝**：clone repo 後 editable install，含可跑測試的完整 runtime（見 §B）。

完整 release 契約（版本來源一致性、前置 gate、失敗重跑、撤回規則、distribution strategy 裁決）見 [`docs/release-contract.md`](./docs/release-contract.md)。
安裝後的 entrypoint／import origin／Thala 唯讀查詢查核以該文件 §6.1 為準；
[薄操作層驗收紀錄](./docs/research/2026-10-15-thin-shell-acceptance.md) 區分已安裝版本、候選程式與實測限制。

### A. 從 release artifact 安裝（end-user 生產安裝）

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

#### 正式啟動（`paulshaclaw` 指令，#288）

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

兩條啟動路徑職責分離（詳見 [release-contract §9](./docs/release-contract.md)）：

| 路徑 | 定位 | 來源 | 版本 |
|---|---|---|---|
| `scripts/start.sh` | 開發驗證 | repo checkout | 跟著工作樹，隨時可變 |
| `paulshaclaw` | 正式啟動 | 已安裝的 release artifact | 只 pin 該 release 的版本 |

- **二擇一、後起的為主**：兩者共用同一把 start lock，新啟動的那套會先停掉既有的（process 持有者送 SIGTERM、systemd 持有者走 `systemctl --user stop`），**停不掉即 fail-closed** 明確報告、絕不兩套並存。接管邊界僅及操作面自身行程與 units，不波及 hippo 或其他平面的常駐服務。
- 與 `psc` 的區隔：`psc <子命令>` 是相容用的 **dispatcher**（coordinator/deck/monitor 已於 Thala M6 退役，只印指引），`paulshaclaw` 是 operator shell 的**啟動入口**。唯一交集是 **`psc` 不帶參數＝`paulshaclaw up`**（#357，短名直接啟動）；`down`／`status`／`--no-cockpit` 仍只有 `paulshaclaw` 有。
- **子服務起不來時**：Telegram 只設定一半，或 listener 沒有在期限內就緒（預設 40 秒），`paulshaclaw` 印出原因後以 exit 1 結束，不啟動 cockpit。dream 與 cost 提早退出不影響啟動，也不會印警告，只能從 `~/.agents/log/` 裡各自的 log 看到。Thala 不可用時 cockpit JOBS 顯示 degraded，不影響啟動。
- **Cockpit Work Panes**：前景 Claude、Codex、Copilot、pi 與 agy 會顯示統一的 `[agent] 任務標題`；沒有可用標題時顯示 `[agent] 工作目錄`。shell／Node wrapper 透過同一 tty 的前景 process group 辨識，背景 agent 不會把一般 pane 誤標。每次 refresh 與 minicom 共用一次有 timeout 的行程掃描；查詢失敗時保留既有摘要與直接回報的 agent 名稱，不讀取 pane 內容或私人任務紀錄。

### B. 開發安裝（clone + editable install）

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

### C. 部署常駐服務

```bash
# 記憶平面：dream 蒸餾常駐 + agent host hooks（systemd 偵測 + fallback）
hippo init && hippo install hooks && hippo install service


hippo doctor          # 記憶側健檢
```

- 編排服務由 Thala 自己的部署流程管理（paulsha-thala 的 runbook）；paulshaclaw 不安裝、不啟動它。

### D. 既有機器：停用舊治理平面（Thala M6）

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

### E. 連接 Thala monitor（唯讀 consumer，WP-C6／C7）

cockpit（JOBS 與按 `m` 開的瀏覽器）與 Telegram `/manager status` 透過 Thala 的**唯讀 consumer socket**
（monitor 協定 3，一行 JSON 請求／回覆）查詢；不讀 Thala 的 SQLite、不送任何寫入。

**Thala 版本需求**：必須是支援 monitor 協定 3、且提供唯讀 consumer socket 的版本；較早的 Thala 沒有這個
socket，cockpit JOBS 與 `/manager status` 就查不到狀態（operator shell 其餘功能不受影響）。截至 2026-12-23，
paulsha-thala 的 `main`（`d5546dd`）與 `v0.0.1` 都還是協定 2，**尚未包含**這個 socket；安裝前先確認該版本的
runbook 目錄有 `monitor-consumer.md`，群組與 socket 的建立方式也在那份 runbook。socket 與它的 consumer 群組由
Thala 部署端設定，執行 paulshaclaw 的帳號必須加入該群組。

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
[`paulshaclaw/thala/consumer.py`](./paulshaclaw/thala/consumer.py) 的模組說明。cursor 檔讀寫失敗只在面板標示警告，不影響顯示。

**安全 / 不入庫**：secret、token、個人狀態一律放 repo 外（`~/.config/...`、`~/.agents/...`）。請勿把任何真實密鑰、內網主機名、客戶 / 專案代號寫進 repo。

---

## Usage

- `psc coordinator ...` / `psc deck ...` / `psc monitor ...`：已於 Thala M6 退役，只印替代做法（cockpit JOBS、`/manager status`）。
- `psc memory ...`：印出已遷移至 `paulsha-hippo` 的指引。
- [`scripts/start.sh`](./scripts/start.sh)：串起 bot、cost footer、dream 與 cockpit 所需的 operator shell 行為；不管理任何編排平面服務。
- cockpit：JOBS 的未結案 claim 依 repo 分群（群標題列 project 名稱、未結案數，有待回答／需處理／執行中時一併列出；同名 project 來自不同 owner 時標題用完整 `owner/name`；只有一個 repo 時不畫 repo 層），同一 repo 內同一 issue 有兩張以上未結案才另成 issue 群（標題 `#編號` 與張數），其餘直接列在 repo 之下。單張的列尾優先顯示 `#編號`，再顯示未分群時的 project 和分支。issue 群內只顯示分支，窄面板優先保留推導時間。各群依其中最優先的 claim 排序。最近結案（至多 50 件，新到舊）收成一個預設收合的群，展開後同樣依 repo、issue 分群；其餘在按 `m` 開的全畫面 Thala 瀏覽器：一棵樹、展開才查詢，按 enter 看全文、`r` 重查該節點、esc 返回。JOBS 的游標停在某個 claim 上時，會直接開到該 claim。各節：「執行環境」（`runtime_status`）、「診斷」（`doctor`；monitor 不計算的欄位標示「未計算」，monitor 不做的資料完整性檢查——state witness、未經 store 的變更、稽核觸發器、ops 簽收、break-glass、merge queue 內已結案的 claim——列在該節第一列，要用 Thala 的 `doctor` 指令查）、「待回答」（decision queue）、「未結案 claim」、「已結案 claim」（全部，每頁 100 件）、「資料表」（Thala 的所有資料表與筆數）。展開 claim 可看所有欄位與它的每次 job attempt，再展開 job 看輸入、結果、用量與選模紀錄（job 載入後，該列最前面是 completed 或失敗類別與結束碼）。
  - 資料表：展開一張表看最新的列，「載入更舊」往前翻，展開一列看所有欄位（NULL 顯示為 `NULL`；有值但 Thala 沒有傳回的標示「未提供」）。claim 與每次 job attempt 底下也各有一個「資料表」，只列屬於它的資料列：依欄名找出所有帶 `claim_id`（或 `job_id` 加 `attempt`，含 `origin_job_id` 這類帶前綴的）的表，再加上以其他識別碼關聯的規格、預算帳、決定時間、worktree 事件等；沒有資料的表不列。
  - 需要 Thala 支援唯讀查詢 `tables` 與 `table_rows`（協定仍為 3）；較舊的 Thala 在這些節點顯示「此版 Thala 不支援資料表查詢，或查詢失敗」，claim 底下只列得出回覆提到的 job，其他各節不受影響。
- Telegram：`/manager status` 查 Thala（open claim 數、待回答、需處理、執行中的 job）；`/manager tick` 與 `/dispatch <task_id>` 已停用（`/dispatch %<pane> <訊息>` 照常轉送到 tmux pane）。
- Telegram `/agent`（#410）：一般訊息只送到確認仍是同一個 pane 且有 agent 在跑的目標。agent 清單取啟動指令符合與 cockpit 前景辨識（Claude、Codex 等）的聯集，自動選取、`/agent stop`／`status`、`/status` 與送字前檢查共用同一份清單。偵測到多個 agent 且未 attach 時不自動選，回覆候選清單與 `/agent attach %N`；`/agent start` 成功後該 pane 即 attach；指定的 pane 已在跑 agent 時同樣 attach 並保存。送出啟動指令後有 60 秒寬限，期間 agent 尚未出現（pane 仍是 shell）不視為失效，訊息暫不送出也不排隊，agent 就緒後照常送；寬限期過仍沒有 agent 才標示失效。attach 對象（pane ID 與 pane PID）持久化於 `agent-attach.json`，重啟後沿用，失效後不改送其他 agent，需重新 attach。`/agent stop` 有 attach 時只停該 pane。佇列訊息記錄入列時的 pane PID，PID 不符或無紀錄的訊息不送，並由 listener 告知移除筆數。`/status` 列出 agent 名稱、目錄名稱、pane ID 與位置。
- **bot 主動告警**（掛在 listener 既有的 polling 迴圈，不另起常駐進程；只通知、不做容量治理）：
  - bro-queue 積壓超過 `PSC_BRO_QUEUE_ALERT_THRESHOLD_SECONDS`（預設 600 秒）未消化時告警（#275）。
  - 主機 `MemAvailable` 低於 `PSC_MEM_ALERT_LOW_MB`（預設 3072）時告警一次，附 RSS 用量前幾名（依程序名稱彙總）；回到 `PSC_MEM_ALERT_RECOVER_MB`（預設 4096）以上送恢復通知。`PSC_MEM_ALERT_DISABLED=1` 關閉（#379）。
- **磁碟容量監控**：listener 每 20 分鐘檢查 `/`，低於 `PSC_SPACE_WARN_GB=100`／`PSC_SPACE_CRITICAL_GB=50` GiB 分級通知，回到 `PSC_SPACE_RECOVER_GB=120` 才解除；`PSC_SPACE_DISABLED=1` 停用。狀態寫至 `$HOME/.agents/state/space-monitor.json`（支援 `PSC_STATE_ROOT`），有界掃描與四類建議皆不執行刪除；VHDX 未知時為 null。完整環境變數與範例見 [容量監控操作說明](docs/ops/space-monitor.md)。
  - 掃描設定：`PSC_SPACE_INTERVAL_SECONDS`（1200）、`PSC_SPACE_SCAN_SECONDS`（10）、`PSC_SPACE_TOP_N`（10）、`PSC_SPACE_SCAN_ROOTS`、`PSC_SPACE_EXCLUDES`。
  - 建議設定：`PSC_SPACE_TARGET_IDLE_HOURS`（24）、`PSC_SPACE_TMP_IDLE_HOURS`（6）、`PSC_SPACE_MERGE_TARGET`（`origin/main`）、`PSC_SPACE_CI_BRANCH_PATTERNS`（`ci/*:*-ci-*`）；`PSC_SPACE_VHDX_PATH` 可指定已確認可讀的 VHDX。
- 讀設計時，先看本 README 的 repo 定位，再對照 [`docs/`](./docs/)、[`openspec/`](./openspec/) 與外部 repo（paulsha-hippo、paulsha-thala）。

---

## 遷移備忘

- **#125 起**：記憶 pipeline 實作移至 `paulsha-hippo`；本 repo 保留整合與 pin。
- **cortex cutover（歷史）**：`manager / persona / control / deck / monitor` 實作曾移至 `paulsha-cortex`。
- **Thala M6（WP-C6～C10）**：paulshaclaw 不再依賴 `paulsha-cortex`；狀態改讀 Thala monitor 的唯讀 consumer socket，舊寫入入口停用，啟動入口與發行檢查都不再安裝或啟動舊治理平面。
- README 若提到 Stage 4，請視為**治理平面歷史脈絡**，而非「這些模組仍在本 repo」。

---

## 設計文件

- 架構總覽：[`docs/research/05.paulshaclaw-overview-architecture-stages-dependencies-acceptance.md`](./docs/research/05.paulshaclaw-overview-architecture-stages-dependencies-acceptance.md)
- Stage 3 生命週期 / slash-command / gate：[`docs/research/03.stage3-lifecycle-slash-commands-artifacts-phase-gating-research.md`](./docs/research/03.stage3-lifecycle-slash-commands-artifacts-phase-gating-research.md)
- Stage 4 persona / handoff / guardrail 研究脈絡（現為 cortex 治理平面歷史來源）：[`docs/research/04.stage4-persona-role-catalog-handoff-guardrails-research.md`](./docs/research/04.stage4-persona-role-catalog-handoff-guardrails-research.md)
- 記憶路由：[`paulsha-hippo/routing.md`](https://github.com/hamanpaul/paulsha-hippo/blob/main/paulsha_hippo/routing.md)
- 規格與變更：[`openspec/`](./openspec/)
- Release 契約與 distribution strategy：[`docs/release-contract.md`](./docs/release-contract.md)

---

## Version

當前版本見 [`VERSION`](./VERSION)；變更紀錄見 [`CHANGELOG.md`](./CHANGELOG.md)。

查詢已安裝版本：

```bash
pip show paulshaclaw                       # 顯示版本
python -c "import paulshaclaw; print('ok')"  # 確認可 import
```

### Release recovery / 撤回

- **回滾到上一穩定版本**：從上一個 `vX.Y.Z` GitHub Release 下載 wheel，在目標 venv
  `pip install --force-reinstall <舊版 wheel>`。runtime 狀態（`~/.agents/`）不隨 artifact 變動，
  回滾 operator shell 不會動到 state/secret。
- **不把「刪除 GitHub Release」當唯一 rollback**：建議先在 Release 說明標記撤回並保留 artifact
  供稽核，再停止推薦安裝；刪除 Release 與 tag 為最後手段且需 owner 裁決。完整撤回流程見
  [`docs/release-contract.md`](./docs/release-contract.md) §4.3。

### 部署操作 runbook（upgrade / rollback / uninstall）

> 以下命令把 immutable release artifact 套用到 host，完整契約見
> [`docs/release-contract.md`](./docs/release-contract.md) §8。所有命令的 `--apply` 才會
> 實際執行；不加 `--apply` 只印 command plan。state / secret 一律預設保留。
> 所有命令皆可加 `--home-dir <dir>` 顯式隔離落點（預設走 `PSC_HOME_ROOT` / `$HOME`）；
> 詳見 §8.7 的家目錄隔離防線。

#### footer agent / account 選擇

- `install` / `upgrade --apply` 在有 TTY 且未帶 `--footer` 時，會以 SelectionList TUI 勾選要顯示的 footer providers/accounts。
- headless / CI / 未帶 `--apply` 不會跳互動式 UI；JSON report 仍會帶 `detected_agents` 與 `footer_selection`。
- 明確指定時可用 `--footer codex,claude,copilot:haman:arc,agy`、`--footer copilot`（啟用目前已設定的全部 copilot accounts）或 `--footer none`。agy 比照 copilot 支援 `--footer agy:<label>[:<label>...]`（多帳號子集）與裸 `agy`（啟用目前已設定的全部 agy accounts）；與 copilot 不同的是，agy 遇到**尚未在 yaml 宣告**的 label 會直接新建一筆 `{id, label, enabled: true}` 條目而非報錯 —— accounts[] 一律只來自這裡的顯式宣告或 TUI／`--footer` 操作，不會主動枚舉或讀取 `~/.gemini/google_accounts.json` 等任何帳號檔。install TUI 有 `accounts[]` 時會在 `agy` 父列下展開各帳號子列可個別勾選，但 TUI 本身只能 toggle 既有條目、不會新建。label 含 `:` 或 `,` 無法經 `--footer` 正確表達（會被切成多個 label，可能新建非預期的垃圾條目）：這類 label 只能用 yaml 直接宣告 `accounts[]`，勿經 `--footer`。
- 寫回只更新 `cost.providers.*.enabled` 與 account 的 `enabled`，其餘 `label` / `monthly_allowance` / `org` 保留；若 `~/.config/paulshaclaw/paulshaclaw.yaml` 尚不存在，會以 bundled sample 建立。agy 例外：`--footer agy:<label>` 遇到未宣告的 label 會新建 `accounts` 條目（`accounts` 鍵原本不存在時也會一併新建），不是純粹的「只更新 enabled」。
- 設定寫回會由 PyYAML 重寫整份 `paulshaclaw.yaml`：key 順序會盡量保留，但 YAML 註解與原始排版不保證保留；原檔會先備份成 `paulshaclaw.yaml.bak-<UTC 時戳>`，同秒重跑也不覆寫既有備份。
- JSON report 的 `footer_selection.enabled.agy`：未宣告 `accounts[]` 時維持既有的 bool；一旦 `accounts[]` 非空，改成 `{<account_id>: bool}`（與 `enabled.copilot` 同形狀）。 例外：宿主沒有 PyYAML（無法讀 yaml、拿不到 account_id）的降級路徑只能以 `--footer` 給的 label 當 key（裸 `agy` 仍回 bool）。

##### Copilot 用量呈現

- footer 只顯示設定中第一個 enabled 帳號的已用用量，例如 `cpt 87%`；cockpit 顯示 `cpt: 87%`。不顯示帳號名、不展開帳號明細。
- cockpit 的完整用量列會依視窗寬度自動換行；縮窄視窗時仍保留 cdx／cc／cpt／agy 的全部用量與重置時間，不截斷尾端。
- 次帳號的 unknown、stale 或高用量不會取代主帳號。主帳號缺資料顯示 `--`，不借用其他帳號數值；主帳號 stale 仍保留 `cpt~` 標記。
- 其餘啟用帳號仍收集並保留於 snapshot JSON；逐帳號 cache 與停用／排序設定沿用。完整行為見 [Stage 8 規格](openspec/specs/stage8-cost-footer/spec.md)。

##### agy 用量來源

- `cost.providers.agy` 啟用後優先讀 agy 的 print-mode 唯讀 slash command（`agy -p "/usage" --output-format json`）：不起 agent turn、零 token、不讀任何 credential 檔（`~/.gemini/google_accounts.json`、`oauth_creds.json`、`antigravity-oauth-token` 一律不碰，`accounts[]` 的多帳號設定同樣不改變這條零讀取守衛）。`/usage` 本身不含帳號識別，故多帳號模式下的用量一律附掛到**第一個 enabled 帳號**（`active_account`）；若 `accounts[]` 非空但全部 disabled，agy 視為未生效（不 collect、不出現在 footer），即使頂層 `enabled: true`。
- 單次呼叫耗時約 2.5～4s，故以 `refresh_seconds`（預設 300s）節流：sidecar `~/.agents/state/cost/agy_usage.json`（owner-only，只存 `attempted_at`／`fetched_at`／`note`／`windows`，不存 CLI 原始輸出；`windows` 只存 CLI 的原始解析值，絕不在寫入前 roll-forward）。一輪只有兩種結果：兩個視窗都解析成功時整塊替換 `windows`／`fetched_at`＝now／`note`＝null；其他任何情況（`timeout`／`nonzero`／`invalid-json`／`status-not-success`／`group-missing`／`window-unparsed`／`cli-missing`，PATH 上找不到 `agy` 也算一次失敗嘗試）都只更新 `attempted_at`／`note`，`windows`／`fetched_at` 原樣不動——不再 merge、不再有 per-window `fetched_at`。`attempted_at` 只決定要不要節流；`fresh`／`stale` 只看 `fetched_at` 是否落在 `refresh_seconds` 內。過期視窗只在 `fresh` 時才於**呈現層**（不影響 sidecar 內容）roll-forward；`stale` 狀態下不會被歸零，其 `reset_at` 若已過期，footer 顯示 `(exp)` 而非過去的時鐘時間或假造的 `0%`。新增 `stale_max_age_seconds`（預設 3600）：`fetched_at` 比它更舊時該輪不輸出視窗（sidecar 檔仍保留），落到既有 `local_fallback`（讀本地 state.json）或 `unknown`，`note` 保留最後失敗原因。讀到升級前的舊格式 sidecar（第三輪的 per-window `fetched_at`，或更早、只有單一頂層 `fetched_at` 的版本）不會炸：取可得的最舊 `fetched_at`（或視為無 `fetched_at`），下一次實際寫入即升級為現行格式。
- `group`（預設 `gemini`，可設 `3p`）依 bucket id 前綴（`gemini-*` / `3p-*`）選取 five_hour／weekly 兩個視窗；`cli_path` 未指定時在 PATH 上找 `agy`。
- footer／cockpit 呈現：有視窗資料時 agy 比照 `cdx`／`cc` 顯示 `agy 5h:N%(reset) wk:N%(reset)`；沒有時維持原本 `agy N%` / `agy ?` 呈現。宣告 `accounts[]` 後，segment 名稱從 `agy` 換成 `agy/<active 帳號 label>`（例如 `agy/work 5h:..(..) wk:..`、`agy/work ?`）；沒有 `accounts[]` 時逐字元不變，仍是 `agy`。這只是顯示別名——`/usage` 本身不含帳號識別，實際讀到的用量仍只反映目前登入 agy 的那個帳號，並非真的分帳號查詢。頂層 `label` 與 `accounts[]` 的優先序：宣告 `accounts[]` 後 footer 顯示名一律取第一個 enabled 帳號的 label，頂層 `label` 只在無 `accounts[]` 時生效。

##### 用量來源、已用百分比與新舊規則（#408）

- 所有來源（`cdx`、`cc`、`agy`）的 footer／cockpit 數字一律是**已用**百分比。
- 每個視窗都記錄觀測時間（`observed_at`）。超過 **30 分鐘** 的讀數標為舊值並附上「多久以前」（例如 `47m前`）；超過 **6 小時** 顯示 `--`。`carry_forward`（Thala 或某來源暫時拿不到資料時沿用上一輪）同樣不超過 6 小時。
- 視窗的重置時間已過、而之後沒有新觀測時，顯示 `已重置待更新`，**不推定為 0%**。
- `cdx`（本機）：讀取 `~/.codex/sessions` 最近幾個 session 檔的**尾端**（不受檔案大小影響，稀疏或數 GB 的檔案同樣只讀尾端一小段），在 `token_count` 紀錄中以**紀錄自身的時間戳**取最新一筆；檔案修改時間不代表觀測時間。只有週額度的讀數也成立（依 `window_minutes` 分類，不靠欄位位置）。只採方案本身的額度（`limit_id` 為 `codex` 或未提供），沒有額度視窗的紀錄略過。本機沒有讀數時才走網路備援，依 `limit_window_seconds` 以相同規則分類。
- `cc`：Claude Code statusLine 寫入的 sidecar（每個視窗帶 `observed_at`；舊版 sidecar 以檔案時間為觀測時間）。sidecar 不存在時，`python -m paulshaclaw.cost --once` 會在 stderr 與 JSON 的 `cc.note` 說明原因與設定方式（把 `python -m paulshaclaw.cost.statusline_sidecar` 接到 Claude Code 的 statusLine）。
- Thala 週額度：`runtime_status.subscription_quotas` 的 `weekly_remaining_pct` 換算為已用（`100 - weekly_remaining_pct`），以 `weekly_observed_unix` 與本機來源比較後採較新者。同一訂閱有多個模型時取最新的觀測，時間相同取已用較高者。`agy` 只在 `group: gemini` 時採用。只走既有唯讀 consumer socket，有 `timeout_seconds`（預設 1 秒）的總期限；Thala 不可用、逾時或欄位缺漏、為 null 時略過，不影響其他來源。設定見 `cost.providers.thala`。
- **已移除**：以 `tokens // 10000` 把本機 token 數換算成百分比的估算。`local_fallback` 與 `max_age_seconds` 保留給舊設定檔，已不生效。

#### 查詢目前安裝版本

```bash
python -m paulshaclaw.deploy status --instance <name> --root-dir <dir>
# 回傳 {version, artifact_source, artifact_sha256, applied_at, command}；無紀錄印 {}
```

#### 升級（指定版本 / artifact）

```bash
python -m paulshaclaw.deploy upgrade --apply --verify \
  --instance <name> --root-dir <dir> \
  --version 0.2.0 --artifact paulshaclaw-0.2.0-py3-none-any.whl \
  --artifact-sha256 <hex>
```

- 只覆寫 `core/systemd/**`；core runtime env、state、secret 已存在即跳過（create-only）。
- 執行途中失敗會自動從 checkpoint 還原 core，report 標記 `rollback_triggered: true`。
- `--artifact` 指本地路徑會計算 SHA-256 並（若給 `--artifact-sha256`）比對，不符即 fail-closed。

#### 回滾 core plane

```bash
python -m paulshaclaw.deploy rollback --instance <name> --root-dir <dir> \
  --from-command upgrade
```

從最新一次 upgrade / uninstall 的 checkpoint 還原 core plane（systemd unit + runtime env）；
state / secret 不受影響。

#### 解除安裝

```bash
# 預設保留 state 與 secret
python -m paulshaclaw.deploy uninstall --apply --instance <name> --root-dir <dir>

# 明確連 state / secret 一起清
python -m paulshaclaw.deploy uninstall --apply --purge-state --purge-secret \
  --instance <name> --root-dir <dir>
```

disable / stop service unit → 移除 core plane → 預設保留 state/secret；只有加上
`--purge-state` / `--purge-secret` 才清除。

---

## License

MIT License，著作權人 `Copyright (c) 2026 Paul Chen (hamanpaul)`。完整條款見 [`LICENSE`](./LICENSE)。

---

## English summary

**paulshaclaw** is now the **operator shell** for a personal agent OS. The repository keeps shell / integration / operator-facing surfaces such as `core`, `bot`, `cockpit`, `cost`, `deploy`, and `security`, while two major planes live elsewhere:

- **Memory plane** → [paulsha-hippo](https://github.com/hamanpaul/paulsha-hippo)
- **Orchestration** → [paulsha-thala](https://github.com/hamanpaul/paulsha-thala) (since Thala M6; replaces the retired paulsha-cortex governance plane)

paulshaclaw reads Thala state only through the read-only monitor consumer socket (protocol 3, `PSC_THALA_CONSUMER_SOCKET`). The old write entrypoints (`/dispatch <task_id>`, `/manager tick`, cockpit `t`) are disabled, `psc coordinator|deck|monitor` are retired, and neither `scripts/start.sh` nor the `paulshaclaw` launcher installs or starts any orchestration service.
