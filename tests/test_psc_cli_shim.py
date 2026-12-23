from __future__ import annotations

from pathlib import Path

import pytest

from paulshaclaw import cli


def _install_import_spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """記錄 psc 期間任何對舊治理平面套件的 import／find_spec 嘗試。"""
    attempts: list[str] = []
    legacy = "_".join(("paulsha", "cortex"))
    real_import = __import__

    def spy_import(name, *args, **kwargs):
        if name.startswith(legacy):
            attempts.append(name)
            raise ModuleNotFoundError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", spy_import)
    return attempts


@pytest.mark.parametrize("subcommand", ["coordinator", "deck", "monitor"])
def test_retired_orchestration_subcommands_print_tombstone_without_importing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], subcommand: str
) -> None:
    attempts = _install_import_spy(monkeypatch)

    rc = cli.main([subcommand, "anything"])

    assert rc == 2
    err = capsys.readouterr().err
    assert f"psc {subcommand} 已於 Thala M6 退役" in err
    assert "/manager status" in err
    assert attempts == []


def test_memory_tombstone_still_prints_hippo_guidance(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["memory", "dream", "status"])

    assert rc == 2
    err = capsys.readouterr().err
    assert "paulsha-hippo" in err
    assert "hippo" in err


def test_unknown_argv_prints_usage(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["nosuch"])

    assert rc == 2
    err = capsys.readouterr().err
    assert "usage: psc" in err
    assert "psc（無參數）= paulshaclaw up" in err


def test_empty_argv_launches_operator_shell(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """#357：`psc` 不帶參數等同 `paulshaclaw`（up），回傳值透傳、不印 usage。"""
    calls: list[list[str]] = []

    def fake_launcher_main(argv: list[str]) -> int:
        calls.append(list(argv))
        return 5

    monkeypatch.setattr("paulshaclaw.launcher.cli.main", fake_launcher_main)

    rc = cli.main([])

    assert rc == 5
    assert calls == [[]]
    assert capsys.readouterr().err == ""


def test_empty_argv_does_not_forward_launcher_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    """#357 非目標：launcher 旗標（--no-cockpit／down／status）不併入 psc，仍屬 paulshaclaw。"""
    monkeypatch.setattr("paulshaclaw.launcher.cli.main", lambda argv: 0)

    assert cli.main(["--no-cockpit"]) == 2
    assert cli.main(["down"]) == 2


def test_cli_source_no_longer_routes_to_repo_subtrees() -> None:
    source = (Path(__file__).resolve().parents[1] / "paulshaclaw" / "cli.py").read_text(encoding="utf-8")
    prefix = "paulshaclaw"

    assert f"{prefix}.coordinator" not in source
    assert f"{prefix}.deck" not in source
    assert f"{prefix}.monitor" not in source
    assert "_".join(("paulsha", "cortex")) not in source
