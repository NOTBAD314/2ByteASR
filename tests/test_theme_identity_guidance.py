from pathlib import Path
import hashlib
import pytest
from twobyteasr.caption_design.design_guidance import TECHNIQUES, load_design_guidance
from twobyteasr.caption_design.authored_prompt import assemble, direction_adjustment
from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
from twobyteasr.providers.provider_input_budget import prepare_input


@pytest.mark.parametrize('name',['塞尔达','赛尔达传说','薩爾達','Zelda'])
def test_a_named_work_keeps_its_locks_and_general_craft_in_both_stages(tmp_path,name):
    ledger=ThemeLedger(tmp_path,name+'风格，保留正文，无人物')
    ledger.value['creative_context']={'subtitle_text':'真实字幕','user_locks':['无人物']}
    for direction in [None,{'name':'古代纹环','design':'环纹归位，文字刻印，退出回收\n技法：手绘纹样与刻线微光'}]:
        message,receipt=assemble(ledger,direction=direction)
        assert '无人物' in message and '真实字幕' in message
        assert '手绘纹样与刻线微光' in message and '三角力量' not in message
        assert '主题名称本身不是授权' not in message
        assert '主题识别来自画面，不靠名称' in message and '仅整组淡入淡出不足以承载所有主题' in message
        # The plan only lists the technique; the source request carries how it is drawn.
        assert ('光住在刻线里' in message)==(direction is not None)
        _,budget=prepare_input([{'role':'user','content':message}],operation='generate',max_tokens=32000)
        assert budget['passed']
        assert 'design_skills' in receipt['components']


def test_guidance_hashes_match_files_and_the_subject_picks_nothing():
    root=Path(__file__).resolve().parents[1]
    text,receipt=load_design_guidance('赛尔达风格',root=root)
    for item in receipt['files']:
        assert hashlib.sha256((root/item['path']).read_bytes()).hexdigest()==item['sha256']
    assert load_design_guidance('木刻',root=root)==(text,receipt)
    assert len(receipt['files'])==2+len(TECHNIQUES)
    assert '不自动将角色' in direction_adjustment({'design_spec':{'shape':'旧角色'}})
