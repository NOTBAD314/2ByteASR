"""Does 批量替换 in today's Studio leave locked captions alone? Runs the real page and dialog, offscreen, on a project of its own.

    python native/subtitle_search/evidence/studio_locks.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
work = Path(tempfile.mkdtemp(prefix="studio-locks-"))
os.environ.update(QT_QPA_PLATFORM="offscreen", TWOBYTEASR_TEST_ROOT=str(work / "profile"))
from twobyteasr.test_isolation import install

install()
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio.studio_find_replace import FindReplaceDialog
from twobyteasr.studio.studio_ui import SubtitleStudioPage

app = QApplication.instance() or QApplication([])
cases = {"free": "S01", "cue_locked": "S01", "track_locked": "S02", "confirmed": "S01", "manual": "S01"}
project = SubtitleProject(
    media=StudioMedia(path=str(work / "video.mp4"), duration_ms=60_000),
    cues=[StudioCue(name, i * 3000, i * 3000 + 1500, "迪莫来了", speaker_id=who) for i, (name, who) in enumerate(cases.items())],
    studio_state={"locked_cue_ids": ["cue_locked"], "locked_speakers": ["S02"], "review_confirmations": {"confirmed": True},
                  "manual_caption_text": {"manual": "迪莫来了"}},
)
page = SubtitleStudioPage()
page.open_project(save_project(project, work / "studio.2byteproj"))
app.processEvents()
dialog = FindReplaceDialog(page, page)
dialog.show()
dialog.find_edit.setText("迪莫")
dialog.replace_edit.setText("迪摩")
dialog._search_timer.stop()
dialog._do_preview()
end = time.monotonic() + 10
while dialog._search_pending and time.monotonic() < end:
    QTest.qWait(10)
offered = sorted({hit.cue_id for hit in dialog._checked_hits()})
dialog._do_apply_preview()
while page.session.undo_stack.count() == 0 and time.monotonic() < end:
    QTest.qWait(10)
state = page.session.project.studio_state
print(json.dumps({
    "skip_locked_on": dialog.lock_box.isChecked(), "locked_speakers_in_project": list(state.get("locked_speakers", ())),
    "offered_and_ticked": offered, "text_after": {cue.id: cue.text for cue in page.session.project.cues},
}, ensure_ascii=False, indent=1))
dialog.close()
page.close_page()
app.processEvents()
os._exit(0)
