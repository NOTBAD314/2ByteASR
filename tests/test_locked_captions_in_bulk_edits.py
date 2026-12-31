"""No bulk edit writes a caption whose track is locked (2026-12-24).

兔白's replace, merge, safe fix and shift; 简繁 conversion of either layer; 查找替换 with 「不修改锁定字幕」;
本片纠错 and 文稿纠错; merging and shifting by hand; AI 清理, 术语 review and 校对 selections.
"""
import os
import time
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

import subtitle_core  # noqa: F401  initialize the legacy facade
from PySide6.QtWidgets import QApplication

from tests.studio_layers import save_page
from twobyteasr.app import bunny_subtitle_tools as tools
from twobyteasr.app import bunny_tools
from twobyteasr.app.bunny_tools import ToolError
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project

LOCKED = [f'c{index}' for index in range(12) if index % 4 < 2]            # S01: c0 c1, c4 c5, c8 c9
OPEN = [f'c{index}' for index in range(12) if index % 4 >= 2]


@pytest.fixture
def page(monkeypatch, tmp_path):
    from twobyteasr.app import bunny_chat
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MpvCanvas, 'load', lambda *_a, **_k: None)
    monkeypatch.setattr(SubtitleStudioPage, '_generate_waveform', lambda *_a, **_k: None)
    monkeypatch.setattr(bunny_chat, 'current_page', lambda _window: '字幕工作台')
    words = [f'第{index}句  元神头发 ' for index in range(12)]
    project = SubtitleProject(
        media=StudioMedia(path='synthetic.mp4', duration_ms=60_000),
        cues=[StudioCue(f'c{index}', index * 2000, index * 2000 + 1500, text, original_text=text,
                        speaker_id='S01' if index % 4 < 2 else 'S02') for index, text in enumerate(words)],
        speakers=[StudioSpeaker('S01', '主播'), StudioSpeaker('S02', '嘉宾')])
    project.generation_metadata['language'] = {'code': 'zh'}
    project.generation_metadata['translations'] = {f'c{index}': f'译文头发{index}' for index in range(12)}
    page, ready = SubtitleStudioPage(), []
    page.resize(1400, 850)
    page.show()
    page.open_project(save_project(project, tmp_path / 'locked.2byteproj'), on_ready=lambda: ready.append(1))
    end = time.monotonic() + 20
    while not ready and time.monotonic() < end:
        time.sleep(.005)
        app.processEvents()
    assert ready
    lock(page, 'S01')
    yield page
    page.undo_stack.setClean()
    page.close_page()
    page.deleteLater()
    app.processEvents()


def lock(page, *tracks):
    """As a click on the lock in the track header does it."""
    from twobyteasr.studio.unified_caption_lock import toggle
    for track in sorted(set(tracks) ^ page.timeline.locked_speakers):
        toggle(page.timeline, (track,), locked=track in page.timeline.locked_speakers)
    assert page.timeline.locked_speakers == set(tracks)


def state(page):
    view = page.project.generation_metadata.get('translations') or {}
    return {cue.id: (cue.text, cue.original_text, cue.start_ms, cue.end_ms, cue.speaker_id, view.get(cue.id))
            for cue in page.project.cues}


def she(name, **args):
    def act(page):
        window = SimpleNamespace(built_page=lambda which: page if which == 'studio' else None, _bunny_question='')
        return getattr(tools if hasattr(tools, name) else bunny_tools, name)(window, args)
    return act


def convert(layer):
    def act(page):
        from twobyteasr.studio.studio_chinese_script import convert_project
        assert convert_project(page, 'zh-Hant', layer=layer)
    return act


def by_hand(name):
    def act(page):
        from twobyteasr.studio import studio_find_replace
        if name == 'replace_next':
            page.select_cue('c1')
        getattr(studio_find_replace, name)(page, needle='元神', replacement='原神', scope='all')
    return act


def film_fix(page):
    from twobyteasr.studio.studio_finish_flow import _replace_everywhere
    assert _replace_everywhere(page, '元神', '原神') == len(OPEN)


def script_fix(page):
    from twobyteasr.studio import studio_script_match
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(studio_script_match, 'apply_reference_fixes_to_cues',
                      lambda cues, _fixes: {cue.id: cue.text.replace('元神', '原神') for cue in cues})
        assert studio_script_match.apply_reference_fixes(page, [object()])


@pytest.mark.parametrize('act,changed', [
    (she('_replace_text', find='元神', replace='原神', scope='all'), OPEN),
    (she('_fix_subtitles'), OPEN),
    (she('_shift_timing', ms=100, scope='all'), OPEN),
    (convert('original'), OPEN), (convert('translation'), OPEN),
    (by_hand('replace_all'), OPEN), (by_hand('replace_next'), OPEN[:1]),
    (film_fix, OPEN), (script_fix, OPEN),
    (lambda page: page.cue_controller.apply_timing_offset([cue.id for cue in page.project.cues], 100), OPEN),
], ids=['她替换', '她安全修复', '她移时间', '简繁原文', '简繁译文', '全部替换', '替换下一处', '本片纠错', '文稿纠错', '手动移时间'])
def test_the_open_captions_change_and_the_locked_ones_do_not(page, tmp_path, act, changed):
    before = state(page)
    act(page)
    after = state(page)
    assert {key for key in before if after.get(key) != before[key]} == set(changed)
    assert state(SimpleNamespace(project=load_project(save_page(page, tmp_path / 'again.2byteproj')))) == after
    page.undo_stack.undo()
    assert state(page) == before


def test_nothing_is_done_when_every_target_is_locked(page):
    before, steps = state(page), page.undo_stack.count()
    for act in (she('_merge_cues', **{'from': 1, 'to': 2}), she('_replace_text', find='第0句', replace='第零句', scope='all'),
                she('_replace_text', find='元神', replace='原神', number=1), she('_shift_timing', ms=100, number=1)):
        with pytest.raises(ToolError, match='已锁定'):
            act(page)
    page.cue_controller.merge_with_next('c0')
    page.cue_controller.merge_pair('c4', 'c5')
    page.cue_controller.apply_timing_offset(['c0', 'c1'], 100)
    assert state(page) == before and page.undo_stack.count() == steps
    assert '已锁定' in page.save_state.text()


def test_she_says_how_many_were_left_alone_and_unlocking_reaches_them(page):
    said = she('_replace_text', find='元神', replace='原神', scope='all')(page)[0]
    assert '6 条字幕' in said and '锁住的 6 条没有改' in said
    lock(page)
    said = she('_replace_text', find='元神', replace='原神', scope='all')(page)[0]
    assert '锁住' not in said and not any('元神' in cue.text for cue in page.project.cues)


def test_a_locked_translation_track_leaves_the_original_open(page):
    lock(page, 'translation')
    before = state(page)
    from twobyteasr.studio.studio_chinese_script import convert_project
    assert not convert_project(page, 'zh-Hant', layer='translation') and state(page) == before
    assert convert_project(page, 'zh-Hant')
    assert all('頭髮' in cue.text for cue in page.project.cues)
    assert {key: row[-1] for key, row in state(page).items()} == {key: row[-1] for key, row in before.items()}


def test_find_and_replace_keeps_its_own_promise(page):
    """「不修改锁定字幕」 is on by default; it used to know only captions locked one by one."""
    from twobyteasr.studio.studio_find_replace import FindReplaceDialog
    dialog = FindReplaceDialog(page, page)
    try:
        dialog.show()
        dialog.find_edit.setText('头发')
        def found():
            end = time.monotonic() + 10
            while time.monotonic() < end:
                QApplication.processEvents()
                time.sleep(.01)
                if not dialog._search_pending and dialog._preview_binding is not None:
                    break
            return {hit.cue_id for hit in dialog._preview_hits}
        assert found() == set(OPEN)
        dialog.lock_box.setChecked(False)
        QApplication.processEvents()
        end = time.monotonic() + 10
        while len(found()) != 12 and time.monotonic() < end:
            pass
        assert found() == set(LOCKED + OPEN)
    finally:
        dialog.close()
        dialog.deleteLater()


def test_term_review_and_retries_leave_locked_tracks_out(page):
    from twobyteasr.app.completion_retry import _project_proposals
    from twobyteasr.subtitle_rules.studio_qc import build_safe_fix_plan
    project = page.project
    project.asr_evidence['segment:1'] = {'text': '元神头发', 'start_ms': 0, 'end_ms': 24_000}
    for cue in project.cues:
        cue.evidence_refs = ['segment:1']
    hits, _pending = _project_proposals(project, {'1': '原神头发'}, 'polish')
    assert not {hit.cue_id for hit in hits} & set(LOCKED)
    near = {cue.id: cue for cue in project.cues}
    near['c0'].end_ms = near['c1'].start_ms - 20                          # a gap the safe fix closes
    near['c2'].end_ms = near['c3'].start_ms - 20
    plan = {cue.id: cue for cue in build_safe_fix_plan(project).cues}
    assert plan['c0'].end_ms == near['c0'].end_ms and plan['c2'].end_ms == near['c3'].start_ms
