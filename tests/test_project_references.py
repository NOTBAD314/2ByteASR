"""Two synthetic projects. File identity is real, stream metadata in these unit cases is controlled."""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import os

import pytest

from twobyteasr.media.reference_identity import checked_results, origin, pins, require_current
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio import project_references as links
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_media_pool import relink_media_asset


def pair(folder, monkeypatch):
    def build(name):
        root = folder / name
        root.mkdir()
        path = root / '同名.mkv'
        path.write_bytes(name.encode() * 100)
        project = SubtitleProject(StudioMedia(str(path), path.name, 2000, 'same-id', 160, 90),
                                  cues=[StudioCue('same-cue', 0, 400, '原文' + name)])
        project.validate()
        project.media_pool[0].video_metadata.update(has_video=True, fps=25)
        project.media_pool[0].audio_metadata.update(has_audio=True)
        return project, save_project(project, root / '同名.2byteproj')

    from types import SimpleNamespace
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, 'metadata', lambda path, **_kw: SimpleNamespace(to_dict=lambda: dict(
        has_video=True, has_audio=True, duration_ms=240 if Path(path).name == 'short.mkv' else 2000,
        width=160, height=90, fps=25, fingerprint=Path(path).read_bytes().hex()[:10])))
    project, here = build('A')
    other, there = build('B')
    assert other.media_pool[0].asset_id == project.media_pool[0].asset_id
    return project, here, other, there


def test_browse_does_not_run_open_repair_or_adopt_an_id_collision(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project, 'load_project', lambda *_a, **_kw: pytest.fail('writable open'))
    monkeypatch.setattr(studio_project, '_finish_previous', lambda *_a: pytest.fail('donor repair'))
    before = {p.name: p.read_bytes() for p in there.parent.iterdir() if p.is_file()}
    shelf = links.read_shelf(there)
    proposal = links.preview(shelf, 'asset', other.media_pool[0].asset_id)
    assert '同名' in links.describe(project, proposal)
    own = deepcopy(project.media_pool[0])
    step, uid = links.command(project, proposal, current_path=here)
    assert len(project.media_pool) == 1 and uid != own.asset_id
    step.redo()
    added = project.media_pool[1]
    assert project.media_pool[0] == own and added.asset_id == uid
    assert added.canonical_source == other.media.path and origin(added)['project'] == str(there)
    step.undo()
    assert project.media_pool == [own]
    step.redo()
    assert [a.asset_id for a in project.media_pool] == [own.asset_id, uid]
    assert {p.name: p.read_bytes() for p in there.parent.iterdir() if p.is_file()} == before


def test_copy_is_exclusive_one_file_and_survives_undo(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    target = tmp_path / 'copy.mkv'
    plan = links.preview(links.read_shelf(there), 'copy', other.media_pool[0].asset_id, destination=target)
    assert not target.exists()
    item = links.make_copy(plan)
    with pytest.raises(FileExistsError):
        links.make_copy(plan)
    step, uid = links.command(project, plan, current_path=here, copied=item)
    step.redo()
    assert not origin(project.media_pool[-1])
    assert Path(project.media_pool[-1].canonical_source) == target
    assert target.read_bytes() == Path(other.media.path).read_bytes() and not target.samefile(other.media.path)
    step.undo()
    assert all(asset.asset_id != uid for asset in project.media_pool)
    assert target.exists() and Path(other.media.path).exists()


def test_same_length_and_mtime_replacement_requires_new_consent(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    path = Path(other.media.path)
    shelf = links.read_shelf(there)
    key = other.media_pool[0].asset_id
    choice = links.preview(shelf, 'asset', key)
    step, uid = links.command(project, choice, current_path=here)
    step.redo()
    previous = links.impact(project, uid)
    st = path.stat()
    path.write_bytes(b'Z' * st.st_size)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(ValueError, match='变化'):
        links.command(project, choice, current_path=here)
    with pytest.raises(ValueError, match='引用'):
        SourceSelection.capture(project, uid)
    stale = {str(path): dict(status='available', signature=[st.st_size, st.st_mtime_ns])}
    assert checked_results(pins(project), stale)[str(path)]['status'] == 'reference_changed'
    assert stale[str(path)]['status'] == 'available'
    with pytest.raises(ValueError, match='引用'):
        relink_media_asset(project, uid, path)
    fresh = links.preview(shelf, 'asset', key)
    assert '内容已变化' in links.describe(project, fresh, uid)
    update, same = links.command(project, fresh, current_path=here, target=uid, expected=previous)
    update.redo()
    assert same == uid
    require_current(project.media_pool[-1])
    update.undo()
    with pytest.raises(ValueError, match='引用'):
        require_current(project.media_pool[-1])


def test_move_preview_missing_short_locked_and_undo(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    shelf = links.read_shelf(there)
    key = other.media_pool[0].asset_id
    step, uid = links.command(project, links.preview(shelf, 'asset', key), current_path=here)
    step.redo()
    SourceInsertCommand(project, SourceSelection(uid, 120, 920, 'av'), 300).redo()
    before = [asdict(t) for t in project.video_tracks + project.audio_tracks]
    moved = tmp_path / 'moved.mkv'
    Path(other.media.path).rename(moved)
    with pytest.raises(ValueError, match='失联'):
        links.preview(shelf, 'asset', key)
    small = tmp_path / 'short.mkv'
    small.write_bytes(b'small')
    expected = links.impact(project, uid)
    too_short = links.preview(shelf, 'asset', key, replacement=small)
    with pytest.raises(ValueError, match='短于'):
        links.command(project, too_short, current_path=here, target=uid, expected=expected)
    relink = links.preview(shelf, 'asset', key, replacement=moved)
    message = links.describe(project, relink, uid)
    assert '2 个时间线片段' in message and str(moved) in message and other.media.path in message
    project.video_tracks[-1].locked = True
    with pytest.raises(ValueError, match='范围已变化'):
        links.command(project, relink, target=uid, expected=expected)
    with pytest.raises(ValueError, match='锁定'):
        links.command(project, relink, target=uid, expected=links.impact(project, uid))
    project.video_tracks[-1].locked = False
    change, _ = links.command(project, relink, current_path=here, target=uid, expected=expected)
    change.redo()
    assert [asdict(t) for t in project.video_tracks + project.audio_tracks] == before
    assert project.media_pool[-1].canonical_source == str(moved)
    change.undo()
    assert project.media_pool[-1].canonical_source == other.media.path
    assert moved.exists()


def test_stale_project_and_cancel_leave_no_committed_import(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    with pytest.raises(InterruptedError):
        links.read_shelf(there, lambda: True)
    choice = links.preview(links.read_shelf(there), 'asset', other.media_pool[0].asset_id)
    with pytest.raises(ValueError, match='自身'):
        links.command(project, choice, current_path=there)
    there.write_bytes(there.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='预览后'):
        links.command(project, choice, current_path=here)
    assert len(project.media_pool) == 1


def test_video_sequence_remaps_every_dependency_and_rejects_back_edge(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    plan = links.preview(links.read_shelf(there), 'sequence', '')
    assert '声音与字幕不带入' in links.describe(project, plan)
    def render(working, record):
        assert not record['video_tracks'][0]['clips'][0]['audio_enabled']
        movie = tmp_path / 'visual.mkv'
        movie.write_bytes(b'stand-in for this model test')
        return dict(path=str(movie), digest='visual', width=160, height=90, fps=25)
    step, uid = links.command(project, plan, current_path=here, render=render)
    step.redo()
    host = next(a for a in project.media_pool if a.asset_id == uid)
    sid = host.video_metadata[nests.CLIP_KEY]
    record = nests.record_of(project, sid)
    asset = record['video_tracks'][0]['clips'][0]['asset_id']
    assert asset != other.media_pool[0].asset_id
    assert next(a for a in project.media_pool if a.asset_id == asset).canonical_source == other.media.path
    SourceInsertCommand(project, SourceSelection.capture(project, uid), 200).redo()
    assert len(nests.host_clips(project, sid)) == 1
    branch = save_project(project, here.with_name('带有乙的甲.2byteproj'))
    back = links.preview(links.read_shelf(branch), 'sequence', '')
    with pytest.raises(ValueError, match='循环'):
        links.command(other, back, current_path=there, render=render)


@pytest.mark.parametrize('path', ['../escape.mkv', 'https://invalid.invalid/a', r'\\server\private\file.2byteproj'])
def test_unselected_remote_or_relative_path_is_not_probed(monkeypatch, path):
    monkeypatch.setattr(Path, 'open', lambda *_a, **_kw: pytest.fail('opened an invalid path'))
    with pytest.raises(ValueError):
        links.read_shelf(path)


def test_raw_replacement_changes_nested_cache_even_with_unchanged_probe_fields(tmp_path, monkeypatch):
    from twobyteasr.exports.nested_render import nest_graph, picture_path
    from twobyteasr.media.media_availability import export_sources
    project, here, other, there = pair(tmp_path, monkeypatch)
    shelf = links.read_shelf(there)
    key = other.media_pool[0].asset_id
    first = links.preview(shelf, 'asset', key)
    step, uid = links.command(project, first, current_path=here)
    step.redo()
    SourceInsertCommand(project, SourceSelection(uid, 0, 800, 'video'), 200).redo()
    def descriptor(p, rec):
        graph = nest_graph(p, rec)
        path = picture_path(graph)
        return dict(path=str(path), digest=path.stem, width=160, height=90, fps=25)
    nest, info = nests.nest_command(project, [project.video_tracks[-1].clips[0].id], render=descriptor)
    nest.redo()
    sid = info['sequence_id']
    old = nests.record_of(project, sid)['render']['digest']
    asset = next(a for a in project.media_pool if a.asset_id == uid)
    media = Path(asset.canonical_source)
    st = media.stat()
    media.write_bytes(media.read_bytes()[:-1] + b'X')
    os.utime(media, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(ValueError, match='引用'):
        nest_graph(project, nests.record_of(project, sid))
    with pytest.raises(ValueError, match='引用'):
        export_sources(dict(media_pool=[asdict(asset)], video_tracks=[dict(clips=[dict(
            asset_id=uid, timeline_in_ms=0, timeline_out_ms=200)])]))
    renewed = links.preview(shelf, 'asset', key)
    assert renewed.media[key].fingerprint == asset.fingerprint
    update, _ = links.command(project, renewed, target=uid, expected=links.impact(project, uid))
    assert update.relink
    update.redo()
    assert nests.record_of(project, sid)['render']['digest'] != old
    update.undo()
    assert nests.record_of(project, sid)['render']['digest'] == old


def test_same_sequence_revision_reuses_one_item_then_requires_preview_for_update(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    picture = tmp_path / 'v1.mkv'
    picture.write_bytes(b'model picture')
    def render(p, record):
        return dict(path=str(picture), digest=str(record['duration_ms']), width=160, height=90, fps=25)
    v1 = links.preview(links.read_shelf(there), 'sequence', '')
    initial, host = links.command(project, v1, current_path=here, render=render)
    initial.redo()
    repeat, same = links.command(project, v1, current_path=here, render=lambda *_: pytest.fail('duplicate render'))
    assert repeat is None and same == host
    uid = next(a.asset_id for a in project.media_pool if origin(a).get('kind') == 'asset')
    other.video_tracks[0].clips[0].transform.position_x = .33
    # Simulate an independently published donor revision. The browser never opens a writable session.
    revision = save_project(other, there.with_name('独立输出.2byteproj'))
    there.write_bytes(revision.read_bytes())
    v2 = links.preview(links.read_shelf(there), 'sequence', '')
    with pytest.raises(ValueError, match='其他版本'):
        links.command(project, v2, current_path=here, render=render)
    change, same = links.command(project, v2, current_path=here, target=host,
                                 expected=links.impact(project, host), render=render)
    change.redo()
    assert same == host
    assert [a.asset_id for a in project.media_pool if origin(a).get('kind') == 'asset'] == [uid]
    sid = next(a.video_metadata[nests.CLIP_KEY] for a in project.media_pool if a.asset_id == host)
    assert nests.record_of(project, sid)['video_tracks'][0]['clips'][0]['transform']['position_x'] == .33
    change.undo()
    assert nests.record_of(project, sid)['video_tracks'][0]['clips'][0]['transform']['position_x'] == .5


def test_foreign_id_and_existing_copy_target_never_replace_files(tmp_path, monkeypatch):
    project, here, other, there = pair(tmp_path, monkeypatch)
    plan = links.preview(links.read_shelf(there), 'asset', other.media_pool[0].asset_id)
    command, uid = links.command(project, plan)
    command.redo()
    before = deepcopy(project.media_pool)
    first = Path(project.media.path)
    payload = first.read_bytes()
    with pytest.raises(ValueError, match='覆盖'):
        links.preview(plan.shelf, 'copy', plan.key, destination=first)
    other.project_id = 'not-the-original'
    foreign = save_project(other, there.with_name('其他工程.2byteproj'))
    unrelated = links.preview(links.read_shelf(foreign), 'asset', plan.key)
    with pytest.raises(ValueError, match='并非原引用'):
        links.command(project, unrelated, target=uid, expected=links.impact(project, uid))
    assert first.read_bytes() == payload and project.media_pool == before
