"""工程库文件夹以外的工程，不能因为又打开了别的工程就从清单里消失。

最近清单原来只留 10 笔（登记识别结果时 18 笔），而工程库外的工程只靠这份清单列出来。
"""
import json
import os
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import twobyteasr.projects.studio_project as sp
import twobyteasr.studio.studio_hub as hub
from twobyteasr.app import application_settings, bunny_nav_tools, recent_project_checks
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.projects.studio_project_controller import StudioProjectController

Hub = hub.StudioHubMixin


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """一个工程库、一份设置，以及只有清单功能的工作台页面。"""
    base = tmp_path.resolve()
    settings = base / "SubtitleStudioPreview" / "settings.json"
    library = base / "library"
    library.mkdir()
    settings.parent.mkdir()
    settings.write_text(json.dumps({"project_root": str(library), "future": "kept"}), "utf-8")
    for module in (sp, hub, application_settings):
        monkeypatch.setattr(module, "studio_settings_path", lambda *a: settings)

    class Page:
        _project_library_records = Hub._project_library_records
        _library_records_from_index = Hub._library_records_from_index
        _recent_records_unchecked = Hub._recent_records_unchecked
        _library_cover_path = staticmethod(Hub._library_cover_path)
        _remove_recent_project_metadata_batch = Hub._remove_recent_project_metadata_batch
        _clear_recent_project_metadata = Hub._clear_recent_project_metadata
        _hub_scan_generation = 0
        _hub_library_records = None

        def _refresh_studio_empty_state(self):
            pass

        def recent_project_records(self):
            controller = SimpleNamespace(page=self)
            return StudioProjectController.recent_project_records(controller, settings_path_fn=lambda: settings)

    page = Page()

    def make(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        project = SubtitleProject(media=StudioMedia(path=str(path.with_suffix(".mp4"))),
                                  cues=[StudioCue(id="1", start_ms=0, end_ms=900, text="字幕")])
        save_project(project, path)
        return path

    def open_(path):
        controller = SimpleNamespace(page=page, session=SimpleNamespace(project=sp.load_project(path)))
        controller._touch_library_index_entry = (
            lambda *a, **k: StudioProjectController._touch_library_index_entry(controller, *a, **k))
        StudioProjectController._remember_recent_project(controller, path, settings_path_fn=lambda: settings)

    def listed(rows):
        return {row["path"] for row in rows or ()}

    def recent():
        return json.loads(settings.read_text("utf-8")).get("recent_projects", [])

    def pin(path):
        payload = json.loads(settings.read_text("utf-8"))
        for row in payload["recent_projects"]:
            if row["path"] == str(path):
                row["pinned"] = True
        settings.write_text(json.dumps(payload), "utf-8")

    yield SimpleNamespace(base=base, settings=settings, library=library, page=page, make=make, open=open_,
                          listed=listed, recent=recent, pin=pin,
                          scan=lambda: listed(page._project_library_records()),
                          first_paint=lambda: listed(page._library_records_from_index()))
    shutil.rmtree(base, ignore_errors=True)


def _many(desk, where, count, prefix):
    paths = [desk.make(where / f"{prefix}-{i}" / f"{prefix}-{i}.2byteproj") for i in range(count)]
    for path in paths:
        desk.open(path)
    return paths


# ---- 1. 工程库外的工程一直列得出来

@pytest.mark.parametrize("others", ["library", "outside"])
def test_outside_project_is_listed_after_fifteen_others(desk, others):
    first = desk.make(desk.base / "drive" / "first.2byteproj")
    desk.open(first)
    rest = _many(desk, desk.library if others == "library" else desk.base / "elsewhere", 15, "p")
    expected = {str(first), *map(str, rest)}
    assert desk.scan() == expected
    assert desk.first_paint() == expected


def test_outside_project_survives_registering_and_adopting_results(desk):
    first = desk.make(desk.base / "drive" / "first.2byteproj")
    desk.open(first)
    for i in range(20):
        sp.register_recent_project(desk.library / f"r{i}" / "project.2byteproj")
    assert str(first) in {row["path"] for row in desk.recent()}
    sp.adopt_recent_project_result(desk.library / "r0" / "project.2byteproj",
                                   desk.library / "r1" / "project.2byteproj", cue_count=4)
    assert str(first) in {row["path"] for row in desk.recent()}
    assert len(desk.recent()) == 19                # the outside one takes none of the 18 places


def test_library_projects_still_have_a_short_recent_list(desk):
    paths = _many(desk, desk.library, 14, "in")
    assert [row["path"] for row in desk.recent()] == [str(path) for path in reversed(paths[4:])]
    assert desk.scan() == set(map(str, paths))      # the folder scan lists the rest


def test_outside_project_is_listed_without_a_usable_index(desk):
    first = desk.make(desk.base / "drive" / "first.2byteproj")
    desk.open(first)
    _many(desk, desk.library, 14, "in")
    sp.library_index_path().write_text('{"version": 2, "projects": {"cut', "utf-8")
    assert str(first) in desk.scan()


def test_settings_keep_their_fields(desk):
    outside = desk.make(desk.base / "drive" / "first.2byteproj")
    desk.open(outside)
    _many(desk, desk.library, 11, "in")
    payload = json.loads(desk.settings.read_text("utf-8"))
    assert set(payload) == {"project_root", "future", "recent_projects"}
    assert {frozenset(row) for row in payload["recent_projects"]} == {frozenset((
        "path", "name", "name_origin", "name_custom", "source_media", "modified", "last_opened", "created_at",
        "updated_at", "duration_ms", "cue_count", "cover_path", "status", "pinned"))}


# ---- 2. 钉选的工程

def test_pinned_projects_stay_and_take_no_ordinary_place(desk):
    pinned = _many(desk, desk.library, 3, "pin") + _many(desk, desk.base / "drive", 2, "pin")
    for path in pinned:
        desk.pin(path)
    ordinary = _many(desk, desk.library, 14, "in")
    rows = {row["path"]: bool(row.get("pinned")) for row in desk.recent()}
    assert {path for path, state in rows.items() if state} == set(map(str, pinned))
    assert {path for path, state in rows.items() if not state} == set(map(str, ordinary[4:]))


def test_registering_a_new_result_keeps_the_pin(desk):
    path = _many(desk, desk.library, 1, "pin")[0]
    desk.pin(path)
    sp.register_recent_project(path, cue_count=7)
    assert desk.recent()[0]["pinned"] is True and desk.recent()[0]["cue_count"] == 7


# ---- 3. 使用者自己移除或清空的不再出现

def test_removed_project_does_not_come_back(desk):
    first, second = _many(desk, desk.base / "drive", 2, "out")
    desk.page._hub_library_records = desk.page._project_library_records()
    desk.page._remove_recent_project_metadata_batch({str(first)})
    assert desk.listed(desk.page._hub_library_records) == {str(second)}
    inside = _many(desk, desk.library, 15, "in")
    expected = {str(second), *map(str, inside)}
    assert desk.scan() == expected and desk.first_paint() == expected


@pytest.mark.parametrize("clear", ["library", "settings"])
def test_cleared_projects_do_not_come_back(desk, clear):
    old = _many(desk, desk.base / "drive", 3, "out")
    if clear == "library":
        desk.page._clear_recent_project_metadata()
    else:
        application_settings.clear_recent_project_metadata()
    assert not desk.scan() & set(map(str, old))
    later = _many(desk, desk.base / "drive", 1, "later")[0]
    assert desk.scan() == desk.first_paint() == {str(later)}
    # The home page falls back to the index once the list is empty again.
    desk.page._remove_recent_project_metadata_batch({str(later)})
    assert recent_project_checks.library_recents() == []


def test_clearing_leaves_a_damaged_index_alone(desk):
    _many(desk, desk.base / "drive", 1, "out")
    sp.library_index_path().write_text('{"version": 2, "projects": {"cut', "utf-8")
    before = sp.library_index_path().read_bytes()
    application_settings.clear_recent_project_metadata()
    assert sp.library_index_path().read_bytes() == before


# ---- 4. 内部文件夹只看工程库里面的那一段

@pytest.mark.parametrize("folder", ["Backup", "backups", "temp", "TMP", "recovery", "autosave", "checkpoint"])
def test_outside_folder_names_do_not_hide_a_project(desk, folder):
    path = desk.make(desk.base / folder / "影片" / "a.2byteproj")
    near = desk.make(desk.base / folder / "b.2byteproj")
    desk.open(path)
    desk.open(near)
    expected = {str(path), str(near)}
    assert desk.scan() == expected and desk.first_paint() == expected
    assert {row["path"] for row in recent_project_checks.library_recents()} == expected


def test_library_snapshots_stay_hidden(desk):
    real = desk.make(desk.library / "film" / "a.2byteproj")
    copies = [desk.make(desk.library / "film" / folder / "a.2byteproj")
              for folder in ("autosave", "backup", "Recovery", "tmp")]
    copies.append(desk.make(desk.library / "film" / "a.previous.2byteproj"))
    for path in (real, *copies):
        desk.open(path)
    assert desk.scan() == desk.first_paint() == {str(real)}
    assert {row["path"] for row in recent_project_checks.library_recents()} == {str(real)}


def test_autosave_file_of_an_outside_project_stays_hidden(desk):
    path = desk.make(desk.base / "drive" / "a.2byteproj")
    (path.parent / "autosave").mkdir()
    copies = [desk.make(sp.session_autosave_path("", path, session)) for session in ("", "session1")]
    for item in (*copies, path):
        desk.open(item)
    assert desk.scan() == desk.first_paint() == {str(path)}


# ---- 5. 离线的磁盘

def _offline(monkeypatch, marker):
    """Paths under ``marker`` are gone; asking for one on the GUI thread fails the test."""
    probes = []
    real_file, real_stat = Path.is_file, Path.stat

    def check(path):
        if marker in str(path):
            assert threading.current_thread() is not threading.main_thread(), f"GUI thread probed {path}"
            probes.append(str(path))
            return True
        return False

    monkeypatch.setattr(Path, "is_file", lambda self: False if check(self) else real_file(self))

    def stat(self, **kwargs):
        if check(self):
            raise FileNotFoundError(str(self))
        return real_stat(self, **kwargs)
    monkeypatch.setattr(Path, "stat", stat)
    return probes


def _off_thread(work):
    result = []
    thread = threading.Thread(target=lambda: result.append(work()))
    thread.start()
    thread.join(30)
    return result[0]


def test_offline_projects_keep_their_records_and_gui_never_probes(desk, monkeypatch):
    away = _many(desk, desk.base / "offline-drive", 12, "away")
    _many(desk, desk.library, 12, "in")
    before = desk.recent()
    shown = _off_thread(desk.page._project_library_records)
    _offline(monkeypatch, "offline-drive")
    # What the GUI thread does: first paint, search palette, the assistant's list, removing one card.
    assert set(map(str, away)) <= desk.first_paint()
    assert set(map(str, away)) <= desk.listed(desk.page.recent_project_records())
    assert len(bunny_nav_tools.project_records()) == 10
    desk.page._hub_library_records = shown
    desk.page._remove_recent_project_metadata_batch({str(away[0])})
    assert desk.listed(desk.page._hub_library_records) == desk.listed(shown) - {str(away[0])}
    # The background scan keeps every record and says the file is not there.
    rows = {row["path"]: row for row in _off_thread(desk.page._project_library_records)}
    assert all(rows[str(path)]["status"] == "工程文件已移动" for path in away[1:])
    assert [row for row in before if row["path"] != str(away[0])] == desk.recent()
    monkeypatch.undo()                      # the folder is removed on this thread


def test_details_use_the_scanned_records(desk, monkeypatch):
    path = _many(desk, desk.base / "drive", 1, "out")[0]
    records = desk.page._project_library_records()
    seen = []
    monkeypatch.setattr(hub, "display_project_name", lambda record, **k: seen.append(record) or "")

    class Box:
        Icon = SimpleNamespace(Information=0)
        __init__ = lambda self, *a: None
        setIcon = setText = lambda self, *a: None
        exec = lambda self: None
    monkeypatch.setattr(hub, "QMessageBox", Box)
    monkeypatch.setattr(hub, "bind_text", lambda *a, **k: None)
    monkeypatch.setattr(hub, "apply_secondary_surface_theme", lambda *a: None)
    page = SimpleNamespace(_hub_library_records=records,
                           _project_library_records=lambda: pytest.fail("scanned on the GUI thread"))
    Hub._show_recent_project_details(page, str(path))
    assert seen[0]["path"] == str(path) and seen[0]["cue_count"] == 1


def test_an_offline_share_is_asked_once():
    from twobyteasr.projects.project_paths import FilePresence
    asked = []

    class Share:
        def __init__(self, text):
            self.text, self.anchor = text, text.split("|")[0] + "|"

        def is_file(self):
            asked.append(self.text)
            return self.text == "ok|there"

        def is_dir(self):
            asked.append(self.text)
            if self.text == "locked|":
                raise PermissionError(self.text)
            return self.text == "ok|"

    present = FilePresence()
    assert [present(Share(f"away|{i}")) for i in range(20)] == [False] * 20
    assert asked == ["away|0", "away|"]
    assert [present(Share(name)) for name in ("ok|gone", "ok|there", "locked|a", "locked|b")] == [
        False, True, False, False]
    assert asked.count("locked|b") == 1             # a share root that may not be read is not "offline"


# ---- 6. 工程库在映射的磁盘上（Z: 解析后是 \\server\share）

@pytest.mark.skipif(os.name != "nt", reason="drive letters")
@pytest.mark.skipif(os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1", reason="the trial of 2.0 keeps its library in its own folder")
def test_library_on_a_mapped_drive(desk, monkeypatch):
    """Records are saved as \\\\server\\share, the setting still says Q:. Nothing here may touch the drive."""
    from twobyteasr.projects import project_paths
    monkeypatch.setattr(project_paths, "_mapped_share",
                        lambda drive: "\\\\server\\share" if drive.casefold() == "q:" else "", raising=False)
    library = "\\\\server\\share\\library\\"
    copy, real = library + "film\\backup\\a.2byteproj", library + "film\\a.2byteproj"
    quiet, outside = library + "quiet\\b.2byteproj", "\\\\server\\share\\Backup\\c.2byteproj"
    rows = [{"path": path, "name": "n"} for path in (copy, real, outside)]
    desk.settings.write_text(json.dumps({"project_root": "Q:\\library", "recent_projects": rows}), "utf-8")
    sp.save_library_index({path: {"mtime_ns": 1, "size": 1} for path in (copy, real, quiet, outside)})
    assert desk.first_paint() == {real, quiet, outside}
    inside = [{"path": f"{library}{i}\\p.2byteproj"} for i in range(14)]
    assert sp.trim_recent_projects([*inside, rows[2]], 10) == [*inside[:10], rows[2]]


def test_presence_check_asks_an_offline_drive_once(desk, monkeypatch):
    """The library's own background check goes row by row; it still asks one drive once."""
    from twobyteasr.projects import project_paths
    made = []
    real = project_paths.FilePresence

    class Counted(real):
        def __init__(self):
            super().__init__()
            made.append(self)
    monkeypatch.setattr(hub, "FilePresence", Counted)
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    replies = []
    class Page(Hub, QObject):
        library_presence_ready_signal = Signal(object, int)

        def _library_presence_ready(self, values, token):
            self._library_presence_timer.stop()
            replies.append((values, token))

    page = Page()
    page._library_presence_generation = 0
    page._library_presence_cancel = threading.Event()
    page._library_presence_thread = None
    rows = [{"path": str(desk.base / f"{i}.2byteproj")} for i in range(5)]
    page._start_library_presence(rows)
    page._library_presence_thread.join(10)
    assert not page._library_presence_thread.is_alive()
    app.processEvents()
    assert len(made) == 1
    assert len(replies) == 1 and replies[0][1] == 1
    assert set(replies[0][0]) == {row["path"] for row in rows}
    page.deleteLater()


def test_a_share_that_reports_an_error_is_offline():
    from twobyteasr.projects.project_paths import FilePresence

    class Lost:
        anchor = "lost|"

        def is_file(self):
            asked.append(1)
            raise OSError(64, "the specified network name is no longer available")
    asked, present = [], FilePresence()
    assert [present(Lost()) for _ in range(3)] == [False] * 3 and asked == [1]


def test_a_card_never_asks_for_its_file_on_the_gui_thread(desk, monkeypatch):
    path = desk.base / "offline-drive" / "a.2byteproj"
    probes = _offline(monkeypatch, "offline-drive")
    from PySide6.QtCore import QObject
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    told = []
    class Page(Hub, QObject):
        def _display_name_ready(self, name, value):
            told.append((name, value, threading.get_ident()))
            super()._display_name_ready(name, value)

    page = Page()
    page._queue_display_name({"path": str(path), "name": "a"}, page,
                             lambda _: pytest.fail("offline, keep the provisional name"))
    job = page._hub_name_job
    job.thread.join(10)
    assert not job.thread.is_alive() and probes
    app.processEvents()
    assert told == [(str(path), "", threading.main_thread().ident)]
    assert page._hub_name_job is None and not page._hub_name_waiting
    page.deleteLater()
