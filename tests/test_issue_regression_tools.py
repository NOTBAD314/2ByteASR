"""The Issue Regression tools themselves: records, comparison, history, intake, privacy, generators."""
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from threading import Thread

import pytest

from issue_regression import checks, cli, generate, history, intake, privacy, registry, report, runner
from issue_regression.serve import make_server

RECORDS = registry.load()
EVIDENCE = history.load_evidence()
NAMES = [row['name'] for row in EVIDENCE['versions']]


def case(**changes):
    return registry.Case(**{**dict(id='1-x', issue=1, check='text.find', role='boundary', origin='synthetic', why='', input={},
                                   expect={'hits': ['a']}), **changes})


# --- records ---------------------------------------------------------------

def test_the_records_can_be_relied_on():
    assert registry.problems(RECORDS) == []


def test_a_passing_case_cannot_be_hidden_among_the_open_defects():
    """The open list only takes cases that were seen failing on the newest replayed release.

    The other direction needs no rule: a failing case that is not listed fails in
    test_issue_regression_cases.py.
    """
    assert {case_id: EVIDENCE['results'].get(case_id, '.')[-1] for case_id in RECORDS.open_ids} == dict.fromkeys(RECORDS.open_ids, 'F')


def test_the_files_named_in_the_records_exist():
    root = registry.REPOSITORY
    areas = intake.areas()['areas']
    named = [name for area in areas for name in area['modules'] + [test.split(' ')[0] for test in area['tests']]]
    named += [name for record in RECORDS.issues.values() for name in record['modules'] + record['existing_tests']]
    named += [case.input['file'] for case in RECORDS.cases.values() if case.check == 'pytest']
    named += [name for group in RECORDS.open_defects for name in group['where']]
    assert [name for name in dict.fromkeys(named) if not (root / name.split('::')[0]).exists()] == []
    assert {check for area in areas for check in area['checks']} <= set(checks.CHECKS) | {'pytest'}
    assert set(intake._TEMPLATES) >= {check for area in areas for check in area['checks']}


def test_the_documents_match_the_data():
    for name, write in report.DOCUMENTS.items():
        assert (registry.HERE / name).read_text(encoding='utf-8') == write(RECORDS), f'run: python -m issue_regression matrix --write ({name})'


def test_no_personal_details_are_stored():
    assert privacy.check_files(sorted(registry.HERE.rglob('*.json')) + sorted(registry.HERE.rglob('*.md'))) == []


@pytest.mark.parametrize('change,problem', [
    ({'expect': None}, 'expected answer not written'), ({'check': 'no.such'}, 'unknown check'), ({'issue': 2}, 'no record for #2'),
    ({'role': 'original'}, 'made-up data cannot be the original case')])
def test_a_misleading_case_is_reported(change, problem):
    issue = {**RECORDS.issues[28], 'id': 1}
    found = registry.problems(registry.Registry({1: issue}, {'1-x': case(**change)}))
    assert any(problem in line for line in found)


# --- running ---------------------------------------------------------------

@pytest.mark.parametrize('answer,status', [
    ({'status': 'ok', 'value': {'hits': ['a'], 'extra': 1}}, 'pass'), ({'status': 'ok', 'value': {'hits': []}}, 'fail'),
    ({'status': 'ok', 'value': {}}, 'fail'), ({'status': 'na', 'detail': 'x'}, 'na'), ({'status': 'error', 'detail': 'x'}, 'error')])
def test_only_an_equal_answer_passes(answer, status):
    assert runner.compare(case(), answer).status == status


def test_a_missing_part_is_not_equal_to_none():
    assert runner.compare(case(expect={'gone': None}), {'status': 'ok', 'value': {}}).status == 'fail'


def test_the_worker_gives_the_same_answers_as_this_process():
    chosen = [RECORDS.cases[key] for key in ('28-ja-oku', '27-find-list-digits-exact', '14-group-long-silence')]
    apart = runner.run(chosen, registry.REPOSITORY)
    assert {key: value.status for key, value in apart.items()} == {
        row.id: runner.compare(row, checks.run_check(row.check, row.input)).status for row in chosen}


def test_a_case_after_a_crash_is_an_error_and_not_a_pass(tmp_path):
    (tmp_path / 'twobyteasr').mkdir()
    (tmp_path / 'twobyteasr' / '__init__.py').write_text('import os\nos._exit(3)\n', encoding='utf-8')
    outcome = runner.run([RECORDS.cases['28-ja-oku']], tmp_path)['28-ja-oku']
    assert outcome.status == 'error'


def test_a_window_test_that_cannot_start_is_an_error(tmp_path):
    (tmp_path / 'tests').mkdir()
    row = RECORDS.cases['14-whole-pipeline']            # its file imports twobyteasr, which is absent here
    assert runner.run([row], tmp_path)[row.id].status == 'error'


# --- history ---------------------------------------------------------------

@pytest.mark.parametrize('row,expected', [
    ('NPFFP', dict(state='fixed', first_bad='c', fixed_in='e', returned_in='', since_start=False)),
    ('NFFPP', dict(state='fixed', first_bad='b', fixed_in='d', returned_in='', since_start=True)),
    ('PFPFP', dict(state='fixed', first_bad='b', fixed_in='e', returned_in='d', since_start=False)),
    ('PPPPF', dict(state='broken', first_bad='e', fixed_in='', returned_in='', since_start=False)),
    ('PP.PP', dict(state='always-good', first_bad='', fixed_in='', returned_in='', since_start=False)),
    ('N.E.N', dict(state='unknown', first_bad='', fixed_in='', returned_in='', since_start=False))])
def test_story_of_a_row(row, expected):
    assert history.story(row, list('abcde')) == expected


def test_versions_stay_in_order_and_rows_stay_aligned(tmp_path):
    evidence = {'versions': [], 'results': {}}
    for name, status in (('v1.10.0', 'pass'), ('v1.9.0', 'fail')):
        history.merge(evidence, name, {'commit': 'c', 'date': 'd'}, {'1-x': runner.Outcome(status)})
    history.merge(evidence, 'v1.9.5', {'commit': 'c', 'date': 'd'}, {'1-y': runner.Outcome('na')})
    assert [row['name'] for row in evidence['versions']] == ['v1.9.0', 'v1.9.5', 'v1.10.0']
    assert evidence['results'] == {'1-x': 'F.P', '1-y': '.N.'}
    history.save_evidence(evidence, tmp_path / 'e.json')
    loaded = history.load_evidence(tmp_path / 'e.json')
    assert (loaded['versions'], loaded['results']) == (evidence['versions'], evidence['results'])


# --- a new issue -----------------------------------------------------------

@pytest.mark.parametrize('title,body,area', [
    ('日文翻译成中文时，有 10時半 的句子失败', '提示数字不符', 'translation-number'),
    ('Export stops at 99%', 'I chose 4K export and hardware encode', 'export'),
    ('審核模式按 Shift+C 分割後字幕不見', '', 'review-edit'),
    ('模型下载一直失败', '用镜像也不行', 'download')])
def test_a_new_issue_is_sent_to_the_right_area(title, body, area):
    assert intake.suggest(title, body, RECORDS)['areas'][0]['key'] == area


def test_no_area_is_invented_when_nothing_matches():
    assert intake.suggest('你好', '谢谢', RECORDS)['areas'] == []
    assert '請人工判斷' in intake.draft(900, '你好', '谢谢', RECORDS)[2]


def test_what_the_reporter_already_said_is_not_asked_again():
    known = intake.draft(900, '翻译失败', '版本 1.3.3，Windows 11。打开工程然后点击翻译，应该成功', RECORDS)[2]
    unknown = intake.draft(900, '翻译失败', '', RECORDS)[2]
    assert '版本號' in unknown and '作業系統' not in known and '版本號' not in known


@pytest.mark.parametrize('text,versions', [
    ('[1.01]字幕工作台', ['1.01']), ('版本 1.3.3', ['1.3.3']), ('v1.2.0 之后', ['1.2.0']), ('速度 1.5 倍', []), ('192.168.1.1', []), ('Python 3.10.11', [])])
def test_a_version_is_only_read_where_one_is_written(text, versions):
    assert intake.read_facts(text, '')['versions'] == versions


def test_a_draft_never_claims_an_answer_and_never_replaces_another(tmp_path):
    record, cases, _text = intake.draft(900, '翻译数字失败', '「10時30分」', RECORDS)
    assert record['draft'] and cases['cases'] and all(row['expect'] is None for row in cases['cases'])
    assert record['original_material'] == registry.UNSEEN
    intake.write_draft(record, cases, tmp_path)
    with pytest.raises(FileExistsError):
        intake.write_draft(record, cases, tmp_path)


def test_only_reading_is_ever_asked_of_github(monkeypatch):
    seen = []

    def refuse(command, **_kwargs):
        seen.append(command)
        return subprocess.CompletedProcess(command, 1, '', 'offline')

    def offline(request, **_kwargs):
        seen.append(request.get_method())
        raise OSError('offline')
    monkeypatch.setattr(intake.subprocess, 'run', refuse)
    monkeypatch.setattr(intake.urllib.request, 'urlopen', offline)
    with pytest.raises(RuntimeError):
        intake.fetch(28)
    assert seen == [['gh', 'api', '--method', 'GET', 'repos/NOTBAD314/2ByteASR/issues/28'], 'GET']


@pytest.mark.parametrize('text,kind', [
    ('mail someone@example.com', 'email'), ('C:' + r'\Users\somebody\Videos\a.mp4', 'home-folder'), ('/home/somebody/a.mp4', 'home-folder'),
    ('QQ群 123456789', 'group-id'), ('![a](https://github.com/user-attachments/assets/0f1e)', 'attachment'),
    ('key sk-abcdefghijklmnop1234', 'secret'), ('谢谢 @somebody 的帮助', 'mention'), ('电话 13912345678', 'phone')])
def test_personal_details_are_removed(text, kind):
    cleaned, removed = privacy.scrub(text)
    assert kind in removed and privacy.scrub(cleaned) == (cleaned, [])


@pytest.mark.parametrize('text', ['第 12345678 帧', '3，5，7', '10:30', 'http://127.0.0.1:8765/v1', '1.3.3', 'a@b'])
def test_ordinary_text_is_left_alone(text):
    assert privacy.scrub(text) == (text, [])


# --- generated material ----------------------------------------------------

def test_generated_python_cases_run_and_say_that_they_are_synthetic(tmp_path):
    path = generate.write_python(RECORDS, 13, tmp_path)
    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', str(path)], cwd=registry.REPOSITORY,
                          capture_output=True, text=True, encoding='utf-8', env=runner._environment(PYTHONPATH=str(registry.REPOSITORY)))
    count = sum(row.check != 'pytest' for row in RECORDS.cases_of(13))
    assert f'{count} passed' in done.stdout, done.stdout[-800:]
    assert registry.UNSEEN in generate.write_python(RECORDS, 28, tmp_path).read_text(encoding='utf-8')


def test_generated_material_is_complete_for_every_scene(tmp_path):
    names = {scene['name'] for scene in generate.scenes()}
    made = generate.generate(RECORDS, sorted(RECORDS.issues), ('replies', 'subtitles', 'windows'), tmp_path)
    assert {path.name.removesuffix('.windows.md') for path in made if path.name.endswith('.windows.md')} == names
    for path in made:
        if path.name.endswith('.windows.md'):
            text = path.read_text(encoding='utf-8')
            assert registry.UNSEEN in text and '尚未在 Windows 實機執行過' in text
    srt = (tmp_path / '0027-continuation.srt').read_text(encoding='utf-8')
    assert '1\n00:00:00,000 --> 00:00:01,000\n如果今天下雨\n' in srt and '00:00:01,160 --> 00:00:02,000' in srt


def test_the_synthetic_project_opens_in_the_app(tmp_path):
    from twobyteasr.projects.studio_project import load_project
    scene = next(row for row in generate.scenes() if row['name'] == '0028-numbers-ja')
    captions, replies, video = generate.scene_material(scene, RECORDS)
    path = generate.write_project(scene, captions, video, tmp_path)
    project = load_project(str(path))
    assert [cue.text for cue in project.cues] == list(replies)


def test_the_video_command_numbers_its_frames():
    command = generate.video_command('ffmpeg', Path('x.mp4'), 5, 30, [1.0])
    assert ' '.join(command).count('drawbox') == generate.BITS and 'between(t' in ' '.join(command)


def test_the_fixed_reply_service_answers_the_real_translation_client():
    """The desktop app's own provider talks to the service, as it would on Windows."""
    from twobyteasr.providers import llm_config
    from twobyteasr.providers.provider_service import ProviderService
    from twobyteasr.subtitle_rules.subtitle_translation import SourceCue, TranslationSource, translate
    server = make_server({'今日はいい天気です': '今天天气很好', 'また明日': '明天见'})
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert server.server_address[0] == '127.0.0.1'
        base = f'http://127.0.0.1:{server.server_port}/v1'
        profile = dict(provider='custom', base_url=base, model='fixed-replies', protocol='openai_compatible_chat', transport='openai_compatible')
        settings = {'switches': {}, 'models': {
            'polish_provider': 'custom', 'polish_base_url': base, 'polish_model': 'fixed-replies', 'polish_protocol': 'openai_compatible_chat',
            'polish_transport': 'openai_compatible', llm_config.ACTIVE_SERVICE_KEY: 'custom', llm_config.PROFILES_KEY: {'custom': profile}}}
        source = TranslationSource(cues=tuple(SourceCue(f'c{i}', text, i * 2000, i * 2000 + 1800, '', '', i)
                                              for i, text in enumerate(('今日はいい天気です', 'また明日'))), records={}, references={}, language='ja')
        result = translate(source, None, ProviderService(workers=1).client_for_stage(settings, 'polish'), target='zh-Hans')
        with urllib.request.urlopen(base + '/models', timeout=10) as answer:
            assert json.loads(answer.read())['data'][0]['id'] == 'fixed-replies'
    finally:
        server.shutdown()
        server.server_close()
    assert not result.failed and [item.text for item in result.translations.values()] == ['今天天气很好', '明天见']


# --- command line ----------------------------------------------------------

def test_known_defects_do_not_fail_a_run_unless_asked(capsys):
    assert cli.main(['run', '--case', '27-find-list*']) == 0
    assert '已知未解決' in capsys.readouterr().out
    assert cli.main(['run', '--case', '27-find-list*', '--strict']) == 1


def test_a_fixed_open_defect_is_pointed_out(monkeypatch, capsys):
    monkeypatch.setattr(cli.runner, 'run', lambda cases, *_a, **_k: {row.id: runner.Outcome('pass') for row in cases})
    assert cli.main(['run', '--case', '27-find-list-digits-exact']) == 0
    assert re.search(r'open_defects\.json 移除編號.*\n\s+27-find-list-digits-exact', capsys.readouterr().out)


def test_the_desktop_walkthrough_records_what_was_seen(tmp_path):
    answers = iter(['p', 'x', 'f', '時間軸沒動', 's'])
    options = cli.build_parser().parse_args(['desktop', '0011-frame-step', '--out', str(tmp_path)])
    assert cli.cmd_desktop(RECORDS, options, ask=lambda _text: next(answers)) == 1
    done = json.loads(next(tmp_path.glob('*.json')).read_text(encoding='utf-8'))
    assert [row['result'] for row in done['steps']] == ['pass', 'fail', 'skipped']
    assert not done['complete'] and done['original_case'] == registry.UNSEEN
