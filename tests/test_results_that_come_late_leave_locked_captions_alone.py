"""送出翻譯或聽校之後才鎖定的字幕，結果回來時不寫進去；沒鎖的照樣寫入。

鎖有三種：只鎖這一句、鎖住這位說話人的整條軌、鎖住譯文軌（只管譯文）。
"""
import copy
from types import SimpleNamespace

import pytest

from tests.test_history_returns_to_every_step import app, content, head, workspace  # noqa: F401  app 是自動套用的
from tests.test_batch_replace_locked_tracks import _await, _find, _lock, _ready, studio  # noqa: F401  the window itself
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand, set_manual_translation
from twobyteasr.studio.subtitle_text_targets import entry_lookup
from twobyteasr.studio.text_edit_submission import submit_text_changes
from twobyteasr.subtitle_rules import subtitle_translation as st

LANGUAGE = 'zh-Hans'
TEXTS = {'c0': '第一句原文', 'c1': '第二句原文', 'c2': '第三句原文', 'c3': '第四句原文'}
SPEAKERS = {'c0': 'a', 'c1': 'b', 'c2': 'a', 'c3': 'b'}


def recording():
    project = SubtitleProject(media=StudioMedia('/lab/a.mp4', duration_ms=60_000),
                              media_pool=[MediaAsset('m', '/lab/a.mp4', duration_ms=60_000)])
    project.speakers = [StudioSpeaker('a', '甲'), StudioSpeaker('b', '乙')]
    project.cues = [StudioCue(cue, k * 2000, k * 2000 + 1500, text, speaker_id=SPEAKERS[cue])
                    for k, (cue, text) in enumerate(TEXTS.items())]
    project.validate()
    return project


def lock_line(project):
    project.studio_state['locked_cue_ids'] = ['c1']


def lock_speaker(project):
    project.studio_state['locked_speakers'] = ['b']


def lock_translations(project):
    project.studio_state['locked_speakers'] = ['translation']


LOCKS = {'one caption': (lock_line, {'c1'}), 'the track of a speaker': (lock_speaker, {'c1', 'c3'})}


@pytest.fixture
def page():
    owner, stack = workspace(recording())
    owner.undo_stack = stack
    owner.session = SimpleNamespace(project=owner.project, undo_stack=stack)
    owner._changed = lambda *_a, **_k: None
    return owner


def request(project, cues=tuple(TEXTS)):
    """翻譯送出去的那一刻記下的東西；答案都已經回來了。"""
    source = st.translation_source(project)
    result = st.TranslationResult(LANGUAGE, 'lab', 'lab', project_instance=source.project_instance, project_id=source.project_id,
                                  content_revisions=dict(source.content_revisions), revisions=dict(source.revisions),
                                  baseline_records=dict(source.records), target_at_start=source.target_at_start,
                                  requested=tuple(cues), sources={cue: TEXTS[cue] for cue in cues})
    for cue in cues:
        result.translations[cue] = st.TranslatedItem(cue, f'answer {cue}', TEXTS[cue], st.source_sha(TEXTS[cue]), '')
    return result


def arrive(page, result):
    before, after = st.apply_translation_result(page.project, result, commit=False)
    if before != after:
        page.undo_stack.push(ApplyTranslationSnapshotCommand(
            page.project, before, after, sorted(result.translations), label='AI 翻译字幕'))


def translations(project):
    return dict(project.generation_metadata.get('translations') or {})


def texts(project):
    return {cue.id: cue.text for cue in project.cues}


# ---- 翻譯 ----

@pytest.mark.parametrize('lock', LOCKS)
def test_a_translation_that_arrives_after_the_lock_is_not_written(page, lock):
    put_on, kept = LOCKS[lock]
    result = request(page.project)
    put_on(page.project)
    arrive(page, result)
    assert translations(page.project) == {cue: f'answer {cue}' for cue in TEXTS if cue not in kept}
    assert result.discarded == {cue: 'locked' for cue in kept}


def test_with_the_translation_track_locked_no_translation_is_written(page):
    result = request(page.project)
    lock_translations(page.project)
    before = content(page.project)
    arrive(page, result)
    assert not translations(page.project)
    assert content(page.project) == before
    assert page.undo_stack.count() == 0


@pytest.mark.parametrize('lock', LOCKS)
def test_a_locked_caption_keeps_the_translation_it_had(page, lock):
    put_on, kept = LOCKS[lock]
    set_manual_translation(page, 'c1', '手打的譯文', target=LANGUAGE)
    result = request(page.project)
    put_on(page.project)
    records = copy.deepcopy(page.project.generation_metadata['translation_records']['records']['c1'])
    arrive(page, result)
    assert translations(page.project)['c1'] == '手打的譯文'
    assert page.project.generation_metadata['translation_records']['records']['c1'] == records


@pytest.mark.parametrize('lock', LOCKS)
def test_a_locked_caption_is_not_marked_as_failed_either(page, lock):
    put_on, kept = LOCKS[lock]
    result = request(page.project)
    for cue in TEXTS:
        result.translations.pop(cue)
        result.failed[cue] = '伺服器沒有回答'
    put_on(page.project)
    before = content(page.project)
    arrive(page, result)
    now = page.project.generation_metadata.get('translation_records', {}).get('records', {})
    assert not set(now) & kept
    assert set(result.failed) == set(TEXTS) - kept
    assert texts(page.project) == {row['id']: row['text'] for row in before['cues']}


def test_unlocked_again_before_the_answer_everything_is_written(page):
    result = request(page.project)
    lock_line(page.project)
    lock_speaker(page.project)
    page.project.studio_state['locked_cue_ids'] = []
    page.project.studio_state['locked_speakers'] = []
    arrive(page, result)
    assert translations(page.project) == {cue: f'answer {cue}' for cue in TEXTS}


def test_undoing_an_arrival_beside_a_lock_takes_only_the_arrival_back(page):
    result = request(page.project)
    lock_speaker(page.project)
    before = content(page.project)
    arrive(page, result)
    after = content(page.project)
    page.undo_stack.undo()
    assert content(page.project) == before
    page.undo_stack.redo()
    assert content(page.project) == after


def test_a_recognition_result_that_is_no_project_yet_takes_its_translations():
    """辨識還沒做完時，譯文寫在暫時的結果上：那裡沒有工作台的狀態，也沒有鎖。"""
    cues = [SimpleNamespace(id=cue, text=text, speaker_id=SPEAKERS[cue], start_ms=0, end_ms=1000, translation='')
            for cue, text in TEXTS.items()]
    draft = SimpleNamespace(cues=cues, generation_metadata={}, studio_state=None, project_id='')
    result = st.TranslationResult(LANGUAGE, 'lab', 'lab', requested=tuple(TEXTS), sources=dict(TEXTS))
    for cue, text in TEXTS.items():
        result.translations[cue] = st.TranslatedItem(cue, f'answer {cue}', text, st.source_sha(text), '')
    st.apply_translation_result(draft, result)
    assert draft.generation_metadata['translations'] == {cue: f'answer {cue}' for cue in TEXTS}


# ---- 聽校與取代 ----

def adopt(page, values, seen):
    return submit_text_changes(page, values, seen, label='听校', review_receipt={'source': 'user_confirmed'})


@pytest.mark.parametrize('lock', LOCKS)
def test_a_correction_adopted_after_the_lock_is_not_written(page, lock):
    put_on, kept = LOCKS[lock]
    seen = entry_lookup(page.project, cue_ids=set(TEXTS), mode='original')
    put_on(page.project)
    result = adopt(page, {key: '聽校 ' + entry.target.cue_id for key, entry in seen.items()}, seen)
    assert texts(page.project) == {cue: TEXTS[cue] if cue in kept else f'聽校 {cue}' for cue in TEXTS}
    assert result.cue_count == len(set(TEXTS) - kept)
    assert {seen[key].target.cue_id for key, state in result.states.items() if state == 'locked'} == kept


def test_only_locked_captions_leave_the_project_and_its_history_as_they_were(page):
    seen = entry_lookup(page.project, cue_ids={'c1'}, mode='original')
    lock_line(page.project)
    before = content(page.project)
    result = adopt(page, {key: '聽校' for key in seen}, seen)
    assert content(page.project) == before
    assert page.undo_stack.count() == 0
    assert not result.changed
    assert result.error                                # 視窗要說得出為什麼沒有寫入


def test_the_translation_track_locks_translations_and_leaves_the_words_free(page):
    set_manual_translation(page, 'c0', 'first', target=LANGUAGE)
    seen = {**entry_lookup(page.project, cue_ids={'c0'}, mode='original'),
            **entry_lookup(page.project, cue_ids={'c0'}, mode='translation')}
    assert {entry.target.storage for entry in seen.values()} == {'cue', 'translation'}
    lock_translations(page.project)
    adopt(page, {key: '新的' + entry.target.storage for key, entry in seen.items()}, seen)
    assert texts(page.project)['c0'] == '新的cue'
    assert translations(page.project)['c0'] == 'first'


def test_undoing_a_correction_beside_a_lock_gives_the_words_back(page):
    seen = entry_lookup(page.project, cue_ids=set(TEXTS), mode='original')
    lock_speaker(page.project)
    before = content(page.project)
    adopt(page, {key: '聽校 ' + entry.target.cue_id for key, entry in seen.items()}, seen)
    after = content(page.project)
    page.undo_stack.undo()
    assert content(page.project) == before
    page.undo_stack.redo()
    assert content(page.project) == after


# ---- 批量替换：使用者自己關掉「不修改锁定字幕」 ----

@pytest.mark.parametrize('button', ['_do_replace_next', '_do_replace_all'])
@pytest.mark.parametrize('keep, changed', [(True, set()), (False, {'locked_cue'})])
def test_replacing_locked_captions_goes_by_the_option_of_the_window(studio, button, keep, changed):
    owner, dialog = studio()
    owner.project.cues[0].text = '別的字'          # only locked_cue and the track of S02 hold the words
    owner.session.selected_cue_id = 'locked_cue'
    dialog.lock_box.setChecked(keep)
    _lock(owner, 'S02')
    found = _find(dialog, '迪莫', '迪摩')
    assert found == (set() if keep else {'locked_cue', 'track_a', 'track_b'})
    getattr(dialog, button)()
    if not keep:
        _await(lambda: owner.session.undo_stack.count() == 1)
        changed = changed if button == '_do_replace_next' else found
    else:
        _await(lambda: _ready(dialog))
    assert {cue.id for cue in owner.project.cues if cue.text == '迪摩来了'} == changed
