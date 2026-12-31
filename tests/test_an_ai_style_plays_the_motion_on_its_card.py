"""套用 AI 圖形樣式後，預覽與匯出播的是樣式卡上看到的動效；在動效頁自己選的仍然優先。

套用時會另外存一份「彈出」給舊格式交換用。那不是使用者的選擇，不能蓋掉樣式自己的動效。
"""
import copy
import inspect

import pytest

from tests.test_p74d_applied_visual_multitrack import _app, _isolated_localappdata  # noqa: F401  後者自動套用
from twobyteasr.caption_design import visual_design_graph as graphs
from twobyteasr.caption_style.motion_application import motion_command
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project

CARDS = sorted(name for name, make in vars(graphs).items()
               if name.endswith('_graph') and inspect.isfunction(make) and not inspect.signature(make).parameters
               and make().to_dict()['motionGraph']['tracks'])
STORED = {'entry': {'type': 'pop', 'duration': 180}, 'exit': {'type': 'none'}}          # 套用樣式時一起存的
FADE = {'entry': {'type': 'fade', 'duration': 240}, 'exit': {'type': 'none'}}
NOTHING = {'entry': {'type': 'none'}, 'exit': {'type': 'none'}}


def styled(card='glitch_graph', effect=STORED):
    _app()
    project = SubtitleProject(media=StudioMedia(path='', duration_ms=8_000, width=1280, height=720),
                              cues=[StudioCue('cue', 400, 2_400, '故障字幕'), StudioCue('other', 3_000, 5_000, '普通字幕')])
    project.validate()
    project.style_recipes['ai'] = graphs.style_recipe_from_graph(getattr(graphs, card)()).to_dict()
    project.effects['stored'] = copy.deepcopy(effect)
    cue = project.cues[0]
    cue.style_id = cue.base_preset_id = 'ai'
    cue.effect_id = 'stored'
    return project


def card_motion(project):
    return project.style_recipes['ai']['visualGraph']['motionGraph']['tracks']


def shown(project, cue='cue'):
    return build_visual_cue_snapshot(project, cue, width=640, height=360)


def played(project, cue='cue'):
    return (shown(project, cue).motion_recipe.get('graph') or {}).get('tracks') or []


def choose(project, **choice):
    command = motion_command(project, ['cue'], **choice)
    command.redo()
    return command


def test_there_are_cards_with_a_motion_of_their_own():
    assert {'glitch_graph', 'comic_burst_graph', 'manga_impact_graph'} <= set(CARDS)


@pytest.mark.parametrize('card', CARDS)
def test_every_built_in_card_plays_what_it_shows(card):
    project = styled(card)
    assert played(project) == card_motion(project)
    assert shown(project).style_recipe['visualGraph']['motionGraph']['tracks'] == card_motion(project)


def test_after_saving_and_opening_the_same_motion_plays(tmp_path):
    project = styled()
    before = played(project)
    again = load_project(save_project(project, tmp_path / 'a.2byteproj'))
    assert played(again) == before == card_motion(again)


@pytest.mark.parametrize('choice', [FADE, {'entry': {'type': 'pop', 'duration': 180}, 'exit': {'type': 'none'}}])
def test_a_motion_chosen_on_the_motion_page_plays_instead(choice):
    project, plain = styled(), styled()
    plain.cues[0].style_id = plain.cues[0].base_preset_id = 'default'
    choose(project, motion=choice)
    choose(plain, motion=choice)
    assert played(project) == played(plain) != card_motion(project)


def test_no_motion_chosen_on_the_motion_page_keeps_the_caption_still():
    project = styled()
    choose(project, motion=NOTHING)
    assert played(project) == []


def test_undoing_that_choice_brings_the_motion_of_the_card_back():
    project = styled()
    command = choose(project, motion=FADE)
    chosen = played(project)
    command.undo()
    assert played(project) == card_motion(project)
    command.redo()
    assert played(project) == chosen


def test_marking_words_leaves_the_motion_of_the_card():
    project = styled()
    choose(project, words={'type': 'word_pop', 'color': '#FFD166'})
    assert played(project) == card_motion(project)


def test_a_card_without_motion_of_its_own_plays_the_stored_entrance():
    project = styled()
    project.style_recipes['ai']['visualGraph']['motionGraph'] = {'tracks': []}
    project.style_recipes['ai']['motion'] = {'mode': 'none'}
    ordinary = styled()
    ordinary.cues[0].style_id = ordinary.cues[0].base_preset_id = 'default'
    assert played(project) == played(ordinary) != []


def test_the_caption_next_to_it_is_not_touched():
    project = styled()
    assert played(project, 'other') == []


def test_applied_in_the_studio_the_card_plays_and_the_motion_page_says_so(tmp_path, monkeypatch):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    media = tmp_path / 'clip.mp4'
    media.write_bytes(b'mp4')
    project = SubtitleProject(media=StudioMedia(path=str(media), duration_ms=8_000, width=1280, height=720),
                              cues=[StudioCue('cue', 400, 2_400, '故障字幕')])
    project.validate()
    _app()
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, 'load', lambda *_a, **_k: None)
    monkeypatch.setattr(page, '_generate_waveform', lambda *_a, **_k: None)
    monkeypatch.setattr(page, '_generate_project_waveforms', lambda *_a, **_k: None)
    try:
        page.open_project(save_project(project, tmp_path / 'demo.2byteproj'))
        page.selected_cue_id = 'cue'
        before = played(page.project)
        recipe = graphs.style_recipe_from_graph(graphs.glitch_graph())
        assert page._apply_style_recipe('cue', recipe)
        applied = next(cue for cue in page.project.cues if cue.id == 'cue')
        tracks = page.project.style_recipes[applied.style_id]['visualGraph']['motionGraph']['tracks']
        assert tracks and played(page.project) == tracks
        page._load_style_inspector()
        assert page.effect_preset.currentData() == 'visual_graph'
        page.undo_stack.undo()
        assert played(page.project) == before
        page.undo_stack.redo()
        assert played(page.project) == tracks
    finally:
        page.close_page()
        page.deleteLater()
