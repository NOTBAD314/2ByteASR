"""Scoped Studio edits against the release worker. All fixtures are synthetic."""
import os
from copy import deepcopy

import pytest

from tests.test_studio_native_edges import _open, _project, _checkout, _native, _anchor, _edge

pytestmark = pytest.mark.skipif(
    not os.getenv("TWOBYTE_UNIFIED_HOME") or not os.getenv("TWOBYTE_DOCUMENT_EXE"),
    reason="requires scripts/unified_sandbox.py and an isolated Rust worker",
)


def test_atomic_fields_targets_and_selection(tmp_path):
    root = _project()
    root["studio_state"]["audio_track_gain_db"] = {"A1": 1}
    delta = [
        [["studio_state", "audio_track_gain_db", "A1"], [1], [2]],
        [["cues", 1, "text"], ["字幕1"], ["adopted"]],
        [["video_tracks", 0, "muted"], [], [True]],
    ]
    with _open(tmp_path, root) as doc:
        for bad in (delta + [[["cues", 2, "text"], ["stale"], ["b"]]], delta + [0]):
            with pytest.raises(RuntimeError):
                doc.request("studio_edit", parent="root", target="a", delta=bad)
        with pytest.raises(RuntimeError, match="stale Studio target"):
            doc.request("studio_edit", parent="root", target="a", delta=delta, targets=[["cues", 1, "0"]])
        assert doc.request("studio_snapshot") == root
        assert doc.revision == 0
        result = doc.request("studio_edit", parent="root", target="a", delta=delta,
                             targets=[["cues", 1, "1"], ["video_tracks", 0, "V1"]])
        assert result["rust_fields_v1"] is True
        changed = doc.request("studio_snapshot")
        assert changed["cues"][1]["text"] == "adopted"
        assert changed["studio_state"]["audio_track_gain_db"]["A1"] == 2
        assert changed["video_tracks"][0]["muted"] is True
        assert "manual_caption_text" not in changed["studio_state"]
        assert _checkout(doc, "a", "root")["patch"]["delta"] == delta
        assert doc.request("studio_snapshot") == root
        with pytest.raises(RuntimeError, match="stale Studio revision"):
            doc.request("studio_edit", revision=0, parent="root", target="stale", delta=delta)
        _checkout(doc, "root", "a")
        assert doc.request("studio_snapshot") == changed


def test_locked_audio_gain_and_locked_caption_are_atomic(tmp_path):
    root = _project()
    root["video_tracks"][0]["locked"] = False
    delta = [[["studio_state", "locked_speakers"], [], [["S00"]]],
             [["video_tracks", 0, "locked"], [False], [True]]]
    with _open(tmp_path, root) as doc:
        assert doc.request("studio_edit", parent="root", target="a", delta=delta)["rust_fields_v1"]
        locked = doc.request("studio_snapshot")
        for change in [
            [["studio_state", "audio_track_gain_db"], [], [{"A1": 3}]],
            [["cues", 0, "text"], ["字幕0"], ["bad"]],
        ]:
            with pytest.raises(RuntimeError, match="locked"):
                doc.request("studio_edit", parent="a", target="b", delta=[change])
            assert doc.request("studio_snapshot") == locked and doc.revision == 1
        with pytest.raises(RuntimeError, match="lock"):
            _native(doc, "a", "c", op="text", id="cue:0", text="bad")
        _checkout(doc, "a", "root")
        assert doc.request("studio_snapshot") == root


def test_fields_replay_across_native_changes(tmp_path):
    root = _project()
    delta = [[["cues", 1, "text"], ["字幕1"], ["accepted"]],
             [["studio_state", "manual_caption_text"], [], [{"1": "accepted"}]]]
    with _open(tmp_path, root) as doc:
        assert doc.request("studio_edit", parent="root", target="a", delta=delta)["rust_fields_v1"]
        cut = _native(doc, "a", "b", op="ripple", start=100, end=500)
        saved = doc.request("studio_snapshot")
        _checkout(doc, "b", "a")
        _checkout(doc, "a", "root")
        assert doc.request("studio_snapshot") == root
        _checkout(doc, "root", "b")
        assert doc.request("studio_snapshot") == saved
    path = [dict(parent="root", node="a", reverse=False, delta=deepcopy(delta), rust_fields_v1=True),
            _edge("a", "b", cut)]
    with _open(tmp_path, saved, "b") as doc:
        doc.request("studio_restore", anchor=_anchor(root), path_edges=path)
        _checkout(doc, "b", "root")
        assert doc.request("studio_snapshot") == root
        _checkout(doc, "root", "b")
        assert doc.request("studio_snapshot") == saved


@pytest.mark.parametrize('old, saved', [
    ({}, {'loudness_target': -13.5}),
    ({'loudness_target': -12.0}, {}),
    ({'default_video_transition_ms': 900, 'loudness_destination': 'short'},
     {'default_audio_transition_ms': 325, 'default_video_transition_look': {'id': 'push'}}),
])
def test_old_preferences_survive_rebuild_of_a_legacy_edit_parent(tmp_path, old, saved):
    """A jump over two edits cannot use Studio's adjacent-undo cache."""
    root = _project()
    root['studio_state'].update(old)
    with _open(tmp_path, root) as doc:
        cut = _native(doc, 'root', 'cut', op='ripple', start=100, end=500)
        imported = doc.request('studio_snapshot')
    for key in old:
        imported['studio_state'].pop(key)
    imported['studio_state'].update(saved)
    route = [_edge('root', 'cut', cut)]
    after = {'loudness_target': -15.5, 'loudness_destination': 'podcast',
             'default_audio_transition_ms': 400, 'default_video_transition_ms': 600,
             'default_video_transition_look': {'id': 'whip'}}
    edits = [[['studio_state', key], [saved[key]] if key in saved else [], [value]]
             for key, value in after.items()]
    with _open(tmp_path, imported, 'cut') as doc:
        doc.request('studio_restore', anchor=_anchor(root), path_edges=route)
        assert doc.request('studio_snapshot') == imported
        pref = doc.request('studio_edit', parent='cut', target='pref', delta=edits)
        assert pref['rust_fields_v1']
        deleted = doc.request('studio_edit', parent='pref', target='delete',
                              delta=[[['cues'], [imported['cues'][3]], [], 3]])
        assert not deleted.get('rust_fields_v1')
        changed = doc.request('studio_snapshot')
        _checkout(doc, 'delete', 'cut')
        assert doc.request('studio_snapshot') == imported
        # A sibling that changes only a cue must retain the original defaults.
        _native(doc, 'cut', 'sibling', op='text', id='cue:2', text='elsewhere')
        sibling = doc.request('studio_snapshot')
        for key in after:
            assert sibling['studio_state'].get(key) == saved.get(key)
            assert (key in sibling['studio_state']) == (key in saved)
        _checkout(doc, 'sibling', 'delete')
        assert doc.request('studio_snapshot') == changed
        _checkout(doc, 'delete', 'sibling')
        assert doc.request('studio_snapshot') == sibling


def test_old_preference_rebuild_keeps_first_before_and_checks_endpoint(tmp_path):
    root = _project()
    root['studio_state']['default_video_transition_ms'] = 800
    imported = deepcopy(root)
    del imported['studio_state']['default_video_transition_ms']
    imported['studio_state'].update(loudness_target=-15.5, loudness_destination='podcast')
    route = [dict(parent='root', node='pref', reverse=False, rust_fields_v1=True,
                  delta=[[['studio_state', 'loudness_target'], [-13.5], [-15.5]]])]
    with _open(tmp_path, imported, 'pref') as doc:
        doc.request('studio_restore', anchor=_anchor(root), path_edges=route)
        doc.request('studio_edit', parent='pref', target='next',
                    delta=[[['studio_state', 'loudness_destination'], ['podcast'], ['video']]])
        doc.request('studio_edit', parent='next', target='delete',
                    delta=[[['cues'], [imported['cues'][3]], [], 3]])
        _checkout(doc, 'delete', 'root')
        before = deepcopy(imported)
        before['studio_state']['loudness_target'] = -13.5
        assert doc.request('studio_snapshot') == before
        _checkout(doc, 'root', 'pref')
        assert doc.request('studio_snapshot') == imported
    tampered = deepcopy(imported)
    tampered['studio_state']['loudness_target'] = -11.5
    with _open(tmp_path, tampered, 'pref') as doc:
        with pytest.raises(RuntimeError, match='the history does not lead to the saved content'):
            doc.request('studio_restore', anchor=_anchor(root), path_edges=route)
        assert doc.revision == 0
        assert doc.request('studio_snapshot') == tampered
