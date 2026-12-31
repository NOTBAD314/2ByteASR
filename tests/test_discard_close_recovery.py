import threading
import time
from unittest.mock import MagicMock

import pytest


@pytest.mark.parametrize('discard', [True, False])
def test_close_recovery_matches_discard(tmp_path, discard):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QUndoStack, QUndoCommand
    app=QApplication.instance() or QApplication([])
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard, DirtyGuardChoice
    from twobyteasr.studio import studio_ui
    from twobyteasr.app.application_settings import effective_recovery_policy
    base=tmp_path
    project=sp.SubtitleProject(media=sp.StudioMedia(path='x.mp4',duration_ms=60000), cues=[sp.StudioCue('c0',0,1000,'原文')], speakers=[sp.StudioSpeaker('S00','A')])
    path=sp.save_project(project, base/'p.2byteproj'); time.sleep(.05)
    project=sp.load_project(path)
    page=MagicMock(name='page'); page.project=project; page.project_path=path
    page.undo_stack=QUndoStack(); page.undo_stack.setClean()
    class Edit(QUndoCommand):
        def redo(s): project.cues[0].text='用户不要的修改'
    page.undo_stack.push(Edit())
    page._recovered_autosave_pending=False; page._canvas_editor=None; page._draft_recovery=None; page._persistence_queue=None
    # Model an idle page. An unset MagicMock attribute simulates a live
    # style drag, which correctly prevents any persistence capture.
    page._scrub_active = False
    page._caption_split_session=None; page._close_requested=False; page._revision_store=StudioRevisionStore(project)
    page._autosave_generation=3; page._autosave_session_id='abc'; page._autosave_thread=None; page._autosave_write_lock=threading.Lock()
    page._analysis_workers=(); page._retired_caption_threads=[]; page._waveform_threads=(); page._caption_playback_cache=None; page._advanced_preview_thread=None
    page._ai_provider_probe_generation=0; page.last_close_profile={}; page._event_filter_installed=False; page._focus_signal_connected=False; page._native_key_filter=None
    if discard:
        assert ProjectDirtyGuard(page).confirm('退出应用', choice_provider=lambda _: DirtyGuardChoice.DISCARD)
    studio_ui.SubtitleStudioPage.begin_close_page(page)
    page._close_thread.join(5)
    assert not page._close_thread.is_alive()
    found = sp.recoverable_autosave(path)
    if discard:
        assert found is None
        assert sp.load_project(path).cues[0].text == '原文'
    else:
        assert sp.load_project(found).cues[0].text == '用户不要的修改'

def test_recovery_survives_abrupt_exit(tmp_path):
    import subprocess
    import sys
    from twobyteasr.projects import studio_project as sp
    path = tmp_path / "abrupt.2byteproj"
    script = """
import os, sys
from twobyteasr.projects import studio_project as sp
p = sp.SubtitleProject(media=sp.StudioMedia(path='a.mp4', duration_ms=2000),
                       cues=[sp.StudioCue('c', 0, 1000, 'before')])
sp.save_project(p, sys.argv[1])
p.cues[0].text = 'after'
sp.save_autosave(p, sys.argv[1])
os._exit(23)
"""
    assert subprocess.run([sys.executable, "-c", script, str(path)], timeout=15).returncode == 23
    found = sp.recoverable_autosave(path)
    assert found and sp.load_project(found).cues[0].text == 'after'
