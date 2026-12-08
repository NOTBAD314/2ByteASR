import base64
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from twobyteasr.recognition import visual_context as vc, visual_ocr as ocr, visual_ocr_runtime as ocr_runtime
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack


@pytest.fixture(autouse=True)
def rapidocr_not_offered(monkeypatch):
    """The first-use download question is a blocking dialog; tests that want it set the status themselves."""
    monkeypatch.setattr(ocr_runtime, 'status', lambda: 'unsupported')


class FakeOcr:
    cache_id = 'fixture1'
    name = 'fixture'
    languages = ('zh',)

    def __init__(self):
        self.seen = []
        self.closed = False

    def recognize(self, path, cancel):
        self.seen.append(path.name)
        return (ocr.OcrLine('装 备 ： 月 影 剑', .91),)

    def close(self):
        self.closed = True


def decoder(source, begin, end, step, directory, cancel):
    for stamp, color in ((0, 'black'), (500, 'black'), (1000, 'white')):
        path = directory/f'{stamp}.jpg'
        Image.new('RGB', (240, 135), color).save(path)
        yield begin+stamp, path


def test_diff_detects_changed_hud_on_static_scene():
    image = Image.new('RGB', (640, 360), 'black')
    previous = ocr.signature(image)
    ImageDraw.Draw(image).rectangle((20, 20, 49, 32), fill='white')
    assert not ocr.same_frame(previous, ocr.signature(image))


def test_source_cache_dedupe_invalidation_and_cancellation(tmp_path):
    source, cache = tmp_path/'source.mp4', tmp_path/'cache'
    source.write_bytes(b'fixture')
    backend = FakeOcr()
    def scan(**kwargs):
        return ocr.scan_video(source, 0, 1500, step_ms=500, cache=cache, backend=backend, **kwargs)
    first = scan(decoder=decoder)
    assert backend.closed and len(backend.seen) == 2 and first.samples == 3
    assert [(row.at_ms, row.last_ms) for row in first.frames] == [(0, 500), (1000, 1000)]
    assert all(Path(row.thumbnail).is_file() for row in first.frames)
    assert scan(decoder=lambda *_: pytest.fail('decoded cached clip')).cached
    Path(first.frames[0].thumbnail).unlink()
    assert not scan(decoder=decoder).cached
    source.write_bytes(b'new source')
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ocr.ScanCancelled):
        scan(decoder=decoder, cancel=cancel)
    assert not ocr.load_cached(cache, ocr.scan_identity(source, 0, 1500, 500, backend))


def project_for(path):
    project = SubtitleProject(media=StudioMedia(str(path), duration_ms=4000),
              cues=[StudioCue('line-a', 80, 1400, '拿到月影箭了'), StudioCue('line-b', 2000, 3400, '遇见白晓月了')],
              render_settings={'_cue_domain': 'timeline'})
    project.media_pool = [MediaAsset('file', str(path), duration_ms=4000)]
    project.video_tracks = [VideoTrack('V1', '主画面', clips=[VideoClip('c1', 'file', 0, 4000, 0, 4000)])]
    return project


def test_edited_timeline_topmost_speed_gaps_and_repeats(tmp_path):
    project = project_for(tmp_path/'base')
    project.media_pool.append(MediaAsset('cut', 'b.mp4', duration_ms=12000))
    project.video_tracks.append(VideoTrack('V2', 'top', z_index=1, clips=[VideoClip('fast','cut',6000,8000,1000,2000,2),
                                                                          VideoClip('repeat','cut',6000,7000,5000,6000)]))
    spans = vc.picture_spans(project)
    assert [(part.start, part.end, part.source_in, part.source_out) for part in spans] == [
        (0,1000,0,1000), (1000,2000,6000,8000), (2000,4000,2000,4000), (5000,6000,6000,7000)]
    assert vc.region(spans, 4100, 4900) == ()
    assert vc.region(spans, 1100, 1950)[0].source_in == 6200
    record = ocr.ScanResult((ocr.FrameRecord(6500,6800,'a.jpg',()),),1,'test',())
    assert [(vc.projected_frames(record, span)[0].time_ms) for span in (spans[1],spans[3])] == [1250,5500]
    project.video_tracks[-1].enabled = False
    assert len(vc.picture_spans(project)) == 1


def index_for(project, path='thumb.jpg'):
    span = vc.picture_spans(project)[0]
    return vc.FrameIndex([vc.EvidenceFrame(span, 0, 1200, str(path), (ocr.OcrLine('装 备 ： 月 影 剑'),)),
                          vc.EvidenceFrame(span, 2000, 3200, str(path), (ocr.OcrLine('角色：白小月'),))])


def test_local_name_evidence_search_and_reject_ambiguous_or_distant(tmp_path):
    project = project_for(tmp_path/'base')
    index = index_for(project)
    cues = vc.snapshots(project)
    suggestions = vc.local_suggestions(index, cues)
    assert [(row.cue.id,row.original,row.replacement,row.source) for row in suggestions] == [
        ('line-a','拿到月影箭了','拿到月影剑了','local_ocr'), ('line-b','遇见白晓月了','遇见白小月了','local_ocr')]
    assert suggestions[0].evidence_time_ms == 0 and suggestions[1].thumbnail_path.endswith('thumb.jpg')
    assert tuple(index.search('月影')) == index.frames[:1]
    assert len(vc.term_candidates(index)) == 2
    assert not vc.local_suggestions(index, [replace(cues[0], start_ms=2600,end_ms=3200)])
    ambiguous = replace(index.frames[0], lines=index.frames[0].lines+(ocr.OcrLine('武器：月影鉴'),))
    assert not vc.local_suggestions(vc.FrameIndex([ambiguous]), cues[:1])


def test_cloud_json_is_data_and_must_cite_in_scope_evidence(tmp_path):
    project = project_for(tmp_path/'base')
    frames, cues = index_for(project).frames, vc.snapshots(project)
    scope = vc.cloud_scope(frames, cues)
    assert 'line-a' not in scope.prompt() and 'C01' in scope.prompt() and '月影箭' in scope.prompt()
    row = dict(frame='F01', cue='C01', before='月影箭', after='月影剑', evidence='装备：月影剑', confidence=.92)
    corrections, hints = vc.cloud_results(json.dumps(dict(corrections=[row, row, dict(row, cue='C99'),
        dict(row, evidence='无关文本'), dict(row, frame='F02'), dict(row, confidence=2), dict(row, before='没说过')],
        scenes=[dict(frame='F02',kind='高光',summary='角色登场'),dict(frame='F99',kind='动作',summary='跳过')])), scope)
    assert len(corrections) == 1 and corrections[0].source == 'nex-n2.6' and corrections[0].cue == cues[0]
    assert len(hints) == 1 and hints[0].frame == frames[1]
    with pytest.raises(ValueError):
        vc.cloud_results('no JSON', scope)


def test_repeated_clip_does_not_inflate_term_frequency(tmp_path):
    span = vc.picture_spans(project_for(tmp_path/'base'))[0]
    frame = vc.EvidenceFrame(span, 0, 2500, 'x', (ocr.OcrLine('Moon Gate'),))
    other = replace(frame, span=replace(span, start=5000,end=9000), time_ms=5000,last_ms=7500)
    assert vc.term_candidates(vc.FrameIndex([frame, other])) == []
    assert vc.term_candidates(vc.FrameIndex([frame, replace(other, time_ms=5500)]))[0].observations == 2


def test_offline_overlay_cannot_expose_unrelated_underlying_footage(tmp_path):
    project = project_for(tmp_path/'base')
    project.media_pool.append(MediaAsset('offline', 'missing.mp4', offline=True, duration_ms=1500))
    project.video_tracks.append(VideoTrack('V2', 'overlay', z_index=1,
        clips=[VideoClip('above', 'offline', 0, 1500, 1000, 2500)]))
    assert [(span.start, span.end) for span in vc.picture_spans(project)] == [(0, 1000), (2500, 4000)]


@pytest.fixture
def studio(tmp_path):
    from PySide6.QtWidgets import QApplication, QMenu
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    project = project_for(tmp_path/'visual.mp4')
    page.project = project
    page.project_path = tmp_path/'visual.2byteproj'
    page._cue_lookup = {cue.id: cue for cue in project.cues}
    page._manual_text_baselines = {cue.id: cue.text for cue in project.cues}
    page.cue_model.set_project(project)
    page.timeline.set_project(project)
    page._populate_speakers()
    page.undo_stack.clear()
    page.undo_stack.setClean()
    menu = page.findChild(QMenu, 'cueAiMenu')
    menu.aboutToShow.emit()
    try:
        yield page
    finally:
        panel = getattr(page, '_visual_context_panel', None)
        if panel:
            panel.close()
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def wait_panel(panel, timeout=10):
    from PySide6.QtWidgets import QApplication
    deadline = time.monotonic()+timeout
    while panel.stop is not None and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)
    assert panel.stop is None, panel.status.text()


def with_thumbnail(project, tmp_path):
    path = tmp_path/'evidence.jpg'
    Image.new('RGB', (200, 110), '#343a60').save(path)
    return index_for(project, path)


def texts(page):
    return tuple(cue.text for cue in page.project.cues)


def test_studio_menu_search_batch_undo_and_restore(studio, tmp_path, monkeypatch):
    index = with_thumbnail(studio.project, tmp_path)
    calls, seeks = [], []
    def scan(spans, cache, step, backend, cancel, progress, *, cache_only):
        calls.append((spans[0].start, spans[-1].end, cache_only))
        return index, '本地缓存' if cache_only else '本地结果'
    monkeypatch.setattr(vc, 'scan_region', scan)
    monkeypatch.setattr(studio, '_seek', seeks.append)
    assert all(action.isEnabled() for action in (studio.ai_visual_ocr_action, studio.ai_visual_nex_action,
                                                 studio.ai_visual_search_action))
    studio.ai_visual_ocr_action.trigger()
    panel = studio._visual_context_panel
    before = texts(studio)
    panel.scope_box.setCurrentIndex(1)
    panel.scan.click()
    wait_panel(panel)
    assert calls == [(0, 4000, False)] and len(panel.local) == 2, panel.status.text()
    studio.ai_visual_search_action.trigger()
    assert studio._visual_context_panel is panel
    panel.query.setText('白 小 月')
    assert panel.lists[0].count() == 1
    panel.lists[0].setCurrentRow(0)
    assert not panel.image.pixmap().isNull()
    panel.jump.click()
    assert seeks == [2.0] and texts(studio) == before and studio.undo_stack.isClean()
    panel.query.clear()
    panel.tabs.setCurrentIndex(1)
    panel.lists[1].selectAll()
    panel.adopt.click()
    assert texts(studio) == ('拿到月影剑了', '遇见白小月了') and studio.undo_stack.count() == 1
    studio.undo_stack.undo()
    assert texts(studio) == before
    studio.undo_stack.redo()
    assert texts(studio)[1] == '遇见白小月了'
    panel.close()
    studio.ai_visual_search_action.trigger()
    restored = studio._visual_context_panel
    wait_panel(restored)
    assert calls[-1] == (0, 4000, True) and restored.index.frames == index.frames


def test_evidence_layout_toolbar_card_columns_select_all_and_counts(studio, tmp_path, monkeypatch):
    """2026-12-08 (user, draft A): no settings column; one row of buttons, picture text as two
    columns of cards with the text under each frame, large action buttons."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QListView
    index = with_thumbnail(studio.project, tmp_path)
    gate = threading.Event()
    def scan(spans, cache, step, backend, cancel, progress, *, cache_only):
        gate.wait(5)
        return index, '本地结果'
    monkeypatch.setattr(vc, 'scan_region', scan)
    studio.ai_visual_ocr_action.trigger()
    panel = studio._visual_context_panel
    gate.set(); wait_panel(panel); gate.clear()
    assert not hasattr(panel, 'setup_panel') and not hasattr(panel, 'sections')
    assert not panel.run_card.isVisibleTo(panel) and panel.scan.isVisibleTo(panel)
    assert panel.scope_chip.text().startswith('局部  ') and panel.step_chip.text() == '每 2 秒  ▾'
    panel.step.setValue(.5)
    panel.scope_box.setCurrentIndex(1)
    assert panel.scope_chip.text() == '整个时间轴  ▾' and panel.step_chip.text() == '每 0.5 秒  ▾'
    assert panel.scope_chip.menu() and panel.engine_chip.menu() and panel.nex_chip.menu()
    assert 'RapidOCR' in panel.engine_chip.toolTip()
    panel.backend.setCurrentIndex(1)
    assert 'Windows OCR' in panel.scan.toolTip()
    panel.backend.setCurrentIndex(0)
    panel.scan.click()
    assert panel.run_card.isVisibleTo(panel) and panel.cancel.isEnabled() and not panel.scan.isVisibleTo(panel)
    assert '本地' in panel.run_label.text() and not panel.scan.isEnabled() and not panel.scope_chip.isEnabled()
    gate.set(); wait_panel(panel)
    assert not panel.run_card.isVisibleTo(panel) and panel.scan.isEnabled() and panel.scan.isVisibleTo(panel)
    assert panel.tabs.tabText(0) == f'画面文字  {len(index.frames)}' and panel.tabs.tabText(1).startswith('字幕建议  ')
    cards = panel.lists[0]
    assert cards.flow() == QListView.Flow.LeftToRight and cards.isWrapping() and cards.count() >= 2
    panel.show(); QApplication.processEvents()
    first, second = (cards.visualItemRect(cards.item(number)) for number in (0, 1))
    assert first.y() == second.y() and second.x() >= first.right(), (first, second, cards.viewport().width())
    assert first.height() > first.width() * 9 / 16                       # the frame, then a line of text under it
    assert cards.item(0).toolTip() == index.frames[0].text
    assert min(button.minimumSizeHint().height() for button in (panel.adopt, panel.jump, panel.capture)) >= 40
    assert panel.scan.sizeHint().height() >= 40
    cards.setCurrentRow(0)
    assert panel.detail.text() == '\n'.join(line.text for line in index.frames[0].lines)
    assert panel.detail_meta.text().endswith(ui_clock(index.frames[0].time_ms)) and panel.jump.isEnabled()
    panel.tabs.setCurrentIndex(1)
    assert panel.pages.currentWidget() is panel.lists[1]
    total = panel.lists[1].count()
    assert total and panel.selected_count.text() == f'已选 0 / {total}'
    panel.select_all.click()
    assert len(panel.lists[1].selectedItems()) == total and panel.adopt.isEnabled()
    assert panel.selected_count.text() == f'已选 {total} / {total}' and panel.select_all.isChecked()
    panel.select_all.click()
    assert not panel.lists[1].selectedItems() and not panel.adopt.isEnabled()
    panel.close(); QApplication.processEvents()


def ui_clock(ms):
    from twobyteasr.studio.visual_context_ui import clock
    return clock(ms)


def test_manual_locked_conflicting_stale_and_missing_evidence_never_write(studio, tmp_path):
    from twobyteasr.studio.visual_context_ui import adopt_selected
    project = studio.project
    index = with_thumbnail(project, tmp_path)
    first, second = vc.local_suggestions(index, vc.snapshots(project))
    before = texts(studio)
    project.studio_state['locked_cue_ids'] = [second.cue.id]
    project.studio_state['manual_caption_text'] = {first.cue.id: first.original}
    assert adopt_selected(studio, project, [first, second]) == 0
    project.studio_state['manual_caption_text'] = {}
    assert adopt_selected(studio, project, [first, replace(first, replacement='另一个候选')]) == 0
    assert adopt_selected(studio, project, [replace(first, cue=replace(first.cue, start_ms=85))]) == 0
    project.cues[0].text += '人工修改'
    assert adopt_selected(studio, project, [first]) == 0
    project.cues[0].text = before[0]
    Path(first.thumbnail_path).unlink()
    assert adopt_selected(studio, project, [first]) == 0
    assert texts(studio) == before and studio.undo_stack.count() == 0


def test_cloud_consent_destination_fence_and_review_only(studio, tmp_path, monkeypatch):
    from twobyteasr.providers import ai_providers, nex_multimodal as nex
    from twobyteasr.studio import visual_context_ui as ui
    anchors = vc.cloud_scope(with_thumbnail(studio.project, tmp_path).frames, vc.snapshots(studio.project))
    request = nex.PreparedRequest(b'{}', 'sheet')
    sent, keys = [], []
    settings = {'models': {'qwen_asr_api_provider': 'mosi_moss_pro', 'qwen_asr_api_url': 'https://fixture.invalid/v1'}}
    monkeypatch.setattr(vc, 'prepare_cloud', lambda *args: (anchors, request))
    monkeypatch.setattr(ui, '_settings', lambda: settings)
    class Client:
        def complete(self, prepared):
            sent.append(prepared)
            return json.dumps({'scenes': [{'frame':'F02','kind':'笑点','summary':'遇见角色'}], 'corrections': [
                dict(frame='F01', cue='C01', before='月影箭', after='月影剑', evidence='装备：月影剑', confidence=.93)]})
    def client(configuration):
        keys.append(ai_providers.nex_visual_base(configuration))
        return Client()
    monkeypatch.setattr(ai_providers, 'nex_visual_client', client)
    studio.ai_visual_nex_action.trigger()
    panel = studio._visual_context_panel
    assert panel.tabs.currentIndex() == 1
    monkeypatch.setattr(panel, '_consent', lambda *args: False)
    panel.deep.click()
    wait_panel(panel)
    assert '未发送' in panel.status.text() and not sent and not keys
    def switch(*args):
        settings['models']['qwen_asr_api_url'] = 'https://different.invalid/v1'
        return True
    monkeypatch.setattr(panel, '_consent', switch)
    panel.deep.click()
    wait_panel(panel)
    assert not sent and not keys and '变化' in panel.status.text()
    before = texts(studio)
    monkeypatch.setattr(panel, '_consent', lambda *args: True)
    panel.deep.click()
    wait_panel(panel)
    assert sent == [request] and len(keys) == len(panel.cloud) == len(panel.hints) == 1, panel.status.text()
    assert texts(studio) == before and studio.undo_stack.count() == 0
    panel.tabs.setCurrentIndex(3)
    panel.query.setText('角色')
    assert panel.lists[3].count() == 1
    panel.lists[3].setCurrentRow(0)
    assert panel.jump.isEnabled() and not panel.adopt.isEnabled()


def test_cancel_scan_and_reject_project_change(studio, tmp_path, monkeypatch):
    index = with_thumbnail(studio.project, tmp_path)
    def scan(spans, cache, step, backend, cancel, progress, **opts):
        assert cancel.wait(3)
        return index, '不应发布'
    monkeypatch.setattr(vc, 'scan_region', scan)
    studio.ai_visual_ocr_action.trigger()
    panel = studio._visual_context_panel
    panel.scan.click()
    panel.cancel.click()
    wait_panel(panel)
    assert '已取消' in panel.status.text() and not panel.index.frames
    monkeypatch.setattr(vc, 'scan_region', lambda *args, **opts: (index, '不应发布'))
    original = studio.project
    panel.scan.click()
    studio.project = project_for(tmp_path/'different.mp4')
    try:
        wait_panel(panel)
        assert '已丢弃' in panel.status.text() and not panel.index.frames
    finally:
        studio.project = original


def test_visual_terms_use_existing_explicit_glossary_gate(studio, tmp_path, monkeypatch):
    import subtitle_core as legacy
    from twobyteasr.glossary import quick_term_capture as capture, quick_term_dialog as dialogs
    from twobyteasr.studio.visual_context_ui import confirm_terms
    terms = vc.term_candidates(with_thumbnail(studio.project, tmp_path))
    monkeypatch.setattr(legacy, 'glossary_catalog', lambda: [{'id':'games','name':'游戏'}])
    receipt = []
    def commit(owner, library, rows):
        receipt.append((owner is legacy, library, [row.target for row in rows]))
        return dict(added=len(rows), skipped=0, library='游戏')
    monkeypatch.setattr(capture, 'commit_candidates', commit)
    monkeypatch.setattr(dialogs.QuickTermCaptureDialog, 'exec', lambda dialog: dialog.reject())
    assert '没有写入' in confirm_terms(studio, studio.project, terms) and not receipt
    monkeypatch.setattr(dialogs.QuickTermCaptureDialog, 'exec', lambda dialog: dialog.panel.commit_button.click())
    before = texts(studio)
    assert '新增 2' in confirm_terms(studio, studio.project, terms)
    assert receipt == [(True, 'games', [term.term for term in terms])] and texts(studio) == before


FAKE_WORKER = """
import json, sys
mode = sys.argv[1]
if mode == 'broken':
    print(json.dumps({'error': 'ImportError: no onnxruntime'}), flush=True)
    raise SystemExit(1)
print('a library wrote this line', flush=True)
print(json.dumps({'ready': True, 'version': '3.10.0'}), flush=True)
for raw in sys.stdin:
    path = json.loads(raw)['path']
    if path.endswith('bad.jpg'):
        print(json.dumps({'error': 'ValueError: not a picture'}), flush=True)
    elif path.endswith('blank.jpg'):
        print(json.dumps({'lines': []}), flush=True)
    else:
        print(json.dumps({'lines': [['月影剑', 0.95], [' ', 0.9]]}, ensure_ascii=False), flush=True)
"""


def test_rapid_ppocrv6_adapter_and_native_fallback(tmp_path, monkeypatch):
    """2026-12-08 (user): RapidOCR 3.x with PP-OCRv6 is the default, read by a worker in its own
    downloaded runtime; Windows OCR is the fallback while that runtime is not there."""
    script = tmp_path/'worker.py'
    script.write_text(FAKE_WORKER, encoding='utf8')
    mode = ['good']
    monkeypatch.setattr(ocr_runtime, 'runtime_python', lambda: sys.executable)
    monkeypatch.setattr(ocr_runtime, 'worker_script', lambda root=None: script)
    monkeypatch.setattr(ocr_runtime, 'release', lambda root=None: '3.10.0')
    real_popen = subprocess.Popen
    monkeypatch.setattr(ocr.subprocess, 'Popen', lambda command, **options: real_popen(
        [command[0], '-X', 'utf8', str(script), mode[0]], **options))
    backend = ocr.select_backend('auto')
    assert isinstance(backend, ocr.RapidOcr) and backend.cache_id == 'rapidocr-3.10.0-ppocrv6-small'
    cancel = threading.Event()
    assert backend.recognize(tmp_path/'img.jpg', cancel) == (ocr.OcrLine('月影剑', .95),)
    assert backend.recognize(tmp_path/'blank.jpg', cancel) == ()           # a frame without text gives no lines
    first = backend.process
    with pytest.raises(ocr.BackendUnavailable, match='not a picture'):
        backend.recognize(tmp_path/'bad.jpg', cancel)
    assert backend.process is first                                         # one worker for the whole scan
    backend.close()
    assert backend.process is None and first.poll() is not None
    mode[0] = 'broken'                                                      # the runtime cannot load its packages
    with pytest.raises(ocr.BackendUnavailable, match='no onnxruntime'):
        ocr.RapidOcr().recognize(tmp_path/'img.jpg', cancel)
    mode[0] = 'good'
    monkeypatch.setattr(ocr_runtime, 'runtime_python', lambda: '')          # not downloaded yet
    assert isinstance(ocr.select_backend('auto'), ocr.WinRTOcr)
    with pytest.raises(ocr.BackendUnavailable, match='还没有下载'):
        ocr.select_backend('rapidocr')
    monkeypatch.setattr(ocr_runtime, 'runtime_python', lambda: sys.executable)
    fallback = FakeOcr()
    monkeypatch.setattr(ocr, 'WinRTOcr', lambda: fallback)
    def fail_first(*args, backend, **kwargs):
        if isinstance(backend, ocr.RapidOcr):
            raise ocr.BackendUnavailable('离线包无法载入')
        return ocr.ScanResult((), 0, backend.name, backend.languages)
    monkeypatch.setattr(ocr, 'scan_video', fail_first)
    spans = vc.picture_spans(project_for(tmp_path/'clip'))
    messages = []
    _, status = vc.scan_region(spans, tmp_path, 500, 'auto', threading.Event(), messages.append)
    assert messages and fallback.name in status
    with pytest.raises(ocr.BackendUnavailable):
        vc.scan_region(spans, tmp_path, 500, 'rapidocr', threading.Event(), messages.append)
    # Reopening the panel still shows an index scanned with Windows OCR before the change, and says so.
    def cached(cache, identity):
        return None if 'rapidocr' in identity[-1] else ocr.ScanResult((), 3, fallback.name, fallback.languages, True)
    monkeypatch.setattr(ocr, 'load_cached', cached)
    monkeypatch.setattr(ocr, 'scan_identity', lambda *args: ['fixture', args[-1].cache_id])
    _, status = vc.scan_region(spans, tmp_path, 500, 'auto', threading.Event(), messages.append, cache_only=True)
    assert '之前用 Windows OCR' in status and ocr.RapidOcr.name in status


def test_evidence_window_rounded_frame_and_default_engine(studio, tmp_path, monkeypatch):
    """2026-12-08 (user): no Windows title bar, and RapidOCR PP-OCRv6 as the default engine."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton
    from twobyteasr.app.rounded_window import SHADOW
    from twobyteasr.studio import visual_context_ui as ui
    index = with_thumbnail(studio.project, tmp_path)
    calls = []
    def scan(spans, cache, step, backend, cancel, progress, *, cache_only):
        calls.append((backend, cache_only))
        return index, '本地结果'
    monkeypatch.setattr(vc, 'scan_region', scan)
    panel = ui.VisualContextDialog(studio, cache=tmp_path/'cache')
    wait_panel(panel)
    assert panel.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert panel.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert panel.windowTitle() == '视觉 OCR 与画面理解'            # the taskbar and Alt+Tab still name it
    assert panel.layout().contentsMargins().left() == SHADOW and panel.chrome.title_areas == [panel.header]
    assert panel.window_buttons.close_button.isVisibleTo(panel) and panel.window_buttons.maximize_button.isVisibleTo(panel)
    assert not any(button.autoDefault() or button.isDefault() for button in panel.findChildren(QPushButton))
    panel.show()
    assert panel.chrome.mask.geometry() == panel.root.geometry() and panel.root.width() == panel.width()-2*SHADOW
    panel.window_buttons.maximize_button.click()
    assert panel.chrome.maximized and panel.layout().contentsMargins().left() == 0
    panel.window_buttons.maximize_button.click()
    assert not panel.chrome.maximized
    assert [(panel.backend.itemText(i), panel.backend.itemData(i)) for i in range(panel.backend.count())] == [
        ('RapidOCR · PP-OCRv6', 'auto'), ('Windows OCR', 'winrt')]
    assert panel.backend.currentData() == 'auto'
    panel.scope_box.setCurrentIndex(1)
    panel.backend.setCurrentIndex(1)
    panel.scan.click()
    wait_panel(panel)
    assert calls == [('winrt', False)] and json.loads(panel.bookmark.read_text(encoding='utf8'))['engines'] == 2
    panel.window_buttons.close_button.click()
    again = ui.VisualContextDialog(studio, cache=tmp_path/'cache')
    wait_panel(again)
    assert again.backend.currentData() == 'winrt' and calls[-1] == ('winrt', True)   # a choice made now is kept
    again.close()
    # An engine remembered before the change (no marker, or the removed 'rapidocr' key) gives way to the default.
    for legacy in ('winrt', 'rapidocr'):
        spec = json.loads(again.bookmark.read_text(encoding='utf8'))
        spec.pop('engines', None)
        again.bookmark.write_text(json.dumps(dict(spec, backend=legacy)), encoding='utf8')
        older = ui.VisualContextDialog(studio, cache=tmp_path/'cache')
        wait_panel(older)
        assert older.backend.currentData() == 'auto' and calls[-1] == ('auto', True)
        assert older.scope_box.currentIndex() == 1                       # the remembered range still applies
        older.close()


def test_rapidocr_is_offered_on_first_use_and_downloaded_only_on_request(studio, tmp_path, monkeypatch):
    """2026-12-08 (user): RapidOCR is not sent with the app; the first scan asks before downloading it."""
    from twobyteasr.app import candy_message
    from twobyteasr.studio import visual_context_ui as ui
    index = with_thumbnail(studio.project, tmp_path)
    calls, asked, installs, answer = [], [], [], ['cancel']
    def scan(spans, cache, step, backend, cancel, progress, *, cache_only):
        calls.append((backend, cache_only))
        return index, '本地结果'
    def ask(parent, **options):
        asked.append(options)
        return answer[0]
    outcome = [None]
    def install(progress, cancel, **options):
        installs.append(cancel())
        progress('正在下载 RapidOCR 识别组件 53 MB / 106 MB', .5)
        if outcome[0] is not None:
            raise outcome[0]
    monkeypatch.setattr(vc, 'scan_region', scan)
    monkeypatch.setattr(candy_message, 'ask_candy', ask)
    monkeypatch.setattr(ocr_runtime, 'status', lambda: 'missing')
    monkeypatch.setattr(ocr_runtime, 'install', install)
    panel = ui.VisualContextDialog(studio, cache=tmp_path/'cache')
    wait_panel(panel)
    assert not asked                                                       # opening the window asks nothing
    panel.scope_box.setCurrentIndex(1)
    panel.scan.click()
    assert len(asked) == 1 and panel.stop is None and not calls and not installs
    assert [choice.value for choice in asked[0]['choices']] == ['download', 'winrt']     # ✕ is 取消
    assert '106 MB' in asked[0]['detail'] and asked[0]['default'] == 'download'
    answer[0] = 'download'
    panel.scan.click()
    assert panel.run_label.text() == '正在下载 RapidOCR，完成后接着扫描'
    wait_panel(panel)
    assert installs == [False] and calls == [('auto', False)]
    outcome[0] = ocr_runtime.InstallCancelled()
    panel.scan.click(); wait_panel(panel)
    assert panel.status.text().startswith('已取消') and len(calls) == 1
    outcome[0] = ocr_runtime.InstallFailed('RapidOCR 识别组件没有准备好：网络不通。')
    panel.scan.click(); wait_panel(panel)
    assert '网络不通' in panel.status.text() and len(calls) == 1
    answer[0] = 'winrt'                                                    # no download: Windows OCR, and it stays chosen
    panel.scan.click(); wait_panel(panel)
    assert panel.backend.currentData() == 'winrt' and calls[-1] == ('winrt', False) and len(installs) == 3
    panel.scan.click(); wait_panel(panel)
    assert len(asked) == 5 and calls[-1] == ('winrt', False)               # Windows OCR never asks
    panel.close()


def test_rapidocr_runtime_list_folder_and_install_progress(tmp_path, monkeypatch):
    """The download list is complete and hashed; install() reports the scripts' progress and their reason."""
    monkeypatch.undo()                                                     # the real status()
    root = Path(ocr_runtime.__file__).resolve().parents[2]
    lock = ocr_runtime.load_lock(root)
    assert lock['packages']['rapidocr']['version'] == '3.10.0' and lock['packages']['onnxruntime']['version'] == '1.23.2'
    for name, item in lock['packages'].items():
        assert item['file'].endswith('.whl') and item['path'].startswith('packages/') and item['path'].endswith(item['file'])
        assert len(item['sha256']) == 64 and int(item['size']) > 0, name
    assert 100 << 20 < ocr_runtime.download_bytes(root) < 130 << 20
    for name in ('requirements-main.txt', 'packaging/macos/requirements-gui.txt', 'packaging/2byteasr_main.spec'):
        text = (root/name).read_text(encoding='utf8').lower()
        assert 'rapidocr' not in text and 'onnxruntime' not in text, name     # not sent with the app
    monkeypatch.setattr(ocr_runtime, 'runtimes_root', lambda: tmp_path/'runtimes')
    monkeypatch.setattr(ocr_runtime, 'install_root', lambda: root)
    folder = ocr_runtime.runtime_folder()
    assert folder.parent == tmp_path/'runtimes'/'ocr' and folder.name.startswith('rapidocr-3.10.0-')
    if os.name != 'nt':
        assert ocr_runtime.status() == 'unsupported'
        return
    assert ocr_runtime.status() == 'missing' and ocr_runtime.runtime_python() == ''

    class Process:
        def __init__(self, lines, code, finish=lambda: None):
            self.stdout, self.code, self.finish = iter(lines), code, finish
        def wait(self):
            self.finish()
            return self.code
        def poll(self):
            return self.code
    started = []
    def popen(lines, code, finish=lambda: None):
        def start(command, **options):
            started.append((command, options['env']))
            return Process([line.encode('utf8')+b'\r\n' for line in lines], code, finish)
        return start
    def complete():
        (folder/'Scripts').mkdir(parents=True)
        (folder/'Scripts'/'python.exe').write_bytes(b'')
        (folder/ocr_runtime.MARKER).write_text('{}', encoding='utf8')
    seen = []
    monkeypatch.setattr(ocr_runtime.subprocess, 'Popen', popen([
        '[2BYTEASR_PHASE] {"phase":"tools_preparing","models":[]}', '[运行库] 复用已验证的基础 Python 3.10.19',
        '[2BYTEASR_PHASE] {"phase": "ocr_downloading"}',
        '[2BYTEASR_RUNTIME_DOWNLOAD] {"package":"PyTorch","phase":"download","downloaded":1,"total":2}',
        '[2BYTEASR_RUNTIME_DOWNLOAD] {"package":"RapidOCR","phase":"download","downloaded":55574528,"total":111149056,"speed":12582912}',
        '[2BYTEASR_PHASE] {"phase": "ocr_installing"}', '[2BYTEASR_PHASE] {"phase": "ocr_checking"}'], 0, complete))
    ocr_runtime.install(lambda text, fraction: seen.append((text, fraction)), preference='mirror')
    assert ('正在下载 RapidOCR 识别组件 53 MB / 106 MB · 12.0 MB/s', .5) in seen
    assert [text for text, _ in seen][-2:] == ['下载完成，正在安装 RapidOCR', '正在检查 RapidOCR 能否识字']
    command, env = started[0]
    assert command[-2:] == ['-Component', 'ocr'] and command[-3].endswith('setup_managed_backend.ps1')
    assert env['2BYTEASR_RUNTIME_ROOT'] == str(tmp_path/'runtimes') and env['2BYTEASR_RUNTIME_SOURCE'] == 'mirror'
    assert ocr_runtime.status() == 'ready' and ocr_runtime.runtime_python() == str(folder/'Scripts'/'python.exe')
    ocr_runtime.install()                                                  # ready: nothing is started
    assert len(started) == 1
    import shutil
    shutil.rmtree(folder)
    monkeypatch.setattr(ocr_runtime.subprocess, 'Popen', popen([
        '[错误] 运行库下载失败：官方来源与国内镜像都没有成功',
        '[2BYTEASR_INSTALL_ERROR] {"phase":"dependencies_installing","message":"子程序退出码 75"}'], 1))
    with pytest.raises(ocr_runtime.InstallFailed, match='国内镜像都没有成功.*Windows OCR'):
        ocr_runtime.install()
    monkeypatch.setattr(ocr_runtime.subprocess, 'Popen', popen(['[2BYTEASR_PHASE] {"phase": "ocr_downloading"}'], 0))
    with pytest.raises(ocr_runtime.InstallCancelled):
        ocr_runtime.install(cancel=lambda: True)


def test_real_media_scope_silent_video_and_keyframes(tmp_path):
    from twobyteasr.providers import nex_multimodal as nex
    try:
        ffmpeg, ffprobe = map(nex.media_tool, ('ffmpeg', 'ffprobe'))
    except RuntimeError as exc:
        pytest.skip(str(exc))
    source = tmp_path/'with-sound.mp4'
    subprocess.run([ffmpeg, '-nostdin', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=10',
        '-f', 'lavfi', '-i', 'sine=frequency=480', '-t', '4', '-threads', '2', '-c:v', 'libx264',
        '-c:a', 'aac', str(source)], check=True, timeout=15, capture_output=True)
    project = project_for(source)
    spans = vc.region(vc.picture_spans(project), 1500, 3000)
    cache = tmp_path/'cache'
    cues = vc.snapshots(project)
    for video in (False, True):
        anchors, prepared = vc.prepare_cloud(spans, cues, cache, video, threading.Event())
        assert anchors.cues == (cues[1],) and all(1500 <= frame.time_ms < 3000 for frame in anchors.frames)
        assert str(source) not in prepared.body.decode() and len(prepared.body) <= nex.MAX_BODY_BYTES
        parts = json.loads(prepared.body)['messages'][0]['content']
        if not video:
            assert prepared.mode == 'sheet' and prepared.frame_times == tuple(frame.time_ms for frame in anchors.frames)
            assert parts[1]['image_url']['url'].startswith('data:image/jpeg;base64,')
        else:
            assert prepared.mode == 'video'
            silent = tmp_path/'selected.mp4'
            silent.write_bytes(base64.b64decode(parts[1]['video_url']['url'].split(',')[1]))
            probe = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'stream=codec_type:format=duration',
                '-of', 'json', str(silent)], check=True, capture_output=True, timeout=10)
            report = json.loads(probe.stdout)
            assert report['streams'] == [{'codec_type':'video'}]
            assert float(report['format']['duration']) == pytest.approx(1.5, abs=.13)


@pytest.mark.skipif(os.getenv('TWOBYTEASR_VISUAL_NATIVE_TEST') != '1', reason='opt-in Windows desktop and installed Chinese/English WinRT OCR packs')
def test_native_visual_workstation(studio, tmp_path):
    from PIL import ImageFont
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.providers.nex_multimodal import media_tool
    app = QApplication.instance()
    assert app.platformName() == 'windows'
    font = ImageFont.truetype(str(Path(os.environ['WINDIR'])/'Fonts'/'msyh.ttc'), 48)
    for number, (name, english) in enumerate((('装备：月影剑', 'MOON SWORD'), ('角色：白小月', 'MOON GATE'))):
        image = Image.new('RGB', (800, 450), '#15283b')
        draw = ImageDraw.Draw(image)
        draw.text((46, 94), name, font=font, fill='white')
        draw.text((46, 213), english, font=font, fill='#99e5dd')
        image.save(tmp_path/f'card-{number}.png')
    source = Path(studio.project.media.path)
    subprocess.run([media_tool('ffmpeg'), '-nostdin', '-v', 'error', '-y', '-framerate', '1/2',
                    '-i', str(tmp_path/'card-%d.png'), '-vf', 'fps=10', '-t', '4', '-threads', '2',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(source)], check=True, capture_output=True, timeout=15)
    capture = Path(os.getenv('TWOBYTEASR_VISUAL_CAPTURE_DIR') or tmp_path)
    studio.resize(1260, 800)
    studio.show()
    studio.ai_visual_ocr_action.trigger()
    panel = studio._visual_context_panel
    panel.scope_box.setCurrentIndex(1)
    panel.step.setValue(.5)
    panel.backend.setCurrentIndex(panel.backend.findData('winrt'))
    panel.scan.click()
    wait_panel(panel, 25)
    assert len(panel.index.frames) == 2 and len(panel.local) == 2, panel.status.text()
    first, second = panel.index.frames
    assert first.time_ms == 0 and second.time_ms == 2000
    assert 'moonsword' in ocr.normalized(first.text) and '白小月' in ocr.normalized(second.text)
    before = texts(studio)
    panel.query.setText('MOON GATE')
    assert panel.lists[0].count() == 1
    panel.lists[0].setCurrentRow(0)
    panel.jump.click()
    assert studio.timeline.playhead_ms == 2000 and texts(studio) == before
    def capture_state(name):
        QTest.qWait(150)
        assert not panel.image.pixmap().isNull()
        image = panel.screen().grabWindow(int(panel.winId()))
        assert not image.isNull() and image.save(str(capture/(name+'.png')))
    capture_state('visual-search')
    panel.query.clear()
    panel.tabs.setCurrentIndex(1)
    panel.lists[1].setCurrentRow(0)
    capture_state('visual-suggestion')
    panel.lists[1].selectAll()
    panel.adopt.click()
    assert texts(studio) == ('拿到月影剑了', '遇见白小月了') and studio.undo_stack.count() == 1
    studio.undo_stack.undo()
    assert texts(studio) == before
    panel.close()
    start = time.monotonic()
    studio.ai_visual_search_action.trigger()
    restored = studio._visual_context_panel
    wait_panel(restored)
    assert '1/1 段命中缓存' in restored.status.text() and len(restored.index.frames) == 2
    print(f'{app.platformName()}; {restored.status.text()}; 重开 {(time.monotonic()-start)*1000:.0f} ms; '
          f'搜帧 {studio.timeline.playhead_ms} ms; 2 条采纳、一步撤销')


def test_result_rows_mark_changed_characters_and_confidence(studio, tmp_path, monkeypatch):
    """2026-12-03 (design A): result rows are cards; the detail shows a confidence bar."""
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.visual_context_ui import _EvidenceRows, changed_spans
    assert changed_spans('拿到月影箭了', '拿到月影剑了') == ({4}, {4})
    assert changed_spans('遇见白晓月了', '遇见白小月了') == ({3}, {3})
    # Long OCR text: two whole lines at most, the second ends with an ellipsis (real window 2026-12-03).
    from PySide6.QtGui import QFontMetrics
    metrics = QFontMetrics(QApplication.font())
    lines = _EvidenceRows.whole_lines(metrics, '服雪天困了可失智觉要自退了' * 12, 200)
    assert len(lines) == 2 and lines[1].endswith('…') and all(metrics.horizontalAdvance(x) <= 200 for x in lines)
    assert _EvidenceRows.whole_lines(metrics, '短句', 200) == ['短句']
    index = with_thumbnail(studio.project, tmp_path)
    monkeypatch.setattr(vc, 'scan_region', lambda *a, **k: (index, '本地结果'))
    studio.ai_visual_ocr_action.trigger()
    panel = studio._visual_context_panel
    panel.scan.click(); wait_panel(panel)
    assert all(isinstance(panel.lists[tab].itemDelegate(), _EvidenceRows) for tab in (0, 1))
    panel.tabs.setCurrentIndex(1)
    entries = panel.lists[1]
    assert entries.sizeHintForRow(0) >= 70
    # A click on the box toggles that row and keeps the others.
    entries.item(0).setSelected(True)
    delegate, rect = entries.itemDelegate(), entries.visualItemRect(entries.item(1))
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    QTest.mouseClick(entries.viewport(), Qt.MouseButton.LeftButton, pos=delegate.box_rect(rect.adjusted(2, 2, -2, -2)).center())
    QApplication.processEvents()
    assert len(entries.selectedItems()) == 2
    row = entries.selectedItems()[0].data(Qt.ItemDataRole.UserRole)
    assert panel.confidence_row.isVisibleTo(panel) and panel.confidence_bar.value() == round(row.confidence * 100)
    panel.close(); QApplication.processEvents()
