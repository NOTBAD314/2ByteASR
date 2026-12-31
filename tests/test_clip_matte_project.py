"""Track mattes (轨道遮罩) in a real Studio page: choosing, undo, split, copy, delete, hide, nest, save and
reopen, what the preview layers carry, and the export routes that must leave such a project alone."""
import json
import os
from fractions import Fraction

import numpy as np
import pytest

from twobyteasr.timeline import clip_matte
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline.clip_composition_edit import edited_clips

from .layer_parity import SIZE, paused
from .studio_layers import opened, save_page, studio
from .test_nested_sequences import add_matte, clips, nest, rgb_of


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        page.red = add_matte(page, '#e03030')
        page.box = add_matte(page, '#ffffff', position_x=.3, position_y=.4, scale_x=.4, scale_y=.4)
        page.undo_stack.clear()
        yield page


def cut(page, clip_id, source_id, **options):
    page.undo_stack.push(edited_clips(page.project, [clip_id, source_id], '遮罩',
                                      lambda working: clip_matte.put(working, clip_id, source_id, **options)))


def painted(project, ms):
    """The film's frame. Like ``frame_export.resolve_frame_graph``, only clips of this moment are in the graph."""
    from twobyteasr.exports.frame_export import effect_still
    from twobyteasr.exports.video_export import capture_video_graph
    graph = capture_video_graph(project)
    graph['video_tracks'] = [dict(track, clips=[clip for clip in track['clips']
                                                if clip['timeline_in_ms'] <= ms < clip['timeline_out_ms']])
                             for track in graph['video_tracks']]
    return rgb_of(effect_still(graph, graph, {}, Fraction(ms), graph['width'], graph['height'])[0])


def layers(page, ms=100):
    return {row['clip_id']: row for row in page._multitrack_preview_layers(ms)}


def red_area(picture):
    return ((picture[..., 0] > 200) & (picture[..., 1] < 70)).mean()


def test_cut_by_the_layer_above_and_undo(page):
    project = page.project
    before = painted(project, 100)
    assert clip_matte.above(project, page.red).id == page.box
    cut(page, page.red, page.box)
    picture = painted(project, 100)
    assert abs(red_area(picture)-.16) < .01
    found = layers(page)
    assert found[page.box]['effects']['matteSource']['hidden'] and found[page.red]['effects']['trackMatte']['use'] == 'alpha'
    page.undo_stack.undo()
    assert np.array_equal(painted(project, 100), before)
    assert not any(clip_matte.any_in(row['effects']) for row in layers(page).values())
    page.undo_stack.redo()
    assert np.array_equal(painted(project, 100), picture)


def test_options_and_taking_it_away(page):
    project = page.project
    cut(page, page.red, page.box, invert=True, use='luma')
    assert abs(red_area(painted(project, 100))-.84) < .01

    def edit(change):
        page.undo_stack.push(edited_clips(project, [page.red, page.box], '遮罩', change))
    edit(lambda working: clip_matte.change(working, page.red, invert=False))
    assert abs(red_area(painted(project, 100))-.16) < .01
    edit(lambda working: clip_matte.show_source(working, page.red, True))
    assert red_area(painted(project, 100)) < .01        # the white box is drawn over its own hole
    edit(lambda working: clip_matte.remove(working, page.red))
    assert not any(clip_matte.any_in(clip.effects) for _track, clip in clips(page).values())


def test_refusals(page):
    project = page.project
    assert '自己' in clip_matte.refusal(project, page.red, page.red)
    cut(page, page.red, page.box)
    assert '互相' in clip_matte.refusal(project, page.box, page.red)
    assert page.red not in {clip.id for _track, clip in clip_matte.candidates(project, page.box)}
    from .studio_layers import add_adjustment
    _track, adjustment = add_adjustment(page)
    assert '调整层' in clip_matte.refusal(project, page.red, adjustment.id)


def test_split_move_copy_delete_hide(page):
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, delete_selection_command
    project = page.project
    cut(page, page.red, page.box)
    whole = painted(project, 700)

    def split(working):
        from twobyteasr.timeline.studio_clip_edit import _split
        for clip_id in (page.red, page.box):
            track = next(track for track in working.video_tracks if any(clip.id == clip_id for clip in track.clips))
            _split(working, track, next(clip for clip in track.clips if clip.id == clip_id), 400)
    page.undo_stack.push(media_graph_command(project, 'split', split))
    assert np.array_equal(painted(project, 700), whole)
    assert len(clip_matte.links(project.video_tracks).uses) == 2
    page.undo_stack.undo()

    # Copied together: a pair of its own. The layer alone: shares the matte. The matte alone: an ordinary layer.
    for chosen, tokens, marked in (({page.red, page.box}, 2, 2), ({page.red}, 1, 1), ({page.box}, 1, 0)):
        command = copy_selection_command(project, ClipSelection(video_ids=set(chosen)), 2000, page=page)
        page.undo_stack.push(command)
        copies = [clips(page)[identity][1] for identity in command.copied_selection.video_ids]
        assert len({clip.effects['matteSource']['id'] for _track, clip in clips(page).values()
                    if 'matteSource' in clip.effects}) == tokens
        assert sum(clip_matte.any_in(clip.effects) for clip in copies) == marked
        page.undo_stack.undo()

    # Hidden, the matte still cuts; deleted, the layer shows whole; undone, it is cut again.
    track = next(track for track in project.video_tracks if any(clip.id == page.box for clip in track.clips))

    def hide(working):
        next(row for row in working.video_tracks if row.id == track.id).enabled = False
    page.undo_stack.push(media_graph_command(project, 'hide', hide))
    assert np.array_equal(painted(project, 700), whole) and page.box in layers(page, 700)
    page.undo_stack.undo()
    page.undo_stack.push(delete_selection_command(project, ClipSelection(video_ids={page.box}), page=page))
    assert red_area(painted(project, 700)) > .99 and 'trackMatte' not in layers(page, 700)[page.red]['effects']
    page.undo_stack.undo()
    assert np.array_equal(painted(project, 700), whole)

    # Moved away, there is nothing to see at this moment.
    def move(working):
        clip = next(clip for row in working.video_tracks for clip in row.clips if clip.id == page.box)
        clip.timeline_in_ms, clip.timeline_out_ms = 2000, 3000
    page.undo_stack.push(media_graph_command(project, 'move', move))
    assert red_area(painted(project, 700)) < .02         # what is left is the film under it


def test_nests(page):
    project = page.project
    cut(page, page.red, page.box)
    whole = painted(project, 300)
    nest(page, [page.red, page.box])                                    # both inside
    assert np.abs(painted(project, 300)-whole).mean() <= .35
    page.undo_stack.undo()
    info = nest(page, [page.red])                                       # the matte goes in with the layer
    assert page.box not in clips(page)
    assert np.abs(painted(project, 300)-whole).mean() <= .35
    inner = nests.subproject(project, info['sequence_id'])
    assert len(clip_matte.links(inner.video_tracks).uses) == 1
    page.undo_stack.undo()
    info = nest(page, [page.box])                                       # the nest is the matte now
    host = clips(page)[info['clip_id']][1]
    assert host.effects['matteSource']['id'] == clips(page)[page.red][1].effects['trackMatte']['source']
    assert np.abs(painted(project, 300)-whole).mean() <= .35
    page.undo_stack.undo()
    assert np.array_equal(painted(project, 300), whole)


def test_a_shared_matte_stays_for_the_layer_outside(page):
    project = page.project
    green = add_matte(page, '#20c040', scale_x=.2, scale_y=.2, position_x=.3, position_y=.4)
    page.undo_stack.push(edited_clips(project, [page.red, page.box, green], '遮罩', lambda working: (
        clip_matte.put(working, page.red, page.box), clip_matte.put(working, green, page.box))))
    whole = painted(project, 300)
    nest(page, [page.red])
    assert page.box in clips(page) and np.abs(painted(project, 300)-whole).mean() <= .35
    page.undo_stack.undo()
    nest(page, [page.red, page.box])
    assert page.box in clips(page) and np.abs(painted(project, 300)-whole).mean() <= .35


def test_save_and_open_again(page, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project_controller import save_project
    cut(page, page.red, page.box, use='luma', invert=True)
    whole = painted(page.project, 300)
    version = page.project.to_dict().get('schema_version')
    path = save_page(page, tmp_path/'again.2byteproj')
    with opened(path, monkeypatch) as again:
        assert again.project.to_dict().get('schema_version') == version
        assert clips(again)[page.red][1].effects['trackMatte'] == clips(page)[page.red][1].effects['trackMatte']
        assert np.array_equal(painted(again.project, 300), whole)


def test_the_monitor_draws_what_the_film_gets(page):
    """The page's own layers through the paused monitor."""
    from twobyteasr.exports.video_export import capture_video_graph
    cut(page, page.red, page.box)
    from tests import layer_parity
    plain, layer_parity.preview_layers = layer_parity.preview_layers, lambda _graph, ms: page._multitrack_preview_layers(ms)
    try:
        shown = paused(capture_video_graph(page.project), 300)
    finally:
        layer_parity.preview_layers = plain
    assert np.abs(shown-painted(page.project, 300)).mean() <= .35


def test_idle_marks_leave_the_export_as_it_was(page):
    """A matte whose layer is gone is an ordinary layer: the graph has nothing the routes have to know."""
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    project = page.project
    graph = json.dumps(capture_video_graph(project), sort_keys=True, default=str)

    def mark(working):
        clip = next(clip for track in working.video_tracks for clip in track.clips if clip.id == page.box)
        clip.effects = dict(clip.effects, matteSource=dict(v=1, id='matte-x', show=False))
        clip = next(clip for track in working.video_tracks for clip in track.clips if clip.id == page.red)
        clip.effects = dict(clip.effects, trackMatte=dict(v=1, source='matte-gone', use='alpha', invert=False))
    page.undo_stack.push(media_graph_command(project, 'mark', mark))
    assert json.dumps(capture_video_graph(project), sort_keys=True, default=str) == graph
    assert clip_matte.links(project.video_tracks) is None


def test_only_the_cpu_effect_route_takes_a_matte(tmp_path, monkeypatch):
    """The whitelists of the fast export routes do not know the two keys and must not learn them without
    painting them: only ``keyed_frames`` (exports/effect_frames.py) does. As for shape layers."""
    from twobyteasr.exports import cuda_effect_route, native_frame_windows
    from twobyteasr.exports.effect_stream import has_video_effects
    from twobyteasr.exports.export_filtergraph import direct_video_layout
    from twobyteasr.exports.export_media import identity_video_graph
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    source = tmp_path / 'clip.mp4'
    source.write_bytes(b'not decoded: _stream_shape is replaced')
    monkeypatch.setattr('twobyteasr.exports.chroma_siting.left_of_film', lambda *_: 1)
    monkeypatch.setattr(native_frame_windows, '_stream_shape',
                        lambda *arguments: (1920, 1080, Fraction(30), 1, Fraction(60), True, (1, 1, 1, 1)))
    monkeypatch.setattr(cuda_effect_route, '_failed', {})
    monkeypatch.setattr(cuda_effect_route, '_fixed_disk', lambda path: True)
    if os.name == 'nt':
        import ctypes
        monkeypatch.setattr(ctypes.windll.kernel32, 'GetDriveTypeW', lambda anchor: 3)
    monkeypatch.delenv(cuda_effect_route.SWITCH, raising=False)

    def graph(effects, transform=None):
        row = dict(id='clip', asset_id='asset', source_in_ms=0, source_out_ms=30000, timeline_in_ms=0,
                   timeline_out_ms=30000, playback_rate=1., enabled=True, transform=transform or {}, effects=effects)
        return dict(width=1920, height=1080, fps=60, audio_mix=[], video_tracks=[dict(id='V1', z_index=1, enabled=True, clips=[row])],
                    media_pool=[dict(asset_id='asset', canonical_source=str(source),
                                     video_metadata=dict(width=1920, height=1080, fps=60, has_video=True))])

    def job(item):
        return RenderJob(str(source), '', str(tmp_path / 'out.mp4'), RenderSettings(encoder='h264_nvenc', fps=60, audio_codec='aac'),
                         video_graph=item, start_seconds=0, duration_seconds=10)

    def cuda(item):
        try:
            return cuda_effect_route.eligible(job(item), item, 'ffmpeg.exe')
        except cuda_effect_route.Unsupported as error:
            return error.code

    turned = dict(rotation=5.)
    assert isinstance(cuda(graph({}, turned)), dict), 'control: the CUDA route takes the clip without a matte'
    plain = graph({})
    assert native_frame_windows.candidate(job(plain), plain, str(source)) is not None
    assert direct_video_layout(plain) is not None and identity_video_graph(dict(plain, audio_mix=None), str(source))
    for effects in (dict(trackMatte=dict(v=1, source='m', use='alpha', invert=False)),
                    dict(matteSource=dict(v=1, id='m', show=True, hidden=False))):
        assert cuda(graph(effects, turned)) == 'effects'
        cut_ = graph(effects)
        assert native_frame_windows.candidate(job(cut_), cut_, str(source)) is None
        assert direct_video_layout(cut_) is None and has_video_effects(cut_)
        assert not identity_video_graph(dict(cut_, audio_mix=None), str(source))


def test_every_frame_of_the_cut_layer_is_painted(page):
    from twobyteasr.exports.effect_stream import split_effects
    from twobyteasr.exports.video_export import capture_video_graph
    cut(page, page.red, page.box, use='luma')
    clean, spans, _shield = split_effects(capture_video_graph(page.project), 0, Fraction(25), 25, False)
    assert spans == [(0, 25)] and not clean['video_tracks']


def test_a_frame_of_the_film_at_the_edge(page):
    """Half the film cut: the windows cover the cut layer's life and no more."""
    from twobyteasr.exports.effect_stream import split_effects
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    cut(page, page.red, page.box)

    def shorten(working):
        clip = next(clip for track in working.video_tracks for clip in track.clips if clip.id == page.red)
        clip.timeline_out_ms = clip.source_out_ms = 400
    page.undo_stack.push(media_graph_command(page.project, 'shorten', shorten))
    _clean, spans, _shield = split_effects(capture_video_graph(page.project), 0, Fraction(25), 25, False)
    assert spans == [(0, 10)]
