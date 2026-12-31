"""Nested sequences (pre-compose): the data contract, the render and the undo step."""
import json
import os
import time
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pytest

from twobyteasr.timeline import nested_sequences as nests

from .layer_parity import SIZE, all_painters, assert_same, paused, rgb_of
from .studio_layers import planted, add_adjustment, studio


def clips(page):
    return {clip.id: (track.id, clip) for track in page.project.video_tracks for clip in track.clips}


def add_matte(page, colour, **transform):
    """A coloured block from the same command the generator menu uses, on its own new track."""
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import update_video_clip_transform
    before = set(clips(page))
    page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('matte', first=colour, width=SIZE[0], height=SIZE[1],
                                                                            duration_ms=1000), 0, ''))
    clip_id = next(identity for identity in clips(page) if identity not in before)
    track_id = clips(page)[clip_id][0]
    if transform:
        page.undo_stack.push(media_graph_command(page.project, 'place', lambda working: update_video_clip_transform(
            working, track_id, clip_id, transform)))
    return clip_id


def painted(project, ms):
    """The film's own painter (saved frame and export) at ``ms``."""
    from twobyteasr.exports.frame_export import effect_still
    from twobyteasr.exports.video_export import capture_video_graph
    graph = capture_video_graph(project)
    return rgb_of(effect_still(graph, graph, {}, Fraction(ms), graph['width'], graph['height'])[0])


def previewed(project, ms):
    from twobyteasr.exports.video_export import capture_video_graph
    return paused(capture_video_graph(project), ms)


@pytest.fixture
def boxes(tmp_path, monkeypatch):
    """The film on the recording track, a red and a green block above it."""
    with studio(tmp_path, monkeypatch) as page:
        red = add_matte(page, '#e03030', position_x=.3, position_y=.4, scale_x=.4, scale_y=.4)
        green = add_matte(page, '#30c050', position_x=.55, position_y=.55, scale_x=.3, scale_y=.3, rotation=20., opacity=.7)
        page.undo_stack.clear()
        yield page, red, green


def nest(page, ids, **options):
    command, info = nests.nest_command(page.project, ids, playhead_ms=0, **options)
    page.undo_stack.push(command)
    return info


def test_a_project_without_nests_has_none():
    from types import SimpleNamespace
    project = SimpleNamespace(studio_state={})
    assert nests.records(project) == {} and nests.KEY not in project.studio_state
    assert nests.nest_id({}) == '' and nests.nest_id({'nestedSequence': {'id': 'n1'}}) == 'n1'


def test_nesting_keeps_the_picture_and_is_one_undo_step(boxes):
    page, red, green = boxes
    project, stack = page.project, page.undo_stack
    before = {ms: (painted(project, ms), previewed(project, ms)) for ms in (120, 640)}
    tracks = [track.id for track in project.video_tracks]
    info = nest(page, [red, green], name='两个色块')
    assert stack.count() == 1 and stack.undoText() == '嵌套序列'
    now = clips(page)
    assert red not in now and green not in now and info['clip_id'] in now
    host = now[info['clip_id']][1]
    assert nests.nest_id(host.effects) == info['sequence_id'] and now[info['clip_id']][0] == clips_track_of(tracks, red)
    assert (host.timeline_in_ms, host.timeline_out_ms, host.audio_enabled) == (0, 1000, False)
    record = nests.record_of(project, info['sequence_id'])
    assert record['name'] == '两个色块' and record['duration_ms'] == 1000 and record['version'] == 1
    assert [[clip['id'] for clip in track['clips']] for track in record['video_tracks']] == [[red], [green]]
    asset = next(asset for asset in project.media_pool if asset.asset_id == host.asset_id)
    assert asset.video_metadata['nestedSequence'] == info['sequence_id'] and asset.audio_metadata['has_audio'] is False
    with av.open(asset.canonical_source) as container:
        stream = container.streams.video[0]
        assert (stream.codec_context.name, stream.codec_context.pix_fmt) == ('ffv1', 'bgra')
        assert (stream.width, stream.height) == SIZE and stream.frames in (0, 25)
    for ms, (export, preview) in before.items():
        assert np.abs(painted(project, ms) - export).mean() < .6, ms
        assert np.abs(previewed(project, ms) - preview).mean() < .8, ms
    from twobyteasr.exports.video_export import capture_video_graph
    assert_same(all_painters(capture_video_graph(project), 640), mean=.8)    # the alpha survives every painter
    stack.undo()
    assert red in clips(page) and green in clips(page) and nests.records(project) == {}
    assert np.abs(painted(project, 640) - before[640][0]).mean() < .01
    stack.redo()
    assert nests.nest_id(clips(page)[info['clip_id']][1].effects) == info['sequence_id']


@pytest.mark.parametrize('rows, nested, expected', [
    ([['a'], ['b'], ['c']], 'ab', [('V2', 'N'), ('V4', 'c')]),                          # both emptied, c is above them
    ([['a'], ['b', 'x'], ['c']], 'ab', [('V2', 'N'), ('V3', 'x'), ('V4', 'c')]),        # the lower one is emptied
    ([['a', 'x'], ['b'], ['c']], 'ab', [('V2', 'Nx'), ('V4', 'c')]),                    # the upper one is emptied
    ([['a', 'y'], ['b'], ['c']], 'ab', [('V2', 'y'), ('new', 'N'), ('V4', 'c')]),       # y is in the way below: a new track
    ([['c'], ['a'], ['b']], 'ab', [('V2', 'c'), ('V3', 'N')]),                          # c is under them
    ([['m'], ['a'], ['c']], 'a', [('V3', 'N'), ('V4', 'c')]),                           # the matte below goes in with its layer
], ids=['both', 'lower', 'upper', 'new-track', 'above-another', 'matte'])
def test_the_nest_keeps_its_layer_when_tracks_are_emptied(rows, nested, expected):
    """2026-12-21: emptied tracks are taken away since 12-17, and the nest was put down by the old track
    numbers: an IndexError, or without a word a track further up."""
    from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
    from twobyteasr.timeline import clip_matte
    times = {'a': (0, 1000), 'b': (500, 1500), 'c': (0, 4000), 'm': (0, 1000), 'x': (2000, 3000), 'y': (1200, 3000)}
    project = SubtitleProject(media=StudioMedia('film.mkv', 'film.mkv', 4000, 'film', width=64, height=36))
    project.validate()
    project.media_pool.append(MediaAsset('still', 'still.png', 'still', 'still', 4000,
                                         {'has_video': True, 'width': 64, 'height': 36, 'fps': 25.}, {'has_audio': False}))
    for number, row in enumerate(rows, 2):
        project.video_tracks.append(VideoTrack(f'V{number}', f'V{number}', [
            VideoClip(name, 'still', 0, times[name][1]-times[name][0], *times[name], audio_enabled=False)
            for name in row], z_index=number-1))
    if ['m'] in rows:
        clip_matte.put(project, 'a', 'm')
    project.validate()
    before = project.to_dict()['video_tracks']
    command, info = nests.nest_command(project, list(nested), playhead_ms=0, render=lambda _project, _record: dict(
        path='nest.mkv', digest='nest', width=64, height=36, fps=25.))
    command.redo()
    film, *above = project.video_tracks
    known = {track['id'] for track in before}
    assert film.id == 'V1' and [track.z_index for track in project.video_tracks] == list(range(len(project.video_tracks)))
    assert [(track.id if track.id in known else 'new', ''.join('N' if nests.nest_id(clip.effects) else clip.id for clip in track.clips))
            for track in above] == expected
    assert info['clip_id'] in {clip.id for track in above if track.id == info['track_id'] for clip in track.clips}
    command.undo()
    assert project.to_dict()['video_tracks'] == before


def test_a_layer_above_two_emptied_tracks_stays_on_top(boxes):
    page, red, green = boxes
    project, stack = page.project, page.undo_stack
    blue = add_matte(page, '#4060e0', position_x=.42, position_y=.45, scale_x=.25, scale_y=.25)      # over both blocks
    tracks = [track.id for track in project.video_tracks]
    before, steps = painted(project, 400), stack.count()
    nest(page, [red, green])
    assert [track.id for track in project.video_tracks] == [tracks[0], tracks[1], tracks[3]]
    assert clips(page)[blue][0] == tracks[3] and np.abs(painted(project, 400) - before).mean() < .6
    assert stack.count() == steps + 1
    stack.undo()
    assert [track.id for track in project.video_tracks] == tracks and np.abs(painted(project, 400) - before).mean() < .01


def clips_track_of(tracks, clip_id):
    """The track the lowest nested clip came from: the red block's (the first one made)."""
    return tracks[1]


def test_an_adjustment_layer_inside_changes_only_the_nest(boxes):
    page, red, green = boxes
    project = page.project
    film_only = painted(project, 300)
    _track, darken = add_adjustment(page)
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import set_clip_effect_keys
    page.undo_stack.push(media_graph_command(project, 'grade', lambda working: set_clip_effect_keys(
        working, _track.id, darken.id, {'fxLayer': 'adjustment', 'colorGradeV1': {'version': 1, 'exposure': -1.5}})))
    darkened = painted(project, 300)
    nest(page, [red, darken.id])
    after = painted(project, 300)
    corner = (slice(5, 40), slice(SIZE[0]-60, SIZE[0]-5))               # only the film shows here
    assert darkened[corner].mean() < film_only[corner].mean() - 20          # before: the whole picture darkened
    assert np.abs(after[corner] - film_only[corner]).mean() < 1.5            # inside the nest: the film is left alone
    red_middle = (int(SIZE[1]*.4), int(SIZE[0]*.3))
    assert after[red_middle][0] < 200 and abs(int(after[red_middle][0]) - int(darkened[red_middle][0])) < 12


def test_what_cannot_be_nested(boxes):
    page, red, _green = boxes
    film = page.project.video_tracks[0].clips[0].id
    assert '主录像' in nests.refusal(page.project, [film, red])
    assert nests.refusal(page.project, []) and nests.refusal(page.project, ['gone'])
    track = page.project.video_tracks[1]
    track.locked = True
    assert '锁定' in nests.refusal(page.project, [red])
    with pytest.raises(ValueError, match='锁定'):
        nests.nest_command(page.project, [red], playhead_ms=0)
    planted(page)


def test_editing_the_nest_maps_back_to_the_main_sequence(boxes):
    page, red, green = boxes
    project, stack = page.project, page.undo_stack
    info = nest(page, [red, green])
    host_asset = lambda: next(asset for asset in project.media_pool if asset.asset_id == clips(page)[info['clip_id']][1].asset_id)
    old_path, old_picture = host_asset().canonical_source, painted(project, 400)
    inner = nests.subproject(project, info['sequence_id'])
    assert [[clip.id for clip in track.clips] for track in inner.video_tracks] == [[red], [green]]
    assert inner.cues == [] and {clip.asset_id for track in inner.video_tracks for clip in track.clips} <= {a.asset_id for a in inner.media_pool}
    moved = next(clip for track in inner.video_tracks for clip in track.clips if clip.id == red)
    moved.transform.position_x = .75                                         # the red block moves right inside the nest
    stack.push(nests.write_back_command(project, info['sequence_id'], inner))
    assert stack.count() == 2 and stack.undoText() == '编辑嵌套序列'
    record = nests.record_of(project, info['sequence_id'])
    assert next(clip for track in record['video_tracks'] for clip in track['clips'] if clip['id'] == red)['transform']['position_x'] == .75
    assert host_asset().canonical_source != old_path and host_asset().fingerprint == record['render']['digest']
    after = painted(project, 400)
    left, right = (int(SIZE[1]*.4), int(SIZE[0]*.25)), (int(SIZE[1]*.4), int(SIZE[0]*.78))
    assert old_picture[left][0] > 180 and after[left][0] < 180 and after[right][0] > 180   # red left its old place
    stack.undo()
    assert host_asset().canonical_source == old_path and np.abs(painted(project, 400) - old_picture).mean() < .01


def test_the_render_is_reused_when_nothing_changed(boxes):
    page, red, green = boxes
    from twobyteasr.exports import nested_render
    info = nest(page, [red, green])
    record = nests.record_of(page.project, info['sequence_id'])
    again = nested_render.render_record(page.project, record)
    assert again['digest'] == record['render']['digest'] and again['path'] == record['render']['path']


def test_a_nest_edited_inside_another_nest_comes_back(boxes):
    page, red, green = boxes
    project, stack = page.project, page.undo_stack
    outer = nest(page, [red, green])
    inside = nests.subproject(project, outer['sequence_id'])
    command, inner = nests.nest_command(inside, [green], playhead_ms=0)     # the green block nested inside the nest
    command.redo()
    stack.push(nests.write_back_command(project, outer['sequence_id'], inside))
    before = painted(project, 400)
    again = nests.subproject(project, outer['sequence_id'])                 # open the outer nest, then the inner one
    deepest = nests.subproject(again, inner['sequence_id'])
    next(clip for track in deepest.video_tracks for clip in track.clips if clip.id == green).transform.position_x = .2
    nests.write_back_command(again, inner['sequence_id'], deepest).redo()   # closing the inner window
    stack.push(nests.write_back_command(project, outer['sequence_id'], again))   # closing the outer window
    record = nests.record_of(project, inner['sequence_id'])
    assert next(clip for row in record['video_tracks'] for clip in row['clips'] if clip['id'] == green)['transform']['position_x'] == .2
    after = painted(project, 400)
    old, new = (int(SIZE[1]*.55), int(SIZE[0]*.55)), (int(SIZE[1]*.55), int(SIZE[0]*.2))
    assert before[old][1] > after[old][1] + 40 and after[new][1] > before[new][1] + 40   # the green block moved left


def test_old_pictures_are_cleaned_only_when_nothing_uses_them(boxes):
    from twobyteasr.exports import nested_render
    from twobyteasr.studio.nested_sequence_ui import pictures_in_use
    page, red, green = boxes
    project, stack = page.project, page.undo_stack
    info = nest(page, [red, green])
    first = Path(nests.record_of(project, info['sequence_id'])['render']['path'])
    inner = nests.subproject(project, info['sequence_id'])
    next(clip for track in inner.video_tracks for clip in track.clips if clip.id == red).transform.position_x = .75
    stack.push(nests.write_back_command(project, info['sequence_id'], inner))
    second = Path(nests.record_of(project, info['sequence_id'])['render']['path'])
    assert first != second and nested_render.note_of(first).is_file() and nested_render.note_of(second).is_file()
    folder = nested_render.renders_root()
    lost = folder/('0'*64 + '.mkv')                                  # its footage is gone: the only copy left
    fresh = folder/('1'*64 + '.mkv')                                 # nobody uses it, but only since today
    for path, sources in ((lost, [str(folder.parent/'gone'/'film.mkv')]), (fresh, [])):
        path.write_bytes(b'x')
        nested_render.note_of(path).write_text(json.dumps({'format': 1, 'sources': sources}), 'utf-8')
    crashed = folder/'abc.tmp'
    crashed.write_bytes(b'x')
    month_ago = time.time() - 30*86400
    for path in (first, second, lost, crashed, nested_render.note_of(first), nested_render.note_of(second),
                 nested_render.note_of(lost)):
        os.utime(path, (month_ago, month_ago))
    nested_render.forget_session()                 # as on the next start: only open projects and undo steps count
    nested_render.prune(pictures_in_use(), days=7)
    assert first.is_file() and second.is_file()                     # one in the undo steps, one in the project
    assert lost.is_file() and fresh.is_file() and not crashed.exists()
    stack.clear()                                                    # the old version is nowhere now
    report = nested_render.prune(pictures_in_use(), days=7)
    assert not first.exists() and not nested_render.note_of(first).exists() and report['deleted'] == [str(first)]
    assert second.is_file() and lost.is_file() and fresh.is_file()


def test_a_nest_that_covers_the_whole_picture_is_stored_small_and_keeps_its_colours(boxes):
    """2026-12-09 (user: nests were very slow to draw and very large). A nest nothing shows through
    needs no alpha plane and no lossless file: it is H.264 marked BT.709, like camera footage."""
    from av.video.reformatter import ColorRange, Colorspace
    page, _red, _green = boxes
    project = page.project
    blue = add_matte(page, '#5777cf')                       # the whole canvas, above the fixture's blocks
    red = add_matte(page, '#e03030', position_x=.3, position_y=.4, scale_x=.4, scale_y=.4)
    before = {ms: (painted(project, ms), previewed(project, ms)) for ms in (120, 640)}
    info = nest(page, [blue, red])
    host = clips(page)[info['clip_id']][1]
    asset = next(asset for asset in project.media_pool if asset.asset_id == host.asset_id)
    with av.open(asset.canonical_source) as container:
        stream = container.streams.video[0]
        context = stream.codec_context
        assert (context.name, context.pix_fmt) == ('h264', 'yuv420p')
        assert (stream.width, stream.height) == SIZE
        assert (int(context.colorspace), int(context.color_range)) == (int(Colorspace.ITU709), int(ColorRange.MPEG))
        frames = [frame.reformat(format='rgb24', src_colorspace=Colorspace.ITU709,
                                 src_color_range=ColorRange.MPEG).to_ndarray().astype(int)
                  for frame in container.decode(video=0)]
    assert len(frames) == 25
    corner, box = frames[12][20, 20], frames[12][round(SIZE[1] * .4), round(SIZE[0] * .3)]
    assert np.abs(corner - (0x57, 0x77, 0xcf)).max() <= 3, corner
    assert np.abs(box - (0xe0, 0x30, 0x30)).max() <= 3, box
    # The file itself is right to half a level (Y'CbCr 118 170 110 for the blue). Reading any Y'CbCr
    # video back, the decoders here land 1-2 levels low per channel, as they do for camera footage.
    for ms, (export, preview) in before.items():
        assert np.abs(painted(project, ms) - export).mean() < 2., ms
        # The rim of the red block (a pixel or two wide, about 1 % of this small canvas) is off by more:
        # colour is stored at half size, as in any H.264 film.
        assert np.percentile(np.abs(painted(project, ms) - export), 98) <= 4, ms
        assert np.abs(previewed(project, ms) - preview).mean() < 2.2, ms


def test_an_odd_canvas_stays_lossless_and_a_cancelled_drawing_leaves_nothing(boxes, monkeypatch):
    from twobyteasr.exports import nested_render
    page, red, _green = boxes
    blue = add_matte(page, '#5777cf')
    command, info = nests.nest_command(page.project, [blue, red], playhead_ms=0, render=lambda project, record: dict(
        path='', digest='', width=1, height=1, fps=25.))
    record = dict(command.after_state[nests.KEY][info['sequence_id']]) if hasattr(command, 'after_state') else None
    graph = nested_render.nest_graph(page.project, record or nests.record_of(page.project, info['sequence_id']))
    odd = dict(graph, width=SIZE[0] - 1)
    result = nested_render.render_graph(odd)
    with av.open(result['path']) as container:
        assert container.streams.video[0].codec_context.name == 'ffv1'
    seen = []

    def stop():
        seen.append(1)
        return len(seen) > 40

    other = dict(graph, duration_ms=graph['duration_ms'] - 40)      # another digest: nothing drawn yet
    with pytest.raises(InterruptedError):
        nested_render.render_graph(other, cancelled=stop)
    folder = nested_render.renders_root()
    assert not list(folder.glob('*.tmp')) and not nested_render.picture_path(other).exists()
    import threading
    assert not [thread for thread in threading.enumerate() if thread.name == 'nest-encode']
