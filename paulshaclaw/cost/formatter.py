from __future__ import annotations

import dataclasses
from datetime import datetime, timezone

from paulshaclaw.cost.models import (
    OBSERVATION_EXPIRE_SECONDS,
    OBSERVATION_STALE_SECONDS,
    CopilotAccountUsage,
    CostSnapshot,
    ProviderSnapshot,
    UsageWindow,
)

# Usage colours (all readable on tmux's default bg=green status bar):
# <70% blue, 70–85% orange, >85% red. (A green "low" foreground would be
# invisible green-on-green, which is why low is blue rather than green.)
TMUX_COLOR_BY_LEVEL = {
    "low": "fg=colour33",       # blue
    "warning": "fg=colour208",  # orange
    "critical": "fg=red",       # red
    "neutral": "fg=colour245",
    "estimated": "fg=magenta",
    "separator": "fg=colour238",  # dark grey: low-chroma, stands out on green
}
# Carried-forward (stale) values get a dark-green background until fresh data
# returns, so kept-but-unconfirmed numbers are visually distinct.
_STALE_BG = "bg=colour22"


def classify_usage(value: int | None) -> str:
    if value is None:
        return "neutral"
    if value < 70:
        return "low"
    if value < 85:
        return "warning"
    return "critical"


def _provider_label(name: str, provider: ProviderSnapshot) -> str:
    if provider.source_status == "stale":
        return f"{name}~"
    if provider.source_status == "estimated" or any(
        account.source == "local_observed" and account.used_requests is not None
        for account in provider.accounts
    ):
        return f"{name}?"
    return name


def _wrap(text: str, level: str, use_tmux_style: bool, *, stale: bool = False) -> str:
    if not use_tmux_style:
        return text
    style = TMUX_COLOR_BY_LEVEL[level]
    if stale:
        style = f"{style},{_STALE_BG}"
    return f"#[{style}]{text}#[default]"


def _provider_window_level(provider: ProviderSnapshot, value: int | None) -> str:
    if provider.source_status == "estimated" and value is not None:
        return "estimated"
    return classify_usage(value)


def _age_label(age_seconds: float) -> str:
    """距上次觀測多久，例如 `47m前`、`2h前`。"""
    if age_seconds < 60 * 60:
        return f"{max(1, int(age_seconds // 60))}m前"
    return f"{int(age_seconds // 3600)}h前"


def _format_window(
    window: UsageWindow | None,
    use_tmux_style: bool,
    *,
    provider: ProviderSnapshot,
    now: datetime,
) -> str:
    """一個視窗的 **已用** 百分比（#408 統一規則，依 observed_at 判斷新舊）：

    - 沒有數值或沒有觀測時間，或觀測已超過 6 小時 → `--`；
    - 重置時間已過（讀數所屬視窗已結束）→ `已重置待更新`（不推定 0%）；
    - 觀測超過 30 分鐘 → 舊值樣式，並附上多久以前；否則正常顯示。
    """
    stale = provider.source_status == "stale"
    if window is None or window.used_percent is None:
        return _wrap("--", "neutral", use_tmux_style, stale=stale)
    if window.observed_at is None:
        return _wrap("--", "neutral", use_tmux_style, stale=stale)
    age_seconds = (now - window.observed_at).total_seconds()
    if age_seconds > OBSERVATION_EXPIRE_SECONDS:
        return _wrap("--", "neutral", use_tmux_style, stale=stale)
    if window.reset_at is not None and window.reset_at <= now:
        # 讀數所屬的視窗已結束；沒有更新的觀測接手，不能再顯示那個百分比。
        return _wrap("已重置待更新", "neutral", use_tmux_style, stale=True)
    is_old = age_seconds > OBSERVATION_STALE_SECONDS
    # Colour only the percentage (the usage signal); keep the reset time dim so
    # it reads as context rather than a usage level.
    percent = _wrap(
        f"{window.used_percent}%",
        _provider_window_level(provider, window.used_percent),
        use_tmux_style,
        stale=stale or is_old,
    )
    reset = (
        _wrap(f"({window.display_reset})", "neutral", use_tmux_style, stale=stale or is_old)
        if window.display_reset
        else ""
    )
    age = _wrap(f" {_age_label(age_seconds)}", "neutral", use_tmux_style, stale=True) if is_old else ""
    return f"{percent}{reset}{age}"


def _format_window_provider(
    name: str, provider: ProviderSnapshot, use_tmux_style: bool, *, now: datetime
) -> str:
    windows = provider.windows
    return (
        f"{_provider_label(name, provider)} "
        f"5h:{_format_window(windows.get('five_hour'), use_tmux_style, provider=provider, now=now)} "
        f"wk:{_format_window(windows.get('weekly'), use_tmux_style, provider=provider, now=now)}"
    )


def _account_level(provider: ProviderSnapshot, account: CopilotAccountUsage) -> str:
    if account.unlimited:
        return "low"
    if account.percent_used is not None:
        return classify_usage(account.percent_used)
    if (
        provider.source_status == "estimated" or account.source == "local_observed"
    ) and account.used_requests is not None:
        return "estimated"
    if account.used_requests is None or not account.monthly_allowance:
        return "neutral"
    percent = int((account.used_requests / account.monthly_allowance) * 100)
    return classify_usage(percent)


def _abbrev_count(value: int) -> str:
    # Keep the footer narrow: premium-request counts stay small, but AI-credit
    # (AIU) totals run to tens of thousands, so abbreviate large values.
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 10_000:
        return f"{value / 1_000:.1f}k"
    return str(value)


def _account_value(account: CopilotAccountUsage) -> str:
    # Prefer the plan-quota view (matches the Copilot CLI statusline); fall back
    # to a raw request count only when the quota endpoint was unavailable.
    if account.unlimited:
        return "∞"
    if account.percent_used is not None:
        return f"{account.percent_used}%"
    if account.used_requests is None:
        return "--"
    return _abbrev_count(account.used_requests)


def _styled_account_value(provider: ProviderSnapshot, account: CopilotAccountUsage,
                          use_tmux_style: bool) -> str:
    status = account.effective_status(provider.source_status)
    level = "estimated" if status == "estimated" else _account_level(provider, account)
    return _wrap(_account_value(account), level, use_tmux_style, stale=status == "stale")


def _copilot_value(provider: ProviderSnapshot, use_tmux_style: bool) -> str:
    return _styled_account_value(provider, provider.accounts[0], use_tmux_style)


def _format_copilot_provider(name: str, provider: ProviderSnapshot, use_tmux_style: bool) -> str:
    primary = provider.accounts[0]
    primary_provider = dataclasses.replace(
        provider, accounts=(primary,), source_status=primary.effective_status(provider.source_status)
    )
    return f"{_provider_label(name, primary_provider)} {_copilot_value(primary_provider, use_tmux_style)}"


def _format_agy_value(provider: ProviderSnapshot) -> tuple[str, str]:
    if provider.accounts:
        account = provider.accounts[0]
        if account.unlimited:
            return "∞", "low"
        if account.percent_used is not None:
            if provider.source == "local_observed":
                level = (
                    "estimated"
                    if provider.source_status == "estimated"
                    else classify_usage(account.percent_used)
                )
                return f"~{account.percent_used}", level
            level = "estimated" if provider.source_status == "estimated" else classify_usage(account.percent_used)
            return f"{account.percent_used}%", level
        if account.used_requests is not None:
            return f"~{_abbrev_count(account.used_requests)}", "estimated"
    return "?", "neutral"


def _agy_name(provider: ProviderSnapshot) -> str:
    """#343: `agy/<label>` once a multi-account label is attached, else the
    bare `agy` literal unchanged from before accounts[] existed."""
    return f"agy/{provider.label}" if provider.label else "agy"


def _format_agy_provider(provider: ProviderSnapshot, use_tmux_style: bool, *, name: str = "agy") -> str:
    stale = provider.source_status == "stale"
    raw_value, level = _format_agy_value(provider)
    value = _wrap(
        raw_value,
        level,
        use_tmux_style,
        stale=stale,
    )
    return f"{name} {value}"


def format_footer(
    snapshot: CostSnapshot, *, use_tmux_style: bool = True, now: datetime | None = None
) -> str:
    resolved_now = _resolve_now(now)
    segments: list[str] = []
    for name in ("cdx", "cc"):
        provider = snapshot.providers.get(name)
        if provider is not None:
            segments.append(_format_window_provider(name, provider, use_tmux_style, now=resolved_now))

    provider = snapshot.providers.get("cpt")
    if provider is not None and provider.accounts:
        segments.append(_format_copilot_provider("cpt", provider, use_tmux_style))

    agy = snapshot.providers.get("agy")
    if agy is not None:
        agy_name = _agy_name(agy)
        if agy.windows:
            segments.append(_format_window_provider(agy_name, agy, use_tmux_style, now=resolved_now))
        else:
            segments.append(_format_agy_provider(agy, use_tmux_style, name=agy_name))

    # Divider between cdx / cc / cpt so the segments don't blur together, plus a
    # trailing space so the line doesn't sit flush against the terminal edge.
    separator = _wrap("|", "separator", use_tmux_style)
    joined = f" {separator} ".join(segments)
    return f"{joined} " if joined else joined


# --- cockpit rendering: ANSI fg-only (no background) ---------------------------
# The cockpit banner renders via rich's ``Text.from_ansi``. The tmux footer uses
# ``#[fg=…,bg=…]`` status-bar codes; convert them to ANSI 256-colour *foreground*
# escapes and drop the background so the cost line inherits the panel background.
import re as _re

_TMUX_NAMED_256 = {
    "black": 0, "red": 1, "green": 2, "yellow": 3,
    "blue": 4, "magenta": 5, "cyan": 6, "white": 7,
}
_TMUX_STYLE_RE = _re.compile(r"#\[([^\]]*)\]")
_ANSI_RESET = "\033[0m"


def _tmux_fg_to_ansi(fg: str) -> str:
    fg = fg.strip()
    if fg.startswith("colour"):
        num = fg[len("colour"):]
    elif fg in _TMUX_NAMED_256:
        num = str(_TMUX_NAMED_256[fg])
    else:
        return ""
    return f"\033[38;5;{num}m"


def tmux_to_ansi_fg(text: str) -> str:
    """Convert tmux status-bar style codes to ANSI foreground escapes, dropping bg.

    ``#[default]`` (and an empty ``#[]``) reset; ``#[fg=…,bg=…]`` keeps only the
    foreground. Text with no ``#[`` markers is returned unchanged.
    """

    def _repl(match: "_re.Match[str]") -> str:
        body = match.group(1).strip()
        if body in ("", "default"):
            return _ANSI_RESET
        fg: str | None = None
        for part in body.split(","):
            key, _, value = part.partition("=")
            if key.strip() == "fg":
                fg = value
        if fg is None:
            return ""
        return _tmux_fg_to_ansi(fg)

    return _TMUX_STYLE_RE.sub(_repl, text)


def _format_cockpit_cpt(provider: ProviderSnapshot) -> str:
    """Render only the first enabled account, without an account label."""
    if not provider.accounts:
        return ""
    label = "cpt"
    if provider.accounts[0].effective_status(provider.source_status) == "stale":
        label += "~"
    return f"{label}: {_copilot_value(provider, True)}"


def _join_cockpit_segments(segments: list[str]) -> str:
    """以 dim 分隔符 ` | ` 串接非空段，轉 ANSI 前景色（無背景）。全空回空字串。"""
    separator = _wrap("|", "separator", True)
    joined = f" {separator} ".join(seg for seg in segments if seg)
    return tmux_to_ansi_fg(joined)


def _resolve_now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(timezone.utc)


def format_cockpit_cdx(snapshot: CostSnapshot, *, now: datetime | None = None) -> str:
    """cockpit cost 列的 cdx 段（含 reset 時間），ANSI 前景色。無 cdx 回空字串。

    供 banner 把 cdx 併到 Net 那一行。"""
    provider = snapshot.providers.get("cdx")
    if provider is None:
        return ""
    return _join_cockpit_segments([_format_window_provider("cdx", provider, True, now=_resolve_now(now))])


def format_cockpit_rest(snapshot: CostSnapshot, *, now: datetime | None = None) -> str:
    """cockpit cost 列的 cc + cpt 段（cdx 除外），ANSI 前景色。無資料回空字串。

    供 banner 放在 Net（含 cdx）的下一行。"""
    resolved_now = _resolve_now(now)
    segments: list[str] = []
    cc = snapshot.providers.get("cc")
    if cc is not None:
        segments.append(_format_window_provider("cc", cc, True, now=resolved_now))
    cpt = snapshot.providers.get("cpt")
    if cpt is not None:
        segments.append(_format_cockpit_cpt(cpt))
    agy = snapshot.providers.get("agy")
    if agy is not None:
        agy_name = _agy_name(agy)
        if agy.windows:
            segments.append(_format_window_provider(agy_name, agy, True, now=resolved_now))
        else:
            segments.append(_format_agy_provider(agy, True, name=agy_name))
    return _join_cockpit_segments(segments)


def format_cockpit_footer(snapshot: CostSnapshot, *, now: datetime | None = None) -> str:
    """整條 cockpit cost 列（cdx | cc | cpt），ANSI 前景色、無背景色。

    cdx/cc windows 含 reset 時間；cpt 多帳號以告警優先選擇摘要。
    """
    resolved_now = _resolve_now(now)
    cdx = format_cockpit_cdx(snapshot, now=resolved_now)
    rest = format_cockpit_rest(snapshot, now=resolved_now)
    separator = tmux_to_ansi_fg(_wrap("|", "separator", True))
    parts = [part for part in (cdx, rest) if part]
    return f" {separator} ".join(parts)
