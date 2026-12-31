"""One modal session for the project already owned by SubtitleStudioPage."""
import copy
from pathlib import Path
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog,
                               QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QProgressBar, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..media.media_availability import availability_identity, binding_generation
from ..projects.portable_inventory import Inventory, MODES
from ..projects.project_snapshot import document_snapshot
from ..projects.studio_project import detached_snapshot_payload
from . import media_dependencies as hub


def _size(value):
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if value < 1024 or unit == 'TiB':
            return f'{value:.1f} {unit}'
        value /= 1024


def _snapshot(page, project):
    """Pin the same revision as Studio export. Never pass the live project to the worker."""
    from ..projects.unified_document import attached
    if attached(project) is None:
        clone = document_snapshot(project)
        return lambda: detached_snapshot_payload(clone)
    from ..projects.unified_background import capture_background
    runtime = getattr(project, '_studio_state_runtime', None)
    pinned = capture_background(page, project, getattr(runtime, 'revision', 0))
    modified = project.updated_at

    def read():
        payload = pinned.resolve().to_payload()
        payload['updated_at'] = modified
        return payload
    return read


def _summary(data, path, records, families, mode, fonts, cancel):
    indexed = hub.inventory(data, path, records, families, extra_fields=False)
    links = {row.asset_id: row for row in indexed if row.asset_id}
    plan = Inventory(data, path, mode, fonts=fonts, families=families, cancel=cancel)
    rows = []
    active = set()
    confirmed = set()
    seen = set()
    for item in plan.items:
        uid = item.owner if item.owner in links else ''
        if item.selected and uid:
            active.add(uid)
            if item.status == 'ready':
                confirmed.add(uid)
        if item.path and not uid and item.path in seen and item.kind in ('素材', '嵌套画面'):
            continue
        if item.path:
            seen.add(item.path)
        label = {'unused': '未使用', 'required': '必要', 'cache': '可重建'}[item.category]
        status = {'ready': '在线', 'inline': '工程内', 'missing': '缺失', 'license': '未授权',
                  'manual': '需确认', 'installed': '本机已安装'}[item.status]
        detail = item.detail
        if uid:
            status = links[uid].status
            detail = links[uid].detail + (' · '+detail if detail else '')
        if not item.selected and item.category != 'required':
            label += ' · 不收集'
        if item.size:
            detail = _size(item.size)+(' · '+detail if detail else '')
        rows.append((item.kind, label+' / '+status, str(item.path or item.source), detail, uid, status))
    compared = {str(p) for p in seen}
    groups = {}
    for entry in indexed:
        if entry.kind in ('代理', '缓存') and entry.path not in compared:
            groups.setdefault((entry.kind, entry.status, entry.detail), []).append(entry.path)
    for (kind, status, detail), names in groups.items():
        rows.append((kind, '本机索引 / '+status, names[0] if len(names) == 1 else f'{len(names)} 项本机缓存',
                     detail, '', status))
    total = sum(v[3] for v in plan.sources.values())
    return rows, active, confirmed, len(plan.issues), total, plan.notices


class DependencyDialog(QDialog):
    completed = Signal(object, object)
    progressed = Signal(object, object)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.project = page.project
        self.path = Path(page.project_path or '未命名.2byteproj')
        self.setWindowTitle('工程依赖与归档 · ' + self.path.stem)
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        self.setObjectName('projectDelivery')
        self.setStyleSheet(f"""
            QDialog#projectDelivery, QDialog#projectDelivery QLabel, QDialog#projectDelivery QTableWidget,
            QDialog#projectDelivery QPushButton, QDialog#projectDelivery QComboBox {{
                font-family: 'Microsoft YaHei UI', 'Segoe UI', sans-serif; font-size: 14px;
            }}
            QDialog#projectDelivery {{ background: {theme.app_background} }}
            QLabel {{ color: {theme.text} }}
            QLabel#caption {{ color: {theme.text_secondary} }}
            QDialog#projectDelivery QLabel#heading {{ font-weight: bold; font-size: 17px }}
            QPushButton#collect {{ background: {theme.accent}; color: {theme.text_on_accent};
                padding: 8px 16px; font-weight: bold; border-radius: 8px }}
            QPushButton#collect:hover {{ background: {theme.accent_hover} }}
            QPushButton#collect:disabled {{ background: {theme.panel}; color: {theme.disabled} }}
            QTableWidget {{ background: {theme.surface}; alternate-background-color: {theme.panel};
                border: 1px solid {theme.border}; gridline-color: {theme.border};
                color: {theme.text}; selection-background-color: {theme.selected}; selection-color: {theme.text} }}
            QHeaderView::section {{ padding: 6px; border: 0; background: {theme.surface_elevated};
                color: {theme.text_secondary}; font-weight: bold }}
            QProgressBar {{ border: 0; background: {theme.border}; border-radius: 3px }}
            QProgressBar::chunk {{ background: {theme.accent}; border-radius: 3px }}
        """)
        self.resize(1060, 624)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        top = QHBoxLayout()
        layout.addLayout(top)
        title = QLabel('工程依赖与归档')
        title.setObjectName('heading')
        top.addWidget(title)
        top.addStretch()
        self.actions = []
        def button(line, text, slot):
            item = QPushButton(text)
            item.setAutoDefault(False)
            item.clicked.connect(slot)
            line.addWidget(item)
            self.actions.append(item)
            return item
        self.reload = button(top, '刷新清单', self.refresh)
        self.map = button(top, '映射文件夹…', self.choose_folder)
        self.apply = button(top, '确认重连', self.confirm)
        self.undo = button(top, '撤回重连', self.revert)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.table = QTableWidget(0, 4)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setObjectName('caption')
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self.hint = QLabel()
        self.hint.setObjectName('caption')
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        tools.addWidget(QLabel('收集范围'))
        self.scope = QComboBox()
        for key, value in MODES.items():
            self.scope.addItem(value, key)
        self.scope.setMinimumContentsLength(15)
        tools.addWidget(self.scope)
        self.fonts_button = button(tools, '字体授权…', self.choose_fonts)
        tools.addStretch()
        self.resume_button = button(tools, '继续搬家…', self.resume)
        self.pause_button = button(tools, '暂停', self.pause)
        self.copy = button(tools, '复制并验证…', self.choose_delivery)
        self.copy.setObjectName('collect')
        self.close_button = button(tools, '关闭', self.reject)
        self.progressed.connect(self.show_progress, Qt.QueuedConnection)
        self.scope.currentIndexChanged.connect(self.change_scope)
        self.scope.setAccessibleName('收集范围')
        self.fonts = ()
        self.active_ids = set()
        self.waiting_for = set()
        self.verifying = False
        controller = getattr(page, 'media_availability', None)
        if getattr(controller, 'checked', None) is not None:
            # Read the controller's accepted verdict, never the worker's raw
            # answer. The controller rejects retired device and binding epochs.
            controller.checked.connect(self._verification_changed, Qt.QueuedConnection)
        self.blocked = 0
        self.moving = self.pausing = False
        self.paused_folder = None
        self.transfer_stop = None
        self.transfer_folder = None
        self.stop = None
        self.completed.connect(self.finish, Qt.QueuedConnection)
        self.busy = False
        self.ready = False
        self.last = None
        self.offline = []
        self.choices = []
        self.change_scope()

    def change_scope(self, *_):
        self.paused_folder = None
        self.progress.hide()
        self.status.hide()
        hint = {
            'full': '包含未使用素材和工程指定的本地缓存。不会扫描素材目录或复制个人设置。',
            'used': '保留主素材、轨道、嵌套内层及实际引用的文件，略过未使用的素材和代理。',
            'lean': '保留素材池和可编辑内容。代理、普通缓存及嵌套预览会在需要时重建。',
            'report': '只写入交付清单和缺失报告。可以在素材离线时使用，不复制工程或素材。'
        }[self.scope.currentData()]
        if self.scope.currentData() != 'report':
            hint += ' 新工程从当前编辑结果开始撤销。未授权的字体请另行安装。'
        self.hint.setText(hint)
        self.refresh()

    def choose_fonts(self):
        files, _ = QFileDialog.getOpenFileNames(self, '选择工程中已有再分发授权的字体', '',
                                                '字体文件 (*.ttf *.otf *.ttc *.otc *.woff *.woff2)')
        if not files:
            return
        box = QMessageBox(self)
        box.setWindowTitle('核对字体授权')
        box.setTextFormat(Qt.PlainText)
        box.setText('仅收集工程实际引用的所选字体。已确认以下文件的授权允许随工程再分发？')
        box.setDetailedText('\n'.join(files))
        box.setInformativeText('选择“否”将恢复不复制字体。系统已安装不代表有再分发授权。请确认所需的附带声明，内置清单匹配的 OFL 说明会一并收集。')
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        self.fonts = tuple(files) if box.exec() == QMessageBox.Yes else ()
        self.fonts_button.setText(f'字体授权 · {len(self.fonts)}' if self.fonts else '字体授权…')
        self.change_scope()

    def reject(self):
        if self.busy:
            self.pausing = False
            self.stop.set()
            self.note.setText('正在停止，已复制的文件会保留…')
        else:
            super().reject()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)

    def enable(self):
        self.table.setEnabled(not self.busy)
        for button in self.actions:
            button.setEnabled(not self.busy)
        self.close_button.setEnabled(True)
        self.close_button.setText(('取消搬家' if self.moving else '停止') if self.busy else '关闭')
        self.scope.setEnabled(not self.busy)
        report = self.scope.currentData() == 'report'
        self.fonts_button.setEnabled(not self.busy and not report and not self.choices)
        self.copy.setText('导出报告…' if report else '复制并验证…')
        self.copy.setVisible(not self.moving)
        self.resume_button.setVisible(not self.moving and not report)
        self.resume_button.setText('继续搬家' if self.paused_folder else '继续搬家…')
        self.pause_button.setVisible(self.moving and not report)
        self.pause_button.setEnabled(self.moving and self.progress.isVisible() and not self.pausing)
        self.map.setEnabled(not self.busy and bool(self.offline))
        self.apply.setEnabled(not self.busy and any(box.currentIndex() for _, box in self.choices))
        self.undo.setEnabled(not self.busy and self.last is not None and self.last == self.page.undo_stack.index())
        can_copy = self.ready and not self.busy and not self.choices and (report or not self.blocked)
        self.copy.setEnabled(can_copy)
        self.resume_button.setEnabled(can_copy and not report)

    def start(self, text, work, consume):
        self.busy = True
        self.stop = threading.Event()
        stop = self.stop
        self.consume = consume
        if self.moving:
            self.transfer_stop = stop
        self.enable()
        self.note.setText(text)
        def run():
            try:
                value = work(stop.is_set)
            except Exception as error:
                value = error
            try:
                self.completed.emit(value, stop)
            except RuntimeError:
                pass
        threading.Thread(target=run, daemon=True, name='project-dependencies').start()

    def finish(self, result, stop):
        if stop is not self.stop:
            return
        self.stop = None
        self.busy = False
        if self.page.project is not self.project:
            self.reject()
            return
        moving, self.moving = self.moving, False
        self.transfer_stop = None
        if moving and isinstance(result, Path):
            self.paused_folder = None
            self.progress.setValue(1000)
            self.consume(result)
        elif stop.is_set() or isinstance(result, InterruptedError):
            if moving and self.pausing:
                self.paused_folder = self.transfer_folder
                self.note.setText('搬家已暂停。可直接继续，或重开原工程后选择同一范围和目录续作。')
            else:
                self.note.setText('已取消。源文件未改动。' + ('已写入的文件保留，可在本机继续搬家。' if moving else ''))
        elif isinstance(result, Exception):
            self.note.setText(f'未完成 · {result}')
        else:
            self.consume(result)
        self.pausing = False
        self.enable()

    def reset(self, labels, count):
        self.choices = []
        self.table.clearContents()
        self.table.setRowCount(count)
        self.table.setHorizontalHeaderLabels(labels)
        for i, width in enumerate((130, 210, 265)):
            self.table.setColumnWidth(i, width)

    def row(self, i, values):
        for col, text in enumerate(values):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            self.table.setItem(i, col, item)

    def unavailable(self):
        # A stat in the inventory cannot clear a newer project-level refusal.
        health = getattr(self.project, '_media_availability', {})
        blocked = {}
        for asset in self.project.media_pool:
            row = health.get(asset.canonical_source)
            if row and not availability_identity(row)[0]:
                blocked[asset.asset_id] = row.get('reason') or '素材尚未核实'
        return blocked

    def _pending_ids(self):
        health = getattr(self.project, '_media_availability', {})
        return {a.asset_id for a in self.project.media_pool if
                health.get(a.canonical_source, {}).get('status') in ('probing', 'reconnect_pending')}

    def _verification_changed(self, project, *_):
        if (self.busy or self.choices or not self.waiting_for or not self.isVisible()
                or self.page.project is not self.project or project is not self.project):
            return
        health = getattr(project, '_media_availability', {})
        if any(a.asset_id in self.waiting_for and a.canonical_source in health
               and health[a.canonical_source].get('status') not in ('probing', 'reconnect_pending')
               for a in project.media_pool):
            self.refresh()

    def refresh(self, message=''):
        records = list(getattr(self.page, '_hub_library_records', None) or [])
        families = {f.casefold() for f in QFontDatabase.families()}
        self.ready = self.verifying = False
        self.waiting_for.clear()
        self.offline = []
        self.reset(['类型', '状态', '文件 / 字体', '位置与引用'], 0)
        try:
            snapshot = _snapshot(self.page, self.project)
        except Exception as exc:
            self.note.setText(f'暂时无法读取工程 · {exc}')
            self.enable()
            return
        path, mode, fonts = self.path, self.scope.currentData(), self.fonts
        def show(info):
            rows, self.active_ids, confirmed, issues, total, grants = info
            if self.fonts and not isinstance(self.fonts, dict):
                self.fonts = dict(grants)
                self.fonts_button.setText(f'字体授权 · {len(grants)}' if grants else '字体授权…')
            self.ready = True
            self.reset(['类型', '范围 / 状态', '文件 / 字体', '位置与引用'], len(rows))
            self.offline = []
            blocked = self.unavailable()
            self.waiting_for = self._pending_ids().intersection(confirmed, blocked)
            self.verifying = bool(self.waiting_for) and mode != 'report'
            failures = issues + len(confirmed.intersection(blocked) - self.waiting_for)
            self.blocked = failures + len(self.waiting_for)
            for i, (kind, status, source, detail, uid, state) in enumerate(rows):
                if uid in blocked and not state.startswith('离线'):
                    state = '核对中' if uid in self.waiting_for else f'离线 · {blocked[uid]}'
                    status = status.split(' / ')[0]+' / '+state
                self.row(i, [kind, status, source, detail])
                if uid and state.startswith('离线') and uid not in self.offline:
                    self.offline.append(uid)
            hint = f' · {failures} 项待处理，可先导出报告' if failures else ''
            if self.waiting_for:
                hint += f' · {len(self.waiting_for)} 份素材核对中，完成后自动更新'
                controller = getattr(self.page, 'media_availability', None)
                if callable(getattr(controller, 'check', None)):
                    controller.check()
            self.note.setText(f'{message or ""}  {len(rows)} 项依赖 · {len(self.offline)} 份离线素材'
                              f' · 去重前约 {_size(total)}{hint}'.strip())
        self.start('正在读取工程依赖…',
                   lambda stop: _summary(snapshot(), path, records, families, mode, fonts, stop), show)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, '选择移动后的本地目录')
        if folder:
            self.scan(folder)

    def scan(self, folder):
        assets = copy.deepcopy([a for a in self.project.media_pool if a.asset_id in self.offline])
        self.reset(['离线素材', '比对结果', '原位置', '新位置'], 0)
        self.folder = Path(folder)
        self.start('正在核对文件名、指纹与时长…', lambda stop: hub.preview(assets, folder, stop), self.render)

    def render(self, rows):
        self.reset(['离线素材', '比对结果', '原位置', '新位置 · 可选择跳过'], len(rows))
        for i, mapping in enumerate(rows):
            asset = mapping.asset
            n = len(mapping.candidates)
            verified = n == 1 and mapping.candidates[0].verified
            state = ('指纹和时长相符' if verified else
                     '多个匹配 · 请本人选择' if n > 1 else '身份不完整 · 请本人选择' if n else '没有匹配')
            if mapping.rejected:
                state += ' · ' + '；'.join(mapping.rejected)
            self.row(i, [asset.display_name, state, asset.canonical_source])
            box = QComboBox()
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.addItem('跳过')
            for candidate in mapping.candidates:
                path = Path(candidate.path)
                box.addItem(str(path.relative_to(self.folder)))
                box.setItemData(box.count()-1, candidate.path, Qt.ToolTipRole)
            box.setCurrentIndex(int(verified))
            box.setEnabled(bool(n))
            box.currentIndexChanged.connect(lambda _, b=box: b.setToolTip(b.currentData(Qt.ToolTipRole) or ''))
            box.setToolTip(box.currentData(Qt.ToolTipRole) or '')
            box.currentIndexChanged.connect(self.enable)
            self.choices.append((mapping, box))
            self.table.setCellWidget(i, 3, box)
        self.note.setText('预览 · 尚未修改工程。请核对完整路径，未知身份需手动确认。悬停查看被拒原因。')

    def confirm(self):
        selected = [(m, box.currentIndex()) for m, box in self.choices if box.currentIndex()]
        if self.busy or not selected or self.page.project is not self.project:
            return

        def token():
            return (binding_generation(self.project),
                    getattr(self.page.media_availability, '_probe_generation', 0),
                    getattr(self.page.media_availability, 'relink_generation', 0))

        original = token()
        question = QMessageBox(QMessageBox.Question, '批量重新链接',
                               f'确认更改当前工程的 {len(selected)} 份引用？可以一次撤销。',
                               QMessageBox.Yes | QMessageBox.Cancel, self)
        question.setDefaultButton(QMessageBox.Cancel)
        question.setDetailedText('\n\n'.join(f'{m.asset.canonical_source}\n→ {m.candidates[i-1].path}'
                                              for m, i in selected))
        if question.exec() != QMessageBox.Yes:
            return
        def current():
            return (self.page.project is self.project and not getattr(self.page, '_close_requested', False)
                    and original == token())

        if not current() or self.busy:
            self.note.setText('工程或设备已变化，请重新预览')
            return
        choices = tuple((m, m.candidates[i-1]) for m, i in selected)

        def commit(checked):
            if not current():
                self.note.setText('工程或设备已变化，请重新预览')
                return
            try:
                cmd = hub.checked_command(self.project, checked)
                self.page.media_availability.cancel_relink()
                health = getattr(self.project, '_media_availability', {})
                self.project._media_availability = {**health, **{c.path: c.result for _, c in checked}}
                self.page.undo_stack.push(cmd)
                self.last = self.page.undo_stack.index()
                self.page.media_pool_panel.refresh()
                self.page.media_availability.refresh()
                self.refresh(f'已重连 {len(checked)} 份 · 可撤回')
            except Exception as exc:
                self.note.setText(str(exc))

        self.start('正在复核所选素材…', lambda stop: hub.check_selections(choices, stop), commit)

    def revert(self):
        if self.page.project is self.project and self.last == self.page.undo_stack.index():
            self.page.undo_stack.undo()
            self.last = None
            self.page.media_pool_panel.refresh()
            self.page.media_availability.refresh()
            self.refresh('已撤回')

    def choose_delivery(self):
        folder = QFileDialog.getExistingDirectory(self, '选择空白交付目录')
        if folder:
            self.deliver(folder)

    def pause(self):
        if self.moving and self.stop is not None:
            self.pausing = True
            self.stop.set()
            self.pause_button.setEnabled(False)
            self.note.setText('正在暂停并保留断点…')

    def resume(self):
        folder = self.paused_folder or QFileDialog.getExistingDirectory(self, '选择本机上次搬家使用的目录')
        if folder:
            self.deliver(folder, resume=True)

    def show_progress(self, event, stop):
        if not self.moving or stop is not self.transfer_stop or stop.is_set():
            return
        self.status.show()
        self.progress.show()
        self.pause_button.setEnabled(True)
        self.progress.setValue(min(1000, int(1000*event.done/max(1, event.total))))
        short = event.name if len(event.name) < 42 else event.name[:23]+'…'+event.name[-12:]
        self.note.setText(f'{event.phase}  ·  {short}')
        if event.phase == '核对来源':
            self.status.setText(f'已核对 {_size(event.done)} / {_size(event.total)}    ·    {_size(event.rate)}/s'
                                f'    ·    可用 {_size(event.free)}    ·    去重后计算所需空间')
            return
        self.status.setText(f'{_size(event.done)} / {_size(event.total)}    ·    {_size(event.rate)}/s'
                            f'    ·    尚需 {_size(event.remaining)}    ·    可用 {_size(event.free)}'
                            f'    ·    已复用 {_size(event.reused)}')

    def deliver(self, folder, *, resume=False):
        if self.busy or self.page.project is not self.project:
            return
        mode = self.scope.currentData()
        if mode != 'report' and self.active_ids.intersection(self.unavailable()):
            self.refresh('素材状态已变化，请先重新链接')
            return
        if mode != 'report' and vars(self.project).get('_checkpoint_extensions'):
            self.note.setText('工程含暂不能完整迁移的扩展，请保留原工程并导出清单。')
            return
        try:
            snapshot = _snapshot(self.page, self.project)
        except Exception as exc:
            self.note.setText(f'暂时无法读取工程 · {exc}')
            return
        path, fonts, refused = self.path, self.fonts, tuple(self.unavailable())
        families = {f.casefold() for f in QFontDatabase.families()}
        self.progress.hide()
        self.status.hide()
        self.transfer_folder = folder
        self.paused_folder = None
        self.moving = True
        def work(stop):
            owner = self.transfer_stop
            def update(event):
                self.progressed.emit(event, owner)
            return hub.deliver(snapshot(), path, folder, stop, mode=mode, resume=resume,
                               progress=update, fonts=fonts, families=families, refused=refused)
        def success(result):
            label = '清单与缺失报告已导出' if mode == 'report' else '重开验证通过 · 请移动整个文件夹'
            self.note.setText(f'{label} · {result}')
        self.start('正在核对工程、文件和可用空间…', work, success)
