"""Every feature that keeps its answers: asked twice it pays once, and an answer nobody could use is asked for again."""
import dataclasses
import json
from types import SimpleNamespace

import pytest

from scripts.fault_ai_service import FaultAIService
from twobyteasr.providers import ai_journal
from twobyteasr.providers.provider_service import ProviderService

SAID = ['大家好今天我们继续打排位先看一下这把的阵容', '这个英雄现在很强大家要小心一点', '今晚可将你未来交给我么', '我们先拿第一条龙再去中路然后回家补装备']


def cues(texts=SAID):
    from twobyteasr.projects.studio_project import StudioCue
    return [StudioCue(f'c{n}', n * 4000, n * 4000 + 3500, text, speaker_id='S00') for n, text in enumerate(texts)]


def project(texts=SAID):
    from twobyteasr.projects.studio_project import StudioMedia, StudioSpeaker, SubtitleProject
    return SubtitleProject(project_id='same-test-project', media=StudioMedia('p.mkv', 'p.mkv', 60000, '', width=320, height=180), speakers=[StudioSpeaker('S00', '主播')], cues=cues(texts))


def in_a_task(ask):
    """As one recognition does it: a task of its own each time."""
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    def run(client, settings):
        with activate_runtime_context(RuntimeContext(requested_language='zh', task_language='zh')):
            return ask(client, settings)
    return run


def snapshot():
    from twobyteasr.providers.asr_provider_snapshot import TimeoutPolicy
    policy = TimeoutPolicy(total=20., read_idle=20.)
    return SimpleNamespace(timeout_policy=policy, thinking_protocol='auto', enable_thinking=False, max_output_tokens=4000, provider='custom', model='m',
                           fingerprint='f', transport='openai_compatible')


def lyrics(client, _settings):
    from twobyteasr.recognition.background_lyrics import classify
    return classify([(n * 4., text) for n, text in enumerate(SAID)], snapshot(), provider=client)


def pauses(client, _settings):
    from twobyteasr.subtitle_rules.pause_marks import mark_pause_spaces
    failed = []
    rows = [SimpleNamespace(text=text, final_text=text, speaker='S00', start=n * 4., end=n * 4. + 3.5, segment_id=n) for n, text in enumerate(SAID)]
    out = mark_pause_spaces(rows, snapshot(), provider=client, failed=failed)
    return None if failed else [row.text for row in out]


def chapters(client, _settings):
    from twobyteasr.studio.chapter_plan_ai import plan_chapters
    return plan_chapters(cues(), client, duration_ms=16000)


def table(client, _settings):
    from twobyteasr.studio.highlight_summary import summarize
    rows, problems = summarize(project(), client)
    return None if problems else rows


def script(client, settings):
    from twobyteasr.recognition.script_reference import ai_diff_script_against_cues
    return ai_diff_script_against_cues(cues(), '今晚可将你的未来交给我吗', settings, provider=client)


def captured(client, _settings):
    from twobyteasr.glossary import quick_term_capture as capture
    return capture.extract_terms_with_ai('洛克王国 圣羽翼王 是一只精灵', '洛克王国', None, provider=client)


def imported(client, settings):
    from twobyteasr.glossary.term_import_ai import tidy_terms
    return tidy_terms('圣羽翼王：精灵\n迪莫：精灵', '洛克王国', settings, provider=client)


def cleaned(_client, settings):
    from twobyteasr.studio import studio_text_tools as tools
    from twobyteasr.providers.llm_adapter import post_chat_completion
    return tools._cleanup_request(project(), cues(), ['去掉口头禅'], settings, post_chat_completion, lambda: False)


FEATURES = {
    'lyrics': (in_a_task(lyrics), lambda _m: dict(lyrics=[2])),
    'pauses': (in_a_task(pauses), lambda m: dict(lines=json.loads(m[-1]['content'])['lines'])),
    'chapters': (chapters, lambda _m: dict(chapters=[dict(start_ref='c0', title='开场', summary='打招呼'), dict(start_ref='c2', title='唱歌', summary='唱歌')])),
    'highlight table': (table, lambda _m: dict(segments=[dict(start_ref='c0', end_ref='c1', category='高能', topic='开场', summary='打招呼', cut_points=[])])),
    'script comparison': (script, lambda _m: dict(fixes=[], summary='没有')),
    'words from a text': (captured, lambda _m: dict(entries=[{'to': '圣羽翼王', 'from': '', 'category': '精灵', 'aliases': [], 'note': ''}], summary='')),
    'imported terms': (imported, lambda _m: dict(terms=[dict(term='圣羽翼王', category='精灵', aliases=[])], notes='')),
    'clean-up': (cleaned, lambda _m: dict(changes=[])),
}


@pytest.fixture
def service(monkeypatch, tmp_path):
    monkeypatch.setattr(ai_journal, 'path', lambda: tmp_path/'answers.sqlite3')
    made = FaultAIService()
    for name, value in made.environment().items():
        monkeypatch.setenv(name, value)
    yield made
    made.close()


def tried(ask, *more):
    try:
        return ask(*more)
    except Exception:  # noqa: BLE001 - what the feature tells its window
        return None


@pytest.mark.parametrize('name', FEATURES)
def test_asked_twice_paid_once(service, name):
    ask, answer = FEATURES[name]
    service.answer = lambda messages, _name: json.dumps(answer(messages), ensure_ascii=False)
    client = ProviderService().client_for_stage(service.settings(), 'polish')
    first = tried(ask, client, service.settings())
    paid = service.came
    assert paid, name
    again = ProviderService().client_for_stage(service.settings(), 'polish')
    assert first is not None and tried(ask, again, service.settings()) is not None and service.came == paid


@pytest.mark.parametrize('name', FEATURES)
def test_an_answer_nobody_could_use_is_asked_for_again(service, name):
    ask, answer = FEATURES[name]
    service.answer = lambda messages, _name: json.dumps(answer(messages), ensure_ascii=False)
    service.weather = lambda *_: 'garbage'
    client = ProviderService().client_for_stage(service.settings(), 'polish')
    bad = tried(ask, client, service.settings())
    paid = service.came
    service.weather = lambda *_: 'ok'
    good = tried(ask, ProviderService().client_for_stage(service.settings(), 'polish'), service.settings())
    assert service.came > paid and good is not None and (bad is None or bad != good or name == 'lyrics')
    assert not [state for state in ai_journal.journal().known(list_of_keys()).values() if state == 'out']


def list_of_keys():
    import sqlite3
    base = sqlite3.connect(ai_journal.path())
    try:
        return [key for (key,) in base.execute('SELECT DISTINCT key FROM requests')]
    finally:
        base.close()


# -- answers that are fine to read and still leave something open (an independent review, 2026-12-26) -----------------

def recognised(folder, job, settings, stage='polish', **more):
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.recognition.run_context import RuntimeContext
    return RuntimeContext(provider_snapshot=resolve_provider_snapshot(settings, stage=stage), event_log_path=str(folder/'events.jsonl'), job_id=job, **more)


def test_a_line_left_open_by_the_proofreader_is_asked_again_by_the_next_recognition(service, tmp_path):
    import subtitle_core as core
    from twobyteasr.recognition.run_context import activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules import polishing
    bad = [True]

    def answer(messages, _name):
        ids = [row['id'] for row in json.loads([m for m in messages if m['role'] == 'user'][0]['content'])['cues']]
        wrong = [dict(id=2, edits=[{'start': 9, 'end': 10, 'from': '哈', 'to': '呵', 'category': 'homophone'}])]
        return json.dumps(dict(checked_ids=ids, cues=wrong if bad[0] and 2 in ids else []))
    service.answer = answer
    (tmp_path/'cache').mkdir()
    folder, seen = {'cache_dir': str(tmp_path/'cache'), 'identity': {'hash': 'fixture'}}, []
    for run in range(4):
        bad[0], before = run < 2, service.came
        context = recognised(tmp_path, f'job-{run}', service.settings())
        rows = [SpeechSegment(i, i*3., i*3.+2, f'第{i}句哈哈哈哈哈哈哈哈哈哈哈', .9, [], speaker='S1') for i in range(1, 5)]
        with activate_runtime_context(context, legacy=core):
            polishing.polish_subtitles(rows, 'film', folder)
        seen.append((service.came - before, context.polishing_summary.get('fallback_ids')))
    assert [left for _sent, left in seen] == [[2], [2], [], []] and seen[1][0] and seen[2][0] == 1 and seen[3][0] == 0


@pytest.mark.parametrize('language', ['en', 'ko'])
def test_word_breaks_that_leave_a_sentence_out_are_asked_again(service, tmp_path, language):
    import importlib
    import subtitle_core as core
    from twobyteasr.recognition.run_context import activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment
    module = importlib.import_module('twobyteasr.subtitle_rules.' + ('english' if language == 'en' else 'korean') + '_segmentation')
    text = ('we were walking along the river when the storm came and everybody started running back to the village before the bridge was closed'
            if language == 'en' else '우리는 강을 따라 걷고 있었는데 갑자기 폭풍이 몰려와서 모두가 다리가 닫히기 전에 마을로 다시 뛰어가기 시작했고 나는 뒤에 남아 있었습니다')
    good = [False]
    service.answer = lambda _messages, _name: json.dumps({'breaks': {'1': [5, 10]} if good[0] else {}})
    sent = []
    for run in range(3):
        good[0], before = run > 0, service.came
        context = recognised(tmp_path, f'job-{run}', service.settings(), stage='group', task_language=language)
        with activate_runtime_context(context, legacy=core):
            found = module.ai_breaks([SpeechSegment(1, 0., 9., text, .9, [], speaker='S1')], context.provider_snapshot)
        sent.append(service.came - before)
        assert bool(found) == good[0]
    assert sent[0] and sent[1] and sent[2] <= sent[1]


def test_retry_asks_for_new_answers(service):
    """「重试」 and 「交给兔白」: what is on record was not good enough."""
    client = ProviderService().client_for_stage(service.settings(), 'polish')
    for _ in range(3):
        with ai_journal.new_answers(), ai_journal.keeping('test', run='a run each'):
            client.complete([dict(role='user', content='one')], timeout=20)
    assert service.came == 3


def test_an_answer_the_second_try_completed_is_as_good_as_a_whole_one(service, tmp_path):
    """One sentence is left out at first and brought by the second question: the next recognition asks neither again."""
    import subtitle_core as core
    from twobyteasr.recognition.run_context import activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules import english_segmentation as english
    text = 'we were walking along the river when the storm came and everybody started running back to the village before the bridge was closed'

    first = []

    def answer(messages, name):
        first.append(name)
        ids = [row['id'] for row in json.loads(messages[-1]['content'])['utterances']]
        return json.dumps({'breaks': {key: [5, 10, 15, 19] for key in ids if key != '3' or name != first[0]}})
    service.answer = answer
    sent = []
    for run in range(3):
        before = service.came
        context = recognised(tmp_path, f'job-{run}', service.settings(), stage='group', task_language='en')
        with activate_runtime_context(context, legacy=core):
            found = english.ai_breaks([SpeechSegment(n, n*10., n*10.+9., f'{text} {n}', .9, [], speaker='S1') for n in range(1, 4)], context.provider_snapshot)
        assert set(found) == {'1', '2', '3'}
        sent.append(service.came - before)
    assert sent[0] >= 2 and sent[1:] == [0, 0]


def test_a_part_without_anything_is_an_answer(service):
    """The AI may find nothing in a stretch of film. That is no reason to ask at every press."""
    from twobyteasr.studio.highlight_summary import summarize
    service.answer = lambda _messages, _name: json.dumps(dict(segments=[]))
    for _ in range(2):
        summarize(project(), ProviderService().client_for_stage(service.settings(), 'polish'))
    assert service.came == 1


def test_marks_for_a_part_of_the_lines_are_asked_again(service):
    def answer(messages, _name):
        return json.dumps(dict(lines=json.loads(messages[-1]['content'])['lines'][:1]))
    service.answer = answer
    client = ProviderService().client_for_stage(service.settings(), 'polish')
    in_a_task(pauses)(client, None)
    before = service.came
    in_a_task(pauses)(client, None)
    assert service.came > before
