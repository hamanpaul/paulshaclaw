from __future__ import annotations

import json

from paulshaclaw.core.daemon import PaulShiaBroDaemon


def _format_message(result: dict[str, object]) -> str:
    if result.get("kind") in {"help", "manager", "disabled"}:
        return str(result["text"])
    if result.get("kind") == "tmate":
        state = str(result.get("state", "unknown"))
        if state == "running" and all(result.get(key) for key in ("ssh", "web", "ssh_ro", "web_ro")):
            return "\n".join(
                [
                    "tmate: running",
                    f"ssh: {result['ssh']}",
                    f"web: {result['web']}",
                    f"ssh_ro: {result['ssh_ro']}",
                    f"web_ro: {result['web_ro']}",
                ]
            )
        return f"tmate: {state}"
    if result.get("kind") == "agent":
        if result.get("state") == "ambiguous":
            if result.get("stop_skipped"):
                title = "agent: 偵測到多個，未指定對象，未停止任何 agent"
            else:
                title = "agent: 偵測到多個，尚未選擇"
            lines = [title]
            for candidate in result.get("candidates") or []:
                if isinstance(candidate, dict):
                    lines.append(
                        f"- {candidate.get('pane_id')} {candidate.get('agent')}｜"
                        f"{candidate.get('dir_name')}｜{candidate.get('location')}"
                    )
                    lines.append(f"  /agent attach {candidate.get('pane_id')}")
            if result.get("stop_skipped"):
                lines.append("請先 /agent attach %N 指定後再 /agent stop")
            return "\n".join(lines)
        if result.get("attach_starting"):
            title = "agent: attach 啟動中（agent 尚未就緒）"
        elif result.get("attach_invalid"):
            title = "agent: attach 已失效（請重選）"
        elif result.get("already_running"):
            title = "agent: already_running"
        elif result.get("already_stopped"):
            title = "agent: already_stopped"
        elif result.get("started"):
            title = "agent: started"
        elif result.get("stopped"):
            title = "agent: stopped"
        elif result.get("attached"):
            title = f"agent: attached ({result.get('state', 'unknown')})"
        elif result.get("detached"):
            title = "agent: detached"
        elif result.get("already_detached"):
            title = "agent: already_detached"
        else:
            title = f"agent: {result.get('state', 'unknown')}"

        lines = [title]
        pane_id = result.get("pane_id")
        if pane_id:
            lines.append(f"pane: {pane_id}")
        if "pid" in result and result.get("pid") is not None:
            lines.append(f"pid: {result['pid']}")
        if result.get("attach_starting"):
            lines.append("agent 就緒前訊息暫不送出；仍未出現時會標示失效，請重選")
        if result.get("attach_invalid"):
            lines.append(f"原因：{result.get('attach_problem', '未知')}")
            lines.append("請用 /agent attach %N 重新選擇（不會自動改用其他 agent）")
        return "\n".join(lines)
    if "sent" in result:
        return f"已送出 -> {result['pane_id']}\n{result['sent']}"
    if "daemon" in result:
        lines = [
            f"{result['daemon']} 狀態",
            f"project={result['project']}",
            "",
            "Agents:",
            str(result.get("panes", "(unavailable)")),
        ]
        return "\n".join(lines)
    # M6：派工入口已停用，不再有「已派工」回覆；其餘結果原樣呈現文字。
    for key in ("text", "stdout", "message"):
        value = result.get(key)
        if isinstance(value, str) and value:
            return value
    return json.dumps(result, ensure_ascii=False, sort_keys=True)


class TelegramCommandRouter:
    def __init__(self, daemon: PaulShiaBroDaemon) -> None:
        self.daemon = daemon

    def handle_message(
        self,
        *,
        user_id: int,
        text: str,
        pane_id: str | None = None,
        pane_pid: int | None = None,
    ) -> dict[str, object]:
        if user_id not in self.daemon.config.allowed_user_ids:
            return {
                "ok": False,
                "message": "未授權使用者",
            }

        if not text.lstrip().startswith("/"):
            # pane_pid 只在 reply-to 對應表有記錄時才傳，讓 daemon 能確認仍是同一個 pane。
            extra: dict[str, object] = {} if pane_pid is None else {"pane_pid": pane_pid}
            try:
                return {
                    "ok": True,
                    "message": self.daemon.route_to_agent(user_id=user_id, text=text, pane_id=pane_id, **extra),
                }
            except ValueError as error:
                return {
                    "ok": False,
                    "message": str(error),
                }

        try:
            result = self.daemon.handle_command(text.lstrip())
        except ValueError as error:
            return {
                "ok": False,
                "message": str(error),
            }
        return {
            "ok": True,
            "message": _format_message(result),
            "result": result,
        }
