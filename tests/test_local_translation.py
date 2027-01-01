"""Hy-MT3 on this computer: download, choice, the server's life, and the window (2026-12-20).

A small Python program stands in for llama-server and a loopback server for the download hosts;
the real engine and models were walked through separately (see the plan).
"""
import hashlib
import io
import json
import os
import struct
import sys
import textwrap
import threading
import time
import zipfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from twobyteasr.local_models import local_translation as local
from twobyteasr.recognition.service import CancelledError
from twobyteasr.subtitle_rules.subtitle_translation import SourceCue, TranslationSource, translate

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows only')

SERVER = textwrap.dedent('''
    import json, os, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    args = sys.argv[1:]
    value = lambda name: args[args.index(name) + 1]
    if os.path.exists(value('-m') + '.no-gpu') and '--device' not in args:
        print('0.00.101.200 E vk::Device: out of device memory'); sys.exit(1)
    if os.path.exists(value('-m') + '.broken'):
        print('0.00.101.200 E llama_model_load: tensor data is not within the file bounds'); sys.exit(1)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def reply(self, status, body):
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_GET(self): self.reply(200, {'status': 'ok'})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.headers['Authorization'] != 'Bearer ' + os.environ['LLAMA_API_KEY']:
                return self.reply(401, {'error': {'message': 'Invalid API Key'}})
            rows = body['messages'][0]['content'].split('\\n\\n', 1)[1].split('\\n')
            text = '\\n'.join((row.split(' ')[0] + ' ' if row[0] == '[' else '') + '今天天气真好' for row in rows)
            self.reply(200, {'id': 'x', 'model': 'm', 'usage': {}, 'choices': [
                {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]})
    HTTPServer(('127.0.0.1', int(value('--port'))), Handler).serve_forever()
''')


def gguf(name='Hy MT3 1.8B 1118', basename='Hy-MT3'):
    def text(value):
        return struct.pack('<Q', len(value.encode())) + value.encode()
    rows = [('general.architecture', 'hunyuan-dense'), ('general.name', name), ('general.basename', basename)]
    return (b'GGUF' + struct.pack('<IQQ', 3, 0, len(rows) + 1) + b''.join(text(k) + struct.pack('<I', 8) + text(v) for k, v in rows)
            + text('general.file_type') + struct.pack('<II', 4, 15))


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Own folders, a small model instead of gigabytes, and the stand-in for llama-server."""
    from twobyteasr.system import processes
    paths = SimpleNamespace(managed_runtime_root=tmp_path / 'runtimes', model_root=tmp_path / 'models',
                            user_data_root=tmp_path / 'data', log_root=tmp_path / 'logs', install_root=tmp_path)
    monkeypatch.setattr(local, 'get_runtime_paths', lambda: paths)
    content = gguf() + os.urandom(700_000)
    models = tuple(replace(model, size=len(content), sha256=hashlib.sha256(content).hexdigest()) for model in local.MODELS)
    monkeypatch.setattr(local, 'MODELS', models)
    script = tmp_path / 'server.py'
    script.write_text(SERVER, encoding='utf-8')
    real, started = processes.popen_hidden_subprocess, []

    def popen(command, **options):
        started.append(command)
        options['env'] = dict(options['env'], PYTHONUTF8='1')
        return real([sys.executable, str(script), *command[1:]], **options)
    monkeypatch.setattr(processes, 'popen_hidden_subprocess', popen)
    server = local._Server()
    monkeypatch.setattr(local, 'SERVER', server)
    yield SimpleNamespace(paths=paths, content=content, models=models, started=started, server=server, root=tmp_path)
    server.stop()


def put(home, key='7b', engine=True):
    if engine:
        program = home.paths.managed_runtime_root / 'llama.cpp' / local.ENGINE / 'llama-server.exe'
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_bytes(b'x')
    model = next(model for model in home.models if model.key == key)
    model.path.parent.mkdir(parents=True, exist_ok=True)
    model.path.write_bytes(home.content)
    return model


def source(count):
    return TranslationSource(cues=tuple(SourceCue(f'c{i}', 'いい天気ですね', i * 2000, i * 2000 + 1800, '', '', i)
                                        for i in range(count)), records={}, references={}, language='ja')


# -- what is chosen ----------------------------------------------------------------------------
def test_choice_is_current_during_and_after_a_home_scan(home, monkeypatch):
    from pathlib import Path
    from twobyteasr.runtime_paths import single_scan
    path = local._state_file()
    opened = []
    read = Path.read_text

    def counted(self, *args, **kwargs):
        if self == path:
            opened.append(self)
        return read(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', counted)
    with single_scan():
        assert local.selected() == local.selected() == ''
        assert len(opened) == 1
        local.choose('7b')
        assert local.selected() == '7b'
    path.write_text('{"use":""}', encoding='utf8')
    assert local.selected() == ''


def test_the_ai_service_stays_until_something_else_is_chosen(home, monkeypatch):
    from twobyteasr.providers import ai_providers
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda settings, stage, **options: (settings, stage, options))
    assert local.selected() == '' and local.chosen() is None
    assert local.translation_provider({'a': 1}, x=2) == ({'a': 1}, 'polish', {'x': 2})
    put(home)
    local.choose('7b')
    assert local.chosen().ready and local.chosen().title == 'Hy-MT3 7B'
    assert isinstance(local.translation_provider({}), local.LocalTranslator)
    monkeypatch.setattr(local, 'offered', lambda: False)
    assert local.chosen() is None                          # the same folder opened on a Mac


@pytest.mark.parametrize('saved', ['{"use": "from-a-later-version"}', '[]', '{broken', '{"use": "file"}'])
def test_a_choice_that_cannot_be_read_is_no_choice(home, saved):
    home.paths.user_data_root.mkdir(parents=True)
    (home.paths.user_data_root / 'local_translation.json').write_text(saved, encoding='utf-8')
    assert local.chosen() is None


def test_an_own_file_is_taken_by_its_name_or_by_what_it_says_inside(home):
    inside, named, other = home.root / 'my model.gguf', home.root / 'HY-MT1.5-7B.gguf', home.root / 'qwen3-8b.gguf'
    inside.write_bytes(gguf())
    named.write_bytes(gguf('x', 'x'))
    other.write_bytes(gguf('Qwen3 8B', 'Qwen3'))
    for path in (inside, named):
        local.remember_file(path)
        local.choose('file')
        assert local.chosen().path == path
        provider = local.translation_provider({})
        from twobyteasr.subtitle_rules.hymt_translation import is_hymt
        assert is_hymt(provider.model)
    note = home.root / 'note.gguf'
    note.write_text('not a model')
    for path in (other, note, home.root / 'gone.gguf'):
        with pytest.raises(ValueError):
            local.remember_file(path)
    assert local.own_file() == named


# -- download ----------------------------------------------------------------------------------
@pytest.fixture
def hosts(home, monkeypatch):
    """Answers byte ranges; ``cut`` ends the first reply of the model after that many bytes."""
    from twobyteasr.local_models import haas_runtime
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, 'w') as package:
        for name in ('llama-server.exe', 'llama.dll', 'ggml-vulkan.dll', 'LICENSE-X', 'llama-bench.exe', '../evil.exe'):
            package.writestr(name, name)
    files = {local.ENGINE_ARCHIVE: packed.getvalue(), home.models[0].file: home.content}
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            name = self.path.rsplit('/', 1)[1].split('?')[0]
            data, spec = files[name], self.headers.get('Range', 'bytes=0-')
            start, _, end = spec.removeprefix('bytes=').partition('-')
            start, end = int(start), min(int(end or len(data) - 1), len(data) - 1)
            asked.append((name, start))
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
            self.send_header('Content-Length', str(end - start + 1))
            self.end_headers()
            self.wfile.write(data[start:end + 1])

    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{http.server_port}'
    monkeypatch.setattr(local, 'ENGINE_SOURCES', (dict(label='here', url=base, official=True),))
    monkeypatch.setattr(local, 'ENGINE_BYTES', len(files[local.ENGINE_ARCHIVE]))
    monkeypatch.setattr(local, 'ENGINE_SHA256', hashlib.sha256(files[local.ENGINE_ARCHIVE]).hexdigest())
    monkeypatch.setattr(local.Model, 'sources', property(lambda self: [dict(label='here', url=base, official=True)]))
    monkeypatch.setattr(haas_runtime, '_stage_crt', lambda stage, *_: (stage / 'msvcp140.dll').write_bytes(b'x'))
    yield SimpleNamespace(files=files, asked=asked)
    http.shutdown()
    http.server_close()


def test_download_unpack_and_second_time_nothing(home, hosts):
    model, seen = home.models[0], []
    control = SimpleNamespace(check=lambda: None)
    assert local.missing_bytes(model) == local.ENGINE_BYTES + model.size
    local.install(control, lambda *row: seen.append(row), model)
    folder = local.engine().parent
    assert sorted(path.name for path in folder.iterdir()) == ['LICENSE-X', 'ggml-vulkan.dll', 'llama-server.exe', 'llama.dll', 'msvcp140.dll']
    assert sorted(path.name for path in folder.parent.iterdir() if path.is_dir()) == [local.ENGINE]
    assert model.present and model.path.read_bytes() == home.content and local.missing_bytes(model) == 0
    assert {row[2] for row in seen if row[0] != '引擎 · 准备 Windows 运行库'} == {'here'}
    assert any(row[0] == '引擎 · 准备 Windows 运行库' and row[2] in {'本机', 'PyPI'} for row in seen)
    hosts.asked.clear()
    local.install(control, lambda *row: None, model)
    assert hosts.asked == []


def test_a_wrong_file_is_never_put_in_place(home, hosts):
    model = home.models[0]
    hosts.files[model.file] = os.urandom(len(home.content))
    with pytest.raises(Exception):
        local.install(SimpleNamespace(check=lambda: None), lambda *row: None, model)
    assert not model.path.exists()


def test_a_full_disk_is_said_before_anything_is_fetched(home, hosts, monkeypatch):
    monkeypatch.setattr(local.shutil, 'disk_usage', lambda _path: SimpleNamespace(free=10 ** 6))
    with pytest.raises(RuntimeError, match='磁盘空间不够'):
        local.install(SimpleNamespace(check=lambda: None), lambda *row: None, home.models[0])
    assert hosts.asked == []


def test_deleting_the_one_in_use_goes_back_to_the_ai_service(home):
    model = put(home)
    (model.path.parent / (model.file + '.partial')).write_bytes(b'x')
    local.choose('7b')
    local.remove(model)
    assert local.selected() == '' and list(model.path.parent.iterdir()) == []


# -- the server --------------------------------------------------------------------------------
def test_one_server_translates_and_stops(home):
    put(home)
    local.choose('7b')
    provider = local.translation_provider({})
    result = translate(source(45), None, provider, target='zh-Hans', workers=4, max_items=40)
    assert len(result.translations) == 45 and len(home.started) == 1 and not result.fatal_error
    command = home.started[0]
    assert '--offline' in command and command[command.index('--host') + 1] == '127.0.0.1'
    assert not any(home.server.key in str(part) for part in command)        # the key is not on the command line
    process = home.server.process
    home.server.stop()
    assert process.wait(10) is not None


def test_without_room_on_the_graphics_card_the_processor_does_it(home):
    model = put(home)
    (model.path.parent / (model.file + '.no-gpu')).touch()
    local.choose('7b')
    result = translate(source(3), None, local.translation_provider({}), target='zh-Hans')
    assert len(result.translations) == 3 and [('--device' in command) for command in home.started] == [False, True]


def test_a_server_that_cannot_start_says_why_once(home):
    model = put(home)
    (model.path.parent / (model.file + '.broken')).touch()
    local.choose('7b')
    result = translate(source(45), None, local.translation_provider({}), target='zh-Hans', workers=4)
    assert not result.translations and '本机翻译模型没有启动成功：llama_model_load: tensor data' in result.fatal_error
    assert len(home.started) == 2                                           # card, processor; not once per batch


def test_a_file_that_went_away_is_named(home):
    put(home).path.unlink()
    local.choose('7b')
    assert not local.chosen().ready
    with pytest.raises(local.LocalServiceError, match='还没准备好'):
        local.translation_provider({}).start()


def test_a_crashed_server_is_started_again(home):
    put(home)
    local.choose('7b')
    provider = local.translation_provider({})
    provider.start()
    home.server.process.kill()
    home.server.process.wait(10)
    assert len(translate(source(2), None, provider, target='zh-Hans').translations) == 2 and len(home.started) == 2


def test_the_translation_after_a_recognition_uses_the_same_choice(home, capsys):
    from twobyteasr.subtitle_rules.recognition_translation import translate_runtime_cues
    put(home)
    local.choose('7b')
    told = []
    legacy = SimpleNamespace(RUNTIME_SETTINGS={}, record_run_event=lambda name, **fields: told.append((name, fields)),
                             add_review_item=lambda *a, **k: told.append(('review', a)))
    context = SimpleNamespace(subtitle_output='bilingual', task_language='ja', translation_script='zh-Hans',
                              provider_snapshots={'polish': SimpleNamespace(execution_settings=lambda: {})})
    cues = [SimpleNamespace(cue_id=i, start=i * 2., end=i * 2. + 1.8, text='いい天気ですね', speaker='S00') for i in range(25)]
    saved = translate_runtime_cues(cues, context, legacy)
    texts = [row['text'] for row in saved['translation_records']['records'].values()]
    assert texts == ['今天天气真好'] * 25 and '在这台电脑上用 Hy-MT3 翻译' in capsys.readouterr().out
    assert dict(told)['subtitle_translation']['failed'] == 0 and len(home.started) == 1


def test_local_translation_never_borrows_polish_or_changes_engines_mid_task(home):
    from dataclasses import replace
    from twobyteasr.providers.ai_connection_record import translation_gate, READY
    from twobyteasr.recognition.run_context import RuntimeContext
    from twobyteasr.recognition.text_ai_plan import bind_text_ai_snapshots
    from twobyteasr.subtitle_rules.recognition_translation import translate_runtime_cues
    settings = {'switches': {'enable_ai_polish': False, 'use_ai_grouping': False}}
    local.choose('7b')
    assert not translation_gate(settings, cloud_gate=READY).ready
    model = put(home)
    assert translation_gate(settings, cloud_gate='no_key').ready
    ctx = RuntimeContext(subtitle_output='translation', task_language='ja', translation_script='zh-Hans')
    bind_text_ai_snapshots(ctx, settings, resolver=lambda *_a, **_k: pytest.fail('cloud snapshot'))
    assert ctx.provider_snapshots == {}
    local.choose('')
    legacy = SimpleNamespace(record_run_event=lambda *a, **kw: None)
    result = translate_runtime_cues([SimpleNamespace(text='いい天気ですね', start=0, end=2)], replace(ctx), legacy)
    assert result['translations'] == {'1': '今天天气真好'}
    assert len(home.started) == 1
    local.choose('7b')
    model.path.write_bytes(b'truncated')
    assert not translation_gate(settings, cloud_gate=READY).ready


# -- the window --------------------------------------------------------------------------------
@pytest.fixture
def window(home, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio import translation_engine_dialog as engine_dialog
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(engine_dialog, '_job', None)
    made = []

    def make(**options):
        made.append(engine_dialog.TranslationEngineDialog(**{'service': 'DeepSeek · v4', **options}))
        return made[-1]

    def until(check, seconds=15):
        end = time.monotonic() + seconds
        while not check() and time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)
        assert check()
    yield SimpleNamespace(make=make, until=until, module=engine_dialog)
    until(lambda: not engine_dialog.download_job().running)
    for dialog in made:
        dialog.deleteLater()
    app.processEvents()


def test_downloading_from_the_window_puts_it_in_use(home, hosts, window):
    dialog = window.make()
    card = dialog.cards['7b']
    assert dialog.cards[''].name.isChecked() and not card.name.isEnabled() and not card.get.isHidden()
    card.get.click()
    assert not dialog.progress_row.isHidden() and not card.get.isEnabled()
    dialog.close()                                                          # the download goes on
    window.until(lambda: not dialog.job.running)
    assert local.selected() == '7b' and dialog.job.error == ''
    again = window.make()
    assert again.cards['7b'].name.isChecked() and again.cards['7b'].get.isHidden() and not again.cards['7b'].other.isHidden()
    again.cards[''].name.click()
    assert local.selected() == '' and again.cards[''].name.isChecked() and not again.cards['7b'].name.isChecked()


def test_stopping_a_download_says_it_can_go_on(home, hosts, window, monkeypatch):
    gate = threading.Event()

    def slow(control, report, model=None):
        report('download', 100, 'here')
        while True:
            gate.wait(.01)
            control.check()
    monkeypatch.setattr(local, 'install', slow)
    dialog = window.make()
    dialog.cards['1.8b'].get.click()
    window.until(lambda: 'here' in dialog.progress_text.text())
    dialog.stop_button.click()
    window.until(lambda: not dialog.job.running)
    assert '继续' in dialog.message.text() and local.selected() == '' and dialog.cards['1.8b'].get.isEnabled()


def test_a_failed_download_keeps_the_old_choice_and_says_why(home, window, monkeypatch):
    def broken(control, report, model=None):
        raise RuntimeError('磁盘空间不够，还需要约 5.3 GB')
    monkeypatch.setattr(local, 'install', broken)
    dialog = window.make()
    dialog.cards['7b'].get.click()
    window.until(lambda: not dialog.job.running)
    assert '磁盘空间不够' in dialog.message.text() and not dialog.message.isHidden() and local.selected() == ''


def test_an_own_file_from_the_window(home, hosts, window):
    path, other = home.root / 'mine.gguf', home.root / 'qwen.gguf'
    path.write_bytes(gguf())
    other.write_bytes(gguf('Qwen3 8B', 'Qwen3'))
    dialog = window.make()
    dialog.use_file(str(other))
    assert '不是 Hy-MT 翻译模型' in dialog.message.text() and local.selected() == ''
    dialog.use_file(str(path))                                              # fetches the program only
    window.until(lambda: not dialog.job.running)
    assert local.selected() == 'file' and dialog.cards['file'].name.isChecked() and 'mine.gguf' in dialog.cards['file'].about.text()
    assert {name for name, _start in hosts.asked} == {local.ENGINE_ARCHIVE}


def test_the_translate_window_follows_the_choice_and_runs_it(home):
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.studio.studio_translation_dialog import SubtitleTranslationDialog
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia(path='synthetic.mp4', duration_ms=60_000),
                              cues=[StudioCue(f'c{i}', i * 1000, i * 1000 + 900, 'いい天気ですね') for i in range(8)])
    project.generation_metadata.update(language={'code': 'ja'}, translation_mode='refined')
    page = SimpleNamespace(project=project, selected_cue_ids=lambda: [], undo_stack=QUndoStack(), _review_mode=False,
                           _cue_jump_order=list(project.cues),
                           _cue_jump_index={cue.id: i for i, cue in enumerate(project.cues)})
    dialog = SubtitleTranslationDialog(page)
    footer = dialog._footer
    assert dialog.refine_check.isVisibleTo(dialog) and dialog.style_button.isVisibleTo(dialog)
    put(home)
    local.choose('7b')
    dialog._show_engine()
    assert '本机 Hy-MT3 7B' in dialog.service.text() and dialog.start_button.isEnabled()
    assert not dialog.settings_button.isVisibleTo(footer) and dialog.engine_button.isVisibleTo(footer)
    assert not dialog.refine_check.isVisibleTo(dialog) and dialog.local_tone_note.isVisibleTo(dialog)
    assert '不会发出去' in dialog.language_note.text()

    dialog.start_button.click()                                             # no API key anywhere in this test home
    end = time.monotonic() + 30
    while dialog._thread is not None and time.monotonic() < end:
        app.processEvents()
        time.sleep(.01)
    result = dialog._result
    assert {item.text for item in result.translations.values()} == {'今天天气真好'} and len(result.translations) == 8
    assert project.generation_metadata['translation_mode'] == 'refined'     # kept for the AI service
    assert not dialog.style_button.isVisibleTo(dialog) and dialog.engine_button.isEnabled()

    local.chosen().path.unlink()
    dialog._show_engine()
    assert '找不到本机的 Hy-MT3 7B' in dialog.service.text() and not dialog.start_button.isEnabled()
    local.choose('')
    dialog._show_engine()
    assert '本机' not in dialog.service.text() and dialog.refine_check.isVisibleTo(dialog)
    dialog.close()
    dialog.deleteLater()
    app.processEvents()

@pytest.mark.parametrize('before,after', [('7b', ''), ('', '7b'), ('7b', '1.8b')])
def test_queued_translation_cannot_switch_engine_in_either_direction(home, before, after):
    from twobyteasr.recognition.service import RunOptions
    from twobyteasr.recognition.task_journal import options_payload
    from twobyteasr.recognition.text_ai_plan import bind_text_ai_snapshots
    from twobyteasr.glossary.terminology import GlossarySnapshot
    put(home)
    local.choose(before)
    opts = RunOptions(subtitle_output='bilingual')
    payload = options_payload(opts)
    assert str(home.root) not in str(payload)
    local.choose(after)
    for queued in [opts, RunOptions(**payload)]:
        context = queued.create_runtime_context(SimpleNamespace(), _glossary_snapshot=GlossarySnapshot())
        with pytest.raises(local.LocalServiceError, match='翻译引擎'):
            bind_text_ai_snapshots(context, {}, resolver=lambda *_a, **_k: pytest.fail('cloud snapshot'))
        with pytest.raises(local.LocalServiceError, match='翻译引擎'):
            local.translation_provider({}, engine_identity=queued.translation_engine)


def test_lost_file_field_never_means_send_to_cloud(home):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_translation_dialog import SubtitleTranslationDialog
    from tests.test_translation_dialog_layout import _page, _project
    app = QApplication.instance() or QApplication([])
    local.choose('file')
    with pytest.raises(local.LocalServiceError):
        local.translation_provider({})
    dialog = SubtitleTranslationDialog(_page(_project()))
    try:
        assert not dialog.start_button.isEnabled()
        assert '找不到本机' in dialog.service.text()
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
