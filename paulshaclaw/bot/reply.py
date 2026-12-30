from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Mapping, Sequence

from paulshaclaw.bot.listener import TelegramApiClient, TelegramApiError, load_bot_settings
from paulshaclaw.config import paths
from paulshaclaw.core.agent_attach import pane_pid_of
from paulshaclaw.core.config import load_config


@dataclass(frozen=True)
class ReplyTarget:
    user_id: int
    chat_id: int


@dataclass(frozen=True)
class PaneTarget:
    """reply-to 對應表查到的 pane；pane_pid 為舊格式紀錄時為 None。"""

    pane_id: str
    pane_pid: int | None


class TelegramChatBindingStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def remember(self, *, user_id: int, chat_id: int) -> None:
        payload = self._load()
        payload[str(int(user_id))] = int(chat_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def lookup_chat_id(self, user_id: int) -> int | None:
        payload = self._load()
        raw_value = payload.get(str(int(user_id)))
        if raw_value is None:
            return None
        return int(raw_value)

    def resolve_targets(self, *, allowed_user_ids: Sequence[int], source_user_id: int | None) -> list[ReplyTarget]:
        if source_user_id is not None:
            if source_user_id not in allowed_user_ids:
                raise ValueError(f"source user {source_user_id} 未授權")
            chat_id = self.lookup_chat_id(source_user_id)
            if chat_id is None:
                raise ValueError(f"找不到 source user {source_user_id} 對應的 Telegram chat 綁定")
            return [ReplyTarget(user_id=source_user_id, chat_id=chat_id)]

        targets: list[ReplyTarget] = []
        for user_id in allowed_user_ids:
            chat_id = self.lookup_chat_id(user_id)
            if chat_id is None:
                continue
            targets.append(ReplyTarget(user_id=user_id, chat_id=chat_id))
        if not targets:
            raise ValueError("找不到任何 allow user 的 Telegram chat 綁定")
        return targets

    def _load(self) -> dict[str, int]:
        if not self.path.exists():
            return {}
        with self.path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            raise ValueError(f"Telegram chat bindings 格式錯誤: {self.path}")
        resolved: dict[str, int] = {}
        for key, value in payload.items():
            resolved[str(int(key))] = int(value)
        return resolved


class TelegramReplyBridge:
    def __init__(
        self,
        *,
        client: TelegramApiClient,
        bindings: TelegramChatBindingStore,
        allowed_user_ids: Sequence[int],
        message_pane_map: MessagePaneMap | None = None,
    ) -> None:
        self.client = client
        self.bindings = bindings
        self.allowed_user_ids = tuple(int(value) for value in allowed_user_ids)
        self.message_pane_map = message_pane_map

    def reply(self, *, text: str, source_user_id: int | None, pane_id: str | None = None) -> list[ReplyTarget]:
        if not text.strip():
            raise ValueError("reply text 不可為空")
        targets = self.bindings.resolve_targets(
            allowed_user_ids=self.allowed_user_ids,
            source_user_id=source_user_id,
        )
        pane_pid = pane_pid_of(pane_id) if (self.message_pane_map is not None and pane_id) else None
        for target in targets:
            message_id = self.client.send_message(chat_id=target.chat_id, text=text)
            if self.message_pane_map is not None and message_id is not None and pane_id:
                try:
                    self.message_pane_map.remember(message_id=message_id, pane_id=pane_id, pane_pid=pane_pid)
                except (OSError, ValueError):
                    pass
        return targets


# 這四個函式是 config/secret-env/bindings/message-pane-map 預設路徑的單一事實來源。
# custom-skills/bro/scripts/reply_bridge.py（standalone 工具，不可 import
# paulshaclaw.*）鏡射了這四個路徑為字面常數 DEFAULT_CONFIG_PATH /
# DEFAULT_SECRET_ENV_PATH / DEFAULT_BINDINGS_PATH /
# DEFAULT_MESSAGE_PANE_MAP_PATH；改這裡的路徑時務必同步更新該檔，兩邊是否一致
# 由 custom-skills/bro/tests/test_reply_bridge.py 的 test_default_paths_match_facade
# 把關（issue #90）。
def default_config_path() -> Path:
    return paths.config_path("paulshaclaw.state.json")


def default_secret_env_path() -> Path:
    return paths.config_path("paulshaclaw.telegram.secret.env")


def default_bindings_path() -> Path:
    return paths.state_path("telegram-chat-bindings.json")


def default_message_pane_map_path() -> Path:
    return paths.state_path("telegram-message-pane-map.json")


class MessagePaneMap:
    """message_id → pane_id 對應表（#34），檔案型 state，flock 序列化。

    reply_bridge.py（standalone）送出 agent 回覆時寫入 Telegram message_id 與來源
    pane_id；listener.py 收到 reply 引用時讀取，路由回該 pane。有 TTL 與筆數上限，
    避免無限成長。格式為 JSON dict，與 standalone reply_bridge.py 的副本一致。
    """

    MAX_ENTRIES = 500
    TTL_SECONDS = 7 * 24 * 3600  # 7 天

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def remember(self, *, message_id: int, pane_id: str, pane_pid: int | None = None) -> None:
        """記錄 message_id 來自哪個 pane。pane_pid 是送出當時 pane 的根行程，用來確認之後仍是同一個 pane。

        舊格式（只有 pane_id 與 ts）仍可讀，讀出的 pane_pid 為 None。
        """
        if not pane_id:
            return
        entry: dict[str, object] = {"pane_id": pane_id, "ts": time.time()}
        if pane_pid is not None and pane_pid > 0:
            entry["pane_pid"] = int(pane_pid)
        with self._locked():
            payload = self._load()
            payload[str(int(message_id))] = entry
            self._evict_expired(payload)
            self._enforce_cap(payload)
            self._write(payload)

    def lookup_target(self, message_id: int) -> PaneTarget | None:
        """讀取 message_id 對應的 pane。超過 TTL 的紀錄視為不存在（讀取時也遵守期限）。"""
        with self._locked():
            payload = self._load()
            entry = payload.get(str(int(message_id)))
            if not isinstance(entry, dict):
                return None
            pane_id = entry.get("pane_id")
            if not isinstance(pane_id, str) or not pane_id:
                return None
            ts = entry.get("ts")
            if not isinstance(ts, (int, float)) or ts < time.time() - self.TTL_SECONDS:
                return None
            pane_pid = entry.get("pane_pid")
            if not isinstance(pane_pid, int) or isinstance(pane_pid, bool) or pane_pid <= 0:
                pane_pid = None
            return PaneTarget(pane_id=pane_id, pane_pid=pane_pid)

    def lookup_pane_id(self, message_id: int) -> str | None:
        target = self.lookup_target(message_id)
        return target.pane_id if target is not None else None

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        lock_path = self.path.with_suffix(".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def _load(self) -> dict[str, dict[str, object]]:
        if not self.path.exists():
            return {}
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (json.JSONDecodeError, OSError):
            return {}
        if not isinstance(payload, dict):
            return {}
        return payload

    def _write(self, payload: dict[str, dict[str, object]]) -> None:
        if not payload:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 原子寫入：同目錄暫存檔 + os.replace。直接 write_text 若中途中斷會留下
        # 半截 JSON，而 `_load()` 把 decode 失敗當空表——那等於靜默丟掉整份對應。
        tmp_path = self.path.with_name(self.path.name + ".tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, self.path)

    def _evict_expired(self, payload: dict[str, dict[str, object]]) -> None:
        cutoff = time.time() - self.TTL_SECONDS
        expired = [
            key
            for key, entry in payload.items()
            if isinstance(entry, dict)
            and isinstance(entry.get("ts"), (int, float))
            and entry["ts"] < cutoff
        ]
        for key in expired:
            del payload[key]

    def _enforce_cap(self, payload: dict[str, dict[str, object]]) -> None:
        if len(payload) <= self.MAX_ENTRIES:
            return
        sorted_items = sorted(
            payload.items(),
            key=lambda item: item[1].get("ts", 0) if isinstance(item[1], dict) else 0,
        )
        for key, _ in sorted_items[: len(payload) - self.MAX_ENTRIES]:
            del payload[key]


def load_reply_env(
    *,
    secret_env_path: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    resolved_env = dict(os.environ if env is None else env)
    resolved_path = Path(secret_env_path) if secret_env_path is not None else _default_secret_env_path(resolved_env)
    if resolved_path is None:
        return resolved_env
    if not resolved_path.exists():
        if "PSC_TELEGRAM_BOT_TOKEN" in resolved_env:
            return resolved_env
        raise FileNotFoundError(f"找不到 Telegram secret env: {resolved_path}")

    payload = _parse_env_file(resolved_path)
    payload.update(resolved_env)
    return payload


def build_reply_bridge(
    *,
    config_path: str | Path | None = None,
    secret_env_path: str | Path | None = None,
    bindings_path: str | Path | None = None,
    opener=None,
    env: Mapping[str, str] | None = None,
) -> TelegramReplyBridge:
    reply_env = load_reply_env(secret_env_path=secret_env_path, env=env)
    resolved_default_config_path = default_config_path()
    if config_path is None and "PSC_STAGE1_CONFIG" not in reply_env and resolved_default_config_path.exists():
        reply_env = dict(reply_env)
        reply_env["PSC_STAGE1_CONFIG"] = str(resolved_default_config_path)

    settings = load_bot_settings(reply_env)
    config = load_config(config_path=config_path, env=reply_env)
    bindings = TelegramChatBindingStore(
        bindings_path or reply_env.get("PSC_TELEGRAM_BINDINGS_PATH") or default_bindings_path()
    )
    map_path = reply_env.get("PSC_MESSAGE_PANE_MAP_PATH") or default_message_pane_map_path()
    return TelegramReplyBridge(
        client=TelegramApiClient(settings.token, opener=opener),
        bindings=bindings,
        allowed_user_ids=config.allowed_user_ids,
        message_pane_map=MessagePaneMap(map_path),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Send a PaulShiaBro Telegram reply to bound operator chats")
    parser.add_argument("--text", required=True, help="Reply text to send via Telegram")
    parser.add_argument("--source-user-id", type=int, help="Reply only to the source user's bound Telegram chat")
    parser.add_argument("--config", help="Stage 1 JSON config path; defaults to PSC_STAGE1_CONFIG or ~/.config/paulshaclaw/paulshaclaw.state.json")
    parser.add_argument("--secret-env", help="Telegram secret env path; defaults to PSC_TELEGRAM_SECRET_ENV or ~/.config/paulshaclaw/paulshaclaw.telegram.secret.env")
    parser.add_argument("--bindings-path", help="Telegram chat bindings JSON path; defaults to PSC_TELEGRAM_BINDINGS_PATH or ~/.agents/state/telegram-chat-bindings.json")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        bridge = build_reply_bridge(
            config_path=args.config,
            secret_env_path=args.secret_env,
            bindings_path=args.bindings_path,
        )
        targets = bridge.reply(text=args.text, source_user_id=args.source_user_id, pane_id=os.environ.get("TMUX_PANE", "").strip() or None)
        print(_format_delivery_summary(targets), flush=True)
        print(args.text, flush=True)
    except (FileNotFoundError, ValueError, TelegramApiError) as error:
        print(f"錯誤: {error}", file=sys.stderr)
        return 1
    return 0


def _parse_env_file(path: Path) -> dict[str, str]:
    payload: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError(f"Telegram secret env 格式錯誤: {path}")
        payload[key.strip()] = value.strip()
    return payload


def _default_secret_env_path(env: Mapping[str, str]) -> Path | None:
    raw_path = env.get("PSC_TELEGRAM_SECRET_ENV", "").strip()
    if raw_path:
        return Path(raw_path)
    resolved_default_secret_env_path = default_secret_env_path()
    if resolved_default_secret_env_path.exists():
        return resolved_default_secret_env_path
    return None


def _format_delivery_summary(targets: Sequence[ReplyTarget]) -> str:
    return "\n".join(f"已送出到 user={target.user_id} chat={target.chat_id}" for target in targets)


if __name__ == "__main__":
    raise SystemExit(main())
