"""Cloud prompt hints are part of the paid question, not a reason to silently pay twice."""
from pathlib import Path

import pytest

from tests.test_film_renamed_keeps_paid_answers import context, root, film, opened  # noqa: F401
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
from twobyteasr.providers.asr_api_process import cache_hint_signature
from twobyteasr.providers.cloud_api_worker import failure_from_text
from twobyteasr.recognition import asr, cache


def terms(ctx, *names, aliases=(), revision='1'):
    ctx.enable_domain_terms = True
    ctx.requested_language = ctx.task_language = 'zh'
    rows = tuple(TermEntry(name, aliases) for name in names)
    ctx.glossary_snapshot = GlossarySnapshot((GlossaryLibrary('mine', '我的词库', revision, rows),))


def dependency(protocol='dashscope_multimodal', model='custom-asr'):
    endpoint = dict(model=model, protocol=protocol, url='https://example.invalid/v1')
    return dict(api_protocol=protocol, api_identity={'model': model}, vad=[dict(start=0., end=2.)],
                **cache_hint_signature(endpoint, {}, 'zh'))


@pytest.mark.parametrize('protocol', ['dashscope_multimodal', 'openai_transcription', 'azure_transcription'])
def test_paid_prompts_survive_move_rename_retry_and_reverting_terms(context, root, film, protocol):
    _, ctx, _ = context
    import numpy as np
    from types import SimpleNamespace
    from tests.test_qwen_asr_api import FakeResponse, OpenAIResponse

    calls = []
    endpoint = dict(provider='custom', protocol=protocol, model='custom-asr', api_key='fake',
                    url='https://example.invalid/v1')

    def post(_url, **body):
        if protocol == 'dashscope_multimodal':
            calls.append(body['json']['input']['messages'][0]['content'][0]['text'])
            return FakeResponse()
        calls.append(body['data']['prompt'])
        return OpenAIResponse()

    def run():
        return cache.run_cached_stage('primary_api', opened(film), request, extra_signature=dependency(protocol))

    def request():
        asr.call_qwen_asr_api(np.zeros(1600, dtype=np.float32), asr.build_qwen_asr_context(ctx.media_path),
                              endpoint=endpoint, requests_module=SimpleNamespace(post=post))
        return [len(calls)]

    ctx.media_path = str(film)
    terms(ctx, '妮夏')
    assert run() == [1] and '妮夏' in calls[0]
    new_parent = film.parent / '新目录'
    new_parent.mkdir()
    film = film.rename(new_parent / '另一个名字.mp4')
    ctx.media_path = str(film)
    terms(ctx, '妮夏', revision='new')
    assert run() == [1]
    terms(ctx, '妮夏', '鳴潮')
    with pytest.raises(RuntimeError) as changed:
        run()
    assert failure_from_text(' '.join(str(changed.value).split()))['resubmit'] is True
    assert len(calls) == 1
    ctx.asr_settings_snapshot = {'models': {'cloud_resubmit_confirmed': True}}
    assert run() == [2] and '鳴潮' in calls[1]
    ctx.asr_settings_snapshot = {}
    assert run() == [2]
    terms(ctx, '妮夏')
    assert run() == [1]
    ctx.enable_domain_terms = False
    with pytest.raises(RuntimeError, match='热词'):
        run()
    assert len(calls) == 2


def test_default_legacy_transcript_is_preserved(context):
    _, ctx, folder = context
    terms(ctx)
    old = dependency()
    assert 'prompt_hotwords' not in old
    cache.store_cached_stage_value('primary_api', folder, ['原稿'], extra_signature=old)
    path = Path(folder['cache_dir']) / 'primary_api.json'
    original = path.read_bytes()
    terms(ctx, '妮夏')
    current = dependency()
    assert not cache.cached_stage_is_valid('primary_api', folder, current)
    with pytest.raises(RuntimeError, match='热词'):
        cache.run_cached_stage('primary_api', folder, lambda: pytest.fail('automatic charge'), extra_signature=current)
    ctx.asr_settings_snapshot = {'models': {'cloud_resubmit_confirmed': True}}
    assert cache.run_cached_stage('primary_api', folder, lambda: ['新稿'], extra_signature=current) == ['新稿']
    ctx.asr_settings_snapshot = {}
    assert path.read_bytes() == original
    assert cache.cached_stage_is_valid('primary_api', folder, current)
    terms(ctx)
    assert cache.run_cached_stage('primary_api', folder, lambda: pytest.fail('paid twice'), extra_signature=old) == ['原稿']


def test_only_effective_terms_and_readings_change_the_prompt_key(context):
    _, ctx, _ = context
    terms(ctx, '鎖暝')
    original = dependency()
    terms(ctx, '鎖暝', aliases=('サメイ',))
    assert dependency() != original
    words = [f'名字{i:03d}' for i in range(asr.QWEN_CONTEXT_MAX_TERMS)]
    terms(ctx, *words)
    full = dependency()
    terms(ctx, *words, '名字999')
    assert dependency() == full
    ctx.language_guard_repair = True
    assert 'prompt_hotwords' not in dependency()


def test_multipart_tail_cut_does_not_trigger_another_request(context):
    _, ctx, _ = context
    words = [f'角色完整名称{i:04d}' for i in range(75)]
    terms(ctx, *words)
    multipart = dependency('openai_transcription')
    full = dependency()
    terms(ctx, *words, '最后')
    assert dependency('openai_transcription') == multipart
    assert dependency() != full


def test_filetrans_native_and_retired_profile_stay_separate(context):
    from twobyteasr.providers.qwen31_asr import FILETRANS
    from twobyteasr.providers.llm_config import validate_qwen_asr_endpoint

    _, ctx, _ = context
    terms(ctx, '妮夏')
    native = dependency('dashscope_filetrans', FILETRANS)
    retired = dependency('openai_chat', 'qwen3-asr-flash')
    assert 'api_hints_v2' in native and 'prompt_hotwords' not in native
    terms(ctx, '妮夏', '鳴潮')
    assert dependency('dashscope_filetrans', FILETRANS) != native
    assert dependency('openai_chat', 'qwen3-asr-flash') != retired
    with pytest.raises(RuntimeError, match='Filetrans'):
        validate_qwen_asr_endpoint(dict(model='qwen3-asr-flash', protocol='openai_chat'))


def test_completion_retry_requires_an_explicit_choice(context, monkeypatch):
    import json
    from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox, QPushButton, QWidget
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.recognition.service import MediaResult, RunOptions

    _, ctx, folder = context
    terms(ctx, '妮夏')
    cache.run_cached_stage('primary_api', folder, lambda: ['原稿'], extra_signature=dependency())
    terms(ctx, '妮夏', '鳴潮')
    with pytest.raises(RuntimeError) as changed:
        cache.run_cached_stage('primary_api', folder, lambda: pytest.fail('automatic charge'), extra_signature=dependency())

    app = QApplication.instance() or QApplication([])
    shell = MainWindow.__new__(MainWindow)
    QWidget.__init__(shell)
    shell.result_task_selector = QComboBox(shell)
    shell.retry_failed_button = QPushButton(shell)
    shell._last_failed_items = [MediaResult('test.mp4', 'failed', error=' '.join(str(changed.value).split()))]
    shell._last_run_options = RunOptions(settings_snapshot_json='{"models": {}}')
    shell._switch_page = lambda _page: None
    shell._refresh_media_summary = lambda: None
    dispatched = []
    shell._start_run = lambda: dispatched.append(shell._retry_run_options)

    def respond(box):
        assert '热词' in box.text() and '计费' in box.text()
        next(b for b in box.buttons() if box.buttonRole(b) == choice).click()
        return 0

    monkeypatch.setattr(QMessageBox, 'exec', respond)
    try:
        choice = QMessageBox.ButtonRole.RejectRole
        shell._retry_failed_items()
        app.processEvents()
        assert not dispatched
        choice = QMessageBox.ButtonRole.AcceptRole
        shell._retry_failed_items()
        app.processEvents()
        assert len(dispatched) == 1
        ctx.asr_settings_snapshot = json.loads(dispatched[0].settings_snapshot_json)
        assert cache.run_cached_stage('primary_api', folder, lambda: ['新稿'], extra_signature=dependency()) == ['新稿']
    finally:
        shell.deleteLater()
        app.processEvents()
