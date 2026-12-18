"""Portrait captions look in the workbench as they come out of the export (2026-12-18, a user:
「竖屏的话在字幕编辑界面的字体大小实际上和实际导出时候的字幕大小是不一样的，编辑页面很小导出页面很大」).

Every project designed its captions on 1920 × 1080. On a standing picture the workbench scaled
type by width and the export kept the design height: about three times larger. A project whose
picture has another shape now takes the export's canvas when it opens."""
import copy

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.exports.export_timeline import export_project_snapshot, write_export_ass
from twobyteasr.projects.caption_canvas import fit_design_canvas, picture_size
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
from twobyteasr.rendering.advanced_live_renderer import render_live_snapshot


@pytest.fixture(scope='module', autouse=True)
def application():
    yield QApplication.instance() or QApplication([])


def project(width, height, *, position_x=None):
    return SubtitleProject(media=StudioMedia('film.mp4', duration_ms=3000, width=width, height=height),
        styles=[SubtitleStyle('default', 'Base', font_family='Microsoft YaHei', font_size=52, shadow=0,
                              position_x=position_x)],
        cues=[StudioCue('one', 0, 3000, '竖屏字幕大小')],
        render_settings={'_cue_domain': 'timeline'})


def turned_phone_film(rotation):
    """A phone film stored lying down (1920 x 1080) with a turn written beside it."""
    p = project(1920, 1080)
    p.media_pool = [MediaAsset('film', 'film.mp4', duration_ms=3000,
                               video_metadata={'width': 1920, 'height': 1080, 'rotation': rotation})]
    return p


def ink_share(image):
    """Height of the drawn text as a share of the picture's height."""
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    rows = [y for y in range(image.height())
            if any(image.pixelColor(x, y).alpha() > 40 for x in range(0, image.width(), 2))]
    return (rows[-1] - rows[0] + 1) / image.height()


def workbench_share(p, width, height):
    """The caption scene draws a raster of the picture's shape (rendering/caption_scene.py)."""
    return ink_share(render_live_snapshot(build_visual_cue_snapshot(p, 'one'), width=width, height=height))


def export_share(p, width, height):
    out = export_project_snapshot(p, width=width, height=height)
    return ink_share(render_live_snapshot(build_visual_cue_snapshot(out, 'one', width=width, height=height),
                                          width=width, height=height))


def test_portrait_workbench_draws_captions_the_size_the_export_does():
    before = project(1080, 1920)
    exported = export_share(before, 1080, 1920)
    assert workbench_share(before, 821, 1460) < exported * .5          # the reported fault: a third
    fitted = project(1080, 1920)
    assert fit_design_canvas(fitted)
    assert fitted.render_settings['play_res_x'] == 608 and fitted.render_settings['play_res_y'] == 1080
    assert workbench_share(fitted, 821, 1460) == pytest.approx(exported, rel=.1)
    assert export_share(fitted, 1080, 1920) == pytest.approx(exported, rel=.02)


def test_landscape_projects_are_left_alone_and_a_second_open_changes_nothing():
    landscape = project(1920, 1080)
    assert not fit_design_canvas(landscape)
    assert 'play_res_x' not in landscape.render_settings
    portrait = project(1080, 1920)
    assert fit_design_canvas(portrait)
    settled = copy.deepcopy(portrait.to_dict())
    assert not fit_design_canvas(portrait)
    assert portrait.to_dict() == settled


def test_placed_captions_and_their_keys_stay_where_they_were_on_the_picture():
    p = project(1080, 1920, position_x=960)
    p.cues[0].transform = {
        'position_x': 480, 'position_y': 1500 / 1920 * 1080,
        'initial_layout': {'version': 1, 'position_x': 960, 'position_y': 980},
        'language_layers': {'translation': {'position_x': 1440, 'position_y': 900,
                                            'keyframes': {'position_x': [[0, 960, 'linear'], [1000, 1920, 'linear']],
                                                          'opacity': [[0, 1.0, 'linear']]}}}}
    p.studio_state['caption_group_transform'] = {'dx': 192, 'dy': -10, 'sx': 1, 'sy': 1}
    assert fit_design_canvas(p)
    third = 608 / 1920
    assert p.styles[0].position_x == pytest.approx(960 * third)
    transform = p.cues[0].transform
    assert transform['position_x'] == pytest.approx(480 * third)
    assert transform['position_y'] == pytest.approx(1500 / 1920 * 1080)        # heights stay
    assert transform['initial_layout']['position_x'] == pytest.approx(960 * third)
    layer = transform['language_layers']['translation']
    assert layer['position_x'] == pytest.approx(1440 * third)
    assert [point[1] for point in layer['keyframes']['position_x']] == pytest.approx([960 * third, 1920 * third])
    assert layer['keyframes']['opacity'] == [[0, 1.0, 'linear']]
    assert p.studio_state['caption_group_transform']['dx'] == pytest.approx(192 * third)


def test_the_export_of_an_opened_project_is_what_it_was(tmp_path):
    untouched = project(1080, 1920, position_x=900)
    untouched.cues[0].transform = {'position_x': 700, 'position_y': 900}
    opened = copy.deepcopy(untouched)
    assert fit_design_canvas(opened)
    write_export_ass(untouched, tmp_path / 'before.ass', width=1080, height=1920)
    write_export_ass(opened, tmp_path / 'after.ass', width=1080, height=1920)
    assert (tmp_path / 'before.ass').read_text('utf-8-sig') == (tmp_path / 'after.ass').read_text('utf-8-sig')


def test_a_phone_film_lying_down_with_a_turn_is_a_standing_picture():
    p = turned_phone_film(-90)
    assert picture_size(p) == (1080, 1920)
    assert fit_design_canvas(p)
    assert (p.render_settings['play_res_x'], p.render_settings['play_res_y']) == (608, 1080)


def test_the_workbench_canvas_is_the_same_picture():
    from twobyteasr.studio.project_canvas import canvas_size
    p = turned_phone_film(90)
    assert canvas_size(p) == picture_size(p) == (1080, 1920)
    assert canvas_size(None) is None


def test_opening_a_project_fits_its_canvas():
    from twobyteasr.projects.project_open_preparation import _prepare_document
    p = project(1080, 1920)
    _prepare_document(p)
    assert (p.render_settings['play_res_x'], p.render_settings['play_res_y']) == (608, 1080)
    assert p._prepared_open[4].render.play_res_x == 608          # the first revision is drawn on it
