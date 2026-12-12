"""Text layers as the engine lays them out and draws them: ``twobyte_gpu.render_text``,
``layout_text``, ``outline_text`` and the font functions (crate ``tb-text``).

The tests need the built extension module (``scripts/build_native_engine.py``) and are skipped
with the reason when it is not built. A module that loads but has no ``render_text`` is a build
from before text layers: that fails, it has to be rebuilt. No graphics adapter needed.

Fonts come from ``assets/fonts``. Ligatures, kerning and Arabic need fonts that Windows has and the
repository has not; those tests are skipped where the font is absent.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.playback import gpu_engine

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / 'native' / 'twobyte_engine'
FONTS = ROOT / 'assets' / 'fonts'
SYSTEM_FONTS = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
REBUILD = 'rebuild it: python -X utf8 scripts/build_native_engine.py'

NAMES = ('register_font', 'font_registered', 'font_to_sfnt', 'render_text', 'layout_text', 'outline_text', 'TEXT_VERSION')
CJK = 'SourceHanSansSC-Medium.otf'
HEAVY = 'SourceHanSansSC-Heavy.otf'
MONO = 'JetBrainsMono-Regular.ttf'
WHITE = [1, 1, 1, 1]
BLACK = [0, 0, 0, 1]


@pytest.fixture(scope='module')
def native():
    gpu_engine.shutdown()
    loaded = gpu_engine.module()
    status = gpu_engine.status()
    gpu_engine.shutdown()
    if loaded is None:
        pytest.skip(f"the engine module is not built: {status['error']}")
    missing = [name for name in NAMES if not hasattr(loaded, name)]
    if missing:
        pytest.fail(f"{getattr(loaded, '__file__', 'twobyte_gpu')} has no {', '.join(missing)}: "
                    f'it was built before text layers; {REBUILD}')
    return loaded


@pytest.fixture(scope='module')
def text(native):
    return Engine(native)


def merged(base, changes):
    out = dict(base)
    for key, value in changes.items():
        out[key] = {**out[key], **value} if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


class Engine:
    """The module, with fonts registered under their file names when a frame first needs them."""

    def __init__(self, native):
        self.native = native

    def font(self, name):
        if not self.native.font_registered(name):
            path = FONTS / name if (FONTS / name).is_file() else SYSTEM_FONTS / name
            if not path.is_file():
                pytest.skip(f'no {name} on this machine')
            self.native.register_font(name, path.read_bytes())
        return name

    def frame(self, content, font=CJK, size=60, layer=(600, 200), **changes):
        """White text in the middle of the layer, with ``changes`` laid over the frame."""
        base = {'v': 1, 'size': list(layer), 'text': content, 'style': {'font': self.font(font), 'size': size},
                'para': {'align': 'center'}, 'frame': {'x': layer[0] / 2, 'y': layer[1] / 2, 'valign': 'middle'},
                'paint': {'fill': {'color': WHITE}}}
        return merged(base, changes)

    def draw(self, frame, size=None, layout='rgba_premul'):
        width, height = size or (int(frame['size'][0]), int(frame['size'][1]))
        shapes = self.native.render_text(json.dumps(frame), width, height, layout)
        return np.frombuffer(shapes, np.uint8).reshape(height, width, 4).astype(np.int32)

    def alpha(self, frame, size=None):
        return self.draw(frame, size)[..., 3]

    def layout(self, frame):
        return json.loads(self.native.layout_text(json.dumps(frame)))

    def outline(self, frame):
        return json.loads(self.native.outline_text(json.dumps(frame)))

    def lines(self, frame):
        return [frame['text'][line['start']:line['end']] for line in self.layout(frame)['lines']]


def gaussian(mask, deviation):
    """The blur a deviation stands for, by the book."""
    reach = int(math.ceil(deviation * 4))
    kernel = np.exp(-np.arange(-reach, reach + 1) ** 2 / (2 * deviation ** 2))
    kernel /= kernel.sum()
    rows = np.apply_along_axis(lambda row: np.convolve(row, kernel, 'same'), 1, mask.astype(float))
    return np.apply_along_axis(lambda column: np.convolve(column, kernel, 'same'), 0, rows)


def moved(mask, dx, dy):
    """The mask shifted by whole pixels, with nothing coming in at the edges."""
    out = np.zeros_like(mask)
    height, width = mask.shape
    out[max(dy, 0):height + min(dy, 0), max(dx, 0):width + min(dx, 0)] = \
        mask[max(-dy, 0):height + min(-dy, 0), max(-dx, 0):width + min(-dx, 0)]
    return out


# ---- what the module offers ------------------------------------------------------------------

def test_the_module_says_which_text_frames_it_reads(native):
    assert native.TEXT_VERSION == '1'


def test_a_text_frame_is_the_same_kind_of_buffer_as_a_shape_frame(native, text):
    frame = json.dumps(text.frame('帧'))
    picture = native.render_text(frame, 64, 48)
    assert isinstance(picture, native.ShapeFrame)
    assert (picture.width, picture.height, picture.stride, picture.layout) == (64, 48, 256, 'bgra_straight')
    assert memoryview(picture).readonly and len(picture) == 64 * 48 * 4


def test_both_layouts_show_the_same_picture(text):
    frame = text.frame('色', paint={'fill': {'color': [1, 0.5, 0, 0.5]}})
    straight, premultiplied = text.draw(frame, layout='bgra_straight'), text.draw(frame)
    assert (straight[..., 3] == premultiplied[..., 3]).all()
    inside = premultiplied[..., 3] == 128
    assert inside.sum() > 500
    assert (straight[inside] == [0, 128, 255, 128]).all() and (premultiplied[inside] == [128, 64, 0, 128]).all()


def test_a_bigger_picture_is_the_same_layer_in_more_detail(text):
    frame = text.frame('放大', paint={'strokes': [{'width': 6, 'paint': {'color': BLACK}}],
                                      'shadow': {'color': BLACK, 'dx': 10, 'dy': 10, 'blur': 10}})
    small, big = text.alpha(frame), text.alpha(frame, (1800, 600))
    reduced = big.reshape(200, 3, 600, 3).mean(axis=(1, 3))
    # The rasteriser samples a pixel in four rows, so an edge may be off by one of them.
    assert abs(reduced - small).mean() < 0.1 and abs(reduced - small).max() <= 64


# ---- fonts -----------------------------------------------------------------------------------

def sfnt_tables(data):
    count = struct.unpack('>H', data[4:6])[0]
    tables = {}
    for at in range(12, 12 + 16 * count, 16):
        tag, _, offset, length = struct.unpack('>4sIII', data[at:at + 16])
        tables[tag] = data[offset:offset + length]
    # The checksum of the whole file changes with the order of the tables.
    tables[b'head'] = tables[b'head'][:8] + bytes(4) + tables[b'head'][12:]
    return data[:4], tables


def as_woff(data):
    """A WOFF file of a TTF, every table deflated if that helps (W3C WOFF File Format 1.0)."""
    flavor, tables = sfnt_tables(data)
    directory, body = b'', b''
    start = 44 + 20 * len(tables)
    for tag, table in sorted(tables.items()):
        packed = zlib.compress(table)
        packed = packed if len(packed) < len(table) else table
        directory += struct.pack('>4sIIII', tag, start + len(body), len(packed), len(table), 0)
        body += packed + b'\0' * (-len(packed) % 4)
    size = 12 + 16 * len(tables) + sum((len(table) + 3) & ~3 for table in tables.values())
    header = struct.pack('>4s4sIHHIHHIIIII', b'wOFF', flavor, start + len(body), len(tables), 0, size, 1, 0, 0, 0, 0, 0, 0)
    return header + directory + body


def as_collection(fonts):
    """A TTC of some fonts that share nothing."""
    header = 12 + 4 * len(fonts)
    offsets, body = [], b''
    for data in fonts:
        base = header + len(body)
        offsets.append(base)
        count = struct.unpack('>H', data[4:6])[0]
        directory = data[:12]
        for at in range(12, 12 + 16 * count, 16):
            tag, checksum, offset, length = struct.unpack('>4sIII', data[at:at + 16])
            directory += struct.pack('>4sIII', tag, checksum, offset + base, length)
        body += directory + data[12 + 16 * count:]
        body += b'\0' * (-len(body) % 4)
    return struct.pack('>4sII', b'ttcf', 0x00010000, len(fonts)) + struct.pack(f'>{len(fonts)}I', *offsets) + body


def test_registering_describes_the_font_and_a_taken_key_keeps_its_font(native):
    mono, cjk = (FONTS / MONO).read_bytes(), (FONTS / CJK).read_bytes()
    assert not native.font_registered('kept')
    described = json.loads(native.register_font('kept', mono))
    assert described == {'family': 'JetBrains Mono', 'style': 'Regular', 'upem': 1000, 'weight': 400, 'axes': []}
    assert native.font_registered('kept')
    assert json.loads(native.register_font('kept', cjk)) == described


def test_every_font_format_draws_the_same_glyphs(native, text):
    mono, cjk = (FONTS / MONO).read_bytes(), (FONTS / CJK).read_bytes()
    woff = as_woff(mono)
    unpacked = native.font_to_sfnt(woff)
    assert len(woff) < len(mono) and sfnt_tables(unpacked) == sfnt_tables(mono)
    assert native.font_to_sfnt(mono) == mono and native.font_to_sfnt(cjk) == cjk
    native.register_font('mono woff', woff)
    native.register_font('mono unpacked', unpacked)
    collection = as_collection([cjk, mono])
    assert json.loads(native.register_font('collection 0', collection))['family'] == 'Source Han Sans SC'
    assert json.loads(native.register_font('collection 1', collection, 1))['family'] == 'JetBrains Mono'

    def picture(key, content):
        frame = text.frame(content)
        frame['style']['font'] = key
        return text.draw(frame)

    expected = picture(text.font(MONO), 'Tabs & 0123')
    for key in ('mono woff', 'mono unpacked', 'collection 1'):
        assert (picture(key, 'Tabs & 0123') == expected).all(), key
    assert (picture('collection 0', '永字') == picture(text.font(CJK), '永字')).all()
    assert (picture('collection 0', 'Tabs') != picture('collection 1', 'Tabs')).any()


def test_a_woff2_font_draws_as_its_original(native, text):
    packed = (FONTS / 'SourceHanSansSC-Medium.woff2').read_bytes()
    unpacked = native.font_to_sfnt(packed)
    assert unpacked[:4] == b'OTTO'
    for key, data in (('woff2', packed), ('woff2 unpacked', unpacked)):
        native.register_font(key, data)
        frame = text.frame('永字八法')
        expected = text.draw(frame)
        frame['style']['font'] = key
        assert (text.draw(frame) == expected).all(), key
    # TrueType outlines are stored in another form in WOFF2 and are put together again.
    smiley = native.font_to_sfnt((FONTS / 'SmileySans-Oblique.woff2').read_bytes())
    assert smiley[:4] == b'\0\1\0\0' and {b'glyf', b'loca', b'hmtx'} <= set(sfnt_tables(smiley)[1])


def test_the_system_collection_gives_the_face_asked_for(native):
    path = SYSTEM_FONTS / 'msyh.ttc'
    if not path.is_file():
        pytest.skip('no msyh.ttc on this machine')
    data = path.read_bytes()
    assert json.loads(native.register_font('yahei', data, 0))['family'] == 'Microsoft YaHei'
    assert json.loads(native.register_font('yahei ui', data, 1))['family'] == 'Microsoft YaHei UI'
    with pytest.raises(ValueError, match=r'index: the file has 2 font\(s\), found index 2'):
        native.register_font('yahei 2', data, 2)


@pytest.mark.parametrize('make, words', [
    (lambda mono: b'', 'not a TrueType'),
    (lambda mono: b'<html>not found</html>', 'not a TrueType'),
    (lambda mono: mono[:200], 'no outlines'),
    (lambda mono: as_woff(mono)[:5000], 'broken WOFF font'),
    (lambda mono: (FONTS / 'SmileySans-Oblique.woff2').read_bytes()[:90000], 'broken WOFF2 font'),
], ids=['nothing', 'a page', 'a cut font', 'a cut WOFF', 'a cut WOFF2'])
def test_bytes_that_are_no_font_are_a_value_error(native, make, words):
    with pytest.raises(ValueError, match='^invalid font: .*' + words):
        native.register_font('broken', make((FONTS / MONO).read_bytes()))
    assert not native.font_registered('broken')


def test_font_arguments_are_checked(native):
    mono = (FONTS / MONO).read_bytes()
    for index in (-1, 1):
        with pytest.raises(ValueError, match='index'):
            native.register_font('no such face', mono, index)
    with pytest.raises(ValueError, match='key'):
        native.register_font('', mono)
    with pytest.raises(TypeError):
        native.register_font('a path', str(FONTS / MONO))
    with pytest.raises(ValueError, match='^invalid font: '):
        native.font_to_sfnt(b'wOF2 and then nothing')


def test_a_variable_font_takes_its_axes(native, text):
    name = text.font('bahnschrift.ttf')
    described = json.loads(native.register_font(name, b''))
    assert {'tag': 'wght', 'min': 300, 'default': 400, 'max': 700} in described['axes']

    def ink(axes):
        return text.alpha(text.frame('Weight', name, style={'axes': axes})).sum()

    assert ink({'wght': 300}) < 0.9 * ink({}) and ink({'wght': 700}) > 1.2 * ink({})
    assert ink({'wght': 400}) == ink({}) and ink({'wght': 9000}) == ink({'wght': 700})
    widths = [text.layout(text.frame('Width', name, style={'axes': {'wdth': wdth}}))['block'][2] for wdth in (75, 100)]
    assert widths[0] < 0.85 * widths[1]


def test_a_missing_glyph_comes_from_the_fallback_fonts_and_is_reported_without_one(text):
    frame = text.frame('a中b文中', MONO)
    assert text.layout(frame)['missing'] == ['中', '文']
    assert text.alpha(frame).any()
    assert text.layout({**frame, 'fallback': [text.font(CJK)]})['missing'] == []
    # Only what is missing changes font: the letters keep their advance.
    plain = {c['start']: c['w'] for c in text.layout(frame)['clusters']}
    filled = {c['start']: c['w'] for c in text.layout({**frame, 'fallback': [CJK]})['clusters']}
    assert plain[0] == filled[0] == plain[2] == filled[2] and filled[1] == 60


# ---- the same frame, the same bytes ----------------------------------------------------------

def busy_frame(text):
    return text.frame(
        '标题 Title fi\n第二行「动画」', HEAVY, 70, fallback=[text.font(MONO)],
        spans=[{'start': 3, 'end': 8, 'font': text.font(MONO), 'color': [1, 0.8, 0, 1]}],
        paint={'strokes': [{'width': 5, 'paint': {'color': [0, 0, 0.2, 1]}}, {'width': 4, 'paint': {'color': [1, 0, 0, 0.5]}}],
               'shadow': {'color': [0, 0, 0, 0.8], 'dx': 5, 'dy': 7, 'blur': 13}, 'glow': {'color': [0, 1, 1, 1], 'blur': 9, 'spread': 2}},
        animators=[{'range': {'shape': 'ramp_up', 'end': 70, 'random': True, 'seed': 3}, 'wiggle': {'time': 1.3, 'seed': 4},
                    'props': {'x': 5, 'y': 20, 'rotation': 25, 'scale_x': 0.6, 'opacity': 0.3, 'tracking': 40, 'color': [0, 1, 0, 1]}}])


def test_the_same_frame_gives_the_same_bytes_in_turn_and_from_several_threads(native, text):
    frame = json.dumps(busy_frame(text))

    def outcome():
        return bytes(native.render_text(frame, 600, 200)), native.layout_text(frame), native.outline_text(frame)

    expected = outcome()
    assert outcome() == expected
    results, others = [], [json.dumps(text.frame(f'另一帧 {number}', size=30 + number)) for number in range(60)]

    def work():
        for other in others:
            native.render_text(other, 300, 100)
        results.append(outcome())

    threads = [threading.Thread(target=work) for _ in range(6)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert len(results) == 6 and all(result == expected for result in results)


ORDER_SCRIPT = '''
import hashlib, importlib.util, json, pathlib, sys
job = json.loads(sys.stdin.read())
spec = importlib.util.spec_from_file_location('twobyte_gpu', job['module'])
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
for key, path in job['fonts']:
    native.register_font(key, pathlib.Path(path).read_bytes())
for frame in job['first']:
    native.render_text(frame, 600, 200)
digest = hashlib.sha256(bytes(native.render_text(job['frame'], 600, 200)))
digest.update(native.layout_text(job['frame']).encode())
print(digest.hexdigest())
'''


def test_registration_order_and_earlier_frames_do_not_matter(native, text):
    frame = json.dumps(busy_frame(text))
    expected = hashlib.sha256(bytes(native.render_text(frame, 600, 200)))
    expected.update(native.layout_text(frame).encode())
    fonts = [[key, str(FONTS / key)] for key in (HEAVY, MONO, CJK, 'Cubic11.ttf')]
    # The same bytes under another key share their tables with the first.
    again = [['again ' + key, path] for key, path in fonts]
    others = [json.dumps({**text.frame('标题 fi', size=size), 'style': {'font': 'again ' + CJK, 'size': size}}) for size in (20, 70)]
    digests = []
    for order, first in ((fonts[:2], []), (fonts[::-1] + again, others), (again + fonts, others * 30)):
        job = {'module': native.__file__, 'fonts': order, 'first': first, 'frame': frame}
        run = subprocess.run([sys.executable, '-c', ORDER_SCRIPT], input=json.dumps(job), text=True, capture_output=True, timeout=60)
        assert run.returncode == 0, run.stderr
        digests.append(run.stdout.strip())
    assert digests == [expected.hexdigest()] * 3


def test_the_interpreter_lock_is_released_while_drawing(native, text):
    frame = json.dumps(text.frame('放开解释器锁', HEAVY, 700, layer=(4096, 2048), paint={
        'strokes': [{'width': 30, 'paint': {'color': BLACK}}], 'shadow': {'color': BLACK, 'blur': 60}}))
    beats, stop = [], threading.Event()

    def beat():
        while not stop.is_set():
            beats.append(time.perf_counter())
            time.sleep(0.001)

    ticker = threading.Thread(target=beat)
    ticker.start()
    time.sleep(0.02)
    start = time.perf_counter()
    for _ in range(3):
        native.render_text(frame, 4096, 2048)
    end = time.perf_counter()
    stop.set()
    ticker.join()
    during = [beat for beat in beats if start < beat < end]
    assert len(during) >= 3, f'{len(during)} beats in {(end - start) * 1000:.0f} ms'


# ---- shaping ---------------------------------------------------------------------------------

def drop(**range_changes):
    """Moves characters far down, off the line, without changing anything else."""
    return [{'range': range_changes, 'props': {'y': 90}}]


@pytest.mark.parametrize('font, content, ligature', [
    ('calibri.ttf', 'fi AVATAR To fi', (0, 2)),
    ('times.ttf', 'AVATAR To Wave', None),
    ('segoeui.ttf', 'AVATAR To Wave', None),
    ('arial.ttf', 'السلام عليكم', (3, 5)),
    (CJK, 'fi 中文 fi', (0, 2)),
])
def test_shaping_stays_as_it_is_under_a_per_character_animation(text, font, content, ligature):
    """Ligatures, kerning and joined letters are settled before the glyphs move."""
    frame = text.frame(content, font, layer=(600, 300), frame={'y': 60})
    clusters = text.layout(frame)['clusters']
    if ligature:
        assert ligature in [(cluster['start'], cluster['end']) for cluster in clusters]
    still = text.draw(frame)
    untouched = {**frame, 'animators': drop(start=100, end=100)}
    assert (text.draw(untouched) == still).all()
    # A part of the characters drops: those that stay and those that drop make up the still line.
    half = len(content) // 2
    animated = text.draw({**frame, 'animators': drop(units='index', start=0, end=half)})
    stayed, dropped = animated[10:100], animated[100:190]
    assert stayed.any() and dropped.any() and not still[100:].any()
    # Two edges in one pixel add up where they used to cover each other.
    assert abs(stayed + dropped - still[10:100]).mean() < 0.02


def test_a_ligature_is_one_cluster_that_moves_as_a_whole(text):
    frame = text.frame('fi', 'calibri.ttf', 100, layer=(400, 400), frame={'y': 100})
    layout = text.layout(frame)
    assert [(c['start'], c['end']) for c in layout['clusters']] == [(0, 2)]
    still = text.alpha(frame)
    # The whole ligature follows its first character, whatever the second one is told.
    first = text.alpha({**frame, 'animators': [{'range': {'units': 'index', 'start': 0, 'end': 1}, 'props': {'y': 150}}]})
    second = text.alpha({**frame, 'animators': [{'range': {'units': 'index', 'start': 1, 'end': 2}, 'props': {'y': 150}}]})
    assert (first == moved(still, 0, 150)).all() and (second == still).all()
    # Switched off, it is two letters.
    apart = text.layout({**frame, 'style': {**frame['style'], 'features': {'liga': 0}}})
    assert [(c['start'], c['end']) for c in apart['clusters']] == [(0, 1), (1, 2)]


def test_kerning_is_kept_and_can_be_switched_off(text):
    def width(content, **style):
        return text.layout(text.frame(content, 'calibri.ttf', style=style))['block'][2]

    assert width('AV') < width('A') + width('V') - 1
    assert width('AV', features={'kern': 0}) == pytest.approx(width('A') + width('V'), abs=1e-3)


def test_right_to_left_text_runs_from_the_right(text):
    content = 'abc אבג 12'
    layout = text.layout(text.frame(content, 'arial.ttf'))
    x = {cluster['start']: cluster['x'] for cluster in layout['clusters']}
    assert x[0] < x[1] < x[2] < x[8] < x[9] < x[6] < x[5] < x[4]
    assert {c['start'] for c in layout['clusters'] if c['rtl']} >= {4, 5, 6}
    assert not any(c['rtl'] for c in layout['clusters'] if c['start'] < 3)


def test_positions_count_code_points(text):
    content = '𠮷a\u0301b'  # a character beyond 16 bits, a letter with an accent on it, a letter
    frame = text.frame(content, spans=[{'start': 3, 'end': 4, 'color': [1, 0, 0, 1]}])
    layout = text.layout(frame)
    assert [(c['start'], c['end']) for c in layout['clusters']] == [(0, 1), (1, 3), (3, 4)]
    last = layout['clusters'][-1]
    picture = text.draw(frame)
    columns = picture[:, math.ceil(last['x']) + 2:]
    assert (columns[..., 1] == 0).all() and columns[..., 0].any() and (picture[:, :math.floor(last['x'])][..., 1] > 0).any()


# ---- lines -----------------------------------------------------------------------------------

NOT_FIRST = '」』】》）〕〉！？，。、；：'
NOT_LAST = '「『【《（〔〈'


def boxed(text, content, width, kinsoku='strict', **para):
    return text.frame(content, size=20, layer=(1000, 1000), para={'align': 'start', 'kinsoku': kinsoku, **para},
                      frame={'x': 0, 'y': 0, 'w': width, 'valign': 'top'})


@pytest.mark.parametrize('kinsoku', ['strict', 'normal', 'off'])
@pytest.mark.parametrize('mark', NOT_FIRST + NOT_LAST)
def test_marks_do_not_start_or_end_a_line_where_they_must_not(text, mark, kinsoku):
    """Every mark at every place around the end of a line."""
    broken = 0
    for at in range(1, 9):
        content = '字' * at + mark + '字' * (10 - at)
        lines = text.lines(boxed(text, content, 101, kinsoku, squeeze=False))
        assert ''.join(lines) == content and len(lines) > 1
        broken += any(line[0] == mark for line in lines[1:]) if mark in NOT_FIRST else any(line[-1] == mark for line in lines[:-1])
    assert (broken > 0) == (kinsoku == 'off')


def test_loose_lets_a_few_marks_start_a_line_that_strict_does_not(text):
    for mark, allowed in (('！', True), ('：', True), ('。', False), ('」', False)):
        lines = text.lines(boxed(text, '字字字字字' + mark + '字字', 101, 'loose'))
        assert (lines[1][0] == mark) == allowed, mark


def test_runs_of_marks_words_and_numbers_stay_together(text):
    for content, width, lines in [
        ('他说过「（好）」。', 101, ['他说过', '「（好）」。']),
        ('字字字字……字字', 101, ['字字字', '字……字字']),
        ('字字字字——字字', 101, ['字字字字', '——字字']),
        ('中文 and English', 101, ['中文 and ', 'English']),
        ('价格是 12,345.67 元', 110, ['价格是 ', '12,345.67 ', '元']),
        ('字字字\n\n字', 400, ['字字字', '', '字']),
    ]:
        assert text.lines(boxed(text, content, width)) == lines, content
    # A word wider than the box is cut rather than left out of it.
    frame = boxed(text, 'incomprehensibilities', 101)
    assert len(text.lines(frame)) > 1 and all(line['w'] <= 101 for line in text.layout(frame)['lines'])


@pytest.mark.parametrize('pair, first', [
    ('，「', 0.5), ('」，', 0.5), ('」「', 0.5), ('（「', 0.5), ('）。', 0.5), ('。」', 0.5), ('：「', 0.5), ('、「', 0.5), ('」』', 0.5),
    ('《》', 1), ('字「', 1), ('」字', 1), ('。字', 1),
])
def test_neighbouring_marks_give_up_half_an_em(text, pair, first):
    def advances(squeeze):
        frame = text.frame('字' + pair + '字', size=100, para={'squeeze': squeeze})
        return [cluster['w'] / 100 for cluster in text.layout(frame)['clusters']]

    assert advances(True) == pytest.approx([1, first, 1, 1]) and advances(False) == pytest.approx([1, 1, 1, 1])


def test_a_squeezed_mark_keeps_its_ink(text):
    for content in ('字」「字', '字，「字', '字（「字'):
        wide, tight = (text.alpha(text.frame(content, size=80, para={'squeeze': squeeze})) for squeeze in (False, True))
        assert tight.sum() == pytest.approx(wide.sum(), rel=2e-3), content


def test_alignment_and_the_frame_place_the_lines(text):
    content = '四个字啊\n两字'
    for align, left in (('start', (100, 100)), ('center', (80, 100)), ('end', (60, 100)), ('justify', (100, 100))):
        lines = text.layout(text.frame(content, size=10, para={'align': align}, frame={'x': 100}))['lines']
        expected = {'start': (100, 100), 'justify': (100, 100), 'center': (80, 90), 'end': (60, 80)}[align]
        assert tuple(line['x'] for line in lines) == pytest.approx(expected), align
        assert [line['w'] for line in lines] == pytest.approx([40, 20])
    for valign, top in (('top', 50), ('middle', 50 - 12), ('bottom', 50 - 24)):
        block = text.layout(text.frame(content, size=10, frame={'y': 50, 'valign': valign}))['block']
        assert (block[1], block[3]) == pytest.approx((top, 24)), valign
    box = {'x': 10, 'y': 20, 'w': 100, 'h': 80}
    for align, left in (('start', (10, 10)), ('center', (40, 50)), ('end', (70, 90)), ('justify', (10, 10))):
        lines = text.layout(text.frame(content, size=10, para={'align': align}, frame=box))['lines']
        assert tuple(line['x'] for line in lines) == pytest.approx(left), align
    for valign, top in (('top', 20), ('middle', 20 + 28), ('bottom', 20 + 56)):
        assert text.layout(text.frame(content, size=10, frame={**box, 'valign': valign}))['block'][1] == pytest.approx(top), valign


def test_justified_lines_fill_the_box_except_the_last(text):
    frame = boxed(text, '中文 and English 混排 a line of words 到最后一行', 173, align='justify')
    layout = text.layout(frame)
    widths = [line['w'] for line in layout['lines']]
    assert len(widths) > 2 and widths[:-1] == pytest.approx([173] * (len(widths) - 1)) and widths[-1] < 173


def test_leading_space_and_the_largest_size_make_the_line_height(text):
    frame = text.frame('一\n二大\n三', size=20, para={'leading': 1.5, 'space': 7}, spans=[{'start': 3, 'end': 4, 'size': 40}])
    lines = text.layout(frame)['lines']
    assert [line['h'] for line in lines] == pytest.approx([30, 60, 30])
    assert lines[1]['y'] - lines[0]['y'] == pytest.approx(37) and lines[2]['y'] - lines[1]['y'] == pytest.approx(67)


def test_tracking_scale_and_baseline(text):
    def layout(**style):
        return text.layout(text.frame('一二三', size=50, para={'align': 'start'}, style=style))

    plain, tracked, wide, raised = layout(), layout(tracking=200), layout(scale_x=2), layout(baseline=11)
    assert plain['block'][2] == pytest.approx(150)
    # Nothing is added after the last cluster of a line.
    assert tracked['block'][2] == pytest.approx(170)
    assert [c['x'] - plain['block'][0] for c in tracked['clusters']] == pytest.approx([0, 60, 120])
    assert wide['block'][2] == pytest.approx(300)
    assert wide['ink'][2] - wide['ink'][0] > 2 * (plain['ink'][2] - plain['ink'][0])
    assert wide['ink'][3] - wide['ink'][1] == pytest.approx(plain['ink'][3] - plain['ink'][1], abs=1e-3)
    assert raised['ink'][1] == pytest.approx(plain['ink'][1] - 11, abs=1e-3) and raised['block'] == plain['block']


# ---- range selectors -------------------------------------------------------------------------
#
# The oracle below is written from the published formulas, not from the crate: Skottie's general
# shape (Skia, modules/skottie/src/text/RangeSelector.cpp, BSD-3-Clause) is
# ease(curve(min(t - e0, e1 - t) / crs)); ThorVG (src/loaders/lottie/tvgLottieModel.cpp, MIT)
# gives round as half a circle and smooth as a raised cosine.

SHAPES = ('square', 'ramp_up', 'ramp_down', 'triangle', 'round', 'smooth')
BLOCKS = '■■ ■■■\n■ ■■■■'


def cubic(x, p1, p2):
    """y where the curve (0, 0) p1 p2 (1, 1) is at x."""
    x = min(max(x, 0.0), 1.0)
    if x in (0.0, 1.0):
        return x
    t = [(1 - s) ** 2 * s * 3 * p1[0] + (1 - s) * s * s * 3 * p2[0] + s ** 3 - x for s in (0.0, 1.0)]
    low, high = 0.0, 1.0
    assert t[0] <= 0 <= t[1]
    for _ in range(60):
        s = (low + high) / 2
        low, high = (s, high) if 3 * (1 - s) ** 2 * s * p1[0] + 3 * (1 - s) * s * s * p2[0] + s ** 3 < x else (low, s)
    return 3 * (1 - s) ** 2 * s * p1[1] + 3 * (1 - s) * s * s * p2[1] + s ** 3


def eased(value, ease_low, ease_high):
    def handle(ease):
        return (0, -ease / 100) if ease < 0 else (ease / 100, 0)

    low, high = handle(ease_low), handle(ease_high)
    return cubic(value, low, (1 - high[0], 1 - high[1]))


def skottie(shape, unit, count, start=0, end=100, offset=0, units='percent', ease_high=0, ease_low=0, smoothness=100, amount=100):
    scale = count / 100 if units == 'percent' else 1
    r0, r1 = sorted(((start + offset) * scale, (end + offset) * scale))
    length = max(r1 - r0, 1.1920929e-07)
    e0, e1, crs = {'square': (0, 1, 0), 'ramp_up': (0, math.inf, 1), 'ramp_down': (-math.inf, 1, 1)}.get(shape, (0, 1, 0.5))
    if shape == 'square':
        soft = smoothness / 100
        r0, length = r0 - soft / 2, length + soft
        crs = soft / length
    t = (unit + 0.5 - r0) / length
    edge = min(t - e0, e1 - t)
    value = edge / crs if crs else (math.inf if edge >= 0 else -math.inf)
    handles = {'round': ((0, 0.5), (0.5, 1)), 'smooth': ((0.5, 0), (0.5, 1))}.get(shape)
    value = min(max(value, 0.0), 1.0)
    return eased(cubic(value, *handles) if handles else value, ease_low, ease_high) * amount / 100


def thorvg(shape, unit, count, start=0, end=100, offset=0, units='percent', ease_high=0, ease_low=0, smoothness=100, amount=100):
    scale = count / 100 if units == 'percent' else 1
    start, end = (start + offset) * scale, (end + offset) * scale
    span, middle = end - start, 0.5 + unit - start
    if shape == 'square' and smoothness == 0:
        value = float(round(start) <= unit < round(end))
    elif shape == 'square':
        value = 0
        if unit >= math.floor(start):
            value = min(end, 1) + unit - start if unit < start else end - unit
        value = (value - (1 - smoothness / 100) / 2) / (smoothness / 100)
    elif shape in ('ramp_up', 'ramp_down'):
        value = middle / span if span else float(unit >= end)
        value = value if shape == 'ramp_up' else 1 - value
    elif not span:
        value = 0
    elif shape == 'triangle':
        value = 2 * middle / span
        value = min(value, 2 - value)
    else:
        middle = min(max(middle, 0), span)
        value = (math.sqrt(1 - ((middle - span / 2) / (span / 2)) ** 2) if shape == 'round'
                 else 0.5 * (1 + math.cos(math.pi * (1 + 2 * middle / span))))
    return eased(min(max(value, 0.0), 1.0), ease_low, ease_high) * amount / 100


def expected_share(shape, unit, count, **settings):
    """Skottie's formula, with ThorVG's closed forms for the two round shapes."""
    if shape in ('round', 'smooth'):
        start, end = settings.get('start', 0), settings.get('end', 100)
        return thorvg(shape, unit, count, **{**settings, 'start': min(start, end), 'end': max(start, end)})
    return skottie(shape, unit, count, **settings)


def units_of(content, basis):
    """(unit of every character or None, number of units), counted by hand from the text."""
    units, count, inside = [], 0, False
    for at, character in enumerate(content):
        if basis == 'lines':
            units.append(None if character == '\n' else content[:at].count('\n'))
            count = content.count('\n') + 1
        elif basis == 'words':
            if character.isspace():
                inside = False
                units.append(None)
            else:
                count += not inside
                inside = True
                units.append(count - 1)
        elif character == '\n' or (basis == 'chars_no_space' and character.isspace()):
            units.append(None)
        else:
            units.append(count)
            count += 1
    return units, count


def shares_of(text, selector, content=BLOCKS, **animator):
    """The share every drawn character gets, read from its opacity."""
    frame = text.frame(content, size=30, layer=(260, 100), animators=[{'range': selector, 'props': {'opacity': 0}, **animator}])
    layout = text.layout(frame)
    picture = text.alpha(frame)
    out = {}
    for cluster in layout['clusters']:
        if content[cluster['start']] == '■':
            baseline = layout['lines'][cluster['line']]['baseline']
            out[cluster['start']] = 1 - picture[round(baseline - 11), int(cluster['x'] + cluster['w'] / 2)] / 255
    return out


RANGES = [
    {}, {'start': 20, 'end': 70}, {'start': 13, 'end': 87, 'offset': -31}, {'start': 60, 'end': 15, 'offset': 8}, {'end': 50, 'offset': 110},
    {'ease_high': 60, 'ease_low': 35}, {'start': 10, 'end': 90, 'ease_high': -70, 'ease_low': -40}, {'ease_high': 100, 'ease_low': 100},
    {'start': 25, 'end': 66, 'smoothness': 0}, {'start': 21, 'end': 83, 'smoothness': 40}, {'start': 5, 'end': 95, 'amount': 45},
    {'units': 'index', 'start': 1, 'end': 2}, {'units': 'index', 'start': 0.3, 'end': 3.6, 'offset': 0.5},
    {'units': 'index', 'start': 1, 'end': 7, 'ease_high': 80},
]


@pytest.mark.parametrize('basis', ['chars', 'chars_no_space', 'words', 'lines'])
@pytest.mark.parametrize('shape', SHAPES)
def test_the_range_selector_follows_the_published_formulas(text, shape, basis):
    units, count = units_of(BLOCKS, basis)
    for settings in RANGES:
        shares = shares_of(text, {'based_on': basis, 'shape': shape, **settings})
        assert len(shares) == 10
        narrow = shape == 'square' and abs(settings.get('end', 100) - settings.get('start', 0)) * (
            1 if settings.get('units') == 'index' else count / 100) < settings.get('smoothness', 100) / 100
        for at, share in shares.items():
            formula = thorvg if narrow else expected_share
            if narrow and settings.get('start', 0) > settings.get('end', 100):
                formula = lambda *args, **kw: thorvg(*args, **{**kw, 'start': kw['end'], 'end': kw['start']})
            expected = formula(shape, units[at], count, **settings)
            assert share == pytest.approx(expected, abs=1.1 / 255), (settings, at)


def test_where_the_published_formulas_disagree(text):
    """The list of differences the crate documents: anything else here is a surprise."""
    largest = {}
    for shape in SHAPES:
        for count in (4, 9, 40):
            for unit in range(count):
                for settings in ({}, {'start': 20, 'end': 70}, {'start': 13, 'end': 87, 'offset': 31}):
                    gap = abs(skottie(shape, unit, count, **settings) - thorvg(shape, unit, count, **settings))
                    largest[shape] = max(largest.get(shape, 0), gap)
    assert all(largest[shape] < 1e-9 for shape in ('square', 'ramp_up', 'ramp_down', 'triangle')), largest
    assert 0.001 < largest['round'] < 0.05 and 0.001 < largest['smooth'] < 0.05, largest
    # A square range narrower than one unit: Skottie's two ramps meet above the overlap.
    assert skottie('square', 1, 4, units='index', start=1.25, end=1.75) == pytest.approx(0.75)
    assert thorvg('square', 1, 4, units='index', start=1, end=1.5) == pytest.approx(0.5)
    share = shares_of(text, {'units': 'index', 'start': 1.25, 'end': 1.75})[1]
    assert share == pytest.approx(0.5, abs=1.1 / 255), 'the crate takes the overlap'


def test_an_empty_range_covers_nothing_and_its_ramps_are_steps(text):
    def shares(shape):
        return [round(value) for value in shares_of(text, {'shape': shape, 'units': 'index', 'start': 3, 'end': 3}, '■■■■■').values()]

    assert shares('ramp_up') == [0, 0, 0, 1, 1] and shares('ramp_down') == [1, 1, 1, 0, 0]
    assert all(shares(shape) == [0] * 5 for shape in ('square', 'triangle', 'round', 'smooth'))


def test_a_random_order_deals_the_same_shares_out_anew(text):
    plain = shares_of(text, {'shape': 'ramp_up', 'based_on': 'chars_no_space'})
    orders = {}
    for seed in (0, 1, 2, 2 ** 53):
        shares = shares_of(text, {'shape': 'ramp_up', 'based_on': 'chars_no_space', 'random': True, 'seed': seed})
        assert sorted(shares.values()) == pytest.approx(sorted(plain.values()))
        orders[seed] = tuple(shares.values())
    assert len(set(orders.values())) == 4 and tuple(plain.values()) not in orders.values()
    # The order belongs to the seed: pinned, because projects depend on it.
    ranks = [sorted(orders[1]).index(value) for value in orders[1]]
    assert sorted(ranks) == list(range(10)) and ranks == RANKS_OF_SEED_1


RANKS_OF_SEED_1 = [9, 0, 1, 4, 8, 2, 3, 7, 6, 5]


def test_a_negative_amount_goes_the_other_way(text):
    frame = text.frame('■', size=30, layer=(300, 100))
    still = text.alpha(frame)
    for amount, dx in ((100, 40), (-100, -40), (50, 20), (0, 0)):
        animated = text.alpha({**frame, 'animators': [{'range': {'amount': amount}, 'props': {'x': 40}}]})
        assert (animated == moved(still, dx, 0)).all(), amount


def test_a_wiggle_is_steady_in_time_and_moves_everything_together_when_correlated(text):
    def shifts(**wiggle):
        frame = text.frame('■■■■■■', size=20, layer=(200, 200),
                           animators=[{'props': {'y': 60}, 'wiggle': {'min': -100, 'max': 100, 'rate': 2, 'seed': 5, **wiggle}}])
        still = text.layout(frame)
        picture = text.alpha(frame).astype(float)
        rows = np.arange(200) + 0.5
        out = []
        for cluster in still['clusters']:
            column = picture[:, int(cluster['x']) + 3:int(cluster['x'] + cluster['w']) - 3].sum(axis=1)
            out.append((column * rows).sum() / column.sum())
        return np.array(out) - (still['ink'][1] + still['ink'][3]) / 2

    together = shifts(correlation=100, time=0.4)
    assert np.ptp(together) < 0.01
    apart = shifts(correlation=0, time=0.4)
    assert np.ptp(apart) > 5 and (abs(apart) <= 60.01).all()
    assert (shifts(correlation=0, time=0.4) == apart).all()
    assert not np.allclose(shifts(correlation=0, time=0.4, seed=6), apart)
    # Time runs on without a jump, at the rate given.
    steps = np.array([shifts(correlation=0, time=0.4 + step / 60) for step in range(12)])
    assert abs(np.diff(steps, axis=0)).max() < 12 and abs(steps[-1] - steps[0]).max() > 3
    assert (shifts(correlation=0, time=0.8, rate=1) == apart).all()
    # The limits are a part of the animator's values.
    assert shifts(correlation=0, min=50, max=50, time=3) == pytest.approx(np.full(6, 30), abs=0.01)


# ---- what an animator does -------------------------------------------------------------------

def centre(mask):
    mask = mask.astype(float)
    return np.array([(mask.sum(axis=0) * (np.arange(mask.shape[1]) + 0.5)).sum(), (mask.sum(axis=1) * (np.arange(mask.shape[0]) + 0.5)).sum()]) / mask.sum()


def test_each_pivot_turns_the_text_around_its_own_centre(text):
    """Half a turn mirrors every box through the pivot it belongs to."""
    frame = text.frame('■■ ■\n■', size=40, layer=(300, 300))
    layout = text.layout(frame)
    x = {c['start']: c['x'] + c['w'] / 2 for c in layout['clusters']}
    em_middle = {c['start']: layout['lines'][c['line']]['baseline'] - (0.88 - 0.5) * 40 for c in layout['clusters']}
    block = ((min(x[0], x[5]) - 20 + x[3] + 20) / 2, (em_middle[0] + em_middle[5]) / 2)
    words = {0: (x[0] + x[1]) / 2, 1: (x[0] + x[1]) / 2, 3: x[3], 5: x[5]}
    lines = {0: (x[0] + x[3]) / 2, 5: x[5]}
    lines[1] = lines[3] = lines[0]
    for pivot, target in {
        'char': lambda at: (x[at], em_middle[at]),
        'word': lambda at: (2 * words[at] - x[at], em_middle[at]),
        'line': lambda at: (2 * lines[at] - x[at], em_middle[at]),
        'block': lambda at: (2 * block[0] - x[at], 2 * block[1] - em_middle[at]),
    }.items():
        # One character at a time, so that the others do not hide where it went.
        for order, at in enumerate((0, 1, 3, 5)):
            animators = [{'props': {'rotation': 180}, 'pivot': pivot}]
            hidden = [{'range': {'based_on': 'chars_no_space', 'units': 'index', 'start': a, 'end': b}, 'props': {'opacity': 0}}
                      for a, b in ((0, order), (order + 1, 4)) if a < b]
            got = centre(text.alpha({**frame, 'animators': animators + hidden}))
            # The square itself is not centred in its em box; half a turn flips that too.
            ink = centre(text.alpha({**frame, 'animators': hidden})) - (x[at], em_middle[at])
            assert got == pytest.approx(np.array(target(at)) - ink, abs=0.02), (pivot, at)


def test_tracking_spreads_the_line_and_keeps_its_alignment(text):
    for align, share in (('start', 0), ('center', 0.5), ('end', 1)):
        frame = text.frame('■■■', size=40, layer=(400, 100), para={'align': align}, frame={'x': 200})
        spread = {**frame, 'animators': [{'props': {'tracking': 500}}]}
        still, animated = text.alpha(frame), text.alpha(spread)
        # 20 px after each of the first two characters; the line grows from its anchor.
        columns = np.flatnonzero(animated.any(axis=0)), np.flatnonzero(still.any(axis=0))
        assert columns[0][0] == columns[1][0] - 40 * share and columns[0][-1] == columns[1][-1] + 40 * (1 - share), align
    # A style's tracking of the same size looks the same.
    styled = text.alpha(text.frame('■■■', size=40, layer=(400, 100), para={'align': 'end'}, frame={'x': 200}, style={'tracking': 500}))
    assert abs(styled - animated).max() <= 1


def test_colour_fades_towards_the_animator(text):
    frame = text.frame('■', size=80, layer=(100, 100), paint={'fill': {'color': [1, 1, 0, 1]}})
    for amount, expected in ((0, [255, 255, 0]), (50, [128, 128, 128]), (100, [0, 0, 255])):
        animators = [{'range': {'amount': amount}, 'props': {'color': [0, 0, 1, 1]}}]
        pixel = text.draw({**frame, 'animators': animators})[50, 50]
        assert abs(pixel - (expected + [255])).max() <= 1, amount


def test_a_transparent_character_takes_its_stroke_and_shadow_along(text):
    paint = {'strokes': [{'width': 6, 'paint': {'color': BLACK}}], 'shadow': {'color': BLACK, 'dx': 3, 'dy': 3, 'blur': 6}}
    frame = text.frame('■■', size=60, layer=(400, 100), paint=paint)
    gone = text.alpha({**frame, 'animators': [{'range': {'units': 'index', 'start': 1, 'end': 2}, 'props': {'opacity': 0, 'x': 100}}]})
    second = text.layout(frame)['clusters'][1]['x']
    assert gone[:, :int(second)].any() and not gone[:, int(second) + 40:].any()
    assert not text.alpha({**frame, 'animators': [{'props': {'opacity': 0}}]}).any()


# ---- text on a path --------------------------------------------------------------------------

def line_path(x0, y0, x1, y1):
    return {'type': 'path', 'closed': False, 'pts': [[x0, y0, x0, y0, x0, y0], [x1, y1, x1, y1, x1, y1]]}


def on_path(text, content, source, size=40, align='start', **path):
    return text.frame(content, size=size, layer=(600, 400), para={'align': align}, path={'source': source, **path})


def middles(text, frame):
    """The middle of every drawn square, and None for those that are not drawn."""
    out = [None] * len(frame['text'])
    for cluster in text.outline(frame)['clusters']:
        points = np.array([point[:2] for path in cluster['paths'] for point in path['pts']])
        out[cluster['start']] = tuple((points.min(axis=0) + points.max(axis=0)) / 2)
    return out


@pytest.fixture(scope='module')
def rise(text):
    """How far the middle of a 40 px square is above its baseline."""
    frame = text.frame('■', size=40)
    layout = text.layout(frame)
    (middle,) = middles(text, frame)
    assert middle[0] == pytest.approx(300, abs=0.05)
    return layout['lines'][0]['baseline'] - middle[1]


def test_text_stands_on_an_open_path(text, rise):
    line = line_path(100, 200, 500, 200)
    for path, align, firsts in [
        ({}, 'start', 100), ({}, 'center', 240), ({}, 'end', 380), ({'offset': 25}, 'start', 125), ({'offset': -25}, 'end', 355),
        ({'first': 30}, 'start', 130), ({'first': 30, 'last': 10}, 'center', 250), ({'last': 50}, 'end', 330), ({'last': 50}, 'start', 100),
    ]:
        got = middles(text, on_path(text, '■■■', line, align=align, **path))
        assert np.array(got) == pytest.approx(np.array([(firsts + 20 + 40 * n, 200 - rise) for n in range(3)]), abs=0.05), (path, align)


def test_a_reversed_path_is_followed_from_its_end(text, rise):
    line = line_path(100, 200, 500, 200)
    turned = middles(text, on_path(text, '■■■', line, reverse=True))
    assert np.array(turned) == pytest.approx(np.array([(480 - 40 * n, 200 + rise) for n in range(3)]), abs=0.05)
    upright = middles(text, on_path(text, '■■■', line, reverse=True, perpendicular=False))
    assert np.array(upright) == pytest.approx(np.array([(480 - 40 * n, 200 - rise) for n in range(3)]), abs=0.05)


def test_perpendicular_turns_the_characters_with_the_path(text, rise):
    slope = line_path(100, 100, 340, 280)  # 300 long, 3-4-5
    along, up = np.array([0.8, 0.6]), np.array([0.6, -0.8])
    turned = middles(text, on_path(text, '■■■', slope))
    level = middles(text, on_path(text, '■■■', slope, perpendicular=False))
    for n in range(3):
        foot = np.array([100, 100]) + along * (20 + 40 * n)
        assert turned[n] == pytest.approx(foot + up * rise, abs=0.5), n
        assert level[n] == pytest.approx(foot - (0, rise), abs=0.05), n


def test_force_fills_the_path_between_its_margins(text, rise):
    line = line_path(100, 200, 500, 200)
    for align in ('start', 'center', 'end'):
        got = middles(text, on_path(text, '■■■', line, align=align, force=True, first=20, last=40))
        # From 120 to 460: 340 for three squares of 40, so 110 more between them.
        assert np.array(got) == pytest.approx(np.array([(140 + 150 * n, 200 - rise) for n in range(3)]), abs=0.05), align


def test_force_spaces_a_ring_evenly(text):
    circle = {'type': 'ellipse', 'cx': 300, 'cy': 200, 'rx': 100, 'ry': 100}
    for content in ('■■■■■', '■' * 20):
        got = np.array(middles(text, on_path(text, content, circle, force=True)))
        gaps = np.hypot(*(np.roll(got, -1, axis=0) - got).T)
        assert np.ptp(gaps) < 0.5, gaps


def test_characters_past_the_end_of_an_open_path_are_not_drawn(text):
    line = line_path(100, 200, 310, 200)  # room for five middles: at 20, 60, 100, 140, 180
    frame = on_path(text, '■' * 8, line)
    assert [middle is not None for middle in middles(text, frame)] == [True] * 5 + [False] * 3
    columns = np.flatnonzero(text.alpha(frame).any(axis=0))
    assert columns[0] >= 100 and 260 < columns[-1] < 300
    shifted = on_path(text, '■' * 8, line, offset=-50)
    assert [middle is not None for middle in middles(text, shifted)] == [False] + [True] * 6 + [False]


def test_a_closed_path_is_gone_round_once(text, rise):
    circle = {'type': 'ellipse', 'cx': 300, 'cy': 200, 'rx': 100, 'ry': 100}  # 628.3 around: 15.7 squares
    got = middles(text, on_path(text, '■' * 30, circle))
    drawn = [middle for middle in got if middle]
    assert len(drawn) == 16 and got[:16] == drawn
    for n, middle in enumerate(drawn):
        angle = (20 + 40 * n) / 100
        expected = (300 + (100 + rise) * math.sin(angle), 200 - (100 + rise) * math.cos(angle))
        assert middle == pytest.approx(expected, abs=0.6), n
    # Where an open path would end, a closed one goes on.
    (wrapped,) = middles(text, on_path(text, '■', circle, offset=-20))
    assert wrapped == pytest.approx((300, 200 - 100 - rise), abs=0.6)
    inside = middles(text, on_path(text, '■', circle, reverse=True, offset=-20))[0]
    assert inside == pytest.approx((300, 200 - 100 + rise), abs=0.6)


def test_a_path_takes_one_line_and_keeps_ligatures(text):
    frame = text.frame('fi\nfi', 'calibri.ttf', path={'source': line_path(50, 100, 550, 100)}, para={'align': 'start'})
    layout = text.layout(frame)
    assert len(layout['lines']) == 1
    assert (0, 2) in [(c['start'], c['end']) for c in layout['clusters']]


def test_an_animator_moves_along_and_across_the_path(text, rise):
    down = line_path(300, 50, 300, 350)
    frame = on_path(text, '■', down)
    still = centre(text.alpha(frame))
    animated = centre(text.alpha({**frame, 'animators': [{'props': {'x': 30, 'y': -20}}]}))
    # The path runs down, so right is down and up is right.
    assert still == pytest.approx((300 + rise, 70), abs=0.1) and animated - still == pytest.approx((20, 30), abs=0.1)


# ---- paint -----------------------------------------------------------------------------------

def test_strokes_have_no_seams_where_outlines_overlap(text):
    """Characters pushed into each other, hollow: nothing of the stroke shows inside the letters."""
    stroke = [{'width': 5, 'paint': {'color': WHITE}}]
    for font, content, tracking in ((CJK, '重叠字', -300), ('Cubic11.ttf', '重叠', -300), ('bahnschrift.ttf', 'AeR&', 0), ('arial.ttf', 'السلام', 0)):
        plain = text.frame(content, font, 90, style={'tracking': tracking})
        fill = text.alpha(plain)
        hollow = text.alpha({**plain, 'paint': {'fill': None, 'strokes': stroke}})
        both = text.alpha({**plain, 'paint': {'fill': {'color': WHITE}, 'strokes': stroke}})
        inside = fill == 255
        assert inside.sum() > 1000 and (hollow[inside] == 0).all(), (font, hollow[inside].max())
        assert abs(fill + hollow - both).max() <= 1, font


def test_translucent_paint_lies_evenly_everywhere(text):
    plain = text.frame('重叠', size=90, style={'tracking': -300})
    glass = {'fill': {'color': [1, 1, 1, 0.5]}, 'strokes': [{'width': 8, 'paint': {'color': [1, 0, 0, 0.25]}}]}
    picture = text.draw({**plain, 'paint': glass})
    fill = text.alpha(plain) == 255
    both = text.alpha({**plain, 'paint': {'fill': {'color': WHITE}, 'strokes': [{'width': 8, 'paint': {'color': WHITE}}]}}) == 255
    ring = both & (text.alpha(plain) == 0)
    assert set(map(tuple, picture[fill])) == {(128, 128, 128, 128)}
    assert set(map(tuple, picture[ring])) == {(64, 0, 0, 64)}


def test_strokes_stack_outwards_with_their_own_visible_width(text):
    frame = text.frame('■', size=80, layer=(300, 200), paint={'strokes': [
        {'width': 10, 'paint': {'color': [1, 0, 0, 1]}}, {'width': 6, 'paint': {'color': [0, 1, 0, 1]}}, {'width': 4, 'paint': {'color': [0, 0, 1, 1]}}]})
    left, top, right, bottom = text.layout(frame)['ink']
    row = text.draw(frame, (3000, 2000))[int((top + bottom) * 5)]
    runs = []
    for pixel in map(tuple, row):
        if pixel in ((255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 255, 255)):
            if runs and runs[-1][0] == pixel:
                runs[-1][1] += 1
            else:
                runs.append([pixel, 1])
    assert [width / 10 for _, width in runs] == pytest.approx([4, 6, 10, right - left, 10, 6, 4], abs=0.25)
    assert [colour for colour, _ in runs[:4]] == [(0, 0, 255, 255), (0, 255, 0, 255), (255, 0, 0, 255), (255, 255, 255, 255)]


def test_joins_change_only_the_corners(text):
    def ink(join):
        return text.alpha(text.frame('■', size=80, paint={'strokes': [{'width': 20, 'paint': {'color': WHITE}, 'join': join}]})).sum() / 255

    miter, rounded, bevel = ink('miter'), ink('round'), ink('bevel')
    # Four corners of 20 px: full, a quarter circle, half.
    assert miter - rounded == pytest.approx(400 * (4 - math.pi), rel=0.01) and miter - bevel == pytest.approx(800, rel=0.01)


def test_a_shadow_is_the_whole_text_moved_and_blurred(text):
    paint = {'fill': {'color': BLACK}, 'strokes': [{'width': 6, 'paint': {'color': BLACK}}]}
    frame = text.frame('影子', size=70, layer=(400, 240), paint=paint)
    silhouette = text.alpha(frame)
    for dx, dy, blur in ((0, 0, 0), (9, -7, 0), (12, 14, 8), (-20, 10, 21), (0, 0, 40)):
        picture = text.draw({**frame, 'paint': {**paint, 'shadow': {'color': [1, 1, 1, 0.8], 'dx': dx, 'dy': dy, 'blur': blur}}})
        cast = moved(silhouette, dx, dy).astype(float)
        cast = (gaussian(cast, blur / 2) if blur else cast) * 0.8
        # Behind the black text, only what the text leaves free shows.
        expected = cast * (255 - silhouette) / 255
        assert abs(picture[..., 0] - expected).max() <= 5, (dx, dy, blur, abs(picture[..., 0] - expected).max())


def test_a_glow_reaches_its_spread_before_it_is_blurred(text):
    frame = text.frame('光', size=90, layer=(300, 200), paint={'fill': {'color': BLACK}, 'strokes': [{'width': 5, 'paint': {'color': BLACK}}]})
    grown = text.alpha({**frame, 'paint': {'fill': {'color': BLACK}, 'strokes': [{'width': 5 + 7, 'paint': {'color': BLACK}}]}})
    text_alpha = text.alpha(frame)
    for blur in (0, 12):
        glowing = {**frame['paint'], 'glow': {'color': WHITE, 'spread': 7, 'blur': blur}}
        picture = text.draw({**frame, 'paint': glowing})
        cast = gaussian(grown, blur / 2) if blur else grown
        assert abs(picture[..., 0] - cast * (255 - text_alpha) / 255).max() <= 5


def test_plates_lie_behind_the_block_or_every_line(text):
    frame = text.frame('一二三四\n五六', size=40, layer=(400, 200), paint={'fill': None, 'plate': {'color': [0, 0, 1, 0.5], 'pad_x': 10, 'pad_y': 6, 'mode': 'block'}})
    layout = text.layout(frame)
    lines, (left, top, width, height) = layout['lines'], layout['block']

    def rectangle(x0, y0, x1, y1):
        columns = np.clip(np.minimum(np.arange(1, 401), x1) - np.maximum(np.arange(400), x0), 0, 1)
        rows = np.clip(np.minimum(np.arange(1, 201), y1) - np.maximum(np.arange(200), y0), 0, 1)
        return np.outer(rows, columns)

    # Exactly around what layout_text reports, so that a shape can take the place of the plate.
    block = rectangle(left - 10, top - 6, left + width + 10, top + height + 6)
    assert abs(text.alpha(frame) - block * 127.5).max() <= 5
    frame['paint']['plate']['mode'] = 'line'
    each = [rectangle(line['x'] - 10, line['y'] - 6, line['x'] + line['w'] + 10, line['y'] + line['h'] + 6) for line in lines]
    # The two overlap by their padding, which must not show.
    assert abs(text.alpha(frame) - np.maximum(*each) * 127.5).max() <= 5
    frame['paint']['plate'].update(mode='block', r=1000)
    rounded = text.alpha(frame)
    assert rounded.max() == 128 and rounded[int(top) - 4, int(left) - 8] == 0
    assert not text.alpha({**frame, 'text': ''}).any() and not text.alpha({**frame, 'text': '\n'}).any()


def test_gradients_run_over_the_block_the_line_or_the_character(text):
    stops = [[0, [0, 0, 0, 1]], [1, WHITE]]
    content = '■■\n■■'

    def values(space, angle):
        frame = text.frame(content, size=60, layer=(200, 200), paint={'fill': {'gradient': {'stops': stops, 'angle': angle, 'space': space}}})
        layout, picture = text.layout(frame), text.draw(frame)
        out = []
        for cluster in layout['clusters']:
            x, y = int(cluster['x'] + 30), round(layout['lines'][cluster['line']]['baseline'] - 23)
            assert picture[y, x, 3] == 255
            out.append(picture[y, x, 0] / 255)
        return out

    assert values('block', 0) == pytest.approx([0.25, 0.75, 0.25, 0.75], abs=0.01)
    assert values('line', 0) == pytest.approx([0.25, 0.75, 0.25, 0.75], abs=0.01)
    assert values('char', 0) == pytest.approx([0.5] * 4, abs=0.015)
    # Down: the em box of the first line is the upper 60 of the 132 the block has.
    assert values('block', 90) == pytest.approx([30 / 132] * 2 + [102 / 132] * 2, abs=0.015)
    assert values('line', 90) == pytest.approx([0.5] * 4, abs=0.015) and values('char', 90) == pytest.approx([0.5] * 4, abs=0.015)
    assert values('block', 180) == pytest.approx([0.75, 0.25, 0.75, 0.25], abs=0.01)


def test_a_style_colour_replaces_the_fill_and_a_span_the_style(text):
    gradient = {'gradient': {'stops': [[0, [0, 1, 0, 1]], [1, [0, 1, 0, 1]]]}}
    frame = text.frame('■■', size=60, layer=(200, 100), paint={'fill': gradient})

    def colours(frame):
        picture = text.draw(frame)
        return [tuple(picture[50, int(c['x'] + 30)][:3]) for c in text.layout(frame)['clusters']]

    assert colours(frame) == [(0, 255, 0)] * 2
    styled = {**frame, 'style': {**frame['style'], 'color': [1, 0, 0, 1]}}
    assert colours(styled) == [(255, 0, 0)] * 2
    assert colours({**styled, 'spans': [{'start': 1, 'end': 2, 'color': [0, 0, 1, 1]}]}) == [(255, 0, 0), (0, 0, 255)]
    assert colours({**styled, 'spans': [{'start': 1, 'end': 2, 'color': None}]}) == [(255, 0, 0), (0, 255, 0)]


def test_opacity_fades_the_whole_text(text):
    paint = {'strokes': [{'width': 5, 'paint': {'color': BLACK}}]}
    full = text.alpha(text.frame('淡', paint=paint))
    half = text.alpha(text.frame('淡', paint={**paint, 'opacity': 0.5}))
    assert abs(half - full / 2).max() <= 1


# ---- text as shapes --------------------------------------------------------------------------

@pytest.mark.parametrize('content, font, changes', [
    ('文字转形状 fi\n第二行', CJK, {}),
    ('AVATAR 123', MONO, {'style': {'scale_x': 1.4, 'baseline': 8, 'tracking': 60}}),
    ('الس fi', 'arial.ttf', {}),
    ('沿着圆排', CJK, {'path': {'source': {'type': 'ellipse', 'cx': 300, 'cy': 100, 'rx': 120, 'ry': 60}}}),
])
def test_outlines_drawn_as_shapes_look_like_the_text(native, text, content, font, changes):
    frame = text.frame(content, font, 56, **changes)
    outline = text.outline(frame)
    items = []
    for cluster in outline['clusters']:
        assert cluster['color'] is None and (content[cluster['start']:cluster['end']].isspace() or cluster['paths'])
        for path in cluster['paths']:
            assert path['closed'] is True and len(path['pts']) >= 2 and all(len(point) == 6 for point in path['pts'])
        items.append({'paths': [{'type': 'path', **path} for path in cluster['paths']], 'fill': {'color': WHITE}})
    items = [item for item in items if item['paths']]
    shapes = native.render_shapes(json.dumps({'v': 1, 'size': [600, 200], 'items': items}), 600, 200, 'rgba_premul')
    shapes = np.frombuffer(shapes, np.uint8).reshape(200, 600, 4).astype(int)
    difference = abs(shapes - text.draw(frame))
    # In levels of 255: far below the one level on average that is asked for.
    assert shapes.any() and difference.mean() < 0.05 and difference.max() <= 64, (difference.mean(), difference.max())


def test_outlines_say_which_word_line_and_colour_they_belong_to(text):
    frame = text.frame('ab c\n字', spans=[{'start': 1, 'end': 2, 'color': [1, 0, 0, 1]}], animators=drop())
    clusters = text.outline(frame)['clusters']
    by_start = {cluster['start']: cluster for cluster in clusters}
    assert [by_start[at]['word'] for at in (0, 1, 3, 5)] == [0, 0, 1, 2]
    assert [by_start[at]['line'] for at in (0, 1, 3, 5)] == [0, 0, 0, 1]
    assert by_start[0]['color'] is None and by_start[1]['color'] == [1, 0, 0, 1]
    # Animators are left out, as in layout_text.
    assert clusters == text.outline({**frame, 'animators': []})['clusters']
    assert text.layout(frame) == text.layout({**frame, 'animators': []})


# ---- mistakes --------------------------------------------------------------------------------

@pytest.mark.parametrize('changes, where', [
    ({'v': 2}, 'v: version 2 is not supported'),
    ({'colour': 1}, 'unknown field "colour"'),
    ({'layer': [-1, 10]}, r'size\[0\]'),
    ({'text': 5}, 'text: expected'),
    ({'text': '字' * 20001}, 'text: has 20001 characters'),
    ({'style': {'font': 'nobody'}}, 'style.font: no font is registered under "nobody"'),
    ({'fallback': ['nobody']}, r'fallback\[0\]: no font is registered under "nobody"'),
    ({'style': {'size': -1}}, 'style.size: must not be negative'),
    ({'style': {'features': {'liga': 'off'}}}, 'style.features.liga: expected a whole number'),
    ({'spans': [{'start': 0, 'end': 9}]}, r'spans\[0\]: covers 0..9, but the text has 2 characters'),
    ({'spans': [{'start': 1, 'end': 2}, {'start': 0, 'end': 1}]}, r'spans\[1\]: starts at 0'),
    ({'para': {'align': 'left'}}, 'para.align: "left" is not one of'),
    ({'para': {'squeeze': 1}}, 'para.squeeze: expected true or false'),
    ({'frame': {'w': -5}}, 'frame.w: must not be negative'),
    ({'path': {'offset': 1}}, 'path: missing field "source"'),
    ({'paint': {'strokes': [{'width': 3}]}}, r'paint.strokes\[0\]: missing field "paint"'),
    ({'paint': {'shadow': {'color': [0, 0, 0], 'blur': 1}}}, 'paint.shadow.color: expected'),
    ({'paint': {'glow': {'color': [0, 0, 0, '1']}}}, r'paint.glow.color\[3\]: expected a number'),
    ({'paint': {'fill': {'gradient': {'stops': [[1, WHITE], [0, WHITE]]}}}}, r'paint.fill.gradient.stops\[1\]'),
    ({'animators': [{'range': {'based_on': 'syllables'}}]}, r'animators\[0\].range.based_on: "syllables" is not one of'),
    ({'animators': [{'wiggle': {'correlation': 'all'}}]}, r'animators\[0\].wiggle.correlation: expected a number'),
    ({'animators': [{'props': {'scale': 2}}]}, r'animators\[0\].props: unknown field "scale"'),
])
def test_a_frame_that_cannot_be_read_is_a_value_error_that_names_the_field(native, text, changes, where):
    frame = json.dumps(text.frame('两字', **changes))
    for call in (lambda: native.render_text(frame, 100, 100), lambda: native.layout_text(frame), lambda: native.outline_text(frame)):
        with pytest.raises(ValueError, match='^invalid text frame: .*' + where):
            call()


def test_colours_and_percentages_outside_their_range_are_clamped(text):
    def picture(colour, **selector):
        return text.draw(text.frame('夹', paint={'fill': {'color': colour}}, animators=[{'range': selector, 'props': {'x': 30}}]))

    assert (picture([2, -1, 0.5, 1.5], amount=250, smoothness=-9) == picture([1, 0, 0.5, 1], amount=100, smoothness=0)).all()


def test_other_arguments_are_checked_like_those_of_shapes(native, text):
    frame = json.dumps(text.frame('字'))
    with pytest.raises(ValueError, match='^the text frame is not valid JSON'):
        native.render_text('{"v": 1,', 10, 10)
    for width, height in ((0, 10), (10, -1), (16385, 10), (2 ** 40, 10)):
        with pytest.raises(ValueError, match=f'^invalid output size: {width}x{height}'):
            native.render_text(frame, width, height)
    with pytest.raises(ValueError, match='layout must be one of bgra_straight, rgba_premul'):
        native.render_text(frame, 10, 10, 'rgb')


# ---- speed -----------------------------------------------------------------------------------

def test_a_title_of_two_lines_is_drawn_within_a_frame(native, text, record_property):
    """The aim is a median of 15 ms on one thread; the limit here leaves room for a busy machine."""
    frames = [json.dumps(text.frame('转场动画与动态标题\n每一帧都要又快又准', HEAVY, 120, layer=(1920, 1080), paint={
        'strokes': [{'width': 8, 'paint': {'color': BLACK}}], 'shadow': {'color': [0, 0, 0, 0.7], 'dx': 6, 'dy': 8, 'blur': 12}},
        animators=[{'range': {'shape': 'ramp_up', 'end': 60, 'offset': offset}, 'props': {'y': 40, 'opacity': 0}}]))
        for offset in range(-50, 50, 5)]
    native.render_text(frames[0], 1920, 1080)
    times = []
    for frame in frames * 3:
        start = time.perf_counter()
        native.render_text(frame, 1920, 1080)
        times.append((time.perf_counter() - start) * 1000)
    median, late = sorted(times)[len(times) // 2], sorted(times)[int(len(times) * 0.95)]
    record_property('median_ms', median)
    print(f'animated 1080p title: median {median:.1f} ms, p95 {late:.1f} ms')
    assert median < 60


# ---- how the crate is laid out ---------------------------------------------------------------

def crate_dependencies(name):
    manifest = (WORKSPACE / 'crates' / name / 'Cargo.toml').read_text(encoding='utf-8')
    section = re.search(r'^\[dependencies\]\n(.*?)(?=^\[|\Z)', manifest, re.S | re.M)
    return {line.split('.')[0].split('=')[0].strip() for line in (section.group(1) if section else '').splitlines() if line.strip()}


def test_the_text_crate_shares_the_rasteriser_and_its_shaping_is_pinned():
    dependencies = crate_dependencies('tb-text')
    assert 'tb-vector' in dependencies and 'tb-text' in crate_dependencies('tb-py')
    assert not {'pyo3', 'wgpu', 'tb-gpu', 'tiny-skia-path', 'fontique', 'swash'} & dependencies
    workspace = (WORKSPACE / 'Cargo.toml').read_text(encoding='utf-8')
    for name in dependencies - {'tb-vector', 'serde_json'}:
        assert re.search(rf'^{re.escape(name)} = (\{{ version = )?"=\d+\.\d+\.\d+"', workspace, re.M), f'{name} is not pinned'
    lock = (WORKSPACE / 'Cargo.lock').read_text(encoding='utf-8')
    assert len(re.findall(r'^name = "wgpu"$', lock, re.M)) == 1
