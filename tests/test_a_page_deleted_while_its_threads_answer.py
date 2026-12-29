"""A page can be deleted at the moment one of its threads hands over a result (2026-12-29).

Seven places in four files sent a signal of the page, or of an object that belongs to it, from a thread:
the online term library, 「重翻此句」, the end of a queued export, and the project library's scan, presence
check, names and covers. PySide first looks whether the object still exists, then lets go of Python's lock
and only then calls Qt. When the GUI thread deleted the page in between, the call reached freed memory and
the whole program ended with a segmentation fault, which no ``except`` catches.
"""
import gc
import os
import shutil
import subprocess
import sys
import threading
import time
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from shiboken6 import delete, isValid

from tests.test_page_open_library import _until, library  # noqa: F401 - the fixture
from twobyteasr.studio import background_job

ROOT = Path(__file__).resolve().parents[1]

# One CPU for the whole process, and the thread at the lowest rank right before it hands over its result: as
# soon as it lets go of Python's lock the GUI thread runs, and deletes the page before the thread gets any
# further. Only Linux lets a test order the two threads like this; elsewhere the same steps run unforced.
# The page is a plain widget round the real code, because a real page takes so long to go that the thread
# often gets through while most of the page is still there.
DELETE_WHILE_A_THREAD_ANSWERS = '''
import faulthandler, os, sys, threading, time
faulthandler.enable()
forced = hasattr(os, "sched_setaffinity") and hasattr(os, "SCHED_IDLE")
if forced:
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
from twobyteasr.test_isolation import install
install()
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Signal
from PySide6.QtGui import QImage, QUndoStack
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication([])
arrived, end, workers = threading.Event(), threading.Event(), []


def at_the_end(result=None):
    """What the thread does last before it hands over ``result``."""
    workers.append(threading.current_thread())
    arrived.set()
    end.wait()
    # Keep Python's lock until the GUI thread has woken up and waits for it.
    until = time.perf_counter() + 0.05
    while time.perf_counter() < until:
        pass
    if forced:
        os.sched_setscheduler(threading.get_native_id(), os.SCHED_IDLE, os.sched_param(0))
    return result


def term_library():
    from twobyteasr.glossary.glossary_hub_ui import _run_async
    page = QWidget()
    _run_async(page, at_the_end, lambda result, error: None)
    return page


def one_line_again():
    from tests.test_bilingual_cuelist import _bilingual_project, _MockProvider
    from twobyteasr.studio.translation_actions import retranslate_cue
    from twobyteasr.subtitle_rules import subtitle_translation
    subtitle_translation.translate = lambda *args, **options: at_the_end()
    page = QWidget()
    page.project, page.undo_stack = _bilingual_project(with_records=True), QUndoStack()
    page.save_state = SimpleNamespace(setText=lambda text: None)
    page.cue_model = SimpleNamespace(set_retranslating=lambda *state: None, refresh_cue=lambda *cue: None)
    page.session = SimpleNamespace(generation=1)
    assert retranslate_cue(page, "c1", provider=_MockProvider({"c1": "new"})) is True
    return page


def queued_export():
    from twobyteasr.projects.studio_project_controller import StudioProjectController

    class Workspace(QObject):
        video_export_succeeded = Signal(str)

    page = QWidget()
    session = SimpleNamespace(project=type("Project", (), {})(), project_path=None, generation=1)
    page.project_controller = StudioProjectController(page, session)
    workspace = Workspace(page)
    page.project_controller.bind_export_saves(workspace)
    success = workspace.on_queued_video_success
    threading.Thread(target=lambda: (at_the_end(), success()), daemon=True).start()
    return page


def library_page():
    from twobyteasr.studio.studio_hub import StudioHubMixin

    class Page(QWidget, StudioHubMixin):
        library_records_ready_signal = Signal(object, int)
        library_presence_ready_signal = Signal(object, int)
        library_cover_ready_signal = Signal(str, int, int, QImage)
        project = None

        def _library_trace(self, event, **fields):
            if event == "scan_finished":
                at_the_end()

        def _project_library_records(self):
            return []

    page = Page()
    page._initialize_library_state()
    return page


def library_scan():
    page = library_page()
    page._request_library_scan()
    return page


def library_presence():
    page = library_page()
    page._check_library_presence = lambda rows: at_the_end({})
    page._start_library_presence([{"path": "a.2byteproj"}])
    return page


def library_names():
    from twobyteasr.studio import studio_hub
    studio_hub.display_project_name = lambda record: at_the_end("a name")
    page = library_page()
    page._queue_display_name({"path": __import__("shiboken6").__file__}, QObject(page), lambda name: None)
    return page


def library_covers():
    from twobyteasr.studio import studio_hub

    class Gone:
        def __init__(self, path):
            pass

        def stat(self):
            at_the_end()
            raise OSError("no such picture")

    page, studio_hub.Path = library_page(), Path
    page._enqueue_library_cover({"cover_path": os.path.abspath("gone.png")}, 100, 60, QObject(page))
    studio_hub.Path = Gone
    page._start_library_cover_worker()
    return page


for round_ in range(4):
    arrived.clear()
    end.clear()
    page = globals()[sys.argv[1]]()
    assert arrived.wait(30), "the thread never came to its end"
    page.deleteLater()
    # A thread that has Python's lock keeps it until it lets go by itself.
    sys.setswitchinterval(30)
    end.set()
    time.sleep(0.01)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    sys.setswitchinterval(0.005)
    workers[-1].join(1 if sys.argv[1] in ("library_names", "library_covers") else 30)
    print("deleted", round_, flush=True)
app.processEvents()
print("survived", flush=True)
os._exit(0)         # only the page's end is looked at here, not the interpreter's
'''


@pytest.mark.parametrize("place", ["term_library", "one_line_again", "queued_export", "library_scan",
                                   "library_presence", "library_names", "library_covers"])
def test_the_page_is_deleted_at_the_moment_its_thread_answers(place):
    # A crash ends the interpreter, so this runs in a child process. Freed memory is overwritten there
    # (glibc), so that using it shows at once.
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "MALLOC_PERTURB_": "165"}
    result = subprocess.run([sys.executable, "-c", DELETE_WHILE_A_THREAD_ANSWERS, place], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0 and "survived" in result.stdout, (
        f"exit {result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-4000:]}")


class Watch:
    """The Qt functions that the threads with these names call, but for the one signal they may send: that
    of an object of the whole program, which no page takes along."""

    def __init__(self, *names):
        self.names, self.seen, self.qt = names, set(), []
        self.bell = background_job._Bell.instance().rang

    def __enter__(self):
        threading.setprofile(self._note)
        return self

    def __exit__(self, *_error):
        threading.setprofile(None)

    def _note(self, _frame, event, function):
        name = threading.current_thread().name
        if event != "c_call" or name not in self.names:
            return
        self.seen.add(name)
        owner = getattr(function, "__self__", None)
        # A picture belongs to the thread that reads it; everything else of Qt here belongs to the page.
        if owner is self.bell or isinstance(owner, QImage):
            return
        if type(owner).__module__.startswith(("PySide6", "shiboken6", "Shiboken")):
            self.qt.append((name, getattr(function, "__qualname__", repr(function))))

    def over(self):
        return self.seen == set(self.names) and not any(thread.name in self.names for thread in threading.enumerate())


# The cause itself, on every system: no Qt call on these threads, whatever the page does meanwhile.

def test_the_library_threads_call_nothing_of_the_page(library):  # noqa: F811
    from twobyteasr.projects.studio_project import library_index_path
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    page = SubtitleStudioPage()
    page.resize(1500, 950)
    page.show()
    try:
        assert _until(lambda: page._library_load_state == "ready")      # the scan of the first paint is over
        library_index_path().unlink(missing_ok=True)        # no index: the names come before the files are read
        picture, found, named, label = QImage(64, 36, QImage.Format.Format_RGB32), [], [], QLabel(page)
        picture.fill(0xFF781845)
        cover = library / "cover.png"
        assert picture.save(str(cover))
        page.library_records_ready_signal.connect(lambda records, _generation: found.append(records))
        with Watch("studio-library-scan", "studio-library-presence", "library-names", "studio-library-covers") as watch:
            page._hub_scan_started = -10.0
            page._request_library_scan()
            assert _until(lambda: not page._hub_scan_pending and page.__dict__.get("_library_presence"))
            for path in sorted(library.glob("*.2byteproj"))[:2]:
                # A copy elsewhere: the page may have read the name of its own project by now.
                other = shutil.copy(path, library.parent / path.name)
                page._queue_display_name({"path": str(other)}, label, named.append)
            page._enqueue_library_cover({"cover_path": str(cover)}, 64, 36, label)
            page._start_library_cover_worker()
            assert _until(lambda: len(named) == 2 and not label.pixmap().isNull() and watch.over())
        assert watch.qt == []
        assert "partial" in found[0] and len(found[0]["partial"]) == 6 and len(found[-1]) == 6
    finally:
        page.close_page()


def test_the_other_threads_call_nothing_of_the_page():
    from PySide6.QtGui import QUndoStack
    from tests.test_bilingual_cuelist import _bilingual_project, _MockProvider
    from twobyteasr.glossary.glossary_hub_ui import _run_async
    from twobyteasr.studio.translation_actions import retranslate_cue

    QApplication.instance() or QApplication([])
    page, answers = QWidget(), []
    page.project, page.undo_stack = _bilingual_project(with_records=True), QUndoStack()
    page.save_state = SimpleNamespace(setText=lambda _text: None)
    page.cue_model = SimpleNamespace(set_retranslating=lambda *_state: None, refresh_cue=lambda *_cue: None)
    page.session = SimpleNamespace(generation=1)

    def broken():
        raise OSError("offline")

    with Watch("glossary-hub-ui", "retranslate-c1") as watch:
        _run_async(page, lambda: "catalog", lambda result, error: answers.append((result, error)))
        _run_async(page, broken, lambda result, error: answers.append((result, str(error))))
        assert retranslate_cue(page, "c1", provider=_MockProvider({"c1": "派蒙，那边有个宝箱！"})) is True
        assert _until(lambda: len(answers) == 2 and page.undo_stack.count() == 1 and watch.over())
    assert watch.qt == []
    assert sorted(answers, key=str) == [("catalog", None), (None, "offline")]
    assert page._hub_jobs == [] and page._single_retranslate_relays == []
    page.deleteLater()


def test_a_queued_export_that_ends_after_its_page_is_gone_saves_nothing():
    from twobyteasr.projects.studio_project_controller import StudioProjectController

    class Workspace(QObject):
        video_export_succeeded = Signal(str)

    app = QApplication.instance() or QApplication([])
    ends, saved = [], []
    for number in range(2):
        page = QWidget()
        session = SimpleNamespace(project=type("Project", (), {})(), project_path=None, generation=number)
        controller = StudioProjectController(page, session)
        page.project_controller = SimpleNamespace(
            save_after_video_export=lambda project, generation: saved.append((project, generation)))
        workspace = Workspace()
        controller.bind_export_saves(workspace)
        ends.append((page, session, workspace.on_queued_video_success))
    gone, kept = ends
    delete(gone[0])
    for _page, _session, success in ends:
        thread = threading.Thread(target=success)
        thread.start()
        thread.join(10)
    app.processEvents()
    assert not isValid(gone[0]) and saved == [(kept[1].project, 1)]


def test_names_and_covers_asked_for_later_are_read_too(library, monkeypatch):  # noqa: F811
    """A thread that ended because nothing waited does not leave the next request unread."""
    from twobyteasr.studio import studio_hub

    class Page(QWidget, studio_hub.StudioHubMixin):
        library_cover_ready_signal = Signal(str, int, int, QImage)

    page, named = Page(), []
    page._initialize_library_state()
    monkeypatch.setattr(studio_hub, "display_project_name", lambda record: Path(record["path"]).stem)
    monkeypatch.setattr("twobyteasr.projects.project_display_name.name_needs_read", lambda record: True)
    paths, shown = sorted(library.glob("*.2byteproj")), []
    monkeypatch.setattr(page, "_set_library_cover", lambda label, _image: shown.append(label.objectName()))
    for number, path in enumerate(paths[:3]):
        page._queue_display_name({"path": str(path)}, QObject(page), named.append)
        picture, label = QImage(20, 20, QImage.Format.Format_RGB32), QObject(page)
        picture.fill(0xFF102030 + number)
        assert picture.save(str(library / f"{number}.png"))
        label.setObjectName(str(number))
        page._enqueue_library_cover({"cover_path": str(library / f"{number}.png")}, 20, 20, label)
        page._start_library_cover_worker()
        assert _until(lambda: len(named) == number + 1 and len(shown) == number + 1)
        _until(lambda: not any(thread.name in ("library-names", "studio-library-covers")
                               for thread in threading.enumerate()), 0.3)
    assert named == [path.stem for path in paths[:3]] and shown == ["0", "1", "2"]
    page.deleteLater()


def test_news_at_once_keeps_its_turn_among_what_waits_for_the_gui_thread():
    """Between two pieces of news the page may be painted: a small library's files, read within milliseconds,
    must not come together with the names that are shown first."""
    class Other(QObject):
        called = Signal()

    app = QApplication.instance() or QApplication([])
    owner, other, order = QWidget(), Other(), []
    other.called.connect(lambda: order.append("other"), Qt.ConnectionType.QueuedConnection)
    reported, go_on = threading.Event(), threading.Event()

    def work(_cancelled, report):
        report("names")
        reported.set()
        assert go_on.wait(10)
        return "files"

    job = background_job.BackgroundJob(owner, work, lambda kind, value: order.append((kind, value)),
                                       on_progress=order.append, at_once=True)
    assert reported.wait(10)
    other.called.emit()
    go_on.set()
    job.thread.join(10)
    app.processEvents()
    assert order == ["names", "other", ("done", "files")]
    owner.deleteLater()


def test_a_job_that_is_over_lets_go_of_the_page():
    """A page that waits for Python's collection is taken apart with its undo steps in one go there, and
    PySide then deletes those twice."""
    class Page:
        pass

    QApplication.instance() or QApplication([])
    owner, page, answers = QWidget(), Page(), []
    gone = weakref.ref(page)

    def over(kind, value, page=page):
        page.job = None
        answers.append((kind, value, job is not None))

    page.job = job = background_job.BackgroundJob(owner, lambda _cancelled, _report: 1, over, at_once=True)
    gc.disable()
    try:
        assert _until(lambda: answers == [("done", 1, True)])
        job.thread.join(10)
        del page, over
        assert gone() is None
    finally:
        gc.enable()
    owner.deleteLater()
