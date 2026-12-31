"""Offline raster comparison, separate from input-to-display measurements.

From the source tree, compile the companion script to the disposable directory:
rustc --edition=2021 -O --crate-type cdylib scripts/timeline10_geometry.rs -o ../../tmp/rust10/b/timeline10_geometry.dll
Run via scripts/unified_sandbox.py scripts/timeline10_compare.py with QT_QPA_PLATFORM=offscreen.
Both lists use production text, speaker, badges and selected-card painting. The
single-widget prototype handles just this fixed-height reading view. It cannot
replace keyboard navigation, inline editing, accessibility or classic columns.
"""
import ctypes
import json
import math
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import Qt, QPoint, QRect
from PySide6.QtGui import QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QFrame, QStyle, QStyleOptionViewItem, QWidget

from scripts.verify_document_matched import CASES, fixture
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio.studio_cue_table import CueReadingDelegate, CueTableModel
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.studio_workspace import ResponsiveCueTableView


def stats(times):
    samples = sorted(times)
    return {"n": len(times), **{f"p{p}_ms": round(samples[math.ceil(len(times)*p/100)-1], 4)
                               for p in (50, 95)}}


class RustCardView(QWidget):
    def __init__(self, model, height, visible_rows):
        super().__init__()
        self.model, self.height_px, self.visible_rows = model, height, visible_rows
        self.scroll_px = 0
        self.selected = -1
        self.delegate = CueReadingDelegate(self)
        self.setBackgroundRole(self.palette().ColorRole.Base)
        self.setAutoFillBackground(True)

    def paintEvent(self, event):
        rect = event.rect()
        span = self.visible_rows(self.model.rowCount(), self.height_px, self.scroll_px,
                                 rect.top(), rect.bottom()+1)
        option = QStyleOptionViewItem()
        option.initFrom(self)
        previous, self.model._paint_cache = self.model._paint_cache, {}
        try:
            with QPainter(self) as painter:
                for row in range(span >> 32, span & 0xffffffff):
                    option.rect = QRect(0, row*self.height_px-self.scroll_px, self.width(), self.height_px)
                    option.state = QStyle.State_Enabled
                    if self.selected == row:
                        option.state |= QStyle.State_Selected
                        # QTableView's style draws a selection panel under the
                        # card. At fractional scale its edge is still visible.
                        self.style().drawPrimitive(QStyle.PE_PanelItemViewItem, option, painter, self)
                    self.delegate.paint(painter, option, self.model.index(row, 3))
        finally:
            self.model._paint_cache = previous


def lists(app, project, visible_rows):
    model = CueTableModel(project)
    view = ResponsiveCueTableView()
    view.reading = True
    view.setModel(model)
    view.setFrameShape(QFrame.NoFrame)
    view.horizontalHeader().hide()
    view.verticalHeader().hide()
    view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    view.setShowGrid(False)
    view.setMouseTracking(False)
    view.setItemDelegateForColumn(3, CueReadingDelegate(view))
    height = CueReadingDelegate.row_height(view.font())
    view.verticalHeader().setDefaultSectionSize(height)
    view.apply_responsive_layout()
    view.resize(420, 492)
    view.setColumnWidth(3, 420)
    view.move(2000, 2000)  # Keep the synthetic pointer outside both views.
    view.show()
    custom = RustCardView(model, height, visible_rows)
    custom.resize(view.viewport().size())
    custom.move(2500, 2000)
    custom.show()
    app.processEvents()
    surfaces = {"qt": view.viewport(), "rust": custom}
    samples = {"full": {"qt": [], "rust": []}, "partial": {"qt": [], "rust": []}}
    images = {name: QPixmap(widget.size()*widget.devicePixelRatioF()) for name,widget in surfaces.items()}
    try:
        for i in range(46):
            anchor = (1, model.rowCount()//2, model.rowCount()-7)[i % 3]
            view.selectRow(anchor+1)
            view.verticalScrollBar().setValue(anchor*height + i%height)
            custom.scroll_px = view.verticalScrollBar().value()
            custom.selected = anchor+1
            full = custom.rect()
            partial = QRect(0, height, full.width(), height)
            for kind, rect in (("full", full), ("partial", partial)):
                items = list(surfaces.items())
                for name, widget in (items if i % 2 else reversed(items)):
                    pixmap = images[name]
                    pixmap.setDevicePixelRatio(widget.devicePixelRatioF())
                    pixmap.fill(Qt.transparent)
                    start = perf_counter()
                    widget.render(pixmap, rect.topLeft(), QRegion(rect))
                    elapsed = (perf_counter()-start)*1000
                    if i >= 6:
                        samples[kind][name].append(elapsed)
                if images["qt"].toImage() != images["rust"].toImage():
                    raise AssertionError((i, kind, view.visualRect(model.index(anchor+1, 3)), custom.scroll_px))
        return {kind: {name: stats(values) for name, values in rows.items()} for kind, rows in samples.items()}
    finally:
        custom.close()
        view.close()


def timeline(project):
    """Interleave forced full renders with and without retained headers."""
    t = WaveformTimeline()
    try:
        t.resize(1280, 400)
        t.thumbnail_requests_enabled = False
        t.set_project(project)
        t.ensurePolished()
        t.set_visible_window(0, 10400)
        samples = {"repaint": [], "retained": []}
        for i in range(46):
            t.selected_video_clip_id = "v1" if i % 2 else "v0"
            t.selected_segment_ids = {t.selected_video_clip_id}
            images = []
            for name in (list(samples) if i % 2 else reversed(samples)):
                if name == "repaint":
                    t._edit_header_key = lambda key: None
                else:
                    t.__dict__.pop("_edit_header_key", None)
                t.update()
                start = perf_counter()
                with t._timeline_paint_pass():
                    pixmap = t._static_picture(t._timeline_palette(), 1.75)[0]
                elapsed = (perf_counter()-start)*1000
                if i >= 6:
                    assert bool(t._last_paint_stats.get("fixed_headers_reused")) == (name == "retained")
                    samples[name].append(elapsed)
                    images.append(pixmap.toImage().copy())
            if images:
                assert images[0] == images[1]
        return {name: stats(values) for name,values in samples.items()}
    finally:
        t.close()


if __name__ == "__main__":
    app = QApplication([])
    if app.platformName() != "offscreen":
        raise RuntimeError("Use QT_QPA_PLATFORM=offscreen")
    folder = Path(__file__).resolve().parents[3] / "tmp/rust10/b"
    function = ctypes.CDLL(str(folder/"timeline10_geometry.dll")).visible_rows
    function.argtypes = [ctypes.c_uint32]*5
    function.restype = ctypes.c_uint64
    result = {"qt_dpr": app.devicePixelRatio(), "timeline_dpr": 1.75}
    for size in ("A", "E"):
        p = SubtitleProject.from_dict(fixture("missing.mp4", *CASES[size]))
        result[size] = dict(lists=lists(app, p, function), timeline=timeline(p))
    print(json.dumps(result, indent=2))
