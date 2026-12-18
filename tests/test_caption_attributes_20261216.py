"""粘贴属性 on captions (2026-12-16): what is drawn on one line goes to the others, part by part."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from twobyteasr.caption_style.caption_attributes import FONT, LOOK, PLACE, capture_caption, paste_caption_command
from twobyteasr.caption_style.motion_application import motion_command
from twobyteasr.caption_style.scoped_style import effective_layer_recipe, style_patch_command
from twobyteasr.caption_style.style_resolution import resolve_cue_visual
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_project_controller import load_project, save_project


@pytest.fixture
def project():
    cues = [StudioCue(name, start, start+900, text, 'S1') for name, start, text in (('a', 0, '第一句'), ('b', 1000, '第二句'), ('c', 2000, '第三句'))]
    project = SubtitleProject(StudioMedia('film.mp4', duration_ms=5000, width=1920, height=1080), speakers=[StudioSpeaker('S1')], cues=cues)
    project.validate()
    for fields, recipe in (({'font_family': 'SimHei', 'font_size': 88., 'bold': True}, None),
                           ({'primary_color': '#12AB34', 'outline_color': '#400000', 'outline_width': 7.}, None),
                           ({'position_x': 300, 'position_y': 200}, None),
                           ({}, {'outline': {'shadow': {'enabled': True, 'offset_x': 9, 'offset_y': 9, 'blur_radius': 4, 'opacity': .8}}})):
        style_patch_command(project, ['a'], fields, recipe_patch=recipe).redo()
    motion_command(project, ['a'], motion={'entry': {'type': 'fade', 'duration': 400}}).redo()
    style_patch_command(project, ['b'], {'font_size': 33., 'primary_color': '#777777'}).redo()
    return project


def cue(project, name):
    return next(cue for cue in project.cues if cue.id == name)


def drawn(project, name):
    found = cue(project, name)
    style = resolve_cue_visual(project, found).style
    recipe = effective_layer_recipe(project, found)
    return dict(font={key: getattr(style, key) for key in FONT}, place={key: getattr(style, key) for key in PLACE},
                look=({key: getattr(style, key) for key in LOOK}, recipe.outline, recipe.colors, recipe.background),
                motion=project.effects.get(found.effect_id), text=(found.text, found.start_ms, found.end_ms))


@pytest.mark.parametrize('groups', [{'font'}, {'look'}, {'place'}, {'motion'}, {'font', 'look', 'motion'}, {'font', 'look', 'place', 'motion'}])
def test_only_the_chosen_parts_go_over(project, groups, tmp_path):
    source, before = drawn(project, 'a'), {name: drawn(project, name) for name in 'bc'}
    paste = paste_caption_command(project, capture_caption(project, 'a'), groups, ['b', 'c'])
    paste.redo()
    save_project(project, tmp_path/'p.2byteproj')
    for holder in (project, load_project(tmp_path/'p.2byteproj')):
        for name in 'bc':
            now = drawn(holder, name)
            for part in ('font', 'look', 'place', 'motion'):
                assert now[part] == (source if part in groups else before[name])[part], (name, part)
            assert now['text'] == before[name]['text']
        assert drawn(holder, 'a') == source
    paste.undo()
    assert {name: drawn(project, name) for name in 'bc'} == before


def test_nothing_chosen_says_so(project):
    copied = capture_caption(project, 'a')
    with pytest.raises(ValueError, match='至少'):
        paste_caption_command(project, copied, set(), ['b'])
    with pytest.raises(ValueError, match='先选中'):
        paste_caption_command(project, copied, {'font'}, ['gone'])
    assert capture_caption(project, 'gone') is None
