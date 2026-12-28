"""The plate over the picture's own words stays with every kind of caption animation (2026-12-27).

``compile_ass`` wrote no plate for a caption whose motion is written letter by letter, and the painter of the
live preview had none at all. Checked here: the subtitle file, libass's picture of it, the preview's picture,
and the parts of a film whose words an advanced renderer draws."""
from __future__ import annotations

import copy
import pickle
import shutil
import subprocess
from dataclasses import replace
from types import SimpleNamespace

import pytest

from twobyteasr.caption_style.effect_dsl import validate_effect
from twobyteasr.caption_style.motion_catalog import ENTRY, EXIT, LOOP
from twobyteasr.caption_style.style_recipe import RecipeRoute
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.caption_style.word_animation import WORD_MODES
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.recognition.onscreen_text import OnscreenItem, cue_fields
from twobyteasr.rendering.ass_compiler import compile_ass, compile_ass_revision

WIDTH, HEIGHT = 640, 360
BOX = (.2, .3, .5, .12)
PLATE = (0x11, 0x22, 0x33)
PICTURE = (0xC8, 0x28, 0x1E)
# Inside the plate, clear of the words in its middle: the four corners and both ends.
ON_PLATE = [(125, 104), (450, 104), (125, 154), (450, 154), (130, 129), (445, 129)]
OFF_PLATE = [(110, 129), (465, 129), (288, 92), (288, 168)]
#: A gradient fill is beyond ASS: the words of such a caption go to the advanced renderers.
ADVANCED = dict(name='gradient', colors=dict(fill=dict(type='linear', angle=90, stops=[
    dict(offset=0, color='#FFFFFF'), dict(offset=1, color='#FFD166')])))
EFFECTS = {f'{part}-{motion.key}': {part: {'type': motion.key}}
           for part, motions in (('entry', ENTRY), ('exit', EXIT), ('loop', LOOP)) for motion in motions}
EFFECTS.update({f'word-{mode}': {'word_highlight': {'type': mode}} for mode in sorted(WORD_MODES)})
# One of each way a caption is written: whole line, moved line, letters, layered letters, words, leaving letters.
SAMPLES = ['entry-none', 'entry-float_up', 'entry-char_pop', 'entry-glitch_in', 'loop-loop_sway',
           'word-karaoke_wipe', 'word-word_reveal', 'exit-typewriter_out']


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def project_with(effect='entry-none', recipe=None, *, start=0, end=2000, **transform):
    fields, appearance = cue_fields(OnscreenItem('第一关', start, end, BOX, start), WIDTH, HEIGHT, 'median', '#112233')
    cue = StudioCue('sign', start, end, '第一关', effect_id='fx', transform=dict(fields, **transform),
                    appearance_override=appearance)
    project = SubtitleProject(StudioMedia('film.mp4', duration_ms=4000, width=WIDTH, height=HEIGHT), cues=[cue])
    project.render_settings.update(play_res_x=WIDTH, play_res_y=HEIGHT)
    project.effects['fx'] = validate_effect(EFFECTS[effect])
    if recipe:
        project.style_recipes[cue.style_id] = copy.deepcopy(recipe)
    return project


def is_plate(line):
    return line.startswith('Dialogue:') and r'\1c&H332211&' in line and 'm 0 0 l ' in line


def rows_of(ass, cue_id='sign'):
    """The lines of one caption, without the note that announces it."""
    lines = ass.splitlines()
    start = lines.index(f'; CollisionCue={cue_id}') + 1
    stop = next((n for n in range(start, len(lines)) if lines[n].startswith('; CollisionCue=')), len(lines))
    return lines[start:stop]


# -- the subtitle file --------------------------------------------------------------------------------------

@pytest.mark.parametrize('effect', EFFECTS)
def test_every_animation_writes_one_plate_before_and_under_its_own_rows(app, effect):
    project = project_with(effect)
    for ass in (compile_ass(project), compile_ass_revision(StudioRevisionStore(project).render)):
        rows = rows_of(ass)
        assert sum(map(is_plate, rows)) == 1
        # Before any note or event of the caption's own: a note such as "; CaptionPart=" claims the rows after it.
        assert is_plate(rows[0])
        events = [row for row in rows if row.startswith('Dialogue:')]
        assert len(events) > 1
        layers = [int(row.split(':')[1].split(',')[0]) for row in events]
        assert layers[0] <= min(layers[1:])         # one layer is painted in file order
        assert events[0].split(',')[1:3] == ['0:00:00.00', '0:00:02.00']


def test_animation_does_not_change_the_plate(app):
    plates = {next(row for row in rows_of(compile_ass(project_with(effect))) if is_plate(row)).split(',', 9)[-1]
              for effect in SAMPLES}
    assert len(plates) == 1


def test_times_between_centiseconds_keep_the_plate(app):
    rows = rows_of(compile_ass(project_with('entry-char_pop', start=503, end=1507)))
    assert is_plate(rows[0]) and rows[0].split(',')[1:3] == ['0:00:00.50', '0:00:01.51']


@pytest.mark.parametrize('effect', ['entry-none', 'entry-char_pop', 'loop-loop_sway'])
def test_the_translation_line_puts_no_second_plate_on_the_original_line(app, effect):
    project = project_with(effect)
    project.generation_metadata['translations'] = {'sign': 'Level one'}
    project.studio_state['bilingual'] = {'mode': 'bilingual'}
    ass = compile_ass(project)
    assert is_plate(rows_of(ass)[0])
    assert not any(map(is_plate, rows_of(ass, 'sign#tr')))
    # With the original line switched off the plate comes with the translation: the picture still has the words.
    project.studio_state['subtitle_track_visibility'] = {project.cues[0].speaker_id: False}
    ass = compile_ass(project)
    assert '; CollisionCue=sign\n' not in ass
    assert is_plate(rows_of(ass, 'sign#tr')[0])


def test_a_caption_without_a_plate_gets_none(app):
    project = project_with('entry-char_pop')
    project.cues[0].transform['onscreen_text'].pop('plate_color')
    assert not any(map(is_plate, compile_ass(project).splitlines()))


# -- pictures -----------------------------------------------------------------------------------------------

def close(pixel, colour, tolerance=24):
    return all(abs(a - b) <= tolerance for a, b in zip(pixel, colour))


def assert_plate(pixel_at, what, on=ON_PLATE, off=OFF_PLATE):
    assert all(close(pixel_at(*point), PLATE) for point in on), (what, [pixel_at(*point) for point in on])
    assert all(close(pixel_at(*point), PICTURE) for point in off), (what, [pixel_at(*point) for point in off])


def assert_words_on_plate(pixel_at, what):
    lit = sum(min(pixel_at(x, y)[:2]) > 150 for y in range(110, 150, 2) for x in range(200, 380, 2))
    assert lit > 40, (what, lit)


def libass_picture(ass, tmp_path, milliseconds):
    from PIL import Image
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('no ffmpeg on this computer')
    (tmp_path / 'captions.ass').write_text(ass, encoding='utf-8-sig')
    colour = '0x%02X%02X%02X' % PICTURE
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s={WIDTH}x{HEIGHT}:r=50:d=3,format=rgb24',
                    '-vf', 'ass=filename=captions.ass,format=rgb24', '-ss', str(milliseconds/1000), '-frames:v', '1', 'frame.png'],
                   check=True, cwd=tmp_path, timeout=60)
    with Image.open(tmp_path / 'frame.png') as image:
        return image.convert('RGB').getpixel, image.size


@pytest.mark.parametrize('effect', SAMPLES)
def test_libass_shows_the_words_on_the_plate(app, tmp_path, effect):
    ass = compile_ass(project_with(effect))
    for milliseconds in (20, 1000, 1960):
        pixel, _ = libass_picture(ass, tmp_path, milliseconds)
        at = lambda x, y: pixel((x, y))
        assert_plate(at, (effect, milliseconds))
        if milliseconds == 1000:
            assert_words_on_plate(at, effect)


def prepared(project, cue, **fields):
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    snapshot = build_visual_cue_snapshot(project, cue.id, width=WIDTH, height=HEIGHT, resolved_cue=cue)
    return PreparedCaption(snapshot, snapshot.stable_hash(), RecipeRoute('native', ()), **fields)


def preview_picture(items, milliseconds, size=(WIDTH, HEIGHT), **options):
    """What the live preview shows over the picture: a pixel reader in project pixels, and the painter's rows."""
    from PySide6.QtGui import QColor, QImage, QPainter
    from twobyteasr.rendering.caption_scene import SceneRasterizer
    captions, rows = SceneRasterizer().frame(items, milliseconds, *size, **options)
    assert all(row['status'] == 'rendered' for row in rows), rows
    image = QImage(*size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(*PICTURE))
    painter = QPainter(image)
    painter.drawImage(0, 0, captions)
    painter.end()
    return (lambda x, y: image.pixelColor(round(x*size[0]/WIDTH), round(y*size[1]/HEIGHT)).getRgb()[:3]), rows


@pytest.mark.parametrize('effect', EFFECTS)
def test_the_preview_shows_the_plate_with_every_animation(app, effect):
    project = project_with(effect)
    item = prepared(project, project.cues[0])
    for milliseconds in (0, 1000, 1990):
        at, _ = preview_picture([('sign', item)], milliseconds)
        assert_plate(at, (effect, milliseconds))
        if milliseconds == 1000:
            assert_words_on_plate(at, effect)


def test_the_caption_process_paints_the_same_plate(app):
    """Playing animations are painted in a process of their own; captions reach it pickled."""
    project = project_with('entry-char_pop')
    item = pickle.loads(pickle.dumps(prepared(project, project.cues[0])))
    at, _ = preview_picture([('sign', item)], 1000, size=(WIDTH//2, HEIGHT//2), measure_cue_geometry=False)
    assert_plate(at, 'process')


def test_the_plate_lies_under_its_own_words_only(app):
    """Another caption painted before it is covered where they overlap, one painted after it is not."""
    project = project_with('loop-loop_sway')
    sign = project.cues[0]
    fields = dict(position_x=230, position_y=155, alignment=5, position_locked=True)
    other = StudioCue('other', 0, 2000, '主字幕', transform=fields,
                      appearance_override=dict(font_size=30, outline_width=0, shadow=0, primary_color='#00FF00'))
    project.cues.append(other)
    items = {cue.id: prepared(project, cue) for cue in project.cues}

    def green(order):
        at, _ = preview_picture([(key, items[key]) for key in order], 1000)
        return sum(at(x, y)[1] > 180 and at(x, y)[0] < 90 for y in range(125, 156, 2) for x in range(180, 280, 2))
    assert green(['other', 'sign']) == 0 < green(['sign', 'other'])
    assert sign.id == 'sign'


def test_the_preview_puts_one_plate_under_both_languages(app):
    from twobyteasr.caption_style.bilingual_layout import project_display_cues
    project = project_with()
    project.generation_metadata['translations'] = {'sign': 'Level one'}
    project.studio_state['bilingual'] = {'mode': 'bilingual'}
    original, translation = project_display_cues(project)
    pair = [('sign', prepared(project, original)), ('sign#tr', prepared(project, translation))]
    at, _ = preview_picture(pair, 1000)
    assert_words_on_plate(at, 'original line')
    at, _ = preview_picture(pair[1:], 1000)             # the original line is switched off
    assert_plate(at, 'translation alone', off=OFF_PLATE[:2] + OFF_PLATE[3:])


def test_a_drag_moves_the_words_and_leaves_the_plate(app):
    project = project_with()
    pose = dict(position_x=480, position_y=290, scale_x=100, scale_y=100, rotation=0)
    at, rows = preview_picture([('sign', prepared(project, project.cues[0], interaction_transform=pose))], 1000)
    assert_plate(at, 'dragged')
    left, top, width, height = rows[0]['bounds']        # handles go around the words, not around the plate
    assert left > 380 and top > 240 and width < 180 and height < 90


@pytest.mark.parametrize('transform', [
    dict(caption_keys=dict(position_x=[[0, 200, 'linear'], [2000, 400, 'linear']])),
    dict(caption_keys=dict(scale_x=[[0, 100, 'linear'], [2000, 60, 'linear']], scale_y=[[0, 100, 'linear'], [2000, 60, 'linear']])),
    dict(caption_keys=dict(rotation=[[0, 0, 'linear'], [2000, 20, 'linear']])),
    dict(caption_opacity=.5), dict(rotation=10), dict(position_x=450, position_y=300)],
    ids=['moved', 'shrunk', 'turned', 'faded', 'tilted', 'elsewhere'])
@pytest.mark.parametrize('effect', ['entry-none', 'entry-char_pop'])
def test_preview_and_libass_agree_about_the_plate(app, tmp_path, effect, transform):
    project = project_with(effect, **transform)
    burned, _ = libass_picture(compile_ass(project), tmp_path, 1000)
    shown, _ = preview_picture([('sign', prepared(project, project.cues[0]))], 1000)

    share = transform.get('caption_opacity', 1.)
    colour = [round(plate*share + picture*(1-share)) for plate, picture in zip(PLATE, PICTURE)]

    def edges(at):
        """Leftmost, topmost, rightmost and lowest pixel of the plate, and how many it has."""
        hit = [(x, y) for y in range(0, HEIGHT, 2) for x in range(0, WIDTH, 2) if close(at(x, y), colour, 16)]
        return [f(point[axis] for point in hit) for f in (min, max) for axis in (0, 1)], len(hit)
    (burned_ends, burned_area), (shown_ends, shown_area) = edges(lambda x, y: burned((x, y))), edges(shown)
    assert all(abs(a - b) <= 4 for a, b in zip(burned_ends, shown_ends)), (burned_ends, shown_ends)
    assert abs(burned_area - shown_area) < .05*burned_area


SMALLER = {
    'made smaller': dict(scale_x=60, scale_y=60),
    'one side only': dict(scale_x=100, scale_y=40),
    'smaller and faded': dict(scale_x=60, scale_y=60, caption_opacity=.999),
    'smaller while moving': dict(scale_x=60, scale_y=60, caption_keys=dict(position_y=[[0, 129, 'linear'], [2000, 129, 'linear']])),
    'shrinks': dict(caption_keys=dict(scale_x=[[0, 100, 'linear'], [900, 60, 'linear']], scale_y=[[0, 100, 'linear'], [900, 60, 'linear']])),
    'shrinks elsewhere': dict(position_x=500, position_y=300, caption_keys=dict(
        scale_x=[[0, 100, 'linear'], [900, 60, 'linear']], scale_y=[[0, 100, 'linear'], [900, 60, 'linear']])),
    'grows': dict(scale_x=60, scale_y=60, caption_keys=dict(
        scale_x=[[0, 60, 'linear'], [900, 90, 'linear']], scale_y=[[0, 60, 'linear'], [900, 90, 'linear']])),
    'made larger': dict(scale_x=160, scale_y=160)}


@pytest.mark.parametrize('transform', SMALLER.values(), ids=SMALLER)
@pytest.mark.parametrize('effect', ['entry-none', 'entry-char_pop', 'loop-loop_sway'])
def test_a_scaled_caption_still_has_a_plate_as_large_as_the_original_words(app, tmp_path, effect, transform):
    """A caption at 60% had a plate at 60%, and the words of the picture showed beside it."""
    project = project_with(effect, **transform)
    burned, _ = libass_picture(compile_ass(project), tmp_path, 1000)
    assert_plate(lambda x, y: burned((x, y)), 'libass')
    at, _ = preview_picture([('sign', prepared(project, project.cues[0]))], 1000)
    assert_plate(at, 'preview')


def test_the_words_of_a_scaled_caption_are_still_scaled(app):
    def width(**transform):
        project = project_with(**transform)
        return preview_picture([('sign', prepared(project, project.cues[0]))], 1000)[1][0]['bounds'][2]
    assert width(scale_x=50, scale_y=50) == pytest.approx(width()/2, abs=3)


def test_a_scaled_advanced_caption_keeps_its_plate_in_the_film(app, tmp_path):
    from twobyteasr.rendering.advanced_renderer import _native_segment_project
    segment = _native_segment_project(project_with('entry-char_pop', ADVANCED, scale_x=60, scale_y=60), 0, 2000)
    burned, _ = libass_picture(compile_ass(segment), tmp_path, 1000)
    assert_plate(lambda x, y: burned((x, y)), 'advanced')


@pytest.mark.parametrize('scale', [100, 60])
def test_a_plate_shrinks_with_a_parent(app, tmp_path, scale):
    """The parent can be the clip that holds the words: then they shrink as well."""
    from twobyteasr.caption_style import caption_parents
    from twobyteasr.projects.studio_project import VideoTransform
    from tests.test_caption_parents import film, null
    project = film(project_with('entry-char_pop', scale_x=scale, scale_y=scale).cues[0], size=(WIDTH, HEIGHT))
    project.effects['fx'] = validate_effect(EFFECTS['entry-char_pop'])
    caption_parents.bind(project, ['sign'], 'null', 0)
    null(project).transform = VideoTransform(scale_x=.5, scale_y=.5)
    burned, _ = libass_picture(compile_ass(project), tmp_path, 1000)
    carrier = caption_parents.Carriers(project).of('sign')
    shown, _ = preview_picture([('sign', prepared(project, project.cues[0], follow=carrier))], 1000)
    half = lambda x, y: (WIDTH/2 + (x-WIDTH/2)/2, HEIGHT/2 + (y-HEIGHT/2)/2)      # around the middle of the frame
    assert_plate(lambda x, y: burned(tuple(map(round, half(x, y)))), 'libass')
    assert_plate(lambda x, y: shown(*half(x, y)), 'preview')


def plate_corners(at):
    """The outermost points of the plate: leftmost, topmost, rightmost, lowest, each as (x, y)."""
    hit = [(x, y) for y in range(0, HEIGHT, 2) for x in range(0, WIDTH, 2) if close(at(x, y), PLATE, 16)]
    return [pick(hit, key=lambda point: point[axis])[axis] for pick in (min, max) for axis in (0, 1)]


@pytest.mark.parametrize('effect', ['entry-none', 'entry-char_pop'])
def test_the_plate_of_a_turned_caption_with_keys_for_its_angle_lies_straight(app, tmp_path, effect):
    """The file turned it by the whole angle of the caption, off the words; the preview did not."""
    project = project_with(effect, rotation=30, caption_keys=dict(rotation=[[0, 30, 'linear'], [2000, 30, 'linear']]))
    burned, _ = libass_picture(compile_ass(project), tmp_path, 1000)
    assert_plate(lambda x, y: burned((x, y)), 'libass')
    at, _ = preview_picture([('sign', prepared(project, project.cues[0]))], 1000)
    assert_plate(at, 'preview')


def test_a_plate_turns_only_as_far_as_the_keys_turn_the_caption(app, tmp_path):
    turned = project_with('entry-char_pop', rotation=15, caption_keys=dict(rotation=[[0, 15, 'linear'], [2000, 35, 'linear']]))
    straight = project_with('entry-char_pop', caption_keys=dict(rotation=[[0, 0, 'linear'], [2000, 20, 'linear']]))
    corners = []
    for project in (turned, straight):
        burned, _ = libass_picture(compile_ass(project), tmp_path, 1000)
        at, _ = preview_picture([('sign', prepared(project, project.cues[0]))], 1000)
        corners += [plate_corners(lambda x, y: burned((x, y))), plate_corners(at)]
    assert all(row == pytest.approx(corners[0], abs=4) for row in corners[1:]), corners


def test_a_turned_parent_turns_the_plate_of_a_turned_caption_as_far_as_itself(app, tmp_path):
    from twobyteasr.caption_style import caption_parents
    from twobyteasr.projects.studio_project import VideoTransform
    from tests.test_caption_parents import film, null
    corners = []
    for rotation in (0, 15):
        project = film(project_with(rotation=rotation).cues[0], size=(WIDTH, HEIGHT))
        project.effects['fx'] = validate_effect(EFFECTS['entry-none'])
        caption_parents.bind(project, ['sign'], 'null', 0)
        null(project).transform = VideoTransform(rotation=20.)
        burned, _ = libass_picture(compile_ass(project), tmp_path, 1000)
        carrier = caption_parents.Carriers(project).of('sign')
        shown, _ = preview_picture([('sign', prepared(project, project.cues[0], follow=carrier))], 1000)
        corners += [plate_corners(lambda x, y: burned((x, y))), plate_corners(shown)]
    assert all(row == pytest.approx(corners[0], abs=4) for row in corners[1:]), corners


@pytest.mark.parametrize('keys, change', [
    (dict(position_x=[[0, 260, 'linear'], [2000, 260, 'linear']]), dict(position_x=330.)),
    (dict(rotation=[[0, 0, 'linear'], [2000, 40, 'linear']]), dict(position_x=330.)),
    (dict(rotation=[[0, 0, 'linear'], [2000, 40, 'linear']]), dict(rotation=5.)),
    (dict(position_x=[[0, 260, 'linear'], [2000, 260, 'linear']]), dict(scale_x=60., scale_y=60.))],
    ids=['place with keys', 'place of a turning caption', 'angle with keys', 'size'])
def test_a_plate_does_not_jump_when_a_dragged_caption_is_let_go(app, keys, change):
    """What has keyframes gets one more where the drag ends, everything else is simply set."""
    from twobyteasr.caption_style.caption_keyframes import put, snapshot_pose
    project = project_with(caption_keys=keys)
    item = prepared(project, project.cues[0])
    drag = {**snapshot_pose(item.snapshot, 1000), **change}
    dragged, _ = preview_picture([('sign', replace(item, interaction_transform=drag))], 1000)
    after = copy.deepcopy(keys)
    plain = {}
    for name, value in change.items():
        put(after, name, 1000, value) if name in after else plain.update({name: value})
    released = project_with(caption_keys=after, **plain)
    let_go, _ = preview_picture([('sign', prepared(released, released.cues[0]))], 1000)
    assert plate_corners(dragged) == pytest.approx(plate_corners(let_go), abs=2)


def test_preview_and_libass_agree_about_the_plate_of_a_caption_with_a_parent(app, tmp_path):
    from twobyteasr.caption_style import caption_parents
    from twobyteasr.projects.studio_project import VideoTransform
    from tests.test_caption_parents import film, null
    sign = project_with('entry-char_pop').cues[0]
    project = film(sign, size=(WIDTH, HEIGHT))
    project.effects['fx'] = validate_effect(EFFECTS['entry-char_pop'])
    caption_parents.bind(project, ['sign'], 'null', 0)
    null(project).transform = VideoTransform(position_x=.6, position_y=.6)
    burned, _ = libass_picture(compile_ass(project), tmp_path, 1000)
    carrier = caption_parents.Carriers(project).of('sign')
    shown, _ = preview_picture([('sign', prepared(project, project.cues[0], follow=carrier))], 1000)
    for x, y in ON_PLATE:                               # a tenth of the frame to the right and down
        assert close(shown(x+64, y+36), PLATE) and close(burned((x+64, y+36)), PLATE)
    for x, y in OFF_PLATE:
        assert close(shown(x+64, y+36), PICTURE) and close(burned((x+64, y+36)), PICTURE)


def test_words_drawn_by_the_browser_lie_on_the_plate(app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage
    from twobyteasr.rendering.caption_scene import SceneRasterizer
    words = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
    words.fill(Qt.GlobalColor.transparent)
    for x in range(250, 300):
        for y in range(120, 140):
            words.setPixelColor(x, y, QColor('white'))
    browser = SimpleNamespace(retain=lambda keys: None, get=lambda *request: (words, ''))
    project = project_with()
    item = replace(prepared(project, project.cues[0], web=object()), route=RecipeRoute('remotion', ()))
    captions, rows = SceneRasterizer(browser).frame([('sign', item)], 1000, WIDTH, HEIGHT)
    at = lambda x, y: captions.pixelColor(x, y).getRgb()
    assert rows[0]['status'] == 'rendered' and rows[0]['bounds'] == [250, 120, 50, 20]
    assert at(275, 130) == (255, 255, 255, 255)
    assert all(at(*point) == (*PLATE, 255) for point in ON_PLATE)
    assert all(at(*point)[3] == 0 for point in OFF_PLATE)


# -- what else reads the caption ----------------------------------------------------------------------------

def test_only_a_plate_changes_the_identity_of_a_caption(app):
    project = project_with()
    snapshot = build_visual_cue_snapshot(project, 'sign', width=WIDTH, height=HEIGHT)
    bare = replace(snapshot, onscreen_plate=None)
    other = replace(snapshot, onscreen_plate=(*snapshot.onscreen_plate[:4], '#445566'))
    assert len({item.stable_hash() for item in (snapshot, bare, other)}) == 3
    assert snapshot.glyph_hash() == bare.glyph_hash() and snapshot.pixel_hash() == bare.pixel_hash()


def test_the_selection_frame_is_measured_around_the_words(app, monkeypatch):
    from twobyteasr.projects.studio_project import studio_data_root
    from twobyteasr.studio.selection_geometry import measure_native
    from twobyteasr.system import processes
    seen = []

    def run(_command, **_options):
        folder = studio_data_root()/'cache/selection-geometry'
        seen.extend(path.read_text('utf-8-sig') for path in folder.glob('*/selected.ass'))
        raise RuntimeError('measured')
    monkeypatch.setattr(processes, 'run_hidden_subprocess', run)
    project = project_with('entry-char_pop')
    authored = project.cues[0].transform
    with pytest.raises(RuntimeError, match='measured'):
        measure_native(project, 'sign', WIDTH, HEIGHT)
    assert len(seen) == 1 and '; CollisionCue=sign' in seen[0]
    assert not any(map(is_plate, seen[0].splitlines()))
    assert authored['onscreen_text']['plate_color'] == '#112233'


# -- captions the advanced renderers draw -------------------------------------------------------------------

def test_the_film_part_of_an_advanced_caption_holds_its_plate_only(app):
    from twobyteasr.rendering.advanced_renderer import _native_segment_project
    project = project_with('entry-char_pop', ADVANCED, start=1000, end=3000)
    segment = _native_segment_project(project, 1500, 4000)
    rows = rows_of(compile_ass(segment))
    events = [row for row in rows if row.startswith('Dialogue:')]
    assert len(events) == 1 and is_plate(events[0])
    assert events[0].split(',')[1:3] == ['0:00:00.00', '0:00:01.50']
    assert 'plate_only' not in project.cues[0].transform['onscreen_text']
    project.cues[0].transform['onscreen_text'].pop('plate_color')
    assert _native_segment_project(project, 1500, 4000).cues == []      # nothing for ASS to draw, as before


@pytest.mark.parametrize('effect, recipe', [('entry-char_pop', None), ('entry-none', ADVANCED)])
def test_a_saved_frame_has_the_plate(app, tmp_path, effect, recipe):
    from PIL import Image
    from twobyteasr.exports.frame_export import save_project_frame
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('no ffmpeg on this computer')
    graph = dict(width=WIDTH, height=HEIGHT, media_pool=[], video_tracks=[])
    save_project_frame(project_with(effect, recipe), graph, 1000, str(tmp_path), 'still', ffmpeg=ffmpeg)
    with Image.open(next(tmp_path.glob('still*.png'))) as image:
        at = lambda x, y, pixels=image.convert('RGB'): pixels.getpixel((x, y))
    assert all(close(at(*point), PLATE) for point in ON_PLATE)
    assert all(close(at(*point), (0, 0, 0)) for point in OFF_PLATE)     # no clip: a black picture
    assert_words_on_plate(at, 'still')


def test_an_advanced_caption_on_a_plate_is_shown_by_the_scene(app, monkeypatch):
    """Alone on screen it was drawn by a renderer that knows no plate, with the subtitle track switched off."""
    from tests.test_caption_scene_handoff import _page
    from twobyteasr.rendering.caption_scene import CaptionScene
    page = _page()
    page.project.render_settings.pop('_cue_domain')         # source-timed captions: one alone needs no scene
    monkeypatch.setattr(page.video, 'set_native_subtitle_visible', lambda visible: page.video.calls.append(('native', visible)))
    cue = page.project.cues[0]
    scene = CaptionScene(page)
    try:
        assert not scene.present([cue], 100) and not scene.active
        plate = dict(onscreen_text=dict(box=list(BOX), plate_color='#112233'))
        cue.transform = plate
        assert not scene.present([cue], 100) and not scene.active       # the player's subtitle track draws both
        page.project.style_recipes[cue.style_id] = copy.deepcopy(ADVANCED)
        cue.transform = {}
        assert not scene.present([cue], 100) and not scene.active
        cue.transform = plate
        assert scene.present([cue], 100) and scene.active
        assert ('native', False) in page.video.calls
    finally:
        scene.close()
        scene.thread.join(3)
