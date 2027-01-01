"""Light AI dubbing: TTS services over HTTP only, voices per speaker, fitted clips, the bed, tracks (2026-12-09)."""
from __future__ import annotations

import ast
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
from pathlib import Path
import struct
import subprocess
import threading
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from twobyteasr.media import dubbing
from twobyteasr.providers import tts_providers as tts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def tone(path, seconds, rate=24000, frequency=440., amplitude=.5):
    count = int(seconds * rate)
    samples = (np.sin(2 * math.pi * frequency * np.arange(count) / rate) * amplitude * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(samples.tobytes())
    return Path(path)


def wav_bytes(seconds=.2, rate=16000):
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(b'\x10\x00' * int(seconds * rate))
    return buffer.getvalue()


def read_wav(path):
    with wave.open(str(path), 'rb') as reader:
        rate, channels = reader.getframerate(), reader.getnchannels()
        data = np.frombuffer(reader.readframes(reader.getnframes()), dtype='<i2').astype(np.float32) / 32767
    return rate, data.reshape(-1, channels).mean(axis=1)


# ---- the services --------------------------------------------------------------------------------
class Server:
    def __init__(self):
        self.requests = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                owner.requests.append(SimpleNamespace(path=self.path, headers=dict(self.headers), body=body))
                if self.path.startswith('/v1/voices/add'):
                    reply, kind = json.dumps({'voice_id': 'cloned-77'}).encode(), 'application/json'
                elif self.path.startswith('/v1/text-to-speech/') or self.path.startswith('/inference_sft'):
                    reply, kind = b'\x20\x00' * 4000, 'application/octet-stream'           # raw 16-bit PCM
                elif self.path == '/fail':
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b'model exploded')
                    return
                else:
                    reply, kind = wav_bytes(), 'audio/wav'
                self.send_response(200)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.httpd.server_address[1]}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    value = Server()
    yield value
    value.close()


def test_each_engine_sends_its_own_request_and_gets_a_wav(server, tmp_path):
    reference = tone(tmp_path / 'ref.wav', .5)
    out = lambda name: tmp_path / f'{name}.wav'  # noqa: E731

    path = tts.synthesize(tts.TtsSettings('openai', server.base + '/v1', api_key='sk-test'), ' 你好 \n 世界 ',
                          tts.Voice('nova', extra={'instructions': 'calm'}), out('openai'))
    request = server.requests[-1]
    assert request.path == '/v1/audio/speech' and request.headers['Authorization'] == 'Bearer sk-test'
    assert json.loads(request.body) == dict(model='gpt-4o-mini-tts', input='你好 世界', voice='nova',
                                            response_format='wav', instructions='calm')
    assert path.read_bytes()[:4] == b'RIFF'

    path = tts.synthesize(tts.TtsSettings('elevenlabs', server.base, api_key='xi'), 'hello', tts.Voice('v 1'), out('eleven'))
    request = server.requests[-1]
    assert request.path == '/v1/text-to-speech/v%201?output_format=pcm_24000' and request.headers['xi-api-key'] == 'xi'
    with wave.open(str(path)) as reader:
        assert reader.getframerate() == 24000 and reader.getnframes() == 4000

    path = tts.synthesize(tts.TtsSettings('cosyvoice', server.base, sample_rate=22050), '你好', tts.Voice('中文男'), out('sft'))
    from urllib.parse import quote
    assert server.requests[-1].path == '/inference_sft' and quote('中文男').encode() in server.requests[-1].body
    with wave.open(str(path)) as reader:
        assert reader.getframerate() == 22050
    tts.synthesize(tts.TtsSettings('cosyvoice', server.base), '你好', tts.Voice(reference_audio=str(reference),
                   reference_text='原来的话'), out('zero'))
    request = server.requests[-1]
    assert request.path == '/inference_zero_shot' and b'prompt_wav' in request.body and '原来的话'.encode() in request.body

    tts.synthesize(tts.TtsSettings('gpt_sovits', server.base), 'hi', tts.Voice(reference_audio=str(reference),
                   reference_text='原话', language='ja'), out('sovits'))
    body = json.loads(server.requests[-1].body)
    assert server.requests[-1].path == '/tts' and body['ref_audio_path'] == str(reference)
    assert body['text_lang'] == body['prompt_lang'] == 'ja' and body['prompt_text'] == '原话'

    tts.synthesize(tts.TtsSettings('fish_speech', server.base), 'hi', tts.Voice(reference_audio=str(reference),
                   reference_text='t'), out('fish'))
    body = json.loads(server.requests[-1].body)
    assert server.requests[-1].path == '/v1/tts' and base64.b64decode(body['references'][0]['audio']) == reference.read_bytes()
    tts.synthesize(tts.TtsSettings('fish_speech', server.base), 'hi', tts.Voice('saved-voice'), out('fish2'))
    assert json.loads(server.requests[-1].body)['reference_id'] == 'saved-voice'

    assert tts.clone_voice(tts.TtsSettings('elevenlabs', server.base, api_key='xi'), 'Alice', [reference]) == 'cloned-77'
    assert server.requests[-1].path == '/v1/voices/add' and b'ref.wav' in server.requests[-1].body


def test_service_errors_and_address_rules(server, tmp_path):
    with pytest.raises(tts.TtsError, match='500：model exploded'):
        tts._post(server.base + '/fail', tts.TtsSettings('openai'))
    with pytest.raises(tts.TtsError, match='API Key'):
        tts.synthesize(tts.TtsSettings('elevenlabs', server.base), 'x', tts.Voice('a'), tmp_path / 'x.wav')
    with pytest.raises(tts.TtsError, match='参考音频'):
        tts.synthesize(tts.TtsSettings('gpt_sovits', server.base), 'x', tts.Voice(), tmp_path / 'x.wav')
    with pytest.raises(tts.TtsError, match='连不上'):
        tts.synthesize(tts.TtsSettings('cosyvoice', 'http://127.0.0.1:9'), 'x', tts.Voice('a'), tmp_path / 'x.wav')
    tts.check_address(tts.TtsSettings('openai', 'https://api.example.com/v1'))
    tts.check_address(tts.TtsSettings('cosyvoice', 'http://192.168.1.20:50000'))
    tts.check_address(tts.TtsSettings('fish_speech', 'http://localhost:8080'))
    for settings in (tts.TtsSettings('openai', 'http://api.example.com/v1'),
                     tts.TtsSettings('cosyvoice', 'http://8.8.8.8:50000'),
                     tts.TtsSettings('openai', 'https://user:pw@api.example.com'),
                     tts.TtsSettings('openai', 'ftp://api.example.com')):
        with pytest.raises(tts.TtsError):
            tts.check_address(settings)
    assert 'api_key' not in tts.public_values(tts.TtsSettings('openai', api_key='secret'))


def test_no_speech_model_or_heavy_dependency_is_imported():
    allowed = {'__future__', 'base64', 'dataclasses', 'io', 'ipaddress', 'json', 'pathlib', 'urllib.parse', 'wave',
               'hashlib', 'subprocess', 'numpy', 'uuid'}
    for module in ('twobyteasr/providers/tts_providers.py', 'twobyteasr/media/dubbing.py'):
        tree = ast.parse((ROOT / module).read_text(encoding='utf-8'))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names.add(node.module)
        assert names <= allowed, (module, names - allowed)


# ---- lines and fitting ---------------------------------------------------------------------------
def make_project(media='v.mp4', duration=20_000):
    cues = [StudioCue('a1', 1000, 3000, '你好', speaker_id='S1'), StudioCue('b1', 3200, 5000, '早上好', speaker_id='S2'),
            StudioCue('a2', 6000, 9000, '再见', speaker_id='S1'), StudioCue('h1', 9500, 9900, '隐藏的', speaker_id='S3'),
            StudioCue('t1', 1000, 2000, '花字', speaker_id='subtitle-onscreen-1')]
    speakers = [StudioSpeaker('S1', 'Alice'), StudioSpeaker('S2', 'Bob'), StudioSpeaker('S3', 'Carol', hidden=True),
                StudioSpeaker('subtitle-onscreen-1', '画面文字（花字）')]
    project = SubtitleProject(StudioMedia(str(media), width=320, height=180, duration_ms=duration), cues=cues, speakers=speakers)
    project.generation_metadata['translations'] = {'a1': 'Hello', 'a2': 'Goodbye'}
    project.generation_metadata['subtitle_imports'] = {'tracks': {'subtitle-onscreen-1': {'role': 'onscreen_text'}}}
    project.validate()
    return project


def test_lines_use_translations_and_skip_picture_text_and_hidden_speakers():
    project = make_project()
    lines = dubbing.collect_lines(project)
    assert [(line.cue_id, line.text, line.translated) for line in lines] == [
        ('a1', 'Hello', True), ('b1', '早上好', False), ('a2', 'Goodbye', True)]
    assert [line.text for line in dubbing.collect_lines(project, use_translation=False)] == ['你好', '早上好', '再见']
    project.generation_metadata['translation_records'] = {'records': {'b1': {'text': 'Good morning'}}}
    assert dubbing.collect_lines(project)[1].text == 'Good morning'
    assert [(row[0], row[1], row[2]) for row in dubbing.speakers(project, lines)] == [('S1', 'Alice', 2), ('S2', 'Bob', 1)]
    assert dubbing.pick_reference(lines, 'S1').cue_id == 'a2'                 # 3 s: inside 3–10 s


def test_fit_speeds_up_gently_never_overlaps_and_trims_with_a_report():
    line = dubbing.DubLine('x', 'S', 1000, 3000, 't')
    assert dubbing.fit(1500, line, 5000) == dubbing.FitPlan(1., 1500, False)
    assert dubbing.fit(2300, line, 5000) == dubbing.FitPlan(1.15, 2000, False)            # fits at 1.15×
    plan = dubbing.fit(3000, line, 5000)                                                   # 1.25× → 2400 ms, room 3920
    assert plan.rate == 1.25 and plan.keep_ms == 2400 and not plan.trimmed
    plan = dubbing.fit(6000, line, 4000)                                                   # 4800 ms > room 2920
    assert plan.rate == 1.25 and plan.keep_ms == 4000 - dubbing.GAP_MS - 1000 and plan.trimmed
    assert dubbing.fit(6000, line, None, end_ms=20_000).keep_ms == 4800
    clips = [(dubbing.DubLine('a', 'S1', 0, 1000, 'x'), Path('a'), 1100), (dubbing.DubLine('b', 'S2', 1200, 2000, 'y'), Path('b'), 3000),
             (dubbing.DubLine('c', 'S1', 2500, 4000, 'z'), Path('c'), 900)]
    placed, summary = dubbing.place(clips, max_rate=1.2)
    for first, second in zip(placed, placed[1:]):
        assert first.line.start_ms + first.plan.keep_ms <= second.line.start_ms - dubbing.GAP_MS + 1
    assert (summary.lines, summary.sped_up, summary.trimmed, summary.fastest) == (3, 2, 1, 1.2)
    assert dubbing.summary_text(summary) == '3 句，2 句温和加速（最快 1.20×），1 句加速后仍超出、在下一句前截短'


def test_stem_places_sped_up_clips_on_their_lines_and_the_mix_keeps_the_bed(tmp_path):
    first, second = tone(tmp_path / 'one.wav', 1.0), tone(tmp_path / 'two.wav', 1.5, frequency=660)
    clips = [(dubbing.DubLine('a', 'S1', 500, 1500, 'x'), first, 1000), (dubbing.DubLine('b', 'S2', 2000, 3000, 'y'), second, 1500)]
    placed, summary = dubbing.place(clips, max_rate=1.25, total_ms=4000)
    assert placed[1].plan.rate == 1.25 and placed[1].plan.keep_ms == 1200
    stem = dubbing.render_stem(placed, 4000, tmp_path / 'dub.wav')
    rate, data = read_wav(stem)
    level = lambda start, end: float(np.abs(data[int(start * rate / 1000):int(end * rate / 1000)]).mean())  # noqa: E731
    assert rate == dubbing.STEM_RATE and len(data) == 4000 * 24 + 1
    assert level(0, 480) < 1e-3 and level(550, 1450) > .2 and level(1550, 1950) < 1e-3
    assert level(2050, 3150) > .2 and level(3260, 4000) < 1e-3                         # 1.5 s at 1.25× = 1.2 s

    bed = tone(tmp_path / 'bed.wav', 4.0, rate=48000, frequency=220, amplitude=.2)
    mixed = dubbing.mix(stem, tmp_path / 'mix.wav', bed=bed, bed_mode='accompaniment')
    rate, data = read_wav(mixed)
    assert rate == 48000 and abs(len(data) / rate - 4.0) < .05
    assert .08 < level(100, 400) < .2 and level(600, 1400) > .3                       # bed alone, then bed + dub
    ducked = dubbing.duck_bed(bed, [(500, 1500)], tmp_path / 'ducked.wav')
    rate, data = read_wav(ducked)
    assert level(700, 1300) < level(100, 400) * .3                                    # -15 dB under the line
    m4a = dubbing.mix(stem, tmp_path / 'mix.m4a')
    assert m4a.stat().st_size > 1000


def media_with_tone(path, seconds=10):
    from twobyteasr.media.vocal_studio_bridge import media_tool
    subprocess.run([media_tool('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', f'color=c=gray:s=320x180:d={seconds}',
                    '-f', 'lavfi', '-i', f'sine=frequency=330:duration={seconds}', '-shortest', '-c:v', 'libx264',
                    '-c:a', 'aac', '-y', str(path)], check=True, timeout=120)
    return path


def test_whole_run_clones_from_the_original_and_adds_tracks_in_one_undo_step(tmp_path):
    from PySide6.QtGui import QUndoStack
    project = make_project(media_with_tone(tmp_path / 'v.mp4'), 10_000)
    asked, clones = [], []

    def synth(settings, text, voice, target):
        asked.append((text, voice.name, voice.reference_audio, voice.reference_text))
        return tone(target, .4 + .25 * len(text) / 3)

    voices = {'S1': tts.Voice(''), 'S2': tts.Voice('bob-voice')}
    settings = tts.TtsSettings('elevenlabs', 'https://api.elevenlabs.io', api_key='k')
    messages = []
    result = dubbing.run(project, voices, settings, tmp_path / 'work', bed_mode='duck', clone={'S1'}, synth=synth,
                         progress=messages.append, cloner=lambda s, name, samples: clones.append((name, samples)) or 'new-id')
    reference = tmp_path / 'work' / 'references' / 'S1.wav'
    assert reference.exists() and clones == [('2ByteASR S1', [reference])]
    assert asked[0] == ('Hello', 'new-id', str(reference), '再见') and asked[1][:3] == ('早上好', 'bob-voice', '')
    assert result.voices['S1'].name == 'new-id' and result.bed.name.startswith('bed-ducked-')
    assert result.duration_ms == 10_000 and result.summary.lines == 3
    assert '正在读取原声…' in messages and any(text.startswith('正在配音 3 / 3') for text in messages)
    rate, data = read_wav(result.bed)
    assert rate == 48000
    again = dubbing.run(project, voices | {'S1': tts.Voice('new-id')}, settings, tmp_path / 'work', bed_mode='none',
                        clone=set(), synth=lambda *a: pytest.fail('clips come from the cache'))
    assert again.bed is None and again.summary.lines == 3
    first = result.dub.read_bytes()
    other = dubbing.run(project, {name: tts.Voice('another') for name in voices}, settings, tmp_path / 'work', bed_mode='none', clone=set(),
                        synth=lambda _settings, _text, _voice, target: tone(target, .3, frequency=880.))
    assert other.dub != result.dub and result.dub.read_bytes() == first        # undo leads back to the first take

    stack = QUndoStack()
    before = [(track.id, track.muted) for track in project.audio_tracks]
    stack.push(dubbing.tracks_command(project, result.dub, result.duration_ms, bed=result.bed))
    names = [track.name for track in project.audio_tracks]
    assert names[-2:] == ['AI 配音 · 配音', 'AI 配音 · 伴奏'] and all(track.muted for track in project.audio_tracks[:-2])
    assert [track.id for track in project.audio_tracks] == ['A1', 'A2', 'A3']
    assert dubbing.original_lane(project) == project.audio_tracks[0].id                  # dub tracks are not "the original"
    restored = SubtitleProject.from_dict(project.to_dict())
    assert [track.name for track in restored.audio_tracks] == names
    stack.undo()
    assert [(track.id, track.muted) for track in project.audio_tracks] == before


def heard(path, lines, *, quiet_first=200):
    """The mean level in the middle of every line, and in the middle of every pause between two lines."""
    rate, data = read_wav(path)
    level = lambda middle: float(np.abs(data[int((middle - 40) * rate / 1000):int((middle + 40) * rate / 1000)]).mean())  # noqa: E731
    pauses = [(quiet_first + lines[0][0]) / 2] + [(one[1] + two[0]) / 2 for one, two in zip(lines, lines[1:])]
    return [level((start + end) / 2) for start, end in lines], [level(middle) for middle in pauses]


@pytest.mark.parametrize('count', [98, 99, 100, 101, 1200])
def test_the_original_is_turned_down_under_every_line_of_a_long_film(tmp_path, count):
    """FFmpeg refuses a sum of 99 terms; the failure came after every voice had been made."""
    lines = [(400 + number * 1000, 900 + number * 1000) for number in range(count)]
    bed = tone(tmp_path / 'bed.wav', count + 1, rate=48000, frequency=220, amplitude=.2)
    under, between = heard(dubbing.duck_bed(bed, lines[::-1], tmp_path / 'ducked.wav'), lines)
    assert max(under) < .03 and min(between) > .1
    silence = tone(tmp_path / 'dub.wav', count + 1, amplitude=0)
    mixed = dubbing.mix(silence, tmp_path / 'mix.wav', bed=bed, bed_mode='duck', intervals=lines)
    under, between = heard(mixed, lines)
    assert max(under) < .03 and min(between) > .1
    assert not list(tmp_path.glob('*.filters.txt')) and not list(tmp_path.glob('*.part*'))


def test_lines_that_nearly_touch_are_one_stretch_and_no_line_changes_nothing():
    assert dubbing.duck_expression([]) == '1'
    one = dubbing.duck_expression([(1000, 2000)])
    assert one == 'if(between(t,1.000,2.000),0.1778,1)'
    assert dubbing.duck_expression([(1500, 2000), (1000, 1200), (1100, 1300)]) == one
    assert dubbing.duck_expression([(1000, 2000), (2301, 3000)]) == (
        'if(if(lt(t,2.301),between(t,1.000,2.000),between(t,2.301,3.000)),0.1778,1)')


def test_a_whole_run_of_more_than_a_hundred_lines_turns_the_original_down(tmp_path):
    count = 130
    project = make_project(media_with_tone(tmp_path / 'long.mp4', 92), 92_000)
    project.cues = [StudioCue(f'c{number}', 500 + number * 700, 900 + number * 700, f'第{number}句', speaker_id='S1') for number in range(count)]
    project.generation_metadata['translations'] = {}
    made = []
    result = dubbing.run(project, {'S1': tts.Voice('a')}, tts.TtsSettings('openai', 'http://x', api_key='k'), tmp_path / 'work', bed_mode='duck',
                         synth=lambda _settings, text, _voice, target: made.append(text) or tone(target, .35))
    assert len(made) == count and result.summary.lines == count and not result.summary.failures
    assert len(result.intervals) == count
    under, between = heard(result.bed, result.intervals)
    assert max(under) < min(between) * .3


def test_the_bed_is_the_separated_accompaniment_and_references_use_the_separated_voice(tmp_path):
    project = make_project(media_with_tone(tmp_path / 'v.mp4', 4), 4000)
    from twobyteasr.media.vocal_studio_bridge import JobControl
    vocal, other = tone(tmp_path / 'vocal.wav', 4, 48000), tone(tmp_path / 'other.wav', 4, 48000, 220)
    music, sfx = tone(tmp_path / 'music.wav', 4, 48000, 110, .2), tone(tmp_path / 'sfx.wav', 4, 48000, 880, .2)
    asked = []

    class Service:
        runtime = SimpleNamespace(engines={'quality': 'roformer', 'three': 'mdx'})

        def __init__(self, files):
            self.files = files

        def separate(self, **options):
            asked.append(options)
            return SimpleNamespace(files=self.files)
    lane = dubbing.original_lane(project)
    control = JobControl()
    bed, voice = dubbing.prepare_sound(project, lane, 4000, tmp_path, control, bed_mode='accompaniment',
                                       service=Service({'vocal': vocal, 'other': other}))
    assert (bed, voice) == (other, vocal)
    assert asked[0]['mode'] == 'quality' and (asked[0]['start_ms'], asked[0]['end_ms']) == (0, 4000) and asked[0]['layers']
    bed, voice = dubbing.prepare_sound(project, lane, 4000, tmp_path, control, bed_mode='accompaniment', mode='three',
                                       service=Service({'vocal': vocal, 'music': music, 'sfx': sfx}))
    assert bed.name == 'accompaniment.wav' and read_wav(bed)[0] == 48000
    assert dubbing.accompaniment_ready(lambda: SimpleNamespace(engines={}))[0] is False
    assert dubbing.accompaniment_ready(lambda: SimpleNamespace(engines={'fast': 'x'})) == (True, '')


def test_run_refuses_when_no_speaker_has_a_voice_and_reports_failed_lines(tmp_path):
    project = make_project()
    with pytest.raises(ValueError, match='没有要配音'):
        dubbing.run(project, {}, tts.TtsSettings(), tmp_path, bed_mode='none')

    def synth(settings, text, voice, target):
        if text == '早上好':
            raise tts.TtsError('配音服务返回 500')
        return tone(target, .3)
    result = dubbing.run(project, {'S1': tts.Voice('a'), 'S2': tts.Voice('b')}, tts.TtsSettings(), tmp_path,
                         bed_mode='none', synth=synth)
    assert result.summary.lines == 2 and result.summary.failures == ['3.2s：配音服务返回 500']
    assert '1 句没配成' in dubbing.summary_text(result.summary)


# ---- the window ----------------------------------------------------------------------------------
class FakePage:
    def __init__(self, project):
        from PySide6.QtGui import QUndoStack
        self.project, self.project_path = project, ''
        self.undo_stack = QUndoStack()


def test_dialog_remembers_choices_without_the_key_and_adds_the_dub(qapp, tmp_path, monkeypatch):
    from twobyteasr.studio import dubbing_ui as ui
    settings_file = tmp_path / 'studio.json'
    settings_file.write_text(json.dumps({'recent_projects': ['x']}), encoding='utf-8')
    monkeypatch.setattr(ui, '_settings_file', lambda: settings_file)
    stored = {}
    monkeypatch.setattr(tts, 'store_key', lambda engine, base, key: stored.update({(engine, base): key}))
    monkeypatch.setattr(tts, 'stored_key', lambda engine, base: stored.get((engine, base), ''))
    project = make_project(media_with_tone(tmp_path / 'v.mp4', 6), 6000)
    page = FakePage(project)
    dub = tone(tmp_path / 'dub.wav', 6.0)
    calls = []

    def runner(project_, voices, settings, folder, **options):
        calls.append((voices, settings, options))
        options['progress']('正在配音 1 / 3…')
        summary = dubbing.DubSummary(lines=3, sped_up=1, fastest=1.1)
        return dubbing.DubResult(dub, 6000, None, summary, [], [], {'S1': tts.Voice('cloned-1'), 'S2': tts.Voice('nova')})

    dialog = ui.DubbingDialog(page, runner=runner, folder=tmp_path / 'work')
    assert dialog.table.rowCount() == 2 and dialog.table.item(0, ui.NAME).text() == 'Alice'
    assert dialog.use_translation.isChecked() and '2 句有译文' in dialog.use_translation.text()
    dialog.engine.setCurrentIndex(dialog.engine.findData('elevenlabs'))
    dialog._generate()
    assert 'API Key' in dialog.status.text() and not calls
    dialog.key.setText('xi-secret')
    dialog.table.item(1, ui.VOICE).setText('nova')
    dialog.table.item(0, ui.CLONE).setCheckState(ui.Qt.CheckState.Checked)
    dialog.max_rate.setValue(1.1)
    dialog.bed.setCurrentIndex(dialog.bed.findData('none'))
    dialog._generate()
    dialog.job.wait(5000)
    qapp.processEvents()
    voices, settings, options = calls[0]
    assert settings.engine == 'elevenlabs' and settings.api_key == 'xi-secret'
    assert {key: voice.name for key, voice in voices.items()} == {'S1': '', 'S2': 'nova'}
    assert options['clone'] == {'S1'} and options['max_rate'] == 1.1 and options['bed_mode'] == 'none'
    assert options['use_translation'] is True
    saved = json.loads(settings_file.read_text(encoding='utf-8'))
    assert saved['recent_projects'] == ['x'] and 'xi-secret' not in settings_file.read_text(encoding='utf-8')
    assert saved['dubbing']['engine']['engine'] == 'elevenlabs'
    assert saved['dubbing']['voices'][ui.project_key(page)] == {'S1': {'name': 'cloned-1', 'clone': True},
                                                                'S2': {'name': 'nova', 'clone': False}}
    assert stored == {('elevenlabs', 'https://api.elevenlabs.io'): 'xi-secret'}
    assert [track.name for track in project.audio_tracks][-1] == 'AI 配音 · 配音' and page.undo_stack.count() == 1
    assert '1 句温和加速' in dialog.status.text() and dialog.export.isEnabled()
    target = tmp_path / 'out.wav'
    monkeypatch.setattr(ui.QFileDialog, 'getSaveFileName', lambda *a, **k: (str(target), ''))
    dialog._export()
    dialog.job.wait(10000)
    qapp.processEvents()
    assert target.exists() and str(target) in dialog.status.text()
    page.undo_stack.undo()
    assert all(not track.name.startswith('AI 配音') for track in project.audio_tracks)

    again = ui.DubbingDialog(page, runner=runner, folder=tmp_path / 'work')
    assert again.engine.currentData() == 'elevenlabs' and again.key.text() == ''
    assert again.key.placeholderText().startswith('已保存') and again.table.item(0, ui.VOICE).text() == 'cloned-1'
    assert again.max_rate.value() == 1.1 and again.bed.currentData() == 'none'
    again.engine.setCurrentIndex(again.engine.findData('gpt_sovits'))
    assert all(again.table.item(row, ui.CLONE).checkState() == ui.Qt.CheckState.Checked for row in range(2))
    dialog.close()
    again.close()


@pytest.mark.parametrize('theme', ['grape', 'warm', 'bunny_night'])
def test_the_chosen_background_can_be_seen(qapp, tmp_path, monkeypatch, theme):
    """All three buttons had the same colour; only the export page coloured the chosen one (2027-01-01)."""
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    from twobyteasr.design.studio_theme import build_studio_qss
    from twobyteasr.studio import dubbing_ui as ui
    from PySide6.QtWidgets import QPushButton, QWidget
    import shiboken6
    monkeypatch.setattr(ui, '_settings_file', lambda: tmp_path / 'studio.json')
    before = theme_key()
    apply_theme(theme, qapp)
    try:
        page = QWidget()                                             # the workbench: its sheet reaches the windows it opens
        page.project, page.project_path = make_project(), ''
        page.setStyleSheet(build_studio_qss())
        dialog = ui.DubbingDialog(page, folder=tmp_path / 'work')
        dialog.use_translation.setText('配译文（1200 句有译文）')        # at the width it opens with: three buttons, not a dropdown
        dialog.show()
        qapp.processEvents()
        assert dialog.bed.isHidden()
        buttons = {label: next(b for b in dialog.findChildren(QPushButton) if b.text() == label) for _key, label in ui.BEDS}

        def faces():
            qapp.processEvents()
            picture = dialog.grab().toImage()
            ratio = picture.devicePixelRatio()
            spots = {label: button.mapTo(dialog, button.rect().topLeft()) for label, button in buttons.items()}
            return {label: picture.pixelColor(round((spot.x() + 8) * ratio), round((spot.y() + buttons[label].height() / 2) * ratio)).name()
                    for label, spot in spots.items()}

        for key, label in ui.BEDS:                                                    # a press, as the user does it
            buttons[label].click()
            assert dialog.bed.currentData() == key
            seen = faces()
            others = {face for name, face in seen.items() if name != label}
            assert len(others) == 1 and seen[label] not in others, (theme, key, seen)
        dialog.bed.setCurrentIndex(0)                                                 # a choice made in code shows as well
        assert buttons[ui.BEDS[0][1]].isChecked() and not buttons[ui.BEDS[2][1]].isChecked()
        dialog.close()
        qapp.processEvents()
        shiboken6.delete(page)          # in this order: a page collected under a window still closing ends the process
    finally:
        apply_theme(before, qapp)


def test_mix_menu_offers_ai_dubbing(qapp):
    from PySide6.QtWidgets import QToolButton
    from twobyteasr.studio.studio_audio_setup import install_mix_menu
    button = QToolButton()
    install_mix_menu(button, SimpleNamespace(project=None))
    assert [action.text() for action in button.menu().actions() if action.text()][-1].startswith('AI 配音')
