"""Timeline raster reuse with a live project tree, a fractional pan and real Qt text."""

import pytest

from tests.test_timeline_static_damage import _close, _full, _picture, _project, _timeline
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, split_cue_command


def _opened_project(tmp_path):
    project = load_project(save_project(_project(), tmp_path / 'sample.2byteproj'), defer_caption_index=True)
    prepare(project)
    bind_studio_reader(project)
    return project


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_pan_then_publish_keeps_the_raster_grid_and_patches_only_captions(tmp_path, monkeypatch, dpr):
    project = _opened_project(tmp_path)
    runtime = state_for(project)
    timeline = _timeline(project)
    try:
        calls = []

        def observe(name):
            original = getattr(timeline, name)

            def record(*args, **kwargs):
                calls.append(name)
                return original(*args, **kwargs)

            monkeypatch.setattr(timeline, name, record)

        observe('_paint_video_lanes')
        observe('_paint_linked_audio_tracks')
        timeline.set_selected('c6')
        _full(timeline, dpr)
        timeline.set_visible_window(6250, 24000)
        _picture(timeline, dpr)
        effective = timeline._static_timeline_cache[3][0]
        assert effective != timeline.visible_start_ms
        edit = SetCueFieldsCommand(project, 'c6', {'text': '这次改的是这条'}, '编辑原文', None)
        for command in (edit, None):
            if command is None:
                command = split_cue_command(project, 'c6', 9600, '第6条', '字幕，中等长度', None)
            for change in (command.redo, command.undo):
                change()
                delta = runtime.last_delta
                calls.clear()
                ids = delta.affected_cue_ids if command is edit else None
                assert timeline.publish_caption_view(runtime, ids)
                patched = _picture(timeline, dpr)
                assert not calls
                assert timeline._last_paint_stats.get('static_damage_patch')
                assert timeline.visible_start_ms == 6250
                timeline.visible_start_ms = effective
                assert _close(patched, _full(timeline, dpr))
                # Repeat from an independently drawn exact picture.
                timeline.set_visible_window(6000, 24000)
                _full(timeline, dpr)
                timeline.set_visible_window(6250, 24000)
                _picture(timeline, dpr)
        timeline._settle_static_pan()
        assert _picture(timeline, dpr) == _full(timeline, dpr)
    finally:
        timeline.close()


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_exact_zoom_reuses_headers_only_for_a_clean_picture(monkeypatch, dpr):
    project = _project()
    project.validate()
    timeline = _timeline(project, (1180, 620))
    calls = []
    original = timeline._paint_header_cards

    def headers(*args):
        calls.append(True)
        return original(*args)

    try:
        _full(timeline, dpr)
        monkeypatch.setattr(timeline, '_paint_header_cards', headers)
        timeline.set_visible_window(6500, 19000)
        shown = _picture(timeline, dpr)
        assert not calls
        assert shown == _full(timeline, dpr)
        calls.clear()
        timeline.set_visible_window(7000, 22000)
        timeline._hover_header_action = ('S00', 'lock')
        timeline.update(timeline._row_layout()[0]['S00'].toAlignedRect())
        hovered = _picture(timeline, dpr)
        assert calls
        assert hovered == _full(timeline, dpr)
    finally:
        timeline.close()


def test_thumbnail_patch_shares_geometry_and_collects_waveform_misses(monkeypatch):
    project = _project()
    project.validate()
    timeline = _timeline(project, (1180, 620))
    try:
        timeline._thumbnails.set_paused(True)
        _full(timeline, 1.75)
        original = timeline._paint_static_rects
        observed = []

        def patch(*args, **kwargs):
            observed.append((timeline._video_track_rects() is timeline._video_track_rects(),
                             timeline._waveform_tile_jobs == {}))
            return original(*args, **kwargs)

        monkeypatch.setattr(timeline, '_paint_static_rects', patch)
        timeline._thumbnail_refinement_ready()
        assert observed == [(True, True)]
        assert timeline._paint_geometry_cache is None
    finally:
        timeline.close()


def test_exact_redraw_retires_stale_settle_after_pan():
    project = _project()
    project.validate()
    tl = _timeline(project)
    try:
        _full(tl, 1.75)
        tl.set_visible_window(6250, 24000)
        _picture(tl, 1.75)
        assert tl._static_pan_settle.isActive()
        tl.update()
        _picture(tl, 1.75)
        assert not tl._static_pan_settle.isActive()
        assert tl._static_timeline_cache[3][0] == tl.visible_start_ms
        tl.set_visible_window(6500, 24000)
        _picture(tl, 1.75)
        assert tl._static_pan_settle.isActive()
    finally:
        tl.close()


def test_split_split_delete_never_decodes_unrelated_history(tmp_path, monkeypatch):
    from twobyteasr.projects.document_read import published_root
    from twobyteasr.timeline.studio_commands import delete_cues_command
    from twobyteasr.timeline.managed_caption_splice import ManagedSplice
    source = _project()
    source.generation_metadata.clear()
    p = prepare(load_project(save_project(source, tmp_path / 'spoken.2byteproj'), defer_caption_index=True))
    bind_studio_reader(p)
    owner = vars(p)["_formal_owner"]
    root = published_root(p)
    keys = [row.id for row in root.tree]
    monkeypatch.setattr(owner, "retire", lambda: pytest.fail("whole mutable project borrowed"))
    commands = []
    for key in keys[3:5]:
        row = published_root(p).tree.get_by_id(key)
        cmd = split_cue_command(p, key, (row.start_ms+row.end_ms)//2, "前", "后", None)
        cmd.redo()
        commands.append(cmd)
    assert published_root(p).translation_count() == 0
    cmd = delete_cues_command(p, [keys[6]])
    assert isinstance(cmd, ManagedSplice)
    cmd.redo()
    assert published_root(p).tree.get_by_id(keys[6]) is None
    assert published_root(p).tree.get_by_id(keys[7]) is not None
    cmd.undo()
    for split in reversed(commands):
        split.undo()
    assert published_root(p).tree is root.tree
    assert [r.id for r in owner.pin(p).cues] == keys


def test_hub_detaches_tree_and_speaker_groups(tmp_path):
    timeline = _timeline(_opened_project(tmp_path))
    try:
        assert timeline._caption_tree is not None
        timeline.set_project(None)
        assert timeline._caption_tree is None
        assert timeline._tree_group_project is None and timeline._group_view_project is None
        assert not timeline.visible_cues()
    finally:
        timeline.close()
