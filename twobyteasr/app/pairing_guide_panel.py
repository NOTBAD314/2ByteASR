"""Loaded only inside the pairing book."""
from pathlib import Path
import json
import os

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ..i18n import tr
from ..recognition.recognition_choices import unavailable_on_host, run_disclosure
from .pairing_guide import WORKFLOWS, commit, comparison, persist, preview
from .pairing_probe import MODELS
from .pairing_sets import ROLES, CONFIG_KEYS, NAMES


def probe_command(root, keys):
    from ..system.processes import external_python_environment, main_python_executable

    interpreter = main_python_executable()
    script = Path(__file__).with_name("pairing_probe.py")
    if not interpreter or not Path(interpreter).is_file() or not script.is_file():
        raise FileNotFoundError("probe runtime")
    # QProcess already supplies pipes. Avoid attaching a Windows console (and its conhost).
    if os.name == "nt" and Path(interpreter).name.lower() == "python.exe":
        quiet = Path(interpreter).with_name("pythonw.exe")
        if not quiet.is_file():
            raise FileNotFoundError("windowless runtime")
        interpreter = str(quiet)
    env = external_python_environment()
    flags = ["-I", "-B"]
    if env.get("TWOBYTE_UNIFIED_HOME"):
        # Isolated Studio children must load the same trusted site hook as their parent.
        if not any((Path(p) / "sitecustomize.py").is_file() for p in env.get("PYTHONPATH", "").split(os.pathsep) if p):
            raise RuntimeError("missing isolation guard")
        flags = ["-s", "-B"]
    return [interpreter, *flags, str(script), "--panel", str(root), *keys], env


class GuidePanel(QScrollArea):
    def __init__(self, book):
        super().__init__(book)
        self.book = book
        self.desk = book.desk
        self.process = None
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        self.setWidget(content)
        from ..design.home_colours import home_colours
        from .ui_zoom import px
        home = home_colours()
        content.setObjectName("workflowSheet")
        content.setStyleSheet(f"""
            QWidget#workflowSheet {{ background: {home.card}; }}
            QLabel, QCheckBox, QPlainTextEdit, QPushButton {{ color: {home.ink}; font-size: {px(14)}px; }}
            QLabel, QCheckBox {{ background: transparent; }}
            QPushButton, QPlainTextEdit {{
                border: 1px solid {home.line}; border-radius: {px(9)}px;
                background: {home.raised}; padding: {px(7)}px {px(12)}px;
            }}
            QPushButton:checked, QPushButton#applyWorkflow:enabled {{
                background: {home.first[0]}; color: {home.first[1]}; font-weight: bold;
            }}
            QPushButton:focus, QPushButton:hover {{ border-color: {home.accent_text}; }}
            QPushButton:disabled {{ color: {home.ink_soft}; background: {home.card}; }}
            QLabel#trialTitle {{ color: {home.accent_text}; font-weight: bold; font-size: {px(16)}px; }}
        """)
        layout = QVBoxLayout(content)
        layout.setSpacing(10)
        choices = QHBoxLayout()
        layout.addLayout(choices)
        self.buttons = {}
        for key, (title, *_) in WORKFLOWS.items():
            button = QPushButton(tr(title))
            button.setCheckable(True)
            button.clicked.connect(lambda _, k=key: self.select(k))
            choices.addWidget(button)
            self.buttons[key] = button
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        actions = QHBoxLayout()
        self.apply = QPushButton(tr("应用预览"))
        self.apply.setObjectName("applyWorkflow")
        self.apply.clicked.connect(lambda: self.change(False))
        self.restore = QPushButton(tr("撤销上次应用"))
        self.restore.clicked.connect(lambda: self.change(True))
        actions.addWidget(self.apply)
        actions.addWidget(self.restore)
        actions.addStretch()
        layout.addLayout(actions)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        title = QLabel(tr("听同一段合成语音"))
        title.setObjectName("trialTitle")
        layout.addSpacing(6)
        layout.addWidget(title)
        hint = QLabel(tr("仅本机 CPU · 预计 API 费用 0 元 · 不读取你的素材，不下载模型，不改变搭配"))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        tests = QHBoxLayout()
        self.checks = {}
        for key, title in MODELS.items():
            check = QCheckBox(title)
            check.setChecked(True)
            tests.addWidget(check)
            self.checks[key] = check
        self.run = QPushButton(tr("开始试跑"))
        self.run.clicked.connect(self.start)
        tests.addWidget(self.run)
        layout.addLayout(tests)
        self.result = QPlainTextEdit()
        self.result.setAccessibleName(tr("模型试跑结果"))
        self.result.setReadOnly(True)
        self.result.setMinimumHeight(px(202))
        self.result.setPlaceholderText(tr("对照载入耗时、识别耗时、术语和文字分歧。单次试跑不代表其他素材。"))
        layout.addWidget(self.result, 1)
        self.select("fast")

    def select(self, key):
        for name, button in self.buttons.items():
            button.setChecked(name == key)
        search = getattr(self.desk.window, "term_search", None)
        self.plan = preview(self.desk.window.legacy.RUNTIME_SETTINGS, key,
                            term_search=bool(search and search.isChecked()))
        _, description, *models = WORKFLOWS[key]
        target = commit(self.desk.window.legacy.RUNTIME_SETTINGS, self.plan)
        info = run_disclosure(target)
        lines = list(self.plan.lines())
        lines.extend(info.get("notes", []))
        limits = [unavailable_on_host(role, value, self.desk.host()) for role, value in zip(ROLES, models)]
        self.detail.setText("\n".join([tr(description), tr("后续识别在本机完成，预计 API 费用 0 元。关闭 AI 校对和断句，不自动下载。"),
                                       *(lines or [tr("已是这组设置")]), *dict.fromkeys(filter(None, limits))]))
        self.apply.setEnabled(any(self.plan.lines()) and not any(limits) and not info["uploads"])
        history = getattr(self.desk, "_workflow_history", [])
        self.restore.setEnabled(bool(history))
        self.restore.setToolTip("\n".join(history[-1].lines(True)) if history else "")
        self.status.setText(tr("本次会话可撤销最近十次应用。鼠标停在撤销按钮上可查看还原内容。"))

    def change(self, reverse):
        history = getattr(self.desk, "_workflow_history", [])
        if reverse and not history:
            return
        plan = history[-1] if reverse else self.plan
        try:
            persist(self.desk, plan, reverse)
        except (OSError, RuntimeError, ValueError) as exc:
            self.select(self.plan.key)
            self.status.setText(str(exc) if isinstance(exc, ValueError) else tr("操作未完成，请核对设置和磁盘状态。"))
            return
        self.book.reload()
        self.select(self.plan.key)
        message = tr("已撤销") if reverse else tr("已应用，可撤销")
        missing = dict(self.desk.window._missing_saved_asr_backends)
        if missing:
            message += tr("。已保存，以下模型尚未就绪，请到模型工坊检查") + "　" + "、".join(
                dict.fromkeys(NAMES[role].get(missing[key], missing[key]) for role, key in CONFIG_KEYS.items() if key in missing))
        self.status.setText(message)

    def start(self):
        if self.process is not None:
            self.stop()
            return
        from ..runtime_paths import get_runtime_paths
        window = self.desk.window
        worker = getattr(window, "worker", None)
        if getattr(window, "_run_in_progress", False) or (worker is not None and worker.isRunning()):
            self.result.setPlainText(tr("请等当前识别完成后再试跑。"))
            return
        keys = [k for k, box in self.checks.items() if box.isChecked()]
        if not keys:
            self.result.setPlainText(tr("请至少选一个本机模型。"))
            return
        from PySide6.QtCore import QProcessEnvironment
        root = get_runtime_paths().model_root
        if root.drive.startswith(chr(92) * 2):
            self.result.setPlainText(tr("试跑只用本机文件，请先选择本机模型目录。"))
            return
        try:
            command, env = probe_command(root, keys)
        except (OSError, RuntimeError):
            self.result.setPlainText(tr("试跑程序或运行环境未就绪，请检查模型工坊。"))
            return
        child_env = QProcessEnvironment()
        for name, value in env.items():
            child_env.insert(name, value)
        self.expected = keys
        self.rows = []
        self.pending = b""
        self.cancelled = False
        p = self.process = QProcess(self)
        p.setStandardErrorFile(QProcess.nullDevice())
        p.readyReadStandardOutput.connect(lambda: self.read(p))
        p.finished.connect(lambda *_: self.finish(p))
        p.errorOccurred.connect(lambda error: self.finish(p) if error == QProcess.ProcessError.FailedToStart else None)
        timer = QTimer(p)
        timer.setSingleShot(True)
        timer.timeout.connect(self.stop)
        timer.start(120000)
        self.run.setText(tr("停止试跑"))
        for box in self.checks.values():
            box.setEnabled(False)
        self.result.setPlainText(tr("正在准备本机模型…"))
        if env.get("TWOBYTE_UNIFIED_HOME"):
            p.setWorkingDirectory(env["TWOBYTE_UNIFIED_HOME"])
        p.setProcessEnvironment(child_env)
        p.start(command[0], command[1:])

    def read(self, process):
        if process is not self.process:
            return
        data = bytes(process.readAllStandardOutput())
        if self.cancelled:
            return
        self.pending += data
        while b"\n" in self.pending:
            raw, self.pending = self.pending.split(b"\n", 1)
            if raw.startswith(b"START "):
                self.result.appendPlainText(tr("正在试跑") + " " + raw[6:].decode("ascii", "replace").strip())
            if raw.startswith(b"PAIRING_RESULT "):
                try:
                    row = json.loads(raw[15:])
                    if row["model"] != self.expected[len(self.rows)]:
                        continue
                    message = comparison([*self.rows, row])
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                self.rows.append(row)
                self.result.setPlainText(message)

    def finish(self, process):
        if process is not self.process:
            return
        self.read(process)
        self.process = None
        for timer in process.findChildren(QTimer):
            timer.stop()
        process.deleteLater()
        if self.cancelled:
            self.result.appendPlainText(tr("已停止或超过两分钟。"))
        elif process.exitCode() or len(self.rows) != len(self.expected):
            self.result.appendPlainText(tr("试跑未完成，请检查合成样本及本机环境。"))
        self.run.setText(tr("开始试跑"))
        for box in self.checks.values():
            box.setEnabled(True)

    def stop(self):
        if self.process is not None and not self.cancelled:
            self.cancelled = True
            self.pending = b""  # Keep completed rows, discard any partial reply.
            process = self.process
            process.closeWriteChannel()
            # A child still starting can take a short time to install its pipe watcher.
            QTimer.singleShot(3000, process, process.kill)

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)
