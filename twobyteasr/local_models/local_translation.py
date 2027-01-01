"""Hy-MT3 on this computer: download it, or use a file already here, and translate with it.

2026-12-20 (user: 「可以接入hy-mt3讓用戶選擇下載和使用」). Two things are downloaded, both pinned by
SHA-256: the llama.cpp server for Windows (Vulkan, so any maker's graphics card, with its CPU
code in the same archive) and one Hy-MT3 GGUF file of the person's choice.

The server is a child of this app on 127.0.0.1 with a random key. It starts with the first
request, gives the graphics memory back after a minute without one (its own idle sleep), and
ends with the app (kill-on-close job). How much goes to the graphics card is its own fitting to
the free memory; when it cannot start there at all it is started once more on the CPU.

It only translates. 校对、断句 and everything else keep using the AI text service. No Qt here.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ..runtime_paths import get_runtime_paths
from ..subtitle_rules.hymt_translation import WORKERS, is_hymt
from ..system.gpu_room import wanted

ENGINE = 'b13368'
ENGINE_ARCHIVE = f'llama-{ENGINE}-bin-win-vulkan-x64.zip'
ENGINE_SHA256 = '77549767d85ad0fa04d8c5823394baad7b24ee032e2f444b065c65d51e125a07'
ENGINE_BYTES = 30_696_248
_RELEASE = f'https://github.com/ggml-org/llama.cpp/releases/download/{ENGINE}'
ENGINE_SOURCES = (
    dict(label='GitHub', official=True, url=_RELEASE),
    dict(label='gh-proxy.org', official=False, url='https://gh-proxy.org/' + _RELEASE),
    dict(label='ghproxy.net', official=False, url='https://ghproxy.net/' + _RELEASE),
)
_ENGINE_FILES = re.compile(r'llama-server\.exe|llama-server-impl\.dll|llama(-common)?\.dll|mtmd\.dll|libomp\.dll|'
                           r'ggml(-base|-vulkan|-cpu-[a-z0-9]+)?\.dll|LICENSE.*')
START_SECONDS = 300             # an 8.7 GB file from a hard disk
IDLE_SECONDS = 60


@dataclass(frozen=True)
class Model:
    key: str
    title: str
    file: str
    size: int
    sha256: str
    repository: str
    revision: str
    modelscope: str
    modelscope_revision: str

    @property
    def path(self) -> Path:
        return get_runtime_paths().model_root / 'Hy-MT3' / self.file

    @property
    def present(self) -> bool:
        return _size(self.path) == self.size

    @property
    def sources(self) -> list[dict]:
        tail = f'/resolve/{self.revision}'
        return [dict(label='Hugging Face', url=f'https://huggingface.co/{self.repository}{tail}', official=True),
                dict(label='ModelScope', official=False,
                     url=f'https://modelscope.cn/models/{self.modelscope}/resolve/{self.modelscope_revision}'),
                dict(label='hf-mirror', url=f'https://hf-mirror.com/{self.repository}{tail}', official=False)]


def _seven(key, title, file, size, sha256):
    return Model(key, title, file, size, sha256, 'tencent/Hy-MT3-7B-GGUF', '4447cb3fa166b0a9b7219fe942a7fa979ac46423',
                 'Tencent-Hunyuan/Hy-MT3-7B-GGUF', '77aa635be52a634a6f6429d9b4243c30ddbd0dba')


MODELS = (
    _seven('7b', 'Hy-MT3 7B', 'Hy-MT3-7B-Q4_K_M.gguf', 5_145_531_232,
           'e08a5098918c6615e1a84fbe714637237bfdc832e17761bdde4bb65878eb17c9'),
    _seven('7b-q8', 'Hy-MT3 7B Q8', 'Hy-MT3-7B-Q8_0.gguf', 8_725_748_608,
           'f116ef733c802630375183ba5f6c8f92506f2d354ed708f5b2b9efb7cf621849'),
    Model('1.8b', 'Hy-MT3 1.8B', 'Hy-MT3-1.8B-Q4_K_M.gguf', 1_348_432_160,
          'bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942',
          'tencent/Hy-MT3-1.8B-GGUF', '02969629feae5b30a9c084179517a5de188f8862',
          'Tencent-Hunyuan/Hy-MT3-1.8B-GGUF', 'd90a5d2b61c8598c9cc313464bd74930f526fb2b'),
)


def _size(path) -> int:
    try:
        return Path(path).stat().st_size
    except OSError:
        return -1


def offered() -> bool:
    return os.name == 'nt'


# -- what was chosen ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Chosen:
    title: str
    path: Path
    expected_size: int | None = None

    @property
    def ready(self) -> bool:
        return (self.path.is_file() and _size(self.path) > 0
                and (self.expected_size is None or _size(self.path) == self.expected_size)
                and engine() is not None)


def _state_file() -> Path:
    return get_runtime_paths().user_data_root / 'local_translation.json'


def _read() -> dict:
    # Home checks the selected translator for every model/language refresh.
    # The scan memo is thread-local and lasts only for the synchronous scan.
    from ..runtime_paths import scan_memo
    path = _state_file()

    def read():
        try:
            saved = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    return dict(scan_memo(('local-translation', path), read))


def _write(**values) -> None:
    from ..recognition.cache import atomic_write_json
    from ..runtime_paths import scan_memo
    target = _state_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    saved = {**_read(), **values}
    atomic_write_json(target, saved)
    scan_memo(('local-translation', target), dict).update(saved)


def selected() -> str:
    """'' (the AI text service), a model key, or 'file'."""
    use = str(_read().get('use') or '') if offered() else ''
    return use if use == 'file' or any(model.key == use for model in MODELS) else ''


def own_file() -> Path | None:
    """The GGUF the person pointed at, kept while another choice is in use."""
    value = str(_read().get('file') or '')
    return Path(value) if value else None


def chosen() -> Chosen | None:
    use = selected()
    if use == 'file':
        path = own_file()
        return Chosen(path.stem, path) if path else None
    return next((Chosen(model.title, model.path, model.size) for model in MODELS if model.key == use), None)


def selection() -> tuple[str, Chosen | None]:
    """A queue-safe identity and the in-process choice. Never write a private path to a task."""
    import hashlib
    choice = chosen()
    if choice:
        identity = hashlib.sha256(os.fsencode(choice.path)).hexdigest()
        return 'local-' + identity, choice
    return ('local-missing' if selected() else 'cloud'), None


def choose(use: str) -> None:
    _write(use=use)


def remember_file(path) -> None:
    """Keep a file the person picked; ValueError when it is not a Hy-MT model."""
    validate_file(path)
    _write(file=str(path))


def activate_file(path):
    validate_file(path)
    _write(file=str(path), use='file')


def validate_file(path):
    path = Path(path)
    if not any(is_hymt(name) for name in (path.name, *gguf_names(path))):
        raise ValueError('这个文件不是 Hy-MT 翻译模型')


def gguf_names(path) -> list[str]:
    """``general.name`` and ``general.basename`` from a GGUF header; ValueError for any other file."""
    names = []
    widths = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    try:
        with open(path, 'rb') as stream:
            def number(kind):
                return struct.unpack('<' + kind, stream.read(struct.calcsize('<' + kind)))[0]
            if stream.read(4) != b'GGUF' or number('I') < 2:
                raise ValueError('not GGUF')
            number('Q')
            for _ in range(min(number('Q'), 64)):       # ``general.*`` comes first
                key = stream.read(number('Q')).decode('utf-8', 'replace')
                kind = number('I')
                if not key.startswith('general.'):
                    break
                if kind == 8:
                    text = stream.read(min(number('Q'), 1 << 20)).decode('utf-8', 'replace')
                    if key in ('general.name', 'general.basename'):
                        names.append(text)
                elif kind in widths:
                    stream.seek(widths[kind], 1)
                else:
                    break                               # a list; the two names come before any
    except (OSError, struct.error, OverflowError) as exc:
        raise ValueError('not GGUF') from exc
    return names


# -- download and delete -----------------------------------------------------------------------
def engine() -> Path | None:
    path = get_runtime_paths().managed_runtime_root / 'llama.cpp' / ENGINE / 'llama-server.exe'
    return path if path.is_file() else None


def missing_bytes(model: Model) -> int:
    return (0 if engine() else ENGINE_BYTES) + (0 if model.present else model.size)


def partial_bytes(model=None):
    if model is not None:
        return max(0, _size(model.path.with_name(model.file + '.partial')))
    folder = get_runtime_paths().managed_runtime_root / 'llama.cpp' / 'downloads'
    return max(0, _size(folder / (ENGINE_ARCHIVE + '.partial')))


def install(control, report, model: Model | None = None, *, source='auto', archive=None) -> None:
    """An archive-only job never probes any network source."""
    from ..repository_download import preparation_lock
    from .hymt_download import PinnedDownload, interruptible_sleep, selected_sources, verified_archive

    if not offered():
        raise RuntimeError('本机翻译目前只有 Windows 版')
    if archive is not None and model is not None:
        raise ValueError('离线导入引擎不能同时下载模型')
    if model is not None and model not in MODELS:
        raise ValueError('模型不在当前清单中')
    sources = selected_sources(model, source) if model else []
    paths = get_runtime_paths()
    home = paths.managed_runtime_root / 'llama.cpp'
    home.mkdir(parents=True, exist_ok=True)
    before = 0

    def fetch(folder, name, sha256, choices, expected):
        from ..media.vocal_model_download import _open
        from ..system.runtime_package_download import rank_sources
        part = '引擎' if name == ENGINE_ARCHIVE else '模型'
        report(part + ' · 检查磁盘空间', before, choices[0]['label'] if len(choices) == 1 else '自动')
        _room(folder, name, ENGINE_BYTES * 4 if part == '引擎' else expected)
        control.check()
        # Try the release host first. Only contact a mirror on failure or a stalled transfer.
        if len(choices) > 1 and name != ENGINE_ARCHIVE:
            report(part + ' · 测速', before, '自动')
            choices, _ = rank_sources(list(choices), name, opener=_open)
        control.check()

        def heard(download, phase, now, _speed):
            report(part + ' · ' + phase, before + now, download.sources[download.reading]['label'])

        transfer = PinnedDownload(folder, name, [sha256], choices, family='Hy-MT3', reporter=heard, quiet=True,
                                  opener=_open, expected=expected, check=control.check,
                                  sleep=lambda seconds: interruptible_sleep(seconds, control.check))
        transfer.fetch()
        return transfer.sources[transfer.reading]['label']

    with preparation_lock(home / '.prepare.lock', timeout=0):
        control.check()
        downloads = home / 'downloads'
        if archive is not None:
            archive = Path(archive)
            report('引擎 · verify', 0, '本地 ZIP')
            with archive.open('rb') as stream:
                data = verified_archive(stream, archive.name, ENGINE, ENGINE_BYTES, ENGINE_SHA256, control.check)
            if engine() is None:
                _room(home, ENGINE_ARCHIVE, ENGINE_BYTES * 4)
                report('引擎 · 解压与核对运行库', 0, '本地 ZIP')
                _unpack(data, home / ENGINE, control.check, offline=True)
            return
        if engine() is None:
            origin = fetch(downloads, ENGINE_ARCHIVE, ENGINE_SHA256, ENGINE_SOURCES, ENGINE_BYTES)
            control.check()
            report('引擎 · 解压与准备运行库', ENGINE_BYTES, origin)
            # Unpack exactly the verified bytes even if the file was replaced after fetch().
            with (downloads / ENGINE_ARCHIVE).open('rb') as stream:
                data = verified_archive(stream, ENGINE_ARCHIVE, ENGINE, ENGINE_BYTES, ENGINE_SHA256, control.check)
            _unpack(data, home / ENGINE, control.check, report=report)
            (downloads / ENGINE_ARCHIVE).unlink(missing_ok=True)
            try:
                downloads.rmdir()
            except OSError:
                pass
            before = ENGINE_BYTES
        if model is not None and not model.present:
            fetch(model.path.parent, model.file, model.sha256, sources, model.size)


def _room(folder: Path, name: str, size: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    needed = size - max(0, _size(folder / (name + '.partial'))) + (200 << 20)
    if shutil.disk_usage(folder).free < needed:
        raise RuntimeError('磁盘空间不够，还需要约 %.1f GB' % (needed / 10 ** 9))


def _unpack(archive, target: Path, check, *, offline=False, report=None) -> None:
    from .haas_runtime import CRT_FILES, _files_verified, _stage_crt, cpu_runtime_directory
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.unpack-') as temporary:
        stage = Path(temporary) / 'engine'
        stage.mkdir()
        with zipfile.ZipFile(archive) as package:
            for member in package.infolist():
                check()
                name = Path(member.filename).name
                if not member.is_dir() and _ENGINE_FILES.fullmatch(name):
                    with package.open(member) as origin, (stage / name).open('xb') as output:
                        shutil.copyfileobj(origin, output)
        if not (stage / 'llama-server.exe').is_file():
            raise ValueError('引擎包缺少 llama-server.exe')
        bundled = cpu_runtime_directory(get_runtime_paths().install_root)
        if offline:
            # _stage_crt may otherwise contact PyPI. Never use it for a local ZIP.
            if not _files_verified(bundled, CRT_FILES):
                raise RuntimeError('本机缺少已校验的 Windows 运行库，离线导入已停止，未联网')
            for name in CRT_FILES:
                shutil.copy2(bundled / name, stage / name)
            if not _files_verified(stage, CRT_FILES):
                raise RuntimeError('Windows 运行库校验失败')
        else:
            check()
            if report:
                label = '本机' if _files_verified(bundled, CRT_FILES) else 'PyPI'
                report('引擎 · 准备 Windows 运行库', ENGINE_BYTES, label)
            _stage_crt(stage, bundled, target.parent / 'downloads')
        check()
        if target.exists():
            raise RuntimeError('引擎目录已存在但不完整，请检查该版本。原目录未改动')
        stage.rename(target)


def remove(model: Model) -> None:
    """Delete one downloaded model (and what an unfinished download left); the person's own file never."""
    if SERVER.path == model.path:
        SERVER.stop()
    for suffix in ('', '.partial', '.partial.json'):
        (model.path.parent / (model.file + suffix)).unlink(missing_ok=True)
    if selected() == model.key:
        choose('')


# -- the server --------------------------------------------------------------------------------
class LocalServiceError(RuntimeError):
    category = 'not_installed'          # nothing to retry: translate() stops and shows the message


class _Server:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = self.path = None
        self.base = self.key = ''
        self.failed = (None, 0., '')            # path, when, why

    def ensure(self, path: Path, cancel_check=None) -> tuple[str, str]:
        """(base URL, key) of a running server with this model loaded."""
        asked = time.monotonic()
        with self.lock:
            if self.failed[0] == path and asked < self.failed[1]:
                raise LocalServiceError(self.failed[2])     # it was tried while this request waited
            if self.process is not None and self.process.poll() is None and self.path == path:
                return self.base, self.key
            self._stop()
            program = engine()
            if program is None or not path.is_file():
                raise LocalServiceError('本机翻译还没准备好：请在「用哪个翻译」里下载或重新选择模型文件')
            why = ''
            for extra in ((), ('--device', 'none')):        # the graphics card, then the CPU alone
                why = self._start(program, path, extra, cancel_check)
                if not why:
                    return self.base, self.key
            self.failed = (path, time.monotonic(), '本机翻译模型没有启动成功：' + why)
            raise LocalServiceError(self.failed[2])

    def _start(self, program, path, extra, cancel_check) -> str:
        from ..system.processes import popen_hidden_subprocess, sanitized_child_environment
        log = get_runtime_paths().log_root / 'local-translation.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        self.key, self.base = secrets.token_hex(24), f'http://127.0.0.1:{port}/v1'
        environment = dict(sanitized_child_environment(), LLAMA_API_KEY=self.key)
        command = [program, '-m', path, '--host', '127.0.0.1', '--port', port, '--offline', '--no-ui',
                   '-c', 4096 * WORKERS, '-np', WORKERS, '--sleep-idle-seconds', IDLE_SECONDS, *extra]
        with log.open('wb') as output:
            self.process = popen_hidden_subprocess([str(part) for part in command], purpose='local translation',
                                                   cwd=str(program.parent), env=environment, own_process_tree=True,
                                                   stdout=output, stderr=subprocess.STDOUT)
        self.path = path
        until = time.monotonic() + START_SECONDS
        while time.monotonic() < until:
            if cancel_check is not None and cancel_check():
                self._stop()
                from ..providers.ai_providers import AIProviderError
                raise AIProviderError('已停止。', category='cancelled')
            if self.process.poll() is not None:
                break
            if self._answers(port):
                return ''
            time.sleep(0.2)
        self._stop()
        return _last_error(log)

    def _answers(self, port) -> bool:
        import http.client
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
        try:
            connection.request('GET', '/health')
            return connection.getresponse().status == 200
        except OSError:
            return False
        finally:
            connection.close()

    def stop(self) -> None:
        with self.lock:
            self._stop()

    def _stop(self) -> None:
        from ..system.processes import stop_process_tree
        process, self.process, self.path = self.process, None, None
        if process is not None:
            stop_process_tree(process)


def _last_error(log: Path) -> str:
    """The last line the server marked as an error, without its clock."""
    try:
        rows = log.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        rows = []
    errors = [match.group(1) for match in (re.match(r'[\d.]+ E (.*)', row) for row in rows) if match]
    return (errors[-1].strip() if errors else '模型程序中途退出')[:300]


SERVER = _Server()


class LocalTranslator:
    """What ``translate()`` expects of a provider; the server starts with the first request."""
    provider_id = 'local'

    def __init__(self, choice: Chosen):
        self._choice = choice
        self._client = None
        self.model = choice.path.stem if is_hymt(choice.path.stem) else 'Hy-MT ' + choice.path.stem

    def concurrent_client(self):
        return LocalTranslator(self._choice)

    def invocation_trace(self):
        return self._client.invocation_trace() if self._client is not None else {}

    @wanted('translation')
    def start(self, cancel_check=None) -> None:
        SERVER.ensure(self._choice.path, cancel_check)

    @wanted('translation')
    def complete(self, messages, **kwargs):
        from ..providers import llm_config
        from ..providers.ai_providers import provider_for_stage
        base, key = SERVER.ensure(self._choice.path, kwargs.get('cancel_check'))
        profile = dict(provider='custom', base_url=base, model=self.model, api_key=key,
                       protocol='openai_compatible_chat', transport='openai_compatible')
        self._client = provider_for_stage({'switches': {}, 'models': {
            llm_config.ACTIVE_SERVICE_KEY: 'custom', llm_config.PROFILES_KEY: {'custom': profile},
            **{'polish_' + name: value for name, value in profile.items()}}}, 'polish')
        return self._client.complete(messages, **kwargs)


def translation_provider(settings, *, engine_identity='', **options):
    """Who translates: Hy-MT3 on this computer when it was chosen, otherwise the AI text service."""
    from ..providers.ai_providers import provider_for_stage
    identity, choice = selection()
    if (engine_identity and engine_identity != identity) or identity == 'local-missing':
        raise LocalServiceError('翻译引擎已更换或不可用，请重新选择后再翻译。')
    return LocalTranslator(choice) if choice is not None else provider_for_stage(settings, 'polish', **options)
