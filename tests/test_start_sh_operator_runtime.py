"""start.sh 的 operator runtime 解析與 preflight 解析（Thala M6 後不再需要編排套件）。

WP-C9：start.sh 不安裝、偵測或啟動任何編排平面服務；operator python 只需
paulshaclaw 與 textual。cutover-to-planes.sh 已整支退役。
"""
from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
START_SH = REPO_ROOT / "scripts" / "start.sh"
CUTOVER_SH = REPO_ROOT / "scripts" / "cutover-to-planes.sh"
PREFLIGHT_SH = REPO_ROOT / "scripts" / "preflight-tests.sh"
PEP668_INSTALL = (
    "python3 -m venv .venv && "
    ".venv/bin/python -m pip install --upgrade --force-reinstall -e ."
)
LEGACY_PACKAGE = "paulsha" + "_cortex"


def _write_fake_python(
    path: Path,
    *,
    textual: bool,
    cost_config: bool = True,
    cockpit_app: bool = True,
) -> None:
    """假 operator python：依旗標決定各 import probe 成敗；probe 若要求舊治理平面套件就失敗
    （等同 Thala M6 後的乾淨環境，start.sh 不得再要求它）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""#!/usr/bin/env bash
if [[ "${{1:-}}" != "-c" ]]; then
  exit 90
fi
if [[ -n "${{EXPECTED_REPO:-}}" && "${{PYTHONPATH:-}}" != "$EXPECTED_REPO" ]]; then
  exit 91
fi
if [[ "${{2:-}}" == *"{LEGACY_PACKAGE}"* ]]; then
  exit 1
fi
if [[ "${{2:-}}" == *"import paulshaclaw.cost.config"* && "{int(cost_config)}" != "1" ]]; then
  exit 1
fi
if [[ "${{2:-}}" == *"import paulshaclaw.cockpit.app"* && "{int(cockpit_app)}" != "1" ]]; then
  exit 1
fi
if [[ "${{2:-}}" == *"import textual"* && "{int(textual)}" != "1" ]]; then
  exit 1
fi
exit 0
""",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _write_fake_preflight_python(path: Path, log_path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""#!/usr/bin/env bash
if [[ "${{1:-}}" == "-c" ]]; then
  if [[ -n "${{EXPECTED_REPO:-}}" && "${{PYTHONPATH:-}}" != "$EXPECTED_REPO" ]]; then
    exit 91
  fi
  exit 0
fi
printf 'PYTHONPATH=%s\\nARGS=%s\\n' "${{PYTHONPATH:-}}" "$*" > "{log_path}"
exit 0
""",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _write_fake_preflight_runtime_python(path: Path, *, textual: bool) -> None:
    """preflight 候選用的假 python：`import pytest` 一律成功，textual 依旗標；要求舊治理平面套件一律失敗。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""#!/usr/bin/env bash
if [[ "${{1:-}}" != "-c" ]]; then
  exit 90
fi
if [[ -n "${{EXPECTED_REPO:-}}" && "${{PYTHONPATH:-}}" != "$EXPECTED_REPO" ]]; then
  exit 91
fi
if [[ "${{2:-}}" == *"{LEGACY_PACKAGE}"* ]]; then
  exit 1
fi
if [[ "${{2:-}}" == *"textual"* && "{int(textual)}" != "1" ]]; then
  exit 1
fi
exit 0
""",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _run_resolver(repo: Path, bin_dir: Path, *, psc_python: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
    env["EXPECTED_REPO"] = str(repo)
    if psc_python is None:
        env.pop("PSC_PYTHON", None)
    else:
        env["PSC_PYTHON"] = str(psc_python)
    return subprocess.run(
        [
            "/usr/bin/bash",
            "-c",
            'source "$1" --source-only; resolve_operator_python "$2"',
            "bash",
            str(START_SH),
            str(repo),
        ],
        cwd=REPO_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def _run_preflight_resolver(
    repo: Path, bin_dir: Path, *, virtual_env: Path | None = None
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
    env["EXPECTED_REPO"] = str(repo)
    env.pop("PSC_PYTHON", None)
    if virtual_env is None:
        env.pop("VIRTUAL_ENV", None)
    else:
        env["VIRTUAL_ENV"] = str(virtual_env)
    return subprocess.run(
        [
            "/usr/bin/bash",
            "-c",
            'source "$1" --source-only; resolve_preflight_python "$2"',
            "bash",
            str(START_SH),
            str(repo),
        ],
        cwd=REPO_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def _run_service_resolver(service: Path, repo: Path, bin_dir: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "REPO": str(repo),
            "EXPECTED_REPO": str(repo),
        }
    )
    env.pop("PSC_PYTHON", None)
    env.pop("PY", None)
    return subprocess.run(
        [
            "/usr/bin/bash",
            "-c",
            'source "$1" --source-only; printf "%s\\n" "$PY"',
            "bash",
            str(service),
        ],
        cwd=REPO_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def _run_preflight_script(repo: Path, python: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "PATH": "/usr/bin:/bin",
            "PSC_PYTHON": str(python),
            "EXPECTED_REPO": str(repo),
        }
    )
    return subprocess.run(
        [str(repo / "scripts" / "preflight-tests.sh")],
        cwd=repo,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def test_start_sh_has_no_dead_manager_or_monitor_refs() -> None:
    src = START_SH.read_text(encoding="utf-8")
    prefix = "paulshaclaw"

    for dead_ref in (
        "service-" + "manager.sh",
        "start_manager_loop",
        f"{prefix}.monitor",
        f"{prefix}.coordinator.manager_daemon",
        "scripts/" + "coordinator",
        # Thala M6（WP-C9）：舊治理平面的安裝、fallback 與存活閘門全數移除。
        LEGACY_PACKAGE,
        "ensure_" + "cortex_services",
        "verify_" + "cortex_fallback_alive",
        "install " + "service",
    ):
        assert dead_ref not in src, f"start.sh 仍引用已移除的 {dead_ref}"


def test_start_sh_is_bash_parseable() -> None:
    completed = subprocess.run(
        ["bash", "-n", str(START_SH)],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr


def test_operator_python_error_uses_pep668_safe_repo_venv_install() -> None:
    src = START_SH.read_text(encoding="utf-8")
    assert PEP668_INSTALL in src
    assert "pip install --user" not in src


def test_operator_python_prefers_psc_python_with_full_runtime(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    psc_python = tmp_path / "psc" / "python"
    _write_fake_python(psc_python, textual=True)
    _write_fake_python(bin_dir / "python3", textual=True)
    _write_fake_python(repo / ".venv/bin/python", textual=True)

    completed = _run_resolver(repo, bin_dir, psc_python=psc_python)

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(psc_python)


def test_operator_python_prefers_repo_venv_over_full_system_python(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    repo_python = repo / ".venv/bin/python"
    _write_fake_python(bin_dir / "python3", textual=True)
    _write_fake_python(repo_python, textual=True)

    completed = _run_resolver(repo, bin_dir)

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(repo_python)


@pytest.mark.parametrize("missing", ["cost_config", "cockpit_app", "textual"])
def test_operator_python_rejects_missing_runtime_module(tmp_path: Path, missing: str) -> None:
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    psc_python = tmp_path / "psc" / "python"
    repo_python = repo / ".venv/bin/python"
    availability = {"cost_config": True, "cockpit_app": True, "textual": True}
    availability[missing] = False
    _write_fake_python(psc_python, **availability)
    _write_fake_python(repo_python, textual=True)
    _write_fake_python(bin_dir / "python3", textual=False)

    completed = _run_resolver(repo, bin_dir, psc_python=psc_python)

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(repo_python)


def test_operator_python_accepts_runtime_without_legacy_orchestration_package(tmp_path: Path) -> None:
    """X4：沒有舊治理平面套件的 python 仍是合格的 operator runtime。"""
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    repo_python = repo / ".venv/bin/python"
    _write_fake_python(repo_python, textual=True)

    completed = _run_resolver(repo, bin_dir)

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(repo_python)


def test_operator_python_ignores_legacy_console_script_shebang(tmp_path: Path) -> None:
    """舊治理平面 console script 的 shebang 不再是候選來源。"""
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    pipx_python = tmp_path / "pipx" / "python"
    _write_fake_python(pipx_python, textual=True)
    legacy_cli = bin_dir / "cortex"
    legacy_cli.parent.mkdir(parents=True, exist_ok=True)
    legacy_cli.write_text(f"#!{pipx_python}\nexit 0\n", encoding="utf-8")
    legacy_cli.chmod(legacy_cli.stat().st_mode | stat.S_IXUSR)
    # 擋住真機的 /usr/bin/python3：它若裝了 textual 就會被選中，測試結果變成看機器。
    _write_fake_python(bin_dir / "python3", textual=False)

    completed = _run_resolver(repo, bin_dir)

    assert completed.returncode == 1
    assert completed.stdout == ""


def test_service_scripts_share_operator_runtime_resolver() -> None:
    for name in ("dream", "cost", "bot"):
        src = (REPO_ROOT / "scripts" / f"service-{name}.sh").read_text(encoding="utf-8")
        assert 'source "$REPO/scripts/start.sh" --source-only' in src
        assert 'resolve_operator_python "$REPO"' in src
        assert PEP668_INSTALL in src
        assert "pip install --user" not in src


def test_preflight_script_uses_test_runtime_resolver() -> None:
    src = PREFLIGHT_SH.read_text(encoding="utf-8")
    assert 'source "$script_dir/start.sh" --source-only' in src
    assert 'resolve_preflight_python "$repo_root"' in src
    assert 'exec env PYTHONPATH="$repo_root" "$python_bin" -m pytest' in src


def test_preflight_python_rejects_pytest_only_system_python_with_actionable_error(tmp_path: Path) -> None:
    # #344：無 .venv、無 PSC_PYTHON 的 checkout 只有一支「有 pytest 但缺 textual」的
    # 系統 python3；resolver 必須拒絕它並說明缺什麼、試過什麼。
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    repo.mkdir()
    system_python = bin_dir / "python3"
    _write_fake_preflight_runtime_python(system_python, textual=False)

    completed = _run_preflight_resolver(repo, bin_dir)

    assert completed.returncode != 0
    assert completed.stdout == ""
    assert str(system_python) in completed.stderr
    assert "textual" in completed.stderr
    assert LEGACY_PACKAGE not in completed.stderr
    assert "VIRTUAL_ENV" in completed.stderr
    assert "PSC_PYTHON" in completed.stderr


def test_preflight_python_prefers_virtual_env_over_repo_venv_and_system_python(tmp_path: Path) -> None:
    # #344：治理引擎 sanitized env 只放行 VIRTUAL_ENV，設它就要選到 operator runtime。
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    venv = tmp_path / "operator-venv"
    venv_python = venv / "bin" / "python"
    _write_fake_preflight_runtime_python(bin_dir / "python3", textual=False)
    _write_fake_preflight_runtime_python(repo / ".venv/bin/python", textual=True)
    _write_fake_preflight_runtime_python(venv_python, textual=True)

    completed = _run_preflight_resolver(repo, bin_dir, virtual_env=venv)

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(venv_python)
    assert completed.stderr == ""


def test_standalone_service_scripts_reuse_operator_resolver(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    repo_python = repo / ".venv/bin/python"
    scripts_dir = repo / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "start.sh").symlink_to(START_SH)
    _write_fake_python(bin_dir / "python3", textual=False)
    _write_fake_python(repo_python, textual=True)

    for name in ("cost", "dream", "bot"):
        completed = _run_service_resolver(REPO_ROOT / "scripts" / f"service-{name}.sh", repo, bin_dir)
        assert completed.returncode == 0, f"service-{name}: {completed.stderr}"
        assert completed.stdout.strip() == str(repo_python)


def test_preflight_script_reuses_test_runtime_resolver_in_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    scripts_dir = repo / "scripts"
    (repo / "tests").mkdir(parents=True)
    (repo / "custom-skills" / "bro" / "tests").mkdir(parents=True)
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "start.sh").symlink_to(START_SH)
    (scripts_dir / "preflight-tests.sh").symlink_to(PREFLIGHT_SH)

    log_path = tmp_path / "preflight.log"
    python = tmp_path / "psc" / "python"
    _write_fake_preflight_python(python, log_path)

    completed = _run_preflight_script(repo, python)

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout == ""
    assert completed.stderr == ""
    assert log_path.read_text(encoding="utf-8") == (
        f"PYTHONPATH={repo}\n"
        f"ARGS=-m pytest {repo}/tests/ {repo}/custom-skills/bro/tests/ -q\n"
    )


def test_preflight_uses_system_python_when_worktree_has_no_operator_venv(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    bin_dir = tmp_path / "bin"
    scripts_dir = repo / "scripts"
    (repo / "tests").mkdir(parents=True)
    (repo / "custom-skills" / "bro" / "tests").mkdir(parents=True)
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "start.sh").symlink_to(START_SH)
    (scripts_dir / "preflight-tests.sh").symlink_to(PREFLIGHT_SH)

    log_path = tmp_path / "preflight-system.log"
    _write_fake_preflight_python(bin_dir / "python3", log_path)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "EXPECTED_REPO": str(repo),
    }
    env.pop("PSC_PYTHON", None)
    env.pop("PSC_REPO_ROOT", None)
    # start.sh 依設計優先用 $VIRTUAL_ENV/bin/python（治理引擎的 sanitized env 只轉發
    # VIRTUAL_ENV）；本測試要驗的是「無 operator venv 時退到 PATH python3」，因此
    # 必須把呼叫端的 VIRTUAL_ENV 也剝掉，否則在帶 VIRTUAL_ENV=<repo>/.venv 的治理
    # gate 下會跑到真 pytest 而非假 python3。
    env.pop("VIRTUAL_ENV", None)
    completed = subprocess.run(
        [str(repo / "scripts" / "preflight-tests.sh")],
        cwd=repo,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout == ""
    assert completed.stderr == ""
    assert log_path.read_text(encoding="utf-8") == (
        f"PYTHONPATH={repo}\n"
        f"ARGS=-m pytest {repo}/tests/ {repo}/custom-skills/bro/tests/ -q\n"
    )


def test_readme_install_uses_repo_venv_for_operator_runtime() -> None:
    src = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "python3 -m venv .venv" in src
    assert ".venv/bin/python -m pip install --upgrade --force-reinstall -e ." in src
    assert ".venv/bin/python -m pip install pytest" in src
    assert ".venv/bin/python -m pytest tests/ -q" in src
    assert "\npip install --user -e ." not in src


# --- cutover-to-planes.sh 退役（WP-C9） ----------------------------------------


def _run_cutover(tmp_path: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    """以會記錄呼叫的假 git／pipx／systemctl／python3／hippo 執行退役後的腳本。"""
    bin_dir = tmp_path / "bin"
    log = tmp_path / "calls.log"
    for name in ("git", "pipx", "systemctl", "python3", "hippo", "pkill"):
        path = bin_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/usr/bin/env bash\nprintf '{name} %s\\n' \"$*\" >> \"$CALL_LOG\"\nexit 0\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "CALL_LOG": str(log)}
    completed = subprocess.run(
        ["/usr/bin/bash", str(CUTOVER_SH), *args],
        cwd=tmp_path,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    return completed, log


def test_cutover_script_is_retired_and_performs_no_actions(tmp_path: Path) -> None:
    completed, log = _run_cutover(tmp_path, str(tmp_path))

    assert completed.returncode == 2
    assert "已於 Thala M6 退役" in completed.stderr
    assert not log.exists(), log.read_text(encoding="utf-8") if log.exists() else ""


def test_cutover_script_source_only_defines_nothing_that_installs(tmp_path: Path) -> None:
    src = CUTOVER_SH.read_text(encoding="utf-8")
    for forbidden in ("paulsha-" + "cortex", "install " + "service", "-manager" + ".timer"):
        assert forbidden not in src
    assert "set -euo pipefail" in src
