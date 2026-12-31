"""Removing a parent: its layers and captions stay where they are, in the same undo step."""
import pytest

from twobyteasr.caption_style import caption_parents
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.timeline import parenting
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import remove_video_clip
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, delete_selection_command
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand

from .studio_layers import add_adjustment, studio, write
from .test_parenting import corners, find, mask, same


@pytest.fixture
def family(tmp_path, monkeypatch):
    """A page with a moved parent that carries a layer and a caption."""
    with studio(tmp_path, monkeypatch, cues=[StudioCue('cue', 0, 900, '跟随父级')]) as page:
        project = page.project
        track, parent = add_adjustment(page)
        _track, child = add_adjustment(page)
        page.undo_stack.push(media_graph_command(project, 'bind', lambda working: parenting.bind(working, child.id, parent.id, 0)))
        page.undo_stack.push(caption_parents.bind_command(project, ['cue'], parent.id, 0, changed=page._changed))
        page._video_transform_committed(track.id, parent.id, dict(position_x=.6, position_y=.4, scale_x=.5, scale_y=.5, rotation=30.))
        yield page, track.id, parent.id, child.id


def caption(project):
    from .test_caption_parents import pose
    return pose(project, 0, 'cue')


def removals():
    yield 'menu', lambda project, track, clip: media_graph_command(project, '删除片段', lambda working: remove_video_clip(working, track, clip))
    yield 'clip', lambda project, track, clip: DeleteTrackCommand(project, 'video', track, clip_ids=[clip])
    yield 'track', lambda project, track, clip: DeleteTrackCommand(project, 'video', track)
    yield 'selection', lambda project, _track, clip: delete_selection_command(project, ClipSelection(video_ids={clip}))


@pytest.mark.parametrize('remove', [pytest.param(make, id=name) for name, make in removals()])
def test_children_stay_where_they_are(family, remove):
    page, track, parent, child = family
    project, stack = page.project, page.undo_stack
    place, words, count = corners(project, child), caption(project), stack.count()
    stack.push(remove(project, track, parent))
    assert stack.count() == count+1
    assert parent not in {clip.id for lane in project.video_tracks for clip in lane.clips}
    for _round in range(2):
        assert parenting.KEY not in find(project, child).effects and caption_parents.ref_of(project, 'cue') is None
        assert same(corners(project, child), place)
        assert {name: caption(project)[name] for name in words} == pytest.approx(words, abs=.05)
        stack.undo()
        assert find(project, child).effects[parenting.KEY]['clip_id'] == parent
        assert caption_parents.ref_of(project, 'cue')['clip_id'] == parent
        assert same(corners(project, child), place) and caption(project) == pytest.approx(words)
        stack.redo()


def test_other_edits_keep_their_own_command(family):
    page, _track, parent, child = family
    command = media_graph_command(page.project, '移动', lambda working: setattr(find(working, child).transform, 'position_x', .3))
    count = page.undo_stack.count()
    page.undo_stack.push(command)
    assert page.undo_stack.count() == count+1 and page.undo_stack.undoText() == '移动'
    assert find(page.project, child).effects[parenting.KEY]['clip_id'] == parent


def test_removing_a_tracked_mask_frees_what_follows_it(tmp_path, monkeypatch):
    from twobyteasr.timeline.object_masks import mask_command
    with studio(tmp_path, monkeypatch) as page:
        write(page, lambda working: working.video_tracks[0].clips[0].effects.update(
            object_masks=[mask([(0, (.1, .4, .3, .6)), (400, (.5, .5, .7, .7))])]))
        project = page.project
        film = project.video_tracks[0].clips[0]
        _track, child = add_adjustment(page)
        page.undo_stack.push(media_graph_command(project, 'bind', lambda working: parenting.bind(working, child.id, film.id, 0, mask_id='m')))
        page.timeline.playhead_ms = 400
        place = corners(project, child.id, 400)
        page.undo_stack.push(mask_command(project, project.video_tracks[0].id, film.id, 'm', None, '删除对象蒙版'))
        assert parenting.KEY not in find(project, child.id).effects
        assert same(corners(project, child.id, 400), place)
        page.undo_stack.undo()
        assert find(project, child.id).effects[parenting.KEY]['mask_id'] == 'm'
        assert same(corners(project, child.id, 400), place)


def test_a_mask_moved_to_its_own_layer_keeps_its_followers():
    from .test_parenting import clip, project
    tracked = mask([(0, (.1, .4, .3, .6)), (1000, (.5, .5, .7, .7))])
    film = project(clip('film', effects=dict(object_masks=[tracked])), clip('arrow', dict(scale_x=.1, scale_y=.1)), clip('cutout'))
    parenting.bind(film, 'arrow', 'film', 0, mask_id='m')
    place = corners(film, 'arrow', 800)
    find(film, 'film').effects = {}
    find(film, 'cutout').effects = dict(object_masks=[tracked])
    assert same(corners(film, 'arrow', 800), place)


def test_a_copied_family_follows_the_copied_parent(family):
    page, _track, parent, child = family
    command = copy_selection_command(page.project, ClipSelection(cue_ids={'cue'}, video_ids={parent, child}), 1500, page=page)
    page.undo_stack.push(command)
    copies = {clip.id: clip for lane in page.project.video_tracks for clip in lane.clips if clip.id in command.copied_selection.video_ids}
    (follower,) = [clip for clip in copies.values() if parenting.KEY in clip.effects]
    (leader,) = set(copies)-{follower.id}
    assert follower.effects[parenting.KEY]['clip_id'] == leader
    (words,) = command.copied_selection.cue_ids
    assert caption_parents.ref_of(page.project, words)['clip_id'] == leader
    assert find(page.project, child).effects[parenting.KEY]['clip_id'] == parent
    assert caption_parents.ref_of(page.project, 'cue')['clip_id'] == parent


def test_a_child_copied_alone_keeps_its_parent(family):
    page, _track, parent, child = family
    command = copy_selection_command(page.project, ClipSelection(video_ids={child}), 1500, page=page)
    page.undo_stack.push(command)
    (copied,) = command.copied_selection.video_ids
    assert find(page.project, copied).effects[parenting.KEY]['clip_id'] == parent
