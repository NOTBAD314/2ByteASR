"""Storage readback and lease-safe clearance on the settings page."""
from threading import Thread
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget,QHBoxLayout,QLabel,QPushButton,QVBoxLayout
from ..i18n import tr


class CacheUsage(QWidget):
    result=Signal(object)
    def __init__(self,parent=None):
        super().__init__(parent)
        self.busy=False
        from .settings_widgets import PillSwitch
        from ..playback.render_cache_settings import automatic
        column=QVBoxLayout(self);column.setContentsMargins(0,0,0,0);column.setSpacing(12)
        line=QHBoxLayout();line.setSpacing(16);words=QVBoxLayout();words.setSpacing(2)
        title=QLabel(tr('暂停时自动预渲染'));title.setObjectName('settingsRowTitle')
        note=QLabel(tr('暂停约一秒后，在后台先渲染播放头附近实时跟不上的段落，渲染期间编辑可能偶尔卡顿。关掉后仍可用「渲染工作区」（Ctrl+Alt+F12）手动渲染。'))
        note.setObjectName('settingsDescription');note.setWordWrap(True)
        words.addWidget(title);words.addWidget(note)
        self.auto=PillSwitch(automatic());self.auto.setAccessibleName(title.text())
        line.addLayout(words,1);line.addWidget(self.auto,0,Qt.AlignmentFlag.AlignVCenter);column.addLayout(line)
        row=QHBoxLayout();row.setContentsMargins(0,0,0,0);column.addLayout(row)
        self.label=QLabel();self.button=QPushButton(tr('清空未使用的预渲染'))
        row.addWidget(self.label,1);row.addWidget(self.button)
        self.result.connect(self._show,Qt.QueuedConnection)
        self.button.clicked.connect(lambda:self.refresh(True))

    def showEvent(self,event):
        super().showEvent(event)
        self.refresh(False)

    def refresh(self,clear):
        if self.busy:return
        self.busy=True;self.button.setEnabled(False)
        def run():
            from ..projects.studio_project import studio_data_root
            from ..storage.render_cache_space import clear_unused,usage
            try:
                root=studio_data_root()/'render-cache'
                result=clear_unused(root) if clear else None
                status=(usage(root),result.held if result else 0,'')
            except Exception as error:status=(0,0,str(error))
            try:self.result.emit(status)
            except RuntimeError:pass
        Thread(target=run,daemon=True,name='render-cache-usage').start()

    def _show(self,status):
        self.busy=False;self.button.setEnabled(True)
        size,held,error=status
        self.label.setText(error or tr('预渲染已用 {size} GB',size=f'{size/1e9:.2f}')
                           + (' · '+tr('保留正在使用的缓存') if held else ''))
