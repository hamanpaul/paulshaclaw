> **Fact:** `paulshaclaw` 是整套系統的人類操作與產品入口；它整合 operator-facing surfaces，但不擁有 workflow lifecycle、domain verdict 或 long-term experience authority。

# paulshaclaw 🦞

個人 agent 工作環境的 operator shell：在 tmux 裡看住所有 agent，離開電腦時用 Telegram 接手。
對外品牌 PaulShiaBro，吉祥物破蝦哥。

- **Cockpit**：一個畫面看完每個 pane 的 agent、編排進度與用量，雙擊就把那個 pane 換到面前。
- **Telegram**：遠端對指定的 agent 說話、收回覆，並接收記憶體與磁碟告警。
- **用量 footer**：Claude Code、Codex、Copilot、agy 的已用額度與重置時間。
- **一個指令啟動**：`psc` 會先停掉既有的那一套再啟動；停不掉就不啟動，不會兩套並存。

## 架構

```mermaid
flowchart LR
    OP([Operator])
    subgraph CLAW["paulshaclaw（本 repo）"]
        COCKPIT["cockpit TUI"]
        BOT["Telegram bot ＋ core daemon"]
        COST["用量 footer"]
        LAUNCH["launcher（psc）"]
    end
    AGENTS["tmux panes<br/>Claude Code · Codex · Copilot · pi · agy"]
    THALA["paulsha-thala<br/>編排"]
    HIPPO["paulsha-hippo<br/>記憶"]
    OP --> COCKPIT
    OP --> BOT
    LAUNCH -.->|啟動| COCKPIT
    LAUNCH -.->|啟動| BOT
    LAUNCH -.->|啟動| COST
    COCKPIT -->|換到面前| AGENTS
    BOT -->|送訊息| AGENTS
    CLAW -->|唯讀 consumer socket| THALA
    LAUNCH -.->|常駐 dream loop| HIPPO
    AGENTS -->|session 紀錄| HIPPO
    HIPPO -->|推薦筆記| AGENTS
```

| Repo | 負責 |
|---|---|
| **paulshaclaw** | 操作介面、啟動、用量、告警 |
| [paulsha-thala](https://github.com/hamanpaul/paulsha-thala) | 編排：claim、job、決策。本 repo 只讀狀態，送件與決策直接操作 Thala |
| [paulsha-hippo](https://github.com/hamanpaul/paulsha-hippo) | 記憶：蒸餾 session、整理與推薦筆記 |

各 stage 的狀態與依賴見[架構總覽](docs/research/05.paulshaclaw-overview-architecture-stages-dependencies-acceptance.md)。

## 成績

以下是記憶平面 hippo 的成績；本 repo 是操作介面，沒有自己的 benchmark。

| 項目 | 純 BM25 | 加上重排 | 條件 |
|---|---|---|---|
| NDCG@3 | 0.525 | **0.725** | 離線、60 題公開題目，相關性由模型標註 |
| Recall@3 | 0.316 | **0.507** | 同上 |
| Precision@3 | 0.472 | **0.633** | 同上 |
| 每題延遲 | — | 中位 2.2 s、p90 2.4 s | 每次約 US$0.0007 |

這只代表排序更準，不代表實際工作有提升：截至 2026-12-22，筆記的實際採用率是 7.8%，未達 40% 的目標。重排屬於 hippo 給任務系統用的選用功能，不會隨本 repo 安裝啟用。
完整數據：[重排與篩選](https://github.com/hamanpaul/paulsha-hippo/blob/c4a9fe7680beda87a10196379081af0073e57ca3/docs/h2-offline-baseline.md)、[dream 效能與採用率](https://github.com/hamanpaul/paulsha-hippo/blob/c4a9fe7680beda87a10196379081af0073e57ca3/docs/dream-performance.md)。

## Install

需要 Linux 或 WSL、`python3`、`git`（安裝時要用它取得 hippo）與 `pipx`；要用 cockpit 再加上 `tmux`。不用 pipx 的話，改裝 `python3-venv` 並依[安裝 §A](docs/install.md) 建 venv。

```bash
# 從 https://github.com/hamanpaul/paulshaclaw/releases 下載 wheel 與 checksums-sha256.txt
sha256sum -c checksums-sha256.txt --ignore-missing
pipx install paulshaclaw-X.Y.Z-py3-none-any.whl
paulshaclaw --version
```

開發安裝（需要 `python3-venv`）：

```bash
git clone https://github.com/hamanpaul/paulshaclaw && cd paulshaclaw
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade --force-reinstall -e .
.venv/bin/python -m pip install pytest build
.venv/bin/python -m pytest tests/ -q
```

| 接著要做的事 | 說明 |
|---|---|
| 設定 Thala 連線，讓 JOBS 有資料 | [安裝 §E](docs/install.md) |
| 安裝記憶服務與 agent hooks | [安裝 §C](docs/install.md) |
| 從 Thala M6 以前的版本升級，**先停用舊的 cortex 服務** | [安裝 §D](docs/install.md) |

## Usage

| 指令 | 用途 |
|---|---|
| `psc` 或 `paulshaclaw` | 在 tmux 內啟動 |
| `paulshaclaw --no-cockpit` | 沒有 tmux 的機器，只跑背景服務 |
| `paulshaclaw status`／`paulshaclaw down` | 查狀態／停止 |
| cockpit `m`、`j`、`?` | Thala 瀏覽器、收合 JOBS、按鍵說明 |
| Telegram `/status`、`/agent attach %N` | 列出 agent、指定訊息要送給誰 |
| Telegram `/manager status` | 查 Thala 的工作進度 |

## 文件

| 主題 | 文件 |
|---|---|
| 安裝、啟動、Thala 連線、舊版遷移 | [install](docs/install.md) |
| cockpit、Telegram、告警 | [usage](docs/usage.md) |
| 用量來源與帳號設定 | [cost-footer](docs/cost-footer.md) |
| 升級、回滾、解除安裝 | [deploy-runbook](docs/deploy-runbook.md) |
| 故障排除、磁碟容量監控 | [recovery](docs/ops/recovery.md)、[space-monitor](docs/ops/space-monitor.md) |
| 發版契約 | [release-contract](docs/release-contract.md) |
| 規格與變更 | [openspec](openspec/) |

## Version

目前版本見 [`VERSION`](VERSION)，變更見 [CHANGELOG](CHANGELOG.md)。用 `paulshaclaw --version` 查已安裝的版本。

## License

[MIT](LICENSE)，Copyright (c) 2026 Paul Chen (hamanpaul)。

**English**: paulshaclaw is the operator shell of a personal agent environment: a tmux cockpit, a Telegram bot and a usage footer. Orchestration lives in [paulsha-thala](https://github.com/hamanpaul/paulsha-thala) (read-only access) and memory in [paulsha-hippo](https://github.com/hamanpaul/paulsha-hippo).
