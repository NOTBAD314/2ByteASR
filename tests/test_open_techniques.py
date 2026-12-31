"""Every subject is offered the same components, effects and techniques; the author picks, a keyword never does (2026-12-31)."""
import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.caption_design.authored_generation import generate_staged, lettering_message
from twobyteasr.caption_design.authored_prompt import assemble
from twobyteasr.caption_design.caption_components import capability_text, compose
from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
from twobyteasr.caption_design.caption_effects import capability_text as effects_text
from twobyteasr.caption_design.design_guidance import TECHNIQUES, chosen_techniques, load_design_guidance
from twobyteasr.caption_design.design_recovery import implementation_message
from twobyteasr.caption_design.web_theme import WebThemeDocument

ROOT = Path(__file__).resolve().parents[1]
SUBJECTS = ['星露谷物语', '海浪 Vlog', '青绿山水水墨', '扑克牌魔术教学', '老式 CRT 电视机评测']
# Until 2026-12-31 each of these words switched on a guide, a component family or a fixed trio of its own.
ONCE_SPECIAL = ['Noita 炼金', '小丑牌', '赌场纸牌教学', '传奇卡牌开箱', '冰雕字', '像素画课', '塞尔达', '初音未来', 'Minecraft']
WORKS = re.compile(r'noita|诺伊塔|balatro|小丑|zelda|塞尔达|minecraft|我的世界|miku|初音|terraria|泰拉瑞亚|stardew|星露谷|死亡搁浅|赌场|筹码|炼金', re.I)
DIRECTION = {'id': 'A', 'name': '方案一', 'design': '字从左到右写出，停住时只有一处局部动作，退出时原路收回。'}


def requests(tmp_path, subject, direction=DIRECTION):
    """Every request a design can send for this subject, with the subject itself taken out."""
    found = {}
    for mode in ('design', 'components'):
        ledger = ThemeLedger(tmp_path/f'{abs(hash(subject))}-{mode}', subject)
        ledger.value.update(requested_candidates=3, component_drafts=mode == 'components',
                            creative_context={'subtitle_text': '今天我们去河边走走吧'})
        found[mode+' plan'] = assemble(ledger)[0]
        found[mode+' write'] = assemble(ledger, direction=direction)[0]
        found[mode+' recovery'] = implementation_message(ledger, direction, 'job')[0]
    assert all(message.count(subject) == 1 for message in found.values())
    return {key: message.replace(subject, '〔题目〕') for key, message in found.items()}


def test_unrelated_subjects_get_the_same_request_apart_from_the_subject(tmp_path):
    first = requests(tmp_path, SUBJECTS[0])
    for subject in SUBJECTS[1:]+ONCE_SPECIAL:
        assert requests(tmp_path, subject) == first, subject
    for key, message in first.items():
        assert not WORKS.search(message), (key, WORKS.search(message))
    assert effects_text() in first['design write'] and capability_text() not in first['design write']
    assert all(capability_text() in first['components '+step] for step in ('plan', 'write', 'recovery'))


def test_the_plan_lists_every_technique_and_the_design_brings_the_ones_it_names(tmp_path):
    plan = requests(tmp_path, SUBJECTS[1])['design plan']
    titles = {name: re.search(r'^title: (.+?)\r?$', (ROOT/f'assets/design-skills/techniques/{name}.md').read_bytes().decode('utf8'), re.M).group(1)
              for name in TECHNIQUES}
    assert all('- '+title+'：' in plan for title in titles.values())
    named = dict(DIRECTION, design=DIRECTION['design']+'\n技法：'+titles['pixel-grid']+'、'+titles['stage-rhythm'])
    write = requests(tmp_path, SUBJECTS[1], named)['design write']
    assert '# '+titles['pixel-grid'] in write and '# '+titles['stage-rhythm'] in write
    assert '# '+titles['layered-card'] not in write and '# 可选技法' not in write
    # The saved form of a direction keeps its text one level down.
    saved = {'name': '方案一', 'design_spec': {'design': named['design']}}
    assert chosen_techniques(saved) == ('pixel-grid', 'stage-rhythm')
    theme = compose(dict(version=1))
    assert '# '+titles['pixel-grid'] in lettering_message(ThemeLedger(tmp_path/'letters', '海浪'), saved, theme, ['字面太平'], 'job')[0]


@pytest.mark.parametrize('design', ['', '像素格字很适合这里', '技法：不用', '技法：没有这一种', None])
def test_a_design_that_names_no_known_technique_goes_on_without_one(design):
    assert chosen_techniques({'design': design}) == ()
    assert chosen_techniques(None) == ()


def test_at_most_two_techniques_are_sent_and_the_receipt_names_the_files():
    every = '技法：'+'、'.join(TECHNIQUES)
    chosen = chosen_techniques({'design': every})
    assert len(chosen) == 2
    text, receipt = load_design_guidance('随便', techniques=chosen)
    assert receipt['techniques'] == list(chosen)
    assert [row['path'].rsplit('/', 1)[-1] for row in receipt['files']][2:] == [name+'.md' for name in chosen]
    from twobyteasr.diagnostics.build_identity import _SOURCE_FILES
    assert {f'assets/design-skills/techniques/{name}.md' for name in TECHNIQUES} <= set(_SOURCE_FILES)


def test_the_guides_and_catalogue_name_no_work():
    texts = [path.read_text('utf8') for path in (ROOT/'assets/design-skills').rglob('*.md')]
    for text in texts+[capability_text(), effects_text()]:
        assert not WORKS.search(text), WORKS.search(text)


def catalogue():
    """(version, {option: values}) as the catalogue states them to the model."""
    for body in re.findall(r'\{version:(\d+),(.*?)\}(?:[，。]|，进场)', capability_text().replace('{ink', '(ink').replace('},font', '),font').replace('},intensity', '),intensity')):
        options = {}
        for names, values in re.findall(r'([A-Za-z/]+):([^,(]+)', body[1]):
            picks = re.findall(r'(?:^|\|)([a-z]+)', values)
            if '|' in values:
                for name in names.split('/'):
                    options[name] = picks
        yield int(body[0]), options


def test_every_option_the_catalogue_states_really_draws():
    stated = dict(catalogue())
    assert set(stated) == {12, 11, 10, 7, 5, 2}
    required = {12: dict(template='vhs-signal'), 11: dict(kit='ink'), 5: dict(labels=['开场', '第一集'])}
    assert stated[10]['direction'] == ['tablet', 'scroll', 'reaction', 'warning']
    assert stated[5]['structure'] == ['seal', 'table', 'legend'] and stated[7]['geometry'] == ['shelf', 'facet']
    for version, options in stated.items():
        for name, values in options.items():
            for value in values:
                drawn = compose(dict(required.get(version, {}), version=version, **{name: value}))
                assert WebThemeDocument.from_dict(dict(name='组件', **drawn)).validate().cue_html


def test_the_effect_examples_run():
    theme = compose(dict(version=1))
    rows = re.findall(r'\{"selector".+?\}\}', effects_text())
    assert rows
    theme['cueHtml'] = '<div class="material-wiggle">'+theme['cueHtml']+'</div>'
    theme['motionSpec']['tracks'] += [json.loads(row) for row in rows]
    assert WebThemeDocument.from_dict(dict(name='轻颤', **theme)).validate().motion_spec['tracks'][-1]['wiggle']['seed'] == 29


def test_card_labels_fit_any_subject_and_saved_cards_keep_theirs():
    old = compose(dict(version=5, structure='seal'))
    assert '>MULT<' in old['cueHtml'] and 'visibility:hidden' not in old['cueCss']
    new = compose(dict(version=5, structure='seal', labels=['第 3 站', '']))
    assert '>第 3 站<' in new['cueHtml'] and 'MULT' not in new['cueHtml'] and 'CHIPS' not in new['cueHtml']
    assert '.bui-tab-side{visibility:hidden}' in new['cueCss'] and '.bui-tab-main{visibility:hidden}' not in new['cueCss']
    assert '&lt;b&gt;' in compose(dict(version=5, labels=['<b>', '']))['cueHtml']
    for wrong in (['一'], ['一', '{{text}}'], '开场', ['一'*13, '']):
        with pytest.raises(ValueError, match='labels'):
            compose(dict(version=5, labels=wrong))


@pytest.mark.parametrize('subject', ['扑克牌魔术教学', '赌场纸牌教学'])
def test_three_alike_drafts_are_kept_not_paid_for_again(tmp_path, subject):
    row = dict(name='叠层', design='浅色阅读窗压在外壳上，标签扣在框边', components=dict(version=5, structure='seal', labels=['', '']))

    class Client:
        calls = 0

        def complete(self, *a, **kw):
            Client.calls += 1
            return json.dumps({'candidates': [copy.deepcopy(row) for _ in range(3)]}, ensure_ascii=False)

    result = generate_staged(ThemeLedger(tmp_path, subject), Client(), SimpleNamespace(provider='test', model='test'), 'alike',
                             {'models': dict(ai_design_mode='drafts', ai_design_candidate_count=3, ai_design_max_repair_calls=0)}, request_id='alike')
    assert Client.calls == 1 and len(result.concepts) == 3
    assert all(concept.get('technical_status') != 'failed' for concept in result.concepts)
