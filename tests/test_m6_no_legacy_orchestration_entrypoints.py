"""M6 X4／WP-C10：§5.2 的每一個啟動入口，在沒有舊治理平面套件的環境都能啟動，
且不安裝、不 import、不啟動它。

做法：用一支包裝 python（真 interpreter + sitecustomize 的 import 攔截器）跑各入口；
攔截器讓舊套件「不存在」，並把任何嘗試記到檔案——測試同時斷言入口成功、嘗試為零。
除了 --help 這類淺層入口，也在攔截器下實際走到啟動路徑：supervisor.run（launcher up
與裸 psc）、cockpit 建出 app 並掛載（headless，連假 thala consumer socket）、start.sh
主流程跑到 cockpit；子程序、tmux、systemctl 都是假的。每個 harness 都有對照案例。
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


#: 只從父環境帶這幾個與路徑無關的變數；其餘（所有 PSC_*、XDG_*、HOME、VIRTUAL_ENV、
#: TMUX…）一律不繼承，再把 paulshaclaw 會讀的路徑類變數全部指向暫存目錄。
_ENV_PASSTHROUGH = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ")
#: paulshaclaw（config/paths.py 與各模組）讀取的路徑類變數 → 暫存目錄下的名稱。
_PATH_ENV = {
    "PSC_HOME_ROOT": "home",
    "PSC_AGENTS_ROOT": "agents",
    "PSC_CONFIG_ROOT": "config",
    "PSC_STATE_ROOT": "state",
    "PSC_RUN_ROOT": "run",
    "PSC_LOG_ROOT": "log",
    "PSC_CONTROL_ROOT": "control",
    "PSC_SPECS_ROOT": "specs",
    "PSC_MEMORY_ROOT": "memory",
    "PSC_NOTES_ROOT": "notes",
    "PSC_COORDINATOR_ROOT": "coordinator",
    "PSC_WORKTREE_ROOT": "worktrees",
    "PSC_MAX_ROOT": "max",
    "PSC_CLAUDE_ROOT": "claude",
    "PSC_CODEX_ROOT": "codex",
    "PSC_EXTRA_CORPUS_ROOT": "extra-corpus",
    "PSC_START_LOCK": "start.lock",
    "PSC_THALA_CURSOR_PATH": "thala-cursor.json",
    "PSC_TELEGRAM_BINDINGS_PATH": "telegram-bindings.json",
    "PSC_MESSAGE_PANE_MAP_PATH": "message-pane-map.json",
}


def _isolated_env(tmp_path: Path, log: Path) -> dict[str, str]:
    """以白名單組子程序環境：任何父 shell 的 PSC_*／XDG_*／HOME 都不會帶進來。"""
    sandbox = tmp_path / "sandbox"
    home = sandbox / "home"
    home.mkdir(parents=True, exist_ok=True)
    env = {key: os.environ[key] for key in _ENV_PASSTHROUGH if key in os.environ}
    env.update({name: str(sandbox / leaf) for name, leaf in _PATH_ENV.items()})
    env.update(
        {
            "PATH": "/usr/bin:/bin",
            "HOME": str(home),
            "USER": "x4",
            "LOGNAME": "x4",
            "PSC_OPERATOR_INSTANCE": f"x4test{os.getpid()}",
            "LEGACY_IMPORT_LOG": str(log),
            "PYTHONPATH": str(REPO_ROOT),
        }
    )
    return env


def _make_blocked_python(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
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
    return wrapper, log, _isolated_env(tmp_path, log)


@pytest.fixture()
def blocked_python(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    return _make_blocked_python(tmp_path)


def _run(argv: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=cwd, env=env, check=False, capture_output=True, text=True, timeout=60)


def _attempts(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").split() if log.exists() else []


def test_blocker_really_hides_the_legacy_package(blocked_python, tmp_path):
    python, log, env = blocked_python
    completed = _run([str(python), "-c", f"import {LEGACY_PACKAGE}"], env, tmp_path)
    _evidence("bare import", completed, log)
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
    # 停用入口與狀態查詢都不得留下任何檔案（舊編排請求檔、cursor…）。
    sandbox = tmp_path / "sandbox"
    assert [path for path in sandbox.rglob("*") if path.is_file()] == []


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


# =============================================================================
# 實際走到啟動路徑（審查 important #3）：在攔截器下真的跑 supervisor.run、裸 psc、
# cockpit 建出 app 並掛載、start.sh 主流程；子程序、tmux、systemctl 一律是假的。
# 每個 harness 都有對照案例：在同一條路徑插入一次舊套件 import，攔截器必須抓到。
# =============================================================================

_SUPERVISOR_HARNESS = r'''
import json, os, subprocess, sys, time

REAL_POPEN = subprocess.Popen
spawned = []


class FakeChild:
    _next_pid = 60000

    def __init__(self, argv):
        FakeChild._next_pid += 1
        self.pid = FakeChild._next_pid
        self.argv = argv
        self.returncode = None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9


def fake_popen(args, *a, **kw):
    argv = [str(x) for x in (args if isinstance(args, (list, tuple)) else [args])]
    if argv and argv[0] == sys.executable:
        spawned.append(argv[1:])  # cost／dream／telegram／cockpit：記下、不真的起
        return FakeChild(argv)
    return REAL_POPEN(args, *a, **kw)  # 例如假 tmux、假 systemctl


subprocess.Popen = fake_popen
time.sleep = lambda *_a, **_k: None

if os.environ.get("X4_CONTROL") == "1":
    from paulshaclaw.launcher import supervisor as _sup

    _orig = _sup.Supervisor.start_dream

    def _start_dream_with_legacy(self):
        import paulsha_cortex.cli  # 對照：模擬舊流程在啟動途中 import 舊治理平面
        return _orig(self)

    _sup.Supervisor.start_dream = _start_dream_with_legacy

entry = sys.argv[1]
if entry == "launcher-up":
    from paulshaclaw.launcher.cli import main
    rc = main(["up"])
elif entry == "psc-bare":
    from paulshaclaw.cli import main
    rc = main([])
else:
    raise SystemExit(f"unknown entry {entry}")
print("X4-RESULT " + json.dumps({"rc": rc, "spawned": spawned}, ensure_ascii=False))
'''

_COCKPIT_HARNESS = r'''
import json, os, sys, time

from paulshaclaw.cockpit import app as app_mod

seen = {}
_orig_run = app_mod.CockpitApp.run


async def _autopilot(pilot):
    app = pilot.app
    await pilot.pause()
    jobs = app.query_one("#global-jobs")
    deadline = time.monotonic() + 8
    while "查詢中" in str(jobs.border_subtitle) and time.monotonic() < deadline:
        await pilot.pause(0.1)
    seen["subtitle"] = str(jobs.border_subtitle)
    seen["title"] = str(jobs.border_title)
    seen["jobs"] = [str(node.label) for node in jobs.root.children]
    seen["work_rows"] = len(app.query_one("#work-list").children)
    if os.environ.get("X4_CONTROL") == "1":
        import paulsha_cortex.control.client  # 對照：模擬舊 cockpit 掛載時 import 舊治理平面
    await pilot.press("t")  # 已停用的 manager tick：只提示、不送請求
    await pilot.pause()
    seen["mounted"] = True
    app.exit()


def _headless_run(self, **_kwargs):
    result = _orig_run(self, headless=True, size=(120, 40), auto_pilot=_autopilot)
    seen["return_code"] = self.return_code
    seen["poller_running"] = self.jobs_poller.running if hasattr(self.jobs_poller, "running") else None
    return result


app_mod.CockpitApp.run = _headless_run
from paulshaclaw.cockpit.__main__ import main

rc = main(sys.argv[1:])
print("X4-COCKPIT " + json.dumps({"rc": rc, **seen}, ensure_ascii=False))
sys.exit(rc or (seen.get("return_code") or 0))
'''

_FAKE_PANE_LINE = "%%0\\tx4\\t0\\tcockpit\\tpython\\t0\\t0\\t120\\t40\\t1\\t\\t/tmp\\tx4host"


def _write_exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _make_stub_host(blocked, tmp_path: Path):
    """假 tmux／systemctl／pipx／cortex／sleep 放在 PATH 最前面；HOME、lock、cursor 都在暫存目錄。

    takeover 會 `systemctl --user stop <operator>-cost.service`：一定要打到假的，且
    instance 名是隨機的測試名，就算漏網也不會碰到主機上真的單元。
    """
    python, log, env = blocked
    fakebin = tmp_path / "fakebin"
    calls = tmp_path / "calls.log"
    for name in ("systemctl", "pipx", "cortex"):
        _write_exe(fakebin / name, f"#!/usr/bin/env bash\nprintf '{name} %s\\n' \"$*\" >> \"$CALL_LOG\"\nexit 0\n")
    _write_exe(
        fakebin / "tmux",
        "#!/usr/bin/env bash\n"
        "printf 'tmux %s\\n' \"$*\" >> \"$CALL_LOG\"\n"
        f"if [[ \"${{1:-}}\" == list-panes ]]; then printf '{_FAKE_PANE_LINE}\\n'; fi\n"
        "exit 0\n",
    )
    _write_exe(fakebin / "sleep", "#!/usr/bin/env bash\nexit 0\n")
    harness_dir = tmp_path / "harness"
    harness_dir.mkdir()
    (harness_dir / "x4_supervisor.py").write_text(_SUPERVISOR_HARNESS, encoding="utf-8")
    (harness_dir / "x4_cockpit.py").write_text(_COCKPIT_HARNESS, encoding="utf-8")
    env = dict(env)
    env.update(
        {
            "PATH": f"{fakebin}:/usr/bin:/bin",
            "CALL_LOG": str(calls),
            "PSC_DREAM_DISABLED": "1",
            "TMUX_PANE": "%0",
        }
    )
    return python, log, env, fakebin, calls, harness_dir


@pytest.fixture()
def stub_host(blocked_python, tmp_path):
    return _make_stub_host(blocked_python, tmp_path)


def _calls(calls: Path) -> list[str]:
    return calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []


def _assert_no_orchestration_side_effects(calls: Path, instance: str) -> None:
    for line in _calls(calls):
        assert "cortex" not in line, line
        assert not line.startswith("pipx"), line
        if line.startswith("systemctl"):
            # 只允許接管時停「操作面」自己的單元（隨機測試 instance），不得 enable／install。
            assert line.startswith(f"systemctl --user stop {instance}-"), line


def _evidence(label: str, completed: subprocess.CompletedProcess[str], log: Path) -> None:
    """對照案例的證據（pytest -rP 可見）：結束碼、攔截紀錄、stderr 最後一行。"""
    tail = (completed.stderr.strip().splitlines() or [""])[-1]
    print(f"[X4 control] {label}: rc={completed.returncode} attempts={_attempts(log)} stderr_tail={tail!r}")


def _json_line(stdout: str, marker: str) -> dict:
    for line in stdout.splitlines():
        if line.startswith(marker + " "):
            return json.loads(line[len(marker) + 1 :])
    raise AssertionError(f"沒有 {marker} 輸出：{stdout!r}")


@pytest.mark.parametrize("entry", ["launcher-up", "psc-bare"])
def test_supervisor_run_reaches_cockpit_without_legacy_package(stub_host, tmp_path, entry):
    python, log, env, _fakebin, calls, harness = stub_host
    env = {**env, "TMUX": "/tmp/x4-fake-tmux,1,0"}  # 走 stage8 footer 與 cost loop（都打到假 tmux／假子程序）
    completed = _run([str(python), str(harness / "x4_supervisor.py"), entry], env, tmp_path)
    assert completed.returncode == 0, completed.stderr
    result = _json_line(completed.stdout, "X4-RESULT")
    assert result["rc"] == 0
    spawned = [" ".join(argv) for argv in result["spawned"]]
    assert spawned == [
        "-m paulshaclaw.launcher.services cost",
        "-m paulshaclaw.launcher.services dream",
        "-m paulshaclaw.cockpit --cockpit-pane %0",
    ]
    assert _attempts(log) == []
    _assert_no_orchestration_side_effects(calls, env["PSC_OPERATOR_INSTANCE"])
    assert any(line.startswith("tmux set-option") for line in _calls(calls))  # footer 真的走過


def test_supervisor_harness_control_catches_legacy_import(stub_host, tmp_path):
    """對照：同一條 run 路徑若 import 舊套件，攔截器必須抓到、入口必須失敗。"""
    python, log, env, _fakebin, _calls_log, harness = stub_host
    completed = _run([str(python), str(harness / "x4_supervisor.py"), "launcher-up"], {**env, "X4_CONTROL": "1"}, tmp_path)
    _evidence("supervisor.run", completed, log)
    assert completed.returncode != 0
    assert "X4-RESULT" not in completed.stdout
    assert "ModuleNotFoundError" in completed.stderr
    assert _attempts(log) and all(name.startswith(LEGACY_PACKAGE) for name in _attempts(log))


def _cockpit_server():
    from thala_fake_monitor import FakeMonitorServer, FakeMonitorState, claim_status, runtime_view

    state = FakeMonitorState(
        runtime=runtime_view(open_claims=1),
        claims=[claim_status("claim-x4", running_jobs=[{"job": "job-1", "attempt": 1}])],
    )
    return FakeMonitorServer(state)


def test_cockpit_entry_builds_and_mounts_app_with_thala_data(stub_host, tmp_path):
    python, log, env, _fakebin, calls, harness = stub_host
    with _cockpit_server() as server:
        env = {**env, "PSC_THALA_CONSUMER_SOCKET": server.path}
        completed = _run([str(python), str(harness / "x4_cockpit.py"), "--cockpit-pane", "%0"], env, tmp_path)
        queries = {query["query"] for query in server.queries()}
    assert completed.returncode == 0, completed.stderr
    result = _json_line(completed.stdout, "X4-COCKPIT")
    assert result["mounted"] is True and result["return_code"] in (0, None)
    assert result["title"] == "JOBS · 1 open · 1 執行中"
    assert any("claim-x4" in label for label in result["jobs"])
    assert result["poller_running"] is False  # unmount 後背景執行緒已結束
    assert queries <= {"runtime_status", "status", "decision_queue", "events", "inspect"}
    assert _attempts(log) == []
    _assert_no_orchestration_side_effects(calls, env["PSC_OPERATOR_INSTANCE"])
    assert any(line.startswith("tmux list-panes") for line in _calls(calls))


def test_cockpit_harness_control_catches_legacy_import(stub_host, tmp_path):
    python, log, env, _fakebin, _calls_log, harness = stub_host
    completed = _run(
        [str(python), str(harness / "x4_cockpit.py"), "--cockpit-pane", "%0"], {**env, "X4_CONTROL": "1"}, tmp_path
    )
    _evidence("cockpit mount", completed, log)
    # import 失敗：Textual 把 autopilot 的例外拋出 app.run，入口以非零結束、沒有走完掛載流程。
    assert completed.returncode != 0, completed.stdout
    assert '"mounted": true' not in completed.stdout
    assert "ModuleNotFoundError" in completed.stderr + completed.stdout
    assert _attempts(log) and all(name.startswith(LEGACY_PACKAGE) for name in _attempts(log))


def _fake_operator_python(stub_host) -> Path:
    """start.sh 的 PY：探測與 lock 模組交給真 interpreter（攔截器下）；cockpit 交給 headless harness。"""
    python, _log, _env, fakebin, _calls, harness = stub_host
    return _write_exe(
        fakebin.parent / "operator-python" / "python",
        "#!/usr/bin/env bash\n"
        "printf '%s\\n' \"$*\" >> \"$PY_LOG\"\n"
        "if [[ \"${1:-}\" == -m && \"${2:-}\" == paulshaclaw.cockpit ]]; then\n"
        "  shift 2\n"
        f"  exec \"{python}\" \"{harness / 'x4_cockpit.py'}\" \"$@\"\n"
        "fi\n"
        f"exec \"{python}\" \"$@\"\n",
    )


def _run_start_sh(start_sh: Path, stub_host, tmp_path, *, socket: str | None = None):
    _python, _log, env, _fakebin, _calls, _harness = stub_host
    py = _fake_operator_python(stub_host)
    py_log = tmp_path / "py.log"
    env = {**env, "PSC_PYTHON": str(py), "PY_LOG": str(py_log)}
    env.pop("PYTHONPATH", None)
    if socket:
        env["PSC_THALA_CONSUMER_SOCKET"] = socket
    completed = subprocess.run(
        ["/usr/bin/bash", str(start_sh)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
    )
    lines = py_log.read_text(encoding="utf-8").splitlines() if py_log.exists() else []
    return completed, lines, env


def test_start_sh_main_flow_runs_to_cockpit_without_installing_or_starting_legacy(stub_host, tmp_path):
    _python, log, _env, _fakebin, calls, _harness = stub_host
    with _cockpit_server() as server:
        completed, py_calls, env = _run_start_sh(REPO_ROOT / "scripts" / "start.sh", stub_host, tmp_path, socket=server.path)
    print(f"[X4] start.sh: rc={completed.returncode} attempts={_attempts(log)} py_calls={[c.split(chr(10))[0][:60] for c in py_calls]} host_calls={_calls(calls)}")
    assert completed.returncode == 0, completed.stderr
    joined = "\n".join(py_calls)
    assert "-m paulshaclaw.launcher.lock takeover" in joined  # 走過 runtime 解析與接管
    assert "-m paulshaclaw.cockpit --cockpit-pane %0" in joined  # 走到最後的 cockpit
    assert LEGACY_PACKAGE not in joined and "install service" not in joined and "manager_daemon" not in joined
    result = _json_line(completed.stdout, "X4-COCKPIT")
    assert result["mounted"] is True and "claim-x4" in " ".join(result["jobs"])
    assert _attempts(log) == []
    _assert_no_orchestration_side_effects(calls, env["PSC_OPERATOR_INSTANCE"])


def test_start_sh_harness_control_catches_pre_m6_runtime_probe(stub_host, tmp_path):
    """對照：把 M6 前的 operator 探測（會 import 舊套件）放回 start.sh 副本，harness 必須抓到。"""
    _python, log, _env, _fakebin, _calls, _harness = stub_host
    repo = tmp_path / "pre-m6-repo"
    (repo / "scripts").mkdir(parents=True)
    src = (REPO_ROOT / "scripts" / "start.sh").read_text(encoding="utf-8")
    probe = "local probe=$'import paulshaclaw.cost.config"
    assert probe in src
    (repo / "scripts" / "start.sh").write_text(
        src.replace(probe, f"local probe=$'import {LEGACY_PACKAGE}.cli\\nimport paulshaclaw.cost.config"),
        encoding="utf-8",
    )
    for name in ("service-cost.sh", "service-dream.sh", "service-bot.sh"):
        (repo / "scripts" / name).symlink_to(REPO_ROOT / "scripts" / name)
    completed, py_calls, _env = _run_start_sh(repo / "scripts" / "start.sh", stub_host, tmp_path)
    _evidence("start.sh (pre-M6 probe)", completed, log)
    assert completed.returncode != 0
    assert not any(line.startswith("-m paulshaclaw.cockpit") for line in py_calls)  # 沒走到 cockpit
    assert f"{LEGACY_PACKAGE}.cli" in _attempts(log) or LEGACY_PACKAGE in _attempts(log)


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



# -- 環境隔離（收尾 minor #5）：父 shell 帶任何真實路徑都不會被碰到 ------------------------


def test_harnesses_never_touch_paths_from_the_parent_environment(tmp_path, monkeypatch):
    sentinel = tmp_path / "parent-real-paths"
    for name in [*(_PATH_ENV), "HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME", "XDG_CONFIG_HOME"]:
        target = sentinel / name.lower()
        target.mkdir(parents=True, exist_ok=True)
        if name.endswith(("_LOCK", "_PATH")):
            target = target / "file"
        monkeypatch.setenv(name, str(target))
    monkeypatch.setenv("PSC_THALA_CONSUMER_SOCKET", str(sentinel / "psc_thala_consumer_socket.sock"))
    monkeypatch.setenv("TMUX", "/tmp/parent-tmux,1,0")
    before = sorted(str(path) for path in sentinel.rglob("*"))

    work = tmp_path / "work"
    work.mkdir()
    blocked = _make_blocked_python(work)
    stub = _make_stub_host(blocked, work)
    python, log, env, _fakebin, calls, harness = stub
    assert all(not key.startswith("XDG_") for key in env)
    assert all(str(sentinel) not in value for value in env.values())

    with _cockpit_server() as server:
        runs = [
            _run([str(python), "-m", "paulshaclaw.core.daemon", "--config", str(_core_config(work)), "--command", "/manager status"], env, work),
            _run([str(python), str(harness / "x4_supervisor.py"), "launcher-up"], env, work),
            _run([str(python), str(harness / "x4_cockpit.py"), "--cockpit-pane", "%0"], {**env, "PSC_THALA_CONSUMER_SOCKET": server.path}, work),
        ]
        completed, _py_calls, _env = _run_start_sh(REPO_ROOT / "scripts" / "start.sh", stub, work, socket=server.path)
        runs.append(completed)
    for run in runs:
        assert run.returncode == 0, run.stderr
    assert _attempts(log) == []
    after = sorted(str(path) for path in sentinel.rglob("*"))
    assert after == before, "父環境指向的真實路徑出現新檔案"
    # 檔案只會落在暫存 sandbox 裡（cursor、start lock 等）。
    assert (work / "sandbox" / "thala-cursor.json").exists()
