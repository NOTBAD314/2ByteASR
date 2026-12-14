"""A puppet made, rigged, timed and cut with the product's own commands, through every output, with the real engine.

Nothing here draws but the engine built from this tree (``test_puppet_engine_parity``'s ``pack``; skipped where the
app's own Node is missing) and the five painters of ``layer_parity``: paused preview, playback thread, colour page
snapshot, the painter of a single frame and the one of the film. Every call of the picture hook is watched: a painter
that was handed the source picture instead of a frame is asked again, and fails when it never gets one.

    made        the canvas before 「做成木偶」 and after it, for a clip with each thing the making has to convert
    cut         in an open page: the menu entry, parts and keys through the puppet's session, the clip lengthened,
                split, copied, undone, saved and opened again; the outputs compared in mid-swing
    turned      the same on a clip that turns, grows and is cropped, with a chain that goes with a turned head

"Without the swing" is the same clip with its chain marked as baked and no baked keys: the engine then puts every node
exactly where the keys have it, so whatever differs is the chain lagging behind.

The colour page reduces every picture to its own canvas before it places it, so a picture shown larger than that comes
out softer there, puppet or not; a puppet's picture, half as large again as the one it was made from, nearly always is.
Its snapshot is therefore allowed what the same still without a puppet differs by at that place, and ``LIMIT`` on top.
"""
from __future__ import annotations

import copy
import json
import os
from fractions import Fraction
from itertools import combinations

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from tests.layer_parity import FILM_PAINTERS, exported_film, paused, rgb_of, write_movie
from tests.puppet_fakes import quiet_hooks  # noqa: F401
from tests.studio_layers import opened, select
from tests.test_picture_padding_pixels import CROPS, MOVING, PLACED, bitmap_mask, box_mask, detailed, redactions
from tests.test_puppet_engine_parity import _wait_for, pack  # noqa: F401
from tests.test_puppet_entry import _notices, _wait
from tests.test_puppet_make import entry, large, make, picture_of, saved, staged
from tests.test_puppet_sway_parity import every_hook_drew, seen  # noqa: F401
from tests.test_puppet_timeline_edit import clips_on, graph_at, spans, timeline
from twobyteasr.exports.frame_export import effect_still
from twobyteasr.playback import puppet_layer
from twobyteasr.projects import studio_project
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.puppet import physics, picture, rig, store
from twobyteasr.puppet.clip_binding import KEY, binding
from twobyteasr.studio import puppet_entry, puppet_session
from twobyteasr.timeline.studio_selection import ClipSelection

LIMIT = .35                         # of 255, the mean over the canvas, of any two outputs
SWUNG = 1000                        # the least pixels (sum of |RGB| over 60) the swing has to change on the canvas,
CLEARLY = 2*LIMIT                   # and the least mean: an output without it could not pass for one with it
WIDE, HIGH = 360, 480               # the figure
FOOT, HEAD = (150, 440), (150, 110)
HAIR = [(250, 70), (285, 190), (285, 330), (265, 440)]          # drawn as one stroke, the root first
SWING = (0, 0), (320, 36), (640, -30), (960, 0)                 # ms after the start: how far the hair's root is moved
LONG, CUT, COPIED = 12_000, 7000, 6000                          # the clip's length, the razor, the copy's distance
EARLY, BEFORE, RIGHT, AFTER = 440, 6840, CUT, 7160              # moments looked at; all but the first past 5 s


# ---------------------------------------------------------------- the project

def figure(path):
    """A head, a body and a long striped lock of hair beside them, clear all round."""
    image = Image.new('RGBA', (WIDE, HIGH), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.line(HAIR, fill=(60, 40, 160, 255), width=46, joint='curve')
    for number, (x, y) in enumerate(zip(np.linspace(266, 283, 12), np.linspace(96, 424, 12))):
        draw.rectangle((x-20, y-6, x+16, y+6), fill=[(255, 210, 60, 255), (240, 70, 120, 255)][number % 2])
    draw.line([(150, 60), (250, 70)], fill=(60, 40, 160, 255), width=40)
    draw.ellipse((HEAD[0]-75, HEAD[1]-80, HEAD[0]+75, HEAD[1]+80), fill=(250, 214, 176, 255))
    draw.ellipse((115, 90, 130, 110), fill=(40, 30, 60, 255))
    draw.ellipse((170, 90, 185, 110), fill=(40, 30, 60, 255))
    draw.rectangle((90, 190, 210, 465), fill=(80, 130, 220, 255))
    draw.rectangle((90, 300, 210, 320), fill=(250, 250, 250, 255))
    image.save(path)
    return path


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('puppet-timeline-parity')
    Image.fromarray(detailed()).save(folder/'portrait.png')
    return write_movie(folder/'film.mkv', frames=50), figure(folder/'figure.png'), folder/'portrait.png'


@pytest.fixture(autouse=True)
def one_data_folder(pack, monkeypatch):  # noqa: F811
    """``pack``'s, also for a page, which asks with an argument."""
    folder = studio_project.studio_data_root()
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda base=None: folder)
    puppet_entry.forget_entry_visibility()
    yield
    puppet_entry.forget_entry_visibility()


def note(capsys, title, payload):
    with capsys.disabled():
        print(f'\n[EVIDENCE] {title}: {json.dumps(payload, ensure_ascii=False, default=str)}')


def mean(first, second):
    return float(np.abs(first-second).mean())


# ---------------------------------------------------------------- what the outputs show

def puppet_in(graph):
    """The puppet clip of a graph cut to what is shown at one moment."""
    found, = [clip for track in graph['video_tracks'] for clip in track['clips'] if puppet_layer.has_puppet(clip['effects'])]
    return found


def shown(graph, ms, seen, painters=FILM_PAINTERS, masked=False):  # noqa: F811
    """{output: its canvas} at project time ``ms``, every puppet layer of it a frame of the engine."""
    clip = puppet_in(graph)
    asset = next(asset for asset in graph['media_pool'] if asset['asset_id'] == clip['asset_id'])
    source_ms = clip['source_in_ms']+ms-clip['timeline_in_ms']
    sheet = picture.size_only(asset['video_metadata']['height'], asset['video_metadata']['width'])
    result = {}
    for name, paint in painters.items():
        for _again in range(4):         # the preview does not wait long for a frame: a busy machine gets another try
            assert _wait_for(lambda: picture.puppet_picture(sheet, clip['effects'], source_ms) is not sheet, 60)
            seen.layers.clear(), seen.frames.clear()
            result[name] = paint(graph, ms, masked=True) if masked and paint is paused else paint(graph, ms)
            rows = seen.layers+seen.frames
            assert rows and {row.ms for row in rows} == {source_ms}, (name, source_ms, [row.ms for row in rows])
            if all(row.drawn for row in rows):
                break
        every_hook_drew(seen)
    return result


def agreement(pictures):
    """The largest mean difference between two outputs, the colour page aside, and which two."""
    return max((round(mean(pictures[one], pictures[two]), 3), one, two)
               for one, two in combinations(pictures, 2) if 'snapshot' not in (one, two))


def colour_page(pictures):
    """How far the colour page is from the paused preview."""
    return round(mean(pictures['snapshot'], pictures['paused']), 3)


def softened(graph, ms):
    """``colour_page`` for the clip's still as an ordinary picture at the same place."""
    graph = copy.deepcopy(graph)
    del puppet_in(graph)['effects'][KEY]
    return colour_page({name: FILM_PAINTERS[name](graph, ms) for name in ('paused', 'snapshot')})


def without_swing(graph):
    """The graph with every chain of its puppet where the keys put it (see the module's text)."""
    graph = copy.deepcopy(graph)
    effects = puppet_in(graph)['effects']
    document = store.get_document(effects[KEY]['doc'])
    effects[KEY] = dict(effects[KEY], baked=[chain['id'] for chain in document['chains']])
    assert document['chains'] and physics.active_chains(document, effects[KEY]) == []
    return graph


def swinging(project, ms, seen, report, title):  # noqa: F811
    """The outputs at ``ms``: they agree, and each one shows the swing. Returns them."""
    graph = graph_at(project, ms)
    pictures, still = shown(graph, ms, seen), shown(without_swing(graph), ms, seen)
    changed = {name: int((np.abs(pictures[name]-still[name]).sum(-1) > 60).sum()) for name in pictures}
    worst, apart, usual = max(agreement(pictures), agreement(still)), colour_page(pictures), softened(graph, ms)
    least = min(mean(pictures[name], still[name]) for name in pictures)
    report[title] = dict(ms=ms, worst_pair=worst, colour_page=apart, colour_page_without_a_puppet=usual,
                         pixels_the_swing_moves=min(changed.values()), mean_without_the_swing=round(least, 2))
    assert worst[0] <= LIMIT, (title, report[title])
    assert apart <= usual+LIMIT, (title, report[title])
    assert min(changed.values()) >= SWUNG and least > CLEARLY, (title, report[title])
    return pictures


def same(first, second):
    return [name for name in first if not np.array_equal(first[name], second[name])] == []


# ---------------------------------------------------------------- made: the canvas stays

def matte(project):
    """The picture is the hidden matte of the layer above it."""
    picture_of(project).effects['matteSource'] = dict(id='m', hidden=True, dismissed=False)
    clips_on(project, 'V3')[0].effects['trackMatte'] = dict(v=1, source='m', use='alpha', invert=False)


ABOVE = dict(position_x=.6, position_y=.4, scale_x=.3, scale_y=.3)
MADE = {
    'plain': {},
    'scale and position keys': dict(transform=PLACED, effects=MOVING),
    'four sides cropped': dict(transform=PLACED, effects=dict(crop=CROPS['rectangle'])),
    'crop filled up': dict(transform=dict(PLACED, scale_x=.6, scale_y=.6), effects=dict(crop=CROPS['filled'])),
    'ellipse crop': dict(transform=PLACED, effects=dict(crop=CROPS['ellipse'])),
    'pen crop': dict(transform=PLACED, effects=dict(crop=CROPS['soft pen'])),
    'solid redaction with keys': dict(transform=PLACED, effects=dict(redactions=redactions('solid'))),
    'mosaic with keys': dict(transform=PLACED, effects=dict(redactions=redactions('pixelate'))),
    'blur with keys': dict(transform=PLACED, effects=dict(redactions=redactions('blur'))),
    'box mask': dict(transform=PLACED, effects=dict(object_masks=[box_mask()])),
    'pen mask': dict(transform=PLACED, effects=dict(object_masks=[box_mask('pen')])),
    'bitmap mask': dict(transform=PLACED, effects=dict(object_masks=[bitmap_mask()])),
    'child': dict(transform=PLACED, effects=MOVING, children=[(ABOVE, {})]),
    '3D': dict(transform=PLACED, effects=dict(layer3d=dict(enabled=True, position_z=-.2, rotation_x=25., rotation_y=-40.))),
    'track matte': dict(transform=PLACED, children=[(dict(position_x=.5, scale_x=.95, scale_y=.95), {})], arrange=matte),
    '6000 x 4000 photo': dict(transform=PLACED, picture=large, film=(1920, 1080)),
}
# Cells and blur count in whole steps of the picture's pixels: inside the box up to one step of strength apart.
INSIDE = {'mosaic with keys': 1.5, 'blur with keys': LIMIT}


@pytest.mark.parametrize('name', MADE)
def test_the_canvas_is_the_same_before_the_making_and_drawn_by_the_engine(media, tmp_path, seen, name, capsys):  # noqa: F811
    case = dict(MADE[name])
    movie, _figure, portrait = media
    photo, arrange, film = case.pop('picture', None), case.pop('arrange', None), case.pop('film', None)
    project = staged(movie, portrait if photo is None else photo(tmp_path), **case)
    if arrange is not None:
        arrange(project)
        project.validate()
    masked, moments = 'object_masks' in case.get('effects', {}), (120, 700)
    painters = dict(exported_film=exported_film, paused=paused)         # the film first: it loads the 3D painter, as the page does
    if film:                # a film of the usual size: 4096 pixels on 270 lines are a coarse sample in either export
        painters['exported_film'] = lambda graph, ms: rgb_of(effect_still(graph, graph, {}, Fraction(ms), *film)[0])
    before = {ms: {key: (paint(graph_at(project, ms), ms, masked=True) if masked and paint is paused
                         else paint(graph_at(project, ms), ms)) for key, paint in painters.items()} for ms in moments}
    before_saved = saved(project)
    clip, stack = make(project)
    assert stack.count() == 1 and binding(clip.effects)
    after = {ms: shown(graph_at(project, ms), ms, seen, painters, masked) for ms in moments}
    means = {f'{key} {ms}': round(mean(before[ms][key], after[ms][key]), 3) for ms in moments for key in painters}
    note(capsys, f'made: {name}', means)
    assert max(means.values()) <= INSIDE.get(name, LIMIT), means
    stack.undo()
    assert saved(project) == before_saved
    picture_of(project).transform.opacity = 0.          # a hidden layer would still serve as a matte
    assert mean(painters['exported_film'](graph_at(project, 120), 120), before[120]['exported_film']) > 2, 'nothing to see'


# ---------------------------------------------------------------- in the page

def made_in(page, monkeypatch):
    """「做成木偶」 on the V2 clip's menu: the page's session for it."""
    told, count = _notices(monkeypatch, page), page.undo_stack.count()
    entry(page, monkeypatch).trigger()
    _wait(lambda: page.save_state.text() == '已做成木偶', 60)
    assert told == [] and page.undo_stack.count() == count+1
    select(page, next(track for track in page.project.video_tracks if track.id == 'V2'), picture_of(page.project))
    return puppet_session.of(page)


def rigged(session, alpha, *, kind, at):
    """One pin and a chain along the hair, each an undo step of its own: (the pin's part, the chain's)."""
    parts = []

    def pin(document, record):
        document, part = rig.add_pin(document, kind, at, name='固定' if kind == 'fixed' else '头', alpha=alpha)
        parts.append(part)
        return document, record

    def chain(document, record):
        document, part = rig.add_chain(document, HAIR, name='头发', alpha=alpha)
        parts.append(part)
        return rig.with_preset(document, part, 'long_hair'), record
    assert session.edit('加图钉', pin) and session.edit('加摆动链', chain)
    found = {part.id: part for part in session.parts()}
    assert set(found) == set(parts) and found[parts[1]].preset == 'long_hair' and len(found[parts[1]].pins) >= 3
    return tuple(parts)


def keyed(page, session, start, change):
    """``change(document, record, source ms, how far)`` at every moment of ``SWING`` after ``start``, as a drag of the
    tools ends: the playhead there, one undo step."""
    for after, far in SWING:
        page.timeline.playhead_ms = start+after
        assert session.source_ms() == start+after
        assert session.edit('摆姿势', lambda document, record: (document, change(document, record, session.source_ms(), far)))


def alpha_of(path):
    with Image.open(path) as image:
        return np.asarray(image)[..., 3]


def close_to_start(stack, project, start):
    while stack.canUndo():
        stack.undo()
    assert timeline(project) == start


def test_a_swinging_puppet_is_cut_like_any_clip_and_looks_the_same_everywhere(media, tmp_path, monkeypatch, seen, capsys):  # noqa: F811
    movie, figure_png, _portrait = media
    path, report = save_project(staged(movie, figure_png), tmp_path/'cut.2byteproj'), {}
    with opened(path, monkeypatch) as page:
        project, stack = page.project, page.undo_stack
        start, plain = timeline(project), {name: paint(graph_at(project, EARLY), EARLY) for name, paint in FILM_PAINTERS.items()}
        session = made_in(page, monkeypatch)
        unmoved = shown(graph_at(project, EARLY), EARLY, seen)
        report['made'] = {name: round(mean(plain[name], unmoved[name]), 3) for name in plain}
        assert max(far for name, far in report['made'].items() if name != 'snapshot') <= LIMIT

        _foot, hair = rigged(session, alpha_of(figure_png), kind='fixed', at=FOOT)
        session.select(hair)
        root = HAIR[0]

        def moved(document, record, ms, far):
            return rig.dragged(document, record, hair, ms, to=(root[0]+far, root[1]))
        keyed(page, session, 0, moved)
        assert mean(swinging(project, EARLY, seen, report, 'in the first five seconds')['exported'], unmoved['exported']) > CLEARLY

        identity = picture_of(project).id
        assert page._commit_clip_edit('V2', 'trim', clip_id=identity, start=0, end=LONG), page.save_state.text()
        keyed(page, session, CUT-600, moved)
        assert spans(clips_on(project, 'V2')) == [(0, LONG, 0, LONG)]
        whole = {ms: swinging(project, ms, seen, report, f'lengthened, {ms} ms') for ms in (BEFORE, CUT-40, RIGHT, AFTER)}

        # ---- split: each half shows what the whole clip showed, and has its own record
        page._razor_video_clip_at('V2', identity, CUT)
        left, right = clips_on(project, 'V2')
        assert spans([left, right]) == [(0, CUT, 0, CUT), (CUT, LONG, CUT, LONG)]
        for ms, then in whole.items():
            assert same(swinging(project, ms, seen, report, f'split, {ms} ms'), then), ms

        # ---- Alt and a drag: the copy plays the same source times, and keys written to it are its own
        page._copy_selected_clip_group(ClipSelection(video_ids={right.id}), COPIED)
        clone = clips_on(project, 'V2')[-1]
        assert spans([clone]) == [(CUT, LONG, CUT+COPIED, LONG+COPIED)]
        assert same(swinging(project, AFTER+COPIED, seen, report, 'the copy'), whole[AFTER])
        select(page, next(track for track in project.video_tracks if track.id == 'V2'), clone)
        page.timeline.playhead_ms = AFTER+COPIED
        assert session.clip() is clone and session.source_ms() == AFTER
        kept = {item.id: copy.deepcopy(item.effects) for item in clips_on(project, 'V2') if item.id != clone.id}
        assert session.edit('摆姿势', lambda document, record: (document, moved(document, record, session.source_ms(), 90)))
        changed = shown(graph_at(project, AFTER+COPIED), AFTER+COPIED, seen)
        assert agreement(changed)[0] <= LIMIT and mean(changed['exported'], whole[AFTER]['exported']) > CLEARLY
        assert {item.id: item.effects for item in clips_on(project, 'V2') if item.id != clone.id} == kept
        assert same(shown(graph_at(project, AFTER), AFTER, seen), whole[AFTER]), 'the original goes by its own keys'

        # ---- saved and opened again, undone to the first step, done again
        again = load_project(save_project(project, tmp_path/'saved'/'again.2byteproj'))
        assert timeline(again) == timeline(project)
        for ms, then in ((RIGHT, whole[RIGHT]), (AFTER+COPIED, changed)):
            assert same(shown(graph_at(again, ms), ms, seen), then), ms
        done, steps = timeline(project), stack.index()
        close_to_start(stack, project, start)
        assert same({name: paint(graph_at(project, EARLY), EARLY) for name, paint in FILM_PAINTERS.items()}, plain)
        while stack.canRedo():
            stack.redo()
        assert stack.index() == steps and timeline(project) == done
        assert same(shown(graph_at(project, AFTER+COPIED), AFTER+COPIED, seen), changed)
        report['undo steps'] = steps
        note(capsys, 'cut', report)
        QApplication.processEvents()


TURNING = dict(video_keyframes=dict(rotation=[[0, -8., 'linear'], [900, 14., 'ease-in-out'], [1600, 0., 'linear']],
                                    scale_x=[[0, .7, 'linear'], [1000, .95, 'linear']], scale_y=[[0, .7, 'linear'], [1000, .95, 'linear']]),
               crop=dict(left=6., right=12., top=4., bottom=18.))


def test_a_puppet_that_turns_and_grows_behind_a_crop_looks_the_same_everywhere(media, tmp_path, monkeypatch, seen, capsys):  # noqa: F811
    """The clip's own rotation, scale and rectangular crop, set on the picture before the making; the head pin turns and
    grows, the hair goes with it and swings; the whole puppet is turned too."""
    movie, figure_png, _portrait = media
    project = staged(movie, figure_png, transform=dict(position_x=.45, position_y=.52), effects=TURNING)
    path, report = save_project(project, tmp_path/'turned.2byteproj'), {}
    with opened(path, monkeypatch) as page:
        project = page.project
        start, plain = timeline(project), {name: paint(graph_at(project, EARLY), EARLY) for name, paint in FILM_PAINTERS.items()}
        session = made_in(page, monkeypatch)
        unmoved = shown(graph_at(project, EARLY), EARLY, seen)
        report['made'] = {name: round(mean(plain[name], unmoved[name]), 3) for name in plain}
        assert max(far for name, far in report['made'].items() if name != 'snapshot') <= LIMIT
        head, hair = rigged(session, alpha_of(figure_png), kind='bend', at=HEAD)
        assert next(part for part in session.parts() if part.id == hair).follow == head

        def turned(document, record, ms, far):
            record = rig.dragged(document, record, head, ms, rotation=far, scale=1+abs(far)/200)
            return rig.root_dragged(record, ms, rotation=far/4, scale=1+far/400, x=far/3)
        keyed(page, session, 0, turned)
        for ms in (560, 760):
            swinging(project, ms, seen, report, f'{ms} ms')
        assert page._commit_clip_edit('V2', 'trim', clip_id=picture_of(project).id, start=0, end=LONG), page.save_state.text()
        keyed(page, session, CUT-600, turned)
        whole = swinging(project, RIGHT, seen, report, 'lengthened')
        page._razor_video_clip_at('V2', picture_of(project).id, CUT)
        assert same(swinging(project, RIGHT, seen, report, 'right after the split'), whole)

        # ---- the crop still cuts: without it more of the figure shows
        graph = graph_at(project, RIGHT)
        puppet_in(graph)['effects'].pop('crop')
        uncropped = int((np.abs(shown(graph, RIGHT, seen)['exported']-whole['exported']).sum(-1) > 60).sum())
        report['pixels the crop hides'] = uncropped
        assert uncropped > SWUNG
        close_to_start(page.undo_stack, project, start)
        note(capsys, 'turned', report)
        QApplication.processEvents()
