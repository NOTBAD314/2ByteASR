from types import SimpleNamespace
import pytest
from twobyteasr.caption_design.authored_prompt import assemble
from twobyteasr.caption_design.material_intent import requested


def prompt(text, source=False):
    ledger = SimpleNamespace(value=dict(raw_user_prompt=text, requested_candidates=3, component_drafts=False))
    return assemble(ledger, direction={'design': '冷银色细字'} if source else None)[0]


@pytest.mark.parametrize('subject', ['原神冰之魔神风格', '冰箱维修教程', '冰与火之歌', '火影忍者风格',
    '霜白色的宋体字，不要冰块、霜粒、裂纹', '金属乐的歌词', '不要火焰效果', '玻璃之城',
    'Metal Gear Solid', 'Office hours', 'Frozen style', 'no glass texture or metal lettering',
    '不要冰，不要把字做成冰晶', '拒绝厚重的金属质感', '透明但没有玻璃质感'])
def test_subject_is_not_a_material(subject):
    assert 'ice' not in requested(subject)
    text=prompt(subject)
    for old in ('至少有四层', '同一块硬质体', '字封存在同一块', '500 到 1200'):
        assert old not in text
    assert '每一层材质、描边、厚度' not in prompt(subject,True)


@pytest.mark.parametrize('text,kind', [('让字像半透明冰晶一样','ice'),('冰封字','ice'),('冰霜金属','metal'),
    ('用磨砂玻璃材质','glass'),('做成木刻字','wood'),('铸铁金属质感','metal'),
    ('做火焰字','fire'),('lettering made of ice','ice'),('no flames, glass lettering','glass'),
    ('原神风格，字面用冰晶材质，不要裂纹','ice')])
def test_only_user_requested_material(text,kind):
    assert kind in requested(text)
    # The words reach the author as written; how to draw the material is a technique it may pick.
    assert text in prompt(text) and '材质与反光' in prompt(text)
    assert '同一块硬质体' not in prompt(text,True)


def test_bound_repeated_nodes_not_arbitrary_ornament():
    from twobyteasr.caption_design.material_intent import runaway_markup
    from twobyteasr.caption_design.artwork_recovery import inspect_source
    from twobyteasr.caption_design.source_artifact import token, VERSION
    source = VERSION+' '+token('job')+'\n===HTML===\n'+''.join(f'<i class="wt-crack-{i}"></i>' for i in range(130))
    assert not inspect_source(source, 'job')['recoverable']
    assert runaway_markup(''.join(f'<i class="wt-crack-{i}"></i>' for i in range(130)))
    assert not runaway_markup('<div>{{text}}</div>' + '<b></b>'*6)


def test_legacy_graph_does_not_require_explicitly_rejected_decorations():
    from twobyteasr.caption_design.art_direction import validate_graph_matches_instruction
    from tests.test_art_direction_fidelity import clean_subtitle_graph
    validate_graph_matches_instruction('不要金属、发光、双描边和粒子', None, clean_subtitle_graph())
