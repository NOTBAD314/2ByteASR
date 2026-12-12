"""Per-character motion cuts a shaped caption, never a ligature or a joined word, and cuts it alike everywhere.

The fonts with ligatures, Arabic, Devanagari and Thai are those of Windows; a test is skipped where its
font is absent. The offscreen platform knows no system fonts, so the ones used here are added to Qt."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.effect_dsl import validate_effect
from twobyteasr.caption_style.style_recipe import StyleRecipe
from twobyteasr.caption_style.text_marks import boundaries
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
from twobyteasr.rendering import advanced_live_renderer, letter_motion_live
from twobyteasr.rendering.advanced_renderer import compile_composition_data
from twobyteasr.rendering.ass_compiler import compile_ass

SYSTEM = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
FILES = {'Calibri': 'calibri.ttf', 'Arial': 'arial.ttf', 'Nirmala UI': 'Nirmala.ttc', 'Leelawadee UI': 'LeelawUI.ttf',
         'Microsoft YaHei': 'msyh.ttc', 'Segoe UI Emoji': 'seguiemj.ttf'}
FAMILY, FLAG = '👨\u200d👩\u200d👧\u200d👦', '🇨🇳'
_added = set()


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def need(*families):
    for family in families:
        if not (SYSTEM / FILES[family]).is_file():
            pytest.skip(f'no {family} on this machine')
        if family not in _added and QApplication.instance() is not None:
            assert QFontDatabase.addApplicationFont(str(SYSTEM / FILES[family])) >= 0
            _added.add(family)


def make(text, font, effect=None, *, words=None, marks=None, remotion=False, spacing=0.):
    cue = StudioCue('c', 0, 4000, text, effect_id='e', evidence_refs=['c'])
    if marks:
        cue.appearance_override = {'text_marks': marks}
    project = SubtitleProject(
        media=StudioMedia(path='x.mp4', duration_ms=4000, width=1280, height=720),
        styles=[SubtitleStyle('default', 's', font_family=font, font_size=60, shadow=0, spacing=spacing)], cues=[cue],
        asr_evidence={'c': {'words': [dict(text=word, start_ms=300+i*300, end_ms=560+i*300)
                                      for i, word in enumerate(words)]}} if words else {})
    project.effects['e'] = validate_effect({'entry': {'type': 'none'}, 'exit': {'type': 'none'},
                                            **(effect or {'entry': {'type': 'char_rise'}})})
    project.render_settings.update(play_res_x=1280, play_res_y=720)
    if remotion:
        project.style_recipes['default'] = StyleRecipe(name='Gradient', engine='remotion', colors={
            'fill': {'type': 'linear-gradient', 'stops': [{'position': 0, 'color': '#FFFFFFFF'},
                                                          {'position': 1, 'color': '#FFFF0000'}]}}).to_dict()
    return project


def pieces(plan):
    return [plan['text'][unit['char_start']:unit['char_end']] for unit in plan['units']]


def units(text, font, *args, **kwargs):
    return pieces(build_visual_cue_snapshot(make(text, font, *args, **kwargs), 'c').word_animation)


def logical(text, font, *args, **kwargs):
    plan = build_visual_cue_snapshot(make(text, font, *args, **kwargs), 'c').word_animation
    return [plan['text'][unit['char_start']:unit['char_end']]
            for unit in sorted(plan['units'], key=lambda unit: unit['char_start'])]


def live_parts(snapshot, monkeypatch, at=2000.):
    """What LIVE hands to its painter: (path, unit) of every piece."""
    seen = []
    monkeypatch.setattr(letter_motion_live, 'paint_units', lambda _painter, parts, *rest: seen.extend(parts))
    advanced_live_renderer.render_live_snapshot(snapshot, width=1280, height=720, word_time_ms=at)
    return [(path, unit) for path, unit, _time in seen]


def ass_pieces(project):
    found = []
    for line in compile_ass(project).splitlines():
        if line.startswith('Dialogue:'):
            text = re.sub(r'\{[^}]*\}', '', line.split(',', 9)[9])
            if text and text not in found:
                found.append(text)
    return found


# ------------------------------------------------------------------ where a caption is cut

def test_a_ligature_is_one_piece(app):
    need('Calibri')
    assert units('office ffi fi', 'Calibri') == ['o', 'ffi', 'c', 'e', ' ', 'ffi', ' ', 'fi']


def test_letter_spacing_takes_the_ligature_apart_as_the_renderers_do(app):
    need('Calibri')
    assert units('office', 'Calibri', spacing=6.) == list('office')


def test_a_font_without_the_ligature_keeps_its_letters(app):
    need('Arial')
    assert units('office fi', 'Arial') == list('office fi')


def test_arabic_moves_word_by_word_and_is_listed_as_seen(app):
    need('Arial')
    assert logical('مرحبا بالعالم، ٢٠٢٦', 'Arial') == ['مرحبا', ' ', 'بالعالم', '،', ' ', *'٢٠٢٦']
    assert units('مرحبا بالعالم', 'Arial') == ['بالعالم', ' ', 'مرحبا']


def test_persian_word_with_a_non_joiner_stays_whole(app):
    need('Arial')
    assert 'می\u200cخواهم' in units('می\u200cخواهم بروم', 'Arial')


def test_devanagari_and_thai_are_cut_by_cluster(app):
    need('Nirmala UI', 'Leelawadee UI')
    assert units('क्षि नमस्ते', 'Nirmala UI') == ['क्षि', ' ', 'न', 'म', 'स्ते']
    assert units('น้ำ ที่นี่', 'Leelawadee UI') == ['น้ำ', ' ', 'ที่', 'นี่']


def test_family_emoji_and_flag_stay_whole(app):
    need('Microsoft YaHei', 'Segoe UI Emoji')
    assert units(f'走{FAMILY}{FLAG}吧', 'Microsoft YaHei') == ['走', FAMILY, FLAG, '吧']
    assert units(f'{FLAG}🇯🇵', 'Microsoft YaHei') == [FLAG, '🇯🇵']


@pytest.mark.parametrize('text', ['这波操作，日本語のテスト Nice', 'Keep going, 2026!', '第一行\n第二行，Keep going', 'が ガ ｶﾞ'])
def test_chinese_japanese_and_plain_latin_are_cut_as_before(app, text):
    need('Microsoft YaHei')
    plan = build_visual_cue_snapshot(make(text, 'Microsoft YaHei'), 'c').word_animation
    shown, edges = plan['text'], boundaries(plan['text'])               # (a final ! is not displayed)
    assert pieces(plan) == [shown[a:b] for a, b in zip(edges, edges[1:])]


def test_characters_of_a_fallback_font_keep_their_place(app):
    """Qt 6.9 numbers the first glyph after a change of font 0: the rows are asked character by character."""
    from twobyteasr.rendering.marked_glyphs import shape_marked_text, shape_rows
    need('Calibri', 'Microsoft YaHei')
    font = QFont('Calibri')
    font.setPixelSize(60)
    font.setFamilies(['Calibri', 'Microsoft YaHei'])
    text = 'ab。office第d'
    rows = shape_rows(text, font)[0]
    assert [at for _path, at in rows] == [0, 1, 2, 3, 4, 7, 8, 9, 10]
    assert all(a.boundingRect().x() < b.boundingRect().x() for (a, _), (b, _) in zip(rows, rows[1:]))
    marked = shape_marked_text(text, font, [dict(start=9, end=10, color='#FF0000')], .5)[1]
    assert [at for _path, at, color in marked if color] == [9]


def test_marks_end_a_ligature_where_they_end_the_shaping(app):
    need('Calibri')
    found = units('office ffi', 'Calibri', marks=[dict(start=1, end=3, color='#FF4040')])
    assert found == ['o', 'ff', 'i', 'c', 'e', ' ', 'ffi']


def test_without_a_font_the_scripts_alone_decide():
    from twobyteasr.caption_style.motion_catalog import char_spans
    cut = lambda text: [text[row['char_start']:row['char_end']] for row in char_spans(text)]
    assert cut('office') == list('office')
    assert cut('مرحبا بك') == ['مرحبا', ' ', 'بك']
    assert cut('字幕') == ['字', '幕']


# ------------------------------------------------------------------ measured words

def test_measured_words_never_part_a_cluster(app):
    need('Arial', 'Nirmala UI')
    plan = build_visual_cue_snapshot(make('مرحبا بك', 'Arial', {'word_highlight': {'type': 'word_echo'}},
                                          words=['مر', 'حبا', 'بك']), 'c').word_animation
    assert [plan['text'][row['char_start']:row['char_end']] for row in plan['spans']] == ['مرحبا ', 'بك']
    assert [(row['start_ms'], row['end_ms']) for row in plan['spans']] == [(300, 860), (900, 1160)]
    assert pieces(plan) == ['بك', ' ', 'مرحبا']
    plan = build_visual_cue_snapshot(make('क्षि न', 'Nirmala UI', {'word_highlight': {'type': 'word_echo'}},
                                          words=['क्', 'षि', 'न']), 'c').word_animation
    assert pieces(plan) == ['क्षि ', 'न']


def test_measured_chinese_words_keep_their_own_times(app):
    need('Microsoft YaHei')
    plan = build_visual_cue_snapshot(make('这波操作', 'Microsoft YaHei', {'word_highlight': {'type': 'word_echo'}},
                                          words=list('这波操作')), 'c').word_animation
    assert pieces(plan) == list('这波操作')
    assert [row['start_ms'] for row in plan['spans']] == [300, 600, 900, 1200]


def test_the_space_between_right_to_left_words_stands_still(app):
    need('Arial')
    plan = build_visual_cue_snapshot(make('مرحبا بك', 'Arial', {'word_highlight': {'type': 'word_dust'}},
                                          words=['مرحبا', 'بك']), 'c').word_animation
    space = next(unit for unit in plan['units'] if plan['text'][unit['char_start']:unit['char_end']] == ' ')
    assert len(space['frames']) == 1 and 'shards' not in space
    assert dict(zip(plan['channels'], space['frames'][0][1:]))['dust'] == 0


# ------------------------------------------------------------------ the three renderers

@pytest.mark.parametrize('font,text', [
    ('Calibri', 'office ffi fi'), ('Arial', 'مرحبا بالعالم اليوم'), ('Nirmala UI', 'क्षि नमस्ते'),
    ('Leelawadee UI', 'น้ำ ที่นี่'), ('Microsoft YaHei', '这波操作 Nice\n第二行')])
def test_live_ass_and_remotion_move_the_same_pieces(app, monkeypatch, font, text):
    need(font)
    visible = lambda parts: sorted(part for part in parts if part.strip())
    snapshot = build_visual_cue_snapshot(make(text, font), 'c')
    live = [snapshot.text[unit['char_start']:unit['char_end']] for _path, unit in live_parts(snapshot, monkeypatch)]
    plan = compile_composition_data(make(text, font, remotion=True), width=1280, height=720, fps=30, start_seconds=0,
                                    duration_seconds=4)['cues'][0]['visual']['wordAnimation']
    assert visible(live) == visible(pieces(plan)) == visible(pieces(snapshot.word_animation))
    assert sorted(ass_pieces(make(text, font))) == sorted(set(visible(live)))


@pytest.mark.parametrize('font,text', [('Calibri', 'office ffi'), ('Arial', 'مرحبا بالعالم.'), ('Arial', 'Wave AVATAR To'), ('Nirmala UI', 'क्षि नमस्ते दुनिया'),
                                       ('Microsoft YaHei', '这波操作 Nice\n短')])
def test_live_pieces_at_rest_are_the_whole_caption(app, monkeypatch, font, text):
    need(font)
    snapshot = build_visual_cue_snapshot(make(text, font), 'c')
    whole = advanced_live_renderer.caption_ink_layout(snapshot)[5]
    joined = QPainterPath()
    joined.setFillRule(whole.fillRule())
    for path, _unit in live_parts(snapshot, monkeypatch):
        joined.addPath(path)
    assert joined.elementCount() == whole.elementCount()
    drawn = []
    for path in (joined, whole):
        image = QImage(1280, 400, QImage.Format.Format_Grayscale8)
        image.fill(0)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(640, 300)
        painter.fillPath(path, QColor('white'))
        painter.end()
        drawn.append(np.frombuffer(image.constBits(), np.uint8).astype(int))
    assert drawn[0].max() == 255 and abs(drawn[0]-drawn[1]).max() <= 8


def test_chinese_pieces_stand_exactly_where_they_stood(app, monkeypatch):
    need('Microsoft YaHei')
    snapshot = build_visual_cue_snapshot(make('这波操作，很好', 'Microsoft YaHei'), 'c')
    font, metrics, _lines, _widths, _widest, _path, _bounds, left, top = advanced_live_renderer.caption_ink_layout(snapshot)
    for path, unit in live_parts(snapshot, monkeypatch):
        a, b = unit['char_start'], unit['char_end']
        before = QPainterPath()
        before.addText(left+metrics.horizontalAdvance(snapshot.text[:a]), top+metrics.ascent(), font, snapshot.text[a:b])
        old, new = before.boundingRect(), path.boundingRect()
        assert (new.x(), new.y(), new.width(), new.height()) == pytest.approx(
            (old.x(), old.y(), old.width(), old.height()), abs=.05)


def test_marked_pieces_keep_their_colour_and_weight(app, monkeypatch):
    need('Calibri')
    snapshot = build_visual_cue_snapshot(make('office ffi', 'Calibri', marks=[dict(start=1, end=3, color='#FF4040')]), 'c')
    parts = live_parts(snapshot, monkeypatch)
    coloured = [(snapshot.text[u['char_start']:u['char_end']], [c for _p, c in u['_marked_colours']]) for _p, u in parts]
    assert dict(coloured)['ff'] == ['#FF4040'] and dict(coloured)['ffi'] == []


def test_ass_places_pieces_where_live_draws_them(app, monkeypatch):
    need('Arial')
    for text in ('Wave AVATAR To', 'مرحبا بالعالم'):
        project = make(text, 'Arial')
        snapshot = build_visual_cue_snapshot(project, 'c')
        centre = {snapshot.text[u['char_start']:u['char_end']]: p.boundingRect().center().x()+snapshot.position_x
                  for p, u in live_parts(snapshot, monkeypatch) if not p.isEmpty()}
        placed = {}
        for line in compile_ass(project).splitlines():
            at = re.search(r'\\move\(([\d.]+),.*\}([^{}]+)$', line)
            if at and '\\alpha&H00&' in line:
                placed[at[2]] = float(at[1])
        assert set(placed) == set(centre)
        # An ink centre is not an advance centre; a letter's bearings differ by a few pixels at most.
        for piece, x in placed.items():
            if text.count(piece) == 1:
                assert x == pytest.approx(centre[piece], abs=5), piece


def test_ass_keeps_the_weight_of_a_regular_font(app):
    need('Arial')
    events = [line for line in compile_ass(make('Nice', 'Arial')).splitlines() if line.startswith('Dialogue:')]
    assert events and all(r'\b400' in line for line in events)


def test_a_family_emoji_is_a_picture_in_ass(app):
    need('Microsoft YaHei', 'Segoe UI Emoji')
    ass = compile_ass(make(f'走{FAMILY}吧', 'Microsoft YaHei'))
    assert r'{\p4}m ' in ass and FAMILY not in ass and '}走' in ass


def test_ass_without_a_qt_application_keeps_every_letter():
    """A script may compile subtitles without Qt: nothing is shaped there, but no text may be lost."""
    need('Arial')
    code = ("import sys; sys.path[:0] = sys.argv[1:3]; import test_glyph_sheet as t; "
            "from PySide6.QtGui import QGuiApplication; assert QGuiApplication.instance() is None; "
            "assert sorted(t.ass_pieces(t.make('Nice'+chr(10)+'box', 'Arial'))) == sorted('Nicebox')")
    here = Path(__file__).resolve().parent
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(here.parent), str(here)],
                          capture_output=True, text=True, encoding='utf-8', timeout=120)
    assert done.returncode == 0, done.stderr[-1500:]


# ------------------------------------------------------------------ one table, computed once

def test_the_table_is_shaped_once(app, monkeypatch):
    need('Arial')
    from twobyteasr.caption_style import glyph_sheet
    from twobyteasr.rendering import marked_glyphs
    calls = []
    real = marked_glyphs._row_layout
    monkeypatch.setattr(marked_glyphs, '_row_layout', lambda *args, **kwargs: calls.append(args[0]) or real(*args, **kwargs))
    glyph_sheet._shaped.cache_clear()
    project = make('Once and only once', 'Arial')
    snapshot = build_visual_cue_snapshot(project, 'c')
    compile_ass(project)
    for at in range(0, 900, 60):
        advanced_live_renderer.render_live_snapshot(snapshot, width=1280, height=720, word_time_ms=at)
    assert len(calls) == 2                                              # the table, and LIVE's outlines at its size


def test_nothing_of_it_is_saved(app):
    need('Arial')
    project = make('مرحبا office', 'Arial')
    before = json.dumps(project.to_dict(), sort_keys=True, ensure_ascii=False)
    build_visual_cue_snapshot(project, 'c')
    compile_ass(project)
    assert json.dumps(project.to_dict(), sort_keys=True, ensure_ascii=False) == before


@pytest.mark.parametrize('font,text', [
    ('Calibri', 'office ffi fi'), ('Arial', 'مرحبا بالعالم'), ('Nirmala UI', 'क्षि नमस्ते दुनिया'),
    ('Leelawadee UI', 'น้ำ ที่นี่ ครับ'), ('Microsoft YaHei', '这波操作 Nice'), ('Arial', 'Wave AVATAR office')])
def test_the_kernel_finds_the_same_clusters(app, font, text):
    """``layout_text`` is not used for captions; it only vouches for Qt's clusters and places here."""
    from twobyteasr.playback import gpu_engine
    from twobyteasr.caption_style.glyph_sheet import caption_sheet, cut_points
    need(font)
    kernel = gpu_engine.module()
    if kernel is None or not hasattr(kernel, 'layout_text'):
        pytest.skip('the engine module is not built')
    kernel.register_font(font, (SYSTEM / FILES[font]).read_bytes(), 0)
    frame = {'v': 1, 'size': [9000, 400], 'text': text, 'style': {'font': font, 'size': 1000}, 'para': {'align': 'start'},
             'frame': {'x': 0, 'y': 0}, 'paint': {'fill': {'color': [1, 1, 1, 1]}}}
    clusters = json.loads(kernel.layout_text(json.dumps(frame)))['clusters']
    sheet = caption_sheet(build_visual_cue_snapshot(make(text, font), 'c').resolved_caption)
    assert cut_points(text, {cluster['start'] for cluster in clusters}) == sheet.edges
    for cluster in clusters:
        left, right = sheet.box(cluster['start'], cluster['end'])
        assert left == pytest.approx(cluster['x']/1000, abs=.02), text[cluster['start']:cluster['end']]
