import copy
import json
import os
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest

from twobyteasr.caption_design.caption_card_ui import examples
from twobyteasr.caption_design.caption_components import compose


def unfinished(folder,media=()):
    """A task saved before 2026-12-31, while one work still brought its own study pictures."""
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    from PIL import Image
    atlas=folder/'atlas.jpg';Image.new('RGB',(16,16),'#263B3E').save(atlas)
    ledger=ThemeLedger(folder/'task','小丑牌',references=[*media,(atlas,'style-reference')])
    ledger.value['style_reference']=dict(theme='Balatro',manifest=dict(categories={'panels_buttons':'x'},primary_source='somewhere',
        observations=['浅色窗叠在厚灰框里'],transfer=['标签扣在框边']))
    return ledger


@pytest.mark.parametrize('prompt', ['Balatro','小丑牌风','赌场纸牌风','传奇卡牌风','冰雪主题'])
def test_no_subject_brings_pictures_or_a_fixed_trio_of_its_own(prompt,tmp_path):
    from twobyteasr.caption_design.authored_prompt import assemble
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    ledger=ThemeLedger(tmp_path,prompt)
    ledger.value.update(requested_candidates=3,component_drafts=True)
    message,receipt=assemble(ledger)
    assert ledger.value['theme']=='user-defined' and 'style_reference' not in receipt['components']
    assert '倍率封签' not in message and '筹码压印' not in message


@pytest.mark.parametrize('index',[0,1,2])
def test_v3_roundtrip_has_semantic_text_and_full_motion(index):
    from twobyteasr.caption_design.web_theme import WebThemeDocument, theme_archive_html
    from twobyteasr.caption_design.source_artifact import frame, to_theme
    parts=dict(HTML='',CSS='',STAGE_CSS='',PARAMETERS=json.dumps({'components':dict(examples()[index],emphasis=['自动战斗'])}))
    theme, receipt=to_theme(frame(parts,'test'),'test',{'name':'纸牌字幕'})
    theme=WebThemeDocument.from_dict(theme).to_dict()
    assert receipt['component_definition']['version']==3
    assert '{{words}}' in theme['cueHtml'] and '.bui-copy .wt-focus' in theme['cueCss']
    tracks=theme['motionSpec']['tracks']
    assert {t['phase'] for t in tracks}=={'build','breathe','resolve'}
    assert all(t['end']<=.97 for t in tracks if t['phase']=='resolve')
    assert sum(t['phase']=='resolve' for t in tracks)>=6
    assert any(t['selector']=='.bui-glint' and t['phase']=='breathe' and t['durationMs']>=700 for t in tracks)
    assert theme_archive_html(theme,sample_text='这种就属于是点了自动战斗',duration_seconds=1.5)


def test_an_unfinished_task_keeps_its_saved_pictures_in_order(tmp_path):
    from twobyteasr.caption_design.caption_creative_pipeline import saved_reference_images
    from PIL import Image
    media=tmp_path/'media.png';Image.new('RGB',(16,16),'white').save(media)
    ledger=unfinished(tmp_path,[(media,'current-media')])
    rows=ledger.value['reference_files'];order=[rows[1]['sha256'],rows[0]['sha256']]
    ledger.value['provider_inputs']=[dict(pixels_attached=True,attached_reference_sha256=order)]
    restored=saved_reference_images(ledger)
    assert restored[0]['image_url']['url'].startswith('data:image/jpeg;base64,')
    assert restored[1]['image_url']['url'].startswith('data:image/png;base64,')
    import base64,hashlib
    assert [hashlib.sha256(base64.b64decode(p['image_url']['url'].split(',')[1])).hexdigest() for p in restored]==order
    Path(rows[1]['path']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='改变'):
        saved_reference_images(ledger)


def test_an_unfinished_task_goes_on_with_its_saved_observations(tmp_path):
    from twobyteasr.caption_design.authored_prompt import assemble
    ledger=unfinished(tmp_path)
    ledger.value.update(requested_candidates=3,component_drafts=True,creative_context={'subtitle_text':'这种就属于是点了自动战斗'})
    prompt,receipt=assemble(ledger)
    assert 'candidate_strategy' in receipt['components'] and '标签扣在框边' in prompt
    assert 'Balatro' not in prompt and 'somewhere' not in prompt
    # Keep the unchanged product input ceiling, leaving room for attached pixels.
    assert len(prompt.encode('utf8'))/3+2304<16384


def test_legacy_component_source_still_supported():
    assert '.cap-type' in compose({'version':1})['cueCss']
    assert '.cap-registration' in compose({'version':2})['cueCss']
    with pytest.raises(ValueError,match='不支持'):
        compose({'version':3,'surface':'pixel-joker'})


def test_saved_three_directions_survive_current_single_default(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.caption_design.authored_generation import generate_staged,normalize_directions
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    from twobyteasr.caption_design.web_theme import WebThemeDocument
    directions={'candidates':[]};saved={}
    for ident,definition in zip('ABC',examples()):
        directions['candidates'].append(dict(name=ident,design='完整卡牌字幕与边框字面进出场设计',components=definition))
        theme=WebThemeDocument.from_dict(dict(name=ident,**compose(definition))).to_dict()
        # This valid saved source must survive even if its component definition
        # would expand differently under a later version of the vocabulary.
        theme['cueCss']+='\n.bui-copy{letter-spacing:.025em}'
        saved[ident]=dict(generated_source=theme)
    class Client:
        def complete(self,*a,**kw):raise AssertionError('No provider call on complete saved designs')
    ledger=ThemeLedger(tmp_path,'Balatro')
    directions=normalize_directions(directions)
    result=generate_staged(ledger,Client(),SimpleNamespace(provider='test',model='test'),'saved',
        {'models':{'ai_design_candidate_count':1,'ai_design_mode':'full','ai_design_max_repair_calls':0}},
        request_id='restore',retained={'directions':directions,'candidates':saved})
    assert [c['id'] for c in result.concepts]==list('ABC')
    for c in result.concepts:
        assert c.get('technical_status')!='failed'
        assert c['authored_theme']['cueCss']==saved[c['id']]['generated_source']['cueCss']
