"""用量來源與觀測時間規則的回歸測試（paulshaclaw#408）。

全部使用合成資料與暫存目錄；不讀真實的 Codex／Claude 設定、憑證或 Thala socket。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from paulshaclaw.cost import __main__ as cost_main
from paulshaclaw.cost.cache import load_snapshot_payload
from paulshaclaw.cost.config import AgyProviderConfig, ClaudeProviderConfig, CodexProviderConfig, CostConfig
from paulshaclaw.cost.formatter import format_footer
from paulshaclaw.cost.models import (
    OBSERVATION_EXPIRE_SECONDS,
    OBSERVATION_STALE_SECONDS,
    CostSnapshot,
    ProviderSnapshot,
    UsageWindow,
)
from paulshaclaw.cost.providers import (
    _codex_local_rate_limits,
    carry_forward_degraded,
    collect_all,
    collect_claude,
    collect_codex,
)
from paulshaclaw.cost.statusline_sidecar import update_sidecar_from_statusline
from paulshaclaw.cost.thala_quota import (
    ThalaWeeklyQuota,
    fetch_thala_weekly_quotas,
    parse_subscription_quotas,
)
from paulshaclaw.thala.monitor import ThalaUnavailable

ZONE = ZoneInfo("Asia/Taipei")
NOW = datetime(2026, 4, 29, 15, 0, tzinfo=ZONE)  # 07:00Z
EPOCH = int(NOW.timestamp())
UTC = ZoneInfo("UTC")


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _token_line(
    stamp: datetime,
    *,
    five: float | None = 61.0,
    weekly: float | None = 10.0,
    five_reset: int | None = None,
    weekly_reset: int | None = None,
) -> str:
    rate_limits = {
        "primary": None if five is None else {"used_percent": five, "resets_at": five_reset or EPOCH + 3600},
        "secondary": None if weekly is None else {"used_percent": weekly, "resets_at": weekly_reset or EPOCH + 7 * 86400},
    }
    return json.dumps({"timestamp": _iso(stamp), "payload": {"type": "token_count", "rate_limits": rate_limits}}) + "\n"


def _quota_row(subscription: str, model: str, remaining: int | None, observed: int, reset: int | None) -> dict:
    return {
        "subscription": subscription,
        "agent_model": {"harness": subscription, "model": model},
        "weekly_remaining_pct": remaining,
        "weekly_reset_unix": reset,
        "weekly_observed_unix": observed,
        "source": "real_job_event",
    }


def _write_session(root: Path, name: str, text: str) -> Path:
    sessions = root / "sessions" / "2026" / "04" / "29"
    sessions.mkdir(parents=True, exist_ok=True)
    path = sessions / name
    path.write_text(text, encoding="utf-8")
    return path


def _no_network(*_args, **_kwargs):  # pragma: no cover - must never be reached
    raise AssertionError("network must not be used when local observations exist")


def _footer(**providers: ProviderSnapshot) -> str:
    snapshot = CostSnapshot(generated_at=NOW, timezone="Asia/Taipei", cache_status="fresh", providers=providers)
    return format_footer(snapshot, use_tmux_style=False, now=NOW)


class SessionTailReadTests(unittest.TestCase):
    def test_sparse_multi_gb_session_is_collected_within_one_second(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "sessions" / "2026" / "04" / "29" / "rollout-big.jsonl"
            path.parent.mkdir(parents=True)
            head = json.dumps({"type": "session_meta", "payload": {"id": "x"}}) + "\n"
            size = 3 * 1024 * 1024 * 1024  # 3 GiB sparse file, real data only at the tail
            with path.open("wb") as handle:
                handle.write(head.encode("utf-8"))
                handle.seek(size - 1)
                handle.write(b"\n" + _token_line(NOW - timedelta(minutes=1), five=44.0, weekly=9.0).encode("utf-8"))
            if os.stat(path).st_blocks * 512 >= 1024 * 1024:
                self.skipTest("filesystem without sparse-file support; refusing to write 3 GiB")

            started = time.perf_counter()
            provider = collect_codex(
                enabled=True,
                codex_home=root,
                fetcher=_no_network,
                token_reader=_no_network,
                now=NOW,
            )
            elapsed = time.perf_counter() - started

        self.assertLess(elapsed, 1.0)
        self.assertEqual(provider.windows["five_hour"].used_percent, 44)
        self.assertEqual(provider.windows["weekly"].used_percent, 9)

    def test_half_written_tail_line_is_skipped(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            complete = _token_line(NOW - timedelta(minutes=30), five=40.0, weekly=5.0)
            _write_session(root, "rollout-a.jsonl", complete + '{"timestamp": "2026-04-29T06:5')
            windows = _codex_local_rate_limits(root, NOW)

        self.assertEqual(windows["five_hour"].used_percent, 40)
        self.assertEqual(windows["weekly"].used_percent, 5)

    def test_last_written_file_is_not_taken_as_newest_observation(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            newest = _write_session(root, "rollout-1.jsonl", _token_line(NOW - timedelta(minutes=2), five=70.0))
            stale = _write_session(root, "rollout-2.jsonl", _token_line(NOW - timedelta(hours=3), five=3.0))
            # 後寫入的檔案（mtime 較新）其實是較舊的觀測。
            os.utime(newest, (time.time() - 3600, time.time() - 3600))
            os.utime(stale, (time.time(), time.time()))
            windows = _codex_local_rate_limits(root, NOW)

        self.assertEqual(windows["five_hour"].used_percent, 70)
        self.assertEqual(windows["five_hour"].observed_at, NOW - timedelta(minutes=2))

    def test_resumed_old_session_with_newest_observation_is_still_found(self) -> None:
        # 很久以前開始、但仍被 resume 續寫的 session：路徑時間序不是最新，mtime 才是。
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_dir = root / "sessions" / "2026" / "04" / "20"
            old_dir.mkdir(parents=True)
            resumed = old_dir / "rollout-resumed.jsonl"
            resumed.write_text(_token_line(NOW - timedelta(minutes=2), five=88.0, weekly=8.0), encoding="utf-8")
            for day in range(24, 29):
                path = _write_session(root, f"rollout-2026-04-{day}.jsonl",
                                      _token_line(NOW - timedelta(hours=day - 14), five=10.0, weekly=1.0))
                os.utime(path, (NOW.timestamp() - 3600 * (day - 23), NOW.timestamp() - 3600 * (day - 23)))
            os.utime(resumed, (time.time(), time.time()))
            windows = _codex_local_rate_limits(root, NOW)

        self.assertEqual(windows["five_hour"].used_percent, 88)
        self.assertEqual(windows["five_hour"].observed_at, NOW - timedelta(minutes=2))

    def test_expired_local_reading_does_not_block_network_fallback(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(root, "rollout-old.jsonl", _token_line(NOW - timedelta(hours=7), five=50.0, weekly=50.0))
            payload = {"rate_limit": {
                "primary_window": {"used_percent": 3, "window_minutes": 300, "reset_at": EPOCH + 3600},
                "secondary_window": {"used_percent": 4, "window_minutes": 10080, "reset_at": EPOCH + 86400},
            }}
            provider = collect_codex(
                enabled=True,
                codex_home=root,
                auth_path=Path(tmp) / "auth.json",
                usage_url="https://chatgpt.com/api/codex/usage",
                fetcher=lambda url, headers: payload,
                token_reader=lambda path: ("access-token", "account-id"),
                now=NOW,
            )
        self.assertEqual(provider.windows["five_hour"].used_percent, 3)
        self.assertEqual(provider.windows["weekly"].used_percent, 4)

    def test_weekly_only_and_two_window_readings_are_both_supported(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            weekly_only = json.dumps({
                "timestamp": _iso(NOW - timedelta(minutes=1)),
                "payload": {"type": "token_count", "rate_limits": {
                    "primary": {"used_percent": 78.0, "window_minutes": 10080, "resets_at": EPOCH + 17 * 3600},
                    "secondary": None,
                }},
            }) + "\n"
            _write_session(root, "rollout-weekly.jsonl", weekly_only)
            only = _codex_local_rate_limits(root, NOW)
        self.assertEqual(set(only), {"weekly"})
        self.assertEqual(only["weekly"].used_percent, 78)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(root, "rollout-both.jsonl", _token_line(NOW - timedelta(minutes=1), five=12.0, weekly=34.0))
            both = _codex_local_rate_limits(root, NOW)
        self.assertEqual(set(both), {"five_hour", "weekly"})

    def test_no_observation_anywhere_is_unknown_without_estimates(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sessions").mkdir()
            _write_session(root, "rollout-noise.jsonl", json.dumps({"timestamp": _iso(NOW), "payload": {"type": "message"}}) + "\n")
            provider = collect_codex(
                enabled=True,
                codex_home=root,
                auth_path=root / "missing-auth.json",
                usage_url="https://chatgpt.com/api/codex/usage",
                local_fallback=True,
                now=NOW,
            )
        self.assertEqual(provider.source_status, "unknown")
        self.assertEqual(provider.windows, {})
        self.assertEqual(_footer(cdx=provider), "cdx 5h:-- wk:-- ")


class CodexQuotaSelectionTests(unittest.TestCase):
    def test_newer_records_without_plan_windows_do_not_hide_the_last_reading(self) -> None:
        def line(minutes: int, rate_limits: dict) -> str:
            stamp = _iso(NOW - timedelta(minutes=minutes))
            return json.dumps({"timestamp": stamp, "payload": {"type": "token_count", "rate_limits": rate_limits}}) + "\n"

        week = {"window_minutes": 10080, "resets_at": EPOCH + 86400}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(root, "rollout-a.jsonl", "".join((
                line(9, {"limit_id": "codex", "primary": {**week, "used_percent": 80}, "secondary": None}),
                line(5, {"limit_id": "premium", "primary": None, "secondary": None}),
                line(4, {"limit_id": "other_model", "primary": {**week, "used_percent": 3}, "secondary": None}),
                line(3, {"primary": None, "secondary": None}),
            )))
            windows = _codex_local_rate_limits(root, NOW)
        self.assertEqual({key: window.used_percent for key, window in windows.items()}, {"weekly": 80})
        self.assertEqual(windows["weekly"].observed_at, NOW - timedelta(minutes=9))

    def test_usage_endpoint_window_length_in_seconds_is_classified(self) -> None:
        payload = {"rate_limit": {
            "primary_window": {"used_percent": 42, "limit_window_seconds": 604800, "reset_at": EPOCH + 86400},
            "secondary_window": None,
        }}
        with TemporaryDirectory() as tmp:
            provider = collect_codex(
                enabled=True, codex_home=Path(tmp), now=NOW,
                token_reader=lambda _path: ("synthetic", "synthetic"), fetcher=lambda _url, _headers: payload,
            )
        self.assertEqual({key: window.used_percent for key, window in provider.windows.items()}, {"weekly": 42})


class ThalaSourceTests(unittest.TestCase):
    def test_real_reply_shape_is_converted_to_used_percent(self) -> None:
        """欄位名稱與型別取自 Thala 協定 3 的實際回覆，不能改成本 repo 自訂的格式。"""
        reset = EPOCH + 3 * 86400
        quotas = parse_subscription_quotas({"subscription_quotas": [
            _quota_row("agy", "gemini-4-hydrogen-high", 95, EPOCH - 60, reset),
            _quota_row("agy", "gemini-4-neon-high", 90, EPOCH - 60, reset),
            _quota_row("claude", "claude-haiku-5-5", 80, EPOCH - 600, reset),
            _quota_row("claude", "claude-sonnet-5-5", 79, EPOCH - 30, reset),
            _quota_row("codex", "gpt-6-luna", None, EPOCH - 30, reset),
            _quota_row("copilot", "mai-code-2", 0, EPOCH - 30, reset),
        ]})
        self.assertEqual(set(quotas), {"agy", "cc"})  # null 與 copilot 不取用
        self.assertEqual(quotas["cc"].used_percent, 21)  # 觀測時間較新的一列
        self.assertEqual(quotas["cc"].observed_at, datetime.fromtimestamp(EPOCH - 30, UTC))
        self.assertEqual(quotas["cc"].reset_at, datetime.fromtimestamp(reset, UTC))
        self.assertEqual(quotas["agy"].used_percent, 10)  # 同時觀測取已用較高者

    def test_malformed_rows_are_skipped(self) -> None:
        good = _quota_row("codex", "gpt-6-luna", 40, EPOCH, None)
        rows = [
            None, "codex", {}, {**good, "subscription": None}, {**good, "weekly_remaining_pct": True},
            {**good, "weekly_remaining_pct": float("nan")}, {**good, "weekly_observed_unix": None},
            {**good, "weekly_observed_unix": 1e30},
        ]
        self.assertEqual(parse_subscription_quotas({"subscription_quotas": rows}), {})
        quotas = parse_subscription_quotas({"subscription_quotas": [*rows, good]})
        self.assertEqual((quotas["cdx"].used_percent, quotas["cdx"].reset_at), (60, None))
        for value in (None, {"codex": good}, "x"):
            self.assertEqual(parse_subscription_quotas({"subscription_quotas": value}), {})
        self.assertEqual(parse_subscription_quotas({}), {})

    def test_thala_agy_quota_is_not_mixed_into_the_other_agy_group(self) -> None:
        seen = []
        quota = ThalaWeeklyQuota("agy", 10, NOW, None)
        for group in ("gemini", "3p"):
            config = CostConfig(
                codex=CodexProviderConfig(enabled=False), claude=ClaudeProviderConfig(enabled=False),
                agy=AgyProviderConfig(enabled=True, group=group),
            )
            with patch("paulshaclaw.cost.providers.collect_agy", side_effect=lambda *a, **k: seen.append(k["thala_quota"])):
                collect_all(config, thala_quotas={"agy": quota})
        self.assertEqual(seen, [quota, None])

    def test_unavailable_thala_never_raises_and_leaves_local_source(self) -> None:
        class Down:
            configured = True

            def session(self, deadline_seconds=None):
                raise ThalaUnavailable("thala monitor 查詢逾時")

        self.assertEqual(fetch_thala_weekly_quotas(client=Down()), {})
        self.assertEqual(fetch_thala_weekly_quotas(enabled=False, client=Down()), {})
        self.assertEqual(fetch_thala_weekly_quotas(env={}), {})  # 未設定 socket

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(root, "rollout-a.jsonl", _token_line(NOW - timedelta(minutes=1), five=20.0, weekly=30.0))
            provider = collect_codex(enabled=True, codex_home=root, fetcher=_no_network, token_reader=_no_network,
                                     now=NOW, thala_quota=None)
        self.assertEqual(provider.windows["weekly"].used_percent, 30)

    def test_fetch_reads_only_runtime_status_through_session_with_deadline(self) -> None:
        calls: list[object] = []

        class FakeSession:
            def runtime_status(self):
                calls.append("runtime_status")
                return SimpleNamespace(raw={"subscription_quotas": [_quota_row("codex", "gpt-6-luna", 75, EPOCH, None)]})

        class FakeClient:
            configured = True

            @contextlib.contextmanager
            def session(self, deadline_seconds=None):
                calls.append(("deadline", deadline_seconds))
                yield FakeSession()

        quotas = fetch_thala_weekly_quotas(client=FakeClient(), timeout_seconds=0.5)
        self.assertEqual(quotas["cdx"].used_percent, 25)
        self.assertEqual(calls, [("deadline", 0.5), "runtime_status"])

    def test_newer_observation_wins_between_local_and_thala(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(root, "rollout-a.jsonl", _token_line(NOW - timedelta(hours=1), five=20.0, weekly=10.0))

            newer_thala = ThalaWeeklyQuota("cdx", 50, NOW - timedelta(minutes=5), None)
            provider = collect_codex(enabled=True, codex_home=root, fetcher=_no_network, token_reader=_no_network,
                                     now=NOW, thala_quota=newer_thala)
            self.assertEqual(provider.windows["weekly"].used_percent, 50)
            self.assertEqual(provider.windows["five_hour"].used_percent, 20)

            older_thala = ThalaWeeklyQuota("cdx", 90, NOW - timedelta(hours=2), None)
            provider = collect_codex(enabled=True, codex_home=root, fetcher=_no_network, token_reader=_no_network,
                                     now=NOW, thala_quota=older_thala)
            self.assertEqual(provider.windows["weekly"].used_percent, 10)

    def test_thala_alone_fills_claude_weekly_when_sidecar_is_missing(self) -> None:
        with TemporaryDirectory() as tmp:
            quota = ThalaWeeklyQuota("cc", 38, NOW - timedelta(minutes=3), NOW + timedelta(days=2))
            provider = collect_claude(statusline_sidecar=Path(tmp) / "missing.json", now=NOW, thala_quota=quota)
        self.assertEqual(provider.source_status, "fresh")
        self.assertEqual(provider.source, "thala")
        self.assertEqual(set(provider.windows), {"weekly"})
        self.assertEqual(_footer(cc=provider), "cc 5h:-- wk:38%(2d) ")


class ObservationRuleTests(unittest.TestCase):
    def _window(self, age: timedelta, *, used: int = 42, reset: datetime | None = None) -> UsageWindow:
        return UsageWindow(used_percent=used, reset_at=reset, display_reset="3d", observed_at=NOW - age)

    def _cc(self, window: UsageWindow) -> str:
        return _footer(cc=ProviderSnapshot(source_status="fresh", source="api", windows={"weekly": window}))

    def test_thirty_minute_boundary(self) -> None:
        self.assertEqual(OBSERVATION_STALE_SECONDS, 30 * 60)
        at_limit = self._cc(self._window(timedelta(minutes=30)))
        self.assertEqual(at_limit, "cc 5h:-- wk:42%(3d) ")  # 30 分鐘整仍視為新鮮
        past_limit = self._cc(self._window(timedelta(minutes=31)))
        self.assertIn("wk:42%(3d) 31m前", past_limit)

    def test_six_hour_boundary(self) -> None:
        self.assertEqual(OBSERVATION_EXPIRE_SECONDS, 6 * 60 * 60)
        self.assertIn("wk:42%(3d) 2h前", self._cc(self._window(timedelta(hours=2))))
        self.assertIn("wk:42%", self._cc(self._window(timedelta(hours=6))))
        self.assertEqual(self._cc(self._window(timedelta(hours=6, seconds=1))), "cc 5h:-- wk:-- ")

    def test_missing_observation_time_is_treated_as_expired(self) -> None:
        window = UsageWindow(used_percent=42, reset_at=None, display_reset="3d")
        self.assertEqual(self._cc(window), "cc 5h:-- wk:-- ")

    def test_reset_passed_without_new_observation_is_not_zero(self) -> None:
        window = UsageWindow(used_percent=61, reset_at=NOW - timedelta(minutes=10), display_reset="14:50",
                             observed_at=NOW - timedelta(minutes=40))
        footer = self._cc(window)
        self.assertIn("已重置待更新", footer)
        self.assertNotIn("0%", footer)
        self.assertNotIn("61%", footer)

    def test_carry_forward_respects_six_hour_expiry(self) -> None:
        def previous(age: timedelta) -> dict[str, ProviderSnapshot]:
            return {"cc": ProviderSnapshot(source_status="fresh", source="api", windows={
                "weekly": UsageWindow(used_percent=42, reset_at=None, display_reset="3d", observed_at=NOW - age),
            })}

        empty_now = {"cc": ProviderSnapshot(source_status="unknown", source="unknown", windows={})}
        kept = carry_forward_degraded(empty_now, previous(timedelta(hours=5, minutes=59)), now=NOW)["cc"]
        self.assertEqual(kept.source_status, "stale")
        self.assertIn("weekly", kept.windows)
        self.assertIn("wk:42%(3d) 5h前", _footer(cc=kept))

        dropped = carry_forward_degraded(empty_now, previous(timedelta(hours=6, minutes=1)), now=NOW)["cc"]
        self.assertEqual(dropped.windows, {})
        self.assertEqual(dropped.source_status, "unknown")

    def test_all_sources_render_used_percentages_only(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_session(root, "rollout-a.jsonl", _token_line(NOW - timedelta(minutes=1), five=12.0, weekly=34.0))
            cdx = collect_codex(enabled=True, codex_home=root, fetcher=_no_network, token_reader=_no_network, now=NOW)
        self.assertEqual(_footer(cdx=cdx), "cdx 5h:12%(16:00) wk:34%(7d) ")


class SnapshotCompatibilityTests(unittest.TestCase):
    def test_round_trip_keeps_observed_at(self) -> None:
        window = UsageWindow(used_percent=5, reset_at=NOW + timedelta(days=1), display_reset="1d", observed_at=NOW)
        snapshot = CostSnapshot(generated_at=NOW, timezone="Asia/Taipei", cache_status="fresh",
                                providers={"cc": ProviderSnapshot(source_status="fresh", windows={"weekly": window})})
        loaded = load_snapshot_payload(json.loads(json.dumps(snapshot.to_jsonable())))
        self.assertEqual(loaded.providers["cc"].windows["weekly"].observed_at, NOW)

    def test_old_snapshot_without_observed_at_loads_and_renders_as_expired(self) -> None:
        legacy = {
            "generated_at": NOW.isoformat(),
            "timezone": "Asia/Taipei",
            "providers": {"cc": {"source_status": "fresh", "source": "api", "windows": {
                "five_hour": {"used_percent": 18, "reset_at": (NOW + timedelta(hours=1)).isoformat(), "display_reset": "16:00"},
            }}},
        }
        loaded = load_snapshot_payload(legacy)
        self.assertIsNone(loaded.providers["cc"].windows["five_hour"].observed_at)
        self.assertEqual(_footer(cc=loaded.providers["cc"]), "cc 5h:-- wk:-- ")


class ClaudeSidecarTests(unittest.TestCase):
    def test_sidecar_writer_stamps_observation_time_per_window(self) -> None:
        with TemporaryDirectory() as tmp:
            sidecar = Path(tmp) / "claude_rate_limits.json"
            raw = json.dumps({"rate_limits": {
                "five_hour": {"used_percentage": 21, "resets_at": _iso(NOW + timedelta(hours=1))},
                "seven_day": {"used_percentage": 57, "resets_at": _iso(NOW + timedelta(days=3))},
            }})
            self.assertTrue(update_sidecar_from_statusline(raw, sidecar=sidecar, now=NOW))
            provider = collect_claude(statusline_sidecar=sidecar, now=NOW + timedelta(minutes=10))
        self.assertEqual(provider.windows["five_hour"].observed_at, NOW)
        self.assertEqual(provider.windows["weekly"].used_percent, 57)
        self.assertIn("wk:57%", _footer(cc=provider))

    def test_legacy_sidecar_uses_file_time_as_observation(self) -> None:
        with TemporaryDirectory() as tmp:
            sidecar = Path(tmp) / "claude_rate_limits.json"
            sidecar.write_text(json.dumps({"rate_limits": {"five_hour": {"used_percentage": 21, "resets_at": _iso(NOW + timedelta(hours=1))}}}), encoding="utf-8")
            written = NOW - timedelta(hours=2)
            os.utime(sidecar, (written.timestamp(), written.timestamp()))
            provider = collect_claude(statusline_sidecar=sidecar, now=NOW)
        self.assertEqual(provider.windows["five_hour"].observed_at, written)
        self.assertIn("5h:21%", _footer(cc=provider))
        self.assertIn("2h前", _footer(cc=provider))

    def test_python_m_cost_explains_missing_sidecar_and_setup(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "paulshaclaw.yaml"
            config.write_text(
                "cost:\n"
                f"  cache_dir: {root / 'cache'}\n"
                "  providers:\n"
                f"    claude:\n      statusline_sidecar: {root / 'missing.json'}\n"
                "    codex:\n      enabled: false\n"
                "    agy:\n      enabled: false\n"
                "    thala:\n      enabled: false\n",
                encoding="utf-8",
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cost_main.main(["--config", str(config), "--once"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        note = payload["providers"]["cc"]["note"]
        self.assertIn("sidecar 不存在", note)
        self.assertIn("python -m paulshaclaw.cost.statusline_sidecar", note)
        self.assertIn("sidecar 不存在", err.getvalue())


if __name__ == "__main__":
    unittest.main()
