"""Embeddable recording search. Host supplies authorized snapshots and a source player."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html import escape
from queue import SimpleQueue
from threading import Event

from PySide6.QtCore import Qt, QTimer, Signal, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QListWidget, QListWidgetItem)

from .recording_find import Index, check
from .video_filmstrip import FilmstripCache, FilmstripView


def clock(t):
    return f"{t//3600000:02}:{t//60000%60:02}:{t//1000%60:02}.{t%1000:03}"


class SearchFilmstrip(FilmstripCache):
    """Dedicated viewport. Bind cache keys to the same content stamp as the hits."""
    def __init__(self, *args, **kwargs):
        self.sources = {}
        super().__init__(*args, **kwargs)

    def bind(self, hits):
        self.sources = {h.recording.path: sha256(repr(h.recording.stamp).encode()).hexdigest()[:24]
                        for h in hits}

    def identity(self, source):
        if source in self.sources:
            return self.sources[source]
        return super().identity(source)


class RecordingFindPanel(QWidget):
    indexed = Signal()
    locateRequested = Signal(object)
    commit = None
    previewRequested = Signal(object)  # Hit
    candidateAdded = Signal(object, object)  # Hit, HighlightCandidate

    def __init__(self, filmstrip, parent=None):
        super().__init__(parent)
        self.cache = filmstrip  # dedicated instance, owned by caller
        self.index = Index()
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="recording-find")
        self.cancelled = Event()
        self.tokens = [self.cancelled]
        self.destroyed.connect(lambda *_, tokens=self.tokens: tokens[0].set())
        self.progress = SimpleQueue()
        self.future = None
        self.ready = False
        self.basket = {}
        self.hits = ()
        self.loader = None
        self.timer = QTimer(self, interval=30)
        self.timer.timeout.connect(self._poll)
        self.destroyed.connect(lambda *_args, pool=self.pool: pool.shutdown(False, cancel_futures=True))
        box = QVBoxLayout(self)
        self.query = QLineEdit()
        self.query.setPlaceholderText("找出队友关门后主播尖叫")
        self.query.returnPressed.connect(self.search)
        box.addWidget(self.query)
        box.addWidget(QLabel("原话「快跑」　OCR：出口　声音：笑声 + 画面：黑屏"))
        bar = QHBoxLayout()
        box.addLayout(bar)
        self.go = QPushButton("搜索")
        self.go.clicked.connect(self.search)
        self.rebuild = QPushButton("更新索引")
        self.rebuild.clicked.connect(self.reload)
        self.stop = QPushButton("取消")
        self.stop.clicked.connect(self.cancel)
        for button in (self.go, self.rebuild, self.stop):
            bar.addWidget(button)
        self.status = QLabel("请先指定可搜索的工程")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.rows = QListWidget()
        self.rows.setIconSize(QSize(128, 72))
        self.rows.setWordWrap(True)
        self.rows.currentRowChanged.connect(self._buttons)
        self.rows.itemDoubleClicked.connect(lambda _: self._action("preview"))
        box.addWidget(self.rows)
        actions = QHBoxLayout()
        self.play = QPushButton("定位试播")
        self.add = QPushButton("加入候选箱")
        self.play.clicked.connect(lambda: self._action("preview"))
        self.add.clicked.connect(lambda: self._action("add"))
        actions.addWidget(self.play)
        actions.addWidget(self.add)
        box.addLayout(actions)
        self.cache.updated.connect(self._images)
        self.cache.image_failed.connect(self._image_failed)
        self._buttons()

    def _buttons(self):
        idle = self.future is None
        active = idle and self.ready and 0 <= self.rows.currentRow() < len(self.hits)
        self.play.setEnabled(active)
        self.add.setEnabled(active and (self.commit is not None or
                                       self.hits[self.rows.currentRow()].key not in self.basket))
        self.go.setEnabled(idle and self.ready)
        self.rebuild.setEnabled(idle and self.loader is not None)
        self.stop.setEnabled(not idle)
        self.rows.setEnabled(idle)
        self.query.setEnabled(idle)

    def _clear(self):
        self.hits = ()
        self.rows.clear()
        self.cache.set_view(())
        self.cache.bind(())

    def cancel(self):
        self.cancelled.set()

    def _start(self, kind, task):
        self.cancel()
        self.kind = kind
        self.cancelled = Event()
        token = self.cancelled
        self.tokens[0] = token
        self.future = self.pool.submit(task, token.is_set)
        self.timer.start()
        self._buttons()

    def reset_sources(self):
        self.cancel()
        self.timer.stop()
        self.future = None
        self.ready = False
        self.loader = None
        self.index = Index()
        self.basket.clear()
        self._clear()
        self.status.clear()
        self.status.setToolTip("")
        self._buttons()

    def set_sources(self, loader):
        """loader(cancelled) returns the entire authorized set, on the worker."""
        self.loader = loader
        self.basket.clear()
        self.index = Index()
        self.reload()

    def reload(self):
        if self.loader is None:
            return
        self.ready = False
        self._clear()
        self.status.setText("正在读取授权工程…")
        index, loader = self.index, self.loader
        queue = self.progress = SimpleQueue()
        def build(cancel):
            check(cancel)
            return index.refresh(loader(cancel), cancel, lambda i, n: queue.put(f"索引 {i}/{n}"))
        self._start("build", build)

    def search(self):
        if not self.ready or self.future:
            return
        self._clear()
        self.status.setText("搜索中…")
        query, index = self.query.text(), self.index
        self._start("search", lambda cancel: index.search(query, cancel=cancel))

    def _action(self, kind):
        i = self.rows.currentRow()
        if self.future or not self.ready or not 0 <= i < len(self.hits):
            return
        hit, index = self.hits[i], self.index
        self.action_key = hit.recording.key
        self._start(kind, lambda cancel: hit if index.valid(hit) else None)

    def _poll(self):
        while not self.progress.empty():
            self.status.setText(self.progress.get())
        if self.future is None or not self.future.done():
            return
        self.timer.stop()
        future, self.future = self.future, None
        try:
            check(self.cancelled.is_set)
            result = future.result()
            if self.kind == "build":
                self.ready = True
                self._prune()
                self.status.setText(f"已更新 {result} 项，失效 {len(self.index.invalid)} 项")
                self.indexed.emit()
            elif self.kind == "search":
                self._prune()
                self._show(result)
            elif result is None:
                self._clear()
                self.basket = {k: v for k, v in self.basket.items() if k[:2] != self.action_key}
                self.status.setText("素材已变动，请更新索引")
            elif self.kind == "preview":
                self.previewRequested.emit(result)
            elif self.kind == "locate":
                self.locateRequested.emit(result)
            elif self.commit is not None:
                self.status.setText(self.commit(result, result.candidate()))
            elif result.key not in self.basket:
                candidate = result.candidate()
                self.basket[result.key] = candidate
                self.status.setText(f"候选箱已有 {len(self.basket)} 段")
                self.candidateAdded.emit(result, candidate)
        except InterruptedError:
            self.status.setText("已取消")
        except Exception as exc:
            self.status.setText(f"无法完成操作 · {exc}")
        finally:
            self._buttons()

    def _prune(self):
        valid = {r.recording.key + (r.recording.stamp,) for r in self.index.segments.values()}
        self.basket = {k: v for k, v in self.basket.items() if k[:3] in valid}

    def _show(self, result):
        self.hits = result.hits
        self.status.setText(f"显示 {len(self.hits)} 段 · " + " · ".join(result.notices[:3]))
        self.status.setToolTip("<br>".join(map(escape, result.notices)))
        self.cache.bind(self.hits)
        views = []
        for i, hit in enumerate(self.hits):
            r = hit.recording
            from pathlib import Path
            label = Path(r.project_id).parent.name or r.project_id
            title = f"{r.name} · {label} / {Path(r.path).name}    {clock(hit.start)} – {clock(hit.end)}"
            item = QListWidgetItem(title + "\n" + hit.reason[:180])
            item.setToolTip("<p>" + escape(r.project_id) + "<br>" + escape(hit.reason) + "</p>")
            self.rows.addItem(item)
            t = hit.evidence[0].start
            views.append(FilmstripView(r.path, (t,), focus_ms=t, owner=f"find-{i}",
                                       source_in_ms=hit.start, source_out_ms=hit.end))
        self.cache.set_view(tuple(views))
        self._images()
        if self.hits:
            self.rows.setCurrentRow(0)

    def _image_failed(self, path, generation, message):
        if generation == self.cache.generation and any(h.recording.path == path for h in self.hits):
            if "缩略图暂时无法读取" not in self.status.text():
                self.status.setText(self.status.text() + " · 缩略图暂时无法读取")

    def _images(self):
        for i, hit in enumerate(self.hits):
            image = self.cache.get(hit.recording.path, hit.evidence[0].start, request_missing=False)
            if image is not None and not image.isNull():
                self.rows.item(i).setIcon(QIcon(image))

    def closeEvent(self, event):
        self.cancel()
        self.timer.stop()
        self.future = None
        self._clear()
        self._buttons()
        super().closeEvent(event)
