"""Local, revision-bound Studio queries must not walk the rest of the edit."""
from pathlib import Path
import os

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from scripts.verify_document_matched import fixture
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.timeline.studio_media_pool import media_graph_duration_ms
from twobyteasr.timeline.studio_selection import ClipSelection, expand_linked_selection


@pytest.fixture
def timeline(monkeypatch, request):
    if not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"):
        pytest.skip("requires unified sandbox and release worker")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    app = QApplication.instance() or QApplication([])
    path = Path(os.environ["TWOBYTE_UNIFIED_HOME"]) / "no-decode.mp4"
    raw=fixture(path, 256, 128)
    if getattr(request,'param',None)=='music':
        raw['audio_tracks'].append(dict(id='A2',name='music',clips=[
            dict(id='bed',asset_id='src',timeline_in_ms=900,timeline_out_ms=80900,
                 source_in_ms=0,source_out_ms=80000)]))
    project = SubtitleProject.from_dict(raw)
    own_loaded_project(project)
    bind_studio_reader(project)
    bind(project)
    timeline = WaveformTimeline()
    try:
        timeline.resize(1440, 420)
        timeline.thumbnail_requests_enabled = False
        timeline.set_project(project)
        timeline.set_tool_mode("selection")
        timeline.set_visible_window(256000, (timeline._content_right() - timeline.TRACK_HEADER_WIDTH) * 10)
        timeline.show()
        app.processEvents()
        yield timeline
    finally:
        timeline.close()
        release(project)


def test_linked_click_and_edges_are_local(timeline, monkeypatch):
    project = timeline.project
    plan = playback_plan(project)
    assert plan.linked_preview is not None
    expected = expand_linked_selection(project, ClipSelection(video_ids={"v64"}))
    class Guard(list):
        def __iter__(self):
            raise AssertionError("read a whole lane")
        def __reversed__(self):
            raise AssertionError("read a whole lane backwards")

    video, audio = project.video_tracks[0], project.audio_tracks[0]
    with monkeypatch.context() as m:
        for track in (video, audio):
            m.setattr(track, "clips", Guard(track.clips))
        assert media_graph_duration_ms(project) == 512000
        assert timeline._select_video_with_sound(video.clips[64], {"v64"}) == expected
        assert timeline._video_clip_at("V1", 260000).id == "v65"
        assert timeline._media_row_edges()["V1"] == timeline._media_row_edges()["A1"]
        joins = {}
        items = timeline._selection_items(expected, joins=joins)
        assert {item[1] for item in items} == {"v64", "a64"}
        assert joins == {("video", "v64"): (True, True), ("audio", "a64"): (True, True)}
        assert timeline._clips_near(video.clips, timeline._time_to_x(260000)) == video.clips[64:66]
    point = QPoint(round(timeline._time_to_x(258000)), round(timeline._video_track_rect("V1").center().y()))
    QTest.mouseClick(timeline, Qt.LeftButton, Qt.NoModifier, point)
    QApplication.processEvents()
    assert timeline.clip_selection() == expected
    assert timeline.selected_video_clip_id == "v64"


@pytest.mark.parametrize('timeline', ['linked','music'], indirect=True)
def test_razor_reuses_the_visible_media_clock(timeline,monkeypatch):
    p=timeline.project
    plan=playback_plan(p)
    assert bool(plan.linked_preview)==(len(p.audio_tracks)==1)
    video,audio=p.video_tracks[0],p.audio_tracks[0]
    from twobyteasr.timeline.media_lane_index import index_for
    for track in (video,audio):
        index=index_for(p,track)
        if hasattr(index,'linked_sounds') and track is audio:
            index.linked_sounds('v64')
    timeline.set_tool_mode('razor')
    point=QPoint(round(timeline._time_to_x(258000)),round(timeline._video_track_rect('V1').center().y()))
    class Guard(list):
        def __iter__(self):
            raise AssertionError('hover scanned the entire lane')
    with monkeypatch.context() as m:
        for track in (video,audio):
            m.setattr(track,'clips',Guard(track.clips))
        pairs=timeline._cut_candidates(near_ms=260000,radius=0)
        assert len([s for at,s in pairs if at==260000 and s.startswith(('A1 ', 'V1 '))])==4
        assert not any(s.startswith(('A1 ', 'V1 ')) for at,s in timeline._cut_candidates(
            {'v64','v65','a64','a65'},near_ms=260000,radius=.1))
        assert timeline._update_media_razor(point,Qt.NoModifier)
        cut=timeline._media_cut
        assert cut.split_ms==258000 and cut.clip_id=='v64' and cut.source_ms==58000
        assert cut.targets == (('video','V1','v64'),('audio','A1','a64'))


def test_unrelated_razor_family_does_not_rebuild_continuous_map(timeline, monkeypatch):
    from twobyteasr.timeline.studio_edit_sequence import runtime_of
    runtime=runtime_of(timeline.project)
    with monkeypatch.context() as m:
        m.setattr(runtime.sequence,'segment_lineage',{'v2':['v1','v0']})
        assert all(timeline._has_razor_family(key) for key in ('v0','v1','v2'))
        assert not timeline._has_razor_family('v64')
        runtime.sequence.segment_lineage['v2']=['v64']
        m.setattr(runtime,'revision',runtime.revision+1)
        assert timeline._has_razor_family('v64') and not timeline._has_razor_family('v0')


def test_linkage_lock_and_detached_tail(timeline):
    project = timeline.project
    video, audio = project.video_tracks[0], project.audio_tracks[0]
    plan = playback_plan(project)
    assert plan.linked_preview is not None
    audio.locked = True
    assert not timeline._select_video_with_sound(video.clips[64], {"v64"}).audio_ids
    audio.locked = False
    project.av_track_groups[0].linked = False
    assert not timeline._select_video_with_sound(video.clips[64], {"v64"}).audio_ids
    audio.clips[-1].timeline_out_ms += 3000
    assert media_graph_duration_ms(project) == 515000
    audio.clips[-1].timeline_out_ms -= 3000
    audio.clips[0].timeline_out_ms = 600000
    project._studio_state_runtime.playback_revision += 1
    assert media_graph_duration_ms(project) == 600000


def _picture(timeline, dpr):
    with timeline._timeline_paint_pass():
        return timeline._static_picture(timeline._timeline_palette(), dpr)[0].toImage().copy()


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.75])
def test_click_partial_frame_is_exact_even_while_held(timeline, dpr):
    y = round(timeline._video_track_rect("V1").center().y())
    timeline.set_subtitle_layer("original")
    timeline.update()
    _picture(timeline, dpr)
    timeline.set_selected("")
    assert timeline._static_damage is None
    for i in (65, 64, 66):
        point = QPoint(round(timeline._time_to_x(i * 4000 + 2000)), y)
        QTest.mousePress(timeline, Qt.LeftButton, Qt.NoModifier, point)
        patched = _picture(timeline, dpr)
        assert timeline._last_paint_stats["static_cache_hit"]  # the outline is drawn over it
        QTest.mouseRelease(timeline, Qt.LeftButton, Qt.NoModifier, point)
        assert timeline.selected_video_clip_id == f"v{i}"
        assert timeline.selected_audio_clip_ids == {f"a{i}"}
        assert _picture(timeline, dpr) == patched
        assert timeline._last_paint_stats["static_cache_hit"]
        timeline.update()
        assert _picture(timeline, dpr) == patched


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.75])
def test_split_delete_undo_keep_captions_and_exact_pixels(timeline, dpr):
    from dataclasses import asdict
    from tests.test_native_projection import reverse
    from twobyteasr.timeline.native_projection import apply_patch

    project = timeline.project
    timeline.set_subtitle_layer("original")
    timeline.update()
    _picture(timeline, dpr)
    rows, removal = [], []
    for kind, track in (("video", project.video_tracks[0]), ("audio", project.audio_tracks[0])):
        old = dict(asdict(track.clips[65]), _track=track.id)
        left = dict(old, source_out_ms=62000, timeline_out_ms=262000)
        right = dict(old, id=old["id"] + "-r", timeline_in_ms=262000, source_in_ms=62000)
        if kind == "video":
            right["_lineage"] = ["v65"]
        else:
            right["linked_video_clip_id"] = "v65-r"
        rows.extend([[kind + ":" + old["id"], old, left], [kind + ":" + right["id"], None, right]])
        removal.append([kind + ":" + right["id"], right, None])
    split, delete = dict(op="split", rows=rows), dict(op="delete", rows=removal)
    old_index = timeline._timeline_cue_by_id
    for patch in (split, delete, reverse(delete), reverse(split)):
        delta = apply_patch(project, patch)
        assert delta.affected_ranges
        assert timeline.publish_caption_view(project._studio_state_runtime)
        assert timeline._timeline_cue_by_id is old_index
        patched = _picture(timeline, dpr)
        assert timeline._last_paint_stats.get("retained_media_repaint")
        timeline.update()
        assert _picture(timeline, dpr) == patched


@pytest.mark.parametrize("query", ["Line", "Line 1", "absent"])
def test_filtered_ripple_and_undo_keep_qt_indexes(timeline, monkeypatch, query):
    from PySide6.QtCore import QPersistentModelIndex
    from tests.test_native_projection import left_cut, reverse
    from twobyteasr.studio.published_caption_edit import install_table_root
    from twobyteasr.studio.studio_cue_table import CueTableModel
    from twobyteasr.timeline.native_projection import apply_patch

    project = timeline.project
    model = CueTableModel(project)
    model.set_query(query)
    previous = [(model.record_at(i).id, model.record_at(i).start_ms) for i in range(model.rowCount())]
    anchor = QPersistentModelIndex(model.index(model.row_for_cue_id("c12"), 3))
    events = []
    model.modelReset.connect(lambda: events.append("reset"))
    model.layoutChanged.connect(lambda: events.append("layout"))
    patch = left_cut(project, 128, 256)
    calls = []
    match = model.matches_query
    monkeypatch.setattr(model, "matches_query", lambda cue: calls.append(cue.id) or match(cue))
    for edit, expected in ((patch, [(key, time - 2000) for key, time in previous if key != "c0"]),
                           (reverse(patch), previous)):
        delta = apply_patch(project, edit)
        assert install_table_root(model, delta.caption_revision)
        assert [(model.record_at(i).id, model.record_at(i).start_ms) for i in range(model.rowCount())] == expected
        if previous:
            assert anchor.isValid() and model.record_at(anchor.row()).id == "c12"
        assert not events
    assert calls == ["c0"]


def test_media_panel_requests_merge_across_caption_changes(timeline):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QWidget, QTableView
    from twobyteasr.studio.published_caption_edit import AfterCaptionPaint, after_stack

    page = QWidget()
    project = page.project = timeline.project
    page.timeline = timeline
    page.cue_table = QTableView(page)
    page.show()
    QApplication.processEvents()
    page.session = SimpleNamespace(runtime=SimpleNamespace(revision=1), selected_cue_id="")
    page._qc_full_scan_pending = False
    calls = []
    page._refresh_edit_playback_state = lambda: calls.append("player")
    page._refresh_video_transform_panel = lambda: calls.append("inspector")
    page.media_pool_panel = SimpleNamespace(refresh=lambda p: calls.append("pool"))
    owner = page._after_caption_paint = AfterCaptionPaint(page)
    try:
        owner.schedule(project, 1, captions=False, pool=False)
        assert owner.waiting == {timeline}
        after_stack(page, "test", lambda: calls.append("old"))
        page.session.runtime.revision = 2
        owner.advance(project, 2)
        after_stack(page, "test", lambda: calls.append("latest"))
        owner.finish()
        assert calls == ["latest", "player", "inspector"]
        owner.schedule(project, 3)
        owner.schedule(project, 4, captions=False, pool=False)
        assert page.cue_table.viewport() in owner.waiting
        page.session.runtime.revision = 4
        owner.finish()
        assert calls[3:] == ["player", "inspector", "pool"]
        owner.schedule(project, 5)
        page.session.runtime.revision = 7
        owner.advance(project, 7)
        owner.finish()
        assert len(calls) == 6
    finally:
        owner.cancel()
        page.close()


@pytest.mark.parametrize("action", ["resume", "paused", "switch", "seek", "same_position", "newer"])
def test_deferred_ripple_seek_survives_a_text_commit(tmp_path, action):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QTableView, QWidget
    from tests.test_published_studio_document import opened
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.studio.published_caption_edit import AfterCaptionPaint, publish_fields
    from twobyteasr.studio.studio_cue_table import CueTableModel
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

    app = QApplication.instance() or QApplication([])
    page = QWidget()
    project = page.project = opened(tmp_path / "pending.2byteproj")
    state = state_for(project)
    page.session = SimpleNamespace(runtime=state, selected_cue_id="")
    page.timeline = WaveformTimeline()
    page.timeline.thumbnail_requests_enabled = False
    page.timeline.set_project(project)
    page.timeline.set_playhead(40000)
    page.cue_table = QTableView(page)
    page.cue_model = CueTableModel(project)
    page.cue_table.setModel(page.cue_model)
    page.cue_controller = SimpleNamespace(consume_state_delta=lambda *a, **kw: None)
    page._revision_store = project._prepared_open[4]
    page._playhead_centered = lambda: False
    page._qc_full_scan_pending = False
    page._refresh_edit_playback_state = page._refresh_video_transform_panel = lambda: None
    calls = []
    page._seek = lambda seconds: calls.append(("seek", seconds))
    page.video = SimpleNamespace(set_paused=lambda value: calls.append(("paused", value)))
    owner = page._after_caption_paint = AfterCaptionPaint(page)

    def observe(delta):
        if delta.local_caption_state:
            publish_fields(page, delta)
        else:
            page._resume_after_rolling_edit = action != "paused"
            page._revision_store.consume(delta)
            owner.schedule(project, delta.revision)

    state.subscribe(observe)
    try:
        cmd = ripple_ranges_command(project, [(10000, 35000)], page=page)
        assert cmd.caption_roots
        cmd.redo()
        assert not state.subscriber_errors
        target = page.timeline.playhead_ms
        assert page._published_seek == (id(project), state.revision, target, action != "paused")
        SetCueFieldsCommand(project, "2", {"text": "改"}, "编辑字幕").redo()
        assert not state.subscriber_errors
        assert state.last_delta.local_caption_state and owner.pending == (project, state.revision)
        assert not calls
        if action == "switch":
            owner.cancel()
            page.project = None
        if action == "seek":
            page.timeline.set_playhead(30000)
            page._seek(30.)
        if action == "same_position":
            page.timeline.seek_requested.connect(page._seek)
            page.timeline.seek_requested.emit(target / 1000.)
        if action == "newer":
            def replace_seek():
                page._refresh_video_transform_panel = lambda: None
                owner.schedule(project, state.revision + 1)
                page.timeline.set_playhead(30000)
                page._published_seek = (id(project), state.revision + 1, 30000, False)
            page._refresh_video_transform_panel = replace_seek
        owner.finish()
        if action == "newer":
            assert not calls and page._published_seek[1] == state.revision + 1
            page.session.runtime = SimpleNamespace(revision=state.revision + 1)
        owner.finish()
        assert calls == {
            "resume": [("seek", target / 1000.), ("paused", False)],
            "paused": [("seek", target / 1000.)],
            "switch": [],
            "seek": [("seek", 30.)],
            "same_position": [("seek", target / 1000.)],
            "newer": [("seek", 30.)],
        }[action]
        assert page._published_seek is None
    finally:
        state.unsubscribe(observe)
        owner.cancel()
        page.timeline.close()
        page.close()


def _remove_second_pair(project):
    from dataclasses import asdict
    from twobyteasr.timeline.caption_revision import current

    rows = []
    for kind, track in (("video", project.video_tracks[0]), ("audio", project.audio_tracks[0])):
        old = dict(asdict(track.clips[1]), _track=track.id)
        rows.append([kind + ":" + old["id"], old, None])
    for row in current(project).tree.query_range(4000, 8000):
        rows.append(["cue:" + row.id, dict(row.to_dict(), _track="S00", _receipt=None), None])
    return dict(op="ripple", translate=[8000, -4000], rows=rows, shifted=2 * 126 + 252)


@pytest.mark.parametrize("dpr,interior", [(1., False), (1.25, False), (1.75, False), (1.75, True)])
def test_native_ripple_first_picture_matches_full_paint(timeline, dpr, interior):
    from tests.test_native_projection import left_cut, reverse
    from twobyteasr.timeline.native_projection import apply_patch

    project = timeline.project
    timeline.set_visible_window(0, (timeline._content_right() - timeline.TRACK_HEADER_WIDTH) * 10)
    timeline.update()
    original = _picture(timeline, dpr)
    patch = _remove_second_pair(project) if interior else left_cut(project, 128, 256)
    for edit in (patch, reverse(patch)):
        apply_patch(project, edit)
        assert timeline.publish_caption_view(project._studio_state_runtime)
        timeline._finish_caption_layout()
        shifted = _picture(timeline, dpr)
        assert timeline._last_paint_stats.get("static_ripple_slide"), timeline._last_paint_stats
        assert not timeline._ripple_settling
        shifted_count = timeline._paint_item_counts.get("cue_items", 0)
        timeline.update()
        full = _picture(timeline, dpr)
        assert shifted == full
        assert shifted_count < timeline._paint_item_counts["cue_items"]
    assert full == original


@pytest.mark.parametrize("reason", ["locked", "bed", "subpixel", "wrong_range", "stale"])
def test_unsafe_native_ripple_repaints(timeline, reason, monkeypatch):
    from dataclasses import replace
    from tests.test_native_projection import left_cut
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack
    from twobyteasr.timeline.native_projection import apply_patch

    project = timeline.project
    duration = (timeline._content_right() - timeline.TRACK_HEADER_WIDTH) * 10
    timeline.set_visible_window(0, duration + int(reason == "subpixel"))
    timeline.update()
    _picture(timeline, 1.75)
    previous = timeline._caption_tree
    delta = apply_patch(project, left_cut(project, 128, 256))
    state = project._studio_state_runtime
    if reason == "locked":
        timeline.locked_speakers.add("S00")
    elif reason == "bed":
        bed = AudioTrack("A2", "BGM", clips=[AudioClip("bed", "src", 0, 5000, 0, 5000)])
        monkeypatch.setattr(project, "audio_tracks", [*project.audio_tracks, bed])
    elif reason == "wrong_range":
        monkeypatch.setattr(state, "last_delta", replace(delta, affected_ranges=((0, 1000),)))
    elif reason == "stale":
        monkeypatch.setattr(state, "last_delta", replace(delta, previous_tree_id=0))
    if reason != "subpixel":
        assert not timeline._queue_ripple_shift(previous, delta.caption_revision.tree)
    assert timeline.publish_caption_view(state)
    timeline._finish_caption_layout()
    first = _picture(timeline, 1.75)
    assert not timeline._last_paint_stats.get("static_ripple_slide")
    timeline.update()
    assert first == _picture(timeline, 1.75)


def test_native_ripple_rejects_overlap_or_changed_middle():
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.studio.timeline_static_ripple import _same_visible_shift
    from twobyteasr.timeline.caption_interval_tree import CaptionTree

    def rows(offset, middle=2000):
        return CaptionTree.capture(StudioCue(str(i), start + offset, start + offset + 800, "caption", "S00")
                                   for i, start in enumerate((1000, middle, 3000)))

    step = (0, 1000, False)
    assert _same_visible_shift(rows(1000), rows(0), step, 0, 5000)
    assert not _same_visible_shift(rows(1000), rows(0, 2100), step, 0, 5000)
    assert not _same_visible_shift(rows(1000, 1700), rows(0, 1700), step, 0, 5000)
