"""launcher.supervisor 單元測試（#288 A 節、Thala M6 WP-C9）。"""
from __future__ import annotations

import inspect
from pathlib import Path

from paulshaclaw.launcher import supervisor

REPO_ROOT = Path(__file__).resolve().parents[1]
LEGACY_PACKAGE = "paulsha" + "_cortex"


class _FakePopen:
    """假 Popen：模擬 spawn 後的子程序（預設已退出）。"""

    def __init__(self, *, exit_code: int | None = 1, pid: int = 4242) -> None:
        self.pid = pid
        self.returncode = exit_code
        self._exit_code = exit_code
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self._exit_code

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int | None:
        return self._exit_code

    def kill(self) -> None:
        self.killed = True


def _stub_startup(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PSC_AGENTS_ROOT", str(tmp_path / "agents"))
    monkeypatch.setattr(supervisor, "ensure_xdg_runtime_dir", lambda: None)
    monkeypatch.setattr(supervisor.Supervisor, "acquire_start_lock", lambda self: None)
    monkeypatch.setattr(supervisor, "load_default_telegram_env", lambda: None)
    monkeypatch.setattr(supervisor, "telegram_gate", lambda: False)
    monkeypatch.setattr(supervisor, "apply_stage8_footer", lambda: None)
    monkeypatch.setattr(supervisor.time, "sleep", lambda *_args, **_kwargs: None)


def test_supervisor_has_no_orchestration_plane_steps() -> None:
    """WP-C9：release 啟動路徑不再偵測、fallback 或驗活任何編排平面服務。"""
    source = inspect.getsource(supervisor)
    for forbidden in (LEGACY_PACKAGE, "ensure_" + "cortex", "verify_" + "cortex_fallback_alive"):
        assert forbidden not in source
    assert not hasattr(supervisor.Supervisor, "ensure_" + "cortex")
    assert not hasattr(supervisor, "_manager_lock_is_held")
    assert not hasattr(supervisor, "_monitor_is_running")


def test_run_spawns_only_operator_services_and_launches_cockpit(tmp_path: Path, monkeypatch) -> None:
    _stub_startup(monkeypatch, tmp_path)
    monkeypatch.setenv("TMUX", "/tmp/tmux-test,1,0")
    spawned: list[list[str]] = []

    def fake_spawn(self, name, cmd, *, log_name, extra_env=None):
        spawned.append(list(cmd))
        child = _FakePopen(exit_code=None)
        self.children[name] = child
        return child

    monkeypatch.setattr(supervisor.Supervisor, "_spawn_service", fake_spawn)
    cockpit_calls: list[bool] = []
    monkeypatch.setattr(supervisor.Supervisor, "run_cockpit", lambda self: cockpit_calls.append(True) or 0)

    assert supervisor.run() == 0
    assert cockpit_calls == [True]
    modules = [cmd[2] if len(cmd) > 2 else "" for cmd in spawned]
    assert modules == ["paulshaclaw.launcher.services", "paulshaclaw.launcher.services"]
    assert all(LEGACY_PACKAGE not in " ".join(cmd) for cmd in spawned)
    assert all("manager_daemon" not in " ".join(cmd) for cmd in spawned)


def _spawn_exited_children(monkeypatch) -> list[str]:
    """讓每個子服務一 spawn 就已退出；回傳依序啟動過的服務名稱。"""
    spawned: list[str] = []

    def fake_spawn(self, name, cmd, *, log_name, extra_env=None):
        spawned.append(name)
        child = _FakePopen()
        self.children[name] = child
        return child

    monkeypatch.setattr(supervisor.Supervisor, "_spawn_service", fake_spawn)
    return spawned


def test_run_returns_signal_exit_code_when_cockpit_is_terminated(tmp_path: Path, monkeypatch) -> None:
    """SIGTERM 接管時 run_cockpit 走 SystemExit(143)，結束碼原樣回傳。"""
    _stub_startup(monkeypatch, tmp_path)
    _spawn_exited_children(monkeypatch)

    def fake_run_cockpit(self) -> int:
        raise SystemExit(143)

    monkeypatch.setattr(supervisor.Supervisor, "run_cockpit", fake_run_cockpit)

    assert supervisor.run() == 143


def test_run_fails_closed_without_cockpit_when_telegram_is_not_ready(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """docs/install.md §A：Telegram 未就緒＝印出原因、exit 1，不起 cockpit。"""
    _stub_startup(monkeypatch, tmp_path)
    monkeypatch.setattr(supervisor, "telegram_gate", lambda: True)
    monkeypatch.setenv("PSC_RUN_ROOT", str(tmp_path / "run"))
    spawned = _spawn_exited_children(monkeypatch)
    cockpit_calls: list[bool] = []
    monkeypatch.setattr(supervisor.Supervisor, "run_cockpit", lambda self: cockpit_calls.append(True) or 0)

    assert supervisor.run() == 1

    assert spawned[-1] == "telegram"
    assert cockpit_calls == []
    assert "telegram listener exited before ready" in capsys.readouterr().err


def test_run_reports_unopenable_start_lock_without_claiming_a_holder(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """XDG_RUNTIME_DIR 已設但目錄不存在（WSL 開機未完成）：說明真因，不誤稱有持有者。"""
    monkeypatch.setenv("PSC_AGENTS_ROOT", str(tmp_path / "agents"))
    monkeypatch.delenv("PSC_START_LOCK", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "missing"))

    assert supervisor.run() == 1

    err = capsys.readouterr().err
    assert str(tmp_path / "missing") in err
    assert "被持有" not in err
    assert "接管既有" not in err


def test_run_starts_cockpit_when_dream_and_cost_exit_early(tmp_path: Path, monkeypatch, capsys) -> None:
    """docs/install.md §A：dream／cost 提早退出不擋啟動、不印警告，只看得到各自的 log。"""
    _stub_startup(monkeypatch, tmp_path)
    monkeypatch.setenv("TMUX", "/tmp/tmux-test,1,0")
    spawned = _spawn_exited_children(monkeypatch)
    cockpit_calls: list[bool] = []
    monkeypatch.setattr(supervisor.Supervisor, "run_cockpit", lambda self: cockpit_calls.append(True) or 0)

    assert supervisor.run() == 0

    assert spawned == ["cost", "dream"]
    assert cockpit_calls == [True]
    assert capsys.readouterr().err == ""


def test_shutdown_terminates_children_and_releases_lock(tmp_path: Path, monkeypatch) -> None:
    released: list[bool] = []

    class _Lock:
        def release(self) -> None:
            released.append(True)

    sup = supervisor.Supervisor()
    alive = _FakePopen(exit_code=None)
    sup.children["dream"] = alive
    sup.held_lock = _Lock()  # type: ignore[assignment]

    sup.shutdown()
    sup.shutdown()  # 冪等

    assert alive.terminated
    assert released == [True]
