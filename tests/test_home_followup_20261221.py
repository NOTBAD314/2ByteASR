"""The home page after its first day in use (2026-12-21).

User: the tops of the model cards turn square when they rise; the row 本批字幕 can go; the sets must not move
about when one is chosen; two ways into the workbench, its picture is a decoration that takes one's own
pictures and changes by itself; every model has its maker's mark.
"""

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.app import home_showcase as showcase
from twobyteasr.app.home_showcase import BOTH, PICTURES, PROJECTS, Showcase, ShowcaseChoice
from twobyteasr.app.home_studio_entry import RecentProjectHero, RecentProjectList

from tests.test_home_pairings import window  # noqa: F401


def _turn(count=5):
    app = QApplication.instance() or QApplication([])
    for _ in range(count):
        app.processEvents()


# ---- the cards and the sets ------------------------------------------------------------

def test_a_risen_card_keeps_its_round_top(window):  # noqa: F811
    cards = window.recognition_plan
    card = cards.cards["primary"]
    flat = card.geometry()
    card._lifted(1.0)
    risen = card.geometry()
    assert risen.top() < flat.top() and risen.size() == flat.size()
    assert risen.top() >= 0                                     # nothing over it is cut by the row it stands in
    _turn()
    picture = QImage(cards.size(), QImage.Format.Format_ARGB32_Premultiplied)
    picture.fill(QColor("#00ff00"))
    cards.render(picture, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    corner, edge = risen.topLeft() + QPoint(1, 1), risen.topLeft() + QPoint(risen.width() // 2, 2)
    assert picture.pixelColor(corner) != picture.pixelColor(edge)       # the corner is cut away, the edge is not


def test_choosing_a_set_moves_nothing(window):  # noqa: F811
    desk, strip = window.pairing, window.plan_controls
    places = []
    for key in [plan.key for plan in desk.main_plans()]:
        desk.use("plan", key)
        _turn()
        places.append([(chip.target, chip.geometry().getRect()) for chip in strip.chips if chip.isVisible()]
                      + [strip.book.geometry().getRect(), strip.advanced.geometry().getRect()])
    desk.use("plan", "quality")
    desk.set_role("primary", "cloud:mai")                       # one changed: 改了 1 处 and 存成我的 come up
    _turn()
    places.append([(chip.target, chip.geometry().getRect()) for chip in strip.chips if chip.isVisible()]
                  + [strip.book.geometry().getRect(), strip.advanced.geometry().getRect()])
    assert strip.save.isVisible()
    assert len(places) > 3 and all(place == places[0] for place in places)


def test_advanced_settings_stand_beside_the_set_book(window):  # noqa: F811
    strip, button = window.plan_controls, window.home_task_settings_button
    assert button.parent() is strip and button.isVisible()
    assert button.geometry().left() > strip.book.geometry().right()
    assert abs(button.geometry().center().y() - strip.book.geometry().center().y()) <= 1


# ---- two ways in -----------------------------------------------------------------------------

def _library(tmp_path, monkeypatch):
    from twobyteasr.projects import studio_project_controller as projects
    monkeypatch.setattr(projects, "project_library_root", lambda: tmp_path / "library")
    return projects


def _entered(window, monkeypatch, studio=None, records=()):
    from twobyteasr.app import recent_project_checks
    opened = []
    monkeypatch.setattr(window, "open_studio_project", lambda path=None, **options: opened.append((path, options)))
    monkeypatch.setattr(window, "built_page", lambda _name: studio)
    monkeypatch.setattr(recent_project_checks, "home_records", lambda _owner, _studio: list(records))
    return opened


def test_the_two_buttons_go_to_the_library_and_to_a_new_empty_project(window, monkeypatch, tmp_path):  # noqa: F811
    """User, 2026-12-22: 进入字幕工作台 opened the last project; it should make an empty one."""
    from twobyteasr.projects.studio_project import load_project
    _library(tmp_path, monkeypatch)
    opened = _entered(window, monkeypatch, records=[{"path": "C:/work/last.2byteproj", "cue_count": 9}])
    window.studio_entry_open.click()
    window.studio_entry_workbench.click()
    assert opened[0] == (None, {"library": True})
    path = tmp_path / "library" / "未命名工程" / "未命名工程.2byteproj"
    assert opened[1:] == [(path, {})] and path.is_file()
    project = load_project(path)
    assert not project.cues and not project.media.path
    assert window._studio_loading_session.view.fresh_path == str(path.resolve())    # the opening shows it as empty


def test_an_empty_project_nobody_used_is_taken_again(window, monkeypatch, tmp_path):  # noqa: F811
    """Going in and out must not fill the library (and the pictures on this page) with empty projects."""
    from twobyteasr.projects.studio_project import StudioCue, load_project, save_project
    projects = _library(tmp_path, monkeypatch)
    first = projects.new_blank_project()
    records = [{"path": str(first), "cue_count": 0, "source_media": ""}]
    opened = _entered(window, monkeypatch, records=records)
    window.studio_entry_workbench.click()
    assert opened == [(first, {})]
    # an unsaved recovery copy means somebody did work in it
    kept = first.parent / "autosave" / "x.2byteproj"
    kept.write_text("{}", encoding="utf-8")
    window.studio_entry_workbench.click()
    assert opened[1][0].stem == "未命名工程 2"
    kept.unlink()
    # one with a caption is never handed out as empty, whatever the list says
    project = load_project(first)
    project.cues = [StudioCue(id="c1", start_ms=0, end_ms=900, text="有字了")]
    save_project(project, first)
    window.studio_entry_workbench.click()
    assert opened[2][0].stem == "未命名工程 3"


def test_an_empty_project_does_not_take_the_large_picture(window, monkeypatch):  # noqa: F811
    from twobyteasr.app import recent_project_checks
    records = [{"path": "C:/a/empty.2byteproj", "cue_count": 0, "source_media": ""},
               {"path": "C:/a/work.2byteproj", "cue_count": 9, "source_media": "C:/a/v.mp4"},
               {"path": "C:/a/film.2byteproj", "cue_count": 0, "source_media": "C:/a/w.mp4"}]
    seen = []
    monkeypatch.setattr(recent_project_checks, "home_records", lambda _owner, _studio: list(records))
    monkeypatch.setattr(recent_project_checks, "checked_entries", lambda _owner, rows: seen.extend(rows) or [])
    window._refresh_studio_entry_card()
    assert [row["path"][5:-10] for row in seen] == ["work", "film", "empty"]


class _Studio:
    def __init__(self, path, answer=True, dirty=False):
        self.project, self.project_path, self.calls = object(), str(path), []
        guard = type("Guard", (), {})()
        guard.confirm = lambda action, **_k: self.calls.append(action) or answer
        guard.is_dirty = lambda: dirty
        self.project_controller = type("Controller", (), {"dirty_guard": guard})()
        self._recognition_running = False

    def show_project_hub(self, *, skip_dirty_guard=False):
        self.calls.append(("closed", skip_dirty_guard))
        self.project = None
        return True


def test_the_open_project_is_asked_about_and_closed_first(window, monkeypatch, tmp_path):  # noqa: F811
    _library(tmp_path, monkeypatch)
    studio = _Studio(tmp_path / "work.2byteproj", dirty=True)
    opened = _entered(window, monkeypatch, studio)
    window._enter_workbench()
    assert studio.calls == ["新建工程", ("closed", True)]
    assert [path.stem for path, _options in opened] == ["未命名工程"]


def test_cancel_stays_on_home_and_makes_nothing(window, monkeypatch, tmp_path):  # noqa: F811
    _library(tmp_path, monkeypatch)
    studio = _Studio(tmp_path / "work.2byteproj", answer=False, dirty=True)
    opened = _entered(window, monkeypatch, studio)
    window._enter_workbench()
    assert opened == [] and studio.project is not None and not (tmp_path / "library").exists()


def test_a_project_waiting_for_its_recognition_is_shown_again(window, monkeypatch, tmp_path):  # noqa: F811
    _library(tmp_path, monkeypatch)
    studio = _Studio(tmp_path / "work.2byteproj")
    studio._recognition_running = True
    opened = _entered(window, monkeypatch, studio)
    window._enter_workbench()
    assert opened == [(None, {})] and studio.calls == [] and not (tmp_path / "library").exists()


# ---- the pictures ------------------------------------------------------------------------------

def _picture(path, colour, size=(320, 200)):
    image = QImage(*size, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    assert image.save(str(path))
    return path


def _projects(count):
    return [{"path": f"C:/p{i}.2byteproj", "name": f"p{i}", "cover_image": None} for i in range(count)]


@pytest.fixture
def show(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(showcase, "folder", lambda: tmp_path / "showcase")
    monkeypatch.setattr(showcase.QMessageBox, "warning", lambda *_a: pytest.fail("a warning came up"))
    host = QWidget()
    hero, row = RecentProjectHero(host), RecentProjectList(host)
    row.set_limit(4)
    made = Showcase(hero, row)
    made.host = host
    yield made
    made._turn.stop()
    host.deleteLater()


def _wait(condition):
    import time
    end = time.monotonic() + 5
    while not condition() and time.monotonic() < end:
        _turn(1)
        time.sleep(.005)
    assert condition()


def test_several_projects_take_turns_on_the_cover(show):
    show.set_entries(_projects(3))
    assert show.hero.entry["name"] == "p0"
    for wanted in ("p1", "p2", "p0"):
        show.go_to(show.index + 1)
        assert show.hero.entry["name"] == wanted
    assert show.row.entries[0]["name"] == "p0" and show._turn.isActive()


def test_it_waits_while_nobody_looks(show):
    show.set_entries(_projects(3))
    show._by_itself()                                           # the window is not shown
    assert show.index == 0


def test_the_cover_stays_where_it_is_when_the_list_is_read_again(show):
    show.set_entries(_projects(3))
    show.go_to(2)
    show.set_entries(_projects(3))
    assert show.hero.entry["name"] == "p2"
    show.set_entries([{"path": "C:/new.2byteproj", "name": "new"}, *_projects(3)])
    assert show.hero.entry["name"] == "new"                     # just worked on: shown first


def test_ones_own_pictures_are_copied_and_remembered(show, tmp_path):
    show.set_entries(_projects(2))
    files = [_picture(tmp_path / "a.png", "#c04040", (4000, 2000)), _picture(tmp_path / "b.png", "#4040c0")]
    show.add_pictures(files)
    _wait(lambda: len(show.choice.pictures) == 2 and all(slide["cover_image"] is not None for slide in show.slides))
    assert show.choice.show == PICTURES and [slide["path"] for slide in show.slides] == ["", ""]
    kept = QImage(str(showcase.folder() / show.choice.pictures[0]))
    assert max(kept.width(), kept.height()) == showcase.LONG_EDGE
    for path in files:
        path.unlink()                                           # the copies do not need them
    assert showcase.load() == show.choice
    show.set_show(BOTH)
    assert len(show.slides) == 4 and showcase.load().show == BOTH
    show.set_every(60)
    assert showcase.load().every == 60 and show._turn.interval() == 60_000
    show.set_every(0)
    assert not show._turn.isActive()


def test_the_last_picture_gone_brings_the_projects_back(show, tmp_path):
    show.set_entries(_projects(2))
    show.add_pictures([_picture(tmp_path / "a.png", "#c04040")])
    _wait(lambda: show.choice.pictures and show._images)
    show.remove_picture(show.choice.pictures[0])
    assert show.choice == ShowcaseChoice(PROJECTS, 15, ()) and show.hero.entry["name"] == "p0"
    assert not list(showcase.folder().glob("own-*.jpg"))


def test_a_picture_still_being_read_is_taken_away_later_without_a_warning(show, tmp_path, monkeypatch):
    told = []
    monkeypatch.setattr(showcase.QMessageBox, "warning", lambda *said: told.append(said))
    show.set_entries(_projects(2))
    show.add_pictures([_picture(tmp_path / "a.png", "#c04040")])
    _wait(lambda: show.choice.pictures and show._images)

    def in_use(*_args, **_kwargs):
        raise PermissionError(32, "in use")
    with monkeypatch.context() as patch:
        patch.setattr(type(showcase.folder()), "unlink", in_use)
        show.remove_picture(show.choice.pictures[0])
    assert not told and not show.choice.pictures and showcase.load() == show.choice
    show.set_every(30)
    assert not list(showcase.folder().glob("own-*.jpg"))


def test_a_file_that_is_no_picture_is_told(show, tmp_path, monkeypatch):
    told = []
    monkeypatch.setattr(showcase.QMessageBox, "warning", lambda _w, _title, text: told.append(text))
    (tmp_path / "notes.png").write_text("not a picture", "utf-8")
    show.add_pictures([tmp_path / "notes.png"])
    _wait(lambda: told)
    assert "1" in str(told[0]) and not show.choice.pictures and not list(showcase.folder().glob("*.part"))


@pytest.mark.parametrize("text", ["", "[]", "{", '{"show": "nonsense", "every": 7, "pictures": ["../../x.jpg", 3]}'])
def test_a_broken_choice_is_the_same_as_none(show, text):
    showcase.folder().mkdir(parents=True, exist_ok=True)
    (showcase.folder() / "showcase.json").write_text(text, "utf-8")
    assert showcase.load() == ShowcaseChoice()


def test_the_menu_offers_ones_pictures_only_when_there_are_some(show):
    menu = show.menu()
    states = {action.text(): (action.isEnabled(), action.isChecked()) for action in menu.actions() if action.isCheckable()}
    assert states["放最近的工程"] == (True, True) and states["放我的图片"][0] is False and states["两样轮着放"][0] is False
    assert states["每 15 秒换一张"] == (True, True) and "每 5 分钟换一张" in states


# ---- the marks -------------------------------------------------------------------------------

def test_every_model_has_its_makers_mark():
    from twobyteasr.local_models.model_workshop import MODELS
    from pathlib import Path
    import twobyteasr
    root = Path(twobyteasr.__file__).resolve().parent.parent / "assets" / "model_logos"
    sources = (root / "SOURCES.md").read_text("utf-8")
    bare = [model.key for model in MODELS if not model.logo_asset]
    assert bare in ([], ["custom_asr_api"])                     # any service of one's own has no maker
    for model in MODELS:
        if model.logo_asset:
            file = root / Path(model.logo_asset).name
            assert file.is_file() and not QImage(str(file)).isNull(), model.key
            assert file.name in sources, file.name


def test_the_first_three_models_and_the_one_hardly_anyone_can_use():
    """2027-01-01 (user): Qwen Audio 4 is third and recommended; BytePlus Seed stands far down."""
    from twobyteasr.local_models.model_workshop import CANONICAL_MODEL_ORDER, MODELS
    assert CANONICAL_MODEL_ORDER[:3] == ('mai_latest', 'mosi_moss_pro', 'qwen_audio_4')
    assert CANONICAL_MODEL_ORDER[-2:] == ('seed_standard', 'custom_asr_api')
    assert len(set(CANONICAL_MODEL_ORDER)) == len(CANONICAL_MODEL_ORDER)
    assert {model.key for model in MODELS} <= set(CANONICAL_MODEL_ORDER) | {'ja_ctc_aligner'}
    by_key = {model.key: model for model in MODELS}
    assert all(by_key[key].recommended for key in CANONICAL_MODEL_ORDER[:3])
    assert not by_key['qwen_cloud_filetrans'].recommended
