"""Large immutable journal nodes and recovery publication fault boundaries."""
import errno
import json
from dataclasses import replace

import pytest

from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.edit_journal import KEY, JournalFreezer, JournalRecords, JsonDelta
from twobyteasr.projects.studio_revisions import FrozenMap, StudioRevisionStore


def test_compaction_cannot_change_the_selected_journal_representation():
    import marshal
    from twobyteasr.projects.frozen_json_text import FrozenTextCache, frozen_part
    raw = b'[ [ ["cues",0,"text"],["old"],["new"] ] ]'
    records = JournalRecords(JsonDelta(raw))
    graph = JournalFreezer().freeze({'head': 'a', 'nodes': {
        'a': {'parent': 'root', 'delta': records}}})
    node = dict(dict(graph.items)['nodes'].items)['a']
    cache = FrozenTextCache(preserve_journal=True)
    cache.pin_journal([node])
    records.settle(marshal.dumps(json.loads(raw), 2))

    def encode():
        return b''.join(p if isinstance(p, bytes) else p.encode()
                        for p in frozen_part(graph, cache, binary=True))

    first = encode()
    assert raw in first and cache.journal_bytes == len(raw)
    cache.finish()
    cache.pin_journal([node])
    second = encode()
    assert raw not in second and json.loads(second) == json.loads(first)
    assert json.loads(node.source.compact_text()) == json.loads(second)['nodes']['a']


def revision(tmp_path):
    project = sp.SubtitleProject(media=sp.StudioMedia(path=str(tmp_path / 'm.mp4'), duration_ms=1000),
                                 cues=[sp.StudioCue('a', 0, 500, 'A')])
    project.validate()
    snap = StudioRevisionStore(project).refresh_persistence(1)
    node = {'label': '初版', 'delta': JournalRecords(JsonDelta(
        b'[[["cues",0,"text"],["' + b'x' * (9 * 1024**2) + b'"],["A"]]]'))}
    graph = {'head': 'a', 'nodes': {'a': node}}
    freezer = JournalFreezer()

    def capture(generation):
        state = FrozenMap(((KEY, freezer.freeze(graph)),))
        return replace(snap, generation=generation, studio_state=state)
    first = capture(1)
    graph['head'] = 'b'
    graph['nodes']['b'] = {'parent': 'a', 'label': '下一次', 'delta': []}
    return first, capture(2)


def test_journal_overlay_recovers_without_cache_and_rejects_partial(tmp_path):
    old, new = revision(tmp_path)
    path = tmp_path / 'work.2byteproj'
    target, _ = sp.save_autosave_revision(old, path, session_id='large')
    _, phases = sp.save_autosave_revision(new, path, session_id='large')
    assert phases['overlay_chars'] < 10000
    sp.release_autosave_session('large')
    restored = sp.load_project(target).studio_state[KEY]
    assert restored['head'] == 'b' and set(restored['nodes']) == {'a', 'b'}
    assert len(restored['nodes']['a']['delta'][0][1][0]) == 9 * 1024**2
    overlay = sp._autosave_overlay_path(target)
    obj = json.loads(overlay.read_bytes())
    assert obj['version'] == 2 and obj['journal_keep'] == ['a']
    intact = overlay.read_bytes()
    for broken in (intact.replace(b'["a"]', b'[]'),
                   intact.replace(b'"generation":2', b'"generation":0'),
                   intact.replace(b'"head":"b"', b'"head":"z"')):
        assert broken != intact
        overlay.write_bytes(broken)
        assert sp.load_project(target).studio_state[KEY]['head'] == 'a'
    obj['journal_keep'] = ['not-there']
    overlay.write_text(json.dumps(obj), encoding='utf8')
    assert sp.load_project(target).studio_state[KEY]['head'] == 'a'
    overlay.write_bytes(b'{"broken":')
    assert sp.load_project(target).studio_state[KEY]['head'] == 'a'


@pytest.mark.parametrize('failure', ['fsync', 'publish'])
def test_compact_atomic_failure_leaves_old_project(tmp_path, monkeypatch, failure):
    old, new = revision(tmp_path)
    path = tmp_path / 'work.2byteproj'
    _, phases = sp.save_project_revision(old, path, compact=True)
    assert phases['journal_bytes_reused'] > 9 * 1024**2
    before = path.read_bytes()

    def fail(*args):
        raise OSError(errno.ENOSPC, 'injected disk full')
    with monkeypatch.context() as patch:
        if failure == 'fsync':
            patch.setattr(sp.os, 'fsync', fail)
        else:
            patch.setattr(sp, '_publish_json', fail)
        with pytest.raises(OSError, match='disk full'):
            sp.save_project_revision(new, path, compact=True)
    assert path.read_bytes() == before
    assert sp.load_project(path).studio_state[KEY]['head'] == 'a'
    assert not list(tmp_path.glob('.2byte-*.tmp'))
