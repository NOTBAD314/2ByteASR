"""End-of-clip handover and ownership of an embedded base."""
from types import SimpleNamespace

import pytest

from twobyteasr.studio.studio_playback_flow import _retained_preview_ms
from twobyteasr.studio.studio_qt_preview import QtEmbeddedVideoController


@pytest.mark.parametrize('end,cursor,logical,has_picture,expected', [
    (837, 837, 837, True, 836), (3056, 3056, 3056, True, 3055),
    (3100, 4210, 4210, True, 3099), (3100, 3100, 4210, True, 3099),
    (3100, 3099, 4210, True, None), (1, 1, 1, True, 0),
    (5000, 4210, 5000, True, None), (5000, 5000, 5000, False, None),
    (0, 0, 0, False, None),
])
def test_cursor_only_samples_a_retained_interval(end, cursor, logical, has_picture, expected):
    calls = []
    def picture(ms):
        calls.append(ms)
        return [object()] if has_picture else []
    plan = SimpleNamespace(duration_ms=logical, graph_duration_ms=end, video_at=picture)
    assert _retained_preview_ms(plan, cursor) == expected
    assert calls == ([end-1] if 0 < end <= cursor else [])


@pytest.mark.parametrize('live,loaded,first,empty,path,want', [
    (True, True, True, False, 'sample.mov', True),
    (False, True, True, False, 'sample.mov', False),
    (True, False, True, False, 'sample.mov', False),
    (True, True, False, False, 'sample.mov', False),
    (True, True, True, True, 'sample.mov', False),
    (True, True, True, False, 'other.mov', False),
])
def test_embedded_binding_only_matches_its_own_source(live, loaded, first, empty, path, want):
    fake = SimpleNamespace(running=live, _loaded=loaded, _first_frame=first,
                           _properties={'path': path},
                           surface=SimpleNamespace(frame=SimpleNamespace(isNull=lambda: empty)))
    assert QtEmbeddedVideoController.owns_video_picture(fake, 'sample.mov') is want
