"""operator-shell spec：主 repo runtime import 面只能碰 operator shell 自身（Thala M6 起禁止任何編排平面套件）。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER_PATH = REPO_ROOT / "scripts" / "check_import_surface.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_import_surface", CHECKER_PATH)
    assert spec is not None and spec.loader is not None, "scripts/check_import_surface.py should exist"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_main_repo_import_surface_matches_operator_shell_contract():
    checker = _load_checker()
    offenders = checker.scan_repo(REPO_ROOT)
    assert offenders == []


def test_legacy_memory_and_lifecycle_modules_gone():
    assert not (REPO_ROOT / "paulshaclaw" / "memory").exists()
    assert not (REPO_ROOT / "paulshaclaw" / "lifecycle").exists()


def test_import_surface_rejects_any_legacy_orchestration_import(tmp_path):
    """WP-C9：舊治理平面套件不再有 import 白名單。"""
    checker = _load_checker()
    legacy = "paulsha" + "_cortex"
    package = tmp_path / "paulshaclaw"
    package.mkdir()
    (package / "probe.py").write_text(
        f"import {legacy}.cli\nfrom {legacy}.control.client import X\nimport {legacy}\n",
        encoding="utf-8",
    )
    offenders = checker.scan_repo(tmp_path)
    assert len(offenders) == 3
    assert all("legacy orchestration-plane import" in offender for offender in offenders)
