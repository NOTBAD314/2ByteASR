"""One batch need not replace the clips' individual pitch choices."""
from copy import deepcopy

import pytest
from PySide6.QtWidgets import QApplication
from tests.test_clip_speed import film
from tests.test_clip_speed_panel import setup
from twobyteasr.timeline.clip_speed import clip_timing_command


def test_change_only_the_speed_for_mixed_pitch_settings(film):
    p = film.project
    keys = [('V1', c.id) for c in film.main]
    film.stack.push(clip_timing_command(p, keys[:1], pitch_cents=350))
    film.stack.push(clip_timing_command(p, keys[1:2], preserve_pitch=False))
    before = deepcopy([c.effects for c in film.main])
    film.stack.push(clip_timing_command(p, keys, rate=2, keep_pitch=True))
    assert [c.effects for c in film.main] == before
    assert [c.timeline_out_ms for c in film.main] == [2000, 4000, 6000]
    film.stack.push(clip_timing_command(p, keys, rate=1, keep_pitch=True))
    assert [c.effects for c in film.main] == before
    with pytest.raises(ValueError, match='音高'):
        clip_timing_command(p, keys, rate=2, pitch_cents=300, keep_pitch=True)


def test_mixed_audio_pitch_survives_speed_reset(film):
    ids = [film.put('音乐.mp3', start, start + 1200, 'Independent') for start in (0, 2000)]
    p = film.project
    lane = next(t for t in p.audio_tracks if t.name == 'Independent')
    keys = [(lane.id, key) for key in ids]
    film.stack.push(clip_timing_command(p, keys[:1], pitch_cents=-225, rate=2, ripple=False))
    film.stack.push(clip_timing_command(p, keys[1:], preserve_pitch=False, rate=2, ripple=False))
    before = deepcopy([film.find(k).effects for k in ids])
    film.stack.push(clip_timing_command(p, keys, rate=1, ripple=False, keep_pitch=True))
    assert [film.find(k).effects for k in ids] == before
    assert [film.when(k) for k in ids] == [(0, 1200), (2000, 3200)]


def test_mixed_selection_defaults_to_keep_then_removes_choice_on_single(setup):
    card, page, calls = setup
    clips = page.project.video_tracks[0].clips
    clips[0].effects = {'playbackPitchV1': {'mode': 'custom', 'cents': -225}}
    page.timeline.selected_segment_ids = {'a', 'b'}
    page.timeline.selection_count_changed.emit(2)
    QApplication.processEvents()
    assert card.pitch.currentData() == 'keep'
    assert not card.apply_button.isEnabled()
    card.presets[1.5].click()
    card.apply_button.click()
    assert calls[-1][1]['keep_pitch']
    page.timeline.selected_segment_ids = {'a'}
    page.timeline.selection_count_changed.emit(1)
    QApplication.processEvents()
    assert card.pitch.findData('keep') == -1
    assert card.pitch.currentData() == 'custom'


def test_secondary_video_has_no_primary_only_actions(setup):
    card, page, calls = setup
    import copy
    overlay = copy.deepcopy(page.project.video_tracks[0])
    overlay.id = 'V2'
    overlay.clips[0].id = 'overlay'
    page.project.video_tracks.append(overlay)
    page.timeline.selected_segment_ids = {'overlay'}
    page.timeline.selected_video_clip_id = 'overlay'
    page.timeline.selection_count_changed.emit(1)
    QApplication.processEvents()
    assert card.ripple.isHidden() and not card.ripple.isChecked()
    assert card.follow.isHidden() and not card.follow.isChecked()
    card.presets[2.].click()
    card.apply_button.click()
    assert calls[-1][0] == [('V2', 'overlay')]
    assert not calls[-1][1]['ripple'] and not calls[-1][1]['follow_captions']
