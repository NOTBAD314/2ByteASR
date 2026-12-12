from pathlib import Path
import time
import wave

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.studio_subtitle_export import (
    SubtitleExportOptions, combined_txt_preview, export_language_layers, export_subtitle_artifacts,
    verify_subtitle_artifact,
)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.rendering.ass_compiler import compile_txt
from twobyteasr.subtitle_rules.punctuation_style import MODE_ADD, MODE_NONE, project_mode, state_value


def project():
    p = SubtitleProject(StudioMedia('', duration_ms=12000),
        cues=[StudioCue('later', 3000, 3900, '乙：真的。', 'S01'),
              StudioCue('first', 500, 2900, '他说：“下午12:30到，值3.14，用U.S.A.、Node.js和甲：乙！”', 'S00')],
        speakers=[StudioSpeaker('S00', 'S00'), StudioSpeaker('S01', 'S01')])
    p.studio_state['punctuation'] = state_value(MODE_ADD)
    p.generation_metadata['terminology_snapshot'] = {'libraries': [{'terms': [{'canonical': '甲：乙'}]}]}
    p.validate()
    return p


def test_labels_use_visible_scope_same_order_as_files_and_detect_tampering(tmp_path):
    p = project()
    before = p.to_dict()
    options = SubtitleExportOptions(frozenset({'txt', 'srt', 'ass'}), 'both', True, MODE_NONE)
    files = export_subtitle_artifacts(p, tmp_path, '稿件', options)
    expected = '说话人 1：他说 下午12:30到 值3.14 用U.S.A. Node.js和甲：乙\n说话人 2：乙 真的\n'
    combined = next(a for a in files if a.format == 'txt' and not a.speaker_id)
    assert combined.path.read_text(encoding='utf8') == expected
    assert combined_txt_preview(p, options) == expected.rstrip('\n')
    for artifact in files:
        text = artifact.path.read_text(encoding='utf8')
        assert not any(ch in text for ch in '！。，“”')
        if artifact.speaker_id or artifact.format != 'txt':
            assert '说话人 1：' not in text and '说话人 2：' not in text
    assert p.to_dict() == before
    # Read back a standalone labeled receipt against the exact expected display
    # cues, including cases where identical lines belong to different people.
    p.cues[0].text = p.cues[1].text = '相同\n台词：原话'
    p.speakers[1].name = '嘉宾：小林'
    data = compile_txt(p, label_speakers=True)
    assert data == '说话人 1：相同 台词：原话\n嘉宾：小林：相同 台词：原话\n'
    combined.path.write_text(data, encoding='utf8')
    assert verify_subtitle_artifact(combined, p).valid
    for replacement, field in ((data.replace('说话人 1', '嘉宾：小林'), 'speaker'),
                               (data.replace('相同', '不同', 1), 'text'), (data + '多一条\n', 'count')):
        combined.path.write_text(replacement, encoding='utf8')
        result = verify_subtitle_artifact(combined, p)
        assert not result.valid and result.first_mismatch['field'] == field
        if field == 'speaker':
            assert result.unicode_valid and not result.speaker_mapping_valid


def test_default_speaker_text_and_render_only_override(tmp_path):
    from twobyteasr.exports.export_timeline import write_export_ass
    p = project()
    assert not SubtitleExportOptions().label_combined_txt
    assert '说话人 1：' not in compile_txt(p)
    before = p.cues[1].text
    p.studio_state['show_speaker_names'] = True
    options = SubtitleExportOptions(frozenset({'txt'}), label_combined_txt=True)
    labeled = export_subtitle_artifacts(p, tmp_path, '稿件', options)[0].path.read_text(encoding='utf8')
    assert labeled.startswith('说话人 1：他说') and 'S00' not in labeled
    p.studio_state.pop('show_speaker_names')
    snapshot = write_export_ass(p, tmp_path / 'burn.ass', punctuation_mode=MODE_NONE)
    assert project_mode(snapshot) == MODE_NONE and project_mode(p) == MODE_ADD
    dialogues = [row for row in (tmp_path / 'burn.ass').read_text(encoding='utf-8-sig').splitlines()
                 if row.startswith('Dialogue:')]
    assert dialogues and all('！' not in row and '。' not in row for row in dialogues)
    assert any('12:30' in row and '3.14' in row and '甲：乙' in row for row in dialogues)
    p.generation_metadata['translations'] = {'first': '译文，甲：乙！', 'later': '译文。'}
    layers = export_language_layers(p, tmp_path, '分层', ('original', 'translation', 'bilingual'),
                                   punctuation_mode=MODE_NONE)
    assert all('！' not in a.path.read_text(encoding='utf8') for a in layers.artifacts)
    assert p.cues[1].text == before
    from twobyteasr.subtitle_rules.punctuation_style import style_text
    assert style_text('«好了⋯⋯»，再等３．５秒．', MODE_NONE).text == '好了 再等３．５秒'


def test_real_export_worker_inherits_both_options(tmp_path):
    from tests.test_subtitle_export_process import finished
    from twobyteasr.exports.subtitle_export_task import SubtitleExportTask
    from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
    p = project()
    p.generation_metadata['translations'] = {'first': '译文，甲：乙！', 'later': '译文。'}
    task = SubtitleExportTask(SubtitleSnapshot.capture(p), tmp_path, 'worker', {'srt', 'txt'}, ('bilingual',),
        'combined', True, export_subtitle_artifacts, export_language_layers,
        label_combined_txt=True, punctuation_mode=MODE_NONE)
    finished(task)
    assert not task.error, task.details
    txt = next(a for a in task.artifacts if a.format == 'txt')
    # 2026-12-10: the chosen 双语 layer applies to TXT too (translation first, then the original).
    assert txt.path.name == 'worker.bilingual.txt'
    assert txt.labeled_txt and txt.path.read_text(encoding='utf8').startswith('说话人 1：译文 甲：乙 他说 ')
    srt = next(a for a in task.artifacts if a.path.suffix == '.srt')
    assert '译文 甲：乙' in srt.path.read_text(encoding='utf8')


def test_split_translation_and_protected_glossary_in_live_and_export(tmp_path):
    from twobyteasr.rendering.ass_compiler import compile_ass_revision
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    p = project()
    p.studio_state.update(punctuation=state_value(MODE_NONE), bilingual={'mode': 'translation'})
    p.generation_metadata['translations'] = {'first': '原始译文。'}
    group_text = '“晚点，甲：乙！”'
    p.cues[1].appearance_override['translation_group'] = {'id': 'g', 'text': group_text}
    for content in [compile_ass_revision(StudioRevisionStore(p).render), *(
            a.path.read_text(encoding='utf8') for a in export_subtitle_artifacts(
                p, tmp_path, 'split', SubtitleExportOptions(frozenset({'srt', 'txt', 'ass'}))))]:
        assert '晚点 甲：乙' in content and '晚点，' not in content
    assert p.cues[1].appearance_override['translation_group']['text'] == group_text


@pytest.mark.parametrize('choice', ['', 'both', 'txt'])
def test_home_result_writes_only_requested_verified_files(tmp_path, monkeypatch, choice):
    from tests.test_whitespace_recognition import _RunLegacy
    import twobyteasr.projects.studio_project as storage
    from twobyteasr.recognition.pipeline_runtime import complete_media_run
    from twobyteasr.recognition.recognition_result import media_identity_for_task, verify_result_reference
    from twobyteasr.recognition.run_context import RuntimeContext
    from twobyteasr.recognition.transcript_data import SubtitleCue
    monkeypatch.setattr(storage, 'project_library_root', lambda *a, **kw: tmp_path / 'Projects')
    # This test starts at recognized cue delivery and needs no media decoder.
    create = storage.create_studio_outputs
    def create_without_probe(*args, **kwargs):
        kwargs['decoded_audio_seconds'] = None
        return create(*args, **kwargs)
    monkeypatch.setattr(storage, 'create_studio_outputs', create_without_probe)
    media = tmp_path / 'sample.wav'
    with wave.open(str(media), 'wb') as stream:
        stream.setparams((1, 2, 16000, 0, 'NONE', ''))
        stream.writeframes(b'\x00\x00' * 48000)
    context = RuntimeContext(media_path=str(media), job_id='home-plain', task_language='zh')
    context.media_identity = media_identity_for_task(media, context)
    context.asr_settings_snapshot = {'switches': {'subtitle_punctuation': 'none', 'home_export_format': choice,
        'label_combined_txt': True, 'output_speaker_tracks': True}}
    rows = [SubtitleCue(1, .1, 1, '你好，3.14！', speaker='S01'),
            SubtitleCue(2, 1.2, 2.3, '下午12:30。', speaker='S02')]
    legacy = _RunLegacy(tmp_path)
    txt, srt, _ = complete_media_run(cues=rows, segments=[], file_index=1, file_total=1,
        started=time.perf_counter(), audio_seconds=3, txt_path='', srt_path='',
        stage_index=1, stage_total=1, legacy=legacy, runtime_context=context)
    saved = verify_result_reference(context.committed_result_ref)
    assert project_mode(saved) == MODE_NONE and saved.cues[0].text == '你好，3.14！'
    assert bool(txt) == bool(choice) and bool(srt) == (choice == 'both')
    if txt:
        assert Path(txt).read_text(encoding='utf8') == '说话人 1：你好 3.14\n说话人 2：下午12:30\n'
        assert legacy.report['outputs']['txt'] == txt
    if srt:
        assert '你好 3.14' in Path(srt).read_text(encoding='utf8') and '：下午' not in Path(srt).read_text(encoding='utf8')
    assert not list(tmp_path.glob('*.srt')) and not list(tmp_path.glob('*.txt'))


@pytest.fixture
def subtitle_preferences():
    settings = QSettings("2ByteASR", "2ByteASR")
    settings.beginGroup("subtitle")
    prior = {key: settings.value(key) for key in settings.allKeys()}
    settings.remove("")
    yield
    settings.remove("")
    for key, value in prior.items():
        settings.setValue(key, value)
    settings.endGroup()
    settings.sync()


def test_completion_and_studio_share_options_and_preview(tmp_path, subtitle_preferences):
    from twobyteasr.exports.completion_export import CompletionExportDialog
    from twobyteasr.exports.studio_export_ui import SubtitleExportDialog
    from twobyteasr.exports.subtitle_text_options import save_txt_labels
    app = QApplication.instance() or QApplication([])
    p = project()
    p.studio_state['punctuation'] = state_value(MODE_NONE)
    p.media.path = str(tmp_path / 'sample.wav')
    save_txt_labels(False)
    dialog = SubtitleExportDialog(p)
    dialog.format_checks['txt'].setChecked(True)
    assert dialog.text_options.plain.isChecked()
    assert not dialog.text_options.labels.isChecked()
    dialog.text_options.labels.setChecked(True)
    assert dialog.text_options.preview.text().startswith('说话人 1：他说 ')
    dialog.text_options.plain.setChecked(False)
    assert '“' in dialog.text_options.preview.text() and project_mode(p) == MODE_NONE
    dialog._accept()
    assert dialog.result() == dialog.DialogCode.Accepted, dialog.warning.text()
    done = CompletionExportDialog(p, '识别结果')
    done.formats['txt'].setChecked(True)
    assert done.text_options.labels.isChecked() and done.text_options.plain.isChecked()
    assert '说话人 2：乙 真的' in done.text_options.preview.text()
    done.mode.set_value('per_speaker')
    done._refresh_preview()
    assert not done.text_options.labels.isEnabled() and done.text_options.preview.isHidden()
    done.reject()
    save_txt_labels(False)


def test_home_selection_persists_and_freezes_job_settings(tmp_path, subtitle_preferences, monkeypatch):
    import copy
    import subtitle_core
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.storage.settings import load_runtime_settings
    monkeypatch.setattr(subtitle_core, 'RUNTIME_SETTINGS', copy.deepcopy(subtitle_core.RUNTIME_SETTINGS))
    app = QApplication.instance() or QApplication([])
    home = MainWindow([], subtitle_core, object(), None)
    try:
        home.subtitle_punctuation.setCurrentIndex(home.subtitle_punctuation.findData(MODE_NONE))
        home.home_export_format.setCurrentIndex(home.home_export_format.findData('both'))
        home.home_txt_labels.setChecked(True)
        snapshot = home._run_settings_snapshot()['switches']
        assert snapshot['home_export_format'] == 'both' and snapshot['label_combined_txt']
        assert snapshot['subtitle_punctuation'] == load_runtime_settings()[0]['switches']['subtitle_punctuation'] == MODE_NONE
        home._studio_recognition_context = {'snapshot': {'range_ms': [0, 1000]}}
        assert 'home_export_format' not in home._run_settings_snapshot()['switches']
    finally:
        home.close()
        home.deleteLater()
        app.processEvents()


def test_legacy_direct_srt_and_txt_protect_recognized_symbols(tmp_path):
    import subtitle_core
    text = '在12:30，用U.S.A.和3.14！'
    cue = subtitle_core.SubtitleCue(1, .1, 1.0, text, speaker='S01')
    txt, srt = tmp_path / '旧入口.txt', tmp_path / '旧入口.srt'
    subtitle_core.write_all_outputs_transactional([cue], str(txt), str(srt), punctuation_mode=MODE_NONE)
    assert cue.text == text
    for path in (txt, *tmp_path.glob('*.srt')):
        assert '在12:30 用U.S.A.和3.14' in path.read_text(encoding='utf-8-sig')


def test_burned_frame_matches_plain_manuscript(tmp_path):
    import subprocess
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.exports.studio_render import RenderSettings, run_render_job
    ffmpeg = ffmpeg_tool()
    if not ffmpeg.is_file():
        pytest.skip("local FFmpeg required for encoded-frame comparison")
    app = QApplication.instance() or QApplication([])
    media = tmp_path / 'background.mp4'
    def ff(*args):
        return subprocess.run([str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin', *map(str, args)],
                              capture_output=True, timeout=20, check=True).stdout
    ff('-f', 'lavfi', '-i', 'color=black:s=640x360:r=24:d=1', '-c:v', 'libx264', media)
    frames = []
    for label, manuscript in (('override', 'HELLO, WORLD!'), ('reference', 'HELLO WORLD')):
        p = SubtitleProject(StudioMedia(str(media), duration_ms=1000, width=640, height=360),
                            cues=[StudioCue('a', 0, 1000, manuscript)])
        p.validate()
        ui = StudioExportWorkspace(p, '')
        try:
            ui.burn_plain.setChecked(label == 'override')
            output = tmp_path / (label + '.mp4')
            settings = RenderSettings(width=640, height=360, fps=24, encoder='libx264', audio_codec='none')
            job = ui._job(output, settings)
            assert p.cues[0].text == manuscript
            assert job.export_project_data['cues'][0]['text'] == 'HELLO WORLD'
            run_render_job(ffmpeg, job)
            frame = ff('-ss', '0.5', '-i', output, '-frames:v', '1', '-f', 'rawvideo',
                       '-pix_fmt', 'gray', 'pipe:1')
            assert len(frame) == 640 * 360 and sum(pixel > 100 for pixel in frame) > 40
            frames.append(frame)
        finally:
            ui.release_preview()
            ui.close()
            ui.deleteLater()
            app.processEvents()
    assert frames[0] == frames[1]
