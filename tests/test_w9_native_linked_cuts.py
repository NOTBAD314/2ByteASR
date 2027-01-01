"""Use a matched Rust document and the legacy command as independent witnesses."""

from __future__ import annotations

import os
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QWidget

from scripts.verify_document_matched import fixture
from twobyteasr.projects.document_read import read_cues, read_value
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio import native_intent
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.native_timeline_edit import intact_pairs
from twobyteasr.studio.timeline_selection import TimelineSelectionMixin
from twobyteasr.subtitle_rules.subtitle_translation import source_sha
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection


def paired(movie, n=500):
    data = fixture(movie, n, 50)
    pictures, sounds = [], []
    for i in (3, 7, 19, 48):
        times = dict(
            timeline_in_ms=i * 4000, timeline_out_ms=(i + 1) * 4000, source_in_ms=2000, source_out_ms=6000
        )
        pictures.append(dict(id=f'v2-{i}', asset_id='src', **times))
        sounds.append(
            dict(id=f'a2-{i}', linked_video_clip_id=f'v2-{i}', link_group_id='av2', asset_id='src', **times)
        )
    data['video_tracks'].append(dict(id='V2', name='B', clips=pictures))
    data['audio_tracks'].append(dict(id='A2', name='B', linked_video_track_id='V2', clips=sounds))
    data['av_track_groups'].append(dict(id='av2', video_track_id='V2', audio_track_id='A2', linked=True))
    data['edit_sequence']['markers'] = [dict(id='m', time_ms=32150, label='Scene')]
    data['studio_state'].update(
        chapter_bar={'chapters': [dict(title='Camera', start_ms=35100, end_ms=45000)]},
        audio_keyframes={
            'A1': {'manual': [[2000, -9.0, 'linear'], [4700, 1.0, 'linear']]},
            'A2': {'manual': [[12100, -12.0, 'linear'], [14450, -5.0, 'hold']]},
        },
    )
    data['generation_metadata'] = dict(
        translations={c['id']: f'翻译 {c["id"]}' for c in data['cues']},
        translation_records={
            'records': {
                c['id']: dict(
                    text=f'翻译 {c["id"]}',
                    source_text=c['text'],
                    source_sha=source_sha(c['text']),
                    status='manual',
                    origin='manual',
                )
                for c in data['cues']
            }
        },
    )
    return data


@pytest.fixture
def desk(monkeypatch, tmp_path):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires scripts/unified_sandbox.py and the matching document worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TWOBYTEASR_NATIVE_TIMELINE', '1')
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    data = paired(tmp_path / 'synthetic.mp4')
    p = page.project = SubtitleProject.from_dict(data)
    own_loaded_project(p)
    bind_studio_reader(p)
    page.timeline = SimpleNamespace(
        project=p,
        native_active=True,
        playhead_ms=2000,
        clip_selection=ClipSelection,
        selected_segment_ids=set(),
        selected_audio_clip_ids=set(),
        selected_video_clip_id='',
        selected_segment_id='',
        locked_speakers=set(),
        refresh_media_graph=lambda: None,
        set_playhead=lambda pos: None,
    )
    page.timeline.drop_gone_clips = lambda project: TimelineSelectionMixin.drop_gone_clips(page.timeline, project)
    page._seek = lambda pos: None
    page.save_state = SimpleNamespace(setText=lambda text: None)
    page.undo_stack = HistoryStack(page)
    owner = bind(p)
    try:
        yield page, owner, data
    finally:
        release(p)
        page.close()
        app.processEvents()


def clocks(project):
    def clip(c):
        return (c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms)

    video, audio = project.video_tracks, project.audio_tracks
    for track, sound in zip(video, audio):
        assert len(track.clips) == len(sound.clips)
        for v, a in zip(track.clips, sound.clips):
            assert v.id == a.linked_video_clip_id and clip(v) == clip(a)
    seq = sequence_of(project)
    assert [clip(s) for s in seq.segments] == [clip(c) for c in video[0].clips]
    return dict(
        pictures=[[clip(c) for c in t.clips] for t in video],
        cues=[(c.id, c.start_ms, c.end_ms, c.text) for c in read_cues(project)],
        translations=dict(read_value(project, 'generation_metadata', 'translations')),
        marks=[m.to_dict() for m in seq.markers],
        chapters=read_value(project, 'studio_state', 'chapter_bar'),
        volume=read_value(project, 'studio_state', 'audio_keyframes'),
    )


@pytest.mark.parametrize(
    'action,at',
    [
        ('split', 2000),
        ('ripple_start', 2000),
        ('ripple_end', 2000),
        ('ripple_start', 21400),
        ('ripple_end', 25430),
    ],
)
def test_linked_secondary_pairs_match_ordinary_and_saved_document(desk, action, at, tmp_path, monkeypatch):
    page, doc, data = desk
    project = page.project
    page.timeline.playhead_ms = at
    original = doc.client.request('studio_snapshot')
    before = clocks(project)
    plain = SubtitleProject.from_dict(data)
    legacy = QUndoStack()
    legacy.push(playhead_edit_command(plain, action, at))
    expected = clocks(plain)
    assert native_intent.playhead(page, action, at), doc.log.read_text('utf8')[-700:]
    assert type(page.undo_stack.command(0)).__name__ == 'NativeCursor'
    assert doc.head != 'root' and not doc.broken
    head = doc.head
    after = doc.client.request('studio_snapshot')
    assert clocks(project) == expected
    assert [asdict(t) for t in project.video_tracks] == after['video_tracks']
    # The on-disk audio contract omits empty effects and stream_ordinal=-1.
    written = SubtitleProject.from_dict(after)
    assert [asdict(t) for t in project.audio_tracks] == [asdict(t) for t in written.audio_tracks]
    assert clocks(written) == expected

    # Check the history on an existing mixed document after disabling the
    # optional drawing surface. The writer remains the only history owner.
    page.timeline.native_active = False
    monkeypatch.delenv('TWOBYTEASR_NATIVE_TIMELINE')
    page.undo_stack.undo()
    assert doc.client.request('studio_snapshot') == original and doc.head == 'root'
    assert clocks(project) == before
    page.undo_stack.redo()
    assert doc.client.request('studio_snapshot') == after and doc.head == head
    assert clocks(project) == expected
    dest, _ = save_project_revision(
        doc.pin(vars(project)['_formal_owner'].pin(project)), tmp_path / 'saved.2byteproj', compact=True
    )
    clone = load_project(dest, apply_annotations=False)
    bind_studio_reader(clone)
    try:
        reopened = bind(clone)
        assert clocks(clone) == expected
        assert reopened.client.request('studio_snapshot')['video_tracks'] == after['video_tracks']
        prior = page.project
        page.project = page.timeline.project = clone
        checkout = reopened.checkout('root')
        native_intent.project_patch(reopened, page, checkout)
        assert clocks(clone) == before
        restored = reopened.client.request('studio_snapshot')
        assert restored['video_tracks'] == original['video_tracks']
        assert restored['audio_tracks'] == original['audio_tracks']
        assert restored['cues'] == original['cues']
        assert restored['generation_metadata'] == original['generation_metadata']
        native_intent.project_patch(reopened, page, reopened.checkout(head))
        assert clocks(clone) == expected
        page.project = page.timeline.project = prior
    finally:
        release(clone)


def test_ineligible_modes_never_commit(desk, monkeypatch):
    page, doc, _ = desk
    for override in ('0', 'yes', '', None):
        if override is None:
            monkeypatch.delenv('TWOBYTEASR_NATIVE_TIMELINE')
        else:
            monkeypatch.setenv('TWOBYTEASR_NATIVE_TIMELINE', override)
        assert not native_intent.playhead(page, 'ripple_start', 2000)
    monkeypatch.setenv('TWOBYTEASR_NATIVE_TIMELINE', '1')
    for action in ('split', 'ripple_start', 'ripple_end'):
        assert not native_intent.playhead(page, action, 13700)
    page.timeline.native_active = False
    assert not native_intent.playhead(page, 'ripple_end', 2000)
    assert not doc.broken and doc.head == 'root' and page.undo_stack.count() == 0


@pytest.mark.parametrize(
    'invalid', ['lock', 'drift', 'speed', 'links', 'unlinked', 'transition', 'origin', 'kind', 'stream']
)
def test_aligned_tail_proof_fails_closed(invalid):
    p = SubtitleProject.from_dict(paired('synthetic.mp4'))
    assert intact_pairs(p, 0, 2000)
    assert not intact_pairs(p, 12000, 12100)
    assert not intact_pairs(p, 14000, 14000)
    assert intact_pairs(p, 16000, 16400)
    if invalid == 'lock':
        p.audio_tracks[1].locked = True
    elif invalid == 'drift':
        p.audio_tracks[1].clips[-1].timeline_out_ms -= 1
    elif invalid == 'speed':
        p.video_tracks[0].clips[0].playback_rate = 1.5
    elif invalid == 'links':
        p.audio_tracks[0].clips[1].linked_video_clip_id = 'v3'
    elif invalid == 'unlinked':
        p.av_track_groups[1].linked = False
    elif invalid == 'transition':
        p.studio_state['clip_transitions'] = [{'id': 'cross'}]
    elif invalid == 'origin':
        sequence_of(p).segments[-1].source_in_ms += 100
    elif invalid == 'stream':
        p.media_pool[0].audio_metadata['streams'] = [{'ordinal': 0, 'index': 1}, {'ordinal': 1, 'index': 2}]
        assert not intact_pairs(p, 0, 2000)
        p.media_pool[0].audio_metadata['stream_lanes_for'] = ['V1', 'V2']
        assert intact_pairs(p, 0, 2000)
        p.audio_tracks[0].clips[0].stream_index = 9
    else:
        p.video_tracks[1].kind = 'nested'
    assert not intact_pairs(p, 0, 2000)


@pytest.mark.parametrize(
    'action,chosen,alone', [('ripple_end', 'v0', False), ('ripple_start', 'v2-3', True), ('split', 'v2-3', False)]
)
def test_surviving_selection_and_chapter_paint_failure_do_not_desync(desk, action, chosen, alone):
    page, doc, _ = desk
    t = page.timeline
    t.selected_video_track_id = 'V1' if chosen == 'v0' else 'V2'
    t.selected_video_clip_id = t.selected_segment_id = chosen
    t.selected_segment_ids = {chosen}
    t.selected_audio_clip_ids = set() if alone else {'a0' if chosen == 'v0' else 'a2-3'}
    t._alone_selection = (frozenset({chosen}), frozenset()) if alone else None
    t._unified_selection = True
    t.active_subtitle_layer = 'original'
    t.selected_ids = set()
    t.clip_selection = lambda: TimelineSelectionMixin.clip_selection(t)
    before = t.clip_selection()
    assert before.alone == alone
    calls = []

    def fault():
        calls.append(True)
        raise RuntimeError('chapter decoration only')

    page.chapter_bar = SimpleNamespace(project_changed=fault)
    old = doc.client.request('studio_snapshot')
    assert native_intent.playhead(page, action, 2000)
    assert t.clip_selection() == before and not hasattr(t, '_linked_cut_view')
    next_head = doc.head
    changed = doc.client.request('studio_snapshot')
    assert not doc.broken and next_head != 'root' and changed != old
    assert clocks(page.project) == clocks(SubtitleProject.from_dict(changed))
    if action != 'split':
        assert calls
    t.selected_segment_ids.clear()
    t.selected_audio_clip_ids.clear()
    page.undo_stack.undo()
    assert t.clip_selection() == before and doc.head == 'root' and doc.client.request('studio_snapshot') == old
    page.undo_stack.redo()
    assert doc.head == next_head and doc.client.request('studio_snapshot') == changed
    assert t.clip_selection() == before


def test_history_rejects_stale_secondary_component_before_any_clock_is_shifted(desk):
    page, doc, _ = desk
    assert native_intent.playhead(page, 'ripple_start', 2000)
    project = page.project
    head = doc.head
    video = project.video_tracks[1].clips[0]
    audio = project.audio_tracks[1].clips[0]
    expected = video.timeline_in_ms
    audio.source_in_ms += 1
    try:
        result = doc.checkout('root')
        with pytest.raises(ValueError, match='linked tracks changed'):
            native_intent.project_patch(doc, page, result)
        assert video.timeline_in_ms == expected and audio.timeline_in_ms == expected
        doc.checkout(head)
    finally:
        audio.source_in_ms -= 1
    assert doc.head == head and not doc.broken
    assert clocks(project) == clocks(SubtitleProject.from_dict(doc.client.request('studio_snapshot')))


def test_large_manual_epoch_patch_equals_full_freeze_and_leaves_previous_root_alone():
    from twobyteasr.projects.studio_revisions import freeze_json
    from twobyteasr.timeline.managed_view import epochs_after
    from twobyteasr.timeline.native_projection import _linked_epochs

    original = {f'字幕{i}': i % 6 for i in range(6000)}
    facts = SimpleNamespace(epochs=(original, freeze_json(original)))
    patch = {
        '字幕3478': (None, None),
        '字幕3': ('a', {'origin': 'machine'}),
        '字幕3500': ('b', {'origin': 'manual', 'manual_punctuation_epoch': 91}),
        '0001': ('z', {'origin': 'manual'}),
        '额外': ('q', {'origin': 'manual'}),
    }
    before, expected = facts.epochs, epochs_after(facts, patch)
    actual = _linked_epochs(facts, patch)
    assert actual == expected and before[1] == freeze_json(original)
    assert actual[1].items[150] is before[1].items[149]
    assert _linked_epochs(facts, {'outside': (None, None)}) is before
    assert '字幕3478' in original and '0001' not in original


@pytest.mark.parametrize('action', ['ripple_start', 'ripple_end', 'split'])
def test_protected_cut_still_requests_one_pre_edit_version(desk, action, monkeypatch):
    from twobyteasr.projects import version_service

    page, doc, _ = desk
    page._versions_enabled = True
    saved = []
    monkeypatch.setattr(version_service, 'snapshot', lambda p, title: saved.append((p is page, doc.head, title)))
    assert native_intent.playhead(page, action, 2000)
    assert len(saved) == 1 and saved[0][:2] == (True, 'root') and saved[0][2].endswith('前')
    assert doc.head != 'root'
    page.undo_stack.undo()
    assert doc.head == 'root'
