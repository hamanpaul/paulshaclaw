from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .cache import SnapshotCache, build_snapshot
from .config import load_cost_config
from .models import CostSnapshot
from .providers import carry_forward_degraded, collect_all


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paulshaclaw.cost",
        description="Stage 8 Cost Snapshot",
    )
    parser.add_argument("--config", default=None, help="path to paulshaclaw.yaml")
    parser.add_argument("--once", action="store_true", help="build one snapshot and print JSON")
    return parser


def build_current_snapshot(config_path: Path | None = None):
    config = load_cost_config(config_path=config_path)
    providers = collect_all(config)
    cache = SnapshotCache(config.cache_dir, ttl_seconds=config.cache_ttl_seconds)
    # Carry the previous values forward for any provider that came back empty,
    # so a transient fetch failure shows kept (stale) numbers instead of `--`.
    # agy is skipped: its sidecar already serves stale windows with an age cap
    # (#353); resurrecting cache here would keep a frozen reset clock forever.
    previous = cache.read_stale()
    if previous is not None:
        providers = carry_forward_degraded(providers, previous.providers, skip=("agy",))
    snapshot = build_snapshot(timezone=config.timezone, providers=providers)
    cache.write(snapshot)
    return snapshot


def _claude_setup_hint(snapshot: CostSnapshot) -> str | None:
    """Claude sidecar 不存在且沒有任何 cc 視窗時，回傳原因與設定方式（#408）。"""
    cc = snapshot.providers.get("cc")
    if cc is None or cc.windows or not cc.note:
        return None
    return cc.note if "sidecar 不存在" in cc.note else None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.once:
        print("錯誤: Stage 8 cost CLI requires --once", file=sys.stderr)
        return 1

    config_path = Path(args.config) if args.config else None
    try:
        snapshot = build_current_snapshot(config_path)
    except (FileNotFoundError, ValueError, OSError) as error:
        print(f"錯誤: {error}", file=sys.stderr)
        return 1

    hint = _claude_setup_hint(snapshot)
    if hint is not None:
        print(f"cost: {hint}", file=sys.stderr)
    print(json.dumps(snapshot.to_jsonable(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
