"""paulshaclaw.launcher — 正式（release）啟動路徑（#288）。

與 dev 路徑（scripts/start.sh）的邊界：
- 本套件是 `paulshaclaw` console script 的家，行為與 start.sh 對等；
- 與 `psc`（paulshaclaw.cli，相容 dispatcher）語意分離，互不 import；
- hippo 只以 subprocess 模組字串觸碰，不做 runtime import；Thala M6 起不再啟動
  或 import 任何編排平面（scripts/check_import_surface.py 為守門）。
"""
from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

try:
    __version__ = _version("paulshaclaw")
except PackageNotFoundError:  # 未安裝（直跑原始碼樹）時的 fallback
    __version__ = "0+unknown"
