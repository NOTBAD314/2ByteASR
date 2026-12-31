"""Verify the projection actually used by Studio, including baseline recovery."""
import os
from types import SimpleNamespace as NS

import pytest

from twobyteasr.studio.timeline_caption_index import TimelineCaptionIndexMixin, _geometry_keys
from twobyteasr.timeline.caption_interval_tree import CaptionTree
from twobyteasr.timeline import native_intervals


@pytest.mark.skipif(not os.environ.get("TWOBYTE_TIMELINE_DLL"), reason="Rust timeline not configured")
def test_lane_rejects_out_of_band_sync():
    view = NS(project=NS(_studio_state_runtime=NS(playback_revision=3)))
    row = NS(id="clip", timeline_in_ms=0, timeline_out_ms=80, source_in_ms=0)
    lane = NS(id="V1", clips=[row])
    assert native_intervals.media(view, lane, 0, 1) == [row]
    index = view._native_lanes[2][id(lane)].index
    assert index.sync([("clip", "V1", 90, 100, 0)])
    assert native_intervals.media(view, lane, 0, 1) is None
    assert native_intervals.media(view, lane, 0, 1) == [row]


def test_never_force_unbounded_changed_ids():
    class Lazy:
        def __len__(self):
            raise AssertionError("full tree comparison")

    assert _geometry_keys(NS(local_geometry_ids=(), local_caption_state=True,
                             affected_cue_ids=Lazy())) is None


def _tree(size=2500, shift=0):
    return CaptionTree.capture(NS(id=str(i), speaker_id="a", start_ms=i*10 + (shift if i==0 else 0),
                                  end_ms=i*10+9) for i in range(size))


class View(TimelineCaptionIndexMixin):
    def __init__(self):
        self.project = NS(studio_state={"speaker_track_order": ["a"]}, speakers=[])
        self._tree_group_project = self.project
        self._group_members = ()
        self._dense_cue_span_cache = {}
        self.translation_selected_ids = set()

    def _refresh_project_extent(self):
        pass


@pytest.mark.skipif(not os.environ.get("TWOBYTE_TIMELINE_DLL"), reason="Rust timeline not configured")
@pytest.mark.parametrize("managed", [False, True])
def test_adjacent_adoption_and_recovery(monkeypatch, managed):
    view, other = View(), View()
    old, new = _tree(), _tree(shift=3)
    runtime = NS(_caption_tree=old, language_source_revision=1, revision=1)
    assert view._adopt_caption_tree(runtime) and other._adopt_caption_tree(runtime)
    index = view._native_caption[1]
    delta = NS(previous_tree_id=id(old), caption_revision=NS(tree=new), revision=2,
               local_geometry_ids=() if managed else ("0",), local_caption_state=managed,
               affected_cue_ids=frozenset({"0"}))
    runtime.last_delta, runtime._caption_tree, runtime.revision = delta, new, 2
    with monkeypatch.context() as patch:
        patch.setattr(CaptionTree, "__iter__", lambda self: pytest.fail("full replace"))
        assert view._adopt_caption_tree(runtime)
        assert view._native_caption[1] is index
        assert index.point(1) == []
        assert other._native_caption[1].point(1) == ["0"]
    # Out-of-band revision change invalidates even a matching immutable root.
    assert index.sync([("0", "a", 0, 9, 0)])
    assert native_intervals.captions(view, 0, 1, new) is None
    assert view._adopt_caption_tree(runtime)
    assert view._native_caption[1].point(1) == []
    # A stale delta must never drive a partial update.
    runtime.revision += 1
    delta.previous_tree_id, delta.caption_revision.tree = id(new), old
    delta.local_geometry_ids = ("1",)
    runtime._caption_tree = old
    assert view._adopt_caption_tree(runtime)
    assert view._native_caption[1].point(1) == ["0"]
    view._native_caption[1].close()
    assert native_intervals.captions(view, 0, 1, old) is None
    assert view._native_caption is None
