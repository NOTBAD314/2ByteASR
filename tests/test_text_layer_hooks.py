"""A text layer (``effects['contentLayer']``, kind ``text``) from its font to the five picture outputs (2026-12-11, M2).

The plumbing (caches, failures, export routes) is the shape layer's and is checked in
``test_content_layer_hooks.py``; here: which font file a name means, the generator and its clip, and, with a
kernel that has ``render_text``, the same picture in every painter and the turn into shapes."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import FILM_PAINTERS, all_painters, assert_same, clip, exported, graph_of, write_movie  # noqa: E402
from twobyteasr.playback import content_layer, text_fonts  # noqa: E402
from twobyteasr.timeline import content_text as ct  # noqa: E402
from twobyteasr.timeline import text_presets as tp  # noqa: E402

PICTURE = 160, 120
FONTS = Path(__file__).resolve().parents[1] / 'assets/fonts'


def needs(call='render_text'):
    if content_layer.module(call) is None:
        pytest.skip(f'the built twobyte_gpu has no {call} yet (python -X utf8 scripts/build_native_engine.py)')
    return content_layer.module(call)


def title(text='兔白', size=48., **doc):
    style = dict(dict(size=size), **doc.pop('style', {}))
    return ct.clean(dict(kind='text', doc=dict(dict(version=1, size=list(PICTURE), text=text, style=style), **doc)))


@pytest.fixture
def own_store(tmp_path, monkeypatch):
    monkeypatch.setattr(text_fonts, 'store', lambda: tmp_path / 'text-fonts')
    text_fonts.forget()
    text_fonts._unpacked.cache_clear()
    yield tmp_path / 'text-fonts'
    text_fonts.forget()
    text_fonts._unpacked.cache_clear()


# ---------------------------------------------------------------- fonts

def test_shipped_fonts_are_found_by_every_name_without_a_path(own_store):
    heavy = text_fonts.face(ct.DEFAULT_FONT)
    assert Path(heavy.file).name == 'SourceHanSansSC-Heavy.otf' and heavy.weight == 900 and not heavy.note
    assert text_fonts.face(ct.clean_font(dict(family='思源黑体', style='Medium'))).weight == 500
    assert text_fonts.face(ct.clean_font(dict(family='猫啃什锦黑'))).family == '猫啃什锦黑'
    assert 'Thin' in text_fonts.face(ct.clean_font(dict(family='思源黑体', style='Thin'))).note
    meta = next(face for face in text_fonts.bundled_faces() if face.family == 'Cubic 11')
    assert text_fonts.font_of(meta)['file'] == '', 'the installation folder stays out of the project'
    assert text_fonts.face(text_fonts.font_of(meta)).key == text_fonts._made(meta).key


def test_a_font_this_machine_lacks_is_replaced_and_said(own_store):
    found = text_fonts.face(ct.clean_font(dict(family='没有这个字体 9f', style='Bold')))
    assert 'Source Han' in found.file.replace('SourceHan', 'Source Han') and '没有这个字体' in found.note
    layer = title(style=dict(font=dict(family='没有这个字体 9f')))
    assert len(text_fonts.notes(layer)) == 1 and layer['doc']['style']['font']['family'] == '没有这个字体 9f'


def test_a_picked_font_is_copied_and_found_again_by_its_file(own_store, tmp_path):
    picked = tmp_path / '下载' / 'some font.ttf'
    picked.parent.mkdir()
    picked.write_bytes((FONTS / 'JetBrainsMono-Regular.ttf').read_bytes())
    font, = text_fonts.import_font(picked)
    picked.unlink()
    assert Path(font['file']).parent == own_store and font['family'] == 'JetBrains Mono'
    found = text_fonts.face(font)
    assert found.file == font['file'] and found.key == f'{font["sha256"]}:0'
    moved = dict(font, file='D:/another computer/text-fonts/' + Path(font['file']).name)
    assert text_fonts.face(moved).key == found.key
    (tmp_path / 'not a font.ttf').write_bytes(b'hello' * 100)
    with pytest.raises(ValueError):
        text_fonts.import_font(tmp_path / 'not a font.ttf')


def test_characters_the_font_lacks_get_a_system_font(own_store):
    plain = text_fonts.fallback_keys(title('兔白 Title 123'))
    assert len(plain) == 2, 'ordinary text needs only Source Han Sans'
    assert text_fonts.fallback(title('a'))[0].weight == 900, 'heavy beside a heavy font'
    if os.name == 'nt' and (Path(os.environ['WINDIR']) / 'Fonts/segoeui.ttf').is_file():
        arabic = text_fonts.fallback(title('مرحبا'))
        assert len(arabic) == 3 and Path(arabic[-1].file).name.lower() == 'segoeui.ttf'


def test_web_fonts_are_unpacked_once(own_store):
    needs('font_to_sfnt')
    smiley = text_fonts.face(ct.clean_font(dict(family='Smiley Sans')))
    assert Path(smiley.file).parent == own_store and not smiley.note
    assert Path(smiley.file).read_bytes()[:4] in (b'OTTO', b'\x00\x01\x00\x00')
    before = os.stat(smiley.file).st_mtime_ns
    text_fonts.forget()
    text_fonts._unpacked.cache_clear()
    assert text_fonts.face(ct.clean_font(dict(family='Smiley Sans'))) == smiley and os.stat(smiley.file).st_mtime_ns == before


# ---------------------------------------------------------------- the generator

def test_the_text_generator_places_a_clip_carrying_words(tmp_path):
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.studio.media_pool_view import asset_kind
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    QApplication.instance() or QApplication([])
    (tmp_path / 'main.mp4').write_bytes(b'x')
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / 'main.mp4'), display_name='main.mp4', duration_ms=30_000,
                                                fingerprint='main', width=640, height=360), cues=[StudioCue('cue', 0, 1_000, '你好')])
    project.validate()
    with pytest.raises(ValueError):
        GeneratorSpec('text', shape='rect')
    stack = QUndoStack()
    stack.push(CreateGeneratorCommand(project, GeneratorSpec('text', width=640, height=360), 2_000, '', directory=tmp_path))
    placed = [item for track in project.video_tracks for item in track.clips if ct.KEY in item.effects]
    assert len(placed) == 1 and ct.layer_of(placed[0].effects)['doc']['size'] == [640., 360.]
    asset = next(a for a in project.media_pool if a.asset_id == placed[0].asset_id)
    assert asset.display_name == '文字图层' and asset_kind(asset) == 'text'
    assert 'shape' not in asset.video_metadata['generator']
    stack.undo()
    assert not any(ct.KEY in item.effects for track in project.video_tracks for item in track.clips)


# ---------------------------------------------------------------- with the kernel

@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('text-parity')
    blank = folder / 'blank.png'
    Image.new('RGBA', PICTURE, (0, 0, 0, 0)).save(blank)
    return write_movie(folder / 'pattern.mkv'), blank


def stacked(media, effects=None, transform=None):
    movie, blank = media
    return graph_of(movie, [clip('v'), clip('s', effects, transform, asset_id='s')], pictures={'s': blank})


@pytest.mark.parametrize('transform', [None, dict(scale_x=.8, scale_y=.8, rotation=-8.)])
def test_every_painter_shows_the_same_title(media, transform):
    needs()
    content_layer.forget()
    look = tp.apply_anim(tp.apply_look(title(), 'variety'), 'rise', 0, 900)
    graph = stacked(media, {ct.KEY: look}, transform)
    pictures = all_painters(graph, 400, FILM_PAINTERS)
    assert_same(pictures)
    plain = exported(stacked(media, None, transform), 400)
    assert (np.abs(pictures['exported'] - plain).sum(-1) > 60).sum() > 300, 'the words are there'


@pytest.mark.parametrize("kind", ["shape", "text"])
def test_painters_keep_ink_to_the_left_of_the_source(media, kind):
    needs()
    if kind == 'shape':
        from twobyteasr.timeline import content_shapes as cs
        layer = cs.clean(dict(kind=kind, doc=dict(size=list(PICTURE), items=[
            dict(paths=[dict(type='ellipse', cx=-16, cy=60, rx=12, ry=14)], fill=dict(on=True, color='#ffffff'))])))
    else:
        layer = title('白', size=22., frame=dict(x=-16, y=60))
    transform = dict(position_x=.85, position_y=.5)
    actual = all_painters(stacked(media, {ct.KEY: layer}, transform), 400, FILM_PAINTERS)
    assert_same(actual)
    plain = exported(stacked(media, None, transform), 400)
    # The original 4:3 layer starts at 408 - 180 = 228. All measured pixels lie outside it.
    assert (np.abs(actual['exported'][:, :225] - plain[:, :225]).sum(-1) > 60).sum() > 200


def test_an_entrance_moves_and_a_missing_glyph_does_not_stop_the_picture(media):
    needs()
    content_layer.forget()
    effects = {ct.KEY: tp.apply_anim(title(), 'fade', 0, 900)}
    early, late = (exported(stacked(media, effects), ms) for ms in (100, 800))
    assert np.abs(early - late).sum() > 10_000
    assert content_layer.moves(effects)
    assert np.abs(exported(stacked(media, {ct.KEY: title('\U000F1234兔')}), 0) - exported(stacked(media), 0)).sum() > 1000


def test_a_title_turned_into_shapes_looks_the_same():
    kernel = needs('outline_text')
    from twobyteasr.timeline import content_shapes as cs
    from twobyteasr.timeline.text_to_shape import convert
    made = ct.styled(title('兔B白g', 44., paint=dict(strokes=[dict(width=3, color='#000000'), dict(width=2, color='#ffd25a')],
                                                   plate=dict(on=True, opacity=1., r=6., pad_x=6, pad_y=2))), 1, 2, dict(color='#ff2010'))
    described = ct.frame_json(made, 0, text_fonts.registered_key, text_fonts.registered_fallback(made))
    layout = json.loads(kernel.layout_text(described))
    plate = made['doc']['paint']['plate']
    x, y, width, height = layout['block']
    box = [x - plate['pad_x'], y - plate['pad_y'], width + 2 * plate['pad_x'], height + 2 * plate['pad_y']]
    shape, lost = convert(made, kernel.outline_text(described), [box])
    assert lost == []
    size = PICTURE[0] * 4, PICTURE[1] * 4
    one = np.frombuffer(kernel.render_text(described, *size, content_layer.LAYOUT), np.uint8).astype(int)
    two = np.frombuffer(kernel.render_shapes(cs.frame_json(shape, 0), *size, content_layer.LAYOUT), np.uint8).astype(int)
    assert np.abs(one - two).mean() <= 1., 'M2-5'


@pytest.mark.parametrize('space', ct.SPACES)
@pytest.mark.parametrize('way', ['lines', 'columns', 'path'])
def test_gradients_survive_becoming_shapes(way, space):
    kernel = needs('outline_text')
    from twobyteasr.timeline import content_shapes as cs
    from twobyteasr.timeline.text_to_shape import convert
    ramp = lambda angle: dict(stops=[[0, '#ff3020', 1], [.4, '#ffe080', 1], [1, '#2050ff', 1]], angle=angle, space=space)
    made = title('兔B白g\n12回', 44., paint=dict(fill=dict(gradient=ramp(90)), strokes=[dict(width=4, gradient=ramp(-30))]))
    if way == 'columns':
        made['doc']['para']['dir'] = 'vertical'
    elif way == 'path':
        width, height = made['doc']['size']
        made['doc']['path'] = dict(source=dict(type='ellipse', cx=width / 2, cy=height / 2, rx=width * .3, ry=height * .3))
    made = ct.clean(made)
    described = ct.frame_json(made, 0, text_fonts.registered_key, text_fonts.registered_fallback(made))
    plain = ct.frame_json(title('兔', 44.), 0, text_fonts.registered_key, text_fonts.registered_fallback(made))
    if 'block' not in json.loads(kernel.outline_text(plain)):
        pytest.skip('the engine module is from before outline_text told the boxes of gradients')
    answer = json.loads(kernel.outline_text(described))
    shape, lost = convert(made, answer)
    assert lost == []
    size = PICTURE[0] * 4, PICTURE[1] * 4
    one = np.frombuffer(kernel.render_text(described, *size, content_layer.LAYOUT), np.uint8).astype(int)
    two = np.frombuffer(kernel.render_shapes(cs.frame_json(shape, 0), *size, content_layer.LAYOUT), np.uint8).astype(int)
    assert one.any() and np.abs(one - two).mean() <= .1, 'the ramps of the two kernels agree'


def test_the_fonts_of_a_films_titles_are_read_before_the_first_one_is_due(monkeypatch):
    needs()
    done = []
    monkeypatch.setattr(text_fonts, '_ready', set())
    monkeypatch.setattr(text_fonts, '_reading', set())
    monkeypatch.setattr(text_fonts, 'prepare', lambda fonts, told=None: bool(done.append(list(fonts))) or True)
    effects = [None, {}, {content_layer.KEY: title()}, {content_layer.KEY: title('同一种字体')}, {content_layer.KEY: {'kind': 'shape'}}]
    assert text_fonts.read_ahead(effects)
    assert [len(fonts) for fonts in done] == [1]                                 # one font, however many titles use it
    text_fonts._reading.update(text_fonts._name(font) for font in done[0])
    assert not text_fonts.read_ahead(effects) and len(done) == 1                 # on its way: no second worker
    text_fonts._ready.update(text_fonts._name(font) for font in done[0])
    text_fonts._reading.clear()
    assert not text_fonts.read_ahead(effects) and not text_fonts.read_ahead([None, {}]) and len(done) == 1
