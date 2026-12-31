"""A refused key must say why, and the guide must lead to the page that fixes it (2026-12-31).

A user with money in the account and an active key saw nothing but "HTTP 401" from BytePlus Seed ASR 2.5, and
both guide steps opened the interface documentation. The replies below are what the services answered an
invalid key on 2026-12-31. No remote requests here.
"""
import io
import json

import pytest
import requests

from tests.test_seed_scribe import chunk, private, reply, speech  # noqa: F401
from twobyteasr.providers import api_setup_catalog as catalog, recorded_job, scribe_v3 as scribe, seed_standard as seed
from twobyteasr.providers.recording_catalog import SERVICES, options

KEY = 'synthetic-only'


def refused(status=401, code='45000010', message='Invalid X-Api-Key', body=True):
    answer = reply(dict(header=dict(reqid='r', code=int(code), message=message)) if body else None, status=status)
    if not body:
        answer.headers.update({'X-Api-Status-Code': code, 'X-Api-Message': message})
    answer.headers['X-Tt-Logid'] = '202612311748278DDC2398867927878DC0'
    return answer


def sent(monkeypatch, *answers):
    from unittest.mock import Mock
    post = Mock(side_effect=answers)
    monkeypatch.setattr(recorded_job, 'post_streaming', post)
    return post


@pytest.mark.parametrize('body', [True, False])
def test_seed_401_keeps_the_code_and_the_reason(monkeypatch, chunk, body):
    post = sent(monkeypatch, refused(body=body), reply(code='20000000'), reply(code='20000003'))
    with pytest.raises(recorded_job.Rejected) as error:
        seed.transcribe(**chunk, storage=private())
    text = str(error.value)
    assert 'HTTP 401' in text and '45000010' in text and 'Invalid X-Api-Key' in text
    assert '202612311748278DDC2398867927878DC0' in text and KEY not in text
    problem = error.value.problem
    assert problem.category == 'key' and problem.link == seed.KEYS_PAGE and 'Invalid X-Api-Key' in problem.message
    assert 'App ID' in problem.action and 'ModelArk' in problem.action
    receipt = chunk['checkpoint'].read_text('utf8')
    assert KEY not in receipt and 'signature' not in receipt
    seed.transcribe(**chunk, storage=private())                      # refused outright, so a later run may send it
    assert [c.args[0].rsplit('/', 1)[-1] for c in post.call_args_list] == ['submit', 'submit', 'query']


@pytest.mark.parametrize('leak', [KEY, 'synthetic%2Donly synthetic-only', 'https://b.oss.example/a.wav?Signature=abc&Expires=1',
                                  'https%3A%2F%2Fb.example%2Fa%3Fsign%3Dabc', 'key synthetic- is bad', 'Bearer abcdef0123456789'])
@pytest.mark.parametrize('body', [True, False])
def test_what_the_service_said_is_shown_without_secrets(monkeypatch, chunk, leak, body):
    sent(monkeypatch, refused(message='denied for ' + leak + ' end', body=body))
    with pytest.raises(recorded_job.Rejected) as error:
        seed.transcribe(**chunk, storage=private())
    shown = str(error.value) + error.value.problem.text() + chunk['checkpoint'].read_text('utf8')
    assert 'denied for' in shown
    for secret in (KEY, 'synthetic-', 'Signature', 'sign%3D', 'abcdef0123456789', 'oss.example'):
        assert secret not in shown


@pytest.mark.parametrize('answer', [reply(None, status=401), reply(status=401, raw='nothing useful'), reply(status=401, raw=[1])])
def test_a_refusal_without_a_reason_still_says_the_status(monkeypatch, chunk, answer):
    sent(monkeypatch, answer)
    with pytest.raises(recorded_job.Rejected, match='HTTP 401'):
        seed.transcribe(**chunk, storage=private())


def test_an_old_console_login_goes_in_its_two_headers(monkeypatch, chunk):
    post = sent(monkeypatch, reply(code='20000000'), reply(code='20000003'))
    seed.transcribe(**chunk, storage=private(), app_id=' 1234567890 ')
    for call in post.call_args_list:
        headers = call.kwargs['headers']
        assert headers['X-Api-App-Key'] == '1234567890' and headers['X-Api-Access-Key'] == KEY
        assert 'X-Api-Key' not in headers and headers['X-Api-Resource-Id'] == 'volc.seedasr.auc'
    assert seed.headers_for(KEY, '', 'id') == {
        'X-Api-Key': KEY, 'X-Api-Request-Id': 'id', 'X-Api-Resource-Id': 'volc.seedasr.auc', 'X-Api-Sequence': '-1'}
    with pytest.raises(ValueError, match='App ID'):
        seed.clean_app_id('123 456')


def test_the_app_id_changes_nothing_for_those_who_do_not_use_it():
    """The options are part of what tells saved, paid results apart."""
    assert options('seed_standard', {}) == options('seed_standard', dict(seed_standard_app_id='  ')) == dict(recording_context='')
    assert options('seed_standard', dict(seed_standard_app_id='12')) == dict(recording_context='', recording_app_id='12')
    from twobyteasr.providers.asr_api_process import cache_hint_signature
    endpoint = dict(SERVICES['seed_standard'].preset('seed_standard'), provider='seed_standard', api_key=KEY)
    plain, empty, other = (cache_hint_signature(endpoint, dict(models=models), 'zh') for models in (
        {}, dict(seed_standard_app_id=''), dict(seed_standard_app_id='12')))
    assert plain == empty != other


def test_a_service_that_is_not_activated_is_not_a_wrong_key():
    problem = seed.problem(403, '45000030', '[resource_id=volc.seedasr.auc] requested resource not granted')
    assert problem.category == 'not_activated' and problem.link == seed.CONSOLE
    assert seed.problem(401, '45000010', 'requested grant not found', app_id='12').link.endswith('/voice/app')
    assert seed.problem(429, '', '').category == 'rate_limit' and seed.problem(500, '', '') is None


def test_a_request_turned_down_with_http_200_can_be_sent_again(monkeypatch, chunk):
    def turned_down(code, message):
        answer = reply(code=code)
        answer.headers['X-Api-Message'] = message
        return answer
    post = sent(monkeypatch, turned_down('45000001', 'invalid request'), reply(code='20000000'),
                turned_down('55000031', 'server busy'), reply(code='20000003'))
    with pytest.raises(recorded_job.Rejected, match='45000001：invalid request'):
        seed.transcribe(**chunk, storage=private())
    with pytest.raises(RuntimeError, match='55000031：server busy') as error:
        seed.transcribe(**chunk, storage=private())
    assert not isinstance(error.value, recorded_job.Rejected)          # accepted before: keep asking for that task
    seed.transcribe(**chunk, storage=private())
    assert [c.args[0].rsplit('/', 1)[-1] for c in post.call_args_list] == ['submit', 'submit', 'query', 'query']


@pytest.mark.parametrize('status,category', [('invalid_api_key', 'key'), ('missing_permissions', 'permission'),
                                             ('quota_exceeded', 'balance')])
def test_scribe_says_which_401_it_was(monkeypatch, chunk, status, category):
    sent(monkeypatch, reply(dict(detail=dict(type='authentication_error', code='unauthorized', status=status,
                                             message='no ' + KEY)), status=401), reply(speech()))
    with pytest.raises(recorded_job.Rejected) as error:
        scribe.transcribe(**chunk)
    assert error.value.problem.category == category and status in str(error.value) and KEY not in str(error.value)
    assert scribe.transcribe(**chunk)['text'] == '啊'


def test_fun_flash_says_why_too(monkeypatch, chunk):
    from unittest.mock import Mock
    from twobyteasr.providers import cloud_http_post, fun_flash
    monkeypatch.setattr(cloud_http_post, 'post', Mock(return_value=reply(
        dict(code='InvalidApiKey', message='Invalid API-key provided.', request_id='r'), status=401)))
    with pytest.raises(fun_flash.ASRProtocolError) as error:
        fun_flash.transcribe(**dict(chunk, speakers=False), record_usage=False)
    assert 'HTTP 401' in str(error.value) and 'InvalidApiKey：Invalid API-key provided.' in str(error.value)
    assert error.value.category == 'authentication' and error.value.problem.category == 'key'


# ---- The free check ----

class Client:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.mark.parametrize('answer,status', [
    (refused(), 'fail'), (refused(status=403, code='45000030', message='requested resource not granted'), 'fail'),
    (refused(status=200, code='45000001', message='task not found', body=False), 'pass'),
    (reply(status=503), 'unknown'), (reply(status=404), 'unknown'), (refused(status=429, code='45000131', message='busy'), 'unknown'),
    (requests.ConnectionError('https://x.example/?key=' + KEY), 'unknown')])
def test_the_free_check_asks_byteplus_without_any_audio(answer, status):
    from twobyteasr.providers.cloud_api_test import free_checks
    client = Client(answer)
    endpoint = dict(SERVICES['seed_standard'].preset('seed_standard'), provider='seed_standard', api_key=KEY)
    report = free_checks(endpoint, client=client)
    (url, kwargs), = client.calls
    assert url == seed.BASE + '/query' and kwargs['json'] == {} and kwargs['headers']['X-Api-Key'] == KEY
    assert report.status('key') == status
    assert all(KEY not in check.detail for check in report.checks)


# ---- What the window and the guide show ----

def test_the_worker_hands_the_reason_and_the_page_to_the_window(monkeypatch, capsys, chunk):
    from twobyteasr.providers import cloud_api_worker as worker
    from twobyteasr.providers.cloud_api_test import failure_detail
    sent(monkeypatch, refused())
    monkeypatch.setattr(worker, '_ensure_stdio', lambda: None)
    monkeypatch.setattr(worker.sys, 'stdin', io.StringIO('{}'))
    monkeypatch.setattr(worker, 'run', lambda _request: seed.transcribe(**chunk, storage=private()))
    assert worker.main() == 1
    log = capsys.readouterr().err
    problem = worker.failure_from_text(log)
    assert problem['category'] == 'key' and problem['link'] == seed.KEYS_PAGE and problem['resubmit'] is False
    error = RuntimeError(log)
    error.problem = problem
    assert '45000010' in failure_detail(error) and 'Invalid X-Api-Key' in log
    assert KEY not in log and 'signature' not in log


@pytest.mark.parametrize('key,signup,keys', [
    ('seed_standard', 'https://console.byteplus.com/auth/signup', 'https://console.byteplus.com/voice/new/setting/apikeys'),
    ('fun_flash', 'https://account.aliyun.com/register/', 'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key'),
    ('scribe_v3', 'https://elevenlabs.io/app/sign-up', 'https://elevenlabs.io/app/developers/api-keys')])
def test_the_first_steps_open_the_site_and_the_key_page(key, signup, keys):
    guide = catalog.guide_for(key)
    steps = {step.role: step for step in catalog.walkthrough(guide)}
    assert steps['account'].url.startswith(signup) and steps['key'].url.startswith(keys)
    assert not any(step.url == SERVICES[key].docs for step in steps.values())
    assert [link.label for link in guide.links if link.url == SERVICES[key].docs] == ['接口文档']
    if key == 'seed_standard':
        assert [step.role for step in catalog.walkthrough(guide)] == ['account', 'topup', 'key', 'paste']
        assert steps['topup'].url == seed.CONSOLE and steps['topup'].label == '开通服务'


@pytest.mark.parametrize('key', list(SERVICES))
@pytest.mark.parametrize('language', ['zh-CN', 'zh-Hant'])
def test_the_tutorials_name_the_same_pages(key, language):
    from pathlib import Path
    text = (Path(__file__).parents[1] / 'docs' / 'api-setup' / f'{key}.{language}.md').read_text('utf8')
    steps = {step.role: step for step in catalog.walkthrough(catalog.guide_for(key))}
    assert steps['account'].url in text and steps['key'].url in text and SERVICES[key].docs in text


def test_a_service_that_is_hard_to_join_says_so_before_the_user_tries():
    """2026-12-31 (user in Taiwan): BytePlus refused to activate Seed ASR, after the whole guide had been followed."""
    import os
    from pathlib import Path
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication, QLabel
    from twobyteasr.local_models.model_workshop import ModelPickerPanel, ModelWorkshopPage
    app = QApplication.instance() or QApplication([])
    root = Path(__file__).parents[1]
    text = SERVICES['seed_standard'].caution
    assert '谨慎' in text and '很难注册' in text
    assert [key for key, service in SERVICES.items() if service.caution] == ['seed_standard']
    assert [guide.key for guide in catalog.ASR_GUIDES if guide.caution] == ['seed_standard']
    for language in ('en', 'ja', 'zh-Hant'):
        assert json.loads((root / f'twobyteasr/locales/{language}.json').read_text('utf8'))[text]
    for language, words in (('zh-CN', '很难注册'), ('zh-Hant', '很難註冊')):
        assert words in (root / f'docs/api-setup/seed_standard.{language}.md').read_text('utf8')
    page = ModelWorkshopPage(root, {'models': {}})
    picker = ModelPickerPanel(page, 'primary')
    shown = {key: [label.text() for label in picker.cards[key].findChildren(QLabel, 'pickerCaution')]
             for key in SERVICES}
    assert shown == dict(seed_standard=[text], fun_flash=[], scribe_v3=[])
    for widget in (picker, page):
        widget.deleteLater()
    app.processEvents()


def test_the_app_id_is_kept_and_used(monkeypatch):
    import subtitle_core
    monkeypatch.setattr(subtitle_core, 'RUNTIME_SETTINGS', json.loads(json.dumps(subtitle_core.RUNTIME_SETTINGS)))
    subtitle_core.configure_runtime_asr(dict(qwen_asr_api_provider='seed_standard', qwen_asr_api_protocol='seed_standard',
                                             qwen_asr_api_model=seed.MODEL, qwen_asr_api_url=seed.URL,
                                             seed_standard_app_id=' 1234567890 '))
    from twobyteasr.storage.settings import load_runtime_settings
    from twobyteasr.providers.llm_config import qwen_asr_endpoint_from_settings
    settings = load_runtime_settings()[0]
    assert settings['models']['seed_standard_app_id'] == '1234567890'
    assert qwen_asr_endpoint_from_settings(settings)['recording_app_id'] == '1234567890'
    field = next(f for f in catalog.guide_for('seed_standard').fields if f.key == 'seed_standard_app_id')
    assert field.advanced and not field.required and not field.secret
