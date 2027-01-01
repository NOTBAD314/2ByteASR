"""防毒軟體或同步軟體剛好在讀那個檔案時，匯出和存檔等它一下，不要整個失敗。

Windows 在別的程式開著檔案時不讓人換掉它（錯誤 5 或 32），通常不到半秒就放開。這裡模仿那個錯誤，所以哪裡都能跑。
"""
import importlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import subtitle_core                                                                    # noqa: F401  載入順序
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject

OLD = 'the file that was there before'


def refusal(code):
    error = PermissionError(13, 'The process cannot access the file because it is being used by another process')
    error.winerror = code
    return error


@pytest.fixture
def busy(monkeypatch):
    """``busy(path, times)``：換掉 path 的前幾次都被拒絕；times 是 None 就一直不放開。"""
    real, state = os.replace, SimpleNamespace(refused=0)

    def hold(path, times=2, code=32):
        path = os.path.abspath(path)

        def replace(source, target, **options):
            if os.path.abspath(target) == path and (times is None or state.refused < times):
                state.refused += 1
                raise refusal(code)
            return real(source, target, **options)
        monkeypatch.setattr(os, 'replace', replace)
        return state
    return hold


def project():
    return SubtitleProject(media=StudioMedia(path='', duration_ms=9_000),
                           cues=[StudioCue('a', 0, 1_000, '第一句'), StudioCue('b', 2_000, 3_000, '第二句')])


# ---- 每一種存檔：(寫入, 讀回) ----

def subtitles(path):
    module = importlib.import_module('twobyteasr.exports.studio_subtitle_export')
    module._atomic_text_write(path, 'new')
    return lambda: path.read_text('utf-8') == 'new'


def learned_terms(path):
    importlib.import_module('twobyteasr.glossary.glossary_learning')._atomic_write(path, {'new': 1})
    return lambda: json.loads(path.read_text('utf-8')) == {'new': 1}


def knowledge(path):
    importlib.import_module('twobyteasr.glossary.knowledge_base')._atomic_write(path, 'new')
    return lambda: path.read_text('utf-8') == 'new'


def recognition_history(path):
    importlib.import_module('twobyteasr.recognition.recognition_history').RecognitionHistoryIndex.write(path, {'entries': {}})
    return lambda: json.loads(path.read_text('utf-8'))['entries'] == {}


def cover(path):
    module = importlib.import_module('twobyteasr.cover.cover_document')
    module.CoverDocument(width=640, height=360).save(path)
    return lambda: module.CoverDocument.load(path).width == 640


def cover_for_photoshop(path):
    importlib.import_module('twobyteasr.cover.cover_psd').atomic_bytes(path, b'new')
    return lambda: path.read_bytes() == b'new'


def video(path):
    module = importlib.import_module('twobyteasr.exports.export_validation')
    staged = path.with_name('staged.mp4')
    staged.write_bytes(b'new')
    module.publish_output(staged, path, SimpleNamespace(overwrite_existing=True, completion_metadata={}, export_context={},
                                                        video_bitrate='', bitrate_mode=''), {'format': {'duration': '1'}})
    return lambda: path.read_bytes() == b'new'


def answer_of(worker, name='_atomic_write'):
    def write(path):
        getattr(importlib.import_module(worker), name)(path, {'new': 1})
        return lambda: json.loads(path.read_text('utf-8')) == {'new': 1}
    return write


SAVES = {
    'subtitles': subtitles, 'learned terms': learned_terms, 'knowledge base': knowledge,
    'recognition history': recognition_history, 'cover': cover, 'cover for photoshop': cover_for_photoshop, 'video': video,
    **{worker: answer_of(worker) for worker in (
        'cohere_asr_worker', 'firered_aed_worker', 'mfa_aligner_worker', 'mlx_worker', 'qwen_aligner_worker', 'qwen_asr_worker',
        'sensevoice_worker')},
    'firered_llm_worker': answer_of('firered_llm_worker', 'atomic_write'),
    'moss_worker': answer_of('moss_worker', 'atomic_write_json'),
}


@pytest.mark.parametrize('code', [5, 32])
@pytest.mark.parametrize('save', SAVES)
def test_a_file_that_is_let_go_again_is_written(tmp_path, busy, save, code):
    path = tmp_path / 'file.json'
    path.write_text(OLD, 'utf-8')
    held = busy(path, 2, code)
    is_there = SAVES[save](path)
    assert is_there()
    assert held.refused == 2


@pytest.mark.parametrize('save', SAVES)
def test_a_file_that_is_never_let_go_is_reported_and_stays_as_it_was(tmp_path, busy, save):
    path = tmp_path / 'file.json'
    path.write_text(OLD, 'utf-8')
    busy(path, None)
    if save == "video":
        from twobyteasr.exports.export_failure import ExportFailure
        with pytest.raises(ExportFailure) as failure:
            SAVES[save](path)
        assert isinstance(failure.value.__cause__, PermissionError)
        assert (tmp_path / "file (2).json").read_bytes() == b"new"
    else:
        with pytest.raises(PermissionError):
            SAVES[save](path)
    assert path.read_text('utf-8') == OLD


@pytest.mark.parametrize('save', [name for name in SAVES if name not in ('firered_aed_worker', 'moss_worker')])
def test_another_failure_is_reported_at_once(tmp_path, monkeypatch, save):
    path, tries = tmp_path / 'file.json', []

    def replace(source, target, **_options):
        tries.append(target)
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(os, 'replace', replace)
    with pytest.raises(OSError, match='No space left'):
        SAVES[save](path)
    assert len(tries) == 1


# ---- 整個流程 ----

def test_exporting_subtitles_over_a_file_that_is_being_read(tmp_path, monkeypatch):
    from twobyteasr.storage import guarded_publish
    from twobyteasr.exports import own_exports
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "preview"))
    monkeypatch.setattr(own_exports, "_register", lambda: tmp_path.parent / "export-registry.json")
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    options = SubtitleExportOptions(formats=frozenset({'srt'}))
    first = export_subtitle_artifacts(project(), tmp_path, 'film', options)
    target, companion = first[0].path, sorted(set(tmp_path.iterdir()) - {first[0].path})
    before = target.read_bytes()
    changed = project()
    changed.cues[0].text = '改過的第一句'
    held = SimpleNamespace(refused=0)
    exchange = guarded_publish._exchange

    def locked(source, destination, backup):
        if destination == target and held.refused < 2:
            held.refused += 1
            raise refusal(32)
        exchange(source, destination, backup)

    monkeypatch.setattr(guarded_publish, "_exchange", locked)
    export_subtitle_artifacts(changed, tmp_path, 'film', options)
    assert held.refused == 2
    assert target.read_bytes() != before and '改過的第一句' in target.read_text('utf-8-sig')
    assert sorted(set(tmp_path.iterdir()) - {target}) == companion


@pytest.fixture
def recognised(tmp_path_factory, monkeypatch):
    """辨識做完，把字幕寫到素材旁邊。"""
    from twobyteasr.recognition import reporting
    from twobyteasr.subtitle_rules import output
    elsewhere = tmp_path_factory.mktemp('program')
    monkeypatch.setattr(output, 'SCRIPT_DIR', str(elsewhere))
    monkeypatch.setattr(reporting, 'REPORT_ROOT', elsewhere / 'reports')
    subtitle_core.reset_review_items()

    def write(folder):
        cues = [subtitle_core.SubtitleCue(1, 0.0, 1.0, '第一句', speaker='S00'), subtitle_core.SubtitleCue(2, 2.0, 3.0, '第二句', speaker='S00')]
        output.write_all_outputs_transactional(cues, str(folder / 'film.txt'), str(folder / 'film.srt'))
    return write


@pytest.mark.parametrize('name', ['film.txt', 'film.srt'])
def test_the_result_of_a_recognition_is_kept_when_its_file_is_being_read(tmp_path, busy, recognised, name):
    for file in ('film.txt', 'film.srt'):
        (tmp_path / file).write_text(OLD, 'utf-8')
    held = busy(tmp_path / name)
    recognised(tmp_path)
    assert held.refused == 2
    for file in ('film.txt', 'film.srt'):
        assert '第一句' in (tmp_path / file).read_text('utf-8-sig')
    assert not [path for path in tmp_path.iterdir() if path.suffix in ('.tmp', '.bak')]


def test_when_one_file_of_a_recognition_stays_busy_all_go_back(tmp_path, busy, recognised):
    for file in ('film.txt', 'film.srt'):
        (tmp_path / file).write_text(OLD, 'utf-8')
    busy(tmp_path / 'film.srt', None)
    with pytest.raises(PermissionError):
        recognised(tmp_path)
    assert sorted(path.name for path in tmp_path.iterdir()) == ['film.srt', 'film.txt']
    assert {(tmp_path / file).read_text('utf-8') for file in ('film.txt', 'film.srt')} == {OLD}
