"""Uninstalling, from the model workshop, a model kept in a folder the user chose (2026-12-10).

Review of the storage window, round 2: the uninstall questions became candy windows
(``removal_prompts``), and no test drove the workshop's branches for such a model any more. These
drive the real ``ModelWorkshopPage._uninstall_model`` → ``_confirm_model_removal`` → ``removal_prompts``
path. The model's files are in the user's own folder (the app did not download them), so the first
question offers 「解除关联」 (keep every file) or 「删除这些文件…」, which asks a second time. The
prompts are answered by intercepting ``RemovalPrompt.exec``, or on the real window with Esc, ✕ or
「取消」; what is checked is what is on disk and which plan reached ``execute_removal``.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from twobyteasr.runtime_paths import MODEL_ROOT_ENV, USER_DATA_ENV, model_folder_name, reset_runtime_paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KEY = "sensevoice"
SECOND = "删除你指定的文件夹里的"          # the second question's heading begins so
SETTINGS = {"models": {"primary_asr_backend": "moss", "firered_asr_backend": "off", "qwen_asr_backend": "off",
                       "speaker_source": "single"}}
NOTE = "the user's own file"


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def external(tmp_path, monkeypatch):
    """SenseVoice's files in a folder the user chose, with a file of the user's own beside them."""
    lock = json.loads((ROOT / "dependencies.lock.json").read_text("utf-8-sig"))
    parent = tmp_path / "my-models"
    folder = parent / model_folder_name(lock["models"][KEY]["path"])
    names = list(lock["models"][KEY]["required_files"])
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x" * 2048)
    (folder / "my-notes.txt").write_text(NOTE, "utf-8")
    monkeypatch.setenv(MODEL_ROOT_ENV, str(parent))
    monkeypatch.setenv(USER_DATA_ENV, str(tmp_path / "local"))
    reset_runtime_paths()
    yield SimpleNamespace(parent=parent, folder=folder, names=names)
    reset_runtime_paths()


def _wait(qapp, condition, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(.02)
    assert condition()


def _files_kept(external) -> bool:
    return (all((external.folder / name).is_file() for name in external.names)
            and (external.folder / "my-notes.txt").read_text("utf-8") == NOTE)


def _detached(folder: Path) -> bool:
    from twobyteasr.local_models.model_associations import is_model_detached
    return is_model_detached(folder)


def _installed(external) -> bool:
    from twobyteasr.local_models.model_registry import scan_model_registry
    return KEY in scan_model_registry(install_root=ROOT, model_root=external.parent).installed_keys()


class Removal:
    """One uninstall of SenseVoice from its workshop card. ``answer(run, prompt, show)`` answers each
    window (``show()`` opens the real one and returns what was pressed). Records every window asked,
    every plan made with ``allow_external_delete=True`` and every plan that reached ``execute_removal``."""

    def __init__(self, qapp, monkeypatch, answer):
        from PySide6.QtWidgets import QMessageBox
        from twobyteasr.local_models import model_removal, removal_prompts
        from twobyteasr.local_models.model_workshop import ModelWorkshopPage
        self.qapp, self.in_use, self.handled = qapp, False, False
        self.asked, self.explicit, self.executed, self.told, self.done = [], [], [], [], []
        real_plan, real_execute = model_removal.plan_model_removal, model_removal.execute_removal
        real_exec = removal_prompts.RemovalPrompt.exec

        def plan(*args, **kwargs):
            made = real_plan(*args, **kwargs)
            if kwargs.get("allow_external_delete"):
                self.explicit.append(made)
            return made

        def execute(plan, **kwargs):
            self.executed.append(plan)
            return real_execute(plan, **kwargs)

        def exec_(prompt):
            seen = SimpleNamespace(heading=prompt.heading.text(), text=prompt.text(),
                                   tones={value: tile.property("tone") for value, tile in prompt.tiles.items()},
                                   default=[value for value, tile in prompt.tiles.items() if tile.isDefault()])
            self.asked.append(seen)
            seen.answer = answer(self, prompt, lambda: real_exec(prompt))
            return seen.answer

        monkeypatch.setattr(model_removal, "plan_model_removal", plan)
        monkeypatch.setattr(model_removal, "execute_removal", execute)
        monkeypatch.setattr(removal_prompts.RemovalPrompt, "exec", exec_)
        monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: self.told.append(str(a[2])))
        self.page = ModelWorkshopPage(ROOT, SETTINGS)
        self.page._model_is_current = lambda model: self.in_use
        # Connected after the page's own slot: runs once _confirm_model_removal has returned.
        self.page.removal_planned.connect(lambda _payload: setattr(self, "handled", True))
        self.page.removal_finished.connect(self.done.append)

    def uninstall(self):
        self.page._uninstall_model(KEY)
        _wait(self.qapp, lambda: self.handled)
        if KEY in self.page._removing:                       # a removal was started: let it end
            _wait(self.qapp, lambda: self.done and KEY not in self.page._removing)
        self.qapp.processEvents()

    def second_questions(self) -> list:
        return [seen for seen in self.asked if seen.heading.startswith(SECOND)]

    def close(self):
        self.page.deleteLater()
        self.qapp.processEvents()


def scripted(first: str, second="confirm", *, in_use_during: str = ""):
    """Answers the first question with ``first`` and the second with ``second`` (a value, or a function
    of the prompt and ``show``); every result window with 知道了. ``in_use_during``: the model becomes the
    current one while that question is open."""
    def answer(run, prompt, show):
        if prompt.heading.text().startswith(SECOND):
            if in_use_during == "second":
                run.in_use = True
            return second(prompt, show) if callable(second) else second
        if "external" in prompt.tiles:
            if in_use_during == "first":
                run.in_use = True
            return first
        return "ok"
    return answer


def press(how: str):
    """Opens the real second question and leaves it with Esc, its ✕ or its 「取消」 tile."""
    def second(prompt, show):
        from PySide6.QtCore import QTimer, Qt
        from PySide6.QtTest import QTest
        act = {"esc": lambda: QTest.keyClick(prompt.dialog, Qt.Key.Key_Escape),
               "close": lambda: prompt.dialog.chrome.buttons.close_button.click(),
               "cancel": lambda: prompt.tiles["cancel"].click()}[how]
        QTimer.singleShot(0, act)
        return show()
    return second


def test_unlinking_keeps_every_file_and_runs_only_the_detach_plan(qapp, monkeypatch, external):
    assert _installed(external) and not _detached(external.folder)
    run = Removal(qapp, monkeypatch, scripted("confirm"))
    try:
        run.uninstall()
        assert [(plan.mode, plan.root) for plan in run.executed] == [("detach", external.folder)]
        assert not run.explicit and not run.second_questions()     # the delete plan was never made
        assert _detached(external.folder) and not _installed(external)
        assert _files_kept(external)
        _key, result, error, *_ = run.done[0]
        assert not error and result.detached == [str(external.folder)] and not result.removed
        assert run.asked[-1].heading.endswith("的关联已解除")
    finally:
        run.close()


@pytest.mark.parametrize("how", ["esc", "close", "cancel"])
def test_leaving_the_second_question_deletes_and_detaches_nothing(qapp, monkeypatch, external, how):
    run = Removal(qapp, monkeypatch, scripted("external", press(how)))
    try:
        run.uninstall()
        assert _files_kept(external) and not _detached(external.folder) and _installed(external)
        assert run.executed == [] and run.done == [] and KEY not in run.page._removing
        second, = run.second_questions()
        assert second.answer == "cancel"
        assert len(run.asked) == 2                                  # no result window either
    finally:
        run.close()


def test_confirming_the_second_question_deletes_with_the_explicit_plan(qapp, monkeypatch, external):
    run = Removal(qapp, monkeypatch, scripted("external", "confirm"))
    try:
        run.uninstall()
        explicit, = run.explicit
        executed, = run.executed
        assert executed is explicit and (executed.mode, executed.external) == ("delete", True)
        assert not any((external.folder / name).exists() for name in external.names)
        # Not the app's: kept, and said so.
        assert (external.folder / "my-notes.txt").read_text("utf-8") == NOTE
        assert not _detached(external.folder) and not _installed(external)
        _key, result, error, *_ = run.done[0]
        assert not error and not result.failures and str(external.folder / "my-notes.txt") in result.retained
        assert "卸载好了" in run.asked[-1].heading and "my-notes.txt" in run.asked[-1].text
    finally:
        run.close()


@pytest.mark.parametrize("second_answer", ["cancel", "confirm"])
def test_the_second_question_is_asked_once_defaults_to_cancel_and_names_the_folder(
        qapp, monkeypatch, external, second_answer):
    run = Removal(qapp, monkeypatch, scripted("external", second_answer))
    try:
        run.uninstall()
        first = run.asked[0]
        assert first.default == ["cancel"] and first.tones["external"] == "drop" and first.tones["confirm"] != "drop"
        second, = run.second_questions()
        assert run.asked[1] is second
        assert second.default == ["cancel"] and second.tones["cancel"] != "drop" and second.tones["confirm"] == "drop"
        assert str(external.folder) in second.text
        assert all(name in second.text for name in external.names) and "my-notes.txt" in second.text
    finally:
        run.close()


@pytest.mark.parametrize("during, first", [("first", "confirm"), ("second", "external")])
def test_a_model_that_became_current_meanwhile_is_not_touched(qapp, monkeypatch, external, during, first):
    run = Removal(qapp, monkeypatch, scripted(first, "confirm", in_use_during=during))
    try:
        run.uninstall()
        assert run.in_use and run.executed == [] and run.done == []
        assert _files_kept(external) and not _detached(external.folder)
        assert run.told and "请先为当前角色选择另一个模型" in run.told[-1]
    finally:
        run.close()


LANGUAGES = ["zh", "zh-Hant", "en", "ja"]
KINDS = ["delete", "mfa", "detach", "unlink", "external", "runtime", "result", "retry", "detached", "runtime_result",
         "failure"]


def _words(kind: str, base: Path):
    """One removal window of each kind, as the workshop and the storage window build them."""
    from twobyteasr.i18n import tr
    from twobyteasr.local_models import removal_prompts as rp
    from twobyteasr.local_models.model_removal import RemovalPlan, RemovalResult
    root = base / "SenseVoiceSmall"
    files = (root / "model.pt", root / "config.yaml")
    name = "SenseVoice Small"
    if kind == "delete":
        return rp.model_question(name, RemovalPlan(KEY, root, files, 2048, 2048, installed_bytes=2048))
    if kind == "mfa":
        ja = base / "mfa-ja"
        runtime = SimpleNamespace(root=base / "rt" / "mfa", total_bytes=2 << 30, protected_reason="", removals=[1])
        return rp.model_question("MFA", RemovalPlan("mfa_aligner", base / "mfa", (base / "mfa" / "m",), 10, 10,
                                                    installed_bytes=10),
                                 extra_models=[RemovalPlan("mfa_aligner_ja", ja, (ja / "m",), 10, 10)], runtime_plan=runtime)
    if kind == "detach":
        return rp.model_question(name, RemovalPlan(KEY, root, files, 2048, 2048, mode="detach", external=True,
                                                   installed_bytes=2048))
    if kind == "unlink":
        return rp.model_question(name, RemovalPlan(KEY, root, (root,), 0, 0, mode="unlink", external=True))
    if kind == "external":
        return rp.external_question(name, RemovalPlan(KEY, root, files, 2048, 2048, external=True, installed_bytes=2048))
    if kind == "runtime":
        env = base / "rt" / "mfa"
        return rp.mfa_runtime_question(SimpleNamespace(root=env, files=1200, logical_bytes=2 << 30, total_bytes=2 << 30,
                                                       removals=[SimpleNamespace(root=env, logical_bytes=2 << 30)]))
    if kind == "result":
        return rp.model_result(name, RemovalResult(removed=["a"], logical_bytes=2048, exclusive_bytes=2048))
    if kind == "retry":
        return rp.model_result(name, RemovalResult(removed=["a"], failures={str(root / "model.pt"): "in use"}))
    if kind == "detached":
        return rp.model_result(name, RemovalResult(detached=[str(root)]))
    if kind == "runtime_result":
        return rp.runtime_result([RemovalResult(removed=["a"], logical_bytes=10, disk_free_delta=10)])
    return rp.failure_notice(tr("卸载模型"), tr("无法确定删除范围"), "reason")


def _cut(widget) -> bool:
    """A title (or the tick) shows less than its text: too narrow or too low for its lines, or wrapped
    into more lines than its height holds, or one unbreakable piece wider than it."""
    if getattr(widget, "wordWrap", lambda: False)():
        return (widget.heightForWidth(widget.width()) > widget.height()
                or widget.minimumSizeHint().width() > widget.width())
    return widget.width() < widget.sizeHint().width() or widget.height() < widget.sizeHint().height()


def _shown(qapp, monkeypatch, language: str, kind: str, base: Path):
    from twobyteasr import i18n
    from twobyteasr.local_models import removal_prompts
    monkeypatch.setattr(i18n, "_CURRENT_LANGUAGE_CACHE", language)
    prompt = removal_prompts.RemovalPrompt(None, _words(kind, base))
    prompt.dialog.show()
    qapp.processEvents()
    return prompt


@pytest.mark.parametrize("language", LANGUAGES)
def test_three_answers_all_fit_their_tiles(qapp, monkeypatch, tmp_path, language):
    """Real window, review rounds 2 and 3 (2026-12-10): with three tiles 「删除这些文件…」 lost its last
    character in Chinese; in English and Japanese the cut fell before 「Delete」「削除」."""
    prompt = _shown(qapp, monkeypatch, language, "detach", tmp_path)
    try:
        assert list(prompt.tiles) == ["confirm", "external", "cancel"]
        cut = [(tile.title.text(), tile.title.width(), tile.title.sizeHint().width())
               for tile in prompt.tiles.values() if _cut(tile.title)]
        assert cut == []
    finally:
        prompt.dialog.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("language", LANGUAGES)
def test_no_removal_window_cuts_a_tile_title(qapp, monkeypatch, tmp_path, language, kind):
    prompt = _shown(qapp, monkeypatch, language, kind, tmp_path)
    try:
        widgets = [tile.title for tile in prompt.tiles.values()] + ([prompt.tick] if prompt.tick is not None else [])
        cut = [(widget.text(), widget.width(), widget.sizeHint().width()) for widget in widgets if _cut(widget)]
        assert cut == []
        if language.startswith("zh") and kind != "detach":     # Chinese: as it was, where it already fitted
            assert prompt.dialog.chrome.root.width() == prompt._prompt.dialog.WIDTH == prompt.WIDTH
    finally:
        prompt.dialog.deleteLater()
        qapp.processEvents()


def test_past_the_widest_window_the_titles_wrap_and_still_show_everything(qapp, monkeypatch, tmp_path):
    from twobyteasr.local_models import removal_prompts
    monkeypatch.setattr(removal_prompts.RemovalPrompt, "MAX_WIDTH", 380)
    prompt = _shown(qapp, monkeypatch, "ja", "detach", tmp_path)
    try:
        titles = [tile.title for tile in prompt.tiles.values()]
        assert any(title.wordWrap() for title in titles)
        assert [title.text() for title in titles if _cut(title)] == []
    finally:
        prompt.dialog.deleteLater()
        qapp.processEvents()


# ---------------------------------------------------------------- the interface zoom (review round 4)

ZOOMS = [100, 125, 150, 200]
SCREEN = 1920        # the free width of the screen the windows open on (the offscreen one is 800 wide)


@pytest.fixture
def zoom(qapp, monkeypatch):
    """``zoom(percent, screen)`` sets the interface zoom. Windows then open the way they do in the app:
    the theme manager's own Show hook runs the zoom pass (``ui_zoom.window_shown``) on each of them.
    Review 2026-12-10: the tests above never ran that pass, and so never saw a zoomed window."""
    from twobyteasr.app import candy_prompt, ui_zoom
    from twobyteasr.design.theme_manager import _ThemeRootFilter
    hook = None
    if getattr(qapp, "_theme_root_filter", None) is None:      # else the application's own is already there
        hook = _ThemeRootFilter(qapp)
        qapp.installEventFilter(hook)

    def set_zoom(percent: int, screen: int = SCREEN) -> float:
        monkeypatch.setitem(ui_zoom._state, "percent", percent)
        monkeypatch.setitem(ui_zoom._state, "touched", percent != 100)
        monkeypatch.setattr(candy_prompt, "_screen_width", lambda _dialog: screen, raising=False)
        return percent / 100
    yield set_zoom
    if hook is not None:
        qapp.removeEventFilter(hook)
        hook.deleteLater()


def _problems(prompt, screen: int = SCREEN) -> list:
    """What a user would see wrong in the window as it is now: words cut in a tile, the tick or a
    sentence, a tile or the tick outside the frame, the frame cut by its window, the window wider than
    the screen."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QLabel
    dialog = prompt.dialog
    root = dialog.chrome.root
    found = []
    tiles = list(prompt.tiles.values())
    for tile in tiles:
        title = tile.title
        if _cut(title):
            found.append(("tile title cut", title.text(), title.size().toTuple(), title.sizeHint().toTuple()))
        need = tile.layout().totalMinimumSize()
        if tile.width() < need.width() or tile.height() < tile.layout().totalHeightForWidth(tile.width()):
            found.append(("tile smaller than its content", title.text(), tile.size().toTuple(), need.toTuple()))
    if prompt.tick is not None and _cut(prompt.tick):
        found.append(("tick cut", prompt.tick.text(), prompt.tick.size().toTuple(), prompt.tick.sizeHint().toTuple()))
    for label in dialog.findChildren(QLabel):
        if label.isVisible() and label.text() and all(label is not tile.title for tile in tiles) and _cut(label):
            found.append(("words cut", label.text()[:24], label.size().toTuple(), label.sizeHint().toTuple()))
    for widget in [*tiles, *([prompt.tick] if prompt.tick is not None else [])]:
        left = widget.mapTo(root, QPoint(0, 0)).x()
        if left < 0 or left + widget.width() > root.width():
            found.append(("outside the frame", widget.title.text() if hasattr(widget, "title") else widget.text(),
                          (left, left + widget.width()), root.width()))
    shadow = (dialog.width() - root.width()) // 2
    needed = dialog.layout().totalMinimumSize()
    if root.x() != shadow or root.x() + root.width() + shadow != dialog.width():
        found.append(("frame not inside its window", root.geometry().getRect(), dialog.size().toTuple()))
    if dialog.width() < needed.width() or dialog.height() < needed.height():
        found.append(("window smaller than its content", dialog.size().toTuple(), needed.toTuple()))
    if dialog.width() > screen:
        found.append(("wider than the screen", dialog.width(), screen))
    return found


def _through_the_list(qapp, prompt, screen: int = SCREEN) -> list:
    """The window's problems as it opens, with 「看清单」 open, and closed again."""
    found = [("as opened", *problem) for problem in _problems(prompt, screen)]
    if prompt.list_button is not None:
        width = prompt.dialog.chrome.root.width()
        for state in ("list open", "list closed again"):
            prompt.list_button.click()
            qapp.processEvents()
            found += [(state, *problem) for problem in _problems(prompt, screen)]
            if prompt.dialog.chrome.root.width() != width:
                found.append((state, "the window changed its width", width, prompt.dialog.chrome.root.width()))
        assert prompt.listing.isHidden()
    return found


@pytest.mark.parametrize("percent", ZOOMS)
@pytest.mark.parametrize("language", LANGUAGES)
def test_at_every_zoom_no_removal_window_cuts_a_tile_or_the_tick(qapp, monkeypatch, tmp_path, zoom, language, percent):
    """Finding H (review round 3): the window measured its tiles before the zoom pass at Show and took
    the measure for a zoomed one. At 150 % with 「看清单」 open 「删除这些文件…」 had 182 px for 198 in
    Chinese, 「Delete these files…」 182 for 269, the English MFA tick 768 for 876."""
    from twobyteasr.app.ui_zoom import px
    zoom(percent)
    failures = []
    for kind in KINDS:
        prompt = _shown(qapp, monkeypatch, language, kind, tmp_path)
        try:
            failures += [(kind, *problem) for problem in _through_the_list(qapp, prompt)]
            width = prompt.dialog.chrome.root.width()
            if width < px(prompt.WIDTH):
                failures.append((kind, "narrower than WIDTH on a screen with room", width))
            if percent == 100 and language.startswith("zh") and kind != "detach" and width != prompt.WIDTH:
                failures.append((kind, "Chinese at 100 %: as it was, where it already fitted", width))
        finally:
            prompt.dialog.deleteLater()
            qapp.processEvents()
    assert failures == []


@pytest.mark.parametrize("percent, screen, language, kind, wrapped", [
    (200, 1366, "ja", "detach", "titles"),         # three long titles: 709 px at 100 %
    (200, 1024, "en", "detach", "titles"),
    (150, 1024, "ja", "detach", "titles"),
    (200, 1366, "en", "detach", ""),               # fits there with each tile as wide as its own title
    (200, 1280, "en", "mfa", "tick"),              # the tick alone is 584 px at 100 %
    (200, 1024, "ja", "mfa", "tick"),
    (200, 800, "zh", "delete", ""),                # even WIDTH at the zoom is wider than this screen
    (200, 800, "en", "external", ""),
])
def test_what_does_not_fit_the_screen_goes_onto_more_lines(qapp, monkeypatch, tmp_path, zoom, percent, screen,
                                                           language, kind, wrapped):
    zoom(percent, screen)
    prompt = _shown(qapp, monkeypatch, language, kind, tmp_path)
    try:
        assert _through_the_list(qapp, prompt, screen) == []
        assert prompt.dialog.width() <= screen
        if wrapped == "titles":
            assert any(tile.title.wordWrap() for tile in prompt.tiles.values())
        if wrapped == "tick":                      # the same words, on more lines
            assert "\n" in prompt.tick.text()
            assert "".join(prompt.tick.text().split()) == "".join(str(prompt.words.tick.text).split())
            assert str(prompt.words.tick.text) in prompt.text()
    finally:
        prompt.dialog.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("language, kind", [("en", "detach"), ("ja", "detach"), ("en", "mfa"), ("zh", "external")])
def test_a_zoom_step_while_a_removal_window_is_open_fits_it_again(qapp, monkeypatch, tmp_path, zoom, language, kind):
    from PySide6.QtTest import QTest
    from twobyteasr.app import ui_zoom
    zoom(100)
    prompt = _shown(qapp, monkeypatch, language, kind, tmp_path)
    try:
        assert _problems(prompt) == []
        for percent in (150, 90):
            zoom(percent)
            ui_zoom.apply_to(prompt.dialog)          # ZoomController.apply_all does this for every open window
            QTest.qWait(30)
            assert _through_the_list(qapp, prompt) == [], percent
    finally:
        prompt.dialog.deleteLater()
        qapp.processEvents()


# ---------------------------------------------------------------- the words (review round 2, minor items)

def test_mfa_runtime_words_say_how_much_without_promising_the_space():
    """A conda env is often hard-linked to its package cache: 「腾出」 with the files' own size promised
    more than comes free (as review finding 6 said of the cleanup)."""
    from twobyteasr.local_models.model_removal import RemovalResult
    from twobyteasr.local_models.removal_prompts import mfa_runtime_question, runtime_result
    from twobyteasr.local_models.storage_leftovers import size_text
    env, tool = Path("C:/rt/mfa"), Path("C:/rt/mfa-install")
    plan = SimpleNamespace(root=env, files=1200, logical_bytes=900 << 20, total_bytes=960 << 20,
                           removals=[SimpleNamespace(root=env, logical_bytes=900 << 20, exclusive_bytes=100 << 20),
                                     SimpleNamespace(root=tool, logical_bytes=60 << 20, exclusive_bytes=60 << 20)])
    said = "".join(str(text) for text in mfa_runtime_question(plan).sentences)
    assert "腾出" not in said and f"共 {size_text(960 << 20)}" in said
    done = runtime_result([RemovalResult(removed=["a", "b", "c"], logical_bytes=900 << 20, exclusive_bytes=100 << 20,
                                         disk_free_delta=120 << 20)])
    said = "".join(str(text) for text in done.sentences)
    assert "腾出" not in said and f"共 {size_text(900 << 20)}" in said
    assert any("磁盘可用空间变化" in str(line) for line in done.details)


def test_a_runtime_left_behind_reads_as_not_all_deleted():
    """The model went, MFA's runtime only partly: the heading said 「卸载好了，有些文件留下了」."""
    from twobyteasr.local_models.model_removal import RemovalResult
    from twobyteasr.local_models.removal_prompts import model_result
    model = RemovalResult(removed=["a", "b"], logical_bytes=2048, exclusive_bytes=2048, disk_free_delta=2048)
    part = RemovalResult(removed=["x"], failures={"C:/rt/mfa/lib.dll": "in use"}, logical_bytes=10, exclusive_bytes=10)
    none = RemovalResult(failures={"C:/rt/mfa": "模型任务正在运行；等待占用释放"})
    for runtime in (part, none):
        words = model_result("MFA", model, runtime)
        said = "".join(str(text) for text in words.sentences)
        assert str(words.heading) == "MFA 没有全部删掉"
        assert "也删掉了" not in said and "存储管理" in said
        # As before (2026-10-19): 「重试」 retries the model's own files; the runtime is redone in 存储管理.
        assert [choice.value for choice in words.choices] == ["ok"]
        assert any("C:/rt/mfa" in str(line) for line in words.details)
    assert "一部分" in "".join(str(text) for text in model_result("MFA", model, part).sentences)
    words = model_result("MFA", RemovalResult(removed=["a"], failures={"C:/m/b": "in use"}), part)
    assert [choice.value for choice in words.choices] == ["ok", "retry"]


def test_a_cut_list_says_how_many_files_it_does_not_show():
    """Review 2026-12-10: after MFA's runtime was deleted, 「看清单」 showed 20 of the files left behind,
    and the uninstall result 8 of the runtime's failures, with nothing saying that there were more."""
    from twobyteasr.local_models.model_removal import RemovalResult
    from twobyteasr.local_models.removal_prompts import model_result, runtime_result
    retained = [f"C:/rt/mfa/extra{index}.txt" for index in range(25)]
    details = [str(line) for line in runtime_result([RemovalResult(removed=["a"], retained=retained)]).details]
    assert "    C:/rt/mfa/extra19.txt" in details and "    C:/rt/mfa/extra20.txt" not in details
    assert details[-1] == "    …还有 5 个文件"
    failures = {f"C:/rt/mfa/lib{index}.dll": "in use" for index in range(10)}
    words = model_result("MFA", RemovalResult(removed=["a"]), RemovalResult(failures=failures))
    details = [str(line) for line in words.details]
    assert "    C:/rt/mfa/lib7.dll：in use" in details and "    C:/rt/mfa/lib8.dll：in use" not in details
    assert details[-1] == "    …还有 2 个文件"
    # A list that fits is not cut and says nothing more.
    details = [str(line) for line in runtime_result([RemovalResult(removed=["a"], retained=retained[:20])]).details]
    assert details[-1] == "    C:/rt/mfa/extra19.txt"


@pytest.mark.parametrize("language, between", [("zh", ""), ("zh-Hant", ""), ("ja", ""), ("en", " "), ("ko", " ")])
def test_two_sentences_in_one_line_have_no_space_in_chinese_or_japanese(monkeypatch, language, between):
    from twobyteasr.local_models import removal_prompts
    monkeypatch.setattr(removal_prompts, "current_language", lambda: language)
    assert removal_prompts._joined("A.", "B.") == "A." + between + "B."
