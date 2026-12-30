import json

import pytest

from paulshaclaw.core import bro_queue, codex_delivery as delivery


IDLE = "› \x1b[2mAsk Codex to do anything\x1b[0m\n\n  GPT"
RECAP = "  Your 2026 Codex Recap     \n› Watch now   \n  enter select · esc dismiss\n"
MESSAGE = "[bro:1] $bro hello\n  有看到嗎？"
PANE_PID = 4321  # 入列時的 pane PID；送字前比對的目前 PID 與此相同。


def _live_pid(_pane_id):
    return PANE_PID


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("PSC_AGENTS_ROOT", str(tmp_path))
    monkeypatch.setattr(delivery.time, "sleep", lambda _: None)
    return tmp_path / "history.jsonl"


def append(history, text):
    with history.open("a") as stream:
        stream.write(json.dumps({"text": text}) + "\n")


@pytest.mark.parametrize("year", ["2026", "2027"])
def test_recap_dismissed_then_multiline_confirmed(history, monkeypatch, year):
    calls = []
    screens = iter([
        RECAP.replace("2026", year) + IDLE, IDLE, "› [bro:1] $bro hello\n    有看到嗎？\n\n  GPT",
    ])
    monkeypatch.setattr(delivery, "_screen", lambda _: next(screens))

    def tmux(*args, data=None):
        calls.append((args, data))
        if args[-1] == "Enter":
            assert "history_offset" in bro_queue._read_entries(bro_queue.queue_file("%1"))[0]
            append(history, MESSAGE)

    monkeypatch.setattr(delivery, "_tmux", tmux)
    bro_queue.enqueue("%1", MESSAGE, codex=True, pane_pid=PANE_PID)
    assert bro_queue.flush("%1", resolve_pid=_live_pid).delivered == 1
    assert [args[-1] for args, _ in calls if args[0] == "send-keys"] == ["Escape", "Enter"]
    assert [data for _, data in calls if data] == [MESSAGE]


@pytest.mark.parametrize("screen", [
    "", "› draft\n\n", "esc dismiss\n" + IDLE, "esc to interrupt\n" + IDLE,
    RECAP.replace("2026", "123") + IDLE,
    RECAP.replace("2026", "20277") + IDLE,
    RECAP.replace("Watch now", "Other") + IDLE,
])
def test_no_keys_to_unready_composer(history, monkeypatch, screen):
    monkeypatch.setattr(delivery, "_screen", lambda _: screen)
    monkeypatch.setattr(delivery, "_tmux", lambda *a, **k: pytest.fail("unexpected key"))
    assert not delivery.deliver("%1", {"message": MESSAGE}, lambda: None, lambda: True)


def test_history_timeout_never_repastes_or_accepts_old_echo(history, monkeypatch):
    append(history, MESSAGE)
    screens = iter([IDLE, "› " + MESSAGE.replace("\n", "\n  ") + "\n"])
    clock = iter([0, 1, 4])
    monkeypatch.setattr(delivery, "_screen", lambda _: next(screens))
    monkeypatch.setattr(delivery, "_tmux", lambda *a, **kw: None)
    monkeypatch.setattr(delivery.time, "monotonic", lambda: next(clock))
    bro_queue.enqueue("%1", MESSAGE, codex=True, pane_pid=PANE_PID)
    assert bro_queue.flush("%1", resolve_pid=_live_pid).remaining == 1
    append(history, MESSAGE.replace("  ", " "))
    assert bro_queue.flush("%1", resolve_pid=_live_pid).remaining == 1
    append(history, MESSAGE)
    assert bro_queue.flush("%1", resolve_pid=_live_pid).delivered == 1


def test_codex_never_blindly_retries_pre_upgrade_queue(history):
    bro_queue.enqueue("%1", "legacy draft", pane_pid=PANE_PID)
    result = bro_queue.flush("%1", resolve_pid=_live_pid, codex_only=True, send=lambda *_: pytest.fail("unsafe resend"))
    assert result.remaining == 1


def test_codex_route_explicitly_requests_bro_and_preserves_body(history, monkeypatch):
    from paulshaclaw.core.daemon import PaulShiaBroDaemon

    daemon = object.__new__(PaulShiaBroDaemon)
    daemon._cockpit_pane_id = None
    monkeypatch.setattr(daemon, "_pane_current_command", lambda _: "codex")
    # 目標 pane 必須存在且有 PID（#410：送字前需確認 pane 仍有 agent）。
    monkeypatch.setattr(daemon, "_pane_pid", lambda _: PANE_PID)
    monkeypatch.setattr(daemon, "_pane_tty", lambda _: None)  # 不碰真實 tmux server
    monkeypatch.setattr(delivery, "_screen", lambda _: "")
    result = daemon.route_to_agent(user_id=123, text="hi\n  有看到嗎？", pane_id="%1")
    assert "尚未確認提交" in result
    entry, = bro_queue._read_entries(bro_queue.queue_file("%1"))
    assert entry["codex"]
    assert "$bro" in entry["message"]
    assert "TMUX_PANE=%1" in entry["message"]
    assert "--source-user-id 123" in entry["message"]
    assert entry["message"].endswith("\nhi\n  有看到嗎？")


@pytest.mark.parametrize("swap_at", ["ready", "loaded", "pasted"])
def test_flush_rechecks_pid_before_paste_and_enter(history, monkeypatch, swap_at):
    pid = PANE_PID
    writes = []

    def screen(_pane):
        nonlocal pid
        if not writes:
            if swap_at == "ready":
                pid += 1
            return IDLE
        return "› " + MESSAGE.replace("\n", "\n  ") + "\n"

    def tmux(command, *args, **kwargs):
        nonlocal pid
        writes.append(command)
        if (command, swap_at) in {("load-buffer", "loaded"), ("paste-buffer", "pasted")}:
            pid += 1
        if command == "send-keys":
            pytest.fail("不可對替換後的 pane 按 Enter")

    monkeypatch.setattr(delivery, "_screen", screen)
    monkeypatch.setattr(delivery, "_tmux", tmux)
    path = bro_queue.enqueue("%1", MESSAGE, codex=True, pane_pid=PANE_PID)
    original = path.read_bytes()
    result = bro_queue.flush("%1", resolve_pid=lambda _: pid)
    assert result.pane_mismatch and result.remaining == 1 and not result.delivered
    assert path.read_bytes() == original
    assert writes == ["load-buffer", "paste-buffer" if swap_at == "pasted" else "delete-buffer"]
