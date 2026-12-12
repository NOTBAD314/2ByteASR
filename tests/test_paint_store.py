"""Strokes of paint layers on disk: content-named files that are never lost (2026-12-11, M3)."""
import hashlib
import json
import math
import shutil
import zlib
from pathlib import Path

import pytest

from twobyteasr.playback import gpu_engine, paint_store as store
from twobyteasr.timeline import content_paint as cp


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    folder = tmp_path / 'library'
    monkeypatch.setattr(store, 'library_root', lambda: folder)
    store.forget()
    yield folder
    store.forget()


def stroke(number, count=40, **over):
    samples = [[index * 320 + number, 6400 + number * 64, 512, 0, 0, 0, 8 if index else 0] for index in range(count)]
    return cp.clean_stroke(dict(dict(id=f's{number}', seed=number, samples=samples), **over))


def brush(name):
    return next(entry for entry in store.bundled_brushes() if entry['id'] == name)


def project(*layers, nested=()):
    def tracks(values):
        return [{'clips': [{'effects': {'contentLayer': value}} for value in values] + [{'effects': {}}, {}]}]
    return {'video_tracks': tracks(layers), 'studio_state': {'nestedSequences': {'n1': {'video_tracks': tracks(nested)}}}}


def names(folder):
    return {path.name for path in folder.iterdir()} if folder.is_dir() else set()


def sha_of(layer):
    return layer['doc']['drawings'][0]['strokes']


def test_strokes_come_back_as_they_were(library):
    for count in (1, 15, 16, 17, 100):
        strokes = [stroke(number) for number in range(count)]
        sha = store.put_strokes(strokes)
        assert store.put_strokes(strokes) == sha
        store.forget()
        assert list(store.get_strokes(sha)) == strokes
        assert store.put_strokes([json.loads(json.dumps(item)) for item in strokes]) == sha
    assert store.put_strokes([]) is None and store.get_strokes(None) == ()


def test_one_more_stroke_writes_one_small_file(library):
    strokes = [stroke(number) for number in range(200)]
    store.put_strokes(strokes)
    before = names(library)
    sha = store.put_strokes([*strokes, stroke(200)])
    assert names(library) - before == {f'{sha}.2bpaint'}
    whole = sum((library / name).stat().st_size for name in before)
    assert (library / f'{sha}.2bpaint').stat().st_size < whole / 10


def test_a_name_is_the_hash_of_the_text_inside(library):
    store.put_strokes([stroke(number) for number in range(20)])
    for path in library.glob('*.2bpaint'):
        text = zlib.decompress(path.read_bytes())
        assert hashlib.sha256(text).hexdigest() == path.name.partition('.')[0]
        assert cp.canonical(json.loads(text)).encode() == text


def test_a_damaged_or_missing_file_says_so_and_a_good_copy_elsewhere_is_used(library, tmp_path):
    strokes = [stroke(number) for number in range(20)]
    sha = store.put_strokes(strokes)
    target = tmp_path / 'project' / 'a.2byteproj'
    assert store.export_for_save(project(cp.with_strokes(cp.new_layer(64, 64), 'd1', sha, strokes)), target) == []
    path = library / f'{sha}.2bpaint'
    good = path.read_bytes()
    for bad in (good[:-5], b'', good[:40] + b'?' + good[41:], zlib.compress(b'{}')):
        path.write_bytes(bad)
        store.forget()
        with pytest.raises(store.PaintStoreError) as caught:
            store.get_strokes(sha)
        assert caught.value.code == 'corrupt'
    path.unlink()
    store.forget()
    with pytest.raises(store.PaintStoreError) as caught:
        store.get_strokes(sha)
    assert caught.value.code == 'missing' and '找不到' in str(caught.value)
    path.write_bytes(good[:-5])
    store.forget()
    store.adopt_for_open(project(), target)
    assert list(store.get_strokes(sha)) == strokes
    assert path.read_bytes() == good                               # and the library's copy is whole again


def test_a_huge_unpacked_size_is_refused(library, monkeypatch):
    monkeypatch.setattr(store, 'MAX_FILE', 1000)
    sha = store._write(b'0' * 5000, store.SUFFIX)
    with pytest.raises(store.PaintStoreError):
        store._load(sha)


def test_a_project_carries_its_strokes_to_another_computer(library, tmp_path, monkeypatch):
    """M3-8: saving, opening elsewhere, and saving on from there."""
    chalk = brush('chalk')
    strokes = [stroke(number, tool='brush', preset=chalk['preset']) if number % 2 else stroke(number) for number in range(40)]
    layer = store.set_strokes(cp.new_layer(640, 360), 'd1', strokes)
    inner = store.set_strokes(cp.new_layer(640, 360), 'd1', [stroke(99)])
    payload = json.loads(json.dumps(project(layer, nested=[inner])))
    assert store.referenced(payload) == {sha_of(layer), sha_of(inner)}
    first = tmp_path / 'one' / 'a.2byteproj'
    assert store.export_for_save(payload, first) == []
    assert store.export_failures(first) == ()
    assert f"{chalk['preset']}.myb" in names(first.parent / 'paints')

    other = tmp_path / 'other-library'
    monkeypatch.setattr(store, 'library_root', lambda: other)
    store.forget()
    store.adopt_for_open(payload, first)
    second = tmp_path / 'two' / 'b.2byteproj'
    shutil.rmtree(first.parent)                                    # the disk it came on is gone
    store.forget()
    assert list(store.get_strokes(sha_of(layer))) == strokes
    assert store.export_for_save(payload, second) == []
    assert names(second.parent / 'paints') == names(other)


def test_backups_and_recovery_points_share_the_projects_folder(library, tmp_path):
    layer = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1)])
    for path in ('p/backup/a.previous.2byteproj', 'p/autosave/' + '0' * 24 + '.2byteproj', 'p/a.2byteproj'):
        store.export_for_save(project(layer), tmp_path / path)
    assert names(tmp_path / 'p') == {'paints'}


def test_what_cannot_be_copied_is_reported_and_tried_again(library, tmp_path):
    layer = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1)])
    gone = cp.with_strokes(cp.new_layer(64, 64), 'd1', 'c' * 64, [stroke(2)])
    target = tmp_path / 'p' / 'a.2byteproj'
    assert store.export_for_save(project(gone, layer), target) == ['c' * 64] == list(store.export_failures(target))
    assert f'{sha_of(layer)}.2bpaint' in names(target.parent / 'paints')
    assert store.export_for_save(project(layer), target) == [] == list(store.export_failures(target))


def test_a_damaged_library_never_overwrites_the_projects_good_copy(library, tmp_path):
    layer = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1)])
    target = tmp_path / 'p' / 'a.2byteproj'
    assert store.export_for_save(project(layer), target) == []
    name = f'{sha_of(layer)}.2bpaint'
    good = (library / name).read_bytes()
    (library / name).write_bytes(good[:-9])
    assert store.export_for_save(project(layer), target) == []
    assert (target.parent / 'paints' / name).read_bytes() == good
    assert store.export_for_save(project(layer), tmp_path / 'q' / 'a.2byteproj') == [sha_of(layer)]


def test_undo_history_keeps_its_drawings(library, tmp_path, monkeypatch):
    """What only an undo step names goes along too, and comes back from the project's folder."""
    from twobyteasr.projects import edit_journal
    old = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1)])
    new = store.set_strokes(old, 'd1', [stroke(1), stroke(2)])
    monkeypatch.setattr(edit_journal, 'texts_mentioning',
                        lambda journal, word: [text for text in journal if word in text])
    journal = [json.dumps({'contentLayer': old}), json.dumps({'other': 'd' * 64}), json.dumps({'contentLayer': new, 'x': 'e' * 64})]
    target = tmp_path / 'p' / 'a.2byteproj'
    assert store.export_for_save(project(), target, journal) == []
    shas = {sha_of(old), sha_of(new)}
    assert names(target.parent / 'paints') == {f'{sha}.2bpaint' for sha in shas}
    shutil.rmtree(library)
    store.forget()
    store.adopt_for_open(project(), target, journal)
    assert names(library) == {f'{sha}.2bpaint' for sha in shas}


def test_a_real_undo_history_names_the_drawings(library):
    """The history's own text of a clip has the word and the names looked for."""
    from twobyteasr.projects.edit_journal import searchable
    layer = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1)])
    text = searchable({'after': {'effects': {'contentLayer': layer}}})
    assert cp.ENGINE.partition('@')[0] in text and sha_of(layer) in store._HEX_RUN.findall(text)


def test_an_undo_step_does_not_grow_with_the_stroke(library):
    """M3-8: the clip's value has the strokes' name and nothing of their length."""
    short = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1, 3)])
    long = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1, 5000)])
    assert len(cp.canonical(short)) == len(cp.canonical(long)) < 400
    assert store.set_strokes(long, 'd1', store.get_strokes(sha_of(short))) == short


def test_nothing_here_deletes():
    source = Path(store.__file__).read_text(encoding='utf-8')
    assert not any(word in source for word in ('unlink(', 'rmtree(', 'os.remove(', '.rmdir('))


def test_change_strokes_and_fps_keep_the_summary_right(library):
    layer = store.set_strokes(cp.new_layer(64, 64), 'd1', [stroke(1), stroke(2)])
    layer = store.change_strokes(layer, 'd1', ['s2'], duration='single_frame', t0=0.)
    (entry,) = layer['doc']['drawings']
    assert entry['count'] == 2 and entry['end_ms'] == pytest.approx(1000 / 12)
    assert store.set_fps(layer, 24)['doc']['drawings'][0]['end_ms'] == pytest.approx(1000 / 24)
    layer = store.add_stroke(layer, 'd1', stroke(3, duration='write_on', t0=1000.))
    assert [item['id'] for item in store.get_strokes(sha_of(layer))] == ['s1', 's2', 's3']
    assert layer == cp.clean(layer)


# ---------------------------------------------------------------- with the kernel

@pytest.fixture
def kernel():
    loaded = gpu_engine.module()
    if loaded is None:
        pytest.skip('the engine module is not built')
    if not hasattr(loaded, 'render_paint'):
        pytest.fail('twobyte_gpu has no render_paint: rebuild it, python -X utf8 scripts/build_native_engine.py')
    return loaded


def wave(count=60):
    return [(40 + index * 4., 90 + 40 * math.sin(index / 9), .2 + .6 * index / count, 5., 0., 0., 1000. + index * 8)
            for index in range(count)]


def test_bundled_brushes_load_and_the_index_matches_the_files(kernel):
    brushes = store.bundled_brushes()
    assert 10 <= sum(entry['tool'] == 'brush' and not entry['smudge'] for entry in brushes) <= 14
    assert len({entry['name'] for entry in brushes}) == len({entry['id'] for entry in brushes}) == len(brushes)
    files = {path.stem for path in store._brushes_folder().glob('*.myb')}
    assert files == {entry['id'] for entry in store._every_bundled_brush() if entry['tool'] == 'brush'}
    assert (len(brushes) == len(store._every_bundled_brush())) is store.can('smudge')
    for entry in brushes:
        start = {key: entry[key] for key in ('tool', 'preset', 'size', 'blend', 'ink') if entry[key]}
        live = store.begin_stroke(cp.new_layer(400, 200), 0, start)
        live.add(wave())
        assert live.finish()[1]['preset'] == entry['preset']


def test_pen_down_move_up_gives_the_stored_picture(kernel):
    for name in ('pen', 'brush-pen', 'chalk', 'watercolor', 'eraser'):
        entry = brush(name)
        layer = store.set_strokes(cp.new_layer(400, 200), 'd1', [stroke(1, 60, size=70.)])
        start = dict(tool=entry['tool'], preset=entry['preset'], size=entry['size'] * 2, blend=entry['blend'], color='#2266cc', seed=5)
        live = store.begin_stroke(layer, 0, start, layout='bgra_straight')
        before = bytes(live.picture)
        boxes = [live.add(wave()[at:at + 4]) for at in range(0, 60, 4)]
        _box, new = live.finish()
        assert any(boxes) and bytes(live.picture) != before
        layer = store.add_stroke(layer, 'd1', new)
        store.forget()
        drawn = kernel.render_paint(store.describe(layer, 0), 400, 200)
        assert bytes(drawn) == bytes(live.picture), name


def test_undoing_is_naming_the_old_drawing(kernel):
    first = store.set_strokes(cp.new_layer(400, 200), 'd1', [stroke(1)])
    second = store.add_stroke(first, 'd1', stroke(2, color='#ff0000'))
    pictures = [bytes(kernel.render_paint(store.describe(layer, 0), 400, 200)) for layer in (first, second, first)]
    assert pictures[0] == pictures[2] != pictures[1]


def test_onion_skin_is_a_picture_of_its_own(kernel):
    layer = cp.new_layer(400, 200)
    for _ in range(3):
        layer, _id = cp.add_drawing(layer)
    for number in range(1, 5):
        layer = store.set_strokes(layer, f'd{number}', [stroke(number * 30, color='#000000')])
    layer = cp.with_sheet(layer, [(f'd{number}', 1) for number in range(1, 5)])
    text = store.describe(layer, 100)
    assert 'skins' not in text and len(json.loads(text)['strokes']) == 1
    assert len(json.loads(store.describe_onion(layer, 100))['skins']) == 3
    skin = store.onion_picture(layer, 100, 400, 200)
    assert skin.layout == 'bgra_premul' and any(bytes(skin))
    assert store.onion_picture(cp.new_layer(400, 200), 0, 400, 200) is None
    with pytest.raises(ValueError, match='skins'):
        kernel.render_paint(store.describe_onion(layer, 100), 400, 200)


def test_what_is_no_usable_brush_cannot_be_imported(kernel, library):
    text = json.dumps({'version': 3, 'settings': {'smudge': {'base_value': 1, 'inputs': {}}}})
    if not store.can('smudge'):                 # a kernel from before M4
        with pytest.raises(ValueError, match='smudge'):
            store.import_brush(text)
    with pytest.raises(ValueError):
        store.import_brush('[]')
    assert not names(library)
    plain = json.dumps({'version': 3, 'comment': 'x', 'settings': {'radius_logarithmic': {'base_value': 2, 'inputs': {}}}})
    sha = store.import_brush(plain)
    assert store.import_brush(plain.replace(' ', '\r\n')) == sha and names(library) == {f'{sha}.myb'}
