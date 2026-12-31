"""CF-14: when a cut leaves a millisecond of speech, its old ASR words are gone."""
from copy import deepcopy

from tests.writer_desk import Desk, needs_writer, spoken
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.studio_project import SubtitleProject, load_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.studio_caption_timeline import (
    KEY, recover_caption_words, ripple_caption_range, shift_caption,
)


def _data(movie):
    # c2 and the Q/W boundaries in fb89c88c8:qa/core/corpus/bug-14-word-times-on-reopen.json.
    text = '续看情明还情事趣事的边明'
    edges = [5316, 5613, 5911, 6208, 6506, 6803, 7101, 7398, 7696, 7993, 8291, 8588, 8886]
    return spoken(movie, [('c2', edges[0], edges[-1], list(zip(text, edges, edges[1:])))])


def _receipt(project):
    return project.studio_state[KEY]['instances']['c2']


def test_cut_words_stay_absent_while_moving_the_remainder(tmp_path):
    project = SubtitleProject.from_dict(_data(tmp_path / 'film.mp4'))
    ripple_caption_range(project, 0, 1560)
    ripple_caption_range(project, 3757, 23140)
    cue, = project.cues
    assert (cue.start_ms, cue.end_ms) == (3756, 3757)
    assert _receipt(project)['word_alignment'] == 'no_complete_surviving_token'
    for delta in (100, -50, -50):
        assert cue_words(project, cue) == ((), 'no_complete_surviving_token')
        shift_caption(project, cue, delta)
        assert _receipt(project)['words'] == _receipt(project)['word_base_words'] == []
        assert recover_caption_words(project, allow_realign=False) == 0
    assert (cue.start_ms, cue.end_ms) == (3756, 3757)


def test_open_keeps_cut_receipt_but_undo_restores_measured_words(tmp_path, monkeypatch):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    movie = tmp_path / 'film.mp4'
    movie.write_bytes(b'x')
    desk = Desk(_data(movie), tmp_path / 'cut.2byteproj', rust=True)
    try:
        desk.cut(0, 1560)
        whole = deepcopy(_receipt(desk.project))
        assert len(whole['words']) == 12 and whole['words'][0]['start_ms'] == 3756
        desk.cut(3757, 23140)
        kept = deepcopy(_receipt(desk.project))
        assert kept['word_alignment'] == 'no_complete_surviving_token'
        assert kept['words'] == kept['word_base_words'] == []
        assert kept['needs_review'] == 'ripple_boundary_requires_manual_text_review:no_complete_surviving_token'
        desk.save()
        assert desk.path.read_bytes()[:8] == b'2BYTES01'
        for _ in range(2):
            loaded = load_project(desk.path)
            assert _receipt(loaded) == kept
            assert _receipt(prepare(loaded)) == kept
        desk.stack.undo()
        assert _receipt(desk.project) == whole
        assert len(cue_words(desk.project, desk.project.cues[0])[0]) == 12
        desk.stack.redo()
        assert _receipt(desk.project) == kept
    finally:
        desk.close()
