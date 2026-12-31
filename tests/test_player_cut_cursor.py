"""The visible cursor can be later than the last retained video lookup."""
from types import SimpleNamespace as NS

import pytest

from twobyteasr.studio.studio_playback_flow import _display_playhead_time


@pytest.mark.parametrize("cursor, text", [(837, "00:00:00.837"), (4210, "00:00:04.210"), (21600000, "06:00:00.000")])
@pytest.mark.parametrize("editing", [False, True])
def test_both_time_displays_observe_the_cursor(cursor, text, editing):
    class Field:
        def __init__(self, value):
            self.value = value
            self.updates = 0

        def text(self):
            return self.value

        def hasFocus(self):
            return editing

        def setText(self, value):
            self.value = value
            self.updates += 1
    page = NS(position_label=Field("00:00:00.836"), timecode_input=Field("1:23"))
    for _ in range(2):
        _display_playhead_time(page, cursor)
    assert page.position_label.value == text and page.position_label.updates == 1
    assert page.timecode_input.value == ("1:23" if editing else text)
    assert page.timecode_input.updates == (0 if editing else 1)

@pytest.mark.parametrize('reason, expected', [
    ('confirmed',4904), ('fraction',4905), ('earlier',4895), ('outside',4895),
    ('expired',4895), ('other_source',4895), ('transition',4895), ('two_layers',4895),
    ('paused',4655), ('pending',4655), ('drag',4655), ('review',4655),
    ('project_clock',4895), ('last',6999), ('bad_mapping',4895), ('fast',4897),
])
def test_split_fallback_uses_current_unaltered_project_time(reason, expected):
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    position = {'earlier': 5.88, 'fraction': 5.90425, 'outside': 8.01, 'last': 7.9998,
                'fast': 6.794}.get(reason, 5.904)
    epoch = 5 if reason == 'expired' else 6
    actor = NS(observed_position=lambda:dict(position=position, paused=False, source_generation=epoch))
    video = NS(_paused=reason=='paused', _media_attached=True, _startup_state='READY', _clock_only=False,
        controller=actor, _project_time_mapping_enabled=reason=='project_clock', _media_path='identical.mp4',
        _playback_clock=NS(exact_seek_pending=reason=='pending', generation=6))
    layer = dict(mode='primary',source_path='changed.mp4' if reason=='other_source' else 'identical.mp4',
        transition_active=reason=='transition',timeline_in_ms=4000,timeline_out_ms=7000,source_in_ms=5000,
        source_out_ms=8000,source_ms=5700 if reason=='bad_mapping' else 5895,playback_rate=1.)
    if reason == 'fast':
        layer.update(playback_rate=2., source_ms=6790, source_out_ms=11000)
    page = NS(video=video, timeline=NS(playhead_ms=4895), _playback_mode='mapped',
              _timeline_scrub_active=reason=='drag', _review_playback=True if reason=='review' else None,
              _multitrack_preview_layers=lambda point:[layer]*(2 if reason=='two_layers' else 1))
    assert StudioPlaybackFlowMixin._live_split_cursor(page,4655) == expected
