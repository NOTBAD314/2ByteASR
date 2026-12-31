"""The puppet of the selected clip as the canvas tools, the card and the timeline share it
(``studio/puppet_session.py``): reading, one undo step per change, refusals in words, previews, ``changed``."""
from __future__ import annotations

import copy
import gc
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.puppet import physics, picture, rig, skeleton, store
from twobyteasr.puppet.clip_binding import KEY, binding
from twobyteasr.puppet.document import new_document
from twobyteasr.studio import puppet_session

from .studio_layers import planted, select
from .test_puppet_project import _clip_now, _png, data_root, page  # noqa: F401
from .test_w2e_object_mask_and_tracking import await_gui

ROOT = Path(__file__).resolve().parents[1]
OTHER = {'kept': {'wind': 1}}                   # a field of the record nothing here knows


def bound_clip(page):  # noqa: F811
    """The upper clip with a puppet that has a head and hair and a key; (track, clip), selected."""
    from twobyteasr.studio.puppet_commands import set_puppet_command
    document = new_document(puppet_id='pup-1', name='兔白', width=1000, height=1000,
                            texture_sha=store.put_texture(_png('session')))
    document, _head = rig.add_pin(document, 'bend', (500, 300), name='头')
    document, _hair = rig.add_chain(document, [(700, 200), (700, 700)], name='头发')
    record = {'id': 'pup-1', 'doc': store.put_document(document), 'fps': 25.,
              'keys': {'pin:q0.rotation': [[0, 0, 'linear'], [400, 20, 'ease-in']]}, **OTHER}
    track = page.project.video_tracks[1]
    page.undo_stack.push(set_puppet_command(page.project, track.id, track.clips[0].id, record, '做成木偶'))
    page.undo_stack.clear()
    track = page.project.video_tracks[1]
    select(page, track, track.clips[0])
    return track, track.clips[0]


@pytest.fixture(autouse=True)
def closed_pages_go_at_once():
    """Otherwise they pile up, and the first later wait deletes them all in one go, for longer than it waits."""
    yield
    gc.collect()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def session(page, monkeypatch):  # noqa: F811
    """The page's session on that clip; ``said`` collects what the user was told, ``told`` the ``changed`` signals."""
    bound_clip(page)
    found = puppet_session.of(page)
    found.said, found.told = [], []
    monkeypatch.setattr(page, '_show_studio_hint', found.said.append)
    found.changed.connect(lambda: found.told.append(1))
    settle()
    found.told.clear()
    return found


def settle():
    for _turn in range(5):
        QApplication.processEvents()


def effects_now(page):  # noqa: F811
    return page.project.video_tracks[1].clips[0].effects


def turned(session, degrees):
    return lambda document, record: (document, rig.dragged(document, record, 'pin:q0', session.source_ms(),
                                                           rotation=degrees))


def star_field():
    alpha = np.zeros((1000, 1000), np.uint8)
    alpha[::10, ::10] = 255
    return alpha


def test_importing_it_imports_nothing_of_the_puppets():
    code = ('import sys, twobyteasr.studio.puppet_session; '
            'print([name for name in sys.modules if name.startswith("twobyteasr.puppet")])')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], cwd=ROOT, capture_output=True, text=True,
                          encoding='utf-8', timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert done.stdout.strip() == '[]', done.stdout + done.stderr


def test_what_it_reads(page):  # noqa: F811
    session = puppet_session.of(page)
    assert puppet_session.of(page) is session
    assert (session.clip(), session.document(), session.record(), session.parts(), session.source_ms()) == (
        None, None, None, [], 0)
    select(page, page.project.video_tracks[1], page.project.video_tracks[1].clips[0])       # no puppet yet
    assert session.clip() is None and not session.follow.isActive() and not session.editable()
    _track, clip = bound_clip(page)
    assert session.clip() is clip and session.editable()
    assert session.record() == clip.effects[KEY] and session.record() is session.record()
    assert session.document()['pins'][0]['name'] == '头' and session.document() is session.document()
    assert [part.id for part in session.parts()] == ['pin:q0', 'chain:c1']
    assert session.parts()[0].key_times == (0, 400)
    for at, ms in ((.4, 400), (.415, 400), (.425, 440), (0., 0), (99., 999)):               # 25 fps; the clip is 1 s long
        page.timeline.playhead_ms = int(at * 1000)
        assert session.source_ms() == ms
    select(page, page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    assert session.clip() is None and session.parts() == []


def test_a_change_is_one_undo_step_and_comes_back_field_by_field(page, session):  # noqa: F811
    page.timeline.playhead_ms = 200
    before, docs = copy.deepcopy(effects_now(page)), session.document()
    clip_id, added = session.clip().id, []

    def add(document, record):
        document, part = rig.add_pin(document, 'position', (300, 250), name='耳朵')
        added.append(part)
        return document, rig.dragged(document, record, part, session.source_ms(), to=(310, 240))
    assert session.edit('加位置钉', add) is True
    stack = page.undo_stack
    assert (stack.count(), stack.undoText()) == (1, '加位置钉')
    after = copy.deepcopy(effects_now(page))
    assert session.record() == after[KEY] and after[KEY]['kept'] == OTHER['kept'] and after[KEY]['fps'] == 25.
    assert after[KEY]['doc'] != before[KEY]['doc'] and store.get_document(after[KEY]['doc']) == session.document()
    assert [part.id for part in session.parts()] == ['pin:q0', 'chain:c1', added[0]]
    assert int(page.timeline.playhead_ms) == 200 and session.clip().id == clip_id
    session.select(added[0])
    stack.undo()
    settle()
    assert effects_now(page) == before and session.document() == docs
    assert session.selected is None                         # the part is gone
    stack.redo()
    settle()
    assert effects_now(page) == after and len(session.parts()) == 3
    assert session.edit('转「头」', turned(session, 33)) and stack.count() == 2
    assert effects_now(page)[KEY]['doc'] == after[KEY]['doc']               # the document was not changed
    stack.undo()
    stack.undo()
    assert effects_now(page) == before and int(page.timeline.playhead_ms) == 200
    assert session.said == []


@pytest.mark.parametrize('fps, earlier, playhead', [(30., 500, 516), (24., 500, 519), (30., 700, 910), (30., 33, 67),
                                                    (29.97, 400, 450), (30., 500, 484)])
def test_a_dragged_pin_is_on_the_picture_where_it_was_let_go(page, session, fps, earlier, playhead):  # noqa: F811
    """The handle is looked at where the engine takes the frame's pose from, with another key close before it."""
    assert session.edit('先有一个', lambda document, record: (document, dict(record, fps=fps, keys={
        'pin:q0.x': [[0, 100, 'linear'], [earlier, 500, 'linear']]})))
    page.timeline.playhead_ms = playhead
    assert session.edit('拖', lambda document, record: (document, rig.dragged(
        document, record, 'pin:q0', session.source_ms(), to=(800, 310))))
    drawn = physics.frame_ms(picture.frame_index(playhead, fps), fps)
    assert rig.handles(session.document(), session.record(), drawn)['q0'][:2] == pytest.approx((800, 310))


def test_two_drags_in_one_frame_leave_one_key(page, session):  # noqa: F811
    assert session.edit('先', lambda document, record: (document, dict(record, fps=30., keys={})))
    for playhead, x in ((505, 600), (512, 800)):                # both show frame 15
        page.timeline.playhead_ms = playhead
        assert session.edit('拖', lambda document, record: (document, rig.dragged(
            document, record, 'pin:q0', session.source_ms(), to=(x, 310))))
    assert session.record()['keys']['pin:q0.x'] == [[500, 800, 'linear']]


def test_the_time_stays_inside_the_clip(page, session, monkeypatch):  # noqa: F811
    """The frame nearest the clip's first and last moment may lie outside it; a key must not."""
    clip = session.clip()
    monkeypatch.setattr(clip, 'source_in_ms', 490)              # 25 fps: the frame at 480 is the nearest
    monkeypatch.setattr(clip, 'source_out_ms', 995)             # and here the one at 1000
    page.timeline.playhead_ms = int(clip.timeline_in_ms)
    assert session.source_ms() == 490
    page.timeline.playhead_ms = int(clip.timeline_out_ms) - 1
    assert session.source_ms() == 994
    planted(page)


def test_nothing_changed_is_no_step(page, session):  # noqa: F811
    assert session.edit('没动', lambda document, record: (copy.deepcopy(document), dict(record))) is False
    assert session.edit('同名', lambda document, record: (rig.renamed(document, 'pin:q0', '头'), record)) is False
    assert page.undo_stack.count() == 0 and session.said == [] and session.told == []


def test_changed_fires_for_every_way_the_state_moves(page, session):  # noqa: F811
    def count():
        settle()
        found, session.told[:] = len(session.told), []
        return found
    assert session.edit('转', turned(session, 12)) and count() == 1
    page.undo_stack.undo()
    assert count() == 1
    page.undo_stack.redo()
    assert count() == 1
    session.select('pin:q0')
    assert session.selected == 'pin:q0' and count() == 1
    session.select('pin:q0')
    session.select('pin:nobody')                            # no such part: none is chosen
    assert session.selected is None and count() == 1
    assert session.follow.isActive()
    page.timeline.playhead_ms = 320                         # the timeline tells nobody
    await_gui(lambda: session.told, seconds=3)
    assert count() == 1
    session.refresh()
    assert count() == 0
    session.select('chain:c1')
    count()
    page.timeline.video_clip_selected.emit('V1', page.project.video_tracks[0].clips[0].id)
    assert count() == 1 and session.selected is None and session.clip() is None
    assert not session.follow.isActive()
    track = page.project.video_tracks[1]
    page.timeline.video_clip_selected.emit(track.id, track.clips[0].id)
    assert count() == 1 and session.clip() is not None and session.selected is None and session.follow.isActive()


def two_clips(page, session):  # noqa: F811
    """A second clip after the first with the same puppet, as a cut leaves them; the first is chosen."""
    from twobyteasr.studio.puppet_commands import set_puppet_command
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    record = session.record()
    page.undo_stack.push(media_graph_command(page.project, '第二段', lambda working: add_video_clip(
        working, 'V2', working.media_pool[0].asset_id, timeline_in_ms=5000, audio_enabled=False)))
    first, second = page.project.video_tracks[1].clips
    page.undo_stack.push(set_puppet_command(page.project, 'V2', second.id, record, '做成木偶'))
    page.timeline.video_clip_selected.emit('V2', first.id)
    return page.project.video_tracks[1].clips


def test_another_clip_of_the_same_puppet_is_another_choice(page, session):  # noqa: F811
    """The two halves of a cut clip have the same parts; what was chosen on one is not chosen on the other."""
    first, second = two_clips(page, session)
    session.select('pin:q0')
    page.timeline.video_clip_selected.emit('V2', second.id)
    assert session.clip().id == second.id and session.selected is None and len(session.parts()) == 2
    page._video_clip_selected('V2', first.id)               # a choice no signal tells of
    session.select('chain:c1')
    assert session.selected == 'chain:c1' and session.clip().id == first.id


def test_a_refusal_is_said_in_words_and_changes_nothing(page, session):  # noqa: F811
    before, library = copy.deepcopy(effects_now(page)), sorted(store.library_root().iterdir())
    cases = {
        'outside': lambda document, record: (rig.add_pin(document, 'bend', (3000, 3000), name='')[0], record),
        'too_close': lambda document, record: (rig.add_pin(document, 'bend', (510, 300), name='')[0], record),
        'too_short': lambda document, record: (rig.add_chain(document, [(5, 5), (6, 6)], name='')[0], record),
        'too_many': lambda document, record: (skeleton.add_bone(dict(document, bones=[None]*skeleton.MOST), (5, 5), (60, 60), name='')[0], record),
        'cycle': lambda document, record: (rig.following(document, 'pin:q0', 'pin:q0'), record),
        'baked': lambda document, record: (document, rig.dragged(document, dict(record, baked=['c1']), 'chain:c1', 0,
                                                                 to=(1, 1))),
        'unfollowable': lambda document, record: (rig.following(document, 'pin:q0', 'chain:c1'), record),
        'missing': lambda document, record: (rig.renamed(document, 'pin:nobody', 'x'), record),
        'scattered': lambda document, record: (rig.add_pin(dict(document, meshes=[], pins=[], chains=[]), 'bend', (500, 500),
                                                           name='', alpha=star_field())[0], record)}
    assert set(puppet_session.REFUSALS) == set(cases)
    for code, change in cases.items():
        assert session.edit('不成', change) is False
        assert session.said.pop() == puppet_session.REFUSALS[code]
    assert effects_now(page) == before and page.undo_stack.count() == 0 and session.said == []
    assert sorted(store.library_root().iterdir()) == library
    with pytest.raises(ZeroDivisionError):                  # a fault of the caller is not swallowed
        session.edit('错', lambda document, record: 1 / 0)


def test_a_document_that_cannot_be_kept_is_said(page, session, monkeypatch):  # noqa: F811
    def full(_document):
        raise OSError(28, '磁盘满了')
    monkeypatch.setattr(store, 'put_document', full)
    assert session.edit('改名', lambda document, record: (rig.renamed(document, 'pin:q0', '脸'), record)) is False
    assert '磁盘满了' in session.said.pop() and page.undo_stack.count() == 0


def test_a_locked_track_is_read_and_not_changed(page, session):  # noqa: F811
    page.project.video_tracks[1].locked = True
    assert len(session.parts()) == 2 and session.record() and not session.editable()
    assert session.edit('转', turned(session, 5)) is False and len(session.said) == 1
    session.preview(dict(session.record(), keys={}))
    assert not page._video_effects_preview_overrides and page.undo_stack.count() == 0
    planted(page)


def test_a_puppet_that_came_to_the_main_track_is_not_changed(page, session):  # noqa: F811
    project = page.project
    project.video_tracks[1].clips, project.video_tracks[0].clips = project.video_tracks[0].clips, project.video_tracks[1].clips
    select(page, project.video_tracks[0], project.video_tracks[0].clips[0])
    assert session.clip() is not None and session.edit('转', turned(session, 5)) is False
    assert session.said == [puppet_session.ON_MAIN] and page.undo_stack.count() == 0
    planted(page)


def test_a_puppet_whose_file_is_gone(page, session, monkeypatch):  # noqa: F811
    session._documents.clear()
    for path in store.library_root().glob(f'*{store.DOC_SUFFIX}'):
        path.unlink()
    assert session.document() is None and session.parts() == [] and session.clip() is not None
    assert session.edit('转', turned(session, 5)) is False and store.PROJECT_FOLDER in session.said.pop()
    assert page.undo_stack.count() == 0


def test_a_preview_is_shown_and_not_written(page, session, monkeypatch):  # noqa: F811
    drawn = []
    sync = page._sync_video_compositor
    monkeypatch.setattr(page, '_sync_video_compositor', lambda *args, **kwargs: drawn.append(1) or sync(*args, **kwargs))
    before, clip_id = copy.deepcopy(effects_now(page)), session.clip().id
    overrides = page._video_effects_preview_overrides
    record = turned(session, 45)(session.document(), session.record())[1]
    session.preview(record)
    assert overrides[clip_id][KEY] == record and len(drawn) == 1
    assert overrides[clip_id] == {KEY: record}              # the clip's other effects stay the project's to say
    assert session.shown() == record and session.record() == before[KEY] and effects_now(page) == before
    session.drop_preview()
    assert clip_id not in overrides and len(drawn) == 2 and session.shown() == before[KEY]
    session.drop_preview()
    assert len(drawn) == 2                                  # nothing to take back
    session.preview(record)
    assert session.edit('转', lambda document, _record: (document, record))
    assert not overrides and session.record() == record and session.shown() == record
    session.preview(dict(record, keys={}))
    page.undo_stack.undo()                                  # in the middle of a drag
    settle()
    assert not overrides and session.shown() == before[KEY]
    session.preview(record)
    page.timeline.video_clip_selected.emit('V1', page.project.video_tracks[0].clips[0].id)
    settle()
    assert not overrides and session.shown() is None
    session.preview(record)                                 # no puppet chosen: nowhere to show it
    assert not overrides


def test_a_preview_is_not_left_on_a_clip_no_longer_chosen(page, session):  # noqa: F811
    """The choice moved without a signal, and a change is made before the session has looked again."""
    first, second = two_clips(page, session)
    session.preview(turned(session, 45)(session.document(), session.record())[1])
    assert set(page._video_effects_preview_overrides) == {first.id}
    page.timeline.selected_video_clip_id = second.id
    assert session.edit('转', turned(session, 5)) is True
    assert session.clip().id == second.id and page._video_effects_preview_overrides == {}


def test_a_refused_change_ends_the_preview(page, session):  # noqa: F811
    session.preview(dict(session.record(), keys={}))
    assert session.edit('不成', lambda document, record: (rig.renamed(document, 'pin:nobody', ''), record)) is False
    assert not page._video_effects_preview_overrides and session.shown() == effects_now(page)[KEY]


def test_every_sentence_is_translated():
    sentences = [*puppet_session.REFUSALS.values(), puppet_session.LOCKED, puppet_session.ON_MAIN,
                 puppet_session.LOST, puppet_session.UNSAVED]
    for language in ('en', 'ja'):
        table = json.loads((ROOT / 'twobyteasr' / 'locales' / f'{language}.json').read_text(encoding='utf-8'))
        assert [words for words in sentences if not table.get(words)] == []


def test_the_record_stays_a_binding(page, session):  # noqa: F811
    for degrees in (3, 4):
        assert session.edit('转', turned(session, degrees))
    assert binding(effects_now(page)) == session.record()
    assert _clip_now(page, session.clip().id) is session.clip()
