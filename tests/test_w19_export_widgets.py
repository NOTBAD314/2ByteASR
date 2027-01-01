"""Visible settings first, including early actions, release and repeated progress paints."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings, Signal
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.exports import studio_export_ui
from twobyteasr.exports.export_running_page import PercentLabel, SegmentedProgress
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


class Video(QWidget):
    position_changed = Signal(float)
    playback_state_changed = Signal(bool)


@pytest.fixture
def workspace(app, tmp_path, monkeypatch):
    from twobyteasr.projects import unified_document
    settings = QSettings(str(tmp_path/'test.ini'), QSettings.IniFormat)
    monkeypatch.setattr(studio_export_ui, 'QSettings', lambda *_: settings)
    monkeypatch.setattr(studio_export_ui, 'load_encoder_capabilities',
                        lambda *_: {'available_by_codec': {'h264': ['libx264']}})
    monkeypatch.setattr(unified_document, 'attached', lambda *_: object())
    source = SubtitleProject(media=StudioMedia(str(tmp_path/'video.mp4'), duration_ms=12000, width=1920, height=1080))
    panel = studio_export_ui.StudioExportWorkspace(source, '', tmp_path/'source.2byteproj', preview_widget=Video())
    yield panel
    panel.release_preview()
    panel.deleteLater()
    app.processEvents()


def test_displayed_controls_exist_before_the_encoder_and_never_authorize_early(workspace):
    w = workspace
    assert w.page.pending and w._preflight.pending
    assert w.filename.isEnabled() and w.preview_scrub.maximum() == 12000
    assert not w.export_button.isEnabled() and not w.queue_button.isEnabled()
    assert not hasattr(w, 'encoder') and not hasattr(w, 'audio_delivery') and w.page.subtitles is None
    w.filename.setText('new name')
    w._refresh_encoders({'available_by_codec': {'h264': ['h264_nvenc', 'libx264']}})
    w.page.finish_setup()
    assert not w.page.pending and w.encoder.findData('h264_nvenc') >= 0
    assert w.filename.text() == 'new name' and not w.export_button.isEnabled()
    original = w.encoding_card
    w.page.finish_setup()
    assert w.encoding_card is original and not hasattr(w, 'failure_page')
    w._prepare_running()
    assert hasattr(w, 'processing_title') and not hasattr(w, 'failure_page')
    w._prepare_run_pages()
    assert w.pages.indexOf(w.failure_page) == 3


def test_release_drops_queued_setup_and_never_reattaches_the_preview(workspace):
    w = workspace
    w.release_preview()
    w.page._prepare_picture()
    w.page.finish_setup()
    w._prepare_run_pages()
    assert not hasattr(w, 'encoder') and not hasattr(w, 'exporting_page')


def test_scan_between_both_video_cards_refreshes_the_choices(workspace):
    w = workspace
    w.page._prepare_picture()
    assert w.page.pending and not hasattr(w, 'encoder')
    start = w.preset.count()
    w._refresh_encoders({'available_by_codec': {'h264': ['h264_nvenc'], 'hevc': ['hevc_nvenc']}})
    w.page.finish_setup()
    assert w.preset.count() == start + 1
    assert w.encoder.findData('h264_nvenc') >= 0


def test_early_outputs_can_show_a_real_error_and_do_not_queue(workspace, monkeypatch):
    from twobyteasr.projects import unified_background
    w = workspace
    assert not w._enqueue()
    w._export_subtitles()
    assert getattr(w, '_subtitle_task', None) is None
    def fail(*args):
        assert not w.page.pending and hasattr(w, 'codec')
        raise RuntimeError('test snapshot error')
    monkeypatch.setattr(unified_background, 'capture_background', fail)
    w.open_outputs()
    assert w._last_failure == 'test snapshot error' and w.pages.currentWidget() is w.failure_page


def test_failed_or_stale_ticket_discards_old_subtitle_text_without_a_gui_pin(workspace, monkeypatch):
    w = workspace
    w.output_kind.setCurrentIndex(w.output_kind.findData('subtitles'))
    page = w.page.subtitles
    if page.choice.currentData() is None:
        page.choice.addItem('test.srt', ('srt', '', ''))
    calls = []
    monkeypatch.setattr(page.engine, 'ask', lambda *a, **k: pytest.fail('sync source read'))
    monkeypatch.setattr(w._preflight, 'recheck_preview', lambda: calls.append('recheck'))
    w._preflight.pending = False
    w._preflight.error = ValueError('incomplete')
    page.text.setPlainText('old')
    page._ask()
    assert not page.text.toPlainText() and not calls
    w._preflight.error = None
    w._preflight.checked = SimpleNamespace(revision=SimpleNamespace(current=lambda _: False))
    page.text.setPlainText('old')
    page._ask()
    assert not page.text.toPlainText() and calls == ['recheck']


@pytest.mark.parametrize('mode', ['subtitles', 'audio'])
def test_immediate_mode_change_finishes_the_required_controls(workspace, monkeypatch, mode):
    from twobyteasr.exports.audio_export_ui import AudioExportControls
    monkeypatch.setattr(AudioExportControls, 'scan', lambda self: None)
    w = workspace
    w.output_kind.setCurrentIndex(w.output_kind.findData(mode))
    assert w.page.kind == mode and not w.page.pending
    assert not w.export_button.isEnabled()
    if mode == 'audio':
        assert not w.audio_delivery.isHidden() and w.page.subtitles is None
    else:
        assert not w.page.subtitles.isHidden() and not w.subtitle_export_button.isEnabled()


def test_percent_uses_one_image_per_text_theme_and_resolution(app):
    label = PercentLabel('53%')
    first = label.grab().toImage()
    stamp = label._image.cacheKey()
    assert label.grab().toImage() == first and label._image.cacheKey() == stamp
    label.setText('54%')
    assert label.grab().toImage() != first and label._image.cacheKey() != stamp
    next_image = label._image.cacheKey()
    label.set_colors('#FFFFFF', '#FBC031', '#675D88')
    label.grab()
    assert label._image.cacheKey() != next_image
    assert label._render_value('54%', 1.75).devicePixelRatio() == 1.75


def test_stripes_move_without_rebuilding_the_geometry(app):
    bar = SegmentedProgress()
    bar.resize(520, bar.HEIGHT)
    bar.set_segments([(0, 115, 'complete', 1.), (120, 520, 'running', .5)])
    before = bar.grab().toImage()
    blocks, stripes = bar._blocks, bar._stripes
    bar._advance()
    assert before != bar.grab().toImage()
    assert bar._blocks is blocks and bar._stripes is stripes
    bar.set_segments([(0, 115, 'complete', 1.), (120, 520, 'running', .8)])
    bar.grab()
    assert bar._blocks is blocks and bar._stripes is stripes
    bar.set_segments([(0, 520, 'running', None)])
    bar.grab()
    assert bar._blocks is not blocks and bar._stripes is not stripes


def test_verified_full_caption_revision_is_materialized_off_thread(app, monkeypatch, tmp_path):
    from threading import current_thread, main_thread
    from twobyteasr.exports import subtitle_file_preview as preview, subtitle_snapshot
    from tests.test_export_subtitle_files_20261220 import wait, make_project
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions
    source = make_project(tmp_path)
    frozen = source.to_dict()
    threads = []
    def payload():
        threads.append(current_thread())
        return frozen
    capture = subtitle_snapshot.SubtitleSnapshot.capture
    def detached(project):
        assert project is not source and current_thread() is not main_thread()
        return capture(project)
    responses = []
    engine = preview.SubtitleFilePreview()
    engine.ready.connect(lambda *args: responses.append(args))
    monkeypatch.setattr(subtitle_snapshot.SubtitleSnapshot, 'capture', staticmethod(detached))
    options = SubtitleExportOptions(formats=frozenset({'srt'}))
    engine.ask(source, preview.PreviewFile('srt'), options, verified=SimpleNamespace(to_payload=payload))
    wait(app, lambda: responses)
    assert responses[-1][2] and '第0句' in responses[-1][1], responses[-1]
    assert len(threads) == 1 and threads[0] is not main_thread()


def test_parallel_title_tracks_actual_lanes_without_false_cpu_fallback(workspace):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    w = workspace
    w.page.finish_setup()
    w._prepare_running()
    job = w._last_job = RenderJob('movie.mp4', 'caption.ass', 'out.mp4',
        RenderSettings(encoder='h264_nvenc', preset='p2', fps=60), duration_seconds=12)
    w._progress(dict(encode_mode='full', notice='完整重新编码 · 启用了字幕烧录'))
    w._progress(dict(video_encoder='h264_nvenc', video_lanes=4, notice='并行编码已启用'))
    title = w.processing_title.text()
    assert all(s in title for s in ('烧录字幕', '完整编码', 'NVENC p2', '4 路'))
    assert '回退' not in title and 'CPU' not in title
    job.completion_metadata['parallel_segments'] = 2
    w._progress(dict(fallback='1', notice='显卡资源不足，改用 2 路重试。'))
    assert '2 路' in w.processing_title.text() and '回退' not in w.processing_title.text()
    w._progress(dict(stage='encode', packet_title='正在无损合并视频'))
    assert w.processing_title.text() == '正在无损合并视频'


def test_cpu_label_requires_real_hardware_retry_and_software_selection(workspace):
    from twobyteasr.exports.delivery_feedback import encoding_title, summary
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, render_fallback_job
    job = RenderJob('movie.mp4', '', 'out.mp4', RenderSettings(encoder='h264_nvenc', preset='p2'))
    job.export_context.update(full_encode_reason='剪辑含空隙、变速或画面处理')
    assert '完整重新编码' in encoding_title(job) and '回退' not in encoding_title(job)
    alternate, _ = render_fallback_job(job, RuntimeError('NVENC device setup failed'))
    assert 'CPU' in encoding_title(alternate) and '硬件编码失败' in encoding_title(alternate)
    complete = summary(alternate, {'actual_encoder': 'libx264'})
    assert '已改用 CPU' in complete and '未回退' not in complete
    assert 'cpu_retry_from' not in job.export_context
    alternate.export_context.pop('cpu_retry_from')
    assert 'CPU' in encoding_title(alternate) and '失败' not in encoding_title(alternate)
    job.export_context['packet_fallback'] = '封装后的帧数与剪辑不一致'
    assert '复制已回退' in encoding_title(job) and 'CPU' not in encoding_title(job)


def test_turbo_submitted_while_detection_is_active_uses_the_verified_result(workspace, tmp_path, monkeypatch):
    from twobyteasr.exports import studio_render, export_request
    from twobyteasr.projects import unified_document
    w = workspace
    w.page.finish_setup()
    w._preflight.stop()
    w._preflight = None
    monkeypatch.setattr(unified_document, 'attached', lambda _: None)
    w._capabilities = None
    w.encoder_preset.setCurrentIndex(w.encoder_preset.findData('turbo'))
    request = w._request(tmp_path/'out.mp4')
    assert request.pending_turbo and request.settings.encoder == 'libx264'
    monkeypatch.setattr(studio_render, 'pending_auto_nvenc', lambda *a: True)
    monkeypatch.setattr(export_request.ExportRequest, 'build', lambda self, **kw: self.settings)
    old = request.settings.quality
    settings = request.build()
    assert (settings.encoder, settings.quality_mode, settings.preset, settings.quality) == (
        'h264_nvenc', 'cq', 'p2', old+studio_export_ui.AUTO_NVENC_CQ_OFFSET)
    assert request.build().quality == settings.quality
    w.encoder.setCurrentIndex(w.encoder.findData('libx264'))
    assert not w._request(tmp_path/'manual.mp4').pending_turbo


def test_cold_saved_cpu_turbo_is_never_promoted_to_nvenc(workspace, tmp_path, monkeypatch):
    from twobyteasr.projects import unified_document
    w = workspace
    w._capabilities = None
    w._saved_export_preferences = dict(codec='h264', encoder='libx264', encoder_preset='turbo', rate_control='crf')
    w.page.finish_setup()
    assert w.encoder.currentData() == 'libx264'
    w._preflight.stop()
    w._preflight = None
    monkeypatch.setattr(unified_document, 'attached', lambda _: None)
    request = w._request(tmp_path/'saved.mp4')
    assert not request.pending_turbo and request.settings.encoder == 'libx264'
    w._refresh_encoders({'available_by_codec': {'h264': ['h264_nvenc', 'libx264']}})
    assert w.encoder.currentData() == 'libx264'


def test_cpu_retry_reason_belongs_only_to_the_next_matching_submission(workspace, tmp_path, monkeypatch):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.projects import unified_document
    w = workspace
    w.page.finish_setup()
    w._preflight.stop()
    w._preflight = None
    w._preview_widget = None
    monkeypatch.setattr(unified_document, 'attached', lambda _: None)
    w._prepare_run_pages()
    w._last_job = RenderJob('input.mp4', '', 'old.mp4', RenderSettings(encoder='h264_nvenc'),
        export_context={'failure': {'retry_cpu': True, 'encoder': 'h264_nvenc'}})
    w._prepare_cpu_retry()
    assert w.encoder.currentData() == 'libx264'
    assert w._request(tmp_path/'retry.mp4').cpu_retry_from == 'h264_nvenc'
    assert not w._request(tmp_path/'next.mp4').cpu_retry_from
    w._prepare_cpu_retry()
    w.encoder.setCurrentIndex(w.encoder.findData('auto'))
    w.encoder.setCurrentIndex(w.encoder.findData('libx264'))
    assert not w._request(tmp_path/'fresh.mp4').cpu_retry_from


@pytest.mark.parametrize('quality,expected', [(20, 24), (47, 51), (48, 51), (63, 51)])
def test_automatic_h264_quality_has_the_same_valid_bounds_cold_and_warm(workspace, quality, expected):
    w = workspace
    w.page.finish_setup()
    w._refresh_encoders({'available_by_codec': {'h264': ['h264_nvenc', 'libx264']}})
    w.encoder.setCurrentIndex(w.encoder.findData('auto'))
    w.encoder_preset.setCurrentIndex(w.encoder_preset.findData('turbo'))
    w.quality_value.setValue(quality)
    auto = w._render_settings()
    assert auto.preset == 'p2' and auto.quality == expected
    auto.validate()
    assert studio_export_ui._automatic_h264_cq(quality, 'h264_nvenc') == expected
    assert w.quality_value.value() == quality
