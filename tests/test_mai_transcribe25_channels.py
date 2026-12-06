"""MAI-Transcribe 2.5 leads 主力转写, through OpenRouter, Azure Speech or Vercel (2026-12-04).

User request: Microsoft's MAI-Transcribe-2.5 (released 2026-12-03) is the
recommended primary transcription in the model workshop, first in the list,
and OpenRouter, Azure and the Vercel AI Gateway all work as channels.
Request shapes follow Microsoft's MAI-Transcribe page (Azure fast
transcription ``definition``), OpenRouter's STT guide and the AI SDK gateway
transcription model (Vercel ``/v4/ai/transcription-model``).
"""
import json

import numpy as np
import pytest

AZURE_URL = ('https://myspeech.cognitiveservices.azure.com/speechtotext/transcriptions:transcribe'
             '?api-version=2025-10-15')
VERCEL_URL = 'https://ai-gateway.vercel.sh/v4/ai/transcription-model'
AZURE = dict(provider='azure_speech_mai', protocol='azure_speech_transcribe', model='MAI-Transcribe-2.5',
             url=AZURE_URL, api_key='azure-secret')
VERCEL = dict(provider='vercel_ai_gateway', protocol='vercel_gateway_transcription',
              model='microsoft/mai-transcribe-2.5', url=VERCEL_URL, api_key='vck-secret')

# Azure fast transcription response shape (Transcribe REST reference 2025-10-15).
AZURE_REPLY = {
    'durationMilliseconds': 9000,
    'combinedPhrases': [{'text': '大家好 Hello everyone'}],
    'phrases': [
        {'offsetMilliseconds': 500, 'durationMilliseconds': 700, 'text': '大家好', 'speaker': 0, 'locale': 'zh',
         'words': [{'text': '大', 'offsetMilliseconds': 500, 'durationMilliseconds': 200},
                   {'text': '家', 'offsetMilliseconds': 700, 'durationMilliseconds': 200},
                   {'text': '好', 'offsetMilliseconds': 900, 'durationMilliseconds': 300}]},
        {'offsetMilliseconds': 4000, 'durationMilliseconds': 1500, 'text': 'Hello everyone.', 'speaker': 1,
         'locale': 'en',
         'words': [{'text': 'Hello', 'offsetMilliseconds': 4000, 'durationMilliseconds': 600},
                   {'text': 'everyone.', 'offsetMilliseconds': 4700, 'durationMilliseconds': 800}]},
    ],
}


class _Response:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.reason = 'OK'
        self._payload = payload if payload is not None else {}
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload


def _fake_requests(responses):
    import types
    calls = []

    def post(url, **kwargs):
        calls.append(dict(kwargs, url=url))
        return responses[min(len(calls) - 1, len(responses) - 1)]
    module = types.ModuleType('requests')
    module.post = post
    return module, calls


def _call(endpoint, responses, **extra):
    from twobyteasr.recognition.asr import call_qwen_asr_api
    module, calls = _fake_requests(responses)
    result = call_qwen_asr_api(np.zeros(1600, dtype=np.float32), '', requests_module=module,
                               endpoint=dict(endpoint, **extra))
    return result, calls


def _definition(call):
    name, text, mime = call['files']['definition']
    assert name is None and mime == 'application/json'
    return json.loads(text)


# ------------------------------------------------------------ workshop

def test_mai_25_is_the_first_recommended_primary_card():
    from twobyteasr.local_models import model_workshop as workshop
    from twobyteasr.local_models.model_picker_copy import recommended_for
    card = next(model for model in workshop.MODELS if model.key == 'mai_latest')
    assert card.name == 'MAI-Transcribe 2.5' and card.recommended
    assert {'TIMESTAMP', 'DIARIZATION'} <= set(card.asr_capabilities)
    assert workshop.api_presets_of(card) == ('openrouter_word', 'azure_speech_mai', 'vercel_ai_gateway')
    assert workshop.CANONICAL_MODEL_ORDER[0] == 'mai_latest'
    cards = {model.key: model for model in workshop.MODELS}
    primary = [key for key in workshop.CANONICAL_MODEL_ORDER
               if key in cards and 'primary' in workshop._browser_groups(cards[key])]
    assert primary[:2] == ['mai_latest', 'mosi_moss_pro']
    assert recommended_for('primary')[0] == 'mai_latest'


@pytest.mark.parametrize('provider, model', [('openrouter_word', 'microsoft/mai-transcribe-2.5'),
                                             ('azure_speech_mai', 'MAI-Transcribe-2.5'),
                                             ('vercel_ai_gateway', 'microsoft/mai-transcribe-2.5')])
def test_each_channel_presets_mai_25_and_maps_back_to_the_mai_card(provider, model):
    from twobyteasr.app.ui import ASR_API_PRESETS
    from twobyteasr.local_models.model_workshop import card_api_preset, model_for_backend
    assert ASR_API_PRESETS[provider]['model'] == model
    card = model_for_backend('primary', 'api', provider)
    assert card is not None and card.key == 'mai_latest'
    assert card_api_preset(card, {'qwen_asr_api_provider': provider}) == provider
    assert card_api_preset(card, {'qwen_asr_api_provider': 'mosi_moss_pro'}) == 'openrouter_word'


def test_card_actions_keep_the_saved_channel():
    from twobyteasr.providers.mai_transcribe import resolve_channel
    assert resolve_channel('openrouter_word', 'azure_speech_mai') == 'azure_speech_mai'
    assert resolve_channel('openrouter_word', 'mosi_moss_pro') == 'openrouter_word'
    assert resolve_channel('mosi_moss_pro', 'vercel_ai_gateway') == 'mosi_moss_pro'


@pytest.mark.parametrize('provider, model', [('azure_speech_mai', 'MAI-Transcribe-2.5'),
                                             ('vercel_ai_gateway', 'microsoft/mai-transcribe-2.5')])
def test_card_is_in_use_on_azure_or_vercel(monkeypatch, provider, model):
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage
    asked = []
    monkeypatch.setattr('twobyteasr.providers.llm_config.read_asr_api_key',
                        lambda p, u='': (asked.append((p, u)) or ('saved-key', 'test')) if p == provider else ('', ''))
    app = QApplication.instance() or QApplication([])
    page = ModelWorkshopPage(Path(__file__).resolve().parents[1], {'models': {
        'qwen_asr_api_provider': provider, 'qwen_asr_api_model': model, 'qwen_asr_api_url': 'https://saved.example/x',
        'qwen_asr_api_protocol': 'azure_speech_transcribe', 'primary_asr_backend': 'api'}})
    card = page._cards['mai_latest'].model
    assert page._model_state(card) == 'selected'
    assert page._api_model_for(card) == model
    assert (provider, 'https://saved.example/x') in asked
    page.deleteLater()
    app.processEvents()


# ------------------------------------------------------------ settings, validation

@pytest.mark.parametrize('provider, protocol, model', [
    ('azure_speech_mai', 'azure_speech_transcribe', 'MAI-Transcribe-2.5'),
    ('vercel_ai_gateway', 'vercel_gateway_transcription', 'microsoft/mai-transcribe-2.5')])
def test_new_channels_survive_settings_load(provider, protocol, model):
    from twobyteasr.storage.settings import DEFAULT_SETTINGS, _merge_known_settings
    settings, warnings = _merge_known_settings(DEFAULT_SETTINGS, {'models': {
        'qwen_asr_api_provider': provider, 'qwen_asr_api_protocol': protocol, 'qwen_asr_api_model': model}})
    assert settings['models']['qwen_asr_api_protocol'] == protocol
    assert not any('qwen_asr_api_protocol' in warning for warning in warnings)


@pytest.mark.parametrize('value', ['https://myspeech.cognitiveservices.azure.com/', 'myspeech.cognitiveservices.azure.com',
                                   AZURE_URL])
def test_azure_resource_endpoint_becomes_the_transcribe_route(value):
    from twobyteasr.providers.mai_transcribe import azure_transcribe_url
    assert azure_transcribe_url(value) == AZURE_URL


def test_azure_region_name_and_other_api_version_are_kept():
    from twobyteasr.providers.mai_transcribe import azure_transcribe_url
    assert azure_transcribe_url('eastus') == ('https://eastus.api.cognitive.microsoft.com/speechtotext/'
                                              'transcriptions:transcribe?api-version=2025-10-15')
    assert azure_transcribe_url(AZURE_URL.replace('2025-10-15', '2026-01-01')).endswith('api-version=2026-01-01')


def test_channels_accept_only_mai_and_azure_needs_the_transcribe_route():
    from twobyteasr.providers.llm_config import validate_qwen_asr_endpoint
    validate_qwen_asr_endpoint(AZURE)
    validate_qwen_asr_endpoint(VERCEL)
    validate_qwen_asr_endpoint(dict(VERCEL, model='microsoft/mai-transcribe-2'))
    with pytest.raises(RuntimeError, match='MAI-Transcribe'):
        validate_qwen_asr_endpoint(dict(VERCEL, model='openai/gpt-transcribe'))
    with pytest.raises(RuntimeError, match='Endpoint'):
        validate_qwen_asr_endpoint(dict(AZURE, url='https://myspeech.cognitiveservices.azure.com'))


# ------------------------------------------------------------ Azure Speech request and reply

def test_azure_request_asks_mai_25_with_words_speakers_style_and_phrases():
    result, calls = _call(AZURE, [_Response(200, AZURE_REPLY)], azure_phrases=['鸣潮', '今汐'], style='verbatim')
    call = calls[0]
    assert call['url'] == AZURE_URL
    assert call['headers'] == {'Ocp-Apim-Subscription-Key': 'azure-secret'}
    assert call['files']['audio'][0] == 'chunk.wav' and call['files']['audio'][1][:4] == b'RIFF'
    definition = _definition(call)
    assert definition['enhancedMode'] == {'enabled': True, 'model': 'MAI-Transcribe-2.5',
                                          'modelOptions': {'timestamps': 'word', 'transcribeStyle': 'verbatim'}}
    assert definition['diarization'] == {'enabled': True}
    assert definition['phraseList'] == {'phrases': ['鸣潮', '今汐']}
    assert 'locales' not in definition     # automatic language unless the user set one
    assert [s['text'] for s in result['segments']] == ['大家好', 'Hello everyone.']
    assert result['segments'][0]['speaker'] != result['segments'][1]['speaker']
    assert abs(result['segments'][1]['start'] - 4.0) < 1e-6 and abs(result['segments'][1]['end'] - 5.5) < 1e-6
    assert [w['text'] for w in result['words']][:3] == ['大', '家', '好']


def test_azure_reply_becomes_word_timed_rows_with_two_speakers():
    from twobyteasr.recognition.asr import _api_transcription_rows
    result, _calls = _call(AZURE, [_Response(200, AZURE_REPLY)])
    rows = _api_transcription_rows(result, dict(start=10.0, end=20.0))
    assert [row['text'] for row in rows] == ['大家好', 'Hello everyone.']
    assert rows[0]['speaker'] != rows[1]['speaker']
    assert abs(float(rows[1]['start']) - 14.0) < 0.05
    assert all(row.get('timing_precision') == 'word' for row in rows)


def test_azure_400_drops_the_phrase_list_first_then_speakers_and_style():
    bad = _Response(400, {'error': {'code': 'InvalidArgument', 'message': 'bad definition'}})
    _result, calls = _call(AZURE, [bad, bad, _Response(200, AZURE_REPLY)], azure_phrases=['鸣潮'])
    first, second, third = (_definition(call) for call in calls)
    assert 'phraseList' in first and 'phraseList' not in second and second['diarization'] == {'enabled': True}
    assert 'diarization' not in third and third['enhancedMode']['modelOptions'] == {'timestamps': 'word'}
    assert third['enhancedMode']['model'] == 'MAI-Transcribe-2.5'


def test_azure_error_message_reaches_the_user():
    with pytest.raises(RuntimeError, match='HTTP 401.*Access denied'):
        _call(AZURE, [_Response(401, {'error': {'code': '401', 'message': 'Access denied due to invalid key.'}})])


def test_language_choice_is_sent_as_one_locale(monkeypatch):
    from twobyteasr.providers import asr_language_control
    real = asr_language_control.policy
    monkeypatch.setattr(asr_language_control, 'policy', lambda endpoint, requested: real(endpoint, 'zh'))
    _result, calls = _call(AZURE, [_Response(200, AZURE_REPLY)])
    assert _definition(calls[0])['locales'] == ['zh']


# ------------------------------------------------------------ Vercel AI Gateway request and reply

def test_vercel_request_uses_the_gateway_transcription_route():
    _result, calls = _call(VERCEL, [_Response(200, {'text': '', 'segments': []})], azure_phrases=['守岸人'])
    call = calls[0]
    assert call['url'] == VERCEL_URL
    assert call['headers']['Authorization'] == 'Bearer vck-secret'
    assert call['headers']['ai-model-id'] == 'microsoft/mai-transcribe-2.5'
    assert call['headers']['ai-transcription-model-specification-version'] == '4'
    assert call['headers']['ai-gateway-protocol-version'] == '0.0.1'
    body = call['json']
    assert body['mediaType'] == 'audio/wav' and isinstance(body['audio'], str) and body['audio']
    assert body['providerOptions'] == {'azure': {'timestamps': 'word', 'transcribeStyle': 'clean',
                                                 'diarization': {'enabled': True},
                                                 'phraseList': {'phrases': ['守岸人']}}}


def test_vercel_speakers_come_from_provider_metadata():
    reply = {'text': '大家好 Hello everyone.', 'segments': [{'text': '大家好', 'startSecond': 0.5, 'endSecond': 1.2}],
             'providerMetadata': {'azure': {'phrases': AZURE_REPLY['phrases']}}}
    result, _calls = _call(VERCEL, [_Response(200, reply)])
    assert len(result['segments']) == 2 and result['segments'][0]['speaker'] != result['segments'][1]['speaker']
    assert len(result['words']) == 5


def test_vercel_without_metadata_falls_back_to_normalized_segments():
    reply = {'text': '大家好', 'segments': [{'text': '大家好', 'startSecond': 0.5, 'endSecond': 1.2}],
             'words': [{'text': '大', 'startSecond': 0.5, 'endSecond': 0.7}]}
    result, _calls = _call(VERCEL, [_Response(200, reply)])
    assert result['segments'][0]['start'] == 0.5 and result['segments'][0]['end'] == 1.2
    assert result['words'][0]['text'] == '大'


def test_vercel_400_retries_without_phrases():
    bad = _Response(400, {'error': {'message': 'Unsupported option phraseList', 'type': 'invalid_request_error'}})
    _result, calls = _call(VERCEL, [bad, _Response(200, {'text': '', 'segments': []})], azure_phrases=['鸣潮'])
    assert 'phraseList' in calls[0]['json']['providerOptions']['azure']
    assert 'phraseList' not in calls[1]['json']['providerOptions']['azure']
    assert calls[1]['json']['providerOptions']['azure']['diarization'] == {'enabled': True}


# ------------------------------------------------------------ glossary, cache, chunking

@pytest.mark.parametrize('endpoint', [AZURE, VERCEL, dict(provider='openrouter_word', protocol='openrouter_verbose_json',
                                                          model='microsoft/mai-transcribe-2.5')])
def test_every_mai_channel_gets_the_glossary_phrase_list(monkeypatch, endpoint):
    from twobyteasr.providers import asr_api_process
    monkeypatch.setattr('twobyteasr.glossary.terminology.recognition_hotwords', lambda snapshot: ['鸣潮', '今汐'])
    monkeypatch.setattr('twobyteasr.glossary.terminology.runtime_snapshot', lambda: None)
    hints = asr_api_process.cloud_request_hints(endpoint, {'models': {}})
    assert hints['azure_phrases'] == ['鸣潮', '今汐']


def test_cache_identity_differs_by_channel(monkeypatch):
    from twobyteasr.providers import asr_api_process
    monkeypatch.setattr('twobyteasr.glossary.terminology.recognition_hotwords', lambda snapshot: [])
    monkeypatch.setattr('twobyteasr.glossary.terminology.runtime_snapshot', lambda: None)
    signatures = {json.dumps(asr_api_process.cache_hint_signature(endpoint, {'models': {}}), sort_keys=True)
                  for endpoint in (AZURE, VERCEL, dict(VERCEL, model='microsoft/mai-transcribe-2'))}
    assert len(signatures) == 3


def test_mai_capability_is_shared_by_all_channels():
    from twobyteasr.recognition.asr_capabilities import CLOUD, cloud_capability
    mai = CLOUD['microsoft/mai-transcribe-2']
    for endpoint in (AZURE, VERCEL, dict(protocol='openrouter_verbose_json', model='microsoft/mai-transcribe-2.5')):
        capability = cloud_capability(endpoint)
        assert capability.native_speakers and capability.hotwords and capability.timing == mai.timing


# ------------------------------------------------------------ setup dialog

class _Host:
    def __init__(self, models=None):
        self.saved = []
        self.models = models or {}

    def make(self):
        from twobyteasr.providers.api_setup_dialog import SetupHost
        return SetupHost(settings=lambda: {'models': dict(self.models)}, saved_key=lambda provider, url: '',
                         saved_oss_credentials=lambda: ('', ''),
                         save=lambda provider, values, primary: (self.saved.append((provider, values, primary))
                                                                 or (True, '已保存。')))


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_setup_dialog_switches_between_the_three_mai_channels(qapp):
    from twobyteasr.providers.api_setup_dialog import ApiSetupDialog
    host = _Host()
    dialog = ApiSetupDialog(None, host.make(), kind='asr', initial='openrouter_word')
    box = dialog.mai_channel_box
    assert not box.isHidden()
    assert [box.itemData(i) for i in range(box.count())] == ['openrouter_word', 'azure_speech_mai', 'vercel_ai_gateway']
    assert dialog._fields['model'].text() == 'microsoft/mai-transcribe-2.5'
    box.setCurrentIndex(1)
    assert dialog._guide.key == 'azure_speech_mai'
    dialog._fields['url'].setText('https://myspeech.cognitiveservices.azure.com/')
    dialog._fields['api_key'].setText('azure-key')
    dialog._save(True)
    provider, values, primary = host.saved[-1]
    assert provider == 'azure_speech_mai' and primary
    assert values['url'] == AZURE_URL and values['model'] == 'MAI-Transcribe-2.5'
    box.setCurrentIndex(2)
    assert dialog._guide.key == 'vercel_ai_gateway' and 'url' not in dialog._fields
    dialog.deleteLater()


def test_openrouter_mai_is_no_longer_hidden_as_advanced(qapp):
    from twobyteasr.providers import api_setup_catalog as catalog
    from twobyteasr.providers.api_setup_dialog import ApiSetupDialog
    assert [g.key for g in catalog.ASR_GUIDES][:3] == ['openrouter_word', 'azure_speech_mai', 'vercel_ai_gateway']
    assert all(catalog.guide_for(key).mai_channel and not catalog.guide_for(key).advanced_only
               for key, _label in catalog.MAI_CHANNELS)
    dialog = ApiSetupDialog(None, _Host().make(), kind='asr', initial='mosi_moss_pro')
    choices = dialog.provider_choices()
    assert ('asr', 'azure_speech_mai') in choices and ('asr', 'vercel_ai_gateway') in choices
    assert dialog.mai_channel_box.isHidden()
    dialog.deleteLater()


def test_new_guides_have_tutorials_and_translations():
    from pathlib import Path
    from twobyteasr.i18n import translate
    from twobyteasr.providers import api_setup_catalog as catalog
    root = Path(__file__).resolve().parents[1]
    for key, _label in catalog.MAI_CHANNELS:
        guide = catalog.guide_for(key)
        assert guide.guide_path(root).is_file()
        assert 'MAI-Transcribe 2.5' in guide.guide_text(root, language='zh')
        # Key tooltips start with the shared _KEY_HELP sentence, untranslated before this change too.
        helps = [field.help for field in guide.fields if not field.help.startswith(catalog._KEY_HELP)]
        for text in (guide.title, guide.role, guide.cost, guide.uploads, guide.status_note, guide.account_note,
                     *helps, *(field.short_help for field in guide.fields)):
            if text and any('一' <= ch <= '鿿' for ch in text):
                assert translate(text, 'en') != text, text



def test_azure_drops_only_rejected_speaker_count_hint():
    bad = _Response(400, {'error': {'message': 'maxSpeakers unsupported'}})
    result, calls = _call(AZURE, [bad, _Response(200, AZURE_REPLY)],
                          expected_speakers=4, azure_phrases=['鸣潮'])
    first, second = (_definition(call) for call in calls)
    assert first['diarization'] == {'enabled':True, 'maxSpeakers':4}
    assert second['diarization'] == {'enabled':True}
    assert first['phraseList'] == second['phraseList']
    assert first['enhancedMode'] == second['enhancedMode']
    assert result['segments']


def test_mai_cache_identity_includes_speaker_count_hint(monkeypatch):
    from twobyteasr.providers.asr_api_process import cache_hint_signature
    monkeypatch.setattr('twobyteasr.glossary.terminology.recognition_hotwords', lambda _: [])
    baseline = cache_hint_signature(AZURE, {}, expected_speakers=0)
    assert cache_hint_signature(AZURE, {}, expected_speakers=4) != baseline
    assert cache_hint_signature(AZURE, {}, expected_speakers=1) == cache_hint_signature(AZURE, {}, expected_speakers=2)
