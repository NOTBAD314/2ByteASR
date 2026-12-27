"""How long 批量替换 in today's Studio takes for the same questions, on the same captions.

    target/release/ss-bench gen 100000 CORPUS
    python evidence/bench_studio.py CORPUS 100000 > evidence/studio_100000.json

`dialog` is the real page and dialog, offscreen: from the end of typing until the list of results is complete. Its own pause
after each key is not counted. The first search of a project also copies all texts. `text_key` is the check that the
project did not change; one search does it three times.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.update(QT_QPA_PLATFORM="offscreen", TWOBYTEASR_TEST_ROOT=tempfile.mkdtemp(prefix="bench-studio-"))
from twobyteasr.test_isolation import install

install()
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio.studio_find_replace import FindReplaceDialog
from twobyteasr.studio.studio_text_tools import _compile_needle, match_text_entries
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.subtitle_text_targets import text_entries
from twobyteasr.studio.text_search_snapshot import text_key

app = QApplication.instance() or QApplication([])


def spread(times):
    times = sorted(times)
    at = lambda q: round(times[round((len(times) - 1) * q)], 3)
    return {"n": len(times), "p50": at(.5), "p95": at(.95), "max": at(1)}


def timed(work):
    start = time.perf_counter()
    value = work()
    return (time.perf_counter() - start) * 1000, value


def measure(folder, count):
    rows = [json.loads(line) for line in (folder / f"{count}.jsonl").read_text("utf-8").splitlines()]
    needles = [n for kind, list_ in json.loads((folder / f"{count}.needles.json").read_text("utf-8")) if kind in ("names", "two", "common") for n in list_[:5]]
    work = Path(tempfile.mkdtemp(prefix="bench-studio-"))
    project = SubtitleProject(media=StudioMedia(str(work / "clip.mp4"), duration_ms=rows[-1]["end_ms"] + 1000),
                              cues=[StudioCue(r["cue_id"], r["start_ms"], r["end_ms"], r["text"], r["speaker_id"]) for r in rows])
    listing, entries = zip(*(timed(lambda: text_entries(project, mode="original")) for _ in range(3)))
    out = {"list_texts_ms": spread(listing)}
    patterns = [_compile_needle(n, case_sensitive=True, whole_word=False, regex=False) for n in needles]
    out["match_only_ms"] = spread([timed(lambda: match_text_entries(entries[0], p, "x"))[0] for p in patterns])
    page = SubtitleStudioPage()
    out["open_project_ms"] = round(timed(lambda: page.open_project(save_project(project, work / "studio.2byteproj")))[0])
    app.processEvents()
    dialog = FindReplaceDialog(page, page)
    dialog.show()
    app.processEvents()

    def ask(needle):
        dialog.find_edit.setText(needle)
        dialog._search_timer.stop()
        start = time.perf_counter()
        dialog._do_preview()
        # A real event loop: a busy one would fight the search thread for the interpreter and make the Studio look slower.
        loop, look = QEventLoop(), QTimer()
        look.timeout.connect(lambda: None if dialog._search_pending else loop.quit())
        look.start(1)
        loop.exec()
        return (time.perf_counter() - start) * 1000

    out["dialog_first_ms"] = round(ask("没有这种东西吧"), 1)
    asked, found = [], {}
    for needle in needles:
        asked.append(ask(needle))
        found[needle] = len({hit.cue_id for hit in dialog._preview_hits})
        if sum(asked) > 25_000:
            break
    out["dialog_ms"] = spread(asked)
    live = page.session.project
    out["text_key_ms"] = spread([timed(lambda: text_key(live, mode=dialog.text_targets.mode_value(), tracks=dialog.text_targets.tracks()))[0] for _ in range(3)])
    dialog.close()
    page.close_page()
    app.processEvents()
    return out, found


if __name__ == "__main__":
    folder, count = Path(sys.argv[1]), sys.argv[2]
    print(json.dumps({count: dict(zip(("times", "captions_found"), measure(folder, int(count))))}, ensure_ascii=False, indent=1), flush=True)
    os._exit(0)
