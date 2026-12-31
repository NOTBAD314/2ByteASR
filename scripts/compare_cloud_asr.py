"""Opt-in REAL comparison of the online recognizers on short samples, with your own saved keys (costs money).

Never part of the tests. Your settings and key store are only read; everything it writes goes to ``--out``. Nothing it
writes or prints holds a key. Every answer is kept, so a second run pays only for what is missing.

The limit is kept before sending: each request first reserves the most it can cost, and a request that would pass
``--limit`` (never more than 10 CNY) is not sent. A request whose fate is unknown stays reserved and is not sent again.

    python -X utf8 scripts/compare_cloud_asr.py --samples DIR --out DIR --plan        # price only, nothing is sent
    python -X utf8 scripts/compare_cloud_asr.py --samples DIR --out DIR --i-accept-charges

``DIR/samples.json``: [{"id", "wav", "seconds", "terms": [...], "tags": [...]}], 16 kHz mono WAV next to it. A sample
tagged "long" (over 5 minutes, sent in parts) is only for the runs that name it.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
import wave
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
MOST = 10.0
USD = 7.3
# The most an hour can cost, CNY: list prices of 2026-12-31 with room for rounding, not what is reported.
RESERVE = {'qwen4': .9, 'qwen31': .9, 'moss': 2.2, 'mai': .36 * USD * 1.1, 'seed': .12 * USD * 1.2}
# service: (protocol, model, address), as in app.ui.ASR_API_PRESETS, which would need the whole window toolkit
PRESETS = {
    'qwen_audio_4': ('dashscope_asr_flash', 'qwen-audio-4-asr', ''),
    'qwen_cloud_filetrans': ('dashscope_filetrans', 'qwen-audio-3.1-asr-flash-filetrans', ''),
    'qwen31_filetrans': ('dashscope_filetrans', 'qwen-audio-3.1-asr-flash-filetrans', ''),
    'mosi_moss_pro': ('mosi_transcriptions', 'moss-transcribe-diarize-pro', 'https://api.mosi.cn/v1'),
    'openrouter_word': ('openrouter_verbose_json', 'microsoft/mai-transcribe-2.5', 'https://openrouter.ai/api/v1/audio/transcriptions'),
    'azure_speech_mai': ('azure_speech_transcribe', 'MAI-Transcribe-2.5', ''),
    'vercel_ai_gateway': ('vercel_gateway_transcription', 'microsoft/mai-transcribe-2.5',
                          'https://ai-gateway.vercel.sh/v4/ai/transcription-model'),
    'seed_standard': ('seed_standard', 'volc.seedasr.auc', 'https://voice.ap-southeast-1.bytepluses.com/api/v3/auc/bigmodel/submit'),
}
REFUSED = {'key', 'token_plan_key', 'balance', 'billing_info', 'free_tier_only', 'permission', 'model', 'not_activated'}
# Settings of the user's own upload space; everything else runs on the app's defaults, so two people compare the same thing.
OWN = ('oss_region', 'oss_endpoint', 'oss_bucket', 'oss_prefix', 'oss_auto_delete', 'filetrans_upload', 'seed_standard_app_id')
# service, name of the run, changed settings, and the samples it hears ('' = all)
RUNS = [('qwen4', 'qwen4', {}, ''),
        ('qwen31', 'qwen31', {}, ''),
        ('moss', 'moss', {}, ''),
        ('mai', 'mai', {}, ''),
        ('seed', 'seed', {}, ''),
        ('qwen4', 'qwen4-speakers', dict(qwen_audio_4_diarize=True), 'voices'),
        ('qwen31', 'qwen31-speakers', dict(qwen_audio_diarize=True), 'voices'),
        ('qwen4', 'qwen4-far', dict(qwen_audio_4_scene='far_field'), 'scene'),
        ('qwen4', 'qwen4-terms', dict(terms=True), 'terms'),
        ('qwen31', 'qwen31-terms', dict(terms=True), 'terms'),
        ('qwen4', 'qwen4-zh', dict(language='zh'), 'language'),
        ('qwen4', 'qwen4-again', dict(), 'again'),
        ('qwen4', 'qwen4-far-speakers', dict(qwen_audio_4_scene='far_field', qwen_audio_4_diarize=True), 'voices'),
        ('qwen4', 'qwen4-long', dict(), 'long'),
        ('qwen4', 'qwen4-long-speakers', dict(qwen_audio_4_diarize=True), 'long')]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix('.tmp')
    draft.write_text(json.dumps(value, ensure_ascii=False, indent=1), 'utf8')
    os.replace(draft, path)


def saved_places(secrets):
    """{provider: [host]} of the saved keys, from their names alone."""
    places = {}
    for name in secrets:
        part = name.split('__')
        if len(part) == 3 and part[0] == 'API' and secrets[name]:
            places.setdefault(part[1], []).append(part[2])
    return places


def endpoints(places, models, read_key):
    """{service: endpoint} for every service with a saved key."""
    from twobyteasr.providers import qwen4_asr
    from twobyteasr.providers.api_endpoints import parse_dashscope_address
    found = {}

    def take(service, provider, url):
        protocol, model, _address = PRESETS[provider]
        key = read_key(provider, url)
        if key and service not in found:
            found[service] = dict(provider=provider, protocol=protocol, model=model, url=url,
                                  api_key=key, speaker_source='native')

    def address(provider, host):
        if models.get('qwen_asr_api_provider') == provider and urlsplit(str(models.get('qwen_asr_api_url'))).hostname == host:
            return str(models['qwen_asr_api_url'])
        return ''
    for provider in ('qwen_audio_4', 'qwen_cloud_filetrans', 'qwen31_filetrans', 'qwen_audio_flash', 'fun_flash'):
        for host in places.get(provider, ()):
            try:
                take('qwen4', 'qwen_audio_4', qwen4_asr.starting_url('https://' + host))
                if provider in ('qwen_cloud_filetrans', 'qwen31_filetrans'):
                    take('qwen31', provider, parse_dashscope_address('https://' + host).filetrans_url)
            except ValueError:
                continue
    for host in places.get('mosi_moss_pro', ()):
        take('moss', 'mosi_moss_pro', address('mosi_moss_pro', host) or PRESETS['mosi_moss_pro'][2])
    for provider in ('openrouter_word', 'azure_speech_mai', 'vercel_ai_gateway'):
        for host in places.get(provider, ()):
            url = address(provider, host) or PRESETS[provider][2]
            if provider == 'azure_speech_mai' and urlsplit(url).hostname != host:
                from twobyteasr.providers.mai_transcribe import azure_transcribe_url
                url = azure_transcribe_url('https://' + host)
            take('mai', provider, url)
    for host in places.get('seed_standard', ()):
        take('seed', 'seed_standard', PRESETS['seed_standard'][2])
    return found


class Purse:
    def __init__(self, path, limit):
        self.path, self.limit = path, min(MOST, limit)
        self.rows = json.loads(path.read_text('utf8')) if path.is_file() else {}

    @property
    def spent(self):
        return sum(max(row['reserved'] if row['state'] != 'answered' else 0, row.get('cost') or 0) + row.get('earlier', 0)
                   for row in self.rows.values())

    def reserve(self, name, amount):
        if self.spent + amount > self.limit:
            return False
        earlier = self.rows.get(name, {}).get('reserved', 0)      # a failed try keeps what it may have cost
        self.rows[name] = dict(state='sent', reserved=amount, earlier=earlier + self.rows.get(name, {}).get('earlier', 0))
        write(self.path, self.rows)
        return True

    def forget(self, name):
        del self.rows[name]
        write(self.path, self.rows)

    def settle(self, name, state, cost):
        self.rows[name].update(state=state, cost=cost)
        write(self.path, self.rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--samples', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--limit', type=float, default=6.0, help='CNY for everything ever run into this --out (at most 10)')
    parser.add_argument('--only', default='', help='comma separated names of runs')
    parser.add_argument('--retry', action='store_true', help='ask again where an earlier run failed')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--i-accept-charges', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    real = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / '2ByteASR'
    settings_file, key_file = real / '2byteasr_settings.json', real / 'secrets.dat'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'tmp' / 'profile')
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    import copy
    from twobyteasr.providers import llm_config
    from twobyteasr.storage.settings import DEFAULT_SETTINGS
    models = json.loads(settings_file.read_text('utf8')).get('models', {}) if settings_file.is_file() else {}
    secrets = dict(llm_config._read_secrets(read_only_path=key_file)) if key_file.is_file() else {}
    # Only this process may see the keys, and only in memory.
    llm_config.read_secret_value = lambda name, *_a, **_k: (str(secrets.get(name) or ''), 'saved')
    found = endpoints(saved_places(secrets), models, lambda provider, url: llm_config.read_asr_api_key(provider, url)[0])
    samples = json.loads((args.samples / 'samples.json').read_text('utf8'))
    wanted = {name for name in args.only.split(',') if name}
    purse = Purse(out / 'purse.json', args.limit)
    print('有 Key 的服务：' + ('、'.join(f"{name}（{value['provider']} · {urlsplit(value['url']).hostname}）"
                                    for name, value in found.items()) or '没有'))
    missing = [name for name in RESERVE if name not in found]
    if missing:
        print('没有 Key，会跳过：' + '、'.join(missing))
    jobs = [(service, name, change, sample) for service, name, change, tag in RUNS if service in found
            and (not wanted or name in wanted) for sample in samples
            if (tag in sample.get('tags', ()) if tag else 'long' not in sample.get('tags', ()))]
    done = {name for name, row in purse.rows.items() if row['state'] == 'answered' or not args.retry}
    todo = [job for job in jobs if f'{job[1]}/{job[3]["id"]}' not in done]
    most = sum(RESERVE[service] * sample['seconds'] / 3600 for service, _n, _c, sample in todo)
    print(f'共 {len(jobs)} 次识别，还没做的 {len(todo)} 次，最多再花 ¥{most:.2f}；已用 ¥{purse.spent:.2f}，上限 ¥{purse.limit:.2f}')
    if args.plan or not todo:
        return 0
    if not args.i_accept_charges:
        print('没有加 --i-accept-charges，不会发送。')
        return 2
    # An isolated profile keeps the upload helper off the network unless the run is marked as one the user agreed to
    # (cloud_http_post.serve). Without this MAI never left the computer and looked like a broken line.
    os.environ['TWOBYTEASR_PORTABLE_RC1'] = '1'

    import numpy as np
    from twobyteasr.providers import asr_api_process
    from twobyteasr.providers.cloud_api_test import failure_detail
    from twobyteasr.recognition import cache as events
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.glossary import terminology
    heard = []
    record = events.record_run_event
    events.record_run_event = lambda kind, **row: (heard.append((kind, row)), record(kind, **row))[1]
    refused, failures = set(), {}
    for service, name, change, sample in todo:
        label = f"{name}/{sample['id']}"
        if service in refused:
            continue
        if not purse.reserve(label, RESERVE[service] * sample['seconds'] / 3600):
            print(f'{label}：会超过上限，没有发送')
            continue
        settings = copy.deepcopy(DEFAULT_SETTINGS)
        settings['models'].update((key, models[key]) for key in OWN if key in models)
        change = dict(change)
        with_terms, language = change.pop('terms', False), change.pop('language', 'auto')
        settings['models'].update(change)
        endpoint = dict(found[service])
        settings['models'].update(qwen_asr_api_provider=endpoint['provider'], qwen_asr_api_protocol=endpoint['protocol'],
                                  qwen_asr_api_model=endpoint['model'], qwen_asr_api_url=endpoint['url'],
                                  primary_asr_backend='api')
        from twobyteasr.providers.recording_catalog import options
        endpoint.update(options(endpoint['provider'], settings['models']))
        terms = tuple(sample.get('terms') or ()) if with_terms else ()
        terminology.recognition_hotwords = lambda _snapshot: terms
        context = RuntimeContext(job_id='compare', asr_endpoint_snapshot=endpoint, requested_language=language,
                                 asr_settings_snapshot=settings, speaker_source='native')
        with wave.open(str(args.samples / sample['wav'])) as file:
            rate = file.getframerate()
            assert rate == 16000 and file.getnchannels() == 1 and file.getsampwidth() == 2
            audio = np.frombuffer(file.readframes(file.getnframes()), '<i2').astype('float32') / 32768
        del heard[:]
        started, rows, error, turned_away = time.perf_counter(), None, '', False
        try:
            with activate_runtime_context(context):
                rows = asr_api_process.transcribe(str(args.samples / sample['wav']),
                                                  [dict(start=0., end=len(audio) / rate, audio=(audio, rate))],
                                                  cache_root=str(out / 'cache' / name / sample['id']))
        except Exception as exc:
            error = failure_detail(exc)
            problem = getattr(exc, 'problem', None)
            category = problem.get('category') if isinstance(problem, dict) else getattr(problem, 'category', '')
            turned_away = category in REFUSED or bool(re.search(r'HTTP 40[123]', error))
        took = time.perf_counter() - started
        calls = [row for kind, row in heard if kind == 'api_usage']
        known = [row['estimated_cost'] for row in calls if (row.get('estimated_cost') or {}).get('known')]
        cost = sum(float(row['high']) * (USD if row['currency'] == 'USD' else 1) for row in known) if known else None
        error = error.replace(endpoint['api_key'], '***')
        write(out / 'answers' / name / f"{sample['id']}.json",
              dict(run=name, sample=sample['id'], provider=endpoint['provider'], model=endpoint['model'],
                   host=urlsplit(endpoint['url']).hostname, seconds=len(audio) / rate, took=round(took, 2), cost_cny=cost,
                   usage=calls, error=error, rows=rows, events=sorted({kind for kind, _row in heard}),
                   repairs=[row for kind, row in heard if kind in {'cloud_asr_blocked', 'qwen_prompt_echo'}]))
        if turned_away:
            # Not taken, not billed: the rest of this service would hear the same, and a later run may ask again.
            refused.add(service)
            purse.forget(label)
            print(f'{label}：服务商拒绝，这家这次先跳过：{error.splitlines()[0][:200]}', flush=True)
            continue
        purse.settle(label, 'failed' if error else 'answered', cost if cost is not None else purse.rows[label]['reserved'])
        print(f'{label}：' + (f'失败：{error.splitlines()[0][:160]}' if error else f'{len(rows)} 段，{took:.1f} 秒')
              + f'；累计约 ¥{purse.spent:.2f}', flush=True)
        failures[service] = failures.get(service, 0) + 1 if error else 0
        if failures[service] == 2:
            refused.add(service)
            print(f'{service}：连续失败两次，这次先跳过这一家', flush=True)
    print(f'完成。累计约 ¥{purse.spent:.2f}，结果在 {out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
