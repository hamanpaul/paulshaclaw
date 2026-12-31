#!/usr/bin/env bash
# cutover-to-planes.sh —— 已於 Thala M6 退役（WP-C9）。
#
# 這支腳本原本把機器移植到「operator shell + 外部平面」形態：同時安裝記憶平面
# 與舊治理平面，並替舊治理平面安裝、啟用 systemd 服務。M6 起編排由 Thala 負責，
# paulshaclaw 不再安裝或啟動任何編排平面服務，故整支退役：不改 git、不建 venv、
# 不呼叫 pipx、不碰 systemd，只印出替代做法並以非零結束碼返回。
#
# 替代做法：
#   - 裝過舊版的機器：先依 docs/install.md §D 停用舊治理平面的 systemd units 並移除舊套件。
#   - operator runtime：在 repo 執行
#       python3 -m venv .venv && .venv/bin/python -m pip install --upgrade --force-reinstall -e .
#   - 記憶平面：依 paulsha-hippo 的文件安裝與初始化（hippo CLI 自帶安裝指令）。
#   - 編排狀態：設定 PSC_THALA_CONSUMER_SOCKET 指向 Thala 的唯讀 consumer socket
#     （需要的 Thala 版本見 docs/install.md §E）。
set -euo pipefail

retired_message() {
  # 只用 shell builtin（printf），不依賴 PATH 上的任何外部指令。
  printf '%s\n' \
    "[cutover] cutover-to-planes.sh 已於 Thala M6 退役，未執行任何動作。" \
    "[cutover] 裝過舊版的機器：先依 docs/install.md §D 停用舊治理平面的 systemd units 並移除舊套件，它們不會自動停用。" \
    "[cutover] operator runtime：python3 -m venv .venv && .venv/bin/python -m pip install --upgrade --force-reinstall -e ." \
    "[cutover] 記憶平面：依 paulsha-hippo 文件安裝；編排狀態：設定 PSC_THALA_CONSUMER_SOCKET（Thala 唯讀 consumer socket）。" >&2
}

if [[ "${1:-}" == "--source-only" ]]; then
  return 0 2>/dev/null || exit 0
fi

retired_message
exit 2
