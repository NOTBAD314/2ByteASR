import time
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QWidget, QListWidget, QDialog, QPushButton
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_edit_assembly import StudioEditAssemblyMixin
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
from twobyteasr.timeline.studio_edit_sequence import sequence_of


def test_worker_bin_and_text_preview(monkeypatch):
    from twobyteasr.studio import highlight_workflow
    app = QApplication.instance() or QApplication([])
    assert app.platformName()=='offscreen'
    class Page(QWidget, StudioEditAssemblyMixin):
        def _schedule_danmaku_discovery(self):
            pass

        def _sequence_changed(self, *args, **kw):
            pass

        def _reload_edit_playback(self):
            pass

        def _present_whole_timeline(self, position):
            self.position = position

        def _highlights_failed(self, message, request=None):
            self.error = message

    page = Page()
    page.video = SimpleNamespace(set_paused=lambda paused:None)
    page._sync_play_button = lambda paused:None
    page.error = ''
    page.project = p = SubtitleProject(media=StudioMedia(path='fixture.mp4', duration_ms=90000),
        cues=[StudioCue(str(i), 20000+i*2500, 22200+i*2500, text) for i,text in enumerate(
            ['我以為這道門是出口。','結果門後是售票口。','還得再買一張票。'])])
    p.validate()
    page.undo_stack = QUndoStack(page)
    page.session = SimpleNamespace(generation=1)
    page.runtime_settings = {}
    page.timeline = SimpleNamespace(update=lambda:None, locked_speakers=())
    from PySide6.QtWidgets import QLabel
    page.save_state = QLabel()
    panel = page.highlight_panel = HighlightAssistantPanel(deferred=True)
    page._refresh_danmaku_status()
    panel.ensure_controls()
    panel.set_tool('clips')
    panel.resize(480,900)
    panel.show()
    panel.analyze_requested.connect(page._analyze_highlights)
    panel.analyze_button.click()
    end = time.monotonic()+10
    while time.monotonic()<end and getattr(page,'_analysis_workers',None):
        app.processEvents()
        time.sleep(.01)
    app.processEvents()
    print('status', panel.progress_label.text(), page.error, len(page._analysis_workers),
          p.studio_state.get('highlight_analysis'), len(sequence_of(p).clip_candidates))
    assert not page._analysis_workers
    assert not page.error
    assert panel.results.count()==1 and panel.local_hint.isVisible(), panel.status.text()
    # 2026-12-31 (user: too many words, too small): above the cards only what the user has to know; what was
    # counted is in 分析设置.
    assert panel.local_hint.text() == 'AI 暂不可用，已保留本地建议。'
    assert '字幕 3' in panel.analysis_source.text() and '无源波形' in panel.analysis_source.text()
    assert sequence_of(p).clip_candidates[0].clip_range==(20000,27200)
    preview = []
    monkeypatch.setattr(highlight_workflow, 'open_source_preview',
                        lambda page,c,a,b,play,**kw: preview.append((a,b,play)))
    panel._story_action.trigger()
    app.processEvents()
    planner = page.findChild(QDialog)
    assert planner
    transcript, result = planner.findChildren(QListWidget)
    for i in (0,2):
        transcript.item(i).setSelected(True)
    def click(prefix):
        next(b for b in planner.findChildren(QPushButton) if b.text().startswith(prefix)).click()
    click('按选中')
    assert result.count()==2
    click('预览')
    assert preview==[(20000,22200,True)] and sequence_of(p).is_identity()
    click('生成以上')
    assert len(sequence_of(p).segments)==2
    page.undo_stack.undo()
    assert sequence_of(p).is_identity()
    print('preview request',preview,'single undo identity',sequence_of(p).is_identity())
    planner.close()
    panel.close()
    page.close()
