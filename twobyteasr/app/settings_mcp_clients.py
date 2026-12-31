"""「连接 AI 客户端」 on the 外部 AI（MCP） page (2026-12-23).

One panel for every client in ``mcp_clients.CLIENTS``: is it installed, what its
config holds, the exact text that would be written, how to do it by hand, a
real start-and-handshake test, and removal. Nothing here is written without the
preview being accepted, and only our own entry is ever added or taken out.

The user (3.png): the page was built around Claude Desktop, and said "not
found" to everybody who uses something else.
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ..design.main_ui_dialogs import SpringDialog
from ..design.presentation import button_role, field_width
from ..design.studio_theme import StudioComboBox
from ..i18n import bind_text, tr
from ..local_mcp import mcp_clients, mcp_common
from ..local_mcp.client_files import ConfigError
from . import ui_zoom


class ChangePreview(SpringDialog):
    """What will be added to (or taken out of) which file, word for word."""

    ENTRY_ANIMATED = False
    EXIT_ANIMATED = False

    def __init__(self, parent, change, name):
        super().__init__(parent)
        self.setObjectName("mcpChangePreview")
        self.resize(ui_zoom.px(560), ui_zoom.px(430))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(10)
        title = QLabel(tr("从 {name} 移除兔白", name=name) if change.removes else tr("写入 {name} 配置", name=name))
        title.setObjectName("settingsQuestion")
        layout.addWidget(title)
        if change.removes:
            words = tr("会从这个文件里拿掉下面这一项，其他内容和注释不变。先备份，备份放在同一个文件夹。")
        elif change.replaces:
            words = tr("这个文件里已有 2byteasr，会换成下面的内容；其他内容和注释不变。先备份，备份放在同一个文件夹。")
        elif change.before:
            words = tr("会在这个文件里加入下面这一项，其他内容和注释不变。先备份，备份放在同一个文件夹。")
        else:
            words = tr("这个文件还不存在，会新建它，里面只有下面这一项。")
        note = QLabel(words)
        note.setObjectName("settingsDescription")
        note.setWordWrap(True)
        layout.addWidget(note)
        path = QLabel(str(change.path))
        path.setObjectName("settingsRowTitle")
        path.setWordWrap(True)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(path)
        self.text = QPlainTextEdit(change.snippet.replace("\r\n", "\n").rstrip("\n"))
        self.text.setObjectName("mcpChangeText")
        self.text.setAccessibleName(tr("将要写入的内容"))
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.text, 1)
        promise = QLabel(tr("里面没有 API Key，也不会改这个客户端的任何权限。"))
        promise.setObjectName("settingsDescription")
        promise.setWordWrap(True)
        promise.setVisible(not change.removes)
        layout.addWidget(promise)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = button_role(bind_text(QPushButton(), "取消"), "secondary")
        cancel.clicked.connect(self.reject)
        self.confirm = button_role(QPushButton(tr("移除") if change.removes else tr("写入")), "primary")
        self.confirm.setObjectName("mcpChangeConfirm")
        self.confirm.clicked.connect(self.accept)
        cancel.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(self.confirm)
        layout.addLayout(row)


def confirm_change(parent, change, name) -> bool:
    dialog = ChangePreview(parent, change, name)
    try:
        return dialog.exec() == ChangePreview.DialogCode.Accepted
    finally:
        dialog.deleteLater()


class McpClientPanel(QWidget):
    """``listening`` returns (bridge or None, is it listening); ``enabled`` the page's own switch."""

    def __init__(self, dialog, *, bridge, enabled, permissions):
        super().__init__(dialog)
        self._bridge, self._enabled, self._permissions = bridge, enabled, permissions
        self._message, self._probe, self._ignored = "", None, []
        self._claude = {"at": -10.0, "started": None}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        pick = QHBoxLayout()
        title = bind_text(QLabel(), "选择客户端")
        title.setObjectName("settingsRowTitle")
        pick.addWidget(title, 1)
        self.client = field_width(StudioComboBox(), "preferred")
        self.client.setAccessibleName(tr("选择客户端"))
        for row in mcp_clients.CLIENTS:
            self.client.addItem(tr(row.name), row.id)
        pick.addWidget(self.client)
        layout.addLayout(pick)

        card = QFrame()
        card.setObjectName("settingsPathField")
        inside = QVBoxLayout(card)
        inside.setContentsMargins(16, 12, 16, 12)
        inside.setSpacing(6)
        self.status = QLabel()
        self.status.setObjectName("mcpStatus")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inside.addWidget(self.status)
        self.place = QLabel()
        self.place.setObjectName("settingsDescription")
        self.place.setWordWrap(True)
        self.place.setTextFormat(Qt.TextFormat.PlainText)
        self.place.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inside.addWidget(self.place)
        layout.addWidget(card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.write = button_role(bind_text(QPushButton(), "预览并写入…"), "primary")
        self.write.setObjectName("mcpWriteClient")
        self.test = button_role(bind_text(QPushButton(), "测试连接"), "secondary")
        self.test.setObjectName("mcpTestClient")
        bind_text(self.test, "按配置里的命令真的启动一次兔白的 MCP 服务并握手；不读工程，不联网", property="toolTip")
        self.copy = button_role(bind_text(QPushButton(), "复制配置"), "secondary")
        self.copy.setObjectName("mcpCopyConfig")
        self.remove = button_role(bind_text(QPushButton(), "移除…"), "ghost")
        self.remove.setObjectName("mcpRemoveClient")
        for button in (self.write, self.test, self.copy, self.remove):
            button.setAutoDefault(False)
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.steps = QLabel()
        self.steps.setObjectName("settingsDescription")
        self.steps.setWordWrap(True)
        self.steps.setTextFormat(Qt.TextFormat.PlainText)
        self.steps.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.steps)
        self.client.currentIndexChanged.connect(self._client_changed)
        self.write.clicked.connect(self._write)
        self.remove.clicked.connect(self._remove)
        self.copy.clicked.connect(self._copy)
        self.test.clicked.connect(self._test)
        self._poll = QTimer(self)
        self._poll.setInterval(100)
        self._poll.timeout.connect(self._probe_step)
        self.destroyed.connect(self._stop_probe_of(self._ignored))

    # ------------------------------------------------------------- what is so
    def say(self, message: str) -> None:
        self._message = message
        self.refresh()

    def forget_message(self) -> None:
        self._message = ""

    def _kind(self):
        return mcp_clients.adapter(self.client.currentData())

    def _client_changed(self, *_):
        self._cancel_probe()
        self._message = ""
        self.refresh()

    def _claude_started(self, fresh=False):
        """Claude Desktop rewrites its config from memory while it runs (2026-10-17);
        asked at most every 3 s."""
        now = time.monotonic()
        if fresh or now - self._claude["at"] > 3:
            self._claude.update(at=now, started=mcp_clients.claude_desktop_started_at())
        return self._claude["started"]

    def refresh(self) -> None:
        kind, current = self._kind(), self._bridge()
        listening = current is not None and current.listening()
        command, args = mcp_common.server_command()
        place = mcp_clients.location_for(kind.id)
        desktop = kind.id == mcp_clients.DESKTOP
        state = mcp_clients.entry_state(place, command, args, kind.id) if kind.writable else "manual"
        stats = self._own_starts_left_out(current.stats) if current is not None else {}
        lines = mcp_clients.connection_lines(stats, listening, state, client=kind.id,
                                             written=mcp_clients.written_at(kind.id, place),
                                             started=self._claude_started() if desktop else None)
        if not listening:
            lines.insert(0, tr("授权：未开启") if not self._enabled() else tr("授权：保存设置后开始监听"))
        else:
            lines.insert(0, tr("授权：已开启（{permissions}），对所有客户端一样", permissions=self._permissions()))
            if current.stats.get("refused"):
                lines.append(tr("拒绝的请求：{refused} 次", refused=current.stats.get("refused", 0)))
        if self._message:
            lines.append(self._message)
        self.status.setText("\n".join(lines))
        self.place.setText(tr("配置文件：{path}", path=str(place.path)) if place is not None else "")
        self.place.setVisible(place is not None)
        self.write.setVisible(kind.writable)
        self.remove.setVisible(kind.writable)
        self.write.setEnabled(kind.writable and state not in ("missing_client", "invalid"))
        self.remove.setEnabled(state in ("written", "outdated", "off"))
        bind_text(self.copy, "复制命令" if kind.command is not None else "复制配置")
        bind_text(self.test, "取消测试" if self._probe is not None else "测试连接")
        self.steps.setText(self._steps(kind, state))

    def _steps(self, kind, state) -> str:
        docs = tr("官方说明：{url}", url=kind.docs)
        if not kind.writable:
            return tr(kind.manual) + "\n" + docs
        if state == "missing_client" and kind.id == mcp_clients.DESKTOP:
            return tr("先安装 Claude Desktop：{url}", url=mcp_clients.CLAUDE_DOWNLOAD_URL)
        lines = []
        if kind.id == mcp_clients.DESKTOP:
            lines.append(tr("先完全退出 Claude（任务栏托盘图标 → 退出，只关窗口不算），再写入。"))
        lines.append(tr("写入后：{text}", text=tr(kind.after)))
        lines.append(tr("自己动手：{text}", text=tr(kind.manual)))
        lines.append(docs)
        return "\n".join(lines)

    # ----------------------------------------------------------- write, remove
    def _write(self) -> None:
        kind, place = self._kind(), mcp_clients.location_for(self._kind().id)
        name = tr(kind.name)
        if place is None or not place.installed:
            return self.say(tr("没有找到 {name}，未写入。", name=name))
        if kind.id == mcp_clients.DESKTOP and self._claude_started(fresh=True):
            QMessageBox.warning(
                self, tr("写入 Claude Desktop 配置"),
                tr("Claude 正在运行，现在写入会被它覆盖：Claude 只在打开时读这个文件，运行中改自己的设置时会把旧设置整份写回去。\n\n"
                   "请先完全退出 Claude（任务栏托盘图标 → 退出，只关窗口不算），再回来点“写入”。"))
            return self.say(tr("Claude 正在运行，没有写入。完全退出 Claude 后再点“写入”。"))
        try:
            change = mcp_clients.plan_write(place, *mcp_common.server_command(), kind.id)
            if change.nothing:
                return self.say(tr("已经是最新的，不用再写。"))
            if not confirm_change(self, change, name):
                return
            if kind.id == mcp_clients.DESKTOP and self._claude_started(fresh=True):      # opened during the preview
                return self.say(tr("Claude 正在运行，没有写入。完全退出 Claude 后再点“写入”。"))
            backup = mcp_clients.apply_change(change)
        except (ConfigError, OSError) as exc:
            return self.say(tr("没有写入：{reason}\n可以点“复制配置”自己贴。", reason=str(exc)))
        text = tr("已写入。备份：{backup}", backup=str(backup)) if backup else tr("已写入（新建了配置文件）。")
        if not self._enabled():
            text += tr("\n别忘了开启上面的“本机 MCP 访问”并保存，否则客户端的调用会被拒绝。")
        self.say(text)

    def _remove(self) -> None:
        kind, place = self._kind(), mcp_clients.location_for(self._kind().id)
        name = tr(kind.name)
        if place is None:
            return
        if kind.id == mcp_clients.DESKTOP and self._claude_started(fresh=True):
            return self.say(tr("Claude 正在运行，没有移除：它会把旧设置写回去。完全退出 Claude 后再移除。"))
        try:
            change = mcp_clients.plan_removal(place, kind.id)
            if change is None:
                return self.say(tr("配置里本来就没有 2byteasr。"))
            if not confirm_change(self, change, name):
                return
            if kind.id == mcp_clients.DESKTOP and self._claude_started(fresh=True):
                return self.say(tr("Claude 正在运行，没有移除：它会把旧设置写回去。完全退出 Claude 后再移除。"))
            backup = mcp_clients.apply_change(change)
        except (ConfigError, OSError) as exc:
            return self.say(tr("没有修改：{reason}", reason=str(exc)))
        self.say(tr("已从 {name} 配置移除 2byteasr，它以后不会再启动兔白。备份：{backup}\n"
                    "已经开着的会话重开后才断开；要马上断开所有客户端，用下面的“撤销授权”。", name=name, backup=str(backup)))

    def _copy(self) -> None:
        kind = self._kind()
        QApplication.clipboard().setText(mcp_clients.copy_text(kind.id, *mcp_common.server_command()))
        self.say(tr("已复制命令，在终端运行一次。") if kind.command is not None
                 else tr("已复制配置（还没有写入任何客户端）。"))

    # -------------------------------------------------------------- the test
    def _test(self) -> None:
        if self._probe is not None:
            self._probe["stop"].set()
            return
        kind, place = self._kind(), mcp_clients.location_for(self._kind().id)
        command, args = mcp_common.server_command()
        entry = mcp_common.server_entry(command, args)
        try:
            held = mcp_clients.configured_entry(place, kind.id) if kind.writable else None
        except ConfigError as exc:
            return self.say(tr("没有测试：{reason}", reason=str(exc)))
        written = held is not None and bool(held.get("command"))
        if written:
            theirs = str(held["command"]), [str(a) for a in held.get("args") or []]
            if theirs != (command, args):
                answer = QMessageBox.question(
                    self, tr("测试连接"),
                    tr("{name} 的配置指向另一个程序。测试会启动它：\n\n{command}", name=tr(kind.name),
                       command=" ".join([theirs[0], *theirs[1]])))
                if answer != QMessageBox.StandardButton.Yes:
                    return
            entry = dict(command=theirs[0], args=theirs[1],
                         env={str(k): str(v) for k, v in (held.get("env") or {}).items()})
        bridge = self._bridge()
        before = self._own_starts_left_out(bridge.stats) if bridge is not None else {}
        run = dict(stop=threading.Event(), result=None, written=written, began=time.time(),
                   client_started_at=float(before.get("client_started_at") or 0))

        def work():
            from ..local_mcp.mcp_probe import probe
            run["result"] = probe(entry["command"], entry["args"], entry.get("env"), cancelled=run["stop"].is_set)
        self._probe = run
        self._ignored.append(run)
        threading.Thread(target=work, name="mcp-connection-test", daemon=True).start()
        self._poll.start()
        self.say(tr("正在按配置里的命令启动兔白的 MCP 服务…") if written else tr("正在启动兔白的 MCP 服务…"))

    def _probe_step(self) -> None:
        run = self._probe
        if run is None or run["result"] is None:
            return
        self._poll.stop()
        self._probe = None
        run["ended"] = time.time()
        found = run["result"]
        if found.ok:
            text = tr("测试通过：{seconds} 秒启动并握手（协议 {protocol}，{tools} 个工具）。",
                      seconds=f"{found.seconds:.1f}", protocol=found.protocol, tools=found.tools)
            if not run["written"]:
                text += tr("\n测的是将要写入的命令，配置里还没有它。")
        else:
            text = {"cancelled": tr("已取消测试。"), "timeout": tr("测试没通过：{seconds} 秒内没有回应。", seconds=int(found.seconds)),
                    "not_found": tr("测试没通过：启动不了配置里的程序（{detail}）。", detail=found.detail),
                    "exited": tr("测试没通过：程序启动后就退出了（{detail}）。", detail=found.detail or "—"),
                    }.get(found.reason) or tr("测试没通过：回应不符合 MCP 协议（{detail}）。", detail=found.detail)
        self.say(text)

    def _cancel_probe(self) -> None:
        if self._probe is not None:
            self._probe["stop"].set()
            self._probe["ended"] = time.time() + 5
            self._probe = None
            self._poll.stop()

    @staticmethod
    def _stop_probe_of(runs):
        return lambda *_: [run["stop"].set() for run in runs]

    def _own_starts_left_out(self, stats: dict) -> dict:
        """Our own test also starts the server; that is not a client that started it. The start
        it wrote over (a client's, or none) is what the page goes on showing."""
        at = float(stats.get("client_started_at") or 0)
        ours = next((run for run in self._ignored if run["began"] <= at <= run.get("ended", time.time())), None)
        return stats if ours is None else {**stats, "client_started_at": ours["client_started_at"]}


__all__ = ["ChangePreview", "McpClientPanel", "confirm_change"]
