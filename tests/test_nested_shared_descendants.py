"""An inner child can also be placed directly on the main timeline."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox

from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline import studio_media_pool as pool
from .test_nested_instances import make_nest, put, renderer, source


def changed_child(folder, *, trim=False):
    project, outer = make_nest(folder)
    inside = nests.subproject(project, outer)
    child = inside.video_tracks[-1].clips[0]
    create, info = nests.nest_command(inside, [child.id], render=renderer(folder))
    create.redo()
    inner = info['sequence_id']
    nests.write_back_command(project, outer, inside, render=renderer(folder)).redo()
    put(project, inner, 2600)
    if trim:
        [track] = nests.host_clips(project, inner)
        pool.trim_video_clip_edges(project, track[0].id, track[1].id, timeline_in_ms=3400)
    view = nests.subproject(project, outer)
    deepest = nests.subproject(view, inner)
    clip = deepest.video_tracks[0].clips[0]
    clip.timeline_out_ms = 400
    clip.source_out_ms = clip.source_in_ms + 400
    nests.write_back_command(view, inner, deepest, render=renderer(folder)).redo()
    return project, view, outer, inner


def test_promoting_inner_shortening_refits_a_shared_root_placement(tmp_path):
    project, view, outer, inner = changed_child(tmp_path)
    command = nests.write_back_command(project, outer, view, render=renderer(tmp_path))
    command.redo()
    direct = nests.host_clips(project, inner)[0][1]
    assert direct.source_out_ms == source(project, inner).duration_ms == 400
    assert direct.timeline_out_ms == 3000
    command.undo()
    assert nests.host_clips(project, inner)[0][1].source_out_ms == 2000
    assert source(project, inner).duration_ms == 2000


def test_promoting_inner_shortening_cannot_leave_a_fully_trimmed_instance(tmp_path):
    project, view, outer, inner = changed_child(tmp_path, trim=True)
    old = deepcopy(nests.record_of(project, inner))
    with pytest.raises(ValueError, match='入点|范围'):
        nests.write_back_command(project, outer, view, render=lambda *_: pytest.fail('render before validation'))
    assert nests.record_of(project, inner) == old


def test_confirmation_counts_the_other_direct_use_of_an_edited_descendant(tmp_path, monkeypatch):
    from twobyteasr.studio.nested_navigation_ui import confirm_shared
    project, view, outer, _ = changed_child(tmp_path)
    editor = SimpleNamespace(sequence_id=outer, main=SimpleNamespace(project=project), page=SimpleNamespace(project=view))
    prompts = []
    monkeypatch.setattr(QMessageBox, 'question', lambda parent, title, text, *a:
                        prompts.append(text) or QMessageBox.Cancel)
    assert not confirm_shared(editor)
    assert '2 处' in prompts[0] and '2600' in prompts[0]


def test_a_child_only_relink_must_not_be_written_back_to_the_wrong_media(tmp_path):
    project, sid = make_nest(tmp_path)
    inside = nests.subproject(project, sid)
    clip = inside.video_tracks[0].clips[0]
    alternate = tmp_path / 'other.mkv'
    alternate.write_bytes(b'other')
    pool.relink_media_asset(inside, clip.asset_id, alternate, fingerprint='alternate')
    with pytest.raises(ValueError, match='父序列|重新链接|来源'):
        nests.write_back_command(project, sid, inside, render=lambda *_: pytest.fail('unexpected old source'))
