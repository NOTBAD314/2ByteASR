"""Studio routes for cross-project search. Only explicit acceptance edits the open project."""
from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout)

from ..design.studio_theme import apply_secondary_surface_theme
from ..media.danmaku_binding import normalized_source
from ..timeline.studio_edit_commands import replace_candidates_command
from ..timeline.studio_edit_sequence import sequence_of
from .highlight_workflow import open_source_preview
from .recording_find_library import LibrarySources
from .recording_find_panel import RecordingFindPanel, SearchFilmstrip


def add_to_bin(page, hit, candidate):
    project = page.project
    if project is None:
        raise ValueError("请先打开目标工程")
    sequence = sequence_of(project)
    for old in sequence.clip_candidates:
        if (old.status == "accepted" and old.clip_range == (hit.start, hit.end)
                and normalized_source(old.source_path or project.media.path) == normalized_source(hit.recording.path)):
            return "该原片范围已在当前工程的候选箱"
    item = replace(candidate, status="accepted", range_status="manual", user_adjusted=True,
                   title=f"{hit.recording.name} · {candidate.title}")
    item.validate()
    items = [c for c in sequence.clip_candidates if c.id != item.id] + [item]
    page.undo_stack.push(replace_candidates_command(project, items, "加入搜索片段", page._sequence_changed))
    if not any(c.id == item.id and c.status == "accepted" for c in sequence_of(project).clip_candidates):
        raise RuntimeError("候选箱未接受片段")
    from .studio_analysis_request import highlight_surface
    panel = highlight_surface(page)
    if panel is not None:
        panel.set_project_status(project, sequence.danmaku_path)
    return "已加入当前工程的剪辑候选箱，可撤销"


class StudioRecordingSearch(QDialog):
    def __init__(self, page, query):
        super().__init__(page)
        self.page = page
        self.target = page.project
        self.preview = None
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("跨工程搜索原片")
        apply_secondary_surface_theme(self)
        self.resize(850, 640)
        body = QVBoxLayout(self)
        body.addWidget(QLabel("勾选要搜索的已存工程。结果以原片时间显示，单击可定位。"))
        self.scope = QListWidget()
        self.scope.setMaximumHeight(114)
        body.addWidget(self.scope)
        actions = QHBoxLayout()
        self.use = QPushButton("索引勾选工程")
        self.use.clicked.connect(self.index_selected)
        actions.addWidget(self.use)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        actions.addWidget(self.message, 1)
        body.addLayout(actions)
        self.cache = SearchFilmstrip(parent=self)
        self.panel = RecordingFindPanel(self.cache, self)
        body.addWidget(self.panel, 1)
        panel = self.panel
        panel.query.setText(query)
        panel.rebuild.clicked.connect(self.close_preview)
        panel.go.clicked.connect(self.close_preview)
        panel.query.returnPressed.connect(self.close_preview)
        panel.rows.itemClicked.connect(lambda _: panel._action("locate"))
        panel.locateRequested.connect(lambda hit: self.inspect(hit, False))
        panel.previewRequested.connect(lambda hit: self.inspect(hit, True))
        panel.commit = self.commit
        panel.indexed.connect(self.indexed)
        if self.target is None:
            panel.add.setText("在工作台打开来源工程")
        else:
            panel.add.setText("加入当前工程候选箱")
        self.scope.itemChanged.connect(self.invalidate)
        self.finished.connect(self.shutdown)
        self.load_scope()

    def load_scope(self):
        page = self.page
        rows = getattr(page, "_hub_library_records", None) or page._library_records_from_index() or []
        paths = [Path(r["path"]) for r in rows if r.get("path")]
        if page.project_path:
            paths.insert(0, Path(page.project_path))
        for path in dict.fromkeys(paths):
            if not path.is_absolute() or path.suffix.lower() != ".2byteproj":
                continue
            item = QListWidgetItem(f"{path.stem}   ·   {path.parent.name}   |   {path.parent.parent}")
            item.setToolTip("<p>" + escape(str(path)) + "</p>")
            item.setData(Qt.UserRole, str(path))
            item.setCheckState(Qt.Checked if path == page.project_path else Qt.Unchecked)
            self.scope.addItem(item)
        self.message.setText("只会读取勾选的工程与关联素材" if self.scope.count() else "工程库尚无可用记录，请在扫描完成后重开")

    def close_preview(self):
        if self.preview is not None and getattr(self.page, "_highlight_source_view", None) is self.preview:
            self.preview.close()
        self.preview = None

    def invalidate(self):
        self.close_preview()
        self.panel.reset_sources()
        self.message.setText("搜索范围已变更，请重新索引")

    def index_selected(self):
        paths = [Path(self.scope.item(i).data(Qt.UserRole)) for i in range(self.scope.count())
                 if self.scope.item(i).checkState() == Qt.Checked]
        if not paths:
            self.invalidate()
            self.message.setText("请先勾选工程")
            return
        self.close_preview()
        self.message.clear()
        self.panel.set_sources(LibrarySources(paths))

    def indexed(self):
        warnings = self.panel.loader.warnings
        self.message.setText(" · ".join(warnings[:2])[:180])
        if self.panel.query.text().strip():
            self.panel.search()

    def inspect(self, hit, play):
        if self.page.project is not self.target:
            self.close()
            return
        if self.target is not None:
            self.page.video.set_paused(True)
            self.page._sync_play_button(True)
        self.close_preview()
        open_source_preview(self.page, hit.candidate(), hit.start, hit.end, play=play, search_hit=hit)
        self.preview = self.page._highlight_source_view
        self.preview.finished.connect(self._preview_finished)

    def _preview_finished(self, result):
        if self.sender() is self.preview:
            self.preview = None

    def commit(self, hit, candidate):
        if self.page.project is not self.target:
            raise ValueError("目标工程已切换")
        self.close_preview()
        if self.target is None:
            path = hit.recording.project_id
            self.close()
            self.page._open_recent_project_card(path)
            return "打开来源工程"
        return add_to_bin(self.page, hit, candidate)

    def shutdown(self):
        if getattr(self.page, "_recording_search", None) is self:
            self.page._recording_search = None
        self.close_preview()
        self.panel.reset_sources()
        self.panel.pool.shutdown(wait=False, cancel_futures=True)
        self.cache.close()


def show_search(page, field):
    dialog = getattr(page, "_recording_search", None)
    if dialog is None:
        dialog = page._recording_search = StudioRecordingSearch(page, field.text())
    elif field.text().strip():
        dialog.panel.query.setText(field.text())
    dialog.show()
    dialog.raise_()
    dialog.panel.query.setFocus()
