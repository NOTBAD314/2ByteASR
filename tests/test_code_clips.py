"""Clips drawn from code: what a project remembers, and what travels with it (2026-12-23). No browser: made-up films."""
from __future__ import annotations

import hashlib
import os
import shutil
import time
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.playback import code_store as store
from twobyteasr.timeline import code_clips as cc

from .layer_parity import SIZE
from .studio_layers import planted, save_page, studio

FIELDS = [dict(key='each', label='平均几抽', type='number', min=1, max=999)]


@pytest.fixture(autouse=True)
def computer(tmp_path, monkeypatch):
    return machine(tmp_path, monkeypatch, 'data')


def machine(tmp_path, monkeypatch, name):
    """The studio data folder, and so the library, of a computer of its own."""
    root = tmp_path / name
    monkeypatch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda base=None: root)
    return root


def film(each, *, ms=500):
    """(record, path) of a card that shows ``each``: a flat colour stands for the drawing."""
    from twobyteasr.exports.lossless_video import FilmWriter
    source = store.keep_source(f'<b>card</b><script>function frame(t){{}}</script><!--{each // 100}-->')
    digest = hashlib.sha256(f'{each} {ms}'.encode()).hexdigest()
    path = store.library() / f'{digest}.mkv'
    writer = FilmWriter(path, *SIZE, 20)
    try:
        for _ in range(ms // 50):
            writer.write(np.full((SIZE[1], SIZE[0], 4), (0, 0, each % 256, 255), np.uint8))
        writer.finish()
    finally:
        writer.stop()
    made = dict(digest=digest, width=SIZE[0], height=SIZE[1], fps='20', duration_ms=ms, browser='149')
    return cc.record_for('36 抽一个', source, {'each': each}, FIELDS, made), path


def push(page, words, change):
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    got = []
    page.undo_stack.push(media_graph_command(page.project, words, lambda working: got.append(change(working).id)))
    return got[0]


def clip_of(project, clip_id):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == clip_id)


def asset_of(project, clip_id):
    wanted = clip_of(project, clip_id).asset_id
    return next(asset for asset in project.media_pool if asset.asset_id == wanted)


def names(folder):
    return {path.name for path in folder.iterdir()} if folder.is_dir() else set()


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        yield page


@pytest.fixture
def card(page):
    record, path = film(36)
    return push(page, '放一张图卡', lambda working: cc.place(working, record, path, start_ms=200, scale=.5))


# ---------------------------------------------------------------- in the project
def test_a_card_is_an_ordinary_clip_with_a_record(page, card):
    clip, asset = clip_of(page.project, card), asset_of(page.project, card)
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.audio_enabled) == (200, 700, False) and 'code' not in str(clip.effects)
    assert asset.display_name == '36 抽一个' and 'generator' not in asset.video_metadata
    assert cc.record_of(page.project, clip.asset_id)['params'] == {'each': 36}
    page.undo_stack.undo()
    assert not cc.records(page.project) and all(asset.asset_id[:5] != 'code-' for asset in page.project.media_pool)
    page.undo_stack.redo()
    assert cc.record_of(page.project, clip.asset_id)


def test_another_word_moves_only_this_clip_and_one_undo_brings_it_back(page, card):
    first, path = film(36)
    other = push(page, '再放一张', lambda working: cc.place(working, first, path, start_ms=200))
    before = clip_of(page.project, card).asset_id
    record, path = film(48)
    push(page, '改图卡', lambda working: cc.replace(working, card, record, path))
    assert cc.record_of(page.project, clip_of(page.project, card).asset_id)['params'] == {'each': 48}
    assert clip_of(page.project, card).transform.scale_x == .5 and clip_of(page.project, other).asset_id == before
    page.undo_stack.undo()
    assert clip_of(page.project, card).asset_id == before


def test_versions_nobody_shows_leave_the_project_until_undo(page, card):
    for each in (48, 60):
        record, path = film(each)
        push(page, '改图卡', lambda working: cc.replace(working, card, record, path))
    assert [record['params']['each'] for record in cc.records(page.project).values()] == [60]
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert [record['params']['each'] for record in cc.records(page.project).values()] == [36]
    assert Path(asset_of(page.project, card).canonical_source).is_file()


@pytest.mark.parametrize('ms, trimmed, following, want', [
    (300, False, None, (0, 300, 200, 500)),           # shorter: so is the clip
    (900, False, None, (0, 900, 200, 1100)),          # longer: all of it is shown
    (900, False, 850, (0, 650, 200, 850)),            # but not over the next clip
    (900, True, None, (100, 300, 200, 400)),          # a part the person chose stays that part
    (250, True, None, (100, 250, 200, 350)),
])
def test_a_film_of_another_length(page, card, ms, trimmed, following, want):
    def before(working):
        clip = clip_of(working, card)
        if trimmed:
            clip.source_in_ms, clip.source_out_ms, clip.timeline_out_ms = 100, 300, 400
        if following:
            from copy import deepcopy
            after = deepcopy(clip)
            after.id, after.timeline_in_ms, after.timeline_out_ms = 'next', following, following + 500
            next(track for track in working.video_tracks if clip in track.clips).clips.append(after)
        return clip
    push(page, '准备', before)
    record, path = film(48, ms=ms)
    push(page, '改图卡', lambda working: cc.replace(working, card, record, path))
    clip = clip_of(page.project, card)
    assert (clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) == want


def test_a_file_the_person_put_there_is_an_ordinary_video(page, card):
    asset = asset_of(page.project, card)
    asset.canonical_source = str(Path(asset.canonical_source).with_name('mine.mkv'))
    assert cc.record_of(page.project, asset.asset_id) is None
    record, path = film(36)
    again = push(page, '再画', lambda working: cc.place(working, record, path, start_ms=200))
    assert asset_of(page.project, again).asset_id != asset.asset_id and cc.record_of(page.project, asset_of(page.project, again).asset_id)


def test_made_an_ordinary_video_it_keeps_its_picture(page, card, tmp_path):
    from twobyteasr.projects.studio_project import save_project
    path = asset_of(page.project, card).canonical_source
    push(page, '变成普通视频', lambda working: cc.flatten(working, card))
    asset = asset_of(page.project, card)
    assert asset.canonical_source == path and cc.record_of(page.project, asset.asset_id) is None and asset.display_name == '36 抽一个'
    save_page(page, tmp_path / 'moved' / 'p.2byteproj')
    assert Path(path).name in names(tmp_path / 'moved' / store.FOLDER)
    page.undo_stack.undo()
    assert cc.record_of(page.project, clip_of(page.project, card).asset_id)


@pytest.mark.parametrize('change', [dict(version=2), dict(params=None), dict(source='../../x'), dict(render={'digest': 'x'}), dict(render=None),
                                    dict(fields=None), dict(fields=[dict(FIELDS[0], min='1')]), dict(name=None), dict(fps='x'), dict(duration_ms='500'),
                                    dict(params={'each': 'thirty-six'})])
def test_a_record_it_does_not_understand_is_left_alone(page, card, change):
    asset_id = clip_of(page.project, card).asset_id
    page.project.studio_state[cc.KEY][asset_id].update(change)
    assert cc.record_of(page.project, asset_id) is None
    planted(page)


def test_a_film_is_known_by_its_name_on_every_system():
    from types import SimpleNamespace
    name = 'a' * 64
    for path in (rf'C:\Users\A\code-clips\{name}.mkv', f'/Users/a/code-clips/{name}.mkv'):
        assert cc.shows(SimpleNamespace(canonical_source=path), name) and not cc.shows(SimpleNamespace(canonical_source=path), 'b' * 64)


def test_a_rewritten_page_changes_what_its_writer_changed():
    was, has = dict(each=36, say='平均', ink='#fff'), dict(each=48, say='平均', ink='#fff')           # 48: changed on the card since
    assert cc.carried(was, has, dict(each=36, say='保底', side='左')) == dict(each=48, say='保底', side='左')
    assert cc.carried(was, has, dict(each=90, say='平均', ink='#fff')) == dict(each=90, say='平均', ink='#fff')


def test_fields_and_values_are_checked_in_the_persons_words():
    params = {'each': 36, 'say': 'a', 'ink': '#ff0000', 'kind': '左', 'hidden': [1]}
    fields = cc.check_fields([dict(key='each', label='平均几抽', type='number', min=1, max=99), dict(key='say', type='text', max=3),
                              dict(key='ink', label='颜色', type='colour'), dict(key='kind', label='边', type='choice', choices=['左', '右'])], params)
    assert cc.check_params(fields, params) == params and fields[1]['label'] == 'say'
    for key, value, words in (('each', 100, '1 到 99'), ('each', '36', '数字'), ('each', True, '数字'), ('each', float('nan'), '数字'),
                              ('say', 'abcd', '3 个字'), ('say', 3, '文字'), ('ink', 'red', '#rrggbb'), ('kind', '上', '左、右')):
        with pytest.raises(ValueError, match=words):
            cc.check_params(fields, {**params, key: value})
    for bad in ([dict(key='nope', type='text')], [dict(key='each', type='slider')], [dict(key='kind', type='choice')],
                [dict(key='say', type='text')] * 2, 'x', [dict(key='each', type='number', min='1')]):
        with pytest.raises(ValueError):
            cc.check_fields(bad, params)


# ---------------------------------------------------------------- with the project
def test_a_project_moved_to_another_computer_has_its_pictures(page, card, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    source = cc.record_of(page.project, clip_of(page.project, card).asset_id)['source']
    record, path = film(148)                                   # another page too
    push(page, '改图卡', lambda working: cc.replace(working, card, record, path))
    saved = save_page(page, tmp_path / 'one' / 'p.2byteproj')
    beside = names(tmp_path / 'one' / store.FOLDER)
    assert beside == {path.name, record['source'] + '.html', source + '.html'}       # the old page, not the old film
    shutil.move(tmp_path / 'one', tmp_path / 'two')
    library = machine(tmp_path, monkeypatch, 'another') / 'code-clips'
    opened = load_project(tmp_path / 'two' / saved.name)
    asset = asset_of(opened, card)
    assert Path(asset.canonical_source) == library / store.CAME / path.name and not asset.offline
    assert cc.record_of(opened, asset.asset_id)['params'] == {'each': 148}
    assert store.read_source(source) and store.read_source(record['source']) and names(library) == {store.CAME, source + '.html', record['source'] + '.html'}
    save_project(opened, tmp_path / 'three' / 'p.2byteproj')
    assert path.name in names(tmp_path / 'three' / store.FOLDER)


def test_opening_runs_nothing_and_says_nothing_it_cannot_find(page, card, tmp_path, monkeypatch):
    from twobyteasr.exports import code_render
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.rendering import page_browser
    for target in ((code_render, 'render'), (code_render, 'stills'), (page_browser.PageBrowser, 'start')):
        monkeypatch.setattr(*target, lambda *a, **k: pytest.fail('ran a page'))
    saved = save_page(page, tmp_path / 'one' / 'p.2byteproj')
    shutil.rmtree(tmp_path / 'one' / store.FOLDER)
    machine(tmp_path, monkeypatch, 'another')
    opened = load_project(saved)
    assert asset_of(opened, card).canonical_source == asset_of(page.project, card).canonical_source
    assert cc.record_of(opened, clip_of(opened, card).asset_id) and store.read_source(cc.records(opened).popitem()[1]['source']) is None


def test_the_studios_own_save_and_recovery_points_carry_them(page, card, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_autosave, save_autosave_revision, save_project, save_project_revision
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    folder = tmp_path / 'project'
    path = save_page(page, folder / 'p.2byteproj')
    want = names(folder / store.FOLDER)
    assert len(want) == 2
    (folder / 'autosave').mkdir()
    revision = lambda number: StudioRevisionStore(page.project).refresh_persistence(number, deep=True)     # noqa: E731
    points = []
    for write in (lambda: save_project_revision(revision(1), path)[0], lambda: save_autosave(page.project, path),
                  lambda: save_autosave_revision(revision(2), path, session_id='s')[0]):
        shutil.rmtree(folder / store.FOLDER)
        points.append(write())
        assert names(folder / store.FOLDER) == want
    machine(tmp_path, monkeypatch, 'another')
    for point in points:
        assert not asset_of(load_project(point), card).offline


def test_a_page_that_was_changed_on_the_way_is_not_taken(page, card, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    saved = save_page(page, tmp_path / 'one' / 'p.2byteproj')
    sha = cc.record_of(page.project, clip_of(page.project, card).asset_id)['source']
    (tmp_path / 'one' / store.FOLDER / f'{sha}.html').write_text('<script>evil</script>')
    library = machine(tmp_path, monkeypatch, 'another') / 'code-clips'
    load_project(saved)
    assert store.read_source(sha) is None and not (library / f'{sha}.html').exists()


def test_a_folder_that_cannot_be_written_does_not_stop_the_save(page, card, tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    (tmp_path / 'one').mkdir()
    (tmp_path / 'one' / store.FOLDER).write_text('a file is in the way')
    saved = save_page(page, tmp_path / 'one' / 'p.2byteproj')
    assert not asset_of(load_project(saved), card).offline


def test_inside_a_nest_a_card_keeps_its_record_and_can_change(page, card):
    from twobyteasr.timeline import nested_sequences as nests
    drawn = lambda _project, record: dict(path=str(film(1)[1]), digest='d' * 64, width=SIZE[0], height=SIZE[1], fps='20')      # noqa: E731
    command, info = nests.nest_command(page.project, [card], render=drawn)
    page.undo_stack.push(command)
    asset_id = nests.records(page.project)[info['sequence_id']]['video_tracks'][0]['clips'][0]['asset_id']
    inner = nests.subproject(page.project, info['sequence_id'])
    assert cc.record_of(inner, asset_id)['params'] == {'each': 36}
    record, path = film(48)
    cc.replace(inner, card, record, path)
    page.undo_stack.push(nests.write_back_command(page.project, info['sequence_id'], inner, render=drawn))
    now = nests.records(page.project)[info['sequence_id']]['video_tracks'][0]['clips'][0]['asset_id']
    assert now != asset_id and cc.record_of(page.project, now)['params'] == {'each': 48}
    push(page, '再放一张', lambda working: cc.place(working, record, path, start_ms=0))
    push(page, '改', lambda working: cc.replace(working, next(c.id for t in working.video_tracks for c in t.clips if c.asset_id == now), *film(60)))
    assert cc.record_of(page.project, now), 'the nest still shows it'


def test_the_cache_keeps_what_is_wanted(page, card, tmp_path):
    record, path = film(48)
    old = time.time() - 40 * 86400
    kept = Path(asset_of(page.project, card).canonical_source)
    for item in (kept, path):
        os.utime(item, (old, old))
    assert store.prune({kept.stem}, days=30)['deleted'] == [str(path)]
    assert kept.is_file() and store.read_source(record['source'])
    from twobyteasr.projects.studio_project import load_project, save_project
    load_project(save_page(page, tmp_path / 'one' / 'p.2byteproj'))
    assert store.prune(set(), days=30)['deleted'] == [], 'opening the project counts as using it'
