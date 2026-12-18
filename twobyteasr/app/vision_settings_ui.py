"""A separate visual reviewer, selected without changing either text endpoint."""
from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QSizePolicy, QWidget

from ..i18n import tr
from ..providers.llm_config import AI_SERVICE_SPECS, get_active_service, get_provider_profiles, service_model_catalog

FIELDS = ('ai_design_vision_mode', 'ai_design_vision_service', 'ai_design_vision_model')


def status(settings):
    """Local capability lookup only. Never schedule a probe to refresh the form."""
    try:
        from ..caption_design.vision_review import vision_status
        return vision_status(settings)
    except (ImportError, OSError, RuntimeError, ValueError):
        return dict(enabled=False, available=False, message=tr('暂时无法读取视觉服务配置，请检查 AI 设置。'))


def destination(info):
    service = str(info.get('service') or '')
    label = AI_SERVICE_SPECS.get(service, {}).get('label') or service
    return ' · '.join(str(v) for v in (label,info.get('model')) if v)


class VisionSettings(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('aiVisionSettings')
        self._settings = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 8, 0, 8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        self.mode = QComboBox()
        self.mode.addItem(tr('自动开启'), 'auto')
        self.mode.addItem(tr('开启'), 'on')
        self.mode.addItem(tr('关闭'), 'off')
        self.service = QComboBox()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.lineEdit().setMaxLength(160)
        self.model.lineEdit().setPlaceholderText(tr('沿用服务模型'))
        for n, (label, widget) in enumerate(((tr('精绘视觉审稿'),self.mode),
                                             (tr('审稿服务'),self.service),
                                             (tr('审稿模型（可输入）'),self.model))):
            widget.setObjectName(('aiVisionMode','aiVisionService','aiVisionModel')[n])
            widget.setAccessibleName(label)
            widget.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            grid.addWidget(QLabel(label),0,n)
            grid.addWidget(widget,1,n)
            grid.setColumnStretch(n,(3,4,5)[n])
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        self.note.setObjectName('aiDutyNote')
        grid.addWidget(self.note,2,0,1,3)
        self.service.currentIndexChanged.connect(self._service_changed)
        self.mode.currentIndexChanged.connect(self._update)
        self.model.currentTextChanged.connect(self._update)

    def load(self, settings):
        self._settings = settings
        models = settings.get('models', {})
        service = models.get(FIELDS[1]) or 'auto'
        choices = set(get_provider_profiles(settings)) | {get_active_service(settings),service}
        with QSignalBlocker(self.service), QSignalBlocker(self.mode), QSignalBlocker(self):
            self.mode.setCurrentIndex(max(0,self.mode.findData(models.get(FIELDS[0], 'auto'))))
            self.service.clear()
            self.service.addItem(tr('自动选择'), 'auto')
            for key, spec in AI_SERVICE_SPECS.items():
                if key in choices:
                    self.service.addItem(str(spec['label']), key)
            if self.service.findData(service) < 0:
                self.service.addItem(str(service), service)
            self.service.setCurrentIndex(self.service.findData(service))
            self._set_models(models.get(FIELDS[2]) or '')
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
        return dict(ai_design_vision_mode=self.mode.currentData() or 'auto',
                    ai_design_vision_service=service,
                    ai_design_vision_model=self.model.currentText().strip() if service != 'auto' else '')

    def _update(self):
        enabled = self.mode.currentData() != 'off'
        self.service.setEnabled(enabled)
        self.model.setEnabled(enabled and self.service.currentData() != 'auto')
        if enabled:
            draft = dict(self._settings, models={**self._settings.get('models',{}), **self.values()})
            info = status(draft)
            target = destination(info)
            note = tr('有可用模型时自动开启。') if self.mode.currentData() == 'auto' else ''
            note += (tr('审稿发给 {target}。',target=target) if info.get('enabled') and target else
                     str(info.get('message') or tr('请先配置支持图片的服务。')))
            note += tr('独立服务使用自己的凭据。仅发送设计资料和审稿图片，不发送视频。')
        else:
            note = tr('已关闭视觉审稿。精绘保留本地画面检查，不向审稿模型发送图片。')
        self.note.setText(note)
        self.changed.emit()
