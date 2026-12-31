"""Exercise the same project controller, loading face and transition as Studio."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.app import recent_project_checks as checks
from twobyteasr.studio.library_arrival import LibraryArrival
from twobyteasr.studio.studio_loading import StudioLoadingView
from tests.test_library_arrival_20261220 import Layer


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def record(key, value):
    if directory := os.getenv("DESK_PROBE"):
        path = Path(directory) / "fan.json"
        rows = json.loads(path.read_text("utf8")) if path.exists() else {}
        rows[key] = value
        path.write_text(json.dumps(rows, indent=2), "utf8")


def test_successful_open_sequence(app, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import save_project, SubtitleProject, StudioMedia
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.app.ui import MainWindow

    # Keep unrelated background QC and its child processes out of this UI test.
    monkeypatch.setattr(SubtitleStudioPage, "_refresh_review_risks", lambda *args, **kwargs: None)
    sink = tmp_path / "private-sink"
    sink.touch()
    monkeypatch.setattr(os, "devnull", str(sink))
    page = SubtitleStudioPage()
    files = {}
    for key in "ABCDE":
        project = SubtitleProject(media=StudioMedia(path=""), cues=[])
        project.project_id = key
        project.studio_state["project_name"] = "同名"
        if key == "A":
            project.generation_metadata["sample_project"] = True
        path = tmp_path / key / "project.2byteproj"
        path.parent.mkdir()
        save_project(project, path)
        files[key] = path
    opened = []
    try:
        for key in "ABCDEB":
            page.open_project(files[key], on_ready=lambda: opened.append(page.project.project_id))
            assert page.project_path == files[key]
        assert opened == list("ABCDEB")
        os.utime(files["D"], (1800000000, 1800000000))
        owner = QWidget()
        owner.built_page = lambda _: page
        owner._refresh_studio_entry_card = lambda: None
        entries = MainWindow._loading_recent_entries(owner)
        order = [Path(row["path"]).parent.name for row in entries]
        view = StudioLoadingView(owner)
        view.set_mode(library=True, entries=entries)
        top = view.fan.cards()[-1]
        record("real_open", dict(opened=opened, order=order, top=Path(top["entry"]["path"]).parent.name,
                                 angle=top["angle"]))
        assert order == list("BEDCA")
        assert top["entry"]["path"] == str(files["B"])
        assert top["angle"] == 0
    finally:
        page.close_page()
        page.close()
        page.deleteLater()


def test_open_time_not_pins_file_times_or_registration(app):
    from twobyteasr.app.ui import MainWindow

    rows = [dict(path="a", pinned=True, modified="2099", last_opened="2025-01-01T08:00:01+08:00"),
            dict(path="b", modified="2100"), dict(path="c", last_opened="2025-01-01T00:00:03+00:00"),
            dict(path="d", last_opened="2025-01-01T00:00:02Z"), dict(path="e", last_opened="bad")]
    original = json.dumps(rows)
    owner = QWidget()
    owner.built_page = lambda _: SimpleNamespace(_recent_records_unchecked=lambda: rows)
    owner._refresh_studio_entry_card = lambda: None
    checks._checks(owner).pending = {(row["path"], "") for row in rows}
    result = MainWindow._loading_recent_entries(owner)
    assert [e["path"] for e in result][:3] == ["c", "d", "a"]
    assert json.dumps(rows) == original


def test_reverse_cover_delivery_and_removal(app):
    owner = QWidget()
    view = StudioLoadingView(owner)
    owner._studio_loading_session = SimpleNamespace(view=view, active=True, path="")
    owner._refresh_studio_entry_card = lambda: None
    probe = checks.RecentChecks(owner)
    rows = [dict(path=p, name="同名", cover="") for p in "ABCDE"]
    probe.pending = {(p, "") for p in "ABCDE"}
    owner._loading_recent_entries = lambda _: probe.apply([dict(r) for r in rows])
    view.set_mode(library=True, entries=rows)
    view.fan.set_armed(True, 3)
    view._sync_pick()
    for key in "EDCBA":
        image = QImage(20, 20, QImage.Format.Format_RGB32)
        image.fill(ord(key))
        probe._received(((key, ""), (float("inf"), key != "A", "", image)))
        app.processEvents()
        assert view.picked_project() == "D"
    probe._received((("D", ""), (float("inf"), False, "", QImage())))
    app.processEvents()
    assert view.picked_project() == ""
    assert not view.pick_toggle.isChecked()
    rows.clear()
    probe._refresh()
    assert view.fan.isHidden() and not view.recent_empty.isHidden()


@pytest.mark.parametrize("count", range(6))
def test_fan_targets_and_landing(app, count):
    host = QWidget()
    view = StudioLoadingView(host)
    rows = [dict(path=key, name="同名", count=2) for key in "BEDCA"[:count]]
    view.set_mode(library=True, entries=rows)
    fan = view.fan
    fan.resize(700, 410)
    assert view.picked_project() == ""
    if not count:
        assert fan._hit(QPoint(350, 205)) is None and not fan.cards()
        return
    ratio = fan.devicePixelRatioF()
    if count == 5 and os.getenv("DESK_PROBE"):
        assert fan.grab().save(str(Path(os.environ["DESK_PROBE"]) / "fan.png"))
    cards = fan.cards()
    layout = {c["index"]: c for c in cards}
    w, h = fan._card_size()
    points = {}
    for x in range(fan.width()):
        p = QPoint(x, 205)
        hit = fan._hit(p)
        if hit is not None:
            points.setdefault(hit, []).append(x)
    actual = []
    for index, row in enumerate(rows):
        fan.set_entries(rows)
        xs = points[index]
        p = QPoint(xs[len(xs)//2], 205)
        cover = QRect(25 + 156 * (count-1-index), 30, 120, 72)
        place = dict(cover=cover, card=cover.adjusted(-6,-6,6,35), whole=False)
        arrival = LibraryArrival(view, lambda: None)
        arrival.ratio = ratio
        holder, turning, picture = Layer(), Layer(), Layer()
        def area(rect):
            return QRect(round(rect.x()*ratio), round(rect.y()*ratio),
                         round(rect.width()*ratio), round(rect.height()*ratio))
        whole = QImage(1800, 400, QImage.Format.Format_RGB32)
        whole.fill(0)
        arrival._deal_card(0, place, whole, area, QPointF(), holder, turning, picture, listed=False)
        end = QPointF(holder.at["x"], holder.at["y"]) / ratio
        end += fan.cover_in_picture(w).topLeft() * holder.at["scale"]
        assert (end - QPointF(cover.topLeft())).manhattanLength() <= 1.1
        QTest.mouseClick(fan, Qt.MouseButton.LeftButton, pos=p)
        actual.append(dict(id=row["path"], hit=view.picked_project(), point=[p.x(),p.y()],
                           angle=layout[index]["angle"], end=[end.x(), end.y()]))
        assert view.picked_project() == row["path"]
    fan.set_entries(rows)
    middle = QPointF(fan.width()/2, 205)
    overlap = [i for i,t in fan._transforms() if QRectF(0,0,w,h).contains(t.inverted()[0].map(middle))]
    record(str(count), dict(ratio=ratio, top=cards[-1]["entry"]["path"], cards=actual,
                            overlap=[rows[i]["path"] for i in overlap], winner=rows[fan._hit(middle)]["path"]))
    assert cards[-1]["index"] == 0 and fan._hit(middle) == 0
    assert layout[0]["centre"].x() == pytest.approx(fan.width()/2)
    assert layout[0]["angle"] == 0
    for i in range(1, count):
        assert (layout[i]["angle"] < 0) == (i % 2 == 1)
        if i > 2:
            assert abs(layout[i]["angle"]) > abs(layout[i-2]["angle"])
    if count > 1:
        assert len(overlap) > 1
        QTest.keyClick(fan, Qt.Key.Key_Left)
        QTest.keyClick(fan, Qt.Key.Key_Return)
        assert view.picked_project() == rows[1]["path"]
        QTest.keyClick(fan, Qt.Key.Key_Right)
        QTest.keyClick(fan, Qt.Key.Key_Space)
        assert view.picked_project() == rows[0]["path"]
