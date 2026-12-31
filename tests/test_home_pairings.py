"""推荐搭配 on the home page and the pairing book (2026-12-20).

User: people do not know which models go together, she does; but every model stays changeable, a recommended
set is never overwritten, and review is never switched off for her because the material is long.
"""
import copy
import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from twobyteasr.app.pairing_sets import ModelSet, from_share, to_share  # noqa: E402
from twobyteasr.recognition.recognition_choices import HostProfile  # noqa: E402
from twobyteasr.recognition.recognition_plans import plan_options, recognition_plan  # noqa: E402

NVIDIA = HostProfile("win32", "amd64", True, True, False, True)
NO_GPU = HostProfile("win32", "amd64", False, True, False, True)


@pytest.fixture
def window(monkeypatch):
    import subtitle_core as legacy
    from twobyteasr.app import ui
    app = QApplication.instance() or QApplication([])
    settings = copy.deepcopy(legacy.RUNTIME_SETTINGS)
    settings["models"].update(primary_asr_backend="moss", firered_asr_backend="local", qwen_asr_backend="local")
    settings.setdefault("ui", {})["recognition_pairing"] = ""
    settings.setdefault("subtitle_language", {})["recognition_language"] = "auto"
    monkeypatch.setattr(legacy, "RUNTIME_SETTINGS", settings)
    win = ui.MainWindow([], legacy, object(), None)
    monkeypatch.setattr(win, "_remind_plan_api_key", lambda plan: None)
    win._home_host_profile = NVIDIA
    win.resize(1500, 950)
    win.show()
    win._ensure_recognition_page()
    for _ in range(5):
        app.processEvents()
    win.pairing.refresh()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


def _models(win):
    return win.legacy.RUNTIME_SETTINGS["models"]


def _roles(win):
    models = _models(win)
    return models["primary_asr_backend"], models["firered_asr_backend"], models["qwen_asr_backend"]


# ---- which set is in use --------------------------------------------------------------------

def test_one_click_changes_all_three_models_and_saves_them(window):
    desk = window.pairing
    assert desk.base() == ("plan", "quality") and desk.changed() == ()
    desk.use("plan", "japanese")
    assert _roles(window) == ("moss", "qwen_aligner", "local") and desk.base() == ("plan", "japanese")
    desk.use("plan", "english")
    assert _roles(window) == ("api", "qwen_aligner", "off")
    assert "mai-transcribe-2.5" in _models(window)["qwen_asr_api_model"].lower()
    assert desk.base() == ("plan", "english") and window.recognition_mode_combo.currentData() == "english"


def test_a_changed_model_is_counted_and_can_be_put_back(window):
    desk = window.pairing
    desk.use("plan", "quality")
    desk.set_role("primary", "cloud:mai")
    card = window.recognition_plan.cards["primary"]
    assert desk.base() == ("plan", "quality") and desk.changed() == ("primary",) and card.is_changed
    desk.restore("primary")
    assert _roles(window) == ("moss", "local", "local") and desk.changed() == () and not card.is_changed


def test_the_review_switch_is_the_users_and_remembers_the_model(window):
    desk = window.pairing
    desk.use("plan", "quality")
    card = window.recognition_plan.cards["review"]
    card.switch.click()
    assert _models(window)["qwen_asr_backend"] == "off" and card.off and not card.switch.isChecked()
    assert card.model_label.text() == "Qwen3-ASR"          # what it would run stays readable
    card.switch.click()
    assert _models(window)["qwen_asr_backend"] == "local" and not card.off


def test_models_that_belong_to_no_set_are_ones_own(window):
    desk = window.pairing
    desk.use("plan", "quality")
    for role, value in (("primary", "sensevoice"), ("timeline", "paraformer"), ("review", "whisper_turbo")):
        desk.set_role(role, value)
    assert desk.base() == ("", "") and desk.changed() == ()


@pytest.mark.parametrize("cloud", ["qwen_audio_4", "qwen_audio", "mai", "moss_pro"])
def test_every_cloud_model_can_be_chosen_also_one_in_no_recommended_set(window, monkeypatch, cloud):
    # 2027-01-01: Qwen-Audio 3.1 left the recommended sets; choosing it looked for a set and raised StopIteration.
    asked = []
    monkeypatch.setattr(window, "_remind_plan_api_key", asked.append, raising=False)
    desk = window.pairing
    desk.use("plan", "quality")
    desk.set_role("primary", f"cloud:{cloud}")
    assert desk.models().value("primary") == f"cloud:{cloud}"
    assert [plan.cloud for plan in asked] == [cloud] and asked[0].api_provider


def test_a_computer_without_nvidia_gets_the_cloud_set_first(window):
    window._home_host_profile = NO_GPU
    assert [plan.key for plan in window.pairing.main_plans()] == ["cloud_long", "english"]
    assert window.pairing.set_of("plan", "dialect").timeline == "local"      # shown as it is, marked as not runnable


# ---- one's own sets ------------------------------------------------------------------------

def test_a_set_of_ones_own_leaves_the_one_in_use_alone(window):
    desk = window.pairing
    desk.use("plan", "quality")
    first = desk.add_mine("杂谈", desk.models().with_role("review", "off"), note="不复核")
    again = desk.add_mine("杂谈", desk.models())
    assert (first.name, again.name) == ("杂谈", "杂谈 2") and first.note == "不复核"
    assert desk.base() == ("plan", "quality") and _roles(window) == ("moss", "local", "local")
    desk.use("mine", first.id)
    assert _roles(window) == ("moss", "local", "off") and desk.base() == ("mine", first.id)
    desk.edit_mine(first.id, name="杂谈（短）", note="")
    assert window.profile_store.get(first.id).name == "杂谈（短）" and desk.in_use("mine", first.id)
    desk.delete_mine(first.id)
    desk.delete_mine(again.id)
    assert _roles(window) == ("moss", "local", "off")       # the models stay as they are


def test_changing_a_cell_of_a_recommended_set_copies_it(window):
    from twobyteasr.app.pairing_book import PairingBook
    desk = window.pairing
    desk.use("plan", "quality")
    book = PairingBook(desk)
    try:
        assert [book.row(plan.key) is not None for plan in plan_options()] == [True] * len(plan_options())
        before = {profile.id for profile in window.profile_store.list()}
        row = book.row("japanese")
        book._open(row.cells["review"])
        book._picked("review", "off")
        made = [profile for profile in window.profile_store.list() if profile.id not in before]
        assert len(made) == 1 and made[0].evidence_model == "off" and made[0].primary_asr == "moss"
        assert recognition_plan("japanese").review == "local" and _roles(window) == ("moss", "local", "local")
        desk.delete_mine(made[0].id)
    finally:
        book.deleteLater()


# ---- in a file ------------------------------------------------------------------------------

def test_a_shared_file_names_models_and_never_an_address_or_key():
    models = ModelSet("moss", "local", "off").with_role("primary", "cloud:mai")
    text = to_share([("短片", "快", models), ("中文", "", ModelSet("moss", "local", "local"))])
    assert "http" not in text and "key" not in text.lower() and json.loads(text)["version"] == 1
    read = from_share(text)
    assert [(name, note) for name, note, _models in read] == [("短片", "快"), ("中文", "")]
    assert read[0][2].value("primary") == "cloud:mai" and read[0][2].review == "off"


def test_a_file_that_is_no_pairing_file_is_refused_and_unknown_models_are_left_out():
    with pytest.raises(ValueError):
        from_share("[]")
    with pytest.raises(ValueError):
        from_share("{not json")
    text = json.dumps({"format": "2byteasr-pairings", "version": 9, "sets": [
        {"name": "未来", "primary": "model_of_2030", "timeline": "local", "review": "off"},
        {"name": "", "primary": "moss", "timeline": "local", "review": "off"},
        "words", {"name": "好的", "primary": "moss", "timeline": "qwen_aligner", "review": "off"}]})
    assert [name for name, _note, _models in from_share(text)] == ["好的"]


# ---- what only a real window shows -----------------------------------------------------------

def test_no_widget_of_the_home_page_hides_a_method_of_qt():
    """``self.size = 15.0`` on a set of the strip: the press motion asks every pressed button for its size(),
    the error inside that event filter closed the program, and only with a real window (2026-12-20)."""
    import ast
    import importlib
    from pathlib import Path
    from PySide6.QtCore import QObject
    folder, hidden = Path(__file__).resolve().parents[1] / "twobyteasr" / "app", []
    modules = [path.stem for pattern in ("home_*.py", "pairing_*.py") for path in sorted(folder.glob(pattern))]
    for name in (*modules, "picture_ground", "ui_recognition", "ask_bunny_button", "brand_bubble"):
        module = importlib.import_module(f"twobyteasr.app.{name}")
        for node in ast.parse((folder / f"{name}.py").read_text(encoding="utf-8")).body:
            found = getattr(module, node.name, None) if isinstance(node, ast.ClassDef) else None
            if not isinstance(found, type) or not issubclass(found, QObject):
                continue
            native = [base for base in found.__mro__ if base.__module__.startswith("PySide6")]
            hidden += [(name, node.name, part.attr) for part in ast.walk(node)
                       if isinstance(part, ast.Attribute) and isinstance(part.ctx, ast.Store)
                       and isinstance(part.value, ast.Name) and part.value.id == "self"
                       and any(part.attr in base.__dict__ for base in native)]
    older = {("home_script_match_ui", "TermCapturePanel", "scroll")}        # a field nobody asks Qt for
    assert not set(hidden) - older, hidden


# ---- what she tells people ------------------------------------------------------------------

def test_the_assistant_says_the_same_sets():
    from twobyteasr.app.bunny_pairings import plan_lines
    told = "\n".join(plan_lines())
    assert all(plan.label in told and plan.description in told for plan in plan_options())


def test_the_mascot_turns_and_borrows_the_painted_icons(window):
    """兔白 cranks the gear on 高级设置 and takes icons: these buttons draw theirs themselves."""
    from PySide6.QtGui import QIcon
    from twobyteasr.app.bunny_errands import icon_centre
    from twobyteasr.design.bunny_button_fx import _set_turned_icon, restore_icon, themed_icon_of
    button = window.home_task_settings_button
    spot = icon_centre(button, window)
    assert button.rect().contains(button.mapFrom(window, spot)) and button.icon_name()
    still = button.grab().toImage()
    _set_turned_icon(button, themed_icon_of(button), 30)
    assert button.grab().toImage() != still
    button.setIcon(QIcon())
    empty = button.grab().toImage()
    restore_icon(button)
    assert button.icon_turn == 0 and button.grab().toImage() == still != empty
