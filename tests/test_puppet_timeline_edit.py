"""A puppet clip is cut like any picture clip: lengthened, trimmed, split, copied, nested, relinked, saved.

``clip.effects['puppet']`` goes with the clip through the very commands the timeline issues, and each clip
then has a record of its own. The records here are real (a document in a library of the test's own, keys on
the source clock); the pictures come from ``Posed``, which draws the frame's number and the record's content,
so a wrong time, a lost record or a key that two clips share shows in the picture as well as in the data.
"""
from __future__ import annotations

import copy
import math
import os
import shutil
from dataclasses import asdict
from fractions import Fraction
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QMessageBox

from tests.layer_parity import SIZE, exported, exported_film, paused, playing, write_movie, write_picture
from tests.puppet_fakes import installed, quiet_hooks  # noqa: F401
from tests.studio_layers import select, studio
from twobyteasr.exports.timeline_media import TIME_CONTRACT, resolve_frame_graph
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.playback import puppet_layer
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoTrack
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.puppet import store
from twobyteasr.puppet.clip_binding import KEY, bound, performance_digest, referenced_docs
from twobyteasr.puppet.document import new_document
from twobyteasr.studio.puppet_commands import set_puppet_command
from twobyteasr.studio.studio_helpers import probe_media_identity
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline import parenting
from twobyteasr.timeline.clip_effect_command import property_command
from twobyteasr.timeline.object_masks import ObjectMask, mask_command
from twobyteasr.timeline.razor_splice import RazorSplice
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, push_playhead_edit
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_video_clip, set_clip_effect_keys
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command
from twobyteasr.timeline.studio_transitions import set_transition

APP = QApplication.instance() or QApplication([])
FILM_FPS = 25.
PUPPET = 'pup-1'
KEYS = {'root.x': [[0, 0., 'ease-in-out'], [3000, 40., 'linear'], [12_000, -20., 'linear']],
        'root.rotation': [[500, 0., 'linear'], [9000, 15., 'linear']]}
OTHER_KEYS = {'root.x': [[0, 5., 'linear'], [8000, 60., 'linear']]}
OUTPUTS = dict(paused=('preview', paused), playing=('preview', playing), exported=('export', exported),
               exported_film=('export', exported_film))


class Posed:
    """Seven pixels to the right per frame (160 frames before it repeats), under a band whose colour is the
    record's content, worked out from a copy: the digest's memo would not see a record changed in place."""
    identity = 'fake-posed:1'

    def __init__(self):
        self.asked = []

    def render(self, request):
        told = digest_of(request.binding)
        self.asked.append(SimpleNamespace(frame=request.frame, purpose=request.purpose, record=told))
        result = np.roll(request.pixels, request.frame*7 % request.pixels.shape[1], axis=1)
        height = result.shape[0]
        result[height//3:height//2] = (*bytes.fromhex(told[:6]), 255)
        return result

    def close(self):
        pass


def digest_of(record):
    return performance_digest(copy.deepcopy(dict(record)))


# ---------------------------------------------------------------- the project

@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('puppet-timeline')
    return write_movie(folder/'film.mkv', frames=50), write_picture(folder/'padded.png')


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    return machine(tmp_path, monkeypatch, 'data')


def machine(tmp_path, monkeypatch, name):
    """The studio data folder (and so the puppet library) of a computer of its own."""
    root = tmp_path/name
    monkeypatch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda base=None: root)
    monkeypatch.setattr(store, '_TEXTURE_CHECKS', {})
    monkeypatch.setattr(store, '_EXPORT_FAILURES', {}, raising=False)
    return root


def puppet_of(picture, fps=FILM_FPS):
    """The record of a puppet made from ``picture``: its document stored, and keys on the source clock."""
    texture = store.put_texture(picture.read_bytes())
    sha = store.put_document(new_document(puppet_id=PUPPET, name='兔白', width=160, height=120, texture_sha=texture))
    return dict(bound({}, puppet_id=PUPPET, doc_sha=sha, fps=fps), keys=copy.deepcopy(KEYS))


def place(working, track_id, picture):
    """The picture as Studio pools and places one: listed with five seconds, at 0, without sound."""
    if not any(asset.asset_id == 'still' for asset in working.media_pool):
        identity = probe_media_identity(picture)
        working.media_pool.append(MediaAsset(
            'still', str(picture), picture.name, identity['fingerprint'], identity['duration_ms'],
            dict(has_video=True, width=160, height=120, fps=30.), dict(has_audio=False)))
    working.video_tracks.append(VideoTrack(track_id, track_id, [], z_index=len(working.video_tracks)))
    return add_video_clip(working, track_id, 'still', timeline_in_ms=0, audio_enabled=False)


def staged(movie, picture, fps=FILM_FPS):
    """A two second film on V1; on V2 a five second puppet."""
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 2000, 'film', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 900, '木偶')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FILM_FPS)
    project.media_pool[0].audio_metadata.update(has_audio=False)
    project.render_settings['_cue_domain'] = 'timeline'         # as in every project the editor has opened
    clip = place(project, 'V2', picture)
    project.validate()
    stack = QUndoStack()
    stack.push(set_puppet_command(project, 'V2', clip.id, puppet_of(picture, fps), '木偶'))
    assert spans(puppets(project)) == [(0, 5000, 0, 5000)]
    return project, stack


@pytest.fixture
def stage(media):
    return staged(*media)


def puppets(project):
    return [clip for track in project.video_tracks for clip in track.clips if KEY in clip.effects]


def clip_of(project, identity):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == identity)


def clips_on(project, track_id):
    return next(track for track in project.video_tracks if track.id == track_id).clips


def record(clip):
    return clip.effects[KEY]


def spans(clips):
    return [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in clips]


def lengthened(project, stack, long=12_000):
    """The right edge dragged to ``long``."""
    clip, = puppets(project)
    stack.push(clip_edit_command(project, 'V2', 'trim', clip_id=clip.id, start=clip.timeline_in_ms, end=long))
    return puppets(project)[0]


def rekeyed(project, stack, clip):
    """Other keys for this clip, as an editor of keys writes them."""
    track = next(track.id for track in project.video_tracks if any(item.id == clip.id for item in track.clips))
    stack.push(set_puppet_command(project, track, clip.id, dict(record(clip), keys=copy.deepcopy(OTHER_KEYS)), '改关键帧'))


TIMELINE = 'video_tracks', 'audio_tracks', 'av_track_groups', 'edit_sequence', 'cues'


def fields(project, names=(*TIMELINE, 'media_pool', 'studio_state')):
    """Every field a timeline edit may touch, by value."""
    payload = project.to_dict()
    return copy.deepcopy({name: payload[name] for name in names})


def timeline(project):
    """``fields`` of a project that is open in a page, which keeps its own journal and probes the media meanwhile."""
    return fields(project, TIMELINE)


def undone_and_redone(project, stack, before, steps=1):
    """The last ``steps`` undo to ``before`` and redo to what is there now, field by field."""
    after = fields(project)
    assert after != before
    for _step in range(steps):
        stack.undo()
    assert fields(project) == before
    for _step in range(steps):
        stack.redo()
    assert fields(project) == after


# ---------------------------------------------------------------- what the outputs ask for and show

def frame_at(source_ms, fps=FILM_FPS):
    return math.floor(source_ms*fps/1000+.5)


def graph_at(project, ms):
    """What the outputs draw ``ms`` from: the export's own graph, with the clips under the playhead."""
    return resolve_frame_graph(dict(capture_video_graph(project), media_time_contract=TIME_CONTRACT), Fraction(ms), None)


def shown(project, ms, outputs=tuple(OUTPUTS)):
    """{output: (the frame it asked the painter for, the digest of the record it asked with, its picture)}"""
    graph, result = graph_at(project, ms), {}
    for name in outputs:
        purpose, paint = OUTPUTS[name]
        fake = Posed()
        with installed(lambda _purpose: fake):
            picture = paint(graph, ms)
        assert {item.purpose for item in fake.asked} == {purpose}, name
        (frame, told), = {(item.frame, item.record) for item in fake.asked}
        result[name] = frame, told, picture
    return result


def asked(seen):
    """Of what ``shown`` found, the frames and records without the pictures."""
    return {name: item[:2] for name, item in seen.items()}


def frames(seen):
    return {name: item[0] for name, item in seen.items()}


def same_pictures(first, second):
    return asked(first) == asked(second) and all(np.array_equal(first[name][2], second[name][2]) for name in first)


def differ(first, second):
    """Visibly different in every output."""
    return all(np.abs(first[name][2]-second[name][2]).mean() > 1 for name in first)


# ---------------------------------------------------------------- longer and shorter

@pytest.mark.parametrize('fps', [25., 29.97])
def test_a_puppet_stretched_to_twelve_seconds_keeps_its_keys_and_plays_on(media, fps):
    project, stack = staged(*media, fps=fps)
    before, told = fields(project), copy.deepcopy(record(puppets(project)[0]))
    clip = lengthened(project, stack)
    assert spans([clip]) == [(0, 12_000, 0, 12_000)]
    assert record(clip) == told and told['keys'] == KEYS and told['fps'] == fps
    late = shown(project, 11_000)
    assert asked(late) == dict.fromkeys(OUTPUTS, (frame_at(11_000, fps), digest_of(told)))
    for name, (_frame, _record, picture) in late.items():
        assert np.abs(picture-late['exported'][2]).mean() <= .35, name
    assert differ(late, shown(project, 10_000))
    undone_and_redone(project, stack, before)


def test_the_left_edge_leaves_the_rest_of_the_pictures_where_they_were(stage):
    project, stack = stage
    clip = lengthened(project, stack)
    before, told = fields(project), copy.deepcopy(record(clip))
    pictures = {ms: shown(project, ms) for ms in (2500, 11_000)}
    stack.push(clip_edit_command(project, 'V2', 'trim', clip_id=clip.id, start=2400, end=12_000))
    clip, = puppets(project)
    assert spans([clip]) == [(2400, 12_000, 2400, 12_000)] and record(clip) == told
    for ms, then in pictures.items():
        assert same_pictures(shown(project, ms), then), ms
    undone_and_redone(project, stack, before)


# ---------------------------------------------------------------- two clips out of one

def containers(value):
    """The identity of each dict and list in ``value``."""
    if isinstance(value, dict):
        return {id(value)}.union(*(containers(item) for item in value.values()))
    if isinstance(value, (list, tuple)):
        return {id(value)}.union(*(containers(item) for item in value))
    return set()


ASPECTS = 'data', 'digest', 'key', 'picture'


def seen(project, identity, ms):
    effects = clip_of(project, identity).effects
    return dict(data=copy.deepcopy(effects[KEY]), digest=digest_of(effects[KEY]),
                key=puppet_layer.frame_key(copy.deepcopy(effects), 1000), picture=shown(project, ms))


def changes(before, after):
    return {name for name in ASPECTS if (not same_pictures(before[name], after[name]) if name == 'picture'
                                         else before[name] != after[name])}


def independent(project, stack, moments):
    """The two clips of ``moments`` ({clip id: a project time inside it}) have equal records, each its own: a
    change to either leaves the other's data, digest, cache key and pictures alone."""
    first, second = moments
    records = [record(clip_of(project, identity)) for identity in moments]
    assert records[0] == records[1] and digest_of(records[0]) == digest_of(records[1])
    assert not containers(records[0]) & containers(records[1]), 'the records share an object'
    for changed, other in ((first, second), (second, first)):
        before, spot = {identity: seen(project, identity, ms) for identity, ms in moments.items()}, fields(project)
        rekeyed(project, stack, clip_of(project, changed))
        after = {identity: seen(project, identity, ms) for identity, ms in moments.items()}
        assert {identity: changes(before[identity], after[identity]) for identity in moments} == {
            changed: set(ASPECTS), other: set()}
        assert after[changed]['digest'] != after[other]['digest']
        assert all(after[changed]['data'][name] == after[other]['data'][name] for name in ('id', 'doc', 'fps'))
        undone_and_redone(project, stack, spot)
        stack.undo()
        for identity, ms in moments.items():
            assert not changes(before[identity], seen(project, identity, ms)), 'undo did not bring the clip back'


def split_fast(project, stack, ms):
    """The razor on the clip."""
    clip, = puppets(project)
    command = clip_edit_command(project, 'V2', 'split', clip_id=clip.id, time_ms=ms)
    assert isinstance(command, RazorSplice)
    stack.push(command)


def split_fallback(project, stack, ms):
    """The same razor in a project with a transition anywhere: a splice is not enough then."""
    film, = clips_on(project, 'V1')
    stack.push(media_graph_command(project, '转场', lambda working: set_transition(
        working, 'video', 'V1', right_clip_id=film.id, edge='in', duration_ms=200)))
    clip, = puppets(project)
    command = clip_edit_command(project, 'V2', 'split', clip_id=clip.id, time_ms=ms)
    assert not isinstance(command, RazorSplice)
    stack.push(command)


def split_key(project, stack, ms):
    """The key: every unlocked track under the playhead."""
    push_playhead_edit(stack, project, 'split', ms)


@pytest.mark.parametrize('split', [split_fast, split_fallback, split_key])
def test_the_halves_of_a_split_puppet_are_two_puppets(stage, split):
    project, stack = stage
    whole = copy.deepcopy(record(lengthened(project, stack)))
    split(project, stack, 7000)
    stack.undo()
    before = fields(project)
    assert spans(puppets(project)) == [(0, 12_000, 0, 12_000)]
    stack.redo()
    undone_and_redone(project, stack, before)
    left, right = puppets(project)
    assert spans([left, right]) == [(0, 7000, 0, 7000), (7000, 12_000, 7000, 12_000)]
    assert record(left) == record(right) == whole
    cut = frame_at(7000)
    assert frames(shown(project, 6960)) == dict.fromkeys(OUTPUTS, cut-1)
    assert frames(shown(project, 7000)) == dict.fromkeys(OUTPUTS, cut)
    independent(project, stack, {left.id: 5000, right.id: 9000})


def copied(project, stack, delta=13_000):
    """Alt and a drag to the right: (original, copy)."""
    clip, = puppets(project)
    command = copy_selection_command(project, ClipSelection(video_ids={clip.id}), delta)
    stack.push(command)
    (identity,) = command.copied_selection.video_ids
    return clip.id, identity


def test_a_dragged_copy_is_a_puppet_of_its_own(stage):
    project, stack = stage
    whole = copy.deepcopy(record(lengthened(project, stack)))
    before = fields(project)
    original, clone = copied(project, stack)
    undone_and_redone(project, stack, before)
    assert spans(puppets(project)) == [(0, 12_000, 0, 12_000), (0, 12_000, 13_000, 25_000)]
    assert [record(clip) for clip in puppets(project)] == [whole, whole]
    assert same_pictures(shown(project, 11_000), shown(project, 24_000)), 'a copy plays the same source times'
    independent(project, stack, {original: 11_000, clone: 24_000})


# ---------------------------------------------------------------- Q and W

@pytest.mark.parametrize('key, kept, moment, then', [
    ('ripple_start', (1200, 12_000, 0, 10_800), 2000, 800),
    ('ripple_end', (0, 1200, 0, 1200), 800, 800),
])
def test_q_and_w_leave_the_survivor_its_puppet(stage, key, kept, moment, then):
    """``moment``: a project time that stays in the film, and ``then`` where it is after the key."""
    project, stack = stage
    told = copy.deepcopy(record(lengthened(project, stack)))
    before, was = fields(project), shown(project, moment)
    push_playhead_edit(stack, project, key, 1200, target_track_id='V2')
    clip, = puppets(project)
    assert spans([clip]) == [kept] and record(clip) == told
    assert asked(shown(project, then)) == asked(was) == dict.fromkeys(OUTPUTS, (frame_at(moment), digest_of(told)))
    undone_and_redone(project, stack, before)


def on_page(page, picture):
    """The picture on a track of its own: (track id, clip id)."""
    made = []

    def add(working):
        track_id = f'V{len(working.video_tracks)+1}'
        made[:] = track_id, place(working, track_id, picture).id
    page.undo_stack.push(media_graph_command(page.project, '放图片', add))
    return tuple(made)


def test_a_layer_hung_on_a_puppet_fares_after_q_and_w_as_on_any_picture(tmp_path, monkeypatch, media):
    """Through the page, whose undo history is what frees the children of a clip that goes away."""
    with studio(tmp_path, monkeypatch) as page, installed(lambda _purpose: Posed()):
        project, stack = page.project, page.undo_stack
        (lane, leader), (below, follower) = on_page(page, media[1]), on_page(page, media[1])
        stack.push(media_graph_command(project, '父级', lambda working: parenting.bind(working, follower, leader, 0)))
        stack.push(media_graph_command(project, '位置', lambda working: setattr(
            clip_of(working, leader).transform, 'position_x', .7)))
        select(page, SimpleNamespace(id=lane), SimpleNamespace(id=leader))       # Q and W cut the selected track
        page.timeline.playhead_ms = 400

        def outcome(edge):
            page._ripple_video_to_playhead(edge)
            (survivor,), (child,) = clips_on(project, lane), clips_on(project, below)
            link = child.effects.get(parenting.KEY)
            result = dict(span=spans([survivor]), kept_id=survivor.id == leader, child=spans([child]), pose=asdict(child.transform),
                          linked=link is not None and link['clip_id'] == survivor.id)
            told = survivor.effects.get(KEY)
            stack.undo()
            return result, told

        before = timeline(project)
        plain = {edge: outcome(edge) for edge in ('start', 'end')}
        assert timeline(project) == before
        value = puppet_of(media[1])
        stack.push(set_puppet_command(project, lane, leader, value, '木偶'))
        puppet = {edge: outcome(edge) for edge in ('start', 'end')}
        assert {edge: result for edge, (result, _told) in puppet.items()} == {edge: result for edge, (result, _told) in plain.items()}
        assert [told for _result, told in plain.values()] == [None, None]
        assert [told for _result, told in puppet.values()] == [value, value]
        assert plain['end'][0]['linked'] and plain['end'][0]['kept_id']


def test_the_page_cuts_a_puppet_with_these_commands(tmp_path, monkeypatch, media):
    """Edge drag, razor, Alt-drag and W as the timeline calls them, then all the way back and forward."""
    with studio(tmp_path, monkeypatch) as page, installed(lambda _purpose: Posed()):
        project, stack = page.project, page.undo_stack
        (track, identity), value = on_page(page, media[1]), puppet_of(media[1])
        stack.push(set_puppet_command(project, track, identity, value, '木偶'))
        start, states = stack.index(), [timeline(project)]
        assert page._commit_clip_edit(track, 'trim', clip_id=identity, start=0, end=12_000), page.save_state.text()
        states.append(timeline(project))
        page._razor_video_clip_at(track, identity, 7000)
        states.append(timeline(project))
        _left, right = clips_on(project, track)
        page._copy_selected_clip_group(ClipSelection(video_ids={right.id}), 6000)
        states.append(timeline(project))
        select(page, SimpleNamespace(id=track), SimpleNamespace(id=identity))
        page.timeline.playhead_ms = 600
        page._ripple_video_to_playhead('end')
        states.append(timeline(project))
        assert stack.index() == start+4 and all(first != second for first, second in zip(states, states[1:]))
        found = clips_on(project, track)
        assert spans(found) == [(0, 600, 0, 600), (7000, 12_000, 600, 5600), (7000, 12_000, 6600, 11_600)]
        assert [record(clip) for clip in found] == [value]*3
        assert len(set().union(*(containers(record(clip)) for clip in found))) == 3*len(containers(value))
        for state in reversed(states[:-1]):
            stack.undo()
            assert timeline(project) == state
        for state in states[1:]:
            stack.redo()
            assert timeline(project) == state


# ---------------------------------------------------------------- saved and opened again

EDITS = dict(
    stretched=lambda project, stack: None,
    left_edge=lambda project, stack: stack.push(clip_edit_command(
        project, 'V2', 'trim', clip_id=puppets(project)[0].id, start=2400, end=12_000)),
    split=lambda project, stack: split_fast(project, stack, 7000),
    split_fallback=lambda project, stack: split_fallback(project, stack, 7000),
    copied=lambda project, stack: copied(project, stack),
    q=lambda project, stack: push_playhead_edit(stack, project, 'ripple_start', 1200, target_track_id='V2'),
    w=lambda project, stack: push_playhead_edit(stack, project, 'ripple_end', 1200, target_track_id='V2'),
)


@pytest.mark.parametrize('edit', EDITS)
def test_the_puppets_are_there_when_the_project_is_opened_again(stage, tmp_path, monkeypatch, edit):
    project, stack = stage
    lengthened(project, stack)
    EDITS[edit](project, stack)
    rekeyed(project, stack, puppets(project)[-1])           # two clips of one puppet are no longer alike
    last = puppets(project)[-1]
    sha, = referenced_docs(project.to_dict())
    document = store.get_document(sha)
    path = save_project(project, tmp_path/'saved'/'puppet.2byteproj')
    kept = copy.deepcopy([(clip.id, *spans([clip]), record(clip)) for clip in puppets(project)])
    assert len(kept) == (2 if edit in ('split', 'split_fallback', 'copied') else 1)
    for name in ('data', 'another computer'):
        machine(tmp_path, monkeypatch, name)
        again = load_project(path)
        assert [(clip.id, *spans([clip]), record(clip)) for clip in puppets(again)] == kept
        assert {record(clip)['doc'] for clip in puppets(again)} == {sha}
        assert store.get_document(sha, project_folder=path.parent) == document
    late = shown(again, last.timeline_in_ms+400, ('paused', 'exported'))
    assert asked(late) == dict.fromkeys(late, (frame_at(last.source_in_ms+400), digest_of(kept[-1][-1])))


def drawn_nest(folder):
    """What renders a nest's picture, without rendering one."""
    def render(_project, nest):
        number = len(list(folder.glob('nest-*.mkv')))
        path = folder/f"nest-{number}.mkv"
        path.write_bytes(b'picture')
        return dict(path=str(path), digest=f'drawn-{number}', width=SIZE[0], height=SIZE[1], fps=FILM_FPS)
    return render


def test_a_puppet_in_a_nest_changes_when_the_nest_is_written_back(stage, tmp_path, monkeypatch):
    project, stack = stage
    told = copy.deepcopy(record(lengthened(project, stack)))
    outside, pictures = fields(project), shown(project, 11_000)
    command, nest = nests.nest_command(project, [puppets(project)[0].id], render=drawn_nest(tmp_path))
    stack.push(command)

    def inside(owner):
        tracks = nests.record_of(owner, nest['sequence_id'])['video_tracks']
        return [clip['effects'][KEY] for track in tracks for clip in track['clips']]
    assert puppets(project) == [] and inside(project) == [told]
    nested = fields(project)

    opened, window = nests.subproject(project, nest['sequence_id']), QUndoStack()
    clip, = puppets(opened)
    assert spans([clip]) == [(0, 12_000, 0, 12_000)] and record(clip) == told
    assert not containers(record(clip)) & containers(inside(project)[0])
    assert same_pictures(shown(opened, 11_000), pictures)
    track = next(track.id for track in opened.video_tracks if clip in track.clips)
    window.push(clip_edit_command(opened, track, 'split', clip_id=clip.id, time_ms=7000))
    rekeyed(opened, window, puppets(opened)[1])
    changed = dict(told, keys=OTHER_KEYS)
    assert [record(item) for item in puppets(opened)] == [told, changed]
    assert fields(project) == nested, 'the main sequence waits until the nest is written back'
    stack.push(nests.write_back_command(project, nest['sequence_id'], opened, render=drawn_nest(tmp_path)))
    assert inside(project) == [told, changed]
    written = fields(project)
    window.undo()
    rekeyed(opened, window, puppets(opened)[0])
    assert fields(project) == written, 'the window that edited the nest no longer reaches the main sequence'

    path = save_project(project, tmp_path/'saved'/'nest.2byteproj')
    machine(tmp_path, monkeypatch, 'another computer')
    again = load_project(path)
    assert inside(again) == [told, changed] and referenced_docs(again.to_dict()) == {told['doc']}
    assert store.get_document(told['doc'], project_folder=path.parent)['id'] == PUPPET
    undone_and_redone(project, stack, nested)
    undone_and_redone(project, stack, outside, steps=2)


# ---------------------------------------------------------------- the padded picture moved to another folder

def test_relinking_the_padded_picture_keeps_every_puppet_clip(stage, tmp_path, monkeypatch):
    """The relink dialog's own step: the half that starts after five seconds is still there."""
    from PySide6.QtWidgets import QLabel
    from twobyteasr.studio.studio_media_availability import StudioMediaAvailability
    project, stack = stage
    lengthened(project, stack)
    split_fast(project, stack, 7000)
    rekeyed(project, stack, puppets(project)[1])
    before, kept, pictures = fields(project), copy.deepcopy(puppets(project)), shown(project, 11_000)
    asset = next(item for item in project.media_pool if item.asset_id == 'still')
    old = asset.canonical_source
    (tmp_path/'moved').mkdir()
    moved = shutil.copy(old, tmp_path/'moved'/'padded.png')
    page = SimpleNamespace(project=project, undo_stack=stack, save_state=QLabel(), relink_button=QLabel(),
                           media_pool_panel=SimpleNamespace(refresh=lambda: None))
    flow = SimpleNamespace(page=page, relink_generation=1, cancel_relink=lambda: None, refresh=lambda: None)
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: asked.append(str(args[2])) or QMessageBox.Yes)
    count = stack.count()
    StudioMediaAvailability.apply_relink(flow, project, 'still', old, 1, dict(
        path=str(moved), status='available', identity=probe_media_identity(moved)))
    assert not any('截断' in text for text in asked)        # a picture is held: nothing is cut, so no warning says so
    assert stack.count() == count+1
    assert next(item for item in project.media_pool if item.asset_id == 'still').canonical_source == str(moved)
    assert puppets(project) == kept and spans(kept) == [(0, 7000, 0, 7000), (7000, 12_000, 7000, 12_000)]
    assert same_pictures(shown(project, 11_000), pictures)
    undone_and_redone(project, stack, before)


# ---------------------------------------------------------------- writers of the clip's other effects

MASK = ObjectMask.from_dict(dict(id='m', use='blur', feather=0, expand=0, invert=False, start_ms=0, end_ms=12_000, keys=[
    dict(ms=0, manual=True, shape=dict(kind='rect', coords=(.1, .4, .3, .6)))]))
MOTION = {'position_x': [[0, .3, 'linear'], [4000, .7, 'linear']]}
WRITERS = dict(
    effect_keys=lambda project, clip: media_graph_command(project, '混合', lambda working: set_clip_effect_keys(
        working, 'V2', clip.id, dict(blendMode='screen'))),
    property=lambda project, clip: property_command(
        project, 'V2', clip.id, 'video_keyframes', clip.effects.get('video_keyframes'), copy.deepcopy(MOTION), '关键帧'),
    mask=lambda project, clip: mask_command(project, 'V2', clip.id, 'm', MASK, '对象蒙版'),
)


@pytest.mark.parametrize('writer', WRITERS)
def test_writing_another_effect_never_touches_the_record_the_history_holds(stage, writer):
    """The record object of before the edit, which undo steps and caches may still hold, keeps its content."""
    project, stack = stage
    clip = lengthened(project, stack)
    held, told, before, pictures = record(clip), copy.deepcopy(record(clip)), fields(project), shown(project, 11_000)
    stack.push(WRITERS[writer](project, clip))
    assert fields(project) != before
    assert held == told == record(puppets(project)[0])
    assert asked(shown(project, 11_000)) == asked(pictures)
    rekeyed(project, stack, puppets(project)[0])
    assert held == told and record(puppets(project)[0])['keys'] == OTHER_KEYS
    undone_and_redone(project, stack, before, steps=2)
    stack.undo()
    stack.undo()
    assert held == told == record(puppets(project)[0]) and same_pictures(shown(project, 11_000), pictures)
