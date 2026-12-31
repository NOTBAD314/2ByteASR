"""The packed save ticket: same content as the full projection, checked without expanding it."""
from __future__ import annotations

from dataclasses import replace
import json
import random
import time
from uuid import uuid4

import orjson
import pytest

from tests.test_unified_background import studio, drain
from twobyteasr.projects import unified_projection as projection
from twobyteasr.projects import unified_storage as store
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.studio_revisions import DeferredJSON
from twobyteasr.studio import native_intent

rich = pytest.mark.parametrize('studio', [(300, 12)], indirect=True)


def whole(root):
    """A ticket as plain values, with its packed fields expanded."""
    return {name: value.thaw() if isinstance(value, DeferredJSON) else
            list(value) if isinstance(value, store.CueBlocks) else value for name, value in root.items()}


def packed_equals_full(core):
    packed, full = whole(core.freeze(storage=True).read()), core.freeze().read()
    counted = packed['persistence_sha256'].pop('graph')
    assert counted == {name: {t['id']: len(t['clips']) for t in full[name]} for name in counted}
    assert orjson.dumps(packed, option=orjson.OPT_SORT_KEYS) == orjson.dumps(full, option=orjson.OPT_SORT_KEYS)


@rich
def test_packed_ticket_equals_the_full_projection_through_edits_and_history(studio):
    page, project, core = studio
    chance = random.Random(7)
    packed_equals_full(core)
    for _ in range(25):
        clips = project.video_tracks[0].clips
        kind = chance.choice(('split', 'ripple', 'delete', 'undo', 'redo'))
        if kind == 'undo' and page.undo_stack.canUndo():
            page.undo_stack.undo()
        elif kind == 'redo' and page.undo_stack.canRedo():
            page.undo_stack.redo()
        elif len(clips) > 3 and kind in ('split', 'ripple', 'delete'):
            clip = chance.choice([c for c in clips if c.timeline_out_ms - c.timeline_in_ms > 400])
            middle = (clip.timeline_in_ms + clip.timeline_out_ms) // 2
            command = {'split': dict(op='split', id='video:' + clip.id, at=middle, new_id='clip-' + uuid4().hex),
                       'ripple': dict(op='ripple', start=clip.timeline_in_ms, end=middle),
                       'delete': dict(op='delete', ids=['video:' + clip.id])}[kind]
            assert native_intent.push(page, command, kind), page.errors
        packed_equals_full(core)


@rich
def test_saved_captions_are_compared_once_and_a_changed_one_again(studio, monkeypatch):
    page, project, core = studio
    page.save()
    drain(page)
    assert not page.errors
    checked = []
    real = projection._digest
    monkeypatch.setattr(projection, '_digest', lambda value: checked.append(value) or real(value))
    # A split does not touch a caption: no block is expanded or compared again.
    clip = project.video_tracks[0].clips[0]
    assert native_intent.push(page, dict(op='split', id='video:' + clip.id, at=clip.timeline_in_ms + 700,
                                         new_id='clip-' + uuid4().hex), 'split')
    page.save()
    drain(page)
    assert not page.errors
    assert not [v for v in checked if isinstance(v, list) and v and isinstance(v[0], dict) and 'text' in v[0]]
    # A ripple moves every later caption, so every block is new.
    assert native_intent.push(page, dict(op='ripple', start=0, end=500), 'Q')
    page.save()
    drain(page)
    assert not page.errors
    blocks = [v for v in checked if isinstance(v, list) and v and isinstance(v[0], dict) and 'text' in v[0]]
    assert [len(v) for v in blocks] == [128, 128, len(project.cues) - 256]
    saved = load_project(page.session.project_path)
    assert [c.start_ms for c in saved.cues] == [c.start_ms for c in project.cues]


@rich
def test_a_caption_that_differs_from_rust_is_refused_and_the_paint_counter_is_not(studio):
    page, project, core = studio
    root = core.freeze(storage=True).read()
    rows = tuple(project._formal_owner.snapshot.cues)
    check = projection.ProjectionVerifier(None, {'nodes': {}}).check_cues
    assert check(rows, root['cues'])
    last = len(rows) - 1
    for number, change in ((0, dict(text='other')), (150, dict(start_ms=1)), (last, dict(speaker_id='S09'))):
        wrong = (*rows[:number], replace(rows[number], **change), *rows[number + 1:])
        with pytest.raises(RuntimeError, match='字幕投影'):
            check(wrong, root['cues'])
    with pytest.raises(RuntimeError, match='字幕投影'):
        check(rows[:-1], root['cues'])
    counted = (replace(rows[0], appearance_generation=rows[0].appearance_generation + 1), *rows[1:])
    assert not check(counted, root['cues'])
    assert check(rows, root['cues'])


@rich
@pytest.mark.parametrize('place', ['captions', 'media'])
def test_a_damaged_ticket_never_reaches_the_project(studio, place):
    page, _, core = studio
    before = page.session.project_path.read_bytes()
    ticket = core.freeze(storage=True)
    until = time.monotonic() + 5
    while ticket._ready() is None and time.monotonic() < until:
        time.sleep(.005)
    file = ticket._path / 'revision.json'
    raw = bytearray(file.read_bytes())
    end = 16 + int.from_bytes(raw[8:16], 'little')
    raw[end - 9 if place == 'captions' else 40] ^= 1
    file.write_bytes(raw)
    page.save()
    drain(page)
    assert page.errors and not page.undo_stack.isClean()
    assert page.session.project_path.read_bytes() == before


@rich
def test_unchanged_tracks_are_not_expanded_again_but_a_forged_one_is_refused(studio, monkeypatch):
    from twobyteasr.projects import unified_background as background
    page, project, core = studio
    project.video_tracks, project.audio_tracks     # an outside reader takes the mutable rows
    page.save()
    drain(page)
    assert not page.errors and {'video_tracks', 'audio_tracks'} <= set(core.checked_tracks)
    root = core.freeze(storage=True).read()
    proof = {name: core.checked_tracks[name][0] for name in ('video_tracks', 'audio_tracks')}
    monkeypatch.setattr('twobyteasr.studio.history_drawer_ui._whole', lambda *a: pytest.fail('expanded again'))
    background._verify_tracks(proof, root, core.checked_tracks)
    monkeypatch.undo()
    forged = {'video_tracks': proof['video_tracks'].replace(b'"enabled":true', b'"enabled":1')}
    assert forged != {'video_tracks': proof['video_tracks']}
    with pytest.raises(background.UnpublishedMedia):
        background._verify_tracks(forged, root, core.checked_tracks)


def test_ticket_index_must_cover_its_blocks_exactly(studio):
    _, _, core = studio
    ticket = core.freeze(storage=True)
    ticket.read()
    good = core.freeze(storage=False).read()
    block = store.zlib.compress(b'[1]', 1)
    def ticket_bytes(cues, tail=b''):
        root = {k: v for k, v in good.items() if k not in ('cues', 'video_tracks', 'audio_tracks', 'edit_sequence')}
        media = [[n, len(block), 3, '0' * 64, False] for n in ('video_tracks', 'audio_tracks', 'edit_sequence')]
        data = block * 3 + block * len(cues) + tail
        return b'2BYTET02' + len(data).to_bytes(8, 'little') + data + json.dumps([{}, root, media, cues]).encode()
    row = [len(block), 3, '0' * 64, 128]
    store.read_ticket(ticket_bytes([row, [*row[:3], 5]]))
    for cues, tail in (([[*row[:3], 5], row], b''), ([[*row[:3], 0]], b''), ([[*row[:3], 129]], b''), ([row], b'x')):
        with pytest.raises(ValueError):
            store.read_ticket(ticket_bytes(cues, tail))
