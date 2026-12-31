"""Paint layers in a project and in the picture outputs (2026-12-11, M3): the wiring around ``paint_store``.

Saving, the Studio's own save, autosave, recovery points, undo history, nested sequences, another computer,
a copy in another project; and the generator, the drawn picture in every output, held drawings drawn once.
"""
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image  # noqa: E402

from tests.layer_parity import FILM_PAINTERS, all_painters, assert_same, clip, graph_of, write_movie  # noqa: E402
from twobyteasr.playback import content_layer, paint_store as store  # noqa: E402
from twobyteasr.timeline import content_paint as cp  # noqa: E402
from .studio_layers import save_page  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def machine(tmp_path, monkeypatch):
    """Calls give a computer of its own: its studio data folder, nothing in memory."""
    def switch(name):
        root = tmp_path / name
        monkeypatch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda base=None: root)
        store.forget()
        return root
    switch('first-computer')
    yield switch
    store.forget()
    content_layer.forget()


def stroke(number, count=30, **over):
    samples = [[index * 320, 1920 + number * 640, 700, 0, 0, 0, 8 if index else 0] for index in range(count)]
    return cp.clean_stroke(dict(dict(id=f's{number}', seed=number, color='#ff2010', samples=samples), **over))


def painted(*numbers, size=(160, 120), **over):
    return store.set_strokes(cp.new_layer(*size), 'd1', [stroke(number, **over) for number in numbers])


def sha_of(layer):
    return layer['doc']['drawings'][0]['strokes']


def project_of(tmp_path, layer=None, name='picture'):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    picture = tmp_path / f'{name}.png'
    Image.new('RGBA', (64, 48), (0, 0, 0, 0)).save(picture)
    project = SubtitleProject(media=StudioMedia(str(picture), picture.name, 1000, name, width=64, height=48),
                              cues=[StudioCue('cue', 0, 900, '画笔')])
    project.validate()
    if layer is not None:
        put(project, layer)
    return project


def first_clip(project):
    return project.video_tracks[0].clips[0]


def put(project, layer):
    item = first_clip(project)
    item.effects = dict(item.effects, **{cp.KEY: layer})


def saved(folder):
    return {path.name.partition('.')[0] for path in (folder / 'paints').glob('*.2bpaint')}


@pytest.fixture
def page(tmp_path, monkeypatch):
    from .studio_layers import studio
    with studio(tmp_path, monkeypatch) as page:
        yield page


def push(page, value):
    from twobyteasr.studio.video_keyframe_editor import property_command
    track = page.project.video_tracks[0]
    before = track.clips[0].effects.get(cp.KEY)
    page.undo_stack.push(property_command(page.project, track.id, track.clips[0].id, cp.KEY, before, value, '画一笔'))


def test_saving_opening_elsewhere_and_saving_on(tmp_path, machine):
    from twobyteasr.projects.studio_project import load_project, save_project
    layer = painted(*range(1, 20))
    path = save_project(project_of(tmp_path, layer), tmp_path / 'one' / 'p.2byteproj')
    machine('second-computer')
    opened = load_project(path)
    second = save_project(opened, tmp_path / 'two' / 'p.2byteproj')
    shutil.rmtree(path.parent)
    machine('third-computer')
    again = cp.layer_of(first_clip(load_project(second)).effects)
    assert again == layer and len(store.get_strokes(sha_of(again))) == 19
    assert '"samples"' not in second.read_text(encoding='utf-8')            # the project file has names only


def test_the_studios_save_and_recovery_points_carry_strokes(tmp_path, machine):
    from twobyteasr.projects.studio_project import load_project, save_autosave, save_autosave_revision, save_project, save_project_revision
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    layer = painted(1)
    project = project_of(tmp_path, layer)
    folder = tmp_path / 'formal'
    for compact in (False, True):
        path, _phases = save_project_revision(StudioRevisionStore(project).refresh_persistence(1, deep=True),
                                              folder / 'p.2byteproj', compact=compact)
        assert saved(folder) == {sha_of(layer)}
        shutil.rmtree(folder / 'paints')
    (folder / 'autosave').mkdir(exist_ok=True)
    points = [save_autosave(project, path)]
    assert points[0].parent == folder / 'autosave' and saved(folder) == {sha_of(layer)}
    shutil.rmtree(folder / 'paints')
    points.append(save_autosave_revision(StudioRevisionStore(project).refresh_persistence(2, deep=True), path, session_id='s1')[0])
    assert saved(folder) == {sha_of(layer)}
    for number, point in enumerate(points):
        machine(f'computer-{number}')
        assert len(store.get_strokes(sha_of(cp.layer_of(first_clip(load_project(point)).effects)))) == 1
    unsaved = save_autosave(project, None)                                   # no folder yet: the library has it
    assert load_project(unsaved) and not (unsaved.parent / 'paints').exists()


def test_a_paint_layer_inside_a_nest_travels(tmp_path, machine):
    from twobyteasr.projects.studio_project import save_autosave_revision, save_project
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    layer, project = painted(1), project_of(tmp_path)
    inner = asdict(project.video_tracks[0])
    inner['clips'][0]['effects'][cp.KEY] = layer
    project.studio_state['nestedSequences'] = {'nest-1': {'version': 1, 'id': 'nest-1', 'name': '嵌套序列 1', 'video_tracks': [inner]}}
    folder = tmp_path / 'nested'
    path = save_project(project, folder / 'p.2byteproj')
    assert saved(folder) == {sha_of(layer)}
    shutil.rmtree(folder / 'paints')
    (folder / 'autosave').mkdir()
    save_autosave_revision(StudioRevisionStore(project).refresh_persistence(2, deep=True), path, session_id='s1')
    assert saved(folder) == {sha_of(layer)}


def test_undo_swaps_the_name_and_every_step_travels(page, tmp_path, machine):
    """M3-8: the journal has names, not strokes; undo after opening elsewhere finds the older drawing."""
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.studio.history_drawer_ui import journal
    short, long = painted(1, count=3), painted(1, 2, count=4000)
    push(page, short)
    first = journal(page.project)
    size = len(json.dumps(list(first['nodes'][first['head']]['delta'])))
    push(page, long)
    graph = journal(page.project)
    text = json.dumps(list(graph['nodes'][graph['head']]['delta']))
    assert sha_of(long) in text and 'samples' not in text and len(text) < 2 * size + 1000 < 8000

    def now():
        return next((item.effects[cp.KEY] for track in page.project.video_tracks for item in track.clips if cp.KEY in item.effects), None)
    page.undo_stack.undo()
    assert now() == short
    page.undo_stack.redo()
    assert now() == long
    push(page, None)
    assert now() is None
    path = save_page(page, tmp_path / 'p' / 'p.2byteproj')
    assert {sha_of(short), sha_of(long)} <= saved(path.parent)               # only the history names them
    machine('second-computer')
    load_project(path)
    shutil.rmtree(path.parent)
    store.forget()
    assert len(store.get_strokes(sha_of(short))) == 1 and len(store.get_strokes(sha_of(long))) == 2


def test_a_layer_pasted_into_another_project_brings_its_strokes(tmp_path):
    from twobyteasr.projects.studio_project import save_project
    layer = painted(1, 2)
    save_project(project_of(tmp_path, layer), tmp_path / 'a' / 'a.2byteproj')
    other = project_of(tmp_path, json.loads(json.dumps(layer)), 'other')
    save_project(other, tmp_path / 'b' / 'b.2byteproj')
    assert saved(tmp_path / 'a') == saved(tmp_path / 'b') == {sha_of(layer)}
    # Duplicates share the name until one is drawn on; the other keeps its picture.
    changed = store.add_stroke(layer, 'd1', stroke(3))
    assert sha_of(changed) != sha_of(layer) and len(store.get_strokes(sha_of(layer))) == 2


def test_a_save_that_could_not_copy_is_not_reused(tmp_path):
    from twobyteasr.projects.persistence_queue import puppet_export_incomplete
    from twobyteasr.projects.studio_project import save_project
    layer = painted(1)
    folder = tmp_path / 'p'
    folder.mkdir()
    (folder / 'paints').write_text('a file where the folder goes')
    path = save_project(project_of(tmp_path, layer), folder / 'p.2byteproj')
    assert path.is_file() and puppet_export_incomplete(path)
    (folder / 'paints').unlink()
    save_project(project_of(tmp_path, layer), path)
    assert saved(folder) == {sha_of(layer)} and not puppet_export_incomplete(path)


def test_damaged_and_missing_strokes_do_not_stop_opening(tmp_path, machine, caplog):
    from twobyteasr.projects.studio_project import load_project, save_project
    layer = painted(1)
    path = save_project(project_of(tmp_path, layer), tmp_path / 'p' / 'p.2byteproj')
    file = path.parent / 'paints' / f'{sha_of(layer)}.2bpaint'
    for step in (lambda: file.write_bytes(file.read_bytes()[:20]), file.unlink, lambda: shutil.rmtree(file.parent)):
        step()
        machine(f'computer-{step}'.replace('<', '').replace('>', '').replace(' ', '')[-24:])
        opened = load_project(path)
        assert cp.layer_of(first_clip(opened).effects) == layer
        save_project(opened, tmp_path / 'again' / 'p.2byteproj')
        with pytest.raises(store.PaintStoreError):
            store.get_strokes(sha_of(layer))


def test_a_project_without_paint_layers_never_loads_the_store(tmp_path):
    code = r'''
import sys
from pathlib import Path
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
folder = Path(sys.argv[1])
project = SubtitleProject(media=StudioMedia(str(folder / 'film.png'), 'film.png', 1000, 'plain', width=64, height=48),
                          cues=[StudioCue('cue', 0, 900, 'x')])
project.validate()
project.video_tracks[0].clips[0].effects['contentLayer'] = {'kind': 'shape', 'doc': {}}
load_project(save_project(project, folder / 'plain.2byteproj'))
loaded = sorted(name for name in sys.modules if 'paint_store' in name or 'content_paint' in name or name.startswith('twobyteasr.puppet'))
raise SystemExit(f'loaded: {loaded}' if loaded else 0)
'''
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(tmp_path)], cwd=ROOT, capture_output=True, text=True,
                          env=dict(os.environ, **{'2BYTEASR_USER_DATA_ROOT': str(tmp_path / 'fresh')}), encoding='utf-8', timeout=180)
    assert done.returncode == 0, done.stdout + done.stderr


# ---------------------------------------------------------------- pictures

@pytest.fixture
def kernel():
    loaded = content_layer.module('render_paint')
    if loaded is None:
        pytest.skip('the built twobyte_gpu has no render_paint')
    content_layer.forget()
    return loaded


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('paint-parity')
    blank = folder / 'blank.png'
    Image.new('RGBA', (160, 120), (0, 0, 0, 0)).save(blank)
    return write_movie(folder / 'pattern.mkv'), blank


def test_every_output_shows_the_same_strokes(kernel, media):
    movie, blank = media

    def pictures(layer):
        graph = graph_of(movie, [clip('v'), clip('s', {cp.KEY: layer} if layer else None, dict(scale_x=.5, scale_y=.5), asset_id='s')],
                         pictures={'s': blank})
        return all_painters(graph, 400, FILM_PAINTERS)
    layer = painted(1, 2, 3, size=(160, 120))
    shown, plain = pictures(layer), pictures(None)
    assert_same(shown)
    assert (np.abs(shown['exported'].astype(int) - plain['exported'].astype(int)).sum(-1) > 60).sum() > 100


def test_a_held_drawing_is_drawn_once(kernel, monkeypatch):
    layer = cp.with_sheet(painted(1), [('d1', 3), (None, 2), ('d1', 1)])
    asked, real = [], content_layer._render
    monkeypatch.setattr(content_layer, '_render', lambda kind, layer, ms, *size: asked.append(ms) or real(kind, layer, ms, *size))
    effects = {cp.KEY: layer}
    decoded = (160, 120, bytes(160 * 120 * 4)), dict(source_opaque=True, exclusive_bgra=True)
    pictures = [bytes(content_layer.frame_bytes(decoded, effects, ms)[0][2]) for ms in range(0, 600, 10)]
    assert len(asked) == 3 and len(set(pictures)) == 2
    assert content_layer.moves(effects) and not content_layer.moves({cp.KEY: painted(1)})


def test_the_generator_places_an_empty_paint_layer(tmp_path):
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    QApplication.instance() or QApplication([])
    project, stack = project_of(tmp_path), QUndoStack()
    stack.push(CreateGeneratorCommand(project, GeneratorSpec('paint', width=640, height=360), 0, '', directory=tmp_path))
    (placed,) = [item for track in project.video_tracks for item in track.clips if cp.KEY in item.effects]
    assert cp.layer_of(placed.effects) == cp.new_layer(640, 360)
    assert next(asset for asset in project.media_pool if asset.asset_id == placed.asset_id).display_name == '画笔图层'
    stack.undo()
    assert not any(cp.KEY in item.effects for track in project.video_tracks for item in track.clips)
