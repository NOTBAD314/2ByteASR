"""Inherited configuration boundary for source, spawn and frozen audits.

``TWOBYTEASR_TEST_ROOT`` chooses the folder. Without it, only the program itself
(the exe, its entry files and workers, everything they start) and the build and
install tools below open the operator's settings, projects and 兔白's memory:
pytest, scripts, ``python -c`` and a script on stdin get a folder of their own.
"""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
import re
import tempfile
import sys
import time

REAL_DATA = 'TWOBYTEASR_REAL_DATA'  # set for the program's children, or by hand for one deliberate run
# A new file next to quick_start is not automatically a trusted entry.
ENTRY_FILES = frozenset('''
    quick_start auto_asr subtitle_core moss_firered_pipeline extract_target_speaker register_host_voiceprint
    asr_api_worker canary_asr_worker cohere_asr_worker firered_aed_worker firered_llm_worker firered_vad_worker
    glm_asr_worker mfa_aligner_worker mlx_worker moss_worker qwen_aligner_worker qwen_asr_worker
    sensevoice_worker speaker_embed_worker
'''.split())


def _test_entry(parts):
    return any(part in ('acceptance', 'tests', 'conftest') or part.startswith('test_')
               or part.endswith('_test') for part in parts)


# Build, install and download tools: they need the real caches and git/uv/npm
# settings, and none of them opens a project, the settings or the memory.
TOOLS = frozenset('''
    baidu_netdisk_release build_browser_helper build_bunny_sound_bank build_mascot_atlases build_release
    build_tubai_core check_release_payload download_file_fast glossary_hub install_managed_backend
    install_mfa_runtime install_ocr_runtime install_see_through_runtime macos_binary_audit macos_build
    macos_build_wheels macos_doctor macos_install_media macos_package_dmg macos_prepare_model
    macos_prepare_runtime macos_verify_candidate maintain_development_storage mirror_models_to_modelscope
    prepare_lama_model prepare_puppet_pose_model prepare_sam2_model prepare_studio_audio_models
    rebuild_source_attachment release_pipeline release_signing resolve_download_sources run_deployment_step
    run_repository_download storage_inventory validate_managed_runtime validate_prepared_model
'''.split())


def program_process(argv=None, main_file=None, main_module=None, root=None) -> bool:
    """Whether this process is the program (or a build tool), not a test or a one-off script."""
    root = Path(root or Path(__file__).parents[1])
    if argv is None:
        argv = getattr(sys, 'argv', None) or ['']
        main = sys.modules.get('__main__')
        main_file = getattr(main, '__file__', None)
        main_module = getattr(getattr(main, '__spec__', None), 'name', None)
        if argv[0] == '-m':  # the module is still being located; Python 3.10 keeps the command line
            line = list(getattr(sys, 'orig_argv', ()))
            main_module = line[line.index('-m') + 1] if '-m' in line[:-1] else 'twobyteasr'
    if main_module:
        module = main_module.split('.')
        return module[0] == 'twobyteasr' and not _test_entry(module[1:])
    if argv[0] in ('', '-', '-c'):
        return False
    path = Path(main_file or argv[0]).resolve()
    root = root.resolve()
    if path.parent == root:
        return path.suffix in ('.py', '.pyw') and path.stem in ENTRY_FILES
    if path.parent == root / 'scripts':
        return path.stem in TOOLS
    package = root / 'twobyteasr'
    return path.is_relative_to(package) and not _test_entry(path.relative_to(package).with_suffix('').parts)


def _own_folder():
    """A fresh folder for a script that named none; the ones of earlier days are cleared."""
    import shutil
    base = Path(tempfile.gettempdir()) / '2ByteASR-scripts' / 'tmp'
    base.mkdir(parents=True, exist_ok=True)
    for old in base.iterdir():
        try:
            if time.time() - old.stat().st_mtime > 2 * 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix=time.strftime('%m%d-%H%M%S-'), dir=base))


def _keep_scripts_out():
    """Give a test or a script that named no folder its own, before any module reads a path."""
    if os.environ.get('TWOBYTEASR_TEST_ROOT'):
        os.environ.pop(REAL_DATA, None)
        return
    if getattr(sys, 'frozen', False) or os.environ.get(REAL_DATA) == '1' or program_process():
        if isolation_root() is None:
            os.environ[REAL_DATA] = '1'
        return
    real = real_local_app_data()
    named = os.environ.get('2BYTEASR_USER_DATA_ROOT', '').strip()
    chosen = named or os.environ.get('LOCALAPPDATA', '').strip()
    if chosen and (Path(chosen).resolve() != real if real is not None else named):
        # It redirected its data itself; its Qt settings would still be the registry's.
        global _settings_only
        _settings_only = Path(chosen).resolve()
        return
    root = _own_folder()
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(root)
    if sys.stderr is not None:
        print(f'2ByteASR: a script, not the program: its settings, projects and memory are in {root} '
              f'({REAL_DATA}=1 opens the real ones)', file=sys.stderr)


_settings_only = None


def _keep_icon_fonts_in_process():
    """Skip qtawesome's Windows-wide install only in isolated processes.

    Its bundled-font loader already uses addApplicationFontFromData. Keep
    the import lazy so headless workers do not load QtWidgets for this hook.
    """
    if os.name != "nt":
        return
    import importlib.abc

    def patch(module):
        def private_directory(self, fonts_directory, system_wide=False):
            return fonts_directory
        module.IconicFont._install_fonts = private_directory

    loaded = sys.modules.get("qtawesome.iconic_font")
    if loaded is not None:
        patch(loaded)
    if any(getattr(finder, "_twobyte_private_icon_fonts", False) for finder in sys.meta_path):
        return

    class PrivateFontLoader:
        def __init__(self, loader):
            self.loader = loader

        def __getattr__(self, name):
            return getattr(self.loader, name)

        def create_module(self, spec):
            create = getattr(self.loader, "create_module", None)
            return create(spec) if create is not None else None

        def exec_module(self, module):
            self.loader.exec_module(module)
            patch(module)

    class PrivateFontFinder(importlib.abc.MetaPathFinder):
        _twobyte_private_icon_fonts = True

        def find_spec(self, fullname, path, target=None):
            if fullname != "qtawesome.iconic_font":
                return None
            # Include PyInstaller's importer; PathFinder alone may miss PYZ.
            for finder in tuple(sys.meta_path):
                if finder is self or not hasattr(finder, "find_spec"):
                    continue
                spec = finder.find_spec(fullname, path, target)
                if spec is not None:
                    if spec.loader is not None:
                        spec.loader = PrivateFontLoader(spec.loader)
                    return spec
            return None

    sys.meta_path.insert(0, PrivateFontFinder())


def install_pytest_network_guard():
    """Give both pytest entries the same Python TCP loopback-only boundary.

    Qt networking and native subprocesses do not use these wrappers: this is
    not an OS firewall. They need explicit local fixtures; the separate real
    account-CLI guard remains in conftest.py. Ordinary application launches
    and authorized network audits do not call this function just because
    their data profile is isolated.
    """
    import ipaddress
    import socket

    def check(address):
        if not isinstance(address, tuple):
            return  # AF_UNIX paths are local strings/bytes, not IP tuples.
        host = address[0]
        if isinstance(host, bytes):
            host = host.decode("ascii", errors="replace")
        try:
            local = ipaddress.ip_address(str(host)).is_loopback
        except ValueError:
            local = str(host).lower() == "localhost"
        if not local:
            raise RuntimeError("Offline regression blocked external connection")

    def protect(method, *, socket_method):
        if getattr(method, "_twobyte_offline_guard", False):
            return method
        if socket_method:
            def guarded(sock, address, *args, **kwargs):
                check(address)
                return method(sock, address, *args, **kwargs)
        else:
            def guarded(address, *args, **kwargs):
                # Block external names before create_connection performs DNS.
                check(address)
                return method(address, *args, **kwargs)
        guarded._twobyte_offline_guard = True
        return guarded

    socket.socket.connect = protect(socket.socket.connect, socket_method=True)
    socket.socket.connect_ex = protect(socket.socket.connect_ex, socket_method=True)
    socket.create_connection = protect(socket.create_connection, socket_method=False)


def real_local_app_data() -> Path | None:
    """The account's LocalAppData from the shell, ignoring environment overrides."""
    if os.name != 'nt':
        return None
    # SHGetKnownFolderPath expands %USERPROFILE% from this process's (isolated)
    # environment, so read the already-expanded shell folder, then the profile.
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders') as key:
            value, _kind = winreg.QueryValueEx(key, 'Local AppData')
        if value and '%' not in value:
            return Path(value).resolve()
    except OSError:
        pass
    try:
        import ctypes
        from ctypes import wintypes
        token = wintypes.HANDLE()
        if not ctypes.windll.advapi32.OpenProcessToken(ctypes.windll.kernel32.GetCurrentProcess(), 0x0008,
                                                       ctypes.byref(token)):
            return None
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not ctypes.windll.userenv.GetUserProfileDirectoryW(token, buffer, ctypes.byref(size)):
                return None
            return (Path(buffer.value) / 'AppData' / 'Local').resolve()
        finally:
            ctypes.windll.kernel32.CloseHandle(token)
    except Exception:
        return None


def resolved_data_paths() -> dict[str, Path]:
    """Mutable data locations as the product resolves them in this process."""
    from . import runtime_paths
    paths = {'user_data_root': runtime_paths.user_data_root(), 'temp': Path(tempfile.gettempdir())}
    probes = (
        ('settings_root', 'twobyteasr.storage.settings', 'stable_settings_root'),
        ('project_library', 'twobyteasr.projects.studio_project', 'project_library_root'),
        ('studio_data', 'twobyteasr.projects.studio_project', 'studio_data_root'),
        ('recognition_history_index', 'twobyteasr.recognition.recognition_history', 'default_history_index_path'),
        ('reports', 'twobyteasr.recognition.reporting', '_default_report_root'),
        ('secrets', 'twobyteasr.providers.llm_config', 'secrets_path'),
        ('project_profiles', 'twobyteasr.recognition.recognition_profiles', 'project_profiles_path'),
        ('process_log', 'twobyteasr.diagnostics.process_diagnostics', 'process_log_path'),
        ('startup_trace', 'twobyteasr.diagnostics.startup_trace', '_trace_path'),
        ('runtime_root', 'twobyteasr.runtime_paths', 'managed_runtime_root'),
        ('listen_samples', 'twobyteasr.glossary.listen_samples', 'path_for_samples'),
    )
    import importlib
    for name, module_name, attr in probes:
        try:
            paths[name] = Path(getattr(importlib.import_module(module_name), attr)())
        except Exception as exc:  # a broken resolver is reported, not hidden
            paths[name] = Path(f'<unresolved {type(exc).__name__}>')
    reporting = sys.modules.get('twobyteasr.recognition.reporting')
    if reporting is not None:
        paths['reporting.REPORT_ROOT'] = Path(reporting.REPORT_ROOT)
    legacy = sys.modules.get('subtitle_core')
    for attr in ('LEARNED_TERMS_PATH', 'PROFILE_HISTORY_PATH', 'HOST_VOICEPRINT_DIR', 'RUN_LOG_ROOT', 'CACHE_ROOT'):
        if legacy is not None and getattr(legacy, attr, None):
            paths[f'subtitle_core.{attr}'] = Path(getattr(legacy, attr))
    for key in ('LOCALAPPDATA', 'APPDATA', '2BYTEASR_USER_DATA_ROOT', 'USERPROFILE', 'HF_HOME'):
        if os.environ.get(key):
            paths[f'env.{key}'] = Path(os.environ[key])
    return paths


def require_isolated_paths(label: str = '', *, emit=print) -> dict[str, Path]:
    """Print every resolved mutable path and abort if one is real user data.

    For audits and evidence scripts: call after setting TWOBYTEASR_TEST_ROOT
    and importing twobyteasr, before any product work. Read-only model or
    media inputs are not mutable data and are not listed here.
    """
    root = isolation_root()
    if root is None:
        raise SystemExit('ISOLATION ABORT: TWOBYTEASR_TEST_ROOT is not set')
    real = real_local_app_data()
    real_data = real / '2ByteASR' if real else None
    paths = resolved_data_paths()
    leaks = []
    for name, path in paths.items():
        text = str(path)
        if text.startswith('<unresolved'):
            emit(f'ISOLATION {label} {name}={text}')
            continue
        resolved = path.resolve()
        emit(f'ISOLATION {label} {name}={resolved}')
        if real_data is not None and (resolved == real_data or resolved.is_relative_to(real_data)
                                      or (name.startswith('env.') and resolved == real)):
            leaks.append(f'{name}={resolved}')
        elif not resolved.is_relative_to(root):
            leaks.append(f'{name}={resolved} (outside {root})')
    if leaks:
        raise SystemExit('ISOLATION ABORT: ' + '; '.join(leaks))
    return paths


def isolation_root():
    value = os.environ.get('TWOBYTEASR_TEST_ROOT', '')
    if not value and getattr(sys, 'frozen', False):
        install_root = Path(sys.executable).resolve().parent
        if (install_root / '2byteasr-qa-profile.marker').is_file():
            value = str(install_root / 'tmp' / 'qa-profile')
            os.environ['TWOBYTEASR_TEST_ROOT'] = value
    if not value:
        return None
    root = Path(value).resolve()
    if os.environ.get('TWOBYTEASR_PORTABLE_RC1') == '1':
        install = (Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
                   else Path(__file__).resolve().parents[1])
        if Path(value).is_absolute() and root == install / 'RC1-Data':
            return root
    if not Path(value).is_absolute() or 'tmp' not in (part.lower() for part in root.parts):
        raise ValueError('TWOBYTEASR_TEST_ROOT must be an absolute path within a tmp directory')
    return root


def install():
    _keep_scripts_out()
    root = isolation_root()
    if root is None:
        if _settings_only is not None:
            _isolate_settings(_settings_only)
        return
    _keep_icon_fonts_in_process()
    for folder in ('local', 'roaming', 'temp', 'config', 'qsettings'):
        (root / folder).mkdir(parents=True, exist_ok=True)
    os.environ.update(LOCALAPPDATA=str(root/'local'), APPDATA=str(root/'roaming'),
                      TEMP=str(root/'temp'), TMP=str(root/'temp'),
                      **{'2BYTEASR_USER_DATA_ROOT': str(root/'local')})
    tempfile.tempdir = str(root/'temp')
    # Do not discover the operator's Python/model caches via HOME or registry.
    for folder in ('profile', 'models', 'hf-cache', 'modelscope-cache', 'torch-cache'):
        (root / folder).mkdir(parents=True, exist_ok=True)
    configured_models = os.environ.get('2BYTEASR_MODEL_ROOT', '').strip()
    model_root = root/'models'
    if configured_models:
        candidate = Path(configured_models).expanduser().resolve()
        if candidate.is_relative_to(root):
            model_root = candidate
    model_root.mkdir(parents=True, exist_ok=True)
    # A runtime folder override outside the root would install or clean there.
    configured_runtimes = os.environ.get('2BYTEASR_RUNTIME_ROOT', '').strip()
    if configured_runtimes and not Path(configured_runtimes).expanduser().resolve().is_relative_to(root):
        os.environ.pop('2BYTEASR_RUNTIME_ROOT', None)
    os.environ.update(USERPROFILE=str(root/'profile'), HF_HOME=str(root/'hf-cache'),
                      MODELSCOPE_CACHE=str(root/'modelscope-cache'), TORCH_HOME=str(root/'torch-cache'),
                      **{'2BYTEASR_MODEL_ROOT': str(model_root)})
    # SDKs often prefer their specific cache/token paths over HF_HOME. These
    # must be set before a spawned worker imports any Hub/Xet/Transformers code.
    os.environ.update(HOME=str(root/'profile'), XDG_CACHE_HOME=str(root/'xdg-cache'),
        HF_HUB_CACHE=str(root/'hf-cache/hub'), HUGGINGFACE_HUB_CACHE=str(root/'hf-cache/hub'),
        HF_XET_CACHE=str(root/'hf-cache/xet'), TRANSFORMERS_CACHE=str(root/'hf-cache/transformers'),
        HF_TOKEN_PATH=str(root/'hf-cache/absent-token'), NETRC=str(root/'profile/absent-netrc'),
        HF_HUB_DISABLE_IMPLICIT_TOKEN='1')
    for key in tuple(os.environ):
        if key.upper() in {'HF_TOKEN', 'HUGGING_FACE_HUB_TOKEN', 'MODELSCOPE_API_TOKEN'} or key.endswith(('_API_KEY', '_ACCESS_TOKEN', '_AUTH_TOKEN')):
            os.environ.pop(key, None)
    _isolate_settings(root)


def _isolate_settings(root):
    # A headless role can see the frozen app's incomplete PySide6 namespace
    # through its resource path even though its own venv has no Qt. Importing
    # that namespace aborts inside Shiboken, before an ImportError is possible.
    # Keep the data boundary now; patch QSettings only if Qt is actually used.
    QtCore = sys.modules.get('PySide6.QtCore')
    if QtCore is None:
        _defer_qsettings_isolation()
    else:
        _isolate_qsettings(QtCore, root)


def _defer_qsettings_isolation():
    import importlib.abc
    if any(getattr(finder, '_twobyte_qsettings_isolation', False) for finder in sys.meta_path):
        return

    class IsolatedQtLoader:
        def __init__(self, loader):
            self.loader = loader

        def __getattr__(self, name):
            return getattr(self.loader, name)

        def create_module(self, spec):
            create = getattr(self.loader, 'create_module', None)
            return create(spec) if create is not None else None

        def exec_module(self, module):
            self.loader.exec_module(module)
            root = isolation_root() or _settings_only
            if root is not None:
                _isolate_qsettings(module, root)

    class IsolatedQtFinder(importlib.abc.MetaPathFinder):
        _twobyte_qsettings_isolation = True

        def find_spec(self, fullname, path, target=None):
            if fullname != 'PySide6.QtCore':
                return None
            for finder in tuple(sys.meta_path):
                if finder is self or not hasattr(finder, 'find_spec'):
                    continue
                spec = finder.find_spec(fullname, path, target)
                if spec is not None:
                    if spec.loader is not None:
                        spec.loader = IsolatedQtLoader(spec.loader)
                    return spec
            return None

    sys.meta_path.insert(0, IsolatedQtFinder())


def _isolate_qsettings(QtCore, root):
    if getattr(QtCore.QSettings, '_twobyte_isolation_root', None) == root:
        return
    original = getattr(QtCore.QSettings, '_twobyte_original', QtCore.QSettings)

    class IsolatedSettings(original):
        _twobyte_isolated = True
        _twobyte_original = original
        _twobyte_isolation_root = root

        def __init__(self, *args, **kwargs):
            if len(args) >= 2 and isinstance(args[1], original.Format):
                path = Path(str(args[0])).resolve()
                if not path.is_relative_to(root):
                    digest = hashlib.sha256(str(path).encode()).hexdigest()[:20]
                    path = root/'qsettings'/f'explicit-{digest}.ini'
                super().__init__(str(path), original.IniFormat)
                return
            strings = [value for value in args if isinstance(value, str)]
            org = kwargs.get('organization') or (strings[0] if strings else QtCore.QCoreApplication.organizationName()) or 'default'
            app = kwargs.get('application') or (strings[1] if len(strings) > 1 else QtCore.QCoreApplication.applicationName()) or 'default'
            identity = f'{org}/{app}'
            label = re.sub(r'[^\w.-]', '_', identity)[:90]
            digest = hashlib.sha256(identity.encode()).hexdigest()[:10]
            super().__init__(str(root/'qsettings'/f'{label}-{digest}.ini'), original.IniFormat)
            self.setFallbacksEnabled(False)

    QtCore.QSettings = IsolatedSettings
