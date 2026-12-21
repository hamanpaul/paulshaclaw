"""launcher.supervisor 單元測試（#288 A 節、#346 degraded 啟動、Thala M6 WP-C9）。"""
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


def test_run_prints_degraded_summary_when_cockpit_is_terminated(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """#346: SIGTERM 接管時 run_cockpit 走 SystemExit(143)，degraded 摘要仍要印出來。"""
    _stub_startup(monkeypatch, tmp_path)
    monkeypatch.setattr(supervisor.Supervisor, "start_cost_loop", lambda self: None)

    def degraded_dream(self) -> None:
        self._note_degraded("dream loop exited before startup", log_name="dream.log")

    monkeypatch.setattr(supervisor.Supervisor, "start_dream", degraded_dream)

    def fake_run_cockpit(self) -> int:
        raise SystemExit(143)

    monkeypatch.setattr(supervisor.Supervisor, "run_cockpit", fake_run_cockpit)

    exit_code = supervisor.run()

    assert exit_code == 143
    err = capsys.readouterr().err
    assert "本次為 degraded 啟動" in err
    assert "dream loop exited before startup" in err


def test_note_degraded_message_reflects_no_cockpit_mode(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """#346 對抗審查 MINOR3：--no-cockpit 下訊息不得宣稱 cockpit 仍會啟動。"""
    agents_root = tmp_path / "agents"
    monkeypatch.setenv("PSC_AGENTS_ROOT", str(agents_root))

    sup = supervisor.Supervisor(no_cockpit=True)
    sup._note_degraded("test message", log_name="dream.log")

    err = capsys.readouterr().err
    assert "--no-cockpit" in err
    assert "cockpit 仍照常啟動" not in err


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
