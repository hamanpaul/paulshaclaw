"""start.sh 的執行環境守則（XDG_RUNTIME_DIR 正規化）。

回歸情境（2026-07-28）：啟動 start.sh 的 shell 沒有 XDG_RUNTIME_DIR 時，
`systemctl --user` 連不上 bus 而被誤判成 systemd 不可用，start lock 路徑也會
分裂成 /tmp 與 /run/user/<uid> 兩份。Thala M6 起 start.sh 不再管理任何編排平面
服務，這裡只保留與編排無關的環境正規化測試。
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
START_SH = REPO_ROOT / "scripts" / "start.sh"


def _run_start_fn(
    command: str,
    tmp_path: Path,
    *,
    requires: str,
    bin_dir: Path | None = None,
    extra_env: dict[str, str] | None = None,
    drop_xdg: bool = True,
) -> subprocess.CompletedProcess[str]:
    """在 source-only 模式下呼叫 start.sh 的單一函式。

    ``requires`` 是被測函式名：先斷言它有被 source 進來，否則 `command not found`
    的非零退出會被 `|| echo FREE` 之類的分支吃掉，變成假通過。
    """

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:/usr/bin:/bin" if bin_dir else "/usr/bin:/bin"
    if drop_xdg:
        env.pop("XDG_RUNTIME_DIR", None)
    env.update(extra_env or {})
    guard = f'declare -F {requires} >/dev/null || {{ echo "missing function: {requires}" >&2; exit 97; }}'
    return subprocess.run(
        [
            "/usr/bin/bash",
            "-c",
            f'source "$1" --source-only; {guard}; {command}',
            "bash",
            str(START_SH),
        ],
        cwd=REPO_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )



# --- XDG_RUNTIME_DIR 缺漏導致 systemd 誤判 -----------------------------------


def test_ensure_xdg_runtime_dir_fills_missing_value(tmp_path: Path) -> None:
    runtime = tmp_path / "run-user"
    runtime.mkdir()

    completed = _run_start_fn(
        f'ensure_xdg_runtime_dir "{runtime}"; printf "%s\\n" "${{XDG_RUNTIME_DIR:-UNSET}}"',
        tmp_path,
        requires="ensure_xdg_runtime_dir",
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(runtime)


def test_ensure_xdg_runtime_dir_keeps_existing_value(tmp_path: Path) -> None:
    runtime = tmp_path / "run-user"
    runtime.mkdir()
    preset = tmp_path / "preset"
    preset.mkdir()

    completed = _run_start_fn(
        f'ensure_xdg_runtime_dir "{runtime}"; printf "%s\\n" "${{XDG_RUNTIME_DIR:-UNSET}}"',
        tmp_path,
        requires="ensure_xdg_runtime_dir",
        extra_env={"XDG_RUNTIME_DIR": str(preset)},
        drop_xdg=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == str(preset)


def test_ensure_xdg_runtime_dir_ignores_absent_candidate(tmp_path: Path) -> None:
    completed = _run_start_fn(
        f'ensure_xdg_runtime_dir "{tmp_path / "missing"}"; printf "%s\\n" "${{XDG_RUNTIME_DIR:-UNSET}}"',
        tmp_path,
        requires="ensure_xdg_runtime_dir",
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "UNSET"


@pytest.mark.skipif(os.geteuid() == 0, reason="root 無視目錄權限，測不到不可寫分支")
def test_ensure_xdg_runtime_dir_ignores_unwritable_candidate(tmp_path: Path) -> None:
    runtime = tmp_path / "run-user"
    runtime.mkdir(mode=0o500)

    completed = _run_start_fn(
        f'ensure_xdg_runtime_dir "{runtime}"; printf "%s\\n" "${{XDG_RUNTIME_DIR:-UNSET}}"',
        tmp_path,
        requires="ensure_xdg_runtime_dir",
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "UNSET"


def test_start_sh_normalizes_xdg_runtime_dir_before_start_lock() -> None:
    """start_lock 也吃 XDG_RUNTIME_DIR，正規化必須早於它，否則同一台機器會有兩個 lock 路徑。"""

    src = START_SH.read_text(encoding="utf-8")
    call_index = src.index("\nensure_xdg_runtime_dir\n")
    lock_index = src.index('start_lock="${PSC_START_LOCK:-${XDG_RUNTIME_DIR:-/tmp}')

    assert call_index < lock_index, "ensure_xdg_runtime_dir 必須在 start_lock 之前呼叫"
