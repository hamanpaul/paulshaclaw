from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path


def test_version_file_matches_pyproject() -> None:
    root = Path(__file__).resolve().parents[1]
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

    assert version == pyproject


def _version_key(version: str) -> list[int]:
    return [int(part) for part in re.sub(r"^v", "", version).split(".")]


def test_version_is_not_behind_the_latest_tag_if_any() -> None:
    """VERSION 不得落後最新的 tag；發版 PR 會先把 VERSION 往前推，tag 在合併後才建立。

    tag 與 VERSION 的精確一致由 release workflow 的 check-release-consistency.py --tag 把關。
    """
    root = Path(__file__).resolve().parents[1]
    tags = subprocess.run(
        ["git", "tag", "--list", "v*"],
        capture_output=True,
        check=False,
        cwd=root,
        text=True,
    ).stdout.split()
    if not tags:
        return

    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    assert _version_key(version) >= max(_version_key(tag) for tag in tags)
