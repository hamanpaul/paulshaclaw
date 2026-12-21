"""M6 X4／WP-C10：§5.2 的每一個啟動入口，在沒有舊治理平面套件的環境都能啟動，
且不安裝、不 import、不啟動它。

做法：用一支包裝 python（真 interpreter + sitecustomize 的 import 攔截器）跑各入口；
攔截器讓舊套件「不存在」，並把任何嘗試記到檔案——測試同時斷言入口成功、嘗試為零。
不連任何真實 socket、不碰 systemd、不起服務（只跑 --help／唯讀查詢／source-only）。
"""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
LEGACY_PACKAGE = "paulsha" + "_cortex"
LEGACY_DIST = "paulsha-" + "cortex"

_BLOCKER = f'''
import os, sys

_LEGACY = {LEGACY_PACKAGE!r}


class _LegacyBlocker:
    def find_spec(self, name, path=None, target=None):
        if name == _LEGACY or name.startswith(_LEGACY + "."):
            log = os.environ.get("LEGACY_IMPORT_LOG")
            if log:
                with open(log, "a", encoding="utf-8") as handle:
                    handle.write(name + "\\n")
            raise ModuleNotFoundError(f"No module named {{name!r}}", name=name)
        return None


sys.meta_path.insert(0, _LegacyBlocker())
'''


@pytest.fixture()
def blocked_python(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    blocker_dir = tmp_path / "blocker"
    blocker_dir.mkdir()
    (blocker_dir / "sitecustomize.py").write_text(_BLOCKER, encoding="utf-8")
    wrapper = tmp_path / "bin" / "python"
    wrapper.parent.mkdir()
    wrapper.write_text(
        "#!/usr/bin/env bash\n"
        f'export PYTHONPATH="{blocker_dir}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f'exec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "legacy-imports.log"
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PSC_THALA_CONSUMER_SOCKET", "THALA_HOST_ROOT", "TMUX", "TMUX_PANE", "PSC_PYTHON", "VIRTUAL_ENV"}
    }
    env.update(
        {
            "LEGACY_IMPORT_LOG": str(log),
            "PYTHONPATH": str(REPO_ROOT),
            "PSC_AGENTS_ROOT": str(tmp_path / "agents"),
            "PSC_CONFIG_ROOT": str(tmp_path / "config"),
            "PSC_THALA_CURSOR_PATH": str(tmp_path / "cursor.json"),
        }
    )
    return wrapper, log, env


def _run(argv: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=cwd, env=env, check=False, capture_output=True, text=True, timeout=60)


def _attempts(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").split() if log.exists() else []


def test_blocker_really_hides_the_legacy_package(blocked_python, tmp_path):
    python, log, env = blocked_python
    completed = _run([str(python), "-c", f"import {LEGACY_PACKAGE}"], env, tmp_path)
    assert completed.returncode != 0
    assert "ModuleNotFoundError" in completed.stderr
    assert _attempts(log) == [LEGACY_PACKAGE]


@pytest.mark.parametrize(
    ("label", "args", "expected_rc", "needle"),
    [
        ("cockpit", ["-m", "paulshaclaw.cockpit", "--help"], 0, "--cockpit-pane"),
        ("bot", ["-m", "paulshaclaw.bot.listener", "--help"], 0, "--poll-timeout"),
        ("launcher", ["-m", "paulshaclaw.launcher.cli", "--help"], 0, "usage"),
        ("psc", ["-c", "import sys; from paulshaclaw.cli import main; sys.exit(main(['__x4__']))"], 2, "usage: psc"),
        ("psc-retired", ["-c", "import sys; from paulshaclaw.cli import main; sys.exit(main(['coordinator']))"], 2, "已於 Thala M6 退役"),
    ],
)
def test_package_entrypoints_start_without_legacy_package(blocked_python, tmp_path, label, args, expected_rc, needle):
    python, log, env = blocked_python
    completed = _run([str(python), *args], env, tmp_path)
    assert completed.returncode == expected_rc, (label, completed.stdout, completed.stderr)
    assert needle in completed.stdout + completed.stderr
    assert _attempts(log) == [], f"{label} 嘗試 import 舊治理平面套件"


def _core_config(tmp_path: Path) -> Path:
    config = tmp_path / "stage1.json"
    config.write_text(
        json.dumps(
            {
                "daemon_name": "x4",
                "default_project": "x4",
                "allowed_user_ids": [1],
                "coordinator": {"phase": "build", "backend": "control", "default_payload": {}},
                "pane_assignments": [],
            }
        ),
        encoding="utf-8",
    )
    return config


@pytest.mark.parametrize(
    ("command", "expected_rc", "kind"),
    [
        ("/help", 0, "help"),
        ("/manager status", 0, "manager"),  # 未設定 consumer socket：回報未設定，不當掉
        ("/dispatch task-x4", 1, "disabled"),
        ("/manager tick", 1, "disabled"),
    ],
)
def test_core_daemon_entrypoint_runs_without_legacy_package(blocked_python, tmp_path, command, expected_rc, kind):
    python, log, env = blocked_python
    completed = _run(
        [str(python), "-m", "paulshaclaw.core.daemon", "--config", str(_core_config(tmp_path)), "--command", command],
        env,
        tmp_path,
    )
    assert completed.returncode == expected_rc, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["kind"] == kind
    assert _attempts(log) == []
    # 停用入口與狀態查詢都不得留下任何舊編排請求檔。
    agents = tmp_path / "agents"
    assert not agents.exists() or not any(path.is_file() for path in agents.rglob("*"))


def test_core_daemon_manager_status_reports_degraded_when_socket_missing(blocked_python, tmp_path):
    python, log, env = blocked_python
    env = {**env, "PSC_THALA_CONSUMER_SOCKET": str(tmp_path / "absent" / "monitor.sock")}
    completed = _run(
        [str(python), "-m", "paulshaclaw.core.daemon", "--config", str(_core_config(tmp_path)), "--command", "/manager status"],
        env,
        tmp_path,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["state"] == "unavailable"
    assert "degraded" in payload["text"]
    assert _attempts(log) == []


def _start_sh(fn: str, python: Path, env: dict[str, str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    shell_env = {**env, "PSC_PYTHON": str(python), "PATH": f"{python.parent}:/usr/bin:/bin"}
    shell_env.pop("PYTHONPATH", None)
    return _run(
        ["/usr/bin/bash", "-c", f'source "$1" --source-only; {fn} "$2"', "bash", str(REPO_ROOT / "scripts" / "start.sh"), str(REPO_ROOT)],
        shell_env,
        tmp_path,
    )


def test_start_sh_accepts_operator_runtime_without_legacy_package(blocked_python, tmp_path):
    python, log, env = blocked_python
    completed = _start_sh("resolve_operator_python", python, env, tmp_path)
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(python)
    assert _attempts(log) == []


def test_start_sh_preflight_runtime_without_legacy_package(blocked_python, tmp_path):
    pytest.importorskip("pytest")
    python, log, env = blocked_python
    completed = _start_sh("resolve_preflight_python", python, env, tmp_path)
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(python)
    assert _attempts(log) == []


def test_start_sh_main_flow_has_no_orchestration_service_steps():
    src = (REPO_ROOT / "scripts" / "start.sh").read_text(encoding="utf-8")
    main = src[src.index('if [[ "${1:-}" == "--source-only" ]]; then') :]
    for forbidden in ("systemctl --user enable", "install " + "service", "manager_daemon", LEGACY_PACKAGE):
        assert forbidden not in main


def test_cutover_script_is_retired_without_side_effects(tmp_path):
    completed = _run(["/usr/bin/bash", str(REPO_ROOT / "scripts" / "cutover-to-planes.sh")], {"PATH": "/nonexistent"}, tmp_path)
    assert completed.returncode == 2
    assert "已於 Thala M6 退役" in completed.stderr


def test_release_check_asserts_closure_without_legacy_package():
    src = (REPO_ROOT / "scripts" / "release-artifacts.sh").read_text(encoding="utf-8")
    assert f"import {LEGACY_PACKAGE}" not in src
    assert "find_spec('paulsha' + '_cortex') is None" in src


@pytest.mark.skipif(
    importlib.util.find_spec(LEGACY_PACKAGE) is not None,
    reason="測試環境裝有舊治理平面套件；release smoke 片段只在乾淨環境驗證",
)
def test_release_smoke_snippet_passes_in_clean_environment(tmp_path):
    """直接執行 release-artifacts.sh 的 import closure 片段（不建 wheel、不連網）。"""
    src = (REPO_ROOT / "scripts" / "release-artifacts.sh").read_text(encoding="utf-8")
    start = src.index('"$clean_root/venv/bin/python" -c "') + len('"$clean_root/venv/bin/python" -c "')
    snippet = src[start : src.index('\n"', start)]
    completed = subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert "import closure + tcss OK" in completed.stdout


def test_pyproject_has_no_legacy_pin():
    assert LEGACY_DIST not in (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")


# -- M6 指定的禁用字串（WP-C9 驗收） ------------------------------------------------

FORBIDDEN = {
    "paulshaclaw/launcher/supervisor.py": (LEGACY_PACKAGE, "ensure_" + "cortex", "verify_" + "cortex_fallback_alive"),
    "scripts/start.sh": (LEGACY_PACKAGE, "ensure_" + "cortex_services", "verify_" + "cortex_fallback_alive"),
    "scripts/cutover-to-planes.sh": (LEGACY_DIST, "install " + "service", "-manager" + ".timer"),
    "paulshaclaw/cockpit/app.py": (LEGACY_PACKAGE,),
    "paulshaclaw/core/daemon.py": (LEGACY_PACKAGE,),
    "paulshaclaw/bot/listener.py": (LEGACY_PACKAGE,),
    "paulshaclaw/cli.py": (LEGACY_PACKAGE,),
}


@pytest.mark.parametrize("relpath", sorted(FORBIDDEN))
def test_forbidden_strings_absent(relpath):
    text = (REPO_ROOT / relpath).read_text(encoding="utf-8")
    for needle in FORBIDDEN[relpath]:
        assert needle not in text, f"{relpath} 仍含 {needle!r}"


def test_no_runtime_module_imports_legacy_package():
    offenders = []
    for path in sorted((REPO_ROOT / "paulshaclaw").rglob("*.py")):
        if LEGACY_PACKAGE in path.read_text(encoding="utf-8"):
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == []
