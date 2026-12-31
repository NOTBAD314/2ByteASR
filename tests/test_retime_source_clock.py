"""Only a complete collection of identity segments can share a source clock."""
from types import SimpleNamespace

import pytest
from tests.test_clip_speed import film

from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_sequence_mapper import restore_source_seconds, source_to_timeline


@pytest.mark.parametrize('rate', [.125, .5, .75, 1.25, 1.5, 2., 4., 8.])
def test_full_source_continuity_does_not_mean_identity(film, rate):
    p = film.project
    assert sequence_of(p).is_linear_source()
    film.stack.push(clip_timing_command(p, [('V1', c.id) for c in film.main], rate=rate))
    seq = sequence_of(p)
    assert not seq.is_linear_source()
    assert seq.segments[-1].source_out_ms == 12000
    for i, segment in enumerate(seq.segments):
        project_ms = segment.timeline_in_ms + segment.duration_ms // 2
        point = source_to_timeline(seq, i * 4000 + 2000, segment=segment)
        assert abs(point.timeline_ms - project_ms) <= 1
        assert restore_source_seconds(seq, project_ms) == pytest.approx(4 * i + 2, abs=.002)
    film.stack.undo()
    assert sequence_of(p).is_linear_source()


def test_segments_with_equal_total_but_opposite_rate_changes_are_mapped(film):
    project = film.project
    film.stack.push(clip_timing_command(project, [('V1', film.main[0].id)], duration_ms=6000))
    film.stack.push(clip_timing_command(project, [('V1', film.main[1].id)], duration_ms=2000))
    sequence = sequence_of(project)
    assert sequence.timeline_duration_ms == sequence.source_duration_ms
    assert not sequence.is_linear_source()
    assert restore_source_seconds(sequence, 7000) == 6.


def test_waveform_window_uses_the_same_source_crop_as_a_trimmed_retime(film):
    from twobyteasr.studio.timeline_waveform_lanes import TimelineWaveformLanesMixin
    import numpy as np
    requests = []
    def read(a, b, width):
        requests.append((a, b, width))
        return None, np.ones((width, 2))
    p = film.project
    film.stack.push(clip_timing_command(p, [('V1', film.main[1].id)], rate=2))
    page = SimpleNamespace(project=p, cache=SimpleNamespace(read_window=read),
                           visible_start_ms=4300, visible_duration_ms=700)
    TimelineWaveformLanesMixin._waveform_pairs(page, 100)
    assert requests == [(4600, 6000, 100)]
