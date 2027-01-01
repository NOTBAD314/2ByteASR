"""The artwork provider is offline. Source framing, validation, repairs and ledgers are real."""
import copy
import json
from types import SimpleNamespace

import pytest

from twobyteasr.caption_design import design_effort, subject_references
from twobyteasr.caption_design.authored_visual_revision import redesign_candidate
from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger, accept_authored_set, canonical
from twobyteasr.caption_design.source_artifact import from_theme
from twobyteasr.providers.provider_registry import GLOBAL_PROVIDER_REGISTRY


def artwork(blue=False):
    emblem = (
        '<svg class="wings" aria-hidden="true" viewBox="0 0 152 110">'
        '<path fill="#82D7FF" d="M87 91 Q38 94 13 45 L43 54 Q15 36 3 4 Q71 18 87 62 L63 38 L89 53 Z"/>'
        '<path fill="#F2FCFF" d="M64 102 Q108 46 83 39 L67 42 Q89 16 107 22 L115 5 L119 26 '
        'L143 49 L135 58 L110 50 Q120 77 97 100 Z"/>'
        '<path fill="#2388EC" d="M114 33 L124 35 L119 38 Z M43 50 L77 64 L65 66 Z"/>'
        '</svg>' if blue else '<i class="red-disc" aria-hidden="true"></i>')
    accent = '#188AFB' if blue else '#C11721'
    html = ('<div class="place"><div class="flight">' + emblem +
            '<span class="words" data-semantic-text="true">{{text}}</span></div></div>')
    css = ('.place{position:absolute;left:8%;right:8%;bottom:10%;display:flex;justify-content:center}'
           '.flight{position:relative;display:flex;align-items:center;padding:0.4em 0.8em;max-width:88%}'
           '.words{position:relative;font-family:var(--wt-font);font-size:var(--wt-size);'
           'font-weight:900;line-height:1.3;color:#FFFFFF;-webkit-text-stroke:0.22vh #081E46;'
           'paint-order:stroke fill;text-shadow:0 0.25vh 0.4vh #081E46;text-align:center}')
    if blue:
        css += ('.flight{background:linear-gradient(110deg,#0E459E,#188AFB,transparent);border-radius:1.4vh}'
                '.wings{width:14vh;height:10vh;margin-right:1.2vh;flex-shrink:0}')
    else:
        css += '.red-disc{position:absolute;left:28%;width:19vh;height:19vh;border-radius:50%;background:#C11721}'
    tracks = [
        dict(selector='.flight', phase='build', start=0, end=1, ease='power2.out',
             **{'from': {'opacity': 0, 'x': -100}, 'to': {'opacity': 1, 'x': 0}}),
        dict(selector='.wings' if blue else '.red-disc', phase='breathe', start=0, end=1, ease='sine.inOut',
             **{'from': {'y': 3}, 'to': {'y': -4}}),
        dict(selector='.flight', phase='resolve', start=0, end=1, ease='power2.in',
             **{'from': {'opacity': 1, 'x': 0}, 'to': {'opacity': 0, 'x': 95}}),
    ]
    return dict(name='蓝色天马' if blue else '红底圆盘', palette=dict(primary=accent, text='#FFFFFF'),
                appearance=dict(fontSize=74 if blue else 68, fontWeight=900),
                cueHtml=html, cueCss=css, stageCss='', stageHtml='',
                motionSpec=dict(version=1, runtime='gsap', buildMs=340, resolveMs=310, tracks=tracks))


def ledger_for(folder):
    from twobyteasr.caption_design.authored_generation import normalize_directions
    prior = ThemeLedger(folder, '旧意象红底圆盘')
    prior.value.update(creative_context=dict(subtitle_text='向天空出发', current_feedback='沿用红底圆盘',
        project_context=dict(width=1920, height=1080, previous='旧意象'), subject_look={'notes': '红盘参考图'},
        visual_brief={'notes': '红盘参考图'}, references=[dict(role='原来的红盘')]),
        reference_files=[dict(path='old-disc.png', role='style-reference', sha256='red-disc-hash')],
        style_reference={'manifest': {'observations': ['旧意象']}}, reference_search={'notes': '旧意象'})
    row = normalize_directions(dict(candidates=[dict(name='红底圆盘', design='红底圆盘伴随字体慢慢升起')]))['candidates'][0]
    row['generated_source'] = artwork()
    prior.raw_response(canonical({'candidates': [row]}), 'fixture', 'local')
    original = accept_authored_set({'candidates': [row]}, prior, 'fixture', 'local')
    return prior, original.concepts[0]


class Provider:
    def __init__(self):
        self.source = artwork(True)
        self.requests = []
        self.cancelled = False

    def complete(self, messages, **options):
        self.requests.append((messages[0]['content'], options))
        if options['operation_kind'] == 'generate':
            return from_theme(self.source, 'task/A/redo')
        path, = options['input_scope']['allowed_paths']
        if options['operation_kind'] == 'regenerate_candidate':
            assert path.endswith('.cueHtml')
            # The source patch wire token belongs to this request and must be echoed.
            text = messages[0]['content']
            return text[text.rindex('2BYTE-PATCH/1 '):].replace('修正后的值', artwork(True)['cueHtml'])
        assert path.endswith('tracks[0].from.opacity')
        return json.dumps(dict(patches=[dict(candidate_index=0, path=path, value=0)]))

    def invocation_trace(self):
        return {'request_id': 'offline-revision'}


@pytest.fixture
def task(tmp_path, monkeypatch):
    old, concept = ledger_for(tmp_path/'old')
    client = Provider()
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY, 'selection',
        lambda *a, **k: SimpleNamespace(provider='fixture', model='local'))
    monkeypatch.setattr(design_effort, 'client', lambda _: client)

    def run(feedback='蓝色天马风格', *, models=None, **kwargs):
        return redesign_candidate(old.root/'ledger.json', 'A', feedback, dict(models=models or {}),
            ledger_root=tmp_path/'new', request_id='task', cancel_check=lambda: client.cancelled, **kwargs)
    return old, concept, client, run


def test_new_brief_omits_old_source_and_references_and_keeps_only_explicit_locks(task, monkeypatch):
    old, concept, client, run = task
    old_record = (old.root/'ledger.json').read_bytes()
    looked_up = []

    def look_up(text, *a, **kwargs):
        looked_up.append(text)
        return dict(subject='天马', sources=[{'site': 'fixture'}], notes='天马\n- 羽翼与鬃毛构成新参考')
    monkeypatch.setattr(subject_references, 'for_design', look_up)
    current = copy.deepcopy(concept['authored_theme'])
    current['appearance']['fontSize'] = 79
    current['cueCss'] += '.discarded{color:#FF0000}'
    result = run(current_theme=current, locked_paths=['appearance.fontSize'], models={'ai_design_look_up': True})
    prompt, options = client.requests[0]
    assert looked_up == ['蓝色天马风格'] and len(client.requests) == 1
    assert all(x in prompt for x in ('向天空出发', '蓝色天马风格', '羽翼与鬃毛', 'fontSize', '79', '从头构思'))
    assert not any(x in prompt for x in ('current_source', '不要重新构思', '红盘', '圆盘', '旧意象',
                                        'red-disc', '#C11721', 'discarded', '[design_direction]'))
    new = result.concepts[0]
    assert 'wings' in new['authored_theme']['cueHtml'] and '红' not in str(new['design'])
    assert new['authored_theme']['appearance']['fontSize'] == 79
    assert new['authored_theme']['palette']['primary'] == '#188AFB'
    assert new['id'] == 'A' and new['raw_prompt_hash'] == old.value['raw_prompt_hash']
    assert ThemeLedger.open(new['ledger_path']).value['reference_files'] == []
    assert (old.root/'ledger.json').read_bytes() == old_record
    assert options['input_scope']['kind'] == 'one_full_creative_redo'


@pytest.mark.parametrize('kind', ['art_revision', 'scoped_revision'])
def test_limited_change_works_from_the_existing_source(task, kind):
    _, concept, client, run = task
    client.source = artwork()
    client.source['cueCss'] = client.source['cueCss'].replace('#C11721', '#DD0011')
    result = run('红色再亮一点', revision_kind=kind)
    prompt = client.requests[0][0]
    assert '[current_source]' in prompt and 'red-disc' in prompt and '红色再亮一点' in prompt
    assert result.concepts[0]['authored_theme']['cueHtml'] == concept['authored_theme']['cueHtml']


def test_field_repair_uses_the_same_deadline_and_only_the_new_candidate(task):
    _, _, client, run = task
    client.source['motionSpec']['tracks'][0]['from']['opacity'] = -1
    new = run().concepts[0]
    assert new['authored_theme']['motionSpec']['tracks'][0]['from']['opacity'] == 0
    initial, repair = [options for _, options in client.requests]
    assert repair['operation_kind'] == 'numeric_patch'
    assert 0 < repair['timeout'] <= initial['timeout']
    assert repair['_timeout_policy'].deadline_monotonic <= initial['_timeout_policy'].deadline_monotonic
    assert '红底' not in client.requests[-1][0]
    assert ThemeLedger.open(new['ledger_path']).value['creative_redo']['task_budget']['repairs_used'] == 1


def test_structural_repair_stays_on_new_direction(task):
    _, _, client, run = task
    client.source['cueHtml'] = client.source['cueHtml'].replace('class="flight"', 'class="flight" title="x"')
    new = run().concepts[0]
    assert client.requests[-1][1]['operation_kind'] == 'regenerate_candidate'
    assert '红底' not in client.requests[-1][0] and '蓝色天马' in client.requests[-1][0]
    assert 'title=' not in new['authored_theme']['cueHtml']


def test_no_repair_allowance_reports_exact_field(task):
    _, _, client, run = task
    client.source['motionSpec']['tracks'][0]['from']['opacity'] = -1
    with pytest.raises(ValueError, match=r'motionSpec.tracks\[0\].from.opacity'):
        run(models={'ai_design_max_repair_calls': 0})
    assert len(client.requests) == 1


def test_cancelled_parent_prevents_repair(task, monkeypatch):
    _, _, client, run = task
    client.source['motionSpec']['tracks'][0]['from']['opacity'] = -1
    send = client.complete

    def stop(*args, **kwargs):
        result = send(*args, **kwargs)
        client.cancelled = True
        return result
    monkeypatch.setattr(client, 'complete', stop)
    with pytest.raises(Exception) as exc:
        run()
    assert exc.value.category == 'cancelled' and len(client.requests) == 1


def test_unfinished_staged_redo_does_not_replay_a_failed_direction(task, tmp_path):
    old, _, client, run = task
    parent = ThemeLedger(tmp_path/'parent', old.value['raw_user_prompt'])
    parent.value.update(provider=dict(provider='fixture', model='local'), creative_context=old.value['creative_context'])
    parent.save()
    old.value.pop('raw_response')
    old.value.update(candidate_id='A', parent_ledger=str(parent.root/'ledger.json'), pipeline='authored-stages-3')
    old.save()
    assert 'wings' in run().concepts[0]['authored_theme']['cueHtml']
    assert '红底圆盘' not in client.requests[0][0]


def test_deadline_is_not_renewed_before_technical_repair(task, monkeypatch):
    from twobyteasr.caption_design import design_task_budget
    from twobyteasr.providers.ai_providers import AIProviderError
    _, _, client, run = task
    clock = [10.]
    real = design_task_budget.DesignTaskBudget
    monkeypatch.setattr(design_task_budget, 'DesignTaskBudget', lambda *a: real(*a, clock=lambda: clock[0]))
    client.source['motionSpec']['tracks'][0]['from']['opacity'] = -1
    send = client.complete

    def late(*args, **kwargs):
        result = send(*args, **kwargs)
        clock[0] += kwargs['timeout'] + 1
        return result

    monkeypatch.setattr(client, 'complete', late)
    with pytest.raises(AIProviderError) as exc:
        run()
    assert exc.value.category == 'provider_total_timeout' and len(client.requests) == 1


def test_locked_motion_cannot_be_rewritten_by_a_repair(task, tmp_path):
    _, concept, client, run = task
    current = copy.deepcopy(concept['authored_theme'])
    current['motionSpec']['tracks'][0]['from']['opacity'] = -1
    with pytest.raises(ValueError, match=r'motionSpec.tracks\[0\].from.opacity'):
        run(locked_paths=['motionSpec'], current_theme=current)
    assert len(client.requests) == 1
    receipt = ThemeLedger.open(tmp_path/'new'/'ledger.json')
    assert '锁定字段' in receipt.value['repair_failure']['error']
    assert receipt.value['creative_redo']['status'] == 'failed'


def test_explicit_lock_on_a_hand_edit_survives_a_later_redo(task, tmp_path):
    _, concept, client, run = task
    current = copy.deepcopy(concept['authored_theme'])
    current['appearance']['fontSize'] = 78
    client.source = artwork()
    local = run('微调描边', revision_kind='art_revision', current_theme=current,
                locked_paths=['appearance.fontSize']).concepts[0]
    assert local['locked_paths'] == [['appearance', 'fontSize']]
    client.source = artwork(True)
    result = redesign_candidate(local['ledger_path'], 'A', '蓝色天马风格', {},
                                ledger_root=tmp_path/'later', request_id='task')
    assert result.concepts[0]['authored_theme']['appearance']['fontSize'] == 78
    assert 'red-disc' not in client.requests[-1][0]


def test_movement_change_preserves_and_forwards_explicit_locks(task, tmp_path, monkeypatch):
    from twobyteasr.caption_design.authored_visual_revision import revise_candidate
    _, _, client, run = task
    first = run(locked_paths=['motionSpec.buildMs']).concepts[0]
    before = first['authored_theme']
    spec = copy.deepcopy(before['motionSpec'])
    spec['buildMs'] += 80
    with monkeypatch.context() as patch:
        patch.setattr(client, 'complete', lambda *a, **k: json.dumps(dict(cueCss=before['cueCss'], motionSpec=spec)))
        with pytest.raises(ValueError, match='用户锁'):
            revise_candidate(first['ledger_path'], 'A', '动作慢一点', {}, ledger_root=tmp_path/'blocked', request_id='task')
        spec['buildMs'] = before['motionSpec']['buildMs']
        spec['resolveMs'] += 80
        moved = revise_candidate(first['ledger_path'], 'A', '退出慢一点', {}, ledger_root=tmp_path/'move', request_id='task')
    assert moved.concepts[0]['locked_paths'] == [['motionSpec', 'buildMs']]
    client.source['motionSpec']['buildMs'] += 100
    later = redesign_candidate(moved.concepts[0]['ledger_path'], 'A', '云朵', {},
                               ledger_root=tmp_path/'later', request_id='task')
    assert later.concepts[0]['authored_theme']['motionSpec']['buildMs'] == before['motionSpec']['buildMs']
