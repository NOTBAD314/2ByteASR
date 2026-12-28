"""Controls for a new precision design. No project or provider credentials are changed."""
import threading
from PySide6.QtCore import Signal, Slot, Qt
from PySide6.QtWidgets import QWidget, QHBoxLayout, QComboBox, QPushButton, QLabel
from ..i18n import tr


class ArtControls(QWidget):
    completed = Signal(bool, str)

    def __init__(self, parent):
        super().__init__(parent)
        from ..caption_design.title_fonts import wenkai_installed
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        line.addWidget(QLabel(tr('环境粒子'), self))
        self.strength = QComboBox(self)
        self.strength.setAccessibleName(tr('环境粒子'))
        self.strength.setObjectName('aiAtmosphereStrength')
        for name, value in [('关闭',0), ('轻柔',48), ('标准',96), ('浓郁',156)]:
            self.strength.addItem(tr(name), value)
        self.strength.setCurrentIndex(2)
        line.addWidget(self.strength, 1)
        self.font_button = QPushButton(self)
        self.font_button.setObjectName('aiWenkaiInstall')
        self.font_button.setToolTip(tr('按需从字体作者的 GitHub 发行页下载，约 25 MB。保存在本地缓存，可用于之后的精绘。'))
        self.stop = None
        self.font_button.clicked.connect(self.toggle)
        self.completed.connect(self.finish, Qt.ConnectionType.QueuedConnection)
        line.addWidget(self.font_button)
        self.font_button.setText(tr('检查文楷…'))
        self.font_button.setEnabled(False)
        def check():
            try:
                self.completed.emit(wenkai_installed(), '')
            except RuntimeError:
                pass
        threading.Thread(target=check, name='CheckOptionalFont', daemon=True).start()

    @Slot(bool,str)
    def finish(self, installed, error):
        self.stop = None
        self.font_button.setEnabled(not installed)
        self.font_button.setText(tr('文楷已就绪' if installed else '重试下载文楷' if error else '下载霞鹜文楷'))
        if error:
            self.font_button.setToolTip(error)

    def toggle(self):
        if self.stop is not None:
            self.stop.set()
            self.font_button.setDisabled(True)
            self.font_button.setText(tr('正在取消'))
            return
        from ..caption_design.title_fonts import install_wenkai
        event = self.stop = threading.Event()
        self.destroyed.connect(lambda *_: event.set())  # not the bound method: the thread lets go last
        self.font_button.setText(tr('取消下载'))
        def work():
            try:
                install_wenkai(cancel_check=event.is_set)
                result = (True, '')
            except Exception as exc:
                result = (False, '' if event.is_set() else str(exc)[:180])
            try:
                self.completed.emit(*result)
            except RuntimeError:
                pass  # the panel closed
        threading.Thread(target=work, name='OptionalFont', daemon=True).start()


def install(page, layout):
    controls = ArtControls(page)
    page.ai_atmosphere = controls.strength
    layout.addWidget(controls)
    def update():
        controls.setVisible(page.ai_design_detail.currentData() == 'precision')
    page.ai_design_detail.currentIndexChanged.connect(update)
    update()
