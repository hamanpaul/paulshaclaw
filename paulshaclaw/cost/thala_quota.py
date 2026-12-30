"""Thala ``runtime_status.subscription_quotas`` 的唯讀讀取（paulshaclaw#408）。

Thala 是 Claude、Codex、agy 週額度的另一個來源。只用既有的唯讀 consumer client，
每次收集開一條連線並有總期限（預設 1 秒），任何失敗都回空結果，不影響本機來源。

回覆是 list，每列是一個訂閱下的一個模型，格式見 Thala 的 ``docs/monitor-consumer.md``：
``subscription``、``agent_model``、``weekly_remaining_pct``（剩餘，可為 null）、
``weekly_observed_unix``、``weekly_reset_unix``（epoch 秒）與 ``source``。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from paulshaclaw.thala.monitor import ThalaMonitorClient

#: Thala 的訂閱名稱 → 本 package 的 provider key。copilot 另有月額度來源，不取用。
_SUBSCRIPTIONS: Mapping[str, str] = {"claude": "cc", "codex": "cdx", "agy": "agy"}
DEFAULT_TIMEOUT_SECONDS = 1.0


@dataclass(frozen=True)
class ThalaWeeklyQuota:
    provider: str
    used_percent: int
    observed_at: datetime
    reset_at: datetime | None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _instant(value: object) -> datetime | None:
    seconds = _number(value)
    if seconds is None or seconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(seconds, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def parse_subscription_quotas(runtime: Mapping[str, Any]) -> dict[str, ThalaWeeklyQuota]:
    """取出各訂閱的週額度，換算成已用。缺欄位、null 或型別不符的列略過。

    同一訂閱有多列時取觀測時間最新的，時間相同取已用較高的，避免低估。"""
    raw = runtime.get("subscription_quotas")
    quotas: dict[str, ThalaWeeklyQuota] = {}
    for entry in raw if isinstance(raw, list) else ():
        if not isinstance(entry, Mapping):
            continue
        provider = _SUBSCRIPTIONS.get(str(entry.get("subscription")))
        remaining = _number(entry.get("weekly_remaining_pct"))
        observed = _instant(entry.get("weekly_observed_unix"))
        if provider is None or remaining is None or observed is None:
            continue
        quota = ThalaWeeklyQuota(
            provider=provider,
            used_percent=round(100 - min(100.0, max(0.0, remaining))),
            observed_at=observed,
            reset_at=_instant(entry.get("weekly_reset_unix")),
        )
        best = quotas.get(provider)
        if best is None or (quota.observed_at, quota.used_percent) > (best.observed_at, best.used_percent):
            quotas[provider] = quota
    return quotas


def fetch_thala_weekly_quotas(
    *,
    enabled: bool = True,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    env: Mapping[str, str] | None = None,
    client: ThalaMonitorClient | None = None,
) -> dict[str, ThalaWeeklyQuota]:
    """讀取 Thala 週額度；任何失敗（未設定、連不上、逾時、回覆異常）都回空 dict。"""
    if not enabled:
        return {}
    try:
        resolved = client or ThalaMonitorClient.from_env(env, timeout=timeout_seconds)
        if not resolved.configured:
            return {}
        with resolved.session(deadline_seconds=timeout_seconds) as session:
            summary = session.runtime_status()
        return parse_subscription_quotas(summary.raw)
    except Exception:  # noqa: BLE001 - Thala 不可用不得影響面板
        return {}
