"""精绘视觉审稿: who looks at a finished caption design, on 设置 → 高级设置.

A separate visual reviewer, selected without changing either text endpoint.
2026-12-23 (user, 2.webp): the group stood at the foot of the everyday AI
service dialog, for people who only wanted to paste a key. It moved here
whole; the three stored fields are the same, so nothing is migrated. The state
line reads what this computer knows and never sends a request; the one paid
request is behind its own button and a question.
"""
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
                               QWidget)

from ..design.presentation import button_role, field_width
from ..design.studio_theme import StudioComboBox
from ..i18n import bind_text, tr
from ..providers.llm_config import AI_SERVICE_SPECS, get_active_service, get_provider_profiles, service_model_catalog

FIELDS = ('ai_design_vision_mode', 'ai_design_vision_service', 'ai_design_vision_model')


def status(settings):
    """Local capability lookup only. Never schedule a probe to refresh the form."""
    try:
        from ..caption_design.vision_review import vision_status
        return vision_status(settings)
    except (ImportError, OSError, RuntimeError, ValueError):
        return dict(enabled=False, available=False, message=tr('暂时无法读取视觉服务配置，请检查 AI 设置。'))


def service_label(service):
    return str(AI_SERVICE_SPECS.get(service, {}).get('label') or service)


def destination(info):
    return ' · '.join(str(v) for v in (service_label(str(info.get('service') or '')), info.get('model')) if v)


def _signs_in_elsewhere(service):
    """A command-line service uses its own account: there is no key to enter for it here."""
    return str(AI_SERVICE_SPECS.get(service, {}).get('transport') or '').endswith('_cli')


def capability_line(info):
    """What is known here about this service and model, in one line."""
    target, service = destination(info), str(info.get('service') or '')
    if info.get('available'):
        if info.get('needs_probe'):
            return tr('{target}：还没确认能不能看图，可以发一张测试图试试', target=target)
        return tr('{target}：能看图', target=target)
    if info.get('credentials') is False and service and not _signs_in_elsewhere(service):
        return tr('{target}：还没有 Key，先到“AI 文字服务设置”里填好', target=target)
    if info.get('model') or _signs_in_elsewhere(service):
        return tr('{target}：没有看图能力的记录，审稿不会发送；换一个能看图的服务或模型', target=target)
    return str(info.get('message') or tr('请先配置支持图片的服务。'))


class VisionSettings(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from .settings_widgets import PillSwitch
        self.setObjectName('aiVisionSettings')
        self._settings = {}
        self._saved_mode = 'auto'
        self._sight = None
        self._sight_text = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        def row(title, control, note=''):
            words = QVBoxLayout()
            words.setSpacing(3)
            label = bind_text(QLabel(), title)
            label.setObjectName('settingsRowTitle')
            words.addWidget(label)
            hint = QLabel()
            if note:
                bind_text(hint, note)
            hint.setObjectName('settingsDescription')
            hint.setWordWrap(True)
            words.addWidget(hint)
            line = QHBoxLayout()
            line.setSpacing(16)
            line.addLayout(words, 1)
            line.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addLayout(line)
            bind_text(control, title, property='accessibleName')
            return hint

        self.enabled = PillSwitch(True)
        self.enabled.setObjectName('aiVisionMode')
        row('让 AI 看图检查精绘字幕', self.enabled,
            '做精绘字幕时用：每画好一版，就请能看图的模型检查，不合格再改一版。关闭后只做本机的结构和像素检查。')
        self.service = field_width(StudioComboBox(), 'preferred')
        self.service.setObjectName('aiVisionService')
        self.service_note = row('审稿服务', self.service)
        self.model = field_width(StudioComboBox(), 'preferred')
        self.model.setObjectName('aiVisionModel')
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.lineEdit().setMaxLength(160)
        self.model.lineEdit().setPlaceholderText(tr('沿用服务模型'))
        row('审稿模型', self.model, '可以选，也可以直接输入。留空就用这个服务自己的模型。')

        card = QFrame()
        card.setObjectName('settingsPathField')
        inside = QVBoxLayout(card)
        inside.setContentsMargins(16, 12, 16, 12)
        inside.setSpacing(5)
        self.state = QLabel()
        self.state.setObjectName('settingsRowTitle')
        self.note = QLabel()
        self.note.setObjectName('settingsDescription')
        for label in (self.state, self.note):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            inside.addWidget(label)
        layout.addWidget(card)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.check = button_role(bind_text(QPushButton(), '重新检查（不联网）'), 'secondary')
        self.check.setObjectName('aiVisionCheck')
        self.try_image = button_role(bind_text(QPushButton(), '发一张测试图…'), 'secondary')
        self.try_image.setObjectName('aiVisionTryImage')
        self.reset = button_role(bind_text(QPushButton(), '恢复默认'), 'ghost')
        self.reset.setObjectName('aiVisionReset')
        for button in (self.check, self.try_image, self.reset):
            button.setAutoDefault(False)
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.service.currentIndexChanged.connect(self._service_changed)
        self.enabled.toggled.connect(self._update)
        self.model.currentTextChanged.connect(self._update)
        self.check.clicked.connect(self._update)
        self.try_image.clicked.connect(self._try_image)
        self.reset.clicked.connect(self.restore_defaults)
        self._poll = QTimer(self)
        self._poll.setInterval(150)
        self._poll.timeout.connect(self._sight_step)

    def load(self, settings):
        self._settings = settings
        models = settings.get('models', {})
        service = models.get(FIELDS[1]) or 'auto'
        self._saved_mode = models.get(FIELDS[0], 'auto')
        active = get_active_service(settings)
        choices = set(get_provider_profiles(settings)) | {active, service}
        with QSignalBlocker(self.service), QSignalBlocker(self.enabled), QSignalBlocker(self):
            self.enabled.setChecked(self._saved_mode != 'off')
            self.service.clear()
            self.service.addItem(tr('跟随当前服务：{name}', name=service_label(active)), 'auto')
            for key, spec in AI_SERVICE_SPECS.items():
                if key in choices:
                    self.service.addItem(str(spec['label']), key)
            if self.service.findData(service) < 0:
                self.service.addItem(str(service), service)
            self.service.setCurrentIndex(self.service.findData(service))
            self._set_models(models.get(FIELDS[2]) or '')
            self._update()

    def restore_defaults(self):
        """The defaults of a new installation; saved with the page like any other change."""
        self.enabled.setChecked(True)
        self.service.setCurrentIndex(self.service.findData('auto'))
        self._set_models()
        self._update()

    def _set_models(self, selected=''):
        service = self.service.currentData()
        with QSignalBlocker(self.model):
            self.model.clear()
            if service and service != 'auto':
                self.model.addItems(list(service_model_catalog(self._settings, service)))
            self.model.setCurrentIndex(-1)
            self.model.setEditText(selected if service != 'auto' else '')

    def _service_changed(self):
        self._set_models()
        self._update()

    def values(self):
        service = self.service.currentData() or 'auto'
        # 'on' and 'auto' act alike (only 'off' is a veto); a stored 'on' stays as it was.
        mode = 'off' if not self.enabled.isChecked() else self._saved_mode if self._saved_mode == 'on' else 'auto'
        return dict(ai_design_vision_mode=mode, ai_design_vision_service=service,
                    ai_design_vision_model=self.model.currentText().strip() if service != 'auto' else '')

    def _draft(self):
        return dict(self._settings, models={**self._settings.get('models', {}), **self.values()})

    def _update(self, *_):
        enabled, service = self.enabled.isChecked(), self.service.currentData() or 'auto'
        self.service.setEnabled(enabled)
        self.model.setEnabled(enabled and service != 'auto')
        self._sight_text = ''
        self.service_note.setText(
            tr('和“AI 文字服务设置”用同一个服务、同一把 Key；那边换了，这里跟着换。要用别的服务，先在那边设置一次。') if service == 'auto'
            else tr('用 {service} 自己保存的 Key，不影响断句和校对。', service=service_label(service)))
        info = status(self._draft()) if enabled else {}
        self.try_image.setEnabled(bool(info.get('enabled')) and self._sight is None)
        if enabled:
            self.state.setText(capability_line(info))
            self.note.setText(tr('发送：设计说明和字幕样张图片，不发送视频和音频。\n'
                                 '费用：每次精绘最多看图 3 次，用了参考图再加 1 到 2 次，按所选服务的价格计费。'))
        else:
            self.state.setText(tr('已关闭：不会向审稿模型发送图片'))
            self.note.setText(tr('精绘仍做本机的结构和像素检查。'))
        self.changed.emit()

    # ------------------------------------------------- the one paid request
    def _try_image(self):
        if self._sight is not None:
            return
        info = status(self._draft())
        answer = QMessageBox.question(
            self, tr('发一张测试图'),
            tr('会向 {target} 发送一张只有五位数字的测试图，看它读得对不对。\n这是一次真实请求，按该服务的价格计费。\n\n现在发送吗？',
               target=destination(info)))
        if answer != QMessageBox.StandardButton.Yes:
            return
        run = self._sight = dict(result=None, target=destination(info))
        settings = self._draft()

        def work():
            try:
                from ..caption_design.vision_review import sight_test
                with tempfile.TemporaryDirectory(prefix='2byteasr-sight-') as folder:
                    run['result'] = (sight_test(settings, Path(folder)), '')
            except Exception as exc:  # noqa: BLE001 - shown on the page as it is
                run['result'] = (False, str(exc) or type(exc).__name__)
        threading.Thread(target=work, name='vision-sight-test', daemon=True).start()
        self.try_image.setEnabled(False)
        self.state.setText(tr('正在请 {target} 读测试图…', target=run['target']))
        self._poll.start()

    def _sight_step(self):
        run = self._sight
        if run is None or run['result'] is None:
            return
        self._poll.stop()
        self._sight = None
        self._update()
        seen, reason = run['result']
        self.state.setText(tr('{target}：读对了测试图，能看图', target=run['target']) if seen
                           else tr('{target}：没读对测试图{reason}', target=run['target'],
                                   reason=f'（{reason}）' if reason else ''))
