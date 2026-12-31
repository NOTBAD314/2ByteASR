"""Hot Studio projection paths must see the same boundaries and live edits."""
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from twobyteasr.studio.parenting_ui import ParentCard
from twobyteasr.timeline import parenting
from twobyteasr.timeline.native_projection import _media_rows, unsupported_reason
from twobyteasr.timeline.studio_edit_sequence import VideoSegment, runtime_of

from .test_native_projection import opened


def test_unbound_card_needs_no_layer_index_but_reads_live_parent_and_locks(monkeypatch):
    project = opened(monkeypatch)
    track = project.video_tracks[0]
    clip = track.clips[1]
    live = {}
    page = SimpleNamespace(project=project, timeline=SimpleNamespace(selected_segment_ids=[]),
                           _selected_video_clip=lambda: (track, clip), _video_effects_preview_overrides=live,
                           _layer_family=lambda: pytest.fail("indexed all layers to display an unbound clip"))
    card = SimpleNamespace(page=page)
    kind, ids = ParentCard.target(card)
    assert (kind, ids) == ('clip', [clip.id])
    assert ParentCard._summary(card, kind, ids) == (None, None, False, 3)
    assert not ParentCard._locked(card, kind, ids)
    track.locked = True
    assert ParentCard._locked(card, kind, ids)
    family = parenting.Family.of(project)
    family.live_effects = live
    page._layer_family = lambda: family
    card._ref = lambda *a: ParentCard._ref(card, *a)
    live[clip.id] = {parenting.KEY: dict(kind="clip", clip_id="v0")}
    indexed, ref, mixed, count = ParentCard._summary(card, kind, ids)
    assert indexed is family and ref["clip_id"] == "v0" and not mixed and count == 3
    page.timeline.selected_segment_ids = ["v2", "v1"]
    kind, ids = ParentCard.target(card)
    assert ids == ["v1", "v2"] and ParentCard._summary(card, kind, ids)[2]
    clip.effects.update(live[clip.id])
    live[clip.id] = {parenting.KEY: None}
    assert ParentCard._summary(card, kind, ["v1"]) == (None, None, False, 3)


def test_colour_check_is_strict_at_both_edges_including_overlaps(monkeypatch):
    project = opened(monkeypatch)
    clips = project.video_tracks[0].clips
    clips[1].effects["colorGradeV1"] = {"keyframes": [100]}
    reason = "colour animation across the cut"
    assert not unsupported_reason(project, dict(op="ripple", start=4000, end=8000))
    assert unsupported_reason(project, dict(op="ripple", start=3999, end=4001)) == reason
    assert unsupported_reason(project, dict(op="ripple", start=7999, end=8001)) == reason
    clips.append(replace(clips[1], id="overlap", timeline_in_ms=1000, timeline_out_ms=5000))
    assert unsupported_reason(project, dict(op="split", id="video:v0", at=2000)) == reason


def test_media_splices_keep_identity_and_reject_duplicate_camouflaging_a_missing_clip(monkeypatch):
    track = opened(monkeypatch).video_tracks[0]
    a, b, c = track.clips
    changes = {row.id: (dict(asdict(row), _track=track.id), None) for row in (a, c)}
    kept, added = _media_rows(track, changes, type(a))
    assert len(kept) == 1 and kept[0] is b and not added
    with pytest.raises(ValueError, match="stale"):
        _media_rows(replace(track, clips=[a, b, a]), changes, type(a))
    with pytest.raises(ValueError, match="missing"):
        _media_rows(replace(track, clips=[a, b]), changes, type(a))


def test_source_lookup_keeps_published_clocks_stable_ties_and_first_occurrence(monkeypatch):
    runtime = runtime_of(opened(monkeypatch))
    spans = [(50, 70), (10, 90), (10, 60), (10, 60), (60, 100), (0, 20)]
    rows = [VideoSegment(str(i), "movie.mp4", a, b, i * 100, i * 100 + b - a)
            for i, (a, b) in enumerate(spans)]
    runtime.replace_native(replace(runtime.sequence, segments=rows))
    source = runtime._source_segment_index
    assert runtime.visible_segments(20, 101) == (rows[1],)
    rows[0].source_in_ms = 65  # The interval clocks are captured before the first reverse lookup.
    assert source.query(50, 51) == (rows[2], rows[3], rows[1], rows[0])
    assert runtime.segment_for_source(55) is rows[0]
    assert source.query(60, 61) == (rows[1], rows[0], rows[4])
    runtime.replace_native(replace(runtime.sequence, segments=rows[1:]))
    assert runtime.segment_for_source(55) is rows[1]
    assert source.query(55, 56)[-1] is rows[0]
