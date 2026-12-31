"""User, 2026-12-23: MOSS PRO came back with 141 labels, and 「全部忽略」 blacked the window out for a minute.

Every action on all the small speakers is one calculation, one undo step and one history record
that says exactly what changed."""
import copy
import json
import os
import random
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.speaker_organization import apply_new_project_policy, speaker_edit_command
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                save_project)
from twobyteasr.recognition import speaker_recovery as recovery
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.studio.studio_speaker_roles import SetSpeakerRolesCommand, decide
from twobyteasr.timeline import studio_commands as commands


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def recording(labels=40, captions=400, seed=3):
    """Two people and many labels with a few short lines, as the service gave them."""
    rng, names = random.Random(seed), [f'S{i:02d}' for i in range(labels)]
    raw, cues = [], []
    for i in range(captions):
        who = names[2 + i // 4 % (labels - 2)] if i % 4 == 0 else names[0 if rng.random() < .9 else 1]
        start = i * 1000
        raw.append(dict(start=start / 1000, end=start / 1000 + .8, text=f'第{i}句话', speaker=who, utterance_id=i))
        cues.append(StudioCue(f'c{i}', start, start + 800, f'第{i}句话', speaker_id=who))
    project = SubtitleProject(media=StudioMedia('film.mp4', duration_ms=captions * 1000 + 5000), cues=cues,
                              speakers=[StudioSpeaker(name, name) for name in names])
    evidence = recovery.candidate_snapshot(raw, source='filetrans')
    evidence.update(allow_raw_recovery=False, processing=dict(mode='filetrans', status='completed'))
    project.generation_metadata['speaker_recovery'] = evidence
    apply_new_project_policy(project)
    project.validate()
    return project, names[2:]


def content(project):
    data = copy.deepcopy(project).to_dict()
    for key in ('updated_at', 'edit_sequence', 'video_tracks'):
        data.pop(key, None)
    data['studio_state'].pop(history.KEY, None)
    return json.loads(json.dumps(data, ensure_ascii=False, sort_keys=True))


def differences(a, b, path=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(a.keys() | b.keys()) for d in differences(a.get(k, '∅'), b.get(k, '∅'), f'{path}.{k}')]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f'{path}[{i}]')]
    return [] if a == b else [(path, str(a)[:120], str(b)[:120])]


def change(project, changes):
    snapshot = recovery.load_candidate_snapshot(project)
    return commands.SetCandidateRoleCommand(project, recovery.apply_candidate_roles(project, snapshot, changes))


def test_all_small_speakers_at_once_equal_one_after_another():
    project, small = recording()
    together = recovery.apply_candidate_roles(project, recovery.load_candidate_snapshot(project),
                                              [(key, 'ignore') for key in small])
    single = project
    for key in small:
        single = recovery.apply_candidate_role(single, single.generation_metadata['speaker_recovery'], key, 'ignore')
    assert content(together) == content(single)
    assert {cue.speaker_id for cue in together.cues} == {'S00', 'S01'} and len(together.speakers) == 2
    kept = together.generation_metadata['speaker_recovery']['cue_cache']
    assert sum(len(kept[key]) for key in small) == 100          # nothing is thrown away
    back = recovery.apply_candidate_roles(together, together.generation_metadata['speaker_recovery'],
                                          [(key, 'unconfirmed') for key in small])
    assert [(c.id, c.speaker_id, c.text) for c in back.cues] == [(c.id, c.speaker_id, c.text) for c in project.cues]


def test_the_evidence_is_read_once_for_any_number_of_speakers(monkeypatch):
    project, small = recording()
    snapshot = recovery.load_candidate_snapshot(project)
    counted = []
    for name in ('_check_rows', 'detached_snapshot', 'candidate_labels'):
        original = getattr(recovery, name)
        monkeypatch.setattr(recovery, name, lambda value, name=name, original=original: counted.append(name) or original(value))
    result = recovery.apply_candidate_roles(project, snapshot, [(key, 'ignore') for key in small])
    assert len(result.speakers) == 2 and sorted(counted) == ['_check_rows', 'candidate_labels', 'detached_snapshot']


def test_the_snapshot_and_the_project_stay_as_they_were():
    project, small = recording()
    snapshot = recovery.load_candidate_snapshot(project)
    before, held = content(project), json.dumps(snapshot, sort_keys=True)
    for role in ('ignore', 'game', 'merge:S00', 'main'):
        recovery.apply_candidate_roles(project, snapshot, [(key, role) for key in small])
        assert content(project) == before and json.dumps(snapshot, sort_keys=True) == held


def actions(project, small):
    cues = [cue.id for cue in project.cues if cue.speaker_id == 'S00'][:7]
    yield 'ignore all', lambda: change(project, [(key, 'ignore') for key in small])
    yield 'restore five', lambda: change(project, [(key, 'unconfirmed') for key in small[:5]])
    yield 'group', lambda: SetSpeakerRolesCommand(project, decide(project), '整理')
    yield 'game', lambda: change(project, [(key, 'game') for key in small[:3]])
    yield 'merge labels', lambda: change(project, [('S01', 'merge:S00')])
    yield 'rename', lambda: commands.SetSpeakerCommand(project, 'S00', dict(name='兔白', name_color='#ff8800'))
    yield 'hide', lambda: commands.SetSpeakersVisibilityCommand(project, ['S00'])
    yield 'host', lambda: commands.SetHostSpeakerCommand(project, 'S00')
    yield 'assign', lambda: commands.AssignSpeakerCommand(project, cues, small[4])
    yield 'merge two', lambda: commands.MergeSpeakerCommand(project, small[4], 'S00')
    yield 'board merge', lambda: speaker_edit_command(project, [small[3]], target='S00', rename='主播', label='合并')


def test_the_history_walks_over_every_speaker_action(tmp_path):
    project, small = recording()
    page = QWidget()
    page.project = project
    stack = history.HistoryStack(page)
    states = [content(project)]
    for name, make in actions(project, small):
        before = content(project)
        stack.push(command := make())
        assert not getattr(command, 'error', ''), name
        assert content(project) != before, name
        states.append(content(project))
        assert len(stack.graph['nodes']) == len(states) - 1
    for state in reversed(states[:-1]):
        stack.undo()
        assert differences(content(project), state) == [], (stack.index(), stack.redoText())
    while stack.canRedo():
        stack.redo()
    assert differences(content(project), states[-1]) == []
    # Across a save: the history has to say exactly what each step changed, on its own.
    again = QWidget()
    again.project = load_project(save_project(project, tmp_path / 'p.2byteproj'))
    walker = history.HistoryStack(again)
    graph = history.journal(again.project)
    order, node = [], graph['head']
    while node != history.ROOT:
        order.append(node)
        node = graph['nodes'][node]['parent']
    for target, state in zip((*order[1:], history.ROOT), reversed(states[:-1])):
        assert walker.checkout(target)
        assert differences(content(again.project), state) == [], graph['nodes'].get(target, {}).get('label')
    assert walker.checkout(order[0]) and differences(content(again.project), states[-1]) == []


def test_one_ignored_speaker_is_a_small_history_record():
    project, small = recording()
    page = QWidget()
    page.project = project
    stack = history.HistoryStack(page)
    stack.push(change(project, [(small[0], 'ignore')]))
    node, = stack.graph['nodes'].values()
    size = len(json.dumps(list(node['delta']), ensure_ascii=False))
    assert size * 10 < len(json.dumps(content(project), ensure_ascii=False))


@pytest.fixture
def manager():
    from tests.test_speaker_manager_cards import _page
    from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
    project, small = recording(labels=60)
    page = _page(project)
    page.timeline = SimpleNamespace(locked_speakers=())
    dialog = SpeakerManagerDialog(page)
    dialog.show()
    QApplication.processEvents()
    yield dialog, page, small
    dialog.close()
    page.deleteLater()
    QApplication.processEvents()


def counted(dialog):
    """Captions in the boxes of speakers that still have captions."""
    return sum(dialog._data[key]['count'] for kind in dialog.boxes for key in dialog._box_keys(kind)
               if dialog._data[key]['present'])


def test_scattered_voices_are_one_row_that_opens(manager):
    dialog, page, small = manager
    assert len(dialog.tiles) < 10 and set(dialog._folded['main']) == set(small)
    assert dialog.boxes['main'].fold.isVisible() and str(len(small)) in dialog.boxes['main'].fold.text()
    assert set(dialog._box_keys('main')) == {'S00', 'S01', *small}      # an action on the box still means everyone
    dialog.boxes['main'].fold.click()
    assert set(dialog.tiles) == {'S00', 'S01', *small}
    dialog.boxes['main'].fold.click()
    assert set(dialog.tiles) == {'S00', 'S01'}
    dialog.speaker_filter.setText(small[7])                             # a search looks at them too
    assert [key for key, tile in dialog.tiles.items() if not tile.isHidden()] == [small[7]]
    dialog.speaker_filter.clear()
    assert set(dialog.tiles) == {'S00', 'S01'}
    dialog.refresh(small[3])                                            # asked for by name: shown
    assert set(dialog.tiles) == {'S00', 'S01', small[3]}


def test_the_whole_group_moves_at_once_and_comes_back(manager):
    dialog, page, small = manager
    before = content(page.project)
    dialog._organize(None)
    grouped, index = content(page.project), page.undo_stack.index()
    assert set(dialog._box_keys('secondary')) == set(small)
    dialog.group_ignore_button.click()
    assert content(page.project) == grouped                             # the click itself only says what comes
    assert dialog.status.text() and not dialog.group_ignore_button.isEnabled()
    dialog.group_ignore_button.click()                                  # a second click changes nothing
    for _ in range(3):
        QApplication.processEvents()
    assert page.undo_stack.index() == index + 1
    assert set(dialog._box_keys('ignore')) == set(small) and dialog._box_keys('secondary') == []
    page.undo_stack.undo()
    dialog.refresh()                            # this page has no Studio that says so
    assert differences(content(page.project), grouped) == []
    assert set(dialog._box_keys('secondary')) == set(small)
    page.undo_stack.undo()
    assert differences(content(page.project), before) == []


def test_nobody_stays_behind_after_their_captions_went_to_someone_else(manager):
    """User, 2026-12-23: 134 speakers in the title, 135 cards; 2489 captions, 2549 on the cards. The extra
    card was a label whose captions already belonged to the host."""
    dialog, page, small = manager
    total = len(page.project.cues)
    assert counted(dialog) == total
    page.undo_stack.push(commands.MergeSpeakerCommand(page.project, 'S01', 'S00'))
    dialog.refresh()
    shown = [key for kind in dialog.boxes for key in dialog._box_keys(kind)]
    assert 'S01' not in shown and len(shown) == len(page.project.speakers) and counted(dialog) == total
    dialog._delete_speakers(set(small[:5]))
    shown = [key for kind in dialog.boxes for key in dialog._box_keys(kind)]
    assert not set(small[:5]) & set(shown) and counted(dialog) == len(page.project.cues) < total
    page.undo_stack.undo()
    page.undo_stack.undo()
    dialog.refresh()
    assert counted(dialog) == total and 'S01' in dialog._box_keys('main')


def test_the_counts_say_where_every_label_went(manager):
    import re
    dialog, page, small = manager
    dialog._apply_move(small[:6], 'ignore')
    dialog._merge_many(small[6:9], 'S00')
    lines = dialog._counted()
    numbers = [int(re.search(r'(\d+) 个', line)[1]) for line in lines if re.search(r'：\d+ 个', line)]
    assert numbers[0] == 60 == sum(numbers[1:]) and 6 in numbers and 3 in numbers
    assert '60' in dialog.summary_label.text() and str(len(page.project.speakers)) in dialog.summary_label.text()


def test_labels_of_three_requests_are_named_as_such():
    from twobyteasr.studio.studio_speaker_manager import _source_name
    assert _source_name({'status': 'native'}, {'qwen_asr_api_model': 'moss-transcribe-diarize-pro'}) == 'MOSS Pro'
    assert _source_name({'backend': 'ecapa'}, {'qwen_asr_api_model': 'moss-transcribe-diarize-pro'}) != 'MOSS Pro'
    assert _source_name({'status': 'native'}, {}) and _source_name({'status': 'native'}) != 'MOSS Pro'


def recognised(gaps=30, *, review=None, overlapping=()):
    """What a recognition hands over: one host, two others, and gaps filled under labels of their own."""
    from twobyteasr.projects.studio_project import project_from_runtime_cues
    raw, at = [], 0.
    for i in range(200):
        who = 'R001_S04' if i % 9 else ('R001_S01' if i % 18 else 'R002_S01')
        raw.append(dict(start=at, end=at + 1.5, speaker=who, text=f'第{i}句'))
        at += 2
    for i in range(gaps):
        begin = 1.55 + i * 6
        raw.append(dict(start=begin, end=begin + .4, speaker=f'RECOVERY_{round(begin * 16000)}_FIRERED', text=f'补{i}'))
    for i in overlapping:
        raw.append(dict(start=1.55 + i * 6, end=1.95 + i * 6, speaker=f'RECOVERY_{i}_API_S00', text=f'同时{i}'))
    raw.sort(key=lambda row: row['start'])
    evidence = recovery.candidate_snapshot(raw, source='filetrans')
    evidence.update(allow_raw_recovery=False, processing=dict(mode='filetrans', status='completed'))
    cues = [SimpleNamespace(cue_id=f'c{i}', start=row['start'], end=row['end'], text=row['text'], speaker=row['speaker'])
            for i, row in enumerate(raw)]
    if review:
        evidence['processing']['voiceprint_review'] = review(raw, cues)
    return project_from_runtime_cues('film.mp4', cues, generation_metadata={'speaker_recovery': evidence}), raw


def test_every_filled_gap_is_not_a_person_of_its_own():
    """The real two-hour film: about 120 of its 141 labels were RECOVERY_<sample>_FIRERED."""
    project, raw = recognised()
    assert len({row['speaker'] for row in raw}) == 33 and len(project.speakers) == 4
    lane, = [speaker for speaker in project.speakers if speaker.id.startswith('RECOVERY_')]
    assert lane.name == '补识别·待确认'
    assert sum(cue.speaker_id == lane.id for cue in project.cues) == 30
    assert [cue.text for cue in project.cues] == [row['text'] for row in raw]          # not a word is gone
    state = project.generation_metadata['speaker_recovery']
    assert not state.get('confirmed_by') and state['roles'][lane.id] == 'unconfirmed'
    # Any of them can be split off again, and the lane as a whole ignored and brought back.
    other = next(label for label, role in state['roles'].items() if role == 'merge:' + lane.id)
    split = recovery.apply_candidate_role(project, state, other, 'unconfirmed')
    assert len(split.speakers) == 5 and sum(cue.speaker_id == other for cue in split.cues) == 1
    gone = recovery.apply_candidate_role(project, state, lane.id, 'ignore')
    assert len(gone.cues) == len(raw) - 30
    back = recovery.apply_candidate_role(gone, gone.generation_metadata['speaker_recovery'], lane.id, 'unconfirmed')
    assert [(c.id, c.speaker_id, c.text) for c in back.cues] == [(c.id, c.speaker_id, c.text) for c in project.cues]


def test_a_corrected_line_survives_ignoring_and_bringing_back():
    """The labels gathered in the lane kept the captions as they were on that day, and won."""
    project, _raw = recognised()
    lane = next(speaker.id for speaker in project.speakers if speaker.id.startswith('RECOVERY_'))
    line, gone = [cue for cue in project.cues if cue.speaker_id == lane][3:5]
    line.text = '我亲手改过的这一句'
    project.cues.remove(gone)
    ignored = recovery.apply_candidate_role(project, project.generation_metadata['speaker_recovery'], lane, 'ignore')
    state = ignored.generation_metadata['speaker_recovery']
    member = next(label for label, rows in state['cue_cache'].items() if label != lane and any(row['id'] == line.id for row in rows))
    for order in ([(lane, 'main')], [(member, 'main')], [(member, 'main'), (lane, 'main')]):
        back = recovery.apply_candidate_roles(ignored, state, order)
        assert [cue.text for cue in back.cues if cue.id == line.id] == ['我亲手改过的这一句'], order
        assert not any(cue.id == gone.id for cue in back.cues)
    assert len(recovery.apply_candidate_roles(ignored, state, [(lane, 'main')]).cues) == len(project.cues)


def test_voices_with_a_candidate_or_at_the_same_time_stay_apart():
    from twobyteasr.recognition import scoped_voiceprint as voices

    def review(raw, cues):
        likely = [row['speaker'] for row in raw if row['speaker'].endswith('FIRERED')][:2]
        return dict(version=voices.VERSION, groups=[['R001_S04', *likely]], automatic_groups=[],
                    cue_signature=voices.cue_signature(cues), pair_scores=[], conflicts=[])
    project, raw = recognised(review=review, overlapping=(4, 5))
    left = [speaker for speaker in project.speakers if speaker.id.startswith('RECOVERY_')]
    assert len(left) == 5                              # the lane, two with a candidate, two spoken at once
    report = project.generation_metadata['speaker_recovery']['processing']['voiceprint_review']
    assert report['cue_signature'] == voices.cue_signature(project.cues)       # the review still applies


def test_two_filled_gaps_stay_as_they_are():
    project, _raw = recognised(gaps=2)
    assert sum(speaker.id.startswith('RECOVERY_') for speaker in project.speakers) == 2


def test_a_gap_filled_inside_one_sentence_keeps_its_speaker():
    from twobyteasr.recognition.speech_coverage import fold_enclosed_recovery

    def row(start, end, speaker, text, **more):
        return dict(start=start, end=end, speaker=speaker, text=text, **more)

    def folded(*rows):
        payload = dict(segments=[dict(r) for r in rows], references=[dict(r) for r in rows])
        count = fold_enclosed_recovery(payload)
        assert payload['segments'] == payload['references']
        return count, [r['speaker'] for r in payload['segments']], payload
    host, fill = 'R001_S04', 'RECOVERY_100_FIRERED'
    count, speakers, payload = folded(row(0, 2, host, '我们今天先去'), row(2.1, 3, fill, '打那个'), row(3.2, 5, host, '本子。'))
    assert count == 1 and speakers == [host] * 3 and payload['segments'][1]['recovered_speaker'] == fill
    kept = [
        # the sentence was over; somebody may have answered
        (row(0, 2, host, '你去不去？'), row(2.1, 3, fill, '去'), row(3.2, 5, host, '那走吧')),
        (row(0, 2, host, 'I am done here.'), row(2.1, 2.9, fill, 'Really'), row(3.1, 5, host, "Yes, let's go.")),
        # an answer that ends by itself, or a transcript that never says where a sentence ends
        (row(0, 2, host, '这个你会不会打，'), row(2.1, 3, fill, '我不会。'), row(3.2, 5, host, '那我来。')),
        (row(0, 2, host, '你去不去'), row(2.1, 3, fill, '去啊'), row(3.2, 5, host, '那走吧')),
        (row(0, 2, host, ''), row(2.1, 3, fill, '打那个'), row(3.2, 5, host, '本子。')),
        # another person comes next, or speaks over it
        (row(0, 2, host, '我们今天先去'), row(2.1, 3, fill, '打那个'), row(3.2, 5, 'R001_S01', '本子')),
        (row(0, 2, host, '我们今天先去'), row(1, 2.9, 'R001_S01', '等一下'), row(2.1, 3, fill, '打那个'), row(3.2, 5, host, '本子')),
        # a pause on either side
        (row(0, 2, host, '我们今天先去'), row(2.6, 3, fill, '打那个'), row(3.2, 5, host, '本子')),
        # two voices in the fill (labels of two requests say nothing about each other), or a song
        (row(0, 2, host, '我们先去'), row(2.1, 2.5, 'RECOVERY_9_API_S00', '打'), row(2.6, 3, 'RECOVERY_88_API_S00', '不去'), row(3.1, 5, host, '本子。')),
        (row(0, 2, host, '我们今天先去'), row(2.1, 2.5, 'RECOVERY_9_S01', '打'), row(2.5, 3, 'RECOVERY_9_S02', '那个'), row(3.1, 5, host, '本子')),
        (row(0, 2, host, '我们今天先去'), row(2.1, 3, fill, '夜空中', background_music_evidence=True), row(3.2, 5, host, '本子')),
    ]
    for rows in kept:
        assert folded(*rows)[:2] == (0, [r['speaker'] for r in rows])


def test_the_line_breaker_can_join_what_the_fill_no_longer_separates():
    import subtitle_core as legacy
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.speech_coverage import fold_enclosed_recovery
    from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit

    def lines(fold):
        rows, at = [], 0.
        for text, speaker in (('我们今天先去', 'R001_S04'), ('打那个', 'RECOVERY_100_FIRERED'), ('本子吧。', 'R001_S04')):
            rows.append(dict(start=at, end=at + .2 * len(text), text=text, speaker=speaker))
            at += .2 * len(text) + .05
        payload = dict(segments=rows)
        if fold:
            assert fold_enclosed_recovery(payload) == 1
        segments = [SpeechSegment(i, r['start'], r['end'], r['text'], .9, [WordUnit(r['start'] + .2 * k, r['start'] + .2 * k + .2, c, .9)
                    for k, c in enumerate(r['text'])], speaker=r['speaker']) for i, r in enumerate(payload['segments'], 1)]
        with activate_runtime_context(RuntimeContext(task_language='zh', requested_language='zh', asr_settings_snapshot={
                'switches': {'use_ai_grouping': False}}), legacy=legacy):
            return [cue.text for cue in legacy.group_subtitles(segments, use_ai=False)]
    assert lines(False) == ['我们今天先去', '打那个', '本子吧。']
    # The local breaker keeps the source's own edge after 先去; the forced one behind 打那个 is gone.
    assert lines(True) == ['我们今天先去', '打那个本子吧。']


def test_a_filled_gap_is_named_by_where_it_is():
    from twobyteasr.projects.recovered_voices import place_ms, place_name
    assert place_ms('RECOVERY_2256000_S00') == 141_000 and '02:21' in place_name('RECOVERY_2256000_S00')
    assert '1:00:05' in place_name(f'RECOVERY_{3605 * 16000}_FIRERED')
    for other in ('S00', 'R001_S02', 'RECOVERY_OVERLAP_FIRERED', 'RECOVERY_UNCONFIRMED', '小明'):
        assert place_ms(other) is None and place_name(other) == ''
