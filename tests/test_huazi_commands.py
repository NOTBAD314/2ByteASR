"""Reviewed caption highlights preserve project content on a real Studio undo stack."""
from copy import deepcopy
from dataclasses import replace

import pytest
from PySide6.QtGui import QUndoStack
from twobyteasr.caption_design import huazi_styles
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.timeline.huazi_commands import command, remove_command


def project():
    p = SubtitleProject(media=StudioMedia(path='fixture.mp4', duration_ms=22000),
                        speakers=[StudioSpeaker('S00'), StudioSpeaker('S01', style_id='blue')],
                        cues=[StudioCue('a', 0, 2400, '第一句'), StudioCue('b', 7000, 9300, '反杀了'),
                              StudioCue('d', 20000, 21200, '终于赢了', speaker_id='S01', style_id='blue'),
                              StudioCue('c', 14000, 16100, '突然起飞', speaker_id='S01', style_id='blue')])
    p.styles.append(replace(p.styles[0], id='blue', name='blue'))
    p.validate()
    return p


def plan(look='comic'):
    return dict(looks=[look], palette=['#FFED22','#F08060'],
                items=[dict(id=n, word=word, look=look, size=size, position=pos, strength='strong', reason='反转')
                       for n, word, size, pos in [(2,'反杀','large','top'), (3,'起飞','small','right')]])


def test_apply_undo_remove():
    p = project()
    stack = QUndoStack()
    before = p.to_dict()
    stack.push(command(p, plan()))
    assert stack.count() == 1
    a, b, d, c = p.cues
    assert b.style_id == c.style_id and c.style_id in p.style_recipes
    assert b.transform['web_placement']['y'] == .18
    assert c.transform['web_placement']['x'] > .5
    assert c.appearance_override['text_marks'][0]['start'] == 2
    assert [(r.text, r.start_ms, r.end_ms) for r in p.cues] == [
        (r['text'], r['start_ms'], r['end_ms']) for r in before['cues']]
    assert a.style_id == 'default' and d.style_id == 'blue'
    generation = b.appearance_generation
    stack.undo()
    assert p.to_dict() == before
    stack.redo()
    assert b.appearance_generation > generation
    applied = p.to_dict()
    stack.push(remove_command(p))
    assert (b.style_id, c.style_id) == ('default','blue')
    assert not c.appearance_override and not c.transform
    assert not p.style_recipes and len(p.styles) == 2
    stack.undo()
    assert p.to_dict() == applied
    stack.undo()
    assert p.to_dict() == before


def test_protect_and_validate():
    p = project()
    p.cues[1].appearance_override = {'text_marks':[dict(start=0,end=1,italic=True)]}
    assert [r['protected'] for r in huazi_styles.rows(p)] == [False,True,False,False]
    before = deepcopy(p.cues)
    with pytest.raises(ValueError):
        command(p,plan())
    value = dict(plan(), explicit_ids=[2])
    value['items'][1]['word'] = '飞起'
    with pytest.raises(ValueError):
        command(p,value)
    assert p.cues == before
    command(p,dict(plan(), explicit_ids=[2])).redo()
    remove_command(p).redo()
    assert p.cues[1].appearance_override == before[1].appearance_override


@pytest.mark.parametrize('look', (*huazi_styles.caption_kits.KITS, 'hud-lock','vhs-signal'))
def test_all_designs(look):
    p = project()
    command(p, plan(look)).redo()
    assert len(p.style_recipes) == 1
    assert next(iter(p.style_recipes.values()))['webTheme']['palette']['accent'] == '#FFED22'


def test_fit():
    full = huazi_styles.placement(dict(size='xl', position='top'))
    small = huazi_styles.placement(dict(size='xl', position='top', fit=.35))
    assert full['scaleX'] > huazi_styles.SCALES['large']
    assert small['scaleY'] == full['scaleY'] * .35
    for bad in (float('nan'), .345, 1.1):
        with pytest.raises(ValueError):
            huazi_styles.placement(dict(size='xl',position='top',fit=bad))
