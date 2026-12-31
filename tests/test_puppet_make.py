"""「做成木偶」 (studio/puppet_make.py, puppet/still.py): a still picture becomes a puppet clip in one undo step.

The canvas before and after is compared through the paused preview's painter and the export's; nothing
asks for an engine frame, so the clip shows its still, as it does until the engine draws. In the page the
core pack counts as installed and its engine only starts and stops (``engine``). The puppet library and the
data folder are the test's own.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.layer_parity import SIZE, exported_film, paused, rgb_of, write_movie
from tests.puppet_fakes import installed, quiet_hooks  # noqa: F401
from tests.studio_layers import planted, opened
from tests.test_caption_parents import pose, same
from tests.test_picture_padding_pixels import MOVING, PLACED, box_mask, detailed, redactions
from tests.test_puppet_entry import _busy_dialogs, _clip_menu, _notices, _shown_whole, _wait
from tests.test_puppet_size import background_monitor, background_playing
from tests.test_puppet_timeline_edit import clip_of, clips_on, graph_at, library, machine  # noqa: F401
from twobyteasr.caption_style import caption_parents
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.exports.frame_export import save_project_frame
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.local_models import optional_components as oc
from twobyteasr.playback import puppet_layer
from twobyteasr.playback.canvas_background import normalized
from twobyteasr.playback.playback_plan import project_fps
from twobyteasr.playback.puppet_size import for_background, whole_margins
from twobyteasr.playback.video_effects_catalog import CATALOG
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, VideoTrack, VideoTransform
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.puppet import engine_process, still, store
from twobyteasr.puppet.clip_binding import KEY, binding
from twobyteasr.puppet.document import new_document
from twobyteasr.studio import puppet_entry, puppet_make
from twobyteasr.studio.puppet_commands import set_puppet_command
from twobyteasr.studio.studio_helpers import probe_media_identity
from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
from twobyteasr.timeline import parenting, picture_padding
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, remove_unused_media
from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, VIDEO_LOOKS, set_transition, transition_windows

APP = QApplication.instance() or QApplication([])
LIMIT = .35                     # of 255, the mean over the canvas
# Never saved, a project without a film shows 16:9 and exports the picture's shape. The margins are whole
# pixels, so what is right on the one canvas is some hundredths of a pixel off on the other.
UNSAVED_LIMIT = .5
MOMENTS = 120, 700
FILM_FPS = 25.
MAKE = '做成木偶'


class Still:
    """No engine frame: the clip shows its own picture."""
    identity = 'fake-still:1'

    def render(self, request):
        return None

    def close(self):
        pass


# ---------------------------------------------------------------- the project

@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('puppet-make')
    Image.fromarray(detailed()).save(folder/'portrait.png')
    return write_movie(folder/'film.mkv', frames=50), folder/'portrait.png'


def pooled(project, picture):
    identity = probe_media_identity(picture)
    video, audio = StudioMediaPoolPanel._metadata_dicts(identity)
    return add_media_asset(project, picture, fingerprint=identity['fingerprint'], duration_ms=identity['duration_ms'],
                           video_metadata=video, audio_metadata=audio, materialize_audio=False)


def staged(movie, picture, *, transform=None, effects=None, children=()):
    """A two second film on V1, the picture on V2, and above it what hangs on it: (transform, link options)."""
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 2000, 'film', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 900, '木偶')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FILM_FPS)
    project.media_pool[0].audio_metadata.update(has_audio=False)
    asset, placed = pooled(project, picture), []
    for number, values in enumerate((transform or {}, *(child for child, _link in children)), 2):
        project.video_tracks.append(VideoTrack(f'V{number}', f'V{number}', [], z_index=len(project.video_tracks)))
        placed.append(add_video_clip(project, f'V{number}', asset.asset_id, timeline_in_ms=0, audio_enabled=False))
        placed[-1].transform = VideoTransform(**values)
    placed[0].effects.update(copy.deepcopy(effects or {}))
    for clip, (_values, link) in zip(placed[1:], children):
        parenting.bind(project, clip.id, placed[0].id, 300, **link)
    ensure_independent_captions(project)
    project.validate()
    return project


@pytest.fixture
def stage(media):
    return staged(*media)


def picture_of(project):
    clip, = clips_on(project, 'V2')
    return clip


def asset_of(project, clip):
    return next(asset for asset in project.media_pool if asset.asset_id == clip.asset_id)


def saved(project):
    return json.dumps(project.to_dict(), ensure_ascii=False)


def make(project, stack=None):
    """As the page does it, without the page."""
    clip, stack = picture_of(project), stack if stack is not None else QUndoStack()
    asset = asset_of(project, clip)
    stack.push(puppet_make.make_command(project, clip.id, puppet_make.prepare(asset.canonical_source, '兔白')))
    return picture_of(project), stack


# ---------------------------------------------------------------- the still

@pytest.mark.parametrize('size', [(4096, 4096), (4096, 1), (3, 3), (1, 1), (417, 305)])
def test_the_still_has_the_picture_where_the_sheet_says(size, tmp_path):
    """Over 4096 the sheet is drawn smaller, whole sheet to whole sheet: the picture's middle stays where
    ``picture_padding`` reckons it, and its sides to a fourteenth of one of the still's pixels."""
    source = tmp_path/'plain.png'
    Image.new('RGBA', size, (200, 90, 40, 255)).save(source)
    document = new_document(puppet_id='p', name='n', width=size[0], height=size[1], texture_sha=store.put_texture(source.read_bytes()))
    pad = still.sheet(document)
    assert (pad.width, pad.height) == size
    assert pad.size == (document['stage']['width'], document['stage']['height'])
    with Image.open(still.write_still(document, tmp_path/'out')) as image:
        assert image.mode == 'RGBA' and image.size == pad.shown and max(image.size) <= 4096
        pixels = np.asarray(image).astype(float)
    alpha, middle, side = pixels[..., 3]/255, 0., 0.
    for axis, (full, seen, low, span) in enumerate(zip(pad.size, pad.shown, (pad.left, pad.top), size)):
        line = alpha.sum(axis)/alpha.sum(axis).max()                # the picture's profile along this side
        middle = max(middle, abs(float((line*(np.arange(seen)+.5)).sum()/line.sum())-(low+span/2)*seen/full))
        side = max(side, abs(float(line.sum())-span*seen/full)/2)
    print(size, pad.size, pad.shown, 'middle', round(middle, 4), 'side', round(side, 4))
    assert middle <= .01 and side <= .07
    inside = pixels[alpha > .99]
    assert len(inside) and np.abs(inside[:, :3]-(200, 90, 40)).max() <= 1, 'no dark rim from the empty margin'


def test_a_damaged_still_is_drawn_again(tmp_path, media):
    document = new_document(puppet_id='p', name='n', width=417, height=305, texture_sha=store.put_texture(media[1].read_bytes()))
    path = still.write_still(document, tmp_path)
    whole, other = path.read_bytes(), tmp_path/'other.png'
    Image.new('RGBA', (9, 9)).save(other)
    for damaged in (b'', whole[:200], whole[:-2000], whole[:5000]+bytes(50)+whole[5050:], other.read_bytes()):
        path.write_bytes(damaged)
        assert still.write_still(document, tmp_path) == path and path.read_bytes() == whole


def test_the_still_is_the_picture_itself_up_to_4096(tmp_path, media):
    sha = store.put_texture(media[1].read_bytes())
    document = new_document(puppet_id='p', name='n', width=417, height=305, texture_sha=sha)
    pad = still.sheet(document)
    with Image.open(still.write_still(document, tmp_path)) as image:
        pixels = np.asarray(image)
    assert np.array_equal(pixels[pad.top:pad.top+305, pad.left:pad.left+417], detailed())
    assert pixels[..., 3].sum() == detailed()[..., 3].sum(dtype=np.int64), 'the margin is transparent'


def test_one_document_names_one_still(tmp_path, media):
    sha = store.put_texture(media[1].read_bytes())
    told = dict(puppet_id='p', name='n', width=417, height=305, texture_sha=sha)
    first = still.write_still(new_document(**told), tmp_path/'a')
    stamp, drawn = first.stat().st_mtime_ns, first.read_bytes()
    assert still.write_still(new_document(**told), tmp_path/'a') == first and first.stat().st_mtime_ns == stamp
    for other in (new_document(**told), new_document(**dict(told, puppet_id='q', name='m'))):
        again = still.write_still(other, tmp_path/'b')
        assert (again.name, again.read_bytes()) == (first.name, drawn)
    assert still.write_still(new_document(**told, margin=.5), tmp_path/'b').name != first.name
    assert sorted(path.name for path in (tmp_path/'a').iterdir()) == [first.name], 'no temp file stays'


# ---------------------------------------------------------------- the undo step

def test_making_is_one_step_that_undoes_byte_for_byte(media):
    project = staged(*media, transform=dict(PLACED, opacity=.8), effects=MOVING, children=[(dict(scale_x=.3, scale_y=.3), {})])
    picture_of(project).effects['trackMatte'] = dict(v=1, source=clips_on(project, 'V3')[0].id, use='alpha', invert=False)
    project.validate()
    before, old, source = saved(project), copy.deepcopy(picture_of(project)), asset_of(project, picture_of(project))
    clip, stack = make(project)
    after = saved(project)
    assert stack.count() == 1 and stack.undoText() == MAKE and after != before

    times = ('id', 'source_in_ms', 'source_out_ms', 'timeline_in_ms', 'timeline_out_ms', 'playback_rate', 'enabled', 'audio_enabled')
    assert [getattr(clip, name) for name in times] == [getattr(old, name) for name in times]
    assert clip.transform.opacity == .8 and clip.effects['trackMatte'] == old.effects['trackMatte']
    record = binding(clip.effects)
    document = store.get_document(record['doc'])
    assert record['id'] == document['id'] and record['fps'] == FILM_FPS and document['name'] == '兔白'
    assert (document['canvas']['width'], document['canvas']['height']) == (417, 305)
    made = asset_of(project, clip)
    assert made.canonical_source == str(still.write_still(document, store.library_root().parent/'generated-media').resolve())
    assert made.display_name == source.display_name and made.video_metadata[KEY] == {'id': record['id'], 'format': 1, 'picture': [417, 305]}
    assert (made.video_metadata['width'], made.video_metadata['height']) == still.sheet(document).shown
    assert any(asset.asset_id == source.asset_id for asset in project.media_pool), 'the picture stays in the pool'

    stack.undo()
    assert saved(project) == before
    stack.redo()
    assert saved(project) == after


def test_the_frame_rate_is_the_projects(media):
    project = staged(*media)
    project.media_pool[0].video_metadata.pop('fps')             # a film that does not say
    assert 'fps' not in binding(make(project)[0].effects)


def test_two_clips_of_one_picture_share_its_still(media):
    """Two puppets, one file and one pool entry: both are drawn from the same picture."""
    project = staged(*media, children=[({}, {})])
    first, second = picture_of(project).id, clips_on(project, 'V3')[0].id
    for identity in (first, second):
        source = asset_of(project, clip_of(project, identity)).canonical_source
        QUndoStack().push(puppet_make.make_command(project, identity, puppet_make.prepare(source, '兔白')))
    one, two = clip_of(project, first), clip_of(project, second)
    assert one.asset_id == two.asset_id and binding(one.effects)['id'] != binding(two.effects)['id']
    assert asset_of(project, one).video_metadata[KEY]['id'] == binding(one.effects)['id']


def test_a_still_that_was_missing_is_back_for_the_clips_that_had_it(media):
    """The pool entry of an earlier puppet from the same picture, marked while its file was gone."""
    project = staged(*media, children=[({}, {})])
    first, _stack = make(project)
    entry = asset_of(project, first)
    healthy, file = copy.deepcopy(entry), Path(entry.canonical_source)
    file.unlink()
    entry.offline, entry.relink_state = True, 'offline'
    before, second, stack = saved(project), clips_on(project, 'V3')[0].id, QUndoStack()
    source = asset_of(project, clip_of(project, second)).canonical_source
    stack.push(puppet_make.make_command(project, second, puppet_make.prepare(source, '兔白')))
    entry = asset_of(project, clip_of(project, second))
    healthy.fingerprint = probe_media_identity(file)['fingerprint']         # it goes by the file's time as well
    assert entry == healthy and entry is asset_of(project, picture_of(project))
    stack.undo()
    assert saved(project) == before


def test_a_picture_enlarged_to_the_limit_is_refused_and_nothing_changes(media):
    project = staged(*media, transform=dict(scale_x=18., scale_y=18.))
    before = saved(project)
    with pytest.raises(picture_padding.CannotPad):
        make(project)
    assert saved(project) == before


# ---------------------------------------------------------------- the canvas

def rotated(folder):
    """A photo lying on its side, with the tag that stands it up."""
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.fromarray(detailed()[..., :3]).save(folder/'rotated.jpg', quality=95, exif=exif)
    return folder/'rotated.jpg'


def filling(folder):
    """A JPG of the canvas' own shape: its border is the canvas' border."""
    Image.fromarray(detailed()[..., :3]).resize((SIZE[0]*2, SIZE[1]*2)).save(folder/'filling.jpg', quality=95)
    return folder/'filling.jpg'


def large(folder):
    """Larger than the app reads a picture: it comes in at 4096, and its sheet goes down to 4096 again."""
    Image.fromarray(detailed()[..., :3]).resize((6000, 4000)).save(folder/'large.jpg', quality=90)
    return folder/'large.jpg'


CASES = {
    'plain': {},
    'placed': dict(transform=PLACED),
    'placed and keyed': dict(transform=PLACED, effects=MOVING),
    'crop filled up': dict(transform=dict(PLACED, scale_x=.6, scale_y=.6),
                           effects=dict(crop=dict(left=15., right=20., top=10., bottom=25., zoom_to_fill=True))),
    'redaction': dict(transform=PLACED, effects=dict(redactions=redactions('solid'))),
    'object mask': dict(transform=PLACED, effects=dict(object_masks=[box_mask()])),
    'child': dict(transform=PLACED, effects=MOVING, children=[(dict(position_x=.6, position_y=.4, scale_x=.3, scale_y=.3), {})]),
    'child of a mask': dict(transform=PLACED, effects=dict(object_masks=[box_mask(use='none')]),
                            children=[(dict(position_x=.6, position_y=.4, scale_x=.3, scale_y=.3), dict(mask_id='m'))]),
    '3D': dict(transform=PLACED, effects=dict(layer3d=dict(enabled=True, position_z=-.2, rotation_x=25., rotation_y=-40.))),
    'JPG that fills the canvas': dict(picture=filling),
    'photo with a rotation tag': dict(picture=rotated, transform=PLACED),
    '6000 x 4000 photo': dict(picture=large, transform=PLACED),
}


def canvas(project, moments=MOMENTS):
    """{(painter, ms): what it draws} with the graph the export captures."""
    masked, seen = any(clip.effects.get('object_masks') for track in project.video_tracks for clip in track.clips), {}
    with installed(lambda _purpose: Still()):
        for ms in moments:
            graph = graph_at(project, ms)
            seen['exported', ms] = exported_film(graph, ms)         # first: it loads the 3D painter, as the page does
            seen['paused', ms] = paused(graph, ms, masked=masked)
    return seen


@pytest.mark.parametrize('name', CASES)
def test_the_canvas_stays_as_it_was(media, tmp_path, name):
    case = dict(CASES[name])
    movie, picture = media
    if 'picture' in case:
        picture = case.pop('picture')(tmp_path)
    project = staged(movie, picture, **case)
    identity = picture_of(project).id
    before = canvas(project)
    picture_of(project).enabled = False
    alone = canvas(project)
    picture_of(project).enabled = True
    captions = [pose(project, ms, 'cue') for ms in MOMENTS]
    clip, _stack = make(project)
    assert clip.id == identity and binding(clip.effects)
    after = canvas(project)
    means = {key: round(float(np.abs(after[key]-before[key]).mean()), 3) for key in before}
    print(name, means)
    assert max(means.values()) <= LIMIT, means
    assert all(np.abs(before[key]-alone[key]).mean() > 2 for key in before), 'the picture is on the canvas'
    assert [pose(project, ms, 'cue') for ms in MOMENTS] == captions


def test_a_caption_that_hangs_on_the_picture_stays_where_it_is(media):
    project = staged(*media, transform=PLACED, effects=dict(MOVING, object_masks=[box_mask(use='none')]))
    for link in ({}, dict(mask_id='m')):
        caption_parents.bind(project, ['cue'], picture_of(project).id, 300, **link)
        before = [pose(project, ms, 'cue') for ms in MOMENTS]
        text = saved(project)
        _clip, stack = make(project)
        assert all(same(pose(project, ms, 'cue'), old) for ms, old in zip(MOMENTS, before))
        stack.undo()
        assert saved(project) == text


# ---------------------------------------------------------------- transitions to the clips beside it

def beside(media, folder):
    """The picture up to 1 s and another one of its size from there on, with a transition of 600 ms between them."""
    Image.fromarray(255-detailed()[..., :3]).save(folder/'later.png')
    project = staged(*media)
    earlier, other = picture_of(project), pooled(project, folder/'later.png')
    later = add_video_clip(project, 'V2', other.asset_id, timeline_in_ms=5000, audio_enabled=False)
    for clip, start in ((earlier, 0), (later, 1000)):
        clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms = start, start+1000, start, start+1000
    set_transition(project, 'video', 'V2', earlier.id, later.id, 'seam', 600)
    return project, earlier.id, later.id


def during(project, look, moments=(850, 1100)):
    """The film inside the transition, drawn by ``look``."""
    project.studio_state[TRANSITIONS][0]['look'] = look
    graph, seen = capture_video_graph(project), []
    windows = transition_windows(graph, 'video')
    for track in graph['video_tracks']:         # as ``export_video`` plans it (video_export.py)
        track['clips'] = [dict(clip, **{key: value for key, value in windows.get((track['id'], clip['id']), {}).items()
                                        if key not in ('id', 'track_id')}) for clip in track['clips']]
    with installed(lambda _purpose: Still()):
        for ms in moments:
            seen.append(exported_film(graph, ms))
    return seen


def look_of(name):
    return {'id': name, 'intensity': 1.} if name in VIDEO_LOOKS else {'id': name, 'params': CATALOG[name].defaults()}


def test_the_transitions_that_are_not_named_look_the_same(media, tmp_path):
    """Every one of ``SAME_SEAMS``; of the others one with a name of its own, and of the wipes one on either side."""
    stages = [beside(media, tmp_path) for _ in range(3)]
    for project, *clips in stages[1:]:
        identity = clips[project is stages[2][0]]
        source = asset_of(project, clip_of(project, identity)).canonical_source
        QUndoStack().push(puppet_make.make_command(project, identity, puppet_make.prepare(source, '兔白')))
    changed = {}
    for name in sorted(picture_padding.SAME_SEAMS_EARLIER | {'glitch', 'film_roll'}):
        before, *after = (during(project, look_of(name)) for project, *_clips in stages)
        changed[name] = [round(max(float(np.abs(one-two).mean()) for one, two in zip(before, made)), 3) for made in after]
    print(changed)
    assert all(max(changed[name]) <= LIMIT for name in picture_padding.SAME_SEAMS)
    assert all(changed[name][0] <= LIMIT < changed[name][1] for name in picture_padding.SAME_SEAMS_EARLIER-picture_padding.SAME_SEAMS)
    assert min(changed['glitch']+changed['film_roll']) > LIMIT


# ---------------------------------------------------------------- the canvas background, made from the lowest picture

class Posed(Still):
    """A frame of the engine in which nothing moved: the picture on its sheet, at the size asked for."""
    identity = 'fake-posed:1'

    def render(self, request):
        return np.array(request.pixels)


def background(project, setting, renderer, ms=400):
    """{painter: the canvas} with the picture as the lowest layer."""
    project.video_tracks[0].clips[0].enabled = False
    project.studio_state['canvas_background'] = setting
    graph = graph_at(project, ms)
    with installed(lambda _purpose: renderer):
        laid, shown = background_monitor(graph, ms)
        assert laid
        return dict(exported=exported_film(graph, ms), paused=shown, playing=background_playing(graph, ms, setting))


@pytest.mark.parametrize('renderer', [Still(), Posed()], ids=['the still', 'a frame'])
@pytest.mark.parametrize('blur', [0, 60, 100])
@pytest.mark.parametrize('name', ['portrait', 'placed', 'a thin strip', '6000 x 4000 photo'])
def test_a_blurred_background_keeps_its_look(media, tmp_path, name, blur, renderer):
    """The sheet's margins are not part of the picture: in the background they would be dark sides."""
    picture, transform = media[1], dict(scale_x=.3, scale_y=.3) if name == 'placed' else {}
    if name == 'a thin strip':
        picture = tmp_path/'strip.png'
        Image.fromarray(detailed()[..., :3]).resize((900, 14)).save(picture)
    elif name == '6000 x 4000 photo':
        picture, transform = large(tmp_path), dict(PLACED, scale_x=.4, scale_y=.4)
    project = staged(media[0], picture, transform=transform)
    setting, green = normalized(dict(mode='blur', blur=blur, dim=0)), normalized(dict(mode='color', colors=['#00ff00']))
    around = {key: (value == (0, 255, 0)).all(-1) for key, value in background(project, green, renderer).items()}
    before = background(project, setting, renderer)
    make(project)
    after = background(project, setting, renderer)
    means = {key: round(float(np.abs(after[key]-before[key])[around[key]].mean()), 3) for key in before}
    print(name, blur, means)
    assert all(before[key][around[key]].mean() > 20 and around[key].mean() > .1 for key in before), 'the background is seen'
    assert max(means.values()) <= 1, means


def test_the_picture_is_found_on_its_sheet_without_the_document():
    for side in range(1, 2731):                                 # from there on the sheet is made smaller
        document = new_document(puppet_id='p', name='n', width=side, height=100, texture_sha='0'*64)
        pad = still.sheet(document)
        assert puppet_layer.picture_part(*pad.shown) == (pad.left, pad.top, side, 100)
    for size in ((2731, 2731), (4096, 3000), (1234, 4096)):
        pad = picture_padding.even(*size)
        found, share = puppet_layer.picture_part(*pad.shown), pad.shown[0]/pad.size[0]
        assert np.abs(np.subtract(found, np.multiply((pad.left, pad.top, *size), share))).max() <= 1.01, size


def test_a_frame_for_the_background_is_one_whose_margins_can_be_cut_off():
    for size in ((6000, 4000), (2549, 2545), (1018, 1527), (1920, 1080), (900, 1603)):
        sheet = picture_padding.even(*size).shown
        for blur in (0, 60, 100):
            least = for_background(normalized(dict(mode='blur', blur=blur)), *sheet)
            frame = puppet_layer.scaled_size(*sheet, whole_margins(least, *sheet))
            left, top, *part = puppet_layer.picture_part(*frame)
            assert min(part) >= 140 and least*sheet[0]-.5 <= frame[0] <= least*sheet[0]+60, (size, blur, frame)
            assert abs(left-frame[0]/6) <= frame[0]/2000 and abs(top-frame[1]/6) <= frame[1]/2000, (size, blur, frame)


def test_a_background_costs_a_clip_without_a_puppet_nothing():
    image = QImage(60, 60, QImage.Format.Format_ARGB32)
    for effects in ({}, None, {'crop': {}}):
        assert puppet_layer.backdrop_picture(image, effects) is image
    assert puppet_layer.backdrop_picture(image, {KEY: {}}).size().toTuple() == (40, 40)


def test_the_colours_taken_from_the_picture_stay(page, tmp_path):
    """「从画面取色」 reads the lowest clip's file itself."""
    picture, picker = filling(tmp_path), page.canvas_background

    def alone(working):
        working.video_tracks[0].clips[0].enabled = False
        asset_of(working, picture_of(working)).canonical_source = str(picture)
    page.undo_stack.push(media_graph_command(page.project, '改动', alone))

    def taken():
        seen = []
        picker.picked.connect(lambda _token, colours: seen.append(colours))
        picker.sample_colors()
        _wait(lambda: seen)
        return [[int(colour[at:at+2], 16) for at in (1, 3, 5)] for colour in seen[0]]
    before = taken()
    assert taken() == before
    make(page.project, page.undo_stack)
    assert np.abs(np.subtract(taken(), before)).max() <= 2, before


# ---------------------------------------------------------------- a project without a film

def without_film(picture, folder):
    """The picture on V2 and a taller one on V3: the film has the size of the first one in use."""
    Image.fromarray(detailed()[..., :3]).resize((200, 400)).save(folder/'other.png')
    project = SubtitleProject(media=StudioMedia('', '', 0, ''),
                              video_tracks=[VideoTrack(f'V{number}', f'V{number}', [], z_index=number-1) for number in (1, 2, 3)])
    for track, file in (('V2', picture), ('V3', folder/'other.png')):
        add_video_clip(project, track, pooled(project, file).asset_id, timeline_in_ms=0, audio_enabled=False)
    clips_on(project, 'V3')[0].transform = VideoTransform(position_x=.85, scale_x=.4, scale_y=.4)
    return project


def film(project, folder):
    """What an export makes of the project: its size and rate, and the frame 保存当前帧 writes."""
    graph = capture_video_graph(project)
    with installed(lambda _purpose: Still()):
        frame = save_project_frame(export_project_snapshot(project), graph, 400, folder, 'frame', subtitles=False)
    return (graph['width'], graph['height'], project_fps(project)), rgb_of(QImage(frame['path']))


@pytest.mark.parametrize('was_saved', [False, True])
def test_the_film_keeps_its_size_when_no_film_gives_it_one(media, tmp_path, was_saved):
    """The still is larger than its picture. A saved project has the first picture as its main media by then."""
    project = without_film(media[1], tmp_path)
    if was_saved:
        project.validate()
    size, frame = film(project, tmp_path)
    assert size[:2] == (417, 305) and bool(project.media.path) == was_saved
    _clip, stack = make(project)
    made_size, made_frame = film(project, tmp_path)
    assert made_size == size and np.abs(made_frame-frame).mean() <= (LIMIT if was_saved else UNSAVED_LIMIT)
    stack.undo()
    undone_size, undone_frame = film(project, tmp_path)
    assert undone_size == size and (undone_frame == frame).all()


@pytest.mark.parametrize('was_saved', [False, True])
def test_the_film_keeps_its_size_without_the_picture_in_the_pool(media, tmp_path, was_saved):
    """移除未使用素材 takes the picture away once its clip shows the still; the next save looks for a main media."""
    project = without_film(media[1], tmp_path)
    if was_saved:
        project.validate()
    size, frame = film(project, tmp_path)
    _clip, stack = make(project)
    stack.push(media_graph_command(project, '移除未使用素材', remove_unused_media))
    assert len(project.media_pool) == 2
    again = load_project(save_project(project, tmp_path/'without.2byteproj'))
    made_size, made_frame = film(again, tmp_path)
    assert made_size == size and np.abs(made_frame-frame).mean() <= (LIMIT if was_saved else UNSAVED_LIMIT)


def test_a_mark_without_the_pictures_size_gives_the_stills(media, tmp_path):
    project = without_film(media[1], tmp_path)
    clip, _stack = make(project)
    asset = asset_of(project, clip)
    del asset.video_metadata[KEY]['picture']
    assert film(project, tmp_path)[0][:2] == (asset.video_metadata['width'], asset.video_metadata['height'])


# ---------------------------------------------------------------- saved and opened again

def test_the_puppet_is_there_when_the_project_is_opened_again(stage, tmp_path, monkeypatch):
    clip, _stack = make(stage)
    record, file = copy.deepcopy(clip.effects[KEY]), asset_of(stage, clip).canonical_source
    path = save_project(stage, tmp_path/'saved'/'puppet.2byteproj')
    for name in ('data', 'another computer'):
        machine(tmp_path, monkeypatch, name)
        again = load_project(path)
        clip = picture_of(again)
        assert clip.effects[KEY] == record
        assert asset_of(again, clip).video_metadata[KEY] == {'id': record['id'], 'format': 1, 'picture': [417, 305]}
        document = store.get_document(record['doc'], project_folder=path.parent)
        redrawn = still.write_still(document, tmp_path/name/'generated-media')
        assert redrawn.name == os.path.basename(file)
        with open(file, 'rb') as stream:
            assert redrawn.read_bytes() == stream.read()


# ---------------------------------------------------------------- binding on the main picture

def test_video_promotes_v1_and_reuses_the_current_frame(stage, monkeypatch):
    from twobyteasr.puppet import rig
    from twobyteasr.puppet.engine_renderer import EngineRenderer
    from twobyteasr.studio.puppet_video import read_frame, source_at
    from tests.layer_parity import all_painters, assert_same
    node = engine_process.node_binary()
    if not node:
        pytest.skip('source engine requires Node')
    root = Path(__file__).resolve().parents[1] / 'puppet'
    def launch(**kwargs):
        return engine_process.Engine._launch(node, root/'engine'/'index.ts', root)
    monkeypatch.setattr(engine_process, 'start', launch)
    main = stage.video_tracks[0].clips[0]
    # Keep the deformed video visible over the entire canvas.
    stage.video_tracks[1].enabled = False
    before = saved(stage)
    source = source_at(SimpleNamespace(timeline=SimpleNamespace(playhead_ms=400)), main, asset_of(stage, main))
    assert source[1] == 400
    made = puppet_make.prepare(source, '视频')
    stack = QUndoStack()
    stack.push(puppet_make.make_command(stage, main.id, made))
    track, promoted, asset = puppet_entry.located(stage, main.id)
    assert track.id != 'V1' and promoted.asset_id == main.asset_id and asset.canonical_source == source[0]
    effects = promoted.effects
    assert effects[KEY]['video'] is True
    data = read_frame(source)[..., [2, 1, 0, 3]].copy()
    with installed(EngineRenderer):
        def warp(array):
            result = puppet_layer.frame_bytes(((SIZE[0], SIZE[1], array), {}), effects, 400)
            (w, h, buf), _ = result
            return np.frombuffer(buf, np.uint8).reshape(h, w, 4)
        frame = warp(data)
        left, top, w, h = puppet_layer.picture_part(frame.shape[1], frame.shape[0])
        assert not frame[:top].any() and np.array_equal(frame[top:top+h, left:left+w], data)
        other = data.copy()
        other[..., 0] ^= 255
        assert np.array_equal(warp(other)[top:top+h, left:left+w], other)
        doc, pin = rig.add_pin(store.get_document(made.document), 'position', (200, 130), name='P')
        effects[KEY] = rig.dragged(doc, dict(effects[KEY], doc=store.put_document(doc)), pin, 400, to=(240, 130))
        shifted = warp(data)
        assert not np.array_equal(frame, shifted)
        from twobyteasr.puppet import picture
        # A cold preview shows the source while the engine opens. Compare the repaint when ready.
        preview = QImage(data.data, SIZE[0], SIZE[1], SIZE[0]*4, QImage.Format_ARGB32)
        puppet_layer.layer_picture(preview, effects, 400)
        _wait(lambda: picture.lane_state('preview') == 'ready', seconds=6)
        assert_same(all_painters(graph_at(stage, 400), 400))
    stack.undo()
    assert saved(stage) == before
    stack.redo()
    assert puppet_entry.located(stage, main.id)[1].effects[KEY]['video']


def test_video_toolbar_promotes_the_selected_film_in_one_step(stage, monkeypatch, tmp_path):
    from twobyteasr.puppet.engine_renderer import EngineRenderer
    if not engine_process.node_binary():
        pytest.skip('source engine requires Node')
    root = Path(__file__).resolve().parents[1] / 'puppet'
    monkeypatch.setattr(oc, 'status', lambda _: 'ready')
    monkeypatch.setattr(oc, 'entry_path', lambda _: root/'engine'/'index.ts')
    monkeypatch.setattr(oc, 'install_dir', lambda _: root)
    monkeypatch.setattr(puppet_entry, '_visible', True)
    notices = _notices(monkeypatch)
    path = save_project(stage, tmp_path/'live.2byteproj')
    with installed(EngineRenderer), opened(path, monkeypatch, seconds=15) as page:
        track = page.project.video_tracks[0]
        identity = track.clips[0].id
        page._video_clip_selected(track.id, identity)
        page.puppet_tool_button.click()
        _wait(lambda: not getattr(page, puppet_entry.RUNNING, False), seconds=12)
        assert not notices
        _wait(lambda: page.puppet_card.ready and page.puppet_card.editor.tool == 'position', seconds=5)
        owner, chosen = page._selected_video_clip()
        assert owner.id != track.id and chosen.id == identity and chosen.effects[KEY]['video']
        if os.environ.get('TWOBYTEASR_TEXT_SHOTS'):
            from tests.text_page import shot
            shot(page.puppet_card.card, 'video-pin')
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert puppet_entry.located(page.project, identity)[0].id == track.id


def test_the_main_picture_takes_no_puppet(stage):
    """mpv shows it itself, past the picture hooks (docs/architecture/puppet.md)."""
    main, value = stage.video_tracks[0], {'id': 'p', 'doc': 'a'*64}
    with pytest.raises(ValueError):
        set_puppet_command(stage, main.id, main.clips[0].id, value, '木偶')
    set_puppet_command(stage, main.id, main.clips[0].id, None, '去掉木偶')
    set_puppet_command(stage, 'V2', picture_of(stage).id, value, '木偶')


# ---------------------------------------------------------------- in the page: the menu entry

@pytest.fixture
def engine(monkeypatch):
    """The core pack counts as installed; its engine only starts and stops. Returns the engines started."""
    started = []

    def start(**_options):
        started.append(SimpleNamespace(closed=False))
        return SimpleNamespace(close=lambda engine=started[-1]: setattr(engine, 'closed', True))
    monkeypatch.setattr(oc, 'status', lambda _component: 'ready')
    monkeypatch.setattr(engine_process, 'start', start)
    puppet_entry.forget_entry_visibility()
    yield started
    puppet_entry.forget_entry_visibility()


@pytest.fixture
def page(tmp_path, monkeypatch, media, engine):
    path = save_project(staged(*media), tmp_path/'puppet.2byteproj')
    with installed(lambda _purpose: Still()), opened(path, monkeypatch) as opened_page:
        yield opened_page
        _wait(lambda: not working())


def working():
    return [thread for thread in threading.enumerate() if thread.name == 'puppet-making']


@pytest.fixture
def held(monkeypatch):
    """The worker waits before it reads the picture until ``go`` is set; ``begun`` lists what it was asked for."""
    real, state = puppet_make.prepare, SimpleNamespace(go=threading.Event(), begun=[])

    def prepare(source, *rest):
        state.begun.append(source)
        assert state.go.wait(30)
        return real(source, *rest)
    monkeypatch.setattr(puppet_make, 'prepare', prepare)
    yield state
    state.go.set()


def entry(page, monkeypatch):
    """(the entry on the V2 clip's menu or None)"""
    track = next(track for track in page.project.video_tracks if track.id == 'V2')
    found = [action for action in _clip_menu(page, monkeypatch, track, track.clips[0]) if action.text().startswith(MAKE)]
    assert len(found) <= 1
    return found[0] if found else None


def content(project):
    """What a making may change. An open page keeps a journal and probes media in other fields."""
    payload = project.to_dict()
    return copy.deepcopy((payload['video_tracks'], payload['audio_tracks'], [item['asset_id'] for item in payload['media_pool']],
                          payload['studio_state'].get('caption_timeline')))


def test_the_entry_says_why_a_picture_cannot_be_made_a_puppet(page, monkeypatch):
    def seen():
        action = entry(page, monkeypatch)
        return action and (action.text(), action.isEnabled())
    project, clip = page.project, picture_of(page.project)
    track, asset = next(track for track in project.video_tracks if track.id == 'V2'), asset_of(project, clip)
    assert seen() == (MAKE, True)
    asset.offline = True
    assert seen() == ('做成木偶（素材离线）', False)
    track.locked = True
    assert seen() == ('做成木偶（轨道已锁定）', False)
    project.studio_state['primary_video_track_id'] = 'V2'
    assert seen() == ('做成木偶（轨道已锁定）', False)
    track.locked = asset.offline = False
    assert seen() == (MAKE, True)
    clip.effects[KEY] = {'id': 'p', 'doc': 'a'*64}
    assert seen() is None, 'a puppet is not made again'
    del clip.effects[KEY]
    monkeypatch.setattr(oc, 'status', lambda _component: 'unavailable')
    puppet_entry.forget_entry_visibility()
    assert seen() is None
    planted(page)


def test_the_entry_makes_the_puppet_and_says_so(page, monkeypatch, engine):
    told, before = _notices(monkeypatch, page), content(page.project)
    identity, count = picture_of(page.project).id, page.undo_stack.count()
    entry(page, monkeypatch).trigger()
    _wait(lambda: page.save_state.text() == '已做成木偶')
    assert _shown_whole(page, page.save_state.text())
    assert [item.closed for item in engine] == [True] and told == [] and not _busy_dialogs(page)
    clip = picture_of(page.project)
    assert clip.id == identity and store.get_document(binding(clip.effects)['doc'])['name'] == 'portrait'
    assert page.undo_stack.count() == count+1 and page.undo_stack.undoText() == MAKE
    assert (page.timeline.selected_video_track_id, page.timeline.selected_video_clip_id) == ('V2', identity)
    assert page._selected_video_clip()[1] is clip
    assert 'portrait' in page.video_transform_selection_label.text(), 'the inspector names the picture, not the file'
    assert entry(page, monkeypatch) is None
    after = content(page.project)
    page.undo_stack.undo()
    assert content(page.project) == before and entry(page, monkeypatch).isEnabled()
    page.undo_stack.redo()
    assert content(page.project) == after


def test_two_picks_make_one_puppet(page, monkeypatch, engine, held):
    count = page.undo_stack.count()
    action = entry(page, monkeypatch)
    action.trigger()
    action.trigger()
    held.go.set()
    _wait(lambda: page.save_state.text() == '已做成木偶')
    QTest.qWait(200)
    assert len(engine) == len(held.begun) == 1 and page.undo_stack.count() == count+1


def test_a_pick_on_another_picture_meanwhile_says_why_nothing_starts(page, monkeypatch, engine, held):
    def place(working):
        add_video_clip(working, 'V2', picture_of(working).asset_id, timeline_in_ms=8000, audio_enabled=False)
    entry(page, monkeypatch).trigger()
    _wait(lambda: held.begun)
    page.undo_stack.push(media_graph_command(page.project, '再放一张', place))
    first, other = clips_on(page.project, 'V2')
    told, count = page.save_state.text(), page.undo_stack.count()
    puppet_entry.open_entry(page, first.id)
    assert page.save_state.text() == told
    puppet_entry.open_entry(page, other.id)
    assert page.save_state.text() == '上一个木偶还没做好' and _shown_whole(page, page.save_state.text())
    for language in ('en', 'ja'):
        text = json.loads((Path(puppet_make.__file__).parents[1]/'locales'/f'{language}.json').read_text('utf-8'))['上一个木偶还没做好']
        page._show_studio_hint(text)
        QTest.qWait(50)
        assert _shown_whole(page, text), language
    held.go.set()
    _wait(lambda: page.save_state.text() == '已做成木偶')
    assert len(engine) == 1 and page.undo_stack.count() == count+1 and KEY not in clip_of(page.project, other.id).effects


@pytest.mark.parametrize('shown, name', [('兔白.png', '兔白'), ('兔白 1.5', '兔白 1.5'), ('v2.final.JPG', 'v2.final'), ('兔白', '兔白')])
def test_a_name_loses_only_the_ending_of_its_file(page, monkeypatch, shown, name):
    page.undo_stack.push(media_graph_command(
        page.project, '改名', lambda working: setattr(asset_of(working, picture_of(working)), 'display_name', shown)))
    entry(page, monkeypatch).trigger()
    _wait(lambda: page.save_state.text() == '已做成木偶')
    assert store.get_document(binding(picture_of(page.project).effects)['doc'])['name'] == name
    label = page.video_transform_selection_label
    assert name in label.text()+label.toolTip()


# ---------------------------------------------------------------- in the page: what is in the user's hand meanwhile

@pytest.fixture
def button(monkeypatch):
    """The mouse button, as Qt tells it: ``button.down``."""
    state = SimpleNamespace(down=False)
    monkeypatch.setattr(puppet_make, 'QApplication', SimpleNamespace(
        mouseButtons=lambda: Qt.MouseButton.LeftButton if state.down else Qt.MouseButton.NoButton))
    return state


def waiting(page, held):
    """The worker is done; the page has had the time to see it."""
    held.go.set()
    _wait(lambda: not working())
    QTest.qWait(300)
    assert getattr(page, puppet_entry.RUNNING) and KEY not in picture_of(page.project).effects


@pytest.mark.parametrize('changes', [True, False])
def test_a_value_that_is_being_changed_is_waited_for(page, monkeypatch, held, changes):
    """The inspector's field, on its way from the first preview to the commit."""
    told, count = _notices(monkeypatch, page), page.undo_stack.count()
    entry(page, monkeypatch).trigger()
    old = page.video_scale_x.value()
    page.video_scale_x.setValue(old*.8)
    assert picture_of(page.project).id in page._video_transform_preview_overrides
    waiting(page, held)
    if not changes:
        page.video_scale_x.setValue(old)
    page._video_transform_control_committed()
    if changes:
        _wait(lambda: told)
        assert told[0]['detail'] == '片段在这期间改动过，请再做一次' and page.undo_stack.count() == count+1
        assert picture_of(page.project).transform.scale_x == pytest.approx(old*.008) and KEY not in picture_of(page.project).effects
    else:
        _wait(lambda: page.save_state.text() == '已做成木偶')
        assert told == [] and page.undo_stack.count() == count+1


def test_a_drag_is_waited_for(page, monkeypatch, held, button):
    told, count = _notices(monkeypatch, page), page.undo_stack.count()
    entry(page, monkeypatch).trigger()
    button.down = True
    waiting(page, held)
    button.down = False
    _wait(lambda: page.save_state.text() == '已做成木偶')
    assert told == [] and page.undo_stack.count() == count+1


@pytest.mark.parametrize('end', ['cancel', 'close'])
def test_waiting_for_a_drag_ends_with_the_page_or_a_cancel(page, monkeypatch, held, button, end):
    told, project, before = _notices(monkeypatch, page), page.project, content(page.project)
    entry(page, monkeypatch).trigger()
    button.down = True
    waiting(page, held)
    _wait(lambda: _busy_dialogs(page))
    if end == 'cancel':
        _busy_dialogs(page)[0].cancel_button.click()
    else:
        page.close_page()
        _wait(lambda: not getattr(page, puppet_entry.RUNNING))
    assert not getattr(page, puppet_entry.RUNNING) and not _busy_dialogs(page)
    button.down = False
    QTest.qWait(200)
    assert content(project) == before and told == []


def moved(project):
    picture_of(project).transform.position_x = .7


def blurred(project):
    picture_of(project).effects['redactions'] = redactions('blur')


def deleted(project):
    clips_on(project, 'V2').clear()


def locked(project):
    next(track for track in project.video_tracks if track.id == 'V2').locked = True


@pytest.mark.parametrize('change', [moved, blurred, deleted, locked])
def test_a_clip_that_changed_meanwhile_is_left_alone(page, monkeypatch, held, change):
    told = _notices(monkeypatch, page)
    entry(page, monkeypatch).trigger()
    _wait(lambda: held.begun)
    page.undo_stack.push(media_graph_command(page.project, '改动', change))
    before, count = content(page.project), page.undo_stack.count()
    held.go.set()
    _wait(lambda: told)
    [notice] = told
    assert (notice['heading'], notice['detail']) == ('没有做成木偶', '片段在这期间改动过，请再做一次')
    assert not notice['busy'] and not notice['guarded']
    assert content(page.project) == before and page.undo_stack.count() == count


def test_the_progress_window_comes_when_it_takes_long_and_cancels(page, monkeypatch, held):
    told, before, count = _notices(monkeypatch, page), content(page.project), page.undo_stack.count()
    action = entry(page, monkeypatch)
    action.trigger()
    started = time.monotonic()
    QTest.qWait(150)
    assert not _busy_dialogs(page) or time.monotonic()-started >= .5        # a short making shows no window
    _wait(lambda: _busy_dialogs(page))
    [dialog] = _busy_dialogs(page)
    assert time.monotonic()-started >= .4 and dialog.labelText() == '正在做成木偶'
    dialog.cancel_button.click()
    assert not _busy_dialogs(page)
    held.go.set()
    _wait(lambda: not working())
    QTest.qWait(200)
    assert content(page.project) == before and page.undo_stack.count() == count and told == []
    assert page.save_state.text() != '已做成木偶'
    entry(page, monkeypatch).trigger()                                      # and it can be picked again
    _wait(lambda: page.save_state.text() == '已做成木偶')


def test_another_project_or_a_closed_page_gets_nothing(page, monkeypatch, held, tmp_path, media):
    told, project = _notices(monkeypatch, page), page.project
    before = content(project)
    entry(page, monkeypatch).trigger()
    _wait(lambda: held.begun)
    other, ready = save_project(staged(*media), tmp_path/'other.2byteproj'), []
    page.open_project(other, on_ready=lambda: ready.append(True))
    _wait(lambda: ready and page.project is not project)
    untouched = content(page.project)
    held.go.set()
    _wait(lambda: not working())
    QTest.qWait(200)
    assert content(project) == before and content(page.project) == untouched

    held.go.clear()
    held.begun.clear()
    project = page.project
    entry(page, monkeypatch).trigger()
    _wait(lambda: held.begun)
    page.close_page()
    held.go.set()
    _wait(lambda: not working())
    QTest.qWait(200)
    assert content(project) == untouched and told == []


# ---------------------------------------------------------------- in the page: what the user has to read

def test_a_picture_that_cannot_be_read_says_so(page, monkeypatch, media, tmp_path):
    told, before = _notices(monkeypatch, page), content(page.project)
    damaged = tmp_path/'damaged.png'
    damaged.write_bytes(media[1].read_bytes()[:200])
    planted(page)
    asset_of(page.project, picture_of(page.project)).canonical_source = str(damaged)
    entry(page, monkeypatch).trigger()
    _wait(lambda: told)
    assert (told[0]['heading'], told[0]['detail']) == ('没有做成木偶', '这张图片读不出来，文件可能移动过或已损坏')
    assert content(page.project) == before


def test_a_picture_enlarged_to_the_limit_says_what_to_do(page, monkeypatch):
    told = _notices(monkeypatch, page)
    page.undo_stack.push(media_graph_command(page.project, '放大', lambda working: vars(
        picture_of(working).transform).update(scale_x=18., scale_y=18.)))
    before = content(page.project)
    entry(page, monkeypatch).trigger()
    _wait(lambda: told)
    assert (told[0]['heading'], told[0]['detail']) == ('没有做成木偶', '图片已经放大到接近上限，请先把它缩小一些')
    assert content(page.project) == before


def test_an_unexpected_fault_is_told_and_logged(page, monkeypatch, caplog):
    told, before = _notices(monkeypatch, page), content(page.project)

    def broken(*_arguments):
        raise RuntimeError('broken')
    monkeypatch.setattr(puppet_make, 'make_command', broken)
    entry(page, monkeypatch).trigger()
    _wait(lambda: told)
    assert (told[0]['heading'], told[0]['detail']) == ('没有做成木偶', '出了意外的问题，详细情况已写进程序日志')
    assert content(page.project) == before and 'RuntimeError: broken' in caplog.text


@pytest.mark.parametrize('effects, seams, said', [
    (['vignette'], [], '「暗角」的样子会有变化，不满意可以撤销。'),
    ([], ['glitch', 'of a later version'], '「色散故障、转场」的样子会有变化，不满意可以撤销。'),
    (['vignette', 'contrast'], ['glitch', 'film_roll'], '「暗角、对比度、色散故障」等的样子会有变化，不满意可以撤销。')])
def test_what_looks_different_afterwards_is_named(page, monkeypatch, effects, seams, said):
    """Told once it is done: nothing is asked before, and undo takes it back."""
    def decorate(working):
        picture = picture_of(working)
        picture.effects['fxStack'] = [dict(id=name, enabled=True, params={}) for name in effects]
        picture.timeline_out_ms = picture.source_out_ms = 2000
        for number, name in enumerate(seams):       # one before the picture and one after it
            other = add_video_clip(working, 'V2', picture.asset_id, timeline_in_ms=9000, audio_enabled=False)
            other.timeline_in_ms, other.timeline_out_ms = (2000, 4000) if number else (0, 1000)
            other.source_in_ms, other.source_out_ms = (2000, 4000) if number else (1000, 2000)
            if not number:
                picture.timeline_in_ms = picture.source_in_ms = 1000
            pair = (picture.id, other.id) if number else (other.id, picture.id)
            set_transition(working, 'video', 'V2', *pair, 'seam', 400)['look'] = dict(id=name)
    told, identity = _notices(monkeypatch, page), picture_of(page.project).id
    page.undo_stack.push(media_graph_command(page.project, '装饰', decorate))
    assert [row['look']['id'] for row in page.project.studio_state.get(TRANSITIONS, [])] == seams
    puppet_entry.open_entry(page, identity)
    _wait(lambda: told)
    [notice] = told
    assert (notice['heading'], notice['detail'], notice['guarded']) == ('已做成木偶', said, False)
    assert binding(clip_of(page.project, identity).effects) and page.undo_stack.undoText() == MAKE


# ---------------------------------------------------------------- the film's size after the still is probed again

def only_a_still(media):
    """A project of one picture that was made into a puppet before its first save, the picture itself gone."""
    from twobyteasr.projects.studio_project import hydrate_media_contract
    project = staged(*media)
    clip, _stack = make(project)
    still_asset = asset_of(project, clip)
    alone = SubtitleProject(media=StudioMedia(still_asset.canonical_source, still_asset.display_name, 5000, 'still'),
                            cues=[StudioCue('cue', 0, 900, '木偶')])
    alone.media_pool = [copy.deepcopy(still_asset)]
    identity = probe_media_identity(Path(still_asset.canonical_source))
    return alone, lambda: hydrate_media_contract(alone, identity, source_path=still_asset.canonical_source)


def test_the_film_keeps_the_pictures_size_when_the_still_is_probed_again(media):
    alone, probe = only_a_still(media)
    asset = probe()
    assert asset.video_metadata[KEY]['picture'] == [417, 305]
    assert (alone.media.width, alone.media.height) == (417, 305)


def test_a_mark_of_another_picture_goes_with_it(media, tmp_path):
    alone, _probe = only_a_still(media)
    from twobyteasr.projects.studio_project import hydrate_media_contract
    Image.fromarray(detailed()).save(tmp_path/'other.png')
    asset = hydrate_media_contract(alone, probe_media_identity(tmp_path/'other.png'), source_path=tmp_path/'other.png',
                                   asset_id=alone.media_pool[0].asset_id)
    assert KEY not in asset.video_metadata
    assert (alone.media.width, alone.media.height) == (417, 305)


@pytest.mark.parametrize('mark', ['text', 7, {'picture': 'wide'}, {'picture': [1]}, {'picture': ['a', 'b']}, {'picture': [-4, 0]}])
def test_a_damaged_mark_does_not_stop_a_project_from_opening(media, mark):
    alone, _probe = only_a_still(media)
    alone.media_pool[0].video_metadata[KEY] = mark
    metadata = alone.media_pool[0].video_metadata
    opened_again = SubtitleProject.from_dict(json.loads(saved(alone)))
    opened_again.validate()
    assert (opened_again.media.width, opened_again.media.height) == (metadata['width'], metadata['height'])
