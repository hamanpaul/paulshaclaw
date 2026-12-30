from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# 每個視窗的觀測時間（observed_at）決定顯示狀態：
# - 距今超過 OBSERVATION_STALE_SECONDS 標為舊值，顯示「多久以前」；
# - 超過 OBSERVATION_EXPIRE_SECONDS 顯示 `--`（carry_forward 也不超過此期限）。
OBSERVATION_STALE_SECONDS = 30 * 60
OBSERVATION_EXPIRE_SECONDS = 6 * 60 * 60


@dataclass(frozen=True)
class UsageWindow:
    """一個配額視窗的 **已用** 百分比、重置時間與觀測時間。

    ``used_percent`` 一律是已用量（0–100）；剩餘量在進入這裡之前換算掉。
    ``observed_at`` 是這筆數值被觀測到的時間（UTC）；沒有觀測時間的視窗
    （舊版快照）無法判斷新舊，顯示端一律視為過期。"""

    used_percent: int | None
    reset_at: datetime | None
    display_reset: str | None
    observed_at: datetime | None = None

    def to_jsonable(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "used_percent": self.used_percent,
            "reset_at": self.reset_at.isoformat() if self.reset_at else None,
            "display_reset": self.display_reset,
        }
        if self.observed_at is not None:
            payload["observed_at"] = self.observed_at.isoformat()
        return payload


@dataclass(frozen=True)
class CopilotAccountUsage:
    account_id: str
    label: str
    kind: str
    used_requests: int | None
    monthly_allowance: int | None
    source: str
    # Plan-quota view (preferred footer display): the % of the monthly premium
    # quota already consumed, mirroring what the Copilot CLI statusline shows.
    # `unlimited` flags business/enterprise seats whose premium quota is uncapped.
    percent_used: int | None = None
    unlimited: bool = False
    # Optional for cache compatibility; new collectors record each account's
    # freshness independently of the provider aggregate.
    source_status: str | None = None

    @property
    def has_data(self) -> bool:
        return self.unlimited or self.percent_used is not None or self.used_requests is not None

    def effective_status(self, provider_status: str) -> str:
        if not self.has_data:
            return "error" if self.source_status == "error" else "unknown"
        if provider_status == "stale":
            return "stale"
        if self.source_status is not None:
            return self.source_status
        if self.source == "local_observed":
            return "estimated"
        if provider_status in {"error", "estimated"}:
            return provider_status
        return "fresh"

    def to_jsonable(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.account_id,
            "label": self.label,
            "kind": self.kind,
            "used_requests": self.used_requests,
            "monthly_allowance": self.monthly_allowance,
            "source": self.source,
        }
        if self.source_status is not None:
            payload["source_status"] = self.source_status
        if self.percent_used is not None:
            payload["percent_used"] = self.percent_used
        if self.unlimited:
            payload["unlimited"] = True
        return payload


@dataclass(frozen=True)
class ProviderSnapshot:
    source_status: str
    source: str = "unknown"
    windows: dict[str, UsageWindow] = field(default_factory=dict)
    accounts: tuple[CopilotAccountUsage, ...] = ()
    note: str | None = None
    # #343: display alias for a multi-account provider (currently only agy),
    # e.g. the active account's label so the footer can render `agy/<label>`.
    # None keeps the provider's bare name, unchanged from before this field
    # existed.
    label: str | None = None

    def to_jsonable(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "source_status": self.source_status,
            "source": self.source,
        }
        if self.label is not None:
            payload["label"] = self.label
        if self.windows:
            payload["windows"] = {
                name: window.to_jsonable() for name, window in self.windows.items()
            }
        if self.accounts:
            payload["accounts"] = [account.to_jsonable() for account in self.accounts]
        if self.note:
            payload["note"] = self.note
        return payload


@dataclass(frozen=True)
class CostSnapshot:
    generated_at: datetime
    timezone: str
    cache_status: str
    providers: dict[str, ProviderSnapshot]

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at.isoformat(),
            "timezone": self.timezone,
            "cache_status": self.cache_status,
            "providers": {
                name: provider.to_jsonable()
                for name, provider in self.providers.items()
            },
        }
