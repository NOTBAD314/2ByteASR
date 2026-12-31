"""Observe actual Studio routing while substituting only the local model call."""
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.project_range import set_range
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.studio import studio_reasr_batch as batch
from twobyteasr.studio.studio_reasr import LocalReASRResult
from twobyteasr.studio.studio_task_progress import SubtitleTask


class BatchPage(QWidget):
    reasr_ready_signal = Signal(object)

    def _new_subtitle_task(self, kind, targets):
        task = SubtitleTask(kind, tuple(c.id for c in targets))
        task.project = self.project
        self._subtitle_tasks = {task.task_id: task}
        return task

    def _refresh_subtitle_task_entry(self):
        pass

    def show_subtitle_tasks(self):
        pass


@pytest.mark.parametrize('mode,expected', [
    ('prefer', [('a', True), ('b', True)]),
    ('auto', [('a', True), ('b', False)]),
    ('range', [('b', False)]),
])
def test_suggestions_only(monkeypatch, mode, expected):
    app = QApplication.instance() or QApplication([])
    page = BatchPage()
    page.runtime_settings = {'models': {'qwen_asr_backend': 'local'}}
    page.project = SubtitleProject(StudioMedia('fixture.mp4', duration_ms=7000),
                                   cues=[StudioCue(k, i * 2000, i * 2000 + 1500, k) for i, k in enumerate('abc')])
    project = page.project
    project.validate()
    set_range(project, 1300, 5500)
    project.render_settings['_cue_domain'] = 'timeline'
    project.studio_state['sound_event_notes'] = [
        dict(id='1', kind='music', start_ms=0, end_ms=750, confirmed=True),
        dict(id='2', kind='music', start_ms=2000, end_ms=3400, confirmed=False)]
    project.studio_state['review_confirmations'] = {'c': True}
    page.timeline = SimpleNamespace(locked_speakers=set())
    page._revision_store = StudioRevisionStore(project)
    page.reasr_ready_signal.connect(lambda event: batch.receive(page, event))
    sent = []

    def model(_snapshot, cue_id, _settings, _ffmpeg, **options):
        sent.append((cue_id, options['enhance_voice']))
        return LocalReASRResult(cue_id, cue_id, cue_id, 'suggestion', (), 'suggestion', 'stub')

    monkeypatch.setattr('twobyteasr.media.vocal_enhancement.assets_present', lambda: True)
    monkeypatch.setattr(batch, 'run_local_reasr', model)
    try:
        if mode == 'range':
            assert batch.start_in_out(page)
        else:
            assert batch.start(page, ['a', 'b', 'c'], voice_mode=mode)
        task = page._reasr_task
        deadline = time.monotonic() + 5
        while task.ended is None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.005)
        assert task.ended is not None
        assert sent == expected
        assert {key: row['status'] for key, row in task.rows.items()} == {key: 'suggestion' for key, _ in expected}
        assert [cue.text for cue in project.cues] == list('abc')
    finally:
        page.close()


def test_optimization_opens_the_actual_tool_drawer():
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.project = SubtitleProject(StudioMedia('fixture.mp4', duration_ms=1000),
                                       cues=[StudioCue('a', 100, 500, 'text')])
        page.project.validate()
        page.select_cue('a')
        page.context_drawer.setCurrentIndex(1)
        page.cue_ai_button.click()
        assert page.source_tabs.currentWidget() == page.ai_actions_page
        assert page.ai_actions_page.run('design')
        app.processEvents()
        assert page.context_drawer.currentIndex() == 0
        assert page._picked_tool_page == 0
        assert page.project.cues[0].text == 'text'
    finally:
        page.close_page()
        page.close()
