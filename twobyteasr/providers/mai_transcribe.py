"""Microsoft MAI-Transcribe through its three request channels (2026-12-04).

MAI-Transcribe-2.5 (released 2026-12-03) is served by Azure Speech and resold
by OpenRouter and the Vercel AI Gateway. Each channel is its own ASR preset
with its own key; this module holds what is specific to MAI on each of them:

* ``openrouter_word`` (protocol ``openrouter_verbose_json``): OpenRouter's JSON
  transcription endpoint, Azure options forwarded under ``provider.options``.
* ``azure_speech_mai`` (protocol ``azure_speech_transcribe``): Azure Speech
  fast transcription, ``POST {resource}/speechtotext/transcriptions:transcribe``
  with a multipart ``audio`` + ``definition`` body.
* ``vercel_ai_gateway`` (protocol ``vercel_gateway_transcription``): the AI
  Gateway's dedicated transcription route (not OpenAI compatible), base64 JSON
  with ``providerOptions.azure``.

Sources (checked 2026-12-04): learn.microsoft.com/azure/ai-services/
speech-service/mai-transcribe, openrouter.ai/microsoft/mai-transcribe-2.5,
vercel.com/docs/ai-gateway/modalities/speech-to-text and the AI SDK gateway
transcription model source.
"""
from __future__ import annotations

import json
from urllib.parse import urlsplit, urlunsplit

OPENROUTER = 'openrouter_word'
AZURE_SPEECH = 'azure_speech_mai'
VERCEL = 'vercel_ai_gateway'
CHANNELS = (OPENROUTER, AZURE_SPEECH, VERCEL)

OPENROUTER_PROTOCOL = 'openrouter_verbose_json'
AZURE_PROTOCOL = 'azure_speech_transcribe'
VERCEL_PROTOCOL = 'vercel_gateway_transcription'
PROTOCOLS = (OPENROUTER_PROTOCOL, AZURE_PROTOCOL, VERCEL_PROTOCOL)

# Gateway ids ("microsoft/…") and the Azure Speech enhancedMode ids.
GATEWAY_25 = 'microsoft/mai-transcribe-2.5'
GATEWAY_2 = 'microsoft/mai-transcribe-2'
AZURE_25 = 'MAI-Transcribe-2.5'
AZURE_2 = 'MAI-Transcribe-2'
DEFAULT_MODEL = {OPENROUTER: GATEWAY_25, AZURE_SPEECH: AZURE_25, VERCEL: GATEWAY_25}
MODELS = frozenset({GATEWAY_25, GATEWAY_2, AZURE_25, AZURE_2})
FAST_MODELS = frozenset({GATEWAY_25, AZURE_25.lower()})
# 2026-12-12 (user): MAI has no 15-minute limit; send the recording whole where
# the channel can take it. Longer audio is cut into equal parts no longer than
# this plus the seam search.
# Azure REST 2025-10-15: under 2 hours and 250 MB (WAV, the fallback, included).
AZURE_SINGLE_SECONDS = 110 * 60
# OpenRouter rejects base64 JSON past 25 MB: about 39 minutes of 64 kbps MP3.
# Vercel publishes no limit and uses the same line.
GATEWAY_SINGLE_SECONDS = 35 * 60
SEAM_SEARCH_SECONDS = 60
# With speakers Azure takes shorter recordings, by an unpublished amount. A 400
# on a request longer than this cuts it instead of dropping its options.
SPLIT_ON_REFUSAL_SECONDS = 30 * 60
REQUEST_VERSION = 'whole-recording-mp3-v3'


def display_name(model_id):
    """The short name the home card shows for a MAI-Transcribe id ("MAI 2.5"), else "".

    2026-12-09 (user): the 主力转写 card's title is the model, the service
    (OpenRouter, Azure Speech, Vercel) goes under it.
    """
    import re
    match = re.search(r'mai-transcribe-(\d+(?:\.\d+)?)', str(model_id or ''), re.IGNORECASE)
    return f'MAI {match.group(1)}' if match else ''


def request_ranges(audio, endpoint):
    if not uses_fast_requests(endpoint):
        limit = 180 * 16000
        return [(start, min(start + limit, len(audio))) for start in range(0, len(audio), limit)]
    from .audio_request_ranges import plan_ranges

    limit = AZURE_SINGLE_SECONDS if endpoint.get('protocol') == AZURE_PROTOCOL else GATEWAY_SINGLE_SECONDS
    return plan_ranges(audio, single_seconds=limit, max_seconds=limit, search_seconds=SEAM_SEARCH_SECONDS)


def speaker_limit(expected):
    """Azure accepts a diarization hint from 2 to 35 when explicitly provided."""
    return min(35, max(2, int(expected))) if expected and int(expected) > 0 else None


def diarization_options(endpoint, *, with_speaker_limit=True):
    options = {'enabled': True}
    limit = speaker_limit(endpoint.get('expected_speakers')) if with_speaker_limit else None
    if limit is not None:
        options['maxSpeakers'] = limit
    return options


def uses_fast_requests(endpoint):
    return (endpoint.get('protocol') in PROTOCOLS
            and str(endpoint.get('model') or '').strip().lower() in FAST_MODELS)


AZURE_API_VERSION = '2025-10-15'
AZURE_PATH = '/speechtotext/transcriptions:transcribe'
AZURE_REGIONS = ('centralindia', 'centralus', 'eastus', 'northeurope', 'southeastasia',
                 'swedencentral', 'westeurope', 'westus', 'westus2')
VERCEL_URL = 'https://ai-gateway.vercel.sh/v4/ai/transcription-model'
VERCEL_HEADERS = {'ai-gateway-protocol-version': '0.0.1',
                  'ai-transcription-model-specification-version': '4'}


def resolve_channel(requested: str, saved_provider: str = '') -> str:
    """The MAI channel a card action means: the saved one if MAI is in use.

    The workshop's MAI card names OpenRouter as its preset; a user who saved
    Azure Speech or Vercel must not be switched back by pressing 使用 / 配置.
    """
    requested = str(requested or '')
    saved_provider = str(saved_provider or '')
    if requested in CHANNELS and saved_provider in CHANNELS:
        return saved_provider
    return requested


def is_mai_model(model) -> bool:
    text = str(model or '').strip()
    return text in MODELS or text.lower() in {m.lower() for m in MODELS}


def is_mai_endpoint(endpoint) -> bool:
    """Any MAI-Transcribe request, whichever of the three channels carries it."""
    endpoint = endpoint or {}
    protocol = str(endpoint.get('protocol') or '')
    if protocol in {AZURE_PROTOCOL, VERCEL_PROTOCOL}:
        return is_mai_model(endpoint.get('model'))
    return protocol == OPENROUTER_PROTOCOL and is_mai_model(endpoint.get('model'))


def azure_model_name(model) -> str:
    """``MAI-Transcribe-2.5`` for any spelling of the 2.5 / 2 ids."""
    text = str(model or '').strip().lower().removeprefix('microsoft/')
    return AZURE_2 if text == 'mai-transcribe-2' else AZURE_25


def azure_transcribe_url(value: str) -> str:
    """The full fast-transcription URL from what the Azure portal shows.

    Accepts the resource endpoint (``https://name.cognitiveservices.azure.com/``),
    a regional endpoint (``https://eastus.api.cognitive.microsoft.com``), a bare
    region name (``eastus``) or an already complete URL. The api-version is
    kept when given, otherwise the documented ``2025-10-15`` is added.
    """
    text = str(value or '').strip()
    if not text:
        return ''
    if '://' not in text:
        region = text.strip('/').lower()
        if region.replace('-', '').isalnum() and '.' not in region:
            text = f'https://{region}.api.cognitive.microsoft.com'
        else:
            text = 'https://' + text
    parts = urlsplit(text)
    path = parts.path.rstrip('/')
    if not path.endswith(AZURE_PATH):
        path = path + AZURE_PATH
    query = parts.query if 'api-version=' in parts.query else f'api-version={AZURE_API_VERSION}'
    return urlunsplit((parts.scheme or 'https', parts.netloc, path, query, ''))


def _azure_options(endpoint, *, phrases=(), with_phrases=True, with_extras=True, with_speaker_limit=True) -> dict:
    options = {}
    if with_extras:
        options['diarization'] = diarization_options(endpoint, with_speaker_limit=with_speaker_limit)
    if with_phrases and phrases:
        options['phraseList'] = {'phrases': list(phrases)}
    return options


def azure_definition(endpoint, *, phrases=(), language=None, with_phrases=True,
                     with_extras=True, with_locale=True, with_speaker_limit=True) -> dict:
    """The ``definition`` part of an Azure Speech fast-transcription request."""
    model_options = {'timestamps': 'word'}
    if with_extras:
        model_options['transcribeStyle'] = str(endpoint.get('style') or 'clean')
    definition = {'enhancedMode': {'enabled': True, 'model': azure_model_name(endpoint.get('model')),
                                   'modelOptions': model_options}}
    definition.update(_azure_options(endpoint, phrases=phrases, with_phrases=with_phrases,
                                     with_extras=with_extras, with_speaker_limit=with_speaker_limit))
    if language and with_locale:
        # Microsoft: a very strong hint, one language only; set only when sure.
        definition['locales'] = [str(language)]
    return definition


def vercel_body(endpoint, audio_b64: str, *, phrases=(), language=None, with_phrases=True,
                with_extras=True, with_locale=True, with_speaker_limit=True) -> dict:
    """JSON body for the AI Gateway transcription route (AI SDK wire format)."""
    azure = {'timestamps': 'word'}
    if with_extras:
        azure['transcribeStyle'] = str(endpoint.get('style') or 'clean')
    azure.update(_azure_options(endpoint, phrases=phrases, with_phrases=with_phrases,
                                with_extras=with_extras, with_speaker_limit=with_speaker_limit))
    if language and with_locale:
        azure['locales'] = [str(language)]
    return {'audio': audio_b64, 'mediaType': 'audio/wav', 'providerOptions': {'azure': azure}}


def vercel_headers(endpoint) -> dict:
    return {'Authorization': f"Bearer {endpoint['api_key']}", 'Content-Type': 'application/json',
            'ai-model-id': str(endpoint.get('model') or GATEWAY_25), **VERCEL_HEADERS}


def _seconds(value, scale=1.0):
    from ..recognition.provider_values import seconds
    value = seconds(value)
    return None if value is None else value * scale


def _azure_phrase_rows(phrases) -> tuple[list, list]:
    from ..recognition.provider_values import rows_of, spoken
    segments, words = [], []
    for phrase in rows_of(phrases):
        if not isinstance(phrase, dict):
            continue
        start = _seconds(phrase.get('offsetMilliseconds'), 0.001)
        length = _seconds(phrase.get('durationMilliseconds'), 0.001)
        # A phrase without a time keeps its text; the shared reader places it
        # between its neighbours (recognition.provider_values).
        speaker = phrase.get('speaker')
        segments.append({'start': start, 'end': None if start is None or length is None else start + length,
                         'text': spoken(phrase.get('text')),
                         **({'speaker': speaker} if speaker is not None else {})})
        for word in rows_of(phrase.get('words')):
            if not isinstance(word, dict):
                continue
            w_start = _seconds(word.get('offsetMilliseconds'), 0.001)
            w_length = _seconds(word.get('durationMilliseconds'), 0.001)
            if w_start is None or w_length is None:
                continue
            words.append({'word': spoken(word.get('text')), 'start': w_start, 'end': w_start + w_length,
                          **({'speaker': speaker} if speaker is not None else {})})
    return segments, words


def azure_to_verbose(payload) -> dict:
    """Azure fast-transcription JSON as the verbose_json shape the app reads."""
    payload = payload if isinstance(payload, dict) else {}
    from ..recognition.provider_values import list_or_as_sent, rows_of, spoken
    segments, words = _azure_phrase_rows(payload.get('phrases'))
    combined = rows_of(payload.get('combinedPhrases'))
    text = ' '.join(spoken(item.get('text')) for item in combined if isinstance(item, dict)).strip()
    if not text:
        text = ''.join(segment['text'] for segment in segments)
    return {'text': text, 'segments': list_or_as_sent(payload.get('phrases'), segments), 'words': words}


def vercel_to_verbose(payload) -> dict:
    """AI Gateway transcription JSON as verbose_json.

    Speaker labels exist only in ``providerMetadata.azure.phrases`` (Azure
    shape); the normalized ``segments``/``words`` carry seconds and no speaker.
    """
    from ..recognition.provider_values import list_or_as_sent, rows_of, spoken
    payload = payload if isinstance(payload, dict) else {}
    meta = payload.get('providerMetadata')
    meta = meta.get('azure') if isinstance(meta, dict) else None
    if isinstance(meta, dict) and meta.get('phrases'):
        result = azure_to_verbose(meta)
        result['text'] = spoken(payload.get('text')) or result['text']
        return result

    def rows(items, key):
        out = []
        for item in rows_of(items):
            if not isinstance(item, dict):
                continue
            start, end = _seconds(item.get('startSecond')), _seconds(item.get('endSecond'))
            if key == 'word' and (start is None or end is None):
                continue
            out.append({key: spoken(item.get('text')), 'start': start, 'end': end})
        return list_or_as_sent(items, out)

    return {'text': spoken(payload.get('text')), 'segments': rows(payload.get('segments'), 'text'),
            'words': rows(payload.get('words'), 'word')}


def error_message(payload, fallback: str = '') -> tuple[str, str]:
    """(code, message) from Azure / Vercel / OpenRouter error bodies."""
    payload = payload if isinstance(payload, dict) else {}
    error = payload.get('error')
    if isinstance(error, dict):
        return str(error.get('code') or error.get('type') or ''), str(error.get('message') or fallback)
    if isinstance(error, str):
        return '', error
    return str(payload.get('code') or ''), str(payload.get('message') or fallback)


def definition_json(definition: dict) -> str:
    return json.dumps(definition, ensure_ascii=False)


__all__ = [name for name in globals() if not name.startswith('_')]
