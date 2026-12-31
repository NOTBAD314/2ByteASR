"""Speech synthesis for dubbing: cloud TTS / voice-clone APIs and the user's own local HTTP servers.

2026-12-09 (user): 「只接入云端 TTS/音色克隆 API 与外部本地 HTTP 服务地址（如用户自建 CosyVoice /
GPT-SoVITS / Fish Speech），绝不在本地主包中内置任何 TTS 模型权重或重型依赖」. Nothing here
synthesizes speech itself: every engine is an HTTP request to an address the user gives, and the
answer (WAV, or raw 16-bit PCM for CosyVoice's FastAPI server) is written to a WAV file.

Engines (``ENGINES``):

* ``openai`` — OpenAI-compatible ``POST {base}/audio/speech`` (OpenAI itself, and the many
  services and local wrappers that copy it). Voice = the service's voice name.
* ``elevenlabs`` — ``POST {base}/v1/text-to-speech/{voice_id}``; ``clone_voice`` adds a voice
  from a sample with ``POST {base}/v1/voices/add`` (instant voice cloning).
* ``cosyvoice`` — CosyVoice's FastAPI server: ``/inference_sft`` (a built-in speaker) or, with a
  reference clip, ``/inference_zero_shot``; the reply is raw 16-bit mono PCM at ``sample_rate``.
* ``gpt_sovits`` — GPT-SoVITS ``api_v2.py``: ``POST /tts`` with a reference clip path and its
  text (the server reads the clip from its own disk, so it must be on the same computer).
* ``fish_speech`` — Fish Speech's API server: ``POST /v1/tts`` with an optional reference clip
  (base64) or a saved ``reference_id``.

Cloud engines need HTTPS; a local engine may use plain HTTP on this computer or a private
network address. Keys are kept with the app's other secrets (``llm_config``).
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import io
import ipaddress
import json
from pathlib import Path
from urllib.parse import quote, urlparse
import wave

ENGINES = {
    'openai': dict(label='OpenAI 兼容 TTS（云端或本机）', cloud=True, base='https://api.openai.com/v1',
                   model='gpt-4o-mini-tts', voice='alloy', key=True),
    'elevenlabs': dict(label='ElevenLabs（云端，可克隆音色）', cloud=True, base='https://api.elevenlabs.io',
                       model='eleven_multilingual_v2', voice='', key=True),
    'cosyvoice': dict(label='CosyVoice（自建服务）', cloud=False, base='http://127.0.0.1:50000', model='',
                      voice='中文女', key=False),
    'gpt_sovits': dict(label='GPT-SoVITS（自建服务）', cloud=False, base='http://127.0.0.1:9880', model='',
                       voice='', key=False),
    'fish_speech': dict(label='Fish Speech（自建服务）', cloud=False, base='http://127.0.0.1:8080', model='',
                        voice='', key=False),
}
LOCAL_OK_SCHEMES = {'http', 'https'}


class TtsError(RuntimeError):
    pass


@dataclass
class TtsSettings:
    engine: str = 'openai'
    base_url: str = ''
    model: str = ''
    api_key: str = ''
    sample_rate: int = 22050          # only for CosyVoice's raw PCM
    timeout_s: float = 120.

    def base(self):
        return (self.base_url or ENGINES[self.engine]['base']).rstrip('/')


@dataclass
class Voice:
    """What one speaker sounds like: a service voice, or a reference clip of their own voice."""
    name: str = ''                    # voice name / voice id / speaker id / reference_id
    reference_audio: str = ''         # a WAV of the speaker (zero-shot cloning on local engines)
    reference_text: str = ''          # what is said in the reference clip
    language: str = ''                # e.g. 'zh', 'en', 'ja' (GPT-SoVITS wants it)
    extra: dict = field(default_factory=dict)


def check_address(settings: TtsSettings):
    """Cloud engines: HTTPS only. Local engines: HTTP on loopback or a private network, else HTTPS."""
    if settings.engine not in ENGINES:
        raise TtsError('未知的配音服务')
    parsed = urlparse(settings.base())
    if parsed.scheme not in LOCAL_OK_SCHEMES or not parsed.hostname:
        raise TtsError('配音服务地址无效')
    if parsed.username or parsed.password or parsed.fragment:
        raise TtsError('配音服务地址不能包含账号、密码或片段')
    if parsed.scheme == 'http':
        host = parsed.hostname
        try:
            private = host == 'localhost' or ipaddress.ip_address(host).is_private
        except ValueError:
            private = host.endswith('.local') or host == 'localhost'
        if ENGINES[settings.engine]['cloud'] and not private:
            raise TtsError('云端配音服务只允许 HTTPS')
        if not private:
            raise TtsError('HTTP 只能用于本机或局域网里的自建服务')


def _post(url, settings, **kwargs):
    from .network_policy import request
    try:
        reply = request('POST', url, timeout=(10, settings.timeout_s), **kwargs)
    except Exception as error:  # noqa: BLE001 - shown to the user with the address
        raise TtsError(f'连不上配音服务（{urlparse(url).netloc}）：{type(error).__name__}') from error
    if reply.status_code >= 400:
        detail = reply.text[:200].strip() if hasattr(reply, 'text') else ''
        raise TtsError(f'配音服务返回 {reply.status_code}：{detail}')
    return reply


def _wav_bytes_from_pcm(pcm: bytes, sample_rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(int(sample_rate))
        output.writeframes(pcm[:len(pcm)//2*2])
    return buffer.getvalue()


def _looks_like_audio(data: bytes) -> bool:
    return data[:4] in (b'RIFF', b'fLaC', b'OggS') or data[:3] == b'ID3' or data[:2] in (b'\xff\xfb', b'\xff\xf3')


def synthesize(settings: TtsSettings, text: str, voice: Voice, target: Path) -> Path:
    """Speak ``text`` with ``voice`` and write the audio to ``target`` (WAV unless the service sent MP3)."""
    check_address(settings)
    text = ' '.join(str(text).split())
    if not text:
        raise TtsError('没有要配音的文字')
    engine, base = settings.engine, settings.base()
    meta = ENGINES[engine]
    headers = {}
    if meta['key']:
        if not settings.api_key:
            raise TtsError('这个配音服务需要 API Key')
    if engine == 'openai':
        if settings.api_key:
            headers['Authorization'] = f'Bearer {settings.api_key}'
        body = dict(model=settings.model or meta['model'], input=text, voice=voice.name or meta['voice'],
                    response_format='wav')
        if voice.extra.get('instructions'):
            body['instructions'] = voice.extra['instructions']
        data = _post(base + '/audio/speech', settings, headers=headers, json=body).content
    elif engine == 'elevenlabs':
        if not voice.name:
            raise TtsError('ElevenLabs 需要给每位说话人选一个音色 ID（或先克隆）')
        headers['xi-api-key'] = settings.api_key
        url = f'{base}/v1/text-to-speech/{quote(voice.name)}?output_format=pcm_24000'
        pcm = _post(url, settings, headers=headers,
                    json=dict(text=text, model_id=settings.model or meta['model'])).content
        data = _wav_bytes_from_pcm(pcm, 24000)
    elif engine == 'cosyvoice':
        if voice.reference_audio:
            with open(voice.reference_audio, 'rb') as clip:
                reply = _post(base + '/inference_zero_shot', settings,
                              data=dict(tts_text=text, prompt_text=voice.reference_text),
                              files=dict(prompt_wav=('reference.wav', clip.read(), 'audio/wav')))
        else:
            reply = _post(base + '/inference_sft', settings, data=dict(tts_text=text, spk_id=voice.name or meta['voice']))
        data = reply.content
        if not _looks_like_audio(data):
            data = _wav_bytes_from_pcm(data, settings.sample_rate)
    elif engine == 'gpt_sovits':
        if not voice.reference_audio:
            raise TtsError('GPT-SoVITS 需要每位说话人的参考音频')
        body = dict(text=text, text_lang=voice.language or 'zh', ref_audio_path=str(voice.reference_audio),
                    prompt_text=voice.reference_text, prompt_lang=voice.extra.get('prompt_lang') or voice.language or 'zh',
                    media_type='wav', streaming_mode=False)
        data = _post(base + '/tts', settings, json=body).content
    else:  # fish_speech
        body = dict(text=text, format='wav', normalize=True)
        if voice.reference_audio:
            with open(voice.reference_audio, 'rb') as clip:
                body['references'] = [dict(audio=base64.b64encode(clip.read()).decode('ascii'), text=voice.reference_text)]
        elif voice.name:
            body['reference_id'] = voice.name
        if settings.api_key:
            headers['Authorization'] = f'Bearer {settings.api_key}'
        data = _post(base + '/v1/tts', settings, headers=headers, json=body).content
    if not data or len(data) < 64:
        raise TtsError('配音服务没有返回声音')
    if not _looks_like_audio(data):
        raise TtsError('配音服务返回的不是音频：' + data[:80].decode('utf-8', 'replace'))
    target = Path(target)
    if data[:4] != b'RIFF':
        target = target.with_suffix('.mp3' if data[:3] == b'ID3' or data[:1] == b'\xff' else '.audio')
    from ..storage.atomic_files import write_bytes_atomic
    return write_bytes_atomic(target, data)     # a clip cut short was taken for a finished one ever after


def clone_voice(settings: TtsSettings, name: str, samples) -> str:
    """ElevenLabs instant voice cloning: upload sample WAVs, return the new voice id."""
    check_address(settings)
    if settings.engine != 'elevenlabs':
        raise TtsError('只有 ElevenLabs 需要先在云端克隆音色；自建服务直接用参考音频')
    if not settings.api_key:
        raise TtsError('这个配音服务需要 API Key')
    files = [('files', (Path(path).name, Path(path).read_bytes(), 'audio/wav')) for path in samples]
    reply = _post(settings.base() + '/v1/voices/add', settings, headers={'xi-api-key': settings.api_key},
                  data=dict(name=name, description='2ByteASR dubbing'), files=files)
    try:
        return str(reply.json()['voice_id'])
    except (ValueError, KeyError, TypeError) as error:
        raise TtsError('ElevenLabs 没有返回音色 ID') from error


def stored_key(engine: str, base_url: str) -> str:
    from .llm_config import read_api_key
    try:
        return read_api_key('tts-' + engine, base_url)[0] or ''
    except Exception:  # noqa: BLE001 - no secret store: ask again
        return ''


def store_key(engine: str, base_url: str, key: str):
    from .llm_config import save_api_key_for
    save_api_key_for('tts-' + engine, base_url, key)


def settings_from(values: dict) -> TtsSettings:
    values = dict(values or {})
    engine = values.get('engine') if values.get('engine') in ENGINES else 'openai'
    return TtsSettings(engine=engine, base_url=str(values.get('base_url') or ''), model=str(values.get('model') or ''),
                       sample_rate=int(values.get('sample_rate') or 22050))


def public_values(settings: TtsSettings) -> dict:
    """What is remembered in the settings file; never the key."""
    return dict(engine=settings.engine, base_url=settings.base_url, model=settings.model, sample_rate=settings.sample_rate)


def describe(settings: TtsSettings) -> str:
    return json.dumps(public_values(settings), ensure_ascii=False)
