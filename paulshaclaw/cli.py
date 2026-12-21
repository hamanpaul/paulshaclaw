from __future__ import annotations

import sys
from typing import Sequence

_USAGE = (
    "usage: psc（無參數）= paulshaclaw up；down／status／--no-cockpit 請用 paulshaclaw --help\n"
)
_MEMORY_MOVED = (
    "psc memory 已遷移至 paulsha-hippo（#125 Phase 1）。\n"
    "改用：hippo <subcommand>（安裝：pipx install git+https://github.com/hamanpaul/paulsha-hippo）\n"
)
#: Thala M6（WP-C9）：舊治理平面的子命令一併退役，psc 不再轉發、也不 import 任何編排套件。
_ORCHESTRATION_RETIRED = (
    "psc {sub} 已於 Thala M6 退役：編排改由 Thala 負責，paulshaclaw 只經唯讀 consumer 入口查詢。\n"
    "狀態請看 cockpit JOBS 或 Telegram /manager status；送件與決策由主 agent 操作 Thala。\n"
)
_RETIRED_ORCHESTRATION_SUBS = {"coordinator", "deck", "monitor"}


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        # #357：`psc` 裸呼叫＝正式啟動入口 `paulshaclaw`（up）。lazy import 讓
        # 子命令路徑不必載入 launcher；旗標仍只屬 paulshaclaw。
        from paulshaclaw.launcher.cli import main as launcher_main

        return int(launcher_main([]) or 0)

    head = args[0]
    if head == "memory":
        sys.stderr.write(_MEMORY_MOVED)
        return 2
    if head in _RETIRED_ORCHESTRATION_SUBS:
        sys.stderr.write(_ORCHESTRATION_RETIRED.format(sub=head))
        return 2

    sys.stderr.write(_USAGE)
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
