"""What a start may load, open and run before Home answers (2026-12-23).

User: opening the program took about ten seconds. Before Home's first frame it started a dozen ffmpeg,
nvidia-smi and PowerShell processes, read the key store 262 times, loaded NumPy, OpenSSL and the web client,
and counted glossary words on the window's thread. The real entry runs here, in a process of its own, with
an audit hook; a new import or probe on that road fails with its name.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
# Loaded when somebody uses them, never for Home.
HEAVY = {'numpy', 'torch', 'transformers', 'onnxruntime', 'cv2', 'scipy', 'av', 'soundfile', 'sherpa_onnx', 'modelscope',
         'requests', 'httpx', 'urllib3', 'ssl', 'openai', 'dashscope', 'pypinyin', 'jieba', 'PIL', 'matplotlib', 'mpv',
         'subtitle_core', 'moss_firered_pipeline',
         'twobyteasr.studio.studio_ui', 'twobyteasr.cover.cover_studio', 'twobyteasr.puppet', 'twobyteasr.playback.audio_engine',
         'twobyteasr.exports.studio_export_ui', 'twobyteasr.local_mcp.mcp_bridge', 'twobyteasr.providers.llm_adapter',
         'twobyteasr.local_models.model_workshop', 'twobyteasr.glossary.main_ui_glossary',
         'twobyteasr.glossary.main_ui_smart_glossary', 'twobyteasr.system.runtime_package_download'}
OWN_MODULES = 340          # 299 on 2026-12-23; each is a read and an unpack on a cold disk
USER_FILES_OPENED = 110    # opens in the user's data folder before Home answers (the diagnostics' own files left out)

CHILD = r'''
import collections, json, os, runpy, sys, threading, time
root, out = sys.argv[1:3]
sys.path.insert(0, root)
seen = dict(imports=[], runs=[], network=[], opened=collections.Counter())
profile = os.path.normcase(os.environ['TWOBYTEASR_TEST_ROOT'])

def hook(name, args):
    if name == 'import':
        seen['imports'].append(str(args[0]))
    elif name == 'subprocess.Popen':
        seen['runs'].append(str(args[1]))
    elif name in ('socket.connect', 'socket.getaddrinfo'):
        seen['network'].append(str(args)[:200])
    elif name == 'open' and isinstance(args[0], str):
        # A developer's copy also reads its own sources to say which version it is: only the user's files count.
        if profile in os.path.normcase(args[0]) and not args[0].endswith(('.jsonl', '.log', '.tmp')):
            seen['opened'][os.path.basename(args[0])] += 1

sys.addaudithook(hook)
from twobyteasr.diagnostics import startup_trace
trace = startup_trace.trace

def end():
    import ctypes
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.TerminateProcess(kernel.GetCurrentProcess(), 0)

def traced(stage, **details):
    trace(stage, **details)
    if stage == 'INTERACTIVE':
        with open(out, 'w', encoding='utf8') as stream:
            json.dump(dict(seen, opened=dict(seen['opened'])), stream, ensure_ascii=False)
        end()

startup_trace.trace = traced
sys.argv = [os.path.join(root, 'quick_start.py')]
runpy.run_path(sys.argv[0], run_name='__main__')
'''


@pytest.mark.skipif(sys.platform != 'win32', reason='the Windows entry')
def test_home_answers_before_anything_heavy_is_loaded_or_run(tmp_path):
    profile = tmp_path / 'tmp' / 'profile'
    studio = profile / 'local' / '2ByteASR' / 'SubtitleStudioPreview'
    studio.mkdir(parents=True)
    recent = []
    for index in range(4):                     # finished videos without a cover picture: ffmpeg makes one
        folder = tmp_path / f'video-{index}'
        folder.mkdir()
        (folder / 'video.mp4').write_bytes(b'\0' * 4096)
        (folder / 'video.2byteproj').write_text('{}', 'utf8')
        recent.append(dict(path=str(folder / 'video.2byteproj'), name=f'video {index}', cue_count=9,
                           source_media=str(folder / 'video.mp4')))
    (studio / 'settings.json').write_text(json.dumps(dict(recent_projects=recent)), 'utf8')
    child, result = tmp_path / 'child.py', tmp_path / 'seen.json'
    child.write_text(CHILD, 'utf8')
    env = {key: value for key, value in os.environ.items() if not key.startswith(('TWOBYTEASR_', 'PYTEST_'))}
    env.update(TWOBYTEASR_TEST_ROOT=str(profile), QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1',
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_TRACE=str(tmp_path / 'trace.jsonl'))
    ran = subprocess.run([sys.executable, '-X', 'utf8', str(child), str(ROOT), str(result)], cwd=ROOT, env=env,
                         capture_output=True, timeout=40)
    assert result.is_file(), ran.stderr.decode('utf8', 'replace')[-2000:]
    seen = json.loads(result.read_text('utf8'))
    loaded = set(seen['imports'])
    heavy = sorted(name for name in HEAVY if any(item == name or item.startswith(name + '.') for item in loaded))
    assert not heavy, f'loaded before Home answers: {heavy}'
    # The developer's own copy asks git which source it is; a packaged one does not.
    runs = [line for line in seen['runs'] if not line.startswith('git ')]
    assert not runs, f'started before Home answers: {runs}'
    assert not seen['network'], seen['network']
    own = {name for name in loaded if name.startswith('twobyteasr')}
    assert len(own) <= OWN_MODULES, f'{len(own)} own modules'
    assert sum(seen['opened'].values()) <= USER_FILES_OPENED, sorted(seen['opened'].items(), key=lambda kv: -kv[1])[:12]
    assert seen['opened'].get('secrets.json', 0) <= 20, 'the key store is read once while Home is built (262 times before)'


def test_covers_wait_while_the_program_starts():
    from twobyteasr.projects.project_cover import CoverQueue
    queue, ran, done = CoverQueue(2), [], threading.Event()
    queue.hold()
    for key in ('a', 'b', 'c'):
        queue.submit(key, lambda key=key: ran.append(key) or key, lambda *_: len(ran) == 3 and done.set())
    assert not done.wait(.1) and not ran
    queue.release()
    assert done.wait(5) and sorted(ran) == ['a', 'b', 'c']


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows only')
def test_the_windows_version_needs_no_command_prompt():
    code = ("import platform, sys; before = platform.platform(), platform.version(); import importlib;"
            "importlib.reload(platform); ran = []; sys.addaudithook(lambda name, args: ran.append(args) if name == 'subprocess.Popen' else None);"
            "from twobyteasr.system.windows_version import answer_platform_from_registry as answer; assert answer();"
            "import platform as again; assert (again.platform(), again.version()) == before, (again.platform(), before); assert not ran, ran")
    ran = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, timeout=20)
    assert ran.returncode == 0, ran.stderr.decode('utf8', 'replace')
