"""Applying a cut sheet again: only what the AI changed is written, what a person did stays (2026-12-22)."""
import copy
import json
import time
from pathlib import Path

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.projects.studio_project import borrowed_record
from twobyteasr.timeline import cut_ai
from twobyteasr.timeline import cut_compile as cc
from twobyteasr.timeline import cut_ripple
from twobyteasr.timeline import cut_sheet as cs
from twobyteasr.timeline import edit_ledger as el
from twobyteasr.timeline.edit_ledger_commands import NEWER, withdraw_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import (active_video_clips, add_audio_clip, add_video_clip, create_audio_track,
                                                   create_video_track)
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, delete_selection_command

from .test_ai_cut import CUES as CAPTIONS
from .test_ai_cut import _project, app, media  # noqa: F401  (fixtures)
from .test_ai_cut import sheet as first_format

TITLE, PICTURE = 's01/layer/l1', 's01/picture/p1'
GLOW = {'id': 'gaussian_blur', 'params': {}, 'keyframes': {}, 'instance': 'b1'}


class Desk:
    """An open project the way a person and the AI both reach it: the undo stack and the cut sheet's own way in."""

    def __init__(self, project, path):
        self.project, self.path, self.stack = project, path, QUndoStack()

    def apply(self, sheet, **asked):
        return cc.apply_on_stack(self.project, copy.deepcopy(sheet), self.path, self.stack, **asked)

    def table(self):
        return el.read(self.project)

    def clip(self, name):
        """The clip or sound of a sheet item (``shot/role/id``), or the one with this id."""
        item = self.table()['objects'].get(name)
        wanted = item['id'] if item else name
        return next(c for tracks in (self.project.video_tracks, self.project.audio_tracks) for t in tracks
                    for c in t.clips if c.id == wanted)

    def track_of(self, clip_id):
        return next(t for tracks in (self.project.video_tracks, self.project.audio_tracks) for t in tracks
                    if any(c.id == clip_id for c in t.clips))

    def count(self):
        return sum(len(t.clips) for t in self.project.video_tracks) + sum(
            not c.linked_video_clip_id for t in self.project.audio_tracks for c in t.clips)

    def hand(self, name, change):
        """A person's change of one clip, as the property panels make it."""
        wanted = self.clip(name).id

        def mutate(working):
            change(next(c for tracks in (working.video_tracks, working.audio_tracks) for t in tracks
                        for c in t.clips if c.id == wanted))
        self.stack.push(media_graph_command(self.project, '手改', mutate))

    def add(self, file, track, start_ms, length_ms, source_ms=0):
        """A person drops a file of the pool on a picture track (made when there is none); the clip's id."""
        found = {}

        def mutate(working):
            lane = next((t for t in working.video_tracks if t.name == track), None) or create_video_track(working, track)
            asset = next(a for a in working.media_pool if a.canonical_source.endswith(file))
            found['id'] = add_video_clip(working, lane.id, asset.asset_id, timeline_in_ms=start_ms,
                                         source_in_ms=source_ms, source_out_ms=source_ms + length_ms,
                                         audio_enabled=False).id
        self.stack.push(media_graph_command(self.project, '加一个', mutate))
        return found['id']

    def add_sound(self, file, start_ms, length_ms, name='我的声音'):
        found = {}

        def mutate(working):
            lane = create_audio_track(working)
            lane.name = name
            asset = next(a for a in working.media_pool if a.canonical_source.endswith(file))
            found['id'] = add_audio_clip(working, lane.id, asset.asset_id, timeline_in_ms=start_ms,
                                         source_out_ms=length_ms).id
        self.stack.push(media_graph_command(self.project, '加声音', mutate))
        return found['id']

    def split(self, name, at_ms):
        clip = self.clip(name)
        self.stack.push(clip_edit_command(self.project, self.track_of(clip.id).id, 'split', clip_id=clip.id, time_ms=at_ms))

    def delete(self, name):
        self.stack.push(delete_selection_command(self.project, ClipSelection(video_ids={self.clip(name).id})))

    def graph(self):
        """Everything on the timeline, as plain data."""
        return copy.deepcopy([borrowed_record(track) for tracks in (self.project.video_tracks, self.project.audio_tracks)
                              for track in tracks])

    def whats(self, state=None):
        return [row['what'] for row in self.table()['changes'] if state in (None, row['state'])]


@pytest.fixture
def desk(app, media, tmp_path):  # noqa: F811
    return Desk(*_project(media, tmp_path))


def film_sheet(media):  # noqa: F811
    """Three shots over a 12 s narration (captions at 0, 2, 4, 5 and 7 s), every item with its id."""
    return {
        'format': cs.FORMAT, 'fps': 30, 'size': [320, 180],
        'media': {'pv': str(media/'pv.mp4'), 'kv': str(media/'kv.png')},
        'shots': [
            {'id': 's01', 'reason': '开场', 'picture': [{'id': 'p1', 'media': 'pv', 'in': 1, 'audio': 'duck'}],
             'layers': [{'id': 'l1', 'kind': 'title', 'text': '无限速', 'at': .5, 'dur': 1.5}]},
            {'id': 's02', 'at': 'cue:3', 'reason': '路网',
             'picture': [{'id': 'p1', 'media': 'pv', 'in': 5, 'audio': 'off'}],
             'layers': [{'id': 'l1', 'kind': 'image', 'media': 'kv', 'at': .5, 'dur': 1.5, 'pos': [.7, .5], 'scale': .4},
                        {'id': 'l2', 'kind': 'title', 'text': '天灾', 'at': 1, 'dur': 1}]},
            {'id': 's03', 'at': 'cue:5', 'reason': '收尾',
             'picture': [{'id': 'p1', 'media': 'pv', 'in': 10, 'audio': 'off'}],
             'sounds': [{'id': 's1', 'media': 'pv', 'at': .5, 'dur': .4}]}]}


def shot(sheet, shot_id):
    return next(item for item in sheet['shots'] if item['id'] == shot_id)


# ---------------------------------------------------------------- unchanged things stay

def test_applying_the_same_sheet_again_changes_nothing(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    before, rows = desk.graph(), len(desk.table()['changes'])
    report = desk.apply(film_sheet(media))
    assert desk.graph() == before
    assert len(desk.table()['changes']) == rows and report.kept == report.removed == report.review == []
    # What the table keeps is the sheet as it was applied; what was made is in its rows, one per item.
    assert 'compiled' not in desk.table()['sheet'] and desk.table()['sheet']['shots'][0]['picture'][0]['id'] == 'p1'
    assert rows == 7 and desk.whats()[0].startswith('第 1 镜 画面') and '第 1 镜 字卡：无限速' in desk.whats()


def test_changing_one_shot_keeps_every_other_clip_and_its_effects(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    first, third = desk.clip(PICTURE).id, desk.clip('s03/picture/p1').id
    desk.hand(PICTURE, lambda clip: clip.effects.update(fxStack=[GLOW]))
    changed = film_sheet(media)
    shot(changed, 's03')['picture'][0]['in'] = 12
    before = desk.graph()
    desk.apply(changed)
    assert desk.clip(PICTURE).id == first and desk.clip(PICTURE).effects['fxStack'] == [GLOW]
    assert desk.clip('s03/picture/p1').id == third and desk.clip('s03/picture/p1').source_in_ms == 12_000
    after = desk.graph()
    assert [clip['id'] for track in after for clip in track['clips']] == [c['id'] for t in before for c in t['clips']]
    assert desk.whats()[-1].startswith('第 3 镜 画面：换成 pv 00:12')


def test_an_inserted_layer_does_not_shift_the_others(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    old = {key: desk.clip(f's02/layer/{key}').id for key in ('l1', 'l2')}
    changed = film_sheet(media)
    shot(changed, 's02')['layers'].insert(0, {'kind': 'title', 'text': '新的', 'at': 0, 'dur': .4})
    plain = desk.apply(film_sheet(media)).warnings
    report = desk.apply(changed)
    assert {key: desk.clip(f's02/layer/{key}').id for key in ('l1', 'l2')} == old
    assert desk.clip('s02/layer/l3').effects['contentLayer']['doc']['text'] == '新的'
    assert [line for line in report.warnings if line not in plain] == [
        line for line in report.warnings if '没写 id' in line and 's02/layer/l3' in line]
    assert len(report.warnings) == len(plain) + 1
    # The same sheet without any ids is the same sheet.
    bare = copy.deepcopy(desk.table()['sheet'])
    for item in [entry for s in bare['shots'] for name in ('picture', 'layers', 'sounds') for entry in s.get(name, ())]:
        del item['id']
    before = desk.graph()
    assert desk.apply(bare).warnings == plain and desk.graph() == before


def test_an_id_is_not_used_again_for_something_else(desk, media):  # noqa: F811
    """The person deleted a title; a new one written without an id must not take its place in the table."""
    desk.apply(film_sheet(media))
    desk.delete('s02/layer/l2')
    changed = film_sheet(media)
    shot(changed, 's02')['layers'][1:] = [{'kind': 'title', 'text': '别的字', 'at': 1, 'dur': 1}]
    desk.apply(changed)
    assert desk.clip('s02/layer/l3').effects['contentLayer']['doc']['text'] == '别的字'


def test_the_person_cut_something_earlier_and_nothing_is_laid_out_again(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.stack.push(ripple_ranges_command(desk.project, [(2137, 3000)]))        # not a whole number of frames
    before = desk.graph()
    report = desk.apply(film_sheet(media))
    assert desk.graph() == before and report.kept == []
    changed = film_sheet(media)
    shot(changed, 's03')['picture'][0]['in'] = 12
    desk.apply(changed)
    track = cc.track_named(desk.project, '画面')
    assert desk.clip('s03/picture/p1').source_in_ms == 12_000
    assert all(a.timeline_out_ms == b.timeline_in_ms for a, b in zip(track.clips, track.clips[1:]))    # no gap, no overlap


# ---------------------------------------------------------------- what a person did stays

def test_two_rounds_after_a_person_worked_on_it(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))

    def smaller(clip):
        clip.transform.scale_x = clip.transform.scale_y = .5
        clip.transform.position_x = .3
    desk.hand(PICTURE, smaller)
    added = desk.add('kv.png', '图片', 8000, 1000)
    desk.split('s02/picture/p1', 5500)
    desk.stack.push(copy_selection_command(desk.project, ClipSelection(video_ids={desk.clip(TITLE).id}), 8000))
    copied = max(cc.track_named(desk.project, '字卡').clips, key=lambda clip: clip.timeline_in_ms).id
    desk.delete('s02/layer/l2')
    pieces = {clip.id for _track, clip in el.family(desk.project, desk.clip('s02/picture/p1').id)}
    after_hand = desk.count()

    one = film_sheet(media)
    shot(one, 's03')['picture'][0]['in'] = 12
    shot(one, 's03')['layers'] = [{'id': 'l1', 'kind': 'title', 'text': '第一轮', 'at': 0, 'dur': .4}]
    desk.apply(one)
    two = copy.deepcopy(one)
    shot(two, 's03')['layers'].append({'id': 'l2', 'kind': 'title', 'text': '第二轮', 'at': 4, 'dur': 1})
    desk.apply(two)

    picture = desk.clip(PICTURE)
    assert (picture.transform.scale_x, picture.transform.position_x) == (.5, .3)
    assert desk.clip(added).timeline_in_ms == 8000 and desk.clip(copied).timeline_in_ms == 8500
    assert {clip.id for _track, clip in el.family(desk.project, desk.clip('s02/picture/p1').id)} == pieces and len(pieces) == 2
    texts = [c.effects['contentLayer']['doc'].get('text') for t in desk.project.video_tracks for c in t.clips
             if c.effects.get('contentLayer')]
    assert '天灾' not in texts and texts.count('无限速') == 2
    assert desk.count() == after_hand + 2


def test_what_a_person_changed_is_kept_and_said_even_when_the_ai_changes_it(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.hand('s02/layer/l1', lambda clip: setattr(clip.transform, 'position_x', .2))
    desk.stack.push(clip_edit_command(desk.project, desk.track_of(desk.clip(TITLE).id).id, 'move',
                                      clip_id=desk.clip(TITLE).id, start=1200))
    changed = film_sheet(media)
    shot(changed, 's02')['layers'][0].update(pos=[.5, .9], scale=.6)
    shot(changed, 's01')['layers'][0].update(at=0)
    report = desk.apply(changed)
    image = desk.clip('s02/layer/l1').transform
    assert (image.position_x, image.position_y, image.scale_x) == (.2, .9, .6)      # each value on its own
    assert desk.clip(TITLE).timeline_in_ms == 1200
    assert len(report.kept) == 2 and all('你后来改过' in line for line in report.kept)
    assert any(line.startswith('s02/layer/l1') for line in report.kept)
    # The AI is told what the person changed, and sending the same sheet once more does not say it again.
    assert desk.apply(changed).kept == []


def test_a_named_item_may_be_overwritten(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    was = desk.clip(TITLE).id

    def retype(clip):
        clip.effects['contentLayer']['doc']['text'] = '我改的字'
    desk.hand(TITLE, retype)
    changed = film_sheet(media)
    shot(changed, 's01')['layers'][0]['text'] = '还是无限速'
    assert desk.apply(changed).kept and desk.clip(TITLE).effects['contentLayer']['doc']['text'] == '我改的字'
    report = desk.apply(changed, asked=[TITLE])
    assert desk.clip(TITLE).id == was and desk.clip(TITLE).effects['contentLayer']['doc']['text'] == '还是无限速'
    assert report.kept == [] and '换掉了你改的' in desk.whats()[-1]
    with pytest.raises(cs.CutSheetError, match='s02/layer/l2') as wrong:        # the message lists what can be named
        desk.apply(changed, asked=['s09'])
    assert 's09' in str(wrong.value) and desk.clip(TITLE).id == was


def test_a_named_shot_is_everything_in_it(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.hand(PICTURE, lambda clip: setattr(clip.transform, 'opacity', .3))
    desk.split(TITLE, 1200)
    desk.apply(film_sheet(media), asked=['s01'])
    assert desk.clip(PICTURE).transform.opacity == 1.
    title = desk.clip(TITLE)
    assert (title.timeline_in_ms, title.timeline_out_ms) == (500, 2000)
    assert len(el.family(desk.project, title.id)) == 1


def test_what_a_person_deleted_or_took_back_is_not_put_back(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.delete('s02/layer/l1')
    title = next(row for row in desk.table()['changes'] if '天灾' in row['what'])
    desk.stack.push(withdraw_command(desk.project, [title['id']])[0])
    count = desk.count()
    desk.apply(film_sheet(media))
    assert desk.count() == count
    desk.apply(film_sheet(media), asked=['s02/layer/l1'])
    assert desk.count() == count + 1 and desk.clip('s02/layer/l1').timeline_in_ms == 4500


def test_a_shot_that_was_cut_in_two_stays(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.split('s02/picture/p1', 5500)
    halves = [clip.id for _track, clip in el.family(desk.project, desk.clip('s02/picture/p1').id)]
    without = film_sheet(media)
    without['shots'] = [item for item in without['shots'] if item['id'] != 's02']
    report = desk.apply(without)
    assert [desk.clip(name).timeline_in_ms for name in halves] == [4000, 5500]
    assert any('s02/picture/p1' in line and '切开' in line for line in report.kept)
    # The first shot is longer now; it stops where the person's halves begin.
    assert desk.clip(PICTURE).timeline_out_ms == 4000
    assert not any('s02' in line and '切开' in line for line in desk.apply(without).kept)         # said once
    # What nobody touched went with the shot.
    assert not any(key.startswith('s02/layer') for key in desk.table()['objects'])
    assert any('s02/layer/l1' in line for line in report.removed)


# ---------------------------------------------------------------- whose the clips are

def test_a_renamed_project_is_still_recognised(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    before = desk.graph()
    cc.sidecar_path(desk.path).unlink()
    desk.path = desk.path.with_name('renamed.2byteproj')
    assert cc.saved_sheet(desk.project, desk.path)['shots'][2]['id'] == 's03'       # the copy in the project
    desk.apply(film_sheet(media))
    assert desk.graph() == before


def test_a_project_of_the_released_version_is_taken_over(app, media, tmp_path):  # noqa: F811
    """No table yet, only ``compiled`` in the file beside it: by shot, role and place in the list, ids unknown."""
    desk = Desk(*_project(media, tmp_path))
    sheet = first_format(media)
    desk.apply(sheet)
    stored = json.loads(cc.sidecar_path(desk.path).read_text(encoding='utf-8'))
    del desk.project.studio_state[el.KEY]                                   # as the released version leaves it
    old = dict(sheet, compiled=dict(stored['compiled'], clips={
        name: {key: value for key, value in row.items() if key != 'id'} for name, row in stored['compiled']['clips'].items()}))
    cc.sidecar_path(desk.path).write_text(json.dumps(old, ensure_ascii=False), encoding='utf-8')
    title = next(name for name, row in old['compiled']['clips'].items() if row['role'] == 'layer' and row['shot'] == 's01')
    desk.hand(title, lambda clip: setattr(clip.transform, 'rotation', 12.))
    before = desk.graph()
    assert cc.read_back(desk.project, old)['shots'][0]['layers'][0]['text'] == '无限速'
    report = desk.apply(sheet)
    assert desk.graph() == before and report.kept == []
    table = desk.table()
    assert table['objects'][TITLE]['id'] == title and len(table['objects']) == len(old['compiled']['clips'])
    assert el.by_hand(desk.project, table, TITLE) == {'t.rotation'}         # what they did before this version counts
    assert el.by_hand(desk.project, table, PICTURE) == set()


def test_an_old_manual_entry_is_not_laid_out(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.add('kv.png', '图片', 8000, 1000)
    count = desk.count()
    old = film_sheet(media)
    shot(old, 's03')['layers'] = [{'kind': 'image', 'media': 'kv', 'at': 1., 'dur': 1., 'origin': 'manual', 'track': '图片'}]
    desk.apply(old)
    assert desk.count() == count and 'origin' not in json.dumps(desk.table()['sheet'])


def test_a_newer_table_is_left_alone(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.project.studio_state[el.KEY]['v'] = el.VERSION + 1
    before, steps = desk.graph(), desk.stack.count()
    with pytest.raises(ValueError, match=NEWER[:12]):
        desk.apply(film_sheet(media))
    assert desk.graph() == before and desk.stack.count() == steps


def test_the_sheet_and_the_timeline_go_back_together(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    before, saved, table = desk.graph(), cc.sidecar_path(desk.path).read_bytes(), desk.table()
    broken = film_sheet(media)
    broken['narration'] = {'drop': [{'cues': ['2', '2']}]}
    shot(broken, 's03')['at'] = 'cue:nowhere'                               # found out only after the narration is cut
    with pytest.raises(cs.CutSheetError):
        desk.apply(broken)
    assert desk.graph() == before and cc.sidecar_path(desk.path).read_bytes() == saved and not desk.stack.canRedo()
    changed = film_sheet(media)
    shot(changed, 's03')['picture'][0]['in'] = 12
    desk.apply(changed)
    desk.stack.undo()
    assert desk.graph() == before and cc.sidecar_path(desk.path).read_bytes() == saved and desk.table() == table


# ---------------------------------------------------------------- footage, room, order

def test_new_footage_keeps_the_clip_and_lists_its_effects(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    was = desk.clip('s02/picture/p1').id
    keys = {'scale_x': [[0, 1., 'linear'], [1000, 1.3, 'linear']]}
    desk.hand('s02/picture/p1', lambda clip: clip.effects.update(fxStack=[GLOW], video_keyframes=keys))
    changed = film_sheet(media)
    shot(changed, 's02')['picture'][0].update(media='kv')
    shot(changed, 's02')['picture'][0].pop('in')
    report = desk.apply(changed)
    clip = desk.clip('s02/picture/p1')
    assert clip.id == was and clip.effects['fxStack'] == [GLOW] and clip.effects['video_keyframes'] == keys
    assert next(a for a in desk.project.media_pool if a.asset_id == clip.asset_id).canonical_source.endswith('kv.png')
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (4000, 7000)
    assert len(report.review) == 1 and 's02/picture/p1' in report.review[0] and '效果' in report.review[0]


def test_a_picture_gives_way_to_what_a_person_put_on_its_track(desk, media):  # noqa: F811
    """Shortened when they only meet at an edge; otherwise the AI's goes on a track below, so the person's is seen."""
    desk.apply(film_sheet(media))
    desk.delete('s02/picture/p1')
    edge = desk.add('kv.png', '画面', 4000, 1000)
    changed = film_sheet(media)
    shot(changed, 's02')['picture'] = [{'id': 'p2', 'media': 'pv', 'in': 6, 'audio': 'off'}]
    desk.apply(changed)
    clip = desk.clip('s02/picture/p2')
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms) == (5000, 7000, 7000)
    assert desk.track_of(clip.id).name == '画面' and desk.clip(edge).timeline_out_ms == 5000

    desk.delete('s02/picture/p2')
    desk.delete(edge)
    middle = desk.add('kv.png', '画面', 5000, 500)
    shot(changed, 's02')['picture'] = [{'id': 'p3', 'media': 'pv', 'in': 6, 'audio': 'off'}]
    desk.apply(changed)
    clip = desk.clip('s02/picture/p3')
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (4000, 7000)
    order = [track.name for track in sorted(desk.project.video_tracks, key=lambda track: track.z_index)]
    assert order.index('画面 2') == order.index('画面') - 1 and order[0] == cc.NARRATION_NAME
    seen = [found.id for _track, found in active_video_clips(desk.project, 5200)]       # bottom first, as it is painted
    assert seen.index(clip.id) < seen.index(middle) and desk.clip('s02/layer/l1').id == seen[-2]


def test_a_picture_whose_file_turned_up_is_shown(desk, media, tmp_path):  # noqa: F811
    """A placeholder card stands for a missing file. The sheet says the same before and after, the disk does not."""
    import shutil
    sheet = film_sheet(media)
    sheet['media']['bear'] = {'path': str(tmp_path/'bear.png'), 'note': '北极熊'}
    shot(sheet, 's02')['layers'][0]['media'] = 'bear'
    desk.apply(sheet)
    was = desk.clip('s02/layer/l1')
    assert was.effects['contentLayer']['doc']['text'] == '待替换：北极熊'
    shutil.copy(media/'kv.png', tmp_path/'bear.png')
    desk.apply(sheet)
    clip = desk.clip('s02/layer/l1')
    assert clip.id == was.id and 'contentLayer' not in clip.effects and clip.transform.position_x == .7
    shutil.move(tmp_path/'bear.png', tmp_path/'away.png')                   # a drive that is not there today
    before = desk.graph()
    desk.apply(sheet)
    assert desk.graph() == before


# ---------------------------------------------------------------- cutting the narration

def drop(sheet, start_s, end_s, why='重录'):
    return dict(sheet, narration={'drop': [{'vo_from': start_s, 'vo_to': end_s, 'why': why}]})


def test_a_cut_through_a_persons_clip_is_refused(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    inside = desk.add('kv.png', '我的贴图', 2200, 600)
    before, steps = desk.graph(), desk.stack.count()
    with pytest.raises(cs.CutSheetError) as refused:
        desk.apply(drop(film_sheet(media), 2, 3))
    assert 'kv.png' in str(refused.value) and '00:02.200' in str(refused.value) and '00:02.800' in str(refused.value)
    assert desk.graph() == before and desk.stack.count() == steps
    assert any('kv.png' in line for line in cc.preview(desk.project, drop(film_sheet(media), 2, 3)).report.warnings)
    desk.delete(inside)

    desk.add('kv.png', '我的贴图', 1500, 2000)                              # both reach past the cut on both sides
    music = desk.add_sound('pv.mp4', 0, 11_000)
    count = desk.count()
    desk.apply(drop(film_sheet(media), 2, 3))
    clip = desk.clip(music)
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_out_ms) == (0, 10_000, 10_000)
    assert len(desk.track_of(music).clips) == 1 and desk.count() >= count
    assert desk.whats('fixed') == ['删掉 00:02–00:03（1.0 秒）']
    assert next(row for row in desk.table()['changes'] if row['state'] == 'fixed')['why'] == '重录'


def test_every_person_clip_in_the_way_is_named_once(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.add('kv.png', '贴图一', 2500, 1000)
    desk.add_sound('pv.mp4', 2100, 500)
    desk.hand(TITLE, lambda clip: setattr(clip.transform, 'rotation', 5.))
    found = cut_ripple.check(desk.project, [(0, 3000)], desk.table())
    assert len(found) == 3 and sum('无限速' in line for line in found) == 1     # the AI's own, but the person worked on it
    assert cut_ripple.check(desk.project, [(8000, 9000)], desk.table()) == []


def test_sounds_after_a_cut_move_with_it(desk, media):  # noqa: F811
    changed = film_sheet(media)
    shot(changed, 's01')['sounds'] = [{'id': 's1', 'media': 'pv', 'at': 2.2, 'dur': .4}]
    desk.apply(changed)
    ours, own = desk.clip('s03/sound/s1').id, desk.add_sound('pv.mp4', 9000, 700)
    without = drop(film_sheet(media), 2, 3)
    desk.apply(without)
    assert desk.clip(own).timeline_in_ms == 8000 and desk.clip(own).timeline_out_ms == 8700
    assert desk.clip('s03/sound/s1').id == ours and desk.clip(ours).timeline_in_ms == 6500
    assert 's01/sound/s1' not in desk.table()['objects']
    desk.stack.undo()
    assert desk.clip(own).timeline_in_ms == 9000


def test_an_effect_sound_inside_the_cut_goes_and_is_said(desk, media):  # noqa: F811
    """A sound the AI's other tools put there is not in the sheet; the cut takes away what it was made for."""
    from twobyteasr.timeline.edit_ledger_commands import Writing
    desk.apply(film_sheet(media))
    desk.stack.beginMacro('音效')
    writing = Writing(desk.project, desk.stack.push)
    hit = desk.add_sound('pv.mp4', 2300, 300, '音效 2')
    writing.note('冲击声', about='sound:hit')
    writing.close()
    desk.stack.endMacro()
    report = desk.apply(drop(film_sheet(media), 2, 3))
    assert all(clip.id != hit for track in desk.project.audio_tracks for clip in track.clips)
    assert any('冲击声' in line for line in report.removed)
    assert el.refusal(desk.project, desk.table(), 'sound:hit', 2000) == ''         # the cut did it, not the person


def test_a_picture_under_a_cut_is_one_piece_again(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    was = desk.clip(PICTURE).id
    desk.apply(drop(film_sheet(media), 2, 3))
    clip = desk.clip(PICTURE)
    assert clip.id == was and len(el.family(desk.project, was)) == 1
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) == (0, 3000, 1000, 4000)
    assert el.by_hand(desk.project, desk.table(), PICTURE) == set()
    before = desk.graph()
    desk.apply(drop(film_sheet(media), 2, 3))
    assert desk.graph() == before


def test_a_replay_on_the_picture_track_is_not_narration(desk, media):  # noqa: F811
    end = cc.narration_end(desk.project)
    replay = film_sheet(media)
    replay['media']['vo'] = str(media/'vo.wav')
    replay['end'] = {'time': 14}
    shot(replay, 's03')['picture'] = [{'id': 'p1', 'media': 'vo', 'in': 1, 'audio': 'off'}]
    desk.apply(replay)
    assert desk.clip('s03/picture/p1').timeline_out_ms == 14_000
    assert cc.narration_end(desk.project) == end == 12_000 and len(cc.narration_spans(desk.project)) == 1
    desk.apply(drop(replay, 1, 2))                                          # and the replay is not cut with it
    assert len(cc.narration_spans(desk.project)) == 2 and cc.narration_end(desk.project) == 11_000


# ---------------------------------------------------------------- a recording that is only cut

def cuts(*drops, **more):
    """A sheet that takes these stretches out of the recording and lays nothing on it."""
    return {'format': cs.FORMAT, 'fps': 30, 'size': [320, 180], 'narration': {'drop': [
        {'cues': [item], 'why': '重录'} if isinstance(item, str) else {'vo_from': item[0], 'vo_to': item[1], 'why': '停顿'}
        for item in drops]}, **more}


@pytest.fixture
def film(app, media, tmp_path):  # noqa: F811
    """The project's own recording has a picture: 20 s, captions at 0, 2, 4, 5 and 7 s."""
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    project = SubtitleProject(StudioMedia(str(media/'pv.mp4'), duration_ms=20_000), cues=[StudioCue(*row) for row in CAPTIONS])
    project.validate()
    path = save_project(project, tmp_path/'film.2byteproj')
    project = load_project(path)
    bind_studio_reader(project)
    return Desk(project, path)


def told(desk, sheet, who='用户'):
    """The warnings of a preview and of applying the same sheet: they are the same ones."""
    before = cc.preview(desk.project, sheet, base_dir=desk.path.parent, previous=cc.saved_sheet(desk.project, desk.path),
                        who=who)
    after = desk.apply(sheet, who=who)
    assert sorted(before.report.warnings) == sorted(after.warnings)
    assert before.report.end_ms == pytest.approx(after.end_ms, abs=2)
    return before.report.warnings


def test_a_recording_is_cut_without_any_shot(film):
    assert told(film, cuts('3', (8, 9))) == []
    assert [cue.id for cue in film.project.cues] == ['1', '2', '4', '5']
    assert [(a, b) for a, b, _at, _rate in cc.narration_spans(film.project)] == [(0, 4000), (5000, 8000), (9000, 20_000)]
    back = cc.read_back(film.project, cc.saved_sheet(film.project, film.path))
    assert back['shots'] == [] and len(back['narration']['drop']) == 2
    back['narration']['drop'].append({'vo_from': 12, 'vo_to': 13, 'why': '走神'})
    assert told(film, back) == [] and len(cc.narration_spans(film.project)) == 4
    with pytest.raises(cs.CutSheetError, match='narration.drop'):               # nothing at all is still a mistake
        cs.clean({'format': cs.FORMAT})


def test_the_shots_may_not_be_forgotten(desk, media):  # noqa: F811
    """Only the new cut is sent: that would take every picture off."""
    desk.apply(film_sheet(media))
    before = desk.graph()
    for run in (desk.apply, lambda sheet: cc.preview(desk.project, sheet)):
        with pytest.raises(cs.CutSheetError, match='3 镜'):
            run(cuts((2, 3)))
    assert desk.graph() == before


def test_the_length_is_the_timelines(film, desk, media):  # noqa: F811
    """There is no second of tail when nothing is there to fill it; with a picture there is."""
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    sheet = cuts((8, 9), shots=[{'id': 's01', 'reason': '只删段'}])
    assert '片长 00:19.000' in cc.preview(film.project, sheet).table()
    assert film.apply(sheet).end_ms == timeline_duration_ms(film.project) == 19_000
    for run in (lambda sheet: cc.preview(desk.project, sheet).report, desk.apply):
        assert run(film_sheet(media)).end_ms == 13_000
    own = desk.add_sound('pv.mp4', 12_000, 6000)                            # a sound of the person's goes on after it
    changed = drop(film_sheet(media), 2, 3)
    assert cc.preview(desk.project, changed).report.end_ms == desk.apply(changed).end_ms == 17_000
    assert desk.clip(own).timeline_out_ms == timeline_duration_ms(desk.project) == 17_000


def test_the_preview_lists_what_is_still_to_be_cut(film):
    """In both times, with the lines it takes: the numbers of the recording look like those of the timeline."""
    film.apply(cuts((2, 3)))                                                # caption 2 is one second long now
    shown = cc.preview(film.project, cuts((2, 3), '3', (5.5, 7.5)), previous=cc.saved_sheet(film.project, film.path)).table()
    first = next(line for line in shown.splitlines() if '重录的一句' in line)
    assert '00:03–00:04' in first and '录像 00:04–00:05' in first and '删掉 3「重录的一句」' in first and '重录' in first
    second = next(line for line in shown.splitlines() if '在天灾肆虐' in line)
    assert '00:04.5–00:06.5' in second and '录像 00:05.5–00:07.5' in second and '切短 4「在天灾肆虐的近未来」、5「' in second
    assert '要删 2 段' in shown and '00:02–00:03' not in shown                # the first cut is made already
    assert '要删' not in cc.preview(film.project, cuts((2, 3)), previous=cc.saved_sheet(film.project, film.path)).table()


def test_the_window_knows_the_cuts_of_every_round(film):
    """A cut named by its caption has its time only in the file beside the project."""
    from twobyteasr.studio.ai_cut_ui import preview_of
    film.apply(cuts('3', (5.5, 7.5)))
    left_out = cuts((5.5, 7.5))
    assert '00:04–00:05（重录） 以前已经删掉' in ''.join(preview_of(film.project, film.path, left_out).report.warnings)
    assert cc.preview(film.project, left_out).report.warnings == []


def test_a_new_cut_that_finds_nothing_is_said(film):
    film.apply(cuts('3', (2, 3)))
    back = cc.read_back(film.project, cc.saved_sheet(film.project, film.path))
    for sheet in (cuts('3', (2, 3)), back):                                 # left from the last round: normal
        assert told(film, sheet) == []
    lines = told(film, cuts('3', (2, 3), (4.2, 4.8), '99'))
    assert len(lines) == 2 and all('什么都没删' in line for line in lines)
    # the numbers read off the timeline were something else in the recording
    assert '第 3 条' in lines[0] and '录像里' in lines[0] and '00:06.2–00:06.8' in lines[0]
    assert '第 4 条' in lines[1] and '99' in lines[1]
    assert told(film, cuts('3', (2, 3), (4.2, 4.8), '99')) == []             # said once
    assert '什么都没删' in told(film, cuts('3', (2, 3), (4.2, 4.8), '99', (60, 61)))[0]        # after the end of the recording


def test_a_cut_no_longer_listed_does_not_come_back(film):
    film.apply(cuts('3', (8, 9)))
    back = cc.read_back(film.project, cc.saved_sheet(film.project, film.path))
    assert told(film, cuts('3', (8, 9))) == told(film, back) == []
    before = film.graph()
    back['narration']['drop'] = [row for row in back['narration']['drop'] if row['vo_from'] != '00:04.000']
    line, = told(film, back)
    assert '00:04–00:05' in line and '重录' in line and 'Ctrl+Z' in line and '用户' in line
    assert film.graph() == before
    line, = told(film, cuts('4'))                                           # both gone from the sheet, a new one cut
    assert '00:04–00:05（重录）、00:08–00:09（停顿）' in line
    film.stack.undo()                                                       # the person reads it in the window
    line, = told(film, cuts('4'), who='你')
    assert 'Ctrl+Z' in line and '用户' not in line


def test_a_shortened_cut_names_only_what_stays_away(film):
    film.apply(cuts((8, 12)))
    line, = told(film, cuts((9.5, 12)))
    assert '00:08–00:09.5' in line
    assert told(film, cuts((7.95, 12.04))) == []                            # rounded by the AI


def test_a_cut_read_from_the_timelines_own_edge_keeps_its_time(film):
    """The second cut begins where the first one was made: the recording goes on there, not where it stopped."""
    film.apply(cuts('3'))
    film.apply(cuts('3', '4'))
    saved = json.loads(cc.sidecar_path(film.path).read_text(encoding='utf-8'))
    assert [row[:2] for row in saved['compiled']['drops']] == [[4000, 5000], [5000, 7000]]


def test_the_recording_laid_over_itself_is_said(film, media):  # noqa: F811
    """The uncut recording full-screen over the cut one: what was dropped is seen again."""
    whole = cuts((3, 5), media={'rec': str(media/'pv.mp4')},
                 shots=[{'id': 's01', 'picture': [{'media': 'rec', 'in': 0, 'audio': 'off'}]}])
    line, = told(film, whole)
    assert 's01' in line and '主录像' in line and 'picture' in line
    film.stack.undo()
    from_the_start = copy.deepcopy(whole)                                   # not one frame is at the same time
    from_the_start['narration'] = cuts((0, 4))['narration']
    assert len(told(film, from_the_start)) == 1
    film.stack.undo()
    replay = copy.deepcopy(whole)
    replay['shots'] = [{'id': 's01', 'reason': '不加'}, {'id': 's02', 'at': {'time': 10}, 'picture': [
        {'media': 'rec', 'in': 1, 'audio': 'off'}]}, {'id': 's03', 'at': {'time': 13}}]
    assert told(film, replay) == []
    film.stack.undo()
    slow = copy.deepcopy(replay)                                            # the moment itself, slower: that is an effect
    slow['shots'][1]['picture'][0].update({'in': 12, 'speed': .5})
    assert told(film, slow) == []


# ---------------------------------------------------------------- what the AI is told

def test_answers_to_the_ai_say_user_and_the_window_says_you(desk, media):  # noqa: F811
    sheet = film_sheet(media)
    desk.apply(sheet)
    desk.hand(TITLE, lambda clip: setattr(clip.transform, 'rotation', 5.))
    desk.hand(PICTURE, lambda clip: setattr(clip.transform, 'opacity', .5))
    shot(sheet, 's01')['layers'] = []
    shot(sheet, 's01')['picture'][0]['opacity'] = .8
    said = desk.apply(sheet, who='用户')
    assert len(said.kept) == 2 and all('用户后来改过' in line and '你' not in line for line in said.kept)
    assert '用户改过、没有动的' in said.summary() and '你' not in said.summary()
    desk.stack.undo()
    said = desk.apply(sheet)
    assert all('你后来改过' in line for line in said.kept) and '你改过、没有动的' in said.summary()
    desk.delete(PICTURE)
    said = desk.apply(sheet, asked=['s01'], who='用户')
    assert '用户删掉过' in ''.join(said.review) and '你' not in ''.join(said.review)
    assert set(cc.hand_changes(desk.project, desk.table()).values()) <= {'用户后来改过大小'}


def test_unknown_fields_are_named(desk, media):  # noqa: F811
    wrong = film_sheet(media)
    shot(wrong, 's03')['picture'][0]['zoom'] = 1.3
    shot(wrong, 's02')['transition'] = 'whip'
    lines = cs.unknown_fields(wrong)
    assert len(lines) == 2
    assert any('s03' in line and 'zoom' in line and 'camera_move' in line for line in lines)
    assert any('s02' in line and 'transition' in line and 'add_transition' in line for line in lines)
    for warnings in (cc.preview(desk.project, wrong).report.warnings, desk.apply(wrong).warnings):
        assert set(lines) <= set(warnings)
    assert cs.unknown_fields(film_sheet(media)) == []


def test_a_cut_that_takes_the_beginning_of_a_clip_leaves_it_the_ais(desk, media):  # noqa: F811
    sheet = film_sheet(media)
    desk.apply(sheet)
    names = ('s02/picture/p1', 's02/layer/l1')
    ids = [desk.clip(name).id for name in names]
    desk.hand(names[0], lambda clip: clip.effects.update(fxStack=[GLOW]))
    desk.hand(names[1], lambda clip: setattr(clip.transform, 'opacity', .5))
    sheet['narration'] = {'drop': [{'cues': [3], 'why': '重录'}]}             # the shot begins with this caption
    shot(sheet, 's02')['at'] = 'cue:4'
    desk.apply(sheet)
    assert [desk.clip(name).id for name in names] == ids and cc.user_clips(desk.project, desk.table()) == []
    picture, image = (desk.clip(name) for name in names)
    assert (picture.timeline_in_ms, picture.timeline_out_ms, picture.source_in_ms) == (4000, 6000, 5000)
    assert picture.effects['fxStack'] == [GLOW]
    assert image.transform.opacity == .5 and el.by_hand(desk.project, desk.table(), names[1]) == {'t.opacity'}
    assert el.by_hand(desk.project, desk.table(), names[0]) == {'fx.b1'}


def test_the_persons_clips_are_listed_and_never_written_into_the_sheet(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.stack.push(clip_edit_command(desk.project, cc.track_named(desk.project, '字卡').id, 'move',
                                      clip_id=desk.clip(TITLE).id, start=1000))
    own = desk.add('kv.png', '图片', 7600, 500)
    sound = desk.add_sound('pv.mp4', 500, 400)
    sheet = cc.saved_sheet(desk.project, desk.path)
    back = cc.read_back(desk.project, sheet)
    assert back['shots'][2]['picture'] == film_sheet(media)['shots'][2]['picture'] and 'layers' not in back['shots'][2]
    assert back['shots'][0]['layers'][0]['at'] == 1. and back['shots'][0]['layers'][0]['id'] == 'l1'
    listed = {row['id']: row for row in cc.user_clips(desk.project, desk.table())}
    assert set(listed) == {own, sound}
    assert listed[own] == {'id': own, 'track': '图片', 'kind': 'image', 'start_s': 7.6, 'end_s': 8.1, 'name': 'kv.png',
                           'near': 's03'}
    assert listed[sound]['kind'] == 'sound' and listed[sound]['near'] == 's01'
    told = cut_ai.build_messages(transcript='', footage='', media={}, brief='', current=back,
                                 added=list(listed.values()))[-1]['content']
    assert 'kv.png' in told and '用户自己加的' in told
    # The AI sends the read-back sheet again: nothing to do and nothing to report.
    before = desk.graph()
    assert desk.apply(back).kept == [] and desk.graph() == before


def test_a_moved_picture_does_not_move_its_shot(desk, media):  # noqa: F811
    desk.apply(film_sheet(media))
    desk.delete('s02/picture/p1')
    desk.stack.push(clip_edit_command(desk.project, cc.track_named(desk.project, '画面').id, 'move',
                                      clip_id=desk.clip('s03/picture/p1').id, start=6500))
    back = cc.read_back(desk.project, cc.saved_sheet(desk.project, desk.path))
    assert back['shots'][2]['at'] == 'cue:5'
    assert back['shots'][1].get('picture', []) == []                       # deleted by the person: not in the sheet
    before = desk.graph()
    desk.apply(back)
    assert desk.graph() == before


def test_the_mcp_answer_has_the_hand_changes_and_the_persons_clips(tmp_path, monkeypatch):
    from .studio_layers import studio
    from .test_ai_cut_studio import CUES, sheet_for
    from PySide6.QtCore import QObject
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import BridgeError, McpBridge
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path/'settings')
    with studio(tmp_path, monkeypatch, cues=CUES) as page:
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()

        def call(method, **params):
            return bridge._production_call(method, dict(project_id=page.project.project_id, revision=bridge.revision,
                                                        **params))
        call('apply_cut_sheet', sheet=sheet_for(page), action='apply')
        desk = Desk(page.project, page.project_path)
        desk.stack = page.undo_stack
        desk.hand('s2/layer/l1', lambda clip: setattr(clip.transform, 'scale_x', .5))
        own = desk.add(Path(page.project.media.path).name, '我的', 0, 200)
        context = call('get_cut_context')
        assert context['hand_changes'] == {'s2/layer/l1': '用户后来改过大小'}
        assert [row['id'] for row in context['user_clips']] == [own]
        changed = context['sheet']
        changed['shots'][1]['layers'] = []
        done = call('apply_cut_sheet', sheet=changed, action='apply')
        assert any('s2/layer/l1' in line for line in done['kept']) and done['removed'] == done['review'] == []
        assert '用户后来改过大小' in done['kept'][0] and '你' not in done['summary']
        with pytest.raises(BridgeError, match='s1/picture/p1'):
            call('apply_cut_sheet', sheet=changed, action='apply', asked=['nothing'])
        done = call('apply_cut_sheet', sheet=changed, action='apply', asked=['s2/layer/l1'])
        assert any('s2/layer/l1' in line for line in done['removed']) and done['kept'] == []
        bridge._production.stop('test')


# ---------------------------------------------------------------- speed

def test_a_hundred_shots_again_take_well_under_a_second(app, media, tmp_path):  # noqa: F811
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    project = SubtitleProject(StudioMedia(str(media/'vo.wav'), duration_ms=12_000),
                              cues=[StudioCue(str(n), n*110, n*110 + 100, f'第 {n} 句') for n in range(100)])
    project.validate()
    path = save_project(project, tmp_path/'long.2byteproj')
    project = load_project(path)
    bind_studio_reader(project)
    desk = Desk(project, path)
    sheet = dict(film_sheet(media), shots=[
        {'id': f's{n:03d}', 'at': f'cue:{n}', 'picture': [{'id': 'p1', 'media': 'pv', 'in': n/10, 'audio': 'off'}],
         'layers': [{'id': 'l1', 'kind': 'title', 'text': f'第 {n} 镜', 'at': 0, 'dur': 'shot'}]} for n in range(100)])
    desk.apply(sheet)
    assert desk.count() == 201
    before = desk.graph()
    began = time.perf_counter()
    desk.apply(sheet)
    took = time.perf_counter() - began
    assert desk.graph() == before
    assert took < 3., f'{took:.2f} s'                                      # 0.3 s here; the bound is for a busy machine
