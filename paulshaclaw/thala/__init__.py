"""Thala monitor consumer（M6 WP-C6～C10）。

paulshaclaw 只經 Thala 的唯讀 consumer 入口（unix socket，monitor 協定 3）
查詢編排狀態；不讀 Thala 的 SQLite、不 import Thala 的內部實作、不送任何寫入。

- ``monitor``：協定 3 的 client（一行 JSON 請求／一行 JSON 回覆、逾時、
  協定協商、容忍未知欄位與未知 enum 變體）。
- ``consumer``：M6 §5.3 的狀態恢復契約（cursor 保存、重播冪等、
  ``CursorExpired`` 與 DB／runtime 身分改變時重新查詢 authority）。
- ``view``：以 claim 為中心的顯示模型（cockpit JOBS 與 bot 狀態查詢共用）。
- ``poller``：背景輪詢，不阻塞 UI；Thala 不可用時回報 degraded。
"""

import logging as _logging

# 警告走 logging（呼叫端可自行接 handler）；預設不讓 lastResort 印到 stderr，
# 以免在 cockpit 的 Textual 全螢幕畫面上印出雜訊。
_logging.getLogger(__name__).addHandler(_logging.NullHandler())
