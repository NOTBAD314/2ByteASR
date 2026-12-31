"""A precision draft that stopped over a number is finished from what is already saved (2026-12-31)."""
import json
from types import SimpleNamespace

import pytest

from tests.test_draft_numbers import CHOICE, SETTINGS, STYLE, Service, score, whole
from tests.test_precision_vector import motifs
from twobyteasr.caption_design import authored_preview, design_effort
from twobyteasr.caption_design import candidate_words
from twobyteasr.caption_design.authored_generation import generate_staged
from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger, retry_saved_candidate
from twobyteasr.providers.provider_registry import GLOBAL_PROVIDER_REGISTRY

REASON = 'opacity 必须在 0.06–1 之间'
IDEAS = dict(ideas=[dict(name='星轨', design='围绕字幕绘制轨道与光刃并交错合拢'), dict(name='密锁', design='折线组合成三段机构配合机械开合')])


@pytest.fixture
def failed(tmp_path, monkeypatch):
    """The user's state: a draft whose last retry was refused over an opacity. ``path`` is its ledger."""
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY, 'selection', lambda *a, **k: CHOICE)
    monkeypatch.setattr(authored_preview, 'render_candidate_preview', None)

    def build(saved):
        ledger = ThemeLedger(tmp_path/'first', '星环')
        ledger.value['creative_context'] = dict(subtitle_text='测试文案')
        broken = dict(layers=[dict(kind='nothing-known')])
        service = Service(direction=IDEAS, geometry=broken, repair=[broken]*4)
        generate_staged(ledger, service, CHOICE, '测试', SETTINGS, request_id='first')
        root = tmp_path/'first/candidates/A/v1'
        for answer in root.rglob('provider-original.txt'):
            answer.unlink()
        for name, answer in saved.items():
            (root/name).mkdir(exist_ok=True)
            (root/name/'provider-original.txt').write_text(json.dumps(answer, ensure_ascii=False), 'utf8')
        path = root/'ledger.json'
        value = json.loads(path.read_text('utf8'))
        assert value['status'] == 'failed'
        value['error'] = REASON
        path.write_text(json.dumps(value, ensure_ascii=False), 'utf8')
        return path
    return build


def press(path, tmp_path, monkeypatch, service, mode):
    said, events = [], []
    monkeypatch.setattr(design_effort, 'client', lambda settings: service)
    result = retry_saved_candidate(path, 'A', SETTINGS, ledger_root=tmp_path/('retry-'+mode), request_id='r', recovery_mode=mode,
                                   stage_callback=said.append, stage_event_callback=events.append)
    child = json.loads((tmp_path/('retry-'+mode)/'candidates/A/v1/ledger.json').read_text('utf8'))
    return result.concepts[0], child, said, events


def faint(value=.03):
    rows = motifs()
    rows[1]['opacity'] = value
    return rows


@pytest.mark.parametrize('mode', ['continue', 'implementation'])
@pytest.mark.parametrize('value', [0, .03])
def test_a_draft_already_refused_over_a_number_needs_no_ai(failed, tmp_path, monkeypatch, mode, value):
    path = failed(dict(repair=whole(faint(value))))
    service = Service()
    concept, child, _said, _events = press(path, tmp_path, monkeypatch, service, mode)
    assert concept.get('technical_status') != 'failed', concept.get('technical_errors')
    assert service.prompts == [] and child['draft_recovery']['mode'] == 'saved_answers'


def test_only_the_missing_part_is_asked_for(failed, tmp_path, monkeypatch):
    path = failed(dict(geometry=dict(layers=faint()), lettering=dict(STYLE)))
    service = Service(repair=dict(score=score()))
    concept, child, _said, _events = press(path, tmp_path, monkeypatch, service, 'implementation')
    assert concept.get('technical_status') != 'failed', concept.get('technical_errors')
    assert len(service.prompts) == 1 and child['draft_recovery']['asked_for'] == ['motion']


def test_an_unusable_saved_answer_goes_back_with_its_reason_once(failed, tmp_path, monkeypatch):
    path = failed(dict(repair=whole([dict(kind='path', d='M0 0L9e9 9')])))
    service = Service(repair=whole(faint()))
    concept, child, _said, _events = press(path, tmp_path, monkeypatch, service, 'continue')
    assert concept.get('technical_status') != 'failed', concept.get('technical_errors')
    assert len(service.prompts) == 1 and child['recovery_remote_calls' if 'recovery_remote_calls' in child else 'draft_recovery']
    refused = child['draft_recovery']['refused'][0]
    assert refused and refused in service.prompts[0] and '没有通过检查' in service.prompts[0]


def test_writing_it_anew_tells_the_ai_what_went_wrong(failed, tmp_path, monkeypatch):
    path = failed(dict(repair=whole(faint())))
    service = Service(repair=whole(motifs()))
    concept, child, _said, _events = press(path, tmp_path, monkeypatch, service, 'rebuild')
    assert concept.get('technical_status') != 'failed'
    assert len(service.prompts) == 1 and REASON in service.prompts[0]
    assert child['draft_recovery']['mode'] == 'from_scratch'


def test_one_long_answer_is_one_step(failed, tmp_path, monkeypatch):
    """The user's log held 47 lines 「修订当前阶段」 for one answer, and said no text had arrived."""
    from twobyteasr.caption_design import motion_artwork
    clock = iter(x*.2 for x in range(100000))
    path = failed({})
    monkeypatch.setattr(motion_artwork.time, 'monotonic', lambda: next(clock))
    concept, _child, said, events = press(path, tmp_path, monkeypatch, Service(repair=whole(faint())), 'rebuild')
    assert said.count('修订当前阶段') == 1
    live = [state['activity'] for e in events for state in (e.get('candidate_states') or {}).values()
            if (state.get('activity') or {}).get('output_chars')]
    assert len(live) > 3 and all(a['last_output_monotonic'] for a in live)


def test_equal_events_of_an_attempt_are_one_line(tmp_path):
    from twobyteasr.caption_design.candidate_attempt import CandidateAttempt
    attempt = CandidateAttempt(tmp_path, 'job', dict(id='A'), 'rebuild')
    for _ in range(47):
        attempt.event('running', '修订当前阶段')
    attempt.event('failed', '恢复未完成')
    kept = json.loads(attempt.path.read_text('utf8'))['events']
    assert [(e['detail'], e.get('times')) for e in kept[-2:]] == [('修订当前阶段', 47), ('恢复未完成', None)]


@pytest.mark.parametrize('technical,words', [
    (REASON, '数值不合规矩'), ('参数必须是有界数字', '数值不合规矩'), ('pitch 超出范围', '数值不合规矩'),
    ('所有剪影未通过：illegible: 主轮廓不可只剩装饰线', '看不出是什么'), ('完整画面均被退回，须改变主体、位置关系或轮廓。', '换个方向重做'),
    ('本次恢复已用完一次远端请求；请查看保留的结果与诊断', '再点一次'), ('safe-area overflow 超出画面', '比画面还大'),
])
def test_a_failure_is_said_in_plain_words(technical, words):
    shown = candidate_words.failure_reason({}, dict(category='implementation_error', stage='repair', error=technical))
    assert words in shown and 'opacity' not in shown and technical not in shown
    assert words in candidate_words.plain_message('恢复未完成：'+technical)
