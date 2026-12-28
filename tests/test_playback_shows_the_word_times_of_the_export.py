"""Word by word captions move at the same times during playback as in the exported file.

The frames prepared for playback come from a render revision, which leaves the recognition
rows out. They have to show a word exactly when the export does, and nothing where it shows
nothing: a word whose source is gone, or whose time was only spread over the line, never moves.
"""
import copy
import os
import pickle
import re
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import DirtyDomain as D, StateDelta, state_for
from twobyteasr.recognition.cue_forced_alignment import evidence_row
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.rendering.caption_display_actor import wire_revision
from twobyteasr.rendering.caption_playback_cache import PlaybackCaptionCache, materialize_captions
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.studio_edit_sequence import sequence_of

TEXT = '你还好吗 走吧'
STEP = 3000
MOVING = ('karaoke_highlight', 'word_reveal', 'word_current')
ESTIMATE = {'word_timing': {'basis': 'uniform_display_estimate'}}


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def spoken(index):
    """A time for every letter; the pauses between them are never the same."""
    start, words = index*STEP + 200, []
    for place, letter in enumerate(TEXT.replace(' ', '')):
        words.append(dict(text=letter, start_ms=start, end_ms=start + 150 + 10*place))
        start += 260 + 30*place
    return words


def film(count=3, mode='karaoke_highlight'):
    project = SubtitleProject(
        StudioMedia('', duration_ms=count*STEP),
        cues=[StudioCue(f'c{i}', i*STEP, i*STEP + 2600, TEXT, effect_id='words', evidence_refs=[f'heard:{i}'])
              for i in range(count)],
        asr_evidence={f'heard:{i}': dict(words=spoken(i), note='only in the row') for i in range(count)})
    project.effects['words'] = {'word_highlight': {'type': mode}, 'entry': {'type': 'none'}, 'exit': {'type': 'none'}}
    project.validate()
    ensure_independent_captions(project)
    return project


def frame(cache, revision, cue_id):
    """The caption as the preparing thread leaves it for the playing picture."""
    cache.prepare(revision, (cue_id,), 1280, 720)
    end = time.monotonic() + 20
    while cache.prepared(revision, cue_id, 1280, 720) is None and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.005)
    assert cache.failure(revision, cue_id, 1280, 720) is None
    return cache.prepared(revision, cue_id, 1280, 720).snapshot


def played(revision, cue_id, cache=None):
    own = cache or PlaybackCaptionCache()
    try:
        plan = frame(own, revision, cue_id).word_animation
    finally:
        if cache is None:
            own.close()
    ends = plan['mode'] == 'word_current'
    return [time for span in plan['spans'] for time in ((span['start_ms'], span['end_ms']) if ends else (span['start_ms'],))]


def exported(project, index):
    """When the colours or letters of a caption change in the ASS file, from its own start."""
    line = [line for line in compile_ass(project).splitlines() if line.startswith('Dialogue:')][index]
    return [int(at) for at in re.findall(r'\\t\((\d+),', line)]


def commit(store, dirty, ids=(), **options):
    revision = store.render.revision_id + 1
    store.consume(StateDelta('t', dirty | D.AUTOSAVE, frozenset(ids), frozenset(), (), '', '', revision), **options)


@pytest.mark.parametrize('mode', MOVING)
def test_playback_and_export_move_the_words_together(mode):
    project = film(mode=mode)
    revision = StudioRevisionStore(project).render
    for index in range(3):
        times = [time - index*STEP for word in spoken(index)
                 for time in ((word['start_ms'], word['end_ms']) if mode == 'word_current' else (word['start_ms'],))]
        assert played(revision, f'c{index}') == exported(project, index) == times


def test_a_long_opened_project_plays_its_words_and_edits_do_not_lend_the_recognition(tmp_path):
    project = load_project(save_project(film(90), tmp_path/'film.2byteproj'))
    bind_studio_reader(project)
    owner, store, stack = vars(project)['_formal_owner'], StudioRevisionStore(project), QUndoStack()
    state_for(project).subscribe(store.consume)
    cache = PlaybackCaptionCache()
    try:
        heard = [word['start_ms'] - 40*STEP for word in spoken(40)]
        assert played(store.render, 'c40', cache) == heard
        stack.push(SetCueFieldsCommand(project, 'c12', {'text': '改过的字幕'}, 'Edit subtitle'))
        assert played(store.render, 'c40', cache) == heard
        assert played(store.render, 'c12', cache) == []           # other words were spoken there
        stack.undo()
        assert played(store.render, 'c12', cache) == [word['start_ms'] - 12*STEP for word in spoken(12)]
        commit(store, D.ADVANCED_PREVIEW)                         # a new look captures the revision anew
        assert played(store.render, 'c40', cache) == heard
        assert not owner.legacy and 'asr_evidence' not in owner.exposed
    finally:
        cache.close()
    assert exported(project, 40) == heard


def spread(index):
    """The old MOSS rows: every letter gets the same share of the line."""
    start = index*STEP + 200
    return [dict(text=letter, start_ms=start + 300*place, end_ms=start + 300*(place + 1))
            for place, letter in enumerate(TEXT.replace(' ', ''))]


def lose(project):
    del project.asr_evidence['heard:1']


def estimate(project):
    project.asr_evidence['heard:1']['caption_arbitration'] = copy.deepcopy(ESTIMATE)


def old_estimate(project):
    project.asr_evidence['heard:1'].update(primary_source='moss', words=spread(1),
        caption_arbitration={'timing_evidence': {'independent_acoustic': False}})


def degrade(project):
    project.asr_evidence['heard:1']['caption_arbitration'] = {'timing_degradation': {'display_estimates': True}}


@pytest.mark.parametrize('damage,status', [
    (lose, 'word_source_missing'),
    (estimate, 'legacy_uniform_display_estimate_not_acoustic'),
    (old_estimate, 'legacy_uniform_display_estimate_not_acoustic'),
    (degrade, 'legacy_uniform_display_estimate_not_acoustic'),
])
def test_words_nobody_measured_stand_still_in_both(damage, status):
    project = film()
    damage(project)
    revision = StudioRevisionStore(project).render
    assert played(revision, 'c1') == exported(project, 1) == []
    cache = PlaybackCaptionCache()
    try:
        assert frame(cache, revision, 'c1').word_animation['status'] == status
    finally:
        cache.close()
    assert played(revision, 'c2') == exported(project, 2) != []


def heard_apart(project):
    project.asr_evidence['heard:1']['caption_arbitration'] = {**copy.deepcopy(ESTIMATE), 'acoustic_words': spoken(1)}


def aligned(project):
    estimate(project)
    alignment = dict(text=TEXT, segments=[], boundaries=[], units_char=[], units_word=[])
    project.asr_evidence['cue-align:c1'] = evidence_row('c1', STEP, STEP + 2600, 'S01', alignment)
    project.cues[1].evidence_refs = ['cue-align:c1', 'heard:1']


@pytest.mark.parametrize('proof', [heard_apart, aligned])
def test_an_estimate_with_better_proof_beside_it_moves_in_both(proof):
    project = film()
    proof(project)
    assert played(StudioRevisionStore(project).render, 'c1') == exported(project, 1) != []


def test_a_source_that_goes_and_comes_back_changes_only_the_frames_with_moving_words():
    project = film()
    project.cues[2].effect_id = 'none'
    store, cache = StudioRevisionStore(project), PlaybackCaptionCache()
    try:
        heard = exported(project, 1)
        still = frame(cache, store.render, 'c2')
        assert played(store.render, 'c1', cache) == heard != []
        row = project.asr_evidence.pop('heard:1')
        commit(store, D.CUE_MODEL)
        assert played(store.render, 'c1', cache) == exported(project, 1) == []
        project.asr_evidence['heard:1'] = copy.deepcopy(row)              # undo puts an equal copy back
        commit(store, D.CUE_MODEL)
        assert played(store.render, 'c1', cache) == exported(project, 1) == heard
        assert cache.full_rebuilds == ['first']
        before = materialize_captions(store.render)[0]
        project.asr_evidence.pop('heard:1')
        commit(store, D.CUE_MODEL)
        after, kept, reason = materialize_captions(store.render, before)
        assert kept == {'c2'} and not reason                              # nothing moves there
        assert all(new is old for new, old in zip(after.project.cues, before.project.cues))
        assert frame(cache, store.render, 'c2') == still
    finally:
        cache.close()


def test_a_source_lost_while_the_page_was_hidden_is_noticed_by_the_next_cut():
    project = film(90)
    project.video_tracks[0].locked = False
    sequence_of(project).video_track_locked = False
    store = StudioRevisionStore(project)
    assert played(store.render, 'c40') != []
    del project.asr_evidence['heard:40']
    commit(store, D.CUE_CONTENT, prepare_render=False)                    # as a hidden page does it
    deltas = []
    state_for(project).subscribe(lambda delta: (deltas.append(delta), store.consume(delta)))
    ripple_ranges_command(project, [(60*STEP, 61*STEP)]).redo()
    assert deltas[-1].caption_revision is not None                        # only the captions were handed over
    assert played(store.render, 'c40') == exported(project, 40) == []
    assert played(store.render, 'c41') == exported(project, 41) != []


def test_the_recognition_rows_stay_out_of_the_render_revision():
    project = film()
    revision = StudioRevisionStore(project).render
    assert [reference for reference, _kind in revision.word_sources] == ['heard:0', 'heard:1', 'heard:2']
    assert b'only in the row' not in pickle.dumps(revision)
    assert b'heard:' in pickle.dumps(revision.word_sources)
    assert wire_revision(revision).word_sources == ()                     # display cues never ask for them


def test_an_edit_looks_only_into_new_recognition_rows(monkeypatch):
    from twobyteasr.recognition import word_sources
    project = film()
    store, asked = StudioRevisionStore(project), []
    kind = word_sources.source_kind
    monkeypatch.setattr(word_sources, 'source_kind', lambda row: (asked.append(row), kind(row))[1])
    project.cues[0].text = '改过'
    commit(store, D.CUE_CONTENT, ['c0'])
    assert asked == []
    project.asr_evidence['again'] = dict(words=spoken(1), caption_arbitration=copy.deepcopy(ESTIMATE))
    commit(store, D.CUE_MODEL)
    assert asked == [project.asr_evidence['again']]
    assert dict(store.render.word_sources) == {
        'again': word_sources.ESTIMATED, 'heard:0': '', 'heard:1': '', 'heard:2': ''}
