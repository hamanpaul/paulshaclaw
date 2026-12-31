"""操作文件不得再指示使用者執行或安裝舊治理平面（Thala M6），並與程式的實際行為一致。"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from paulshaclaw.core.daemon import DISPATCH_DISABLED_MESSAGE

REPO_ROOT = Path(__file__).resolve().parents[1]
LEGACY_PACKAGE = "paulsha" + "_cortex"
LEGACY_DIST = "paulsha-" + "cortex"
AGENT_DOCS = ("AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md")
OPERATOR_DOCS = (
    "README.md",
    "docs/install.md",
    "docs/usage.md",
    "docs/deploy-runbook.md",
    "docs/release-contract.md",
    "docs/ops/recovery.md",
    "docs/ops/space-monitor.md",
)

#: import、`python -m`、安裝舊套件，或安裝它的服務；停用與移除的說明不在此列。
_LEGACY_USE = re.compile(
    rf"^\s*(?:from|import)\s+{LEGACY_PACKAGE}\b"
    rf"|-m\s+{LEGACY_PACKAGE}\b"
    rf"|import_module\(['\"]{LEGACY_PACKAGE}"
    rf"|\binstall\s[^\n]*{LEGACY_DIST}"
    r"|\bcortex\s+install\s+service\b",
    re.MULTILINE,
)


def _read(relpath: str) -> str:
    return (REPO_ROOT / relpath).read_text(encoding="utf-8")


@pytest.mark.parametrize("relpath", [*OPERATOR_DOCS, *AGENT_DOCS])
def test_docs_never_tell_users_to_run_the_legacy_plane(relpath: str) -> None:
    assert _LEGACY_USE.findall(_read(relpath)) == []


def test_install_guide_tells_existing_machines_to_disable_the_legacy_units() -> None:
    assert "docs/install.md" in _read("README.md")
    section = _read("docs/install.md").split("\n## D. ", 1)[1].split("\n## ", 1)[0]
    disable = (
        "systemctl --user disable --now cortex-manager.timer cortex-manager.service cortex-monitor.service"
    )
    assert disable in section
    assert f"pip uninstall {LEGACY_DIST}" in section
    # pipx 裝的 paulshaclaw：舊套件在它自己的 venv 裡，`pipx uninstall` 移除不到。
    assert f"pipx runpip paulshaclaw uninstall {LEGACY_DIST}" in section
    # 先停 units 再移除套件，否則 timer 會一直重試已不存在的模組。
    assert section.index(disable) < section.index(f"pip uninstall {LEGACY_DIST}")


def test_recovery_playbook_expects_the_actual_dispatch_reply() -> None:
    playbook = _read("docs/ops/recovery.md")
    assert "coordinator backend 未設定" not in playbook
    assert DISPATCH_DISABLED_MESSAGE.split("：", 1)[0] in playbook
