"""人工标注在听校里的样子：标注集上方一条进度、导出和载入，试用时每标一处就自动存。

``ListenLabels`` 挂在 ``ListenCheck`` 上。普通工程只在听校的「选项」菜单里多两项；标注集工程
另外显示「已标注 n / 86」和两个按钮；试用（``app.listen_trial``）里每次决定以后把标注文件和工程各存
一次，界面上写着存在哪里。文件长什么样、怎么对上每一处，见 ``subtitle_rules.listen_labels``。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Qt, QUrl
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QVBoxLayout

from ..i18n import bind_text, tr
from ..subtitle_rules import listen_label_set as label_set
from ..subtitle_rules import listen_labels as labels

FILE_FILTER = '人工标注 (*.json)'


def _program_version():
    try:
        from ..app.updater import current_version
        return current_version()
    except Exception:
        return ''


class LabelBar(QFrame):
    """How many are done, the two buttons and, in the trial, where the answers are kept."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from ..design.elided_label import ElidedLabel
        from .listen_check_widgets import chip
        self.setObjectName('listenLabelBar')
        box = QVBoxLayout(self)
        box.setContentsMargins(4, 2, 4, 2)
        box.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.progress = QLabel()
        self.progress.setObjectName('listenLabelProgress')
        row.addWidget(self.progress)
        row.addStretch(1)
        self.export_button, self.load_button = chip('导出…'), chip('载入…')
        bind_text(self.export_button, '把已有的标注存成一个文件', property='toolTip')
        bind_text(self.load_button, '把以前导出的标注放回来', property='toolTip')
        for button in (self.export_button, self.load_button):
            button.setCheckable(False)
            row.addWidget(button)
        box.addLayout(row)
        self.place = QFrame()
        line = QHBoxLayout(self.place)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        self.path = ElidedLabel('', mode=Qt.TextElideMode.ElideMiddle, minimum=60)
        self.path.setObjectName('listenFooter')
        line.addWidget(self.path, 1)
        self.folder_button = chip('打开文件夹')
        self.folder_button.setCheckable(False)
        line.addWidget(self.folder_button)
        self.place.hide()
        box.addWidget(self.place)


class ListenLabels(QObject):
    def __init__(self, listen):
        super().__init__(listen)
        self.listen, self.page = listen, listen.page
        self.bar = None
        self._stack = None
        self._written = None                               # what the automatic file holds, as rows
        self._checked_old = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.save_now)

    # ------------------------------------------------------------ the screen
    def install(self):
        self.bar = LabelBar(self.listen.panel)
        self.listen.panel.layout().insertWidget(2, self.bar)      # under the title and the filter chips
        self.bar.export_button.clicked.connect(lambda: self.export())
        self.bar.load_button.clicked.connect(lambda: self.load())
        self.bar.folder_button.clicked.connect(self.open_folder)
        self.bar.hide()

    def add_to_menu(self, menu):
        menu.addSeparator()
        menu.addAction(str(tr('导出人工标注…'))).triggered.connect(lambda: self.export())
        menu.addAction(str(tr('载入人工标注…'))).triggered.connect(lambda: self.load())

    def _automatic(self):
        """The file every answer goes to by itself: only in the trial, only for its label set."""
        from ..app import listen_trial
        return listen_trial.labels_path() if label_set.info(self.page.project) is not None else None

    def refresh(self):
        """The list was built again (the mode was entered, another project, a new filter)."""
        stack = self.page.undo_stack
        if stack is not self._stack:
            if self._stack is not None:
                try:
                    self._stack.indexChanged.disconnect(self._history_moved)
                except (RuntimeError, TypeError):
                    pass
            stack.indexChanged.connect(self._history_moved)
            self._stack = stack
        if self.bar is None:
            return
        found = label_set.info(self.page.project)
        self.bar.setVisible(found is not None)
        target = self._automatic()
        self.bar.place.setVisible(target is not None)
        if target is not None:
            self.bar.path.setText(str(tr('每标一处自动存到：{path}', path=str(target))))
        self.show_progress()

    def show_progress(self):
        found = label_set.info(self.page.project)
        if self.bar is None or found is None:
            return
        counts = self.listen.items.counts()
        done = counts.get('done', 0)+counts.get('skipped', 0)
        text = str(tr('已标注 {done} / {total}', done=done, total=len(self.listen.items.items)))
        if found.get('practice'):
            text += ' · ' + str(tr('练习'))
        self.bar.progress.setText(text)

    def _history_moved(self, _index):
        if label_set.info(self.page.project) is None:
            return
        self._timer.start()

    # ------------------------------------------------------------ the automatic file
    def _payload(self):
        project = self.page.project
        items = label_set.build(project) if label_set.info(project) is not None else self.listen.items
        if items is self.listen.items:
            items.refresh(project)
        return labels.payload(project, items, program_version=_program_version())

    def _keep_older(self, target, data):
        """The file on disk has answers this project does not: it is copied aside before it is replaced."""
        if self._checked_old or not target.exists():
            self._checked_old = True
            return
        self._checked_old = True
        try:
            old = labels.read(target)
            here = {(row['case_id'], row['decision'], row.get('corrected_text')) for row in data['labels']}
            if all((row.get('case_id'), row['decision'], row.get('corrected_text')) in here for row in old['labels']):
                return
        except labels.LabelFileError:
            pass
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        target.with_name(f'{target.stem}-older-{stamp}{target.suffix}').write_bytes(target.read_bytes())

    def save_now(self):
        """Labels and project, after an answer (a moment later, so quick keys are not held up)."""
        self._timer.stop()
        page = self.page
        if page.project is None:
            return False
        self.show_progress()
        target = self._automatic()
        if target is None:
            return False
        try:
            data = self._payload()
            rows = (page.project.project_id, data['labels'])
            if rows != self._written and (data['labels'] or target.exists()):
                self._keep_older(target, data)
                labels.write(target, data)
                self._written = rows
        except OSError as exc:
            self.listen.strip.say(str(tr('标注文件没有存上：{reason}。回答还在工程里，请用「导出…」另存一份。',
                                         reason=str(exc.strerror or exc))), 'warn')
            return False
        if not page.undo_stack.isClean():
            page.save()
        return True

    # ------------------------------------------------------------ export
    def export(self):
        page = self.page
        if page.project is None:
            return None
        data = self._payload()
        covered = data['coverage']
        if not covered['decided']:
            self.listen.strip.say(str(tr('还没有标注可以导出，先听一处再决定')), 'warn')
            return None
        said = [str(tr('会导出 {done} 处你的回答；还有 {left} 处没有标注，也会列在里面。', done=covered['decided'],
                       left=covered['undecided'])),
                str(tr('文件里有：每一处的句子、你改过的文字、时间、回答、当时听没听过原声，还有录音文件的指纹。')),
                str(tr('文件里没有：声音、文件路径、说话人的名字。'))]
        others = sum(int(row['count']) for row in data['left_out'])
        if others:
            said.append(str(tr('有 {count} 处不是人做的决定，不放进去。', count=others)))
        if self._ask('导出人工标注', '\n'.join(said)) is not True:
            return None
        folder = Path(page.project_path).parent if page.project_path else Path.home()
        name = f"listen-labels-{datetime.now().strftime('%Y%m%d-%H%M')}.json"
        path = QFileDialog.getSaveFileName(page, str(tr('导出人工标注')), str(folder / name), str(tr(FILE_FILTER)))[0]
        if not path:
            return None
        target = Path(path) if Path(path).suffix else Path(path).with_suffix('.json')
        try:
            labels.write(target, data)
        except OSError as exc:
            self._tell('导出人工标注', str(tr('没有写成：{reason}', reason=str(exc.strerror or exc))), warn=True)
            return None
        self.listen.strip.say(str(tr('已导出 {done} 处标注：{name}', done=covered['decided'], name=target.name)), 'ok')
        self._focus()
        return target

    # ------------------------------------------------------------ reload
    def load(self):
        page = self.page
        if page.project is None or not self.listen.active:
            return None
        automatic = self._automatic()
        folder = automatic.parent if automatic is not None else Path(page.project_path).parent if page.project_path else Path.home()
        path = QFileDialog.getOpenFileName(page, str(tr('载入人工标注')), str(folder), str(tr(FILE_FILTER)))[0]
        if not path:
            return None
        listen = self.listen
        listen.close_editor()
        listen.player.stop()
        try:
            report = labels.load(page, labels.read(path), listen.items)
        except labels.LabelFileError as exc:
            self._tell('载入人工标注', str(tr(str(exc))), warn=True)
            return None
        listen.set_filter(listen.panel.model.filter_key)
        listen._external.start()
        self._tell('载入人工标注', report_text(report), warn=bool(report['unmatched'] or report['refused'] or report['text_differs']))
        self._focus()
        return report

    # ------------------------------------------------------------ small things
    def open_folder(self):
        target = self._automatic()
        if target is None:
            return
        from PySide6.QtGui import QDesktopServices
        target.parent.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))
        self._focus()

    def _focus(self):
        if self.listen.active:
            self.listen.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _ask(self, heading, text):
        from ..design.studio_theme import studio_message_box
        buttons = QMessageBox.StandardButton
        return studio_message_box(self.page, QMessageBox.Icon.Information, heading, text, buttons.Ok | buttons.Cancel,
                                  buttons.Ok) == buttons.Ok

    def _tell(self, heading, text, *, warn=False):
        from ..design.studio_theme import studio_message_box
        studio_message_box(self.page, QMessageBox.Icon.Warning if warn else QMessageBox.Icon.Information, heading, text)


def report_text(report):
    """What a reload did, one line per kind; every spot that was not loaded is named."""
    def named(rows):
        names = [str(row.get('case_id') or f"「{row.get('word')}」 {float((row.get('source_range') or [0])[0]):.2f} s") for row in rows]
        return '、'.join(names[:12])+(' …' if len(names) > 12 else '')
    said = [str(tr('载入了 {count} 处标注，按一次撤销可以整批退回。', count=len(report['applied']))) if report['applied']
            else str(tr('没有新的标注要载入。'))]
    if report['unchanged']:
        said.append(str(tr('这里已经有同样回答的 {count} 处，没有动。', count=report['unchanged'])))
    for key, template in (('kept', '这里已经有不同的回答，保留这里的（{count} 处）：{names}'),
                          ('unmatched', '在这个工程里对不上，没有载入（{count} 处）：{names}'),
                          ('refused', '这一句的文字和标注时不同，没有载入（{count} 处）：{names}'),
                          ('skipped', '不是人做的回答，没有载入（{count} 处）：{names}'),
                          ('text_differs', '回答载入了，但这一句的文字和标注完时不完全一样，请看一眼（{count} 处）：{names}')):
        if report[key]:
            said.append(str(tr(template, count=len(report[key]), names=named(report[key]))))
    if report['applied']:
        said.append(str(tr('载入的标注不会再拿去学习。')))
    return '\n'.join(said)


__all__ = ['LabelBar', 'ListenLabels', 'report_text']
