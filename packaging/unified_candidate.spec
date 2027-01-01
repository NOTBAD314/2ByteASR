# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import os
import hashlib
import shutil
import json
import sys

from PyInstaller.utils.hooks import collect_data_files


ROOT = Path(SPECPATH).resolve().parent
NODE = ROOT / 'tools/node/node.exe'
if not NODE.is_file():
    raise RuntimeError("The application-owned tools/node/node.exe is required to build the renderer")

# A pinned native extension still needs its Python loader and Tcl scripts.
# Probe before Analysis so a dev environment cannot silently drop features.
_predecessor = os.environ.get('TWOBYTEASR_PIN_PACKAGE_ROOT')
if _predecessor:
    _previous = Path(_predecessor)
    if (_previous/'cv2/__init__.py').is_file():
        import cv2
        import numpy
        import numpy.core.multiarray
        from importlib.metadata import distribution
        _opencv_dist = distribution('opencv-python-headless')
        if not all(_opencv_dist.read_text(name) for name in ('LICENSE.txt', 'LICENSE-3RD-PARTY.txt')):
            raise RuntimeError('OpenCV license inputs are missing')
        if cv2.cvtColor(numpy.zeros((2, 3, 3), dtype='u1'), cv2.COLOR_RGB2GRAY).shape != (2, 3):
            raise RuntimeError('OpenCV loader failed its pixel check')
    if (_previous/'_tkinter.pyd').is_file():
        import tkinter
        import tkinter.messagebox
        from PyInstaller.utils.hooks.tcl_tk import tcltk_info
        tkinter.Tcl().eval('info patchlevel')
        if not tcltk_info.available:
            raise RuntimeError('PyInstaller cannot collect the predecessor Tcl/Tk runtime')

datas = collect_data_files("certifi")
build_metadata = Path(
    os.environ.get("TWOBYTEASR_BUILD_METADATA", ROOT / "build" / "2byteasr_build.json")
)
if not build_metadata.is_file():
    raise RuntimeError(f"Build identity metadata is missing: {build_metadata}")
datas.append((str(build_metadata), "."))
# Keep the pinned browser font contract with the exact distributed source.
datas.append((str(ROOT / 'packaging/renderer_fonts.json'), 'packaging'))
# Public bundles always ship factory defaults, never this machine's settings.
sys.path.insert(0, str(ROOT))
from twobyteasr.storage.settings import DEFAULT_SETTINGS
from twobyteasr.diagnostics.build_identity import is_current_delivery_file
from scripts.build_unified_candidate import defaults_path
defaults_dir = defaults_path(ROOT, Path(os.environ['TWOBYTE_UNIFIED_HOME']))
defaults_dir.mkdir(parents=True, exist_ok=True)
_defaults_file = defaults_dir / '2byteasr_settings.json'
_defaults_text = json.dumps(DEFAULT_SETTINGS, ensure_ascii=False, indent=2)
if not _defaults_file.is_file() or _defaults_file.read_text(encoding='utf-8') != _defaults_text:
    _defaults_file.write_text(_defaults_text, encoding='utf-8')
datas.append((str(defaults_dir / '2byteasr_settings.json'), '.'))
if os.environ.get('TWOBYTEASR_QA_BUILD') == '1':
    marker = defaults_dir / '2byteasr-qa-profile.marker'
    marker.write_text('Isolated QA build: uses install/tmp/qa-profile.\n', encoding='utf-8')
    datas.append((str(marker), '.'))
for source, destination in (
    ("assets", "assets"),
    ("licenses", "licenses"),
    ("docs/design/caption-preferences.json", "docs/design"),
    # In-app 「申请与设置 API」 guides (2026-10-13); same files as the repo docs.
    ("docs/api-setup", "docs/api-setup"),
    ("lexicons", "lexicons"),
    ("renderer", "renderer"),
    ("scripts", "scripts"),
    ("third_party", "third_party"),
    ("tools/ffmpeg", "tools/ffmpeg"),
    ("tools/yt-dlp", "tools/yt-dlp"),
    ("tools/mpv", "tools/mpv"),
    ("tools/diagnostics", "tools/diagnostics"),
    # mpv's fallback Vulkan loader (2026-10-17). Installed outside tools/ so it
    # belongs to the 主程序 update component: older installs reject a tools/
    # path inside the app archive, and tools/ itself would re-download ~211 MB.
    ("tools/vulkan-loader", "third_party/vulkan-loader"),
):
    path = ROOT / source
    if path.exists():
        if source in {"scripts", "third_party"}:
            # Also enforce retirement if a builder still has old source files.
            for retained in sorted(path.rglob('*')):
                if retained.is_file() and is_current_delivery_file(retained.relative_to(ROOT).as_posix()):
                    datas.append((str(retained), retained.parent.relative_to(ROOT).as_posix()))
        else:
            datas.append((str(path), destination))

# Only locally present wheels with published upstream checksums are bundled.
# The manifest is part of the source/build identity and verified again at use.
_wheel_manifest = ROOT / 'packaging' / 'model_wheels.json'
if _wheel_manifest.is_file():
    import hashlib
    _wheel_contract = json.loads(_wheel_manifest.read_text(encoding='utf8'))
    datas.append((str(_wheel_manifest), 'wheels'))
    for _item in _wheel_contract['wheels']:
        _wheel = ROOT / 'wheels' / _item['file']
        if hashlib.sha256(_wheel.read_bytes()).hexdigest() != _item['sha256']:
            raise RuntimeError('Bundled wheel checksum mismatch: '+str(_wheel))
        datas.append((str(_wheel), 'wheels'))

for filename in (
    "LICENSE",
    "PROJECT_LICENSE.md",
    "SOURCE_DELIVERY.md",
    "BUILD_FROM_SOURCE.md",
    "CONTRIBUTING.md",
    "THIRD_PARTY_NOTICES.md",
    "CHANGELOG.md",
    "2byteasr_version.json",
    "dependencies.lock.json",
    "game_profiles.json",
    "glossary.txt",
    "requirements-main.txt",
    # 2026-09-19: asr_api_worker.py runs under the external .venv-main python
    # and imports the repo-root facade module directly; without this copy the
    # frozen API-primary path dies with "No module named 'subtitle_core'".
    "subtitle_core.py",
    "moss_worker.py", "canary_asr_worker.py",
    "firered_llm_worker.py",
    "firered_aed_worker.py",
    "firered_vad_worker.py",
    "qwen_asr_worker.py",
    "qwen_aligner_worker.py",
    "mfa_aligner_worker.py",
    "glm_asr_worker.py",
    "cohere_asr_worker.py",
    "sensevoice_worker.py",
    "asr_api_worker.py",
    "extract_target_speaker.py",
    "speaker_embed_worker.py",
    "register_host_voiceprint.py",
):
    path = ROOT / filename
    if path.is_file():
        datas.append((str(path), "."))

# Standalone stdlib-only probe: external role venvs run it directly because
# they cannot import frozen twobyteasr.* modules from the exe archive.
# NOTE: the datas destination must be the DIST ROOT directory (".").
# A filename destination makes PyInstaller create a DIRECTORY named
# environment_probe.py/ and the runtime probe locator then sees no file.
_probe_source = ROOT / "twobyteasr" / "environment_probe.py"
if _probe_source.is_file():
    datas.append((str(_probe_source), "."))

# P8C-R3.1: the role workers (moss_worker.py / firered_llm_worker.py) run in
# EXTERNAL venv pythons and import twobyteasr.model_integrity (stdlib-only
# chain). Ship the package as real sources so those imports resolve from the
# install root; the frozen GUI itself keeps using the compiled archive.
# 2026-10-15: the package has feature subfolders (twobyteasr/<feature>/),
# and those imports follow them (e.g. runtime_paths -> local_models), so the
# whole tree is copied with its folder structure.
for _source_file in sorted((ROOT / "twobyteasr").rglob("*.py")):
    if "__pycache__" in _source_file.parts:
        continue
    _relative = _source_file.relative_to(ROOT)
    if is_current_delivery_file(_relative.as_posix()):
        datas.append((str(_source_file), _relative.parent.as_posix()))
# Both the Python projection and Rust worker use this field classification table.
datas.append((str(ROOT / "twobyteasr/projects/project_fields.json"), "twobyteasr/projects"))
# The external recognition worker verifies the WAV before decoding.
datas.append((str(ROOT / "twobyteasr/app/pairing_sample.wav"), "twobyteasr/app"))
# UI translation catalogs, read by twobyteasr.i18n next to its own module.
for _locale_file in sorted((ROOT / "twobyteasr" / "locales").glob("*.json")):
    datas.append((str(_locale_file), "twobyteasr/locales"))

# P8C-R3.1: pyd-free copy of the MOSS worker for the packaged runtime. The
# install root carries the GUI's cp310 .pyd files; a 3.12 role venv running
# a script from that directory resolves stdlib extensions from it and dies
# with "Module use of python310.dll conflicts". The workers/ subdirectory
# keeps the isolated worker clear of those files.
_moss_worker_source = ROOT / "moss_worker.py"
if _moss_worker_source.is_file():
    datas.append((str(_moss_worker_source), "workers"))

# P8C-R3.1: ECAPA speaker embeddings must run inside the main runtime venv
# (the frozen GUI has no torch). Same workers/ pyd-free layout.
_speaker_embed_worker = ROOT / "speaker_embed_worker.py"
if _speaker_embed_worker.is_file():
    datas.append((str(_speaker_embed_worker), "workers"))

# P9A-R7: real local FireRed-AED and Qwen3-ASR launchers.  Keep copies in the
# pyd-free workers directory as well as the install root because packaged
# startup resolves their paths from both locations across older bundles.
for _asr_worker in (ROOT / "firered_aed_worker.py", ROOT / "firered_vad_worker.py", ROOT / "qwen_asr_worker.py", ROOT / "qwen_aligner_worker.py", ROOT / "mfa_aligner_worker.py", ROOT / "cohere_asr_worker.py", ROOT / "sensevoice_worker.py", ROOT / "asr_api_worker.py"):
    if _asr_worker.is_file():
        datas.append((str(_asr_worker), "."))
        datas.append((str(_asr_worker), "workers"))

datas += collect_data_files("qtawesome")
# Optional, isolated acceptance-only WASAPI loopback recorder.
import importlib.util
if importlib.util.find_spec('soundcard') is not None:
    datas += collect_data_files('soundcard')
binaries = [(str(Path(NODE).resolve()), "tools/node")]
# 3D compositing engine (native/twobyte_engine, scripts/build_native_engine.py): ship the built
# module when it is there; gpu_engine looks in <bundle>/native and the app draws flat without it.
for _engine in sorted((ROOT / 'native' / 'twobyte_engine' / 'artifacts').glob('twobyte_gpu*.pyd')):
    binaries.append((str(_engine), 'native'))
_subsearch = ROOT / 'native' / 'subtitle_search' / 'artifacts' / 'subsearch.exe'
if _subsearch.is_file():
    binaries.append((str(_subsearch), 'native'))

excluded_modules = [
    # Photopea was the sole QtWebEngine consumer. Subtitle HTML rendering uses
    # the separately shipped Remotion/Chromium route, which is unchanged.
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    # qtpy imports this compatibility alias under suppress(ImportError).
    # No application consumer; the isolated frozen payload was verified without it.
    "qtpy.QtDataVisualization", "PySide6.QtDataVisualization",
    "accelerate",
    "funasr",
    "gradio",
    "librosa",
    "modelscope",
    "numba",
    "pandas",
    "qwen_asr",
    "scipy",
    "sklearn",
    "speechbrain",
    "torch",
    "torchaudio",
    "transformers",
    # PyInstaller's analysis adds this automatically; list it explicitly so
    # the next run can reuse the identical completed Analysis exclusions.
    "__main__",
]

# Local MCP server (2026-10-12): ``2ByteASR.exe --mcp-stdio`` imports the
# official SDK lazily; its protocol-version modules load by name.
from PyInstaller.utils.hooks import collect_submodules
_mcp_hidden = (collect_submodules("mcp", filter=lambda name: not name.startswith(("mcp.cli", "mcp.server.fastmcp")))
               + collect_submodules("mcp_types"))

# The standalone CPU library is built from the stage's locked source by
# build_release. Never silently ship an old DLL from a pinned daily.
_core = ROOT / "native" / "tubai_core" / "artifacts" / "tubai_core.dll"
_core_meta = _core.with_suffix(".json")
_core_info = json.loads(_core_meta.read_bytes())
_core_source = hashlib.sha256(b"\0".join((_core.parents[1]/n).read_bytes() for n in
                                      ("Cargo.toml","Cargo.lock","src/lib.rs"))).hexdigest()
if (_core_info.get("source_sha256") != _core_source or _core_info.get("profile") != "release" or _core_info.get("abi") != 0x10001
        or hashlib.sha256(_core.read_bytes()).hexdigest() != _core_info.get("sha256")):
    raise RuntimeError("Rebuild native/tubai_core with scripts/build_tubai_core.py")
binaries.append((str(_core), "native"))
datas.append((str(_core_meta), "native"))

datas.append((str(ROOT / "native/subtitle_search/.cargo/config.toml"), "native/subtitle_search/.cargo"))
datas.append((str(ROOT / "native/subtitle_search/Cargo.lock"), "native/subtitle_search"))
datas.append((str(ROOT / "native/subtitle_search/Cargo.toml"), "native/subtitle_search"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-bench/Cargo.toml"), "native/subtitle_search/crates/ss-bench"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-bench/src/backends.rs"), "native/subtitle_search/crates/ss-bench/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-bench/src/corpus.rs"), "native/subtitle_search/crates/ss-bench/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-bench/src/engine.rs"), "native/subtitle_search/crates/ss-bench/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-bench/src/main.rs"), "native/subtitle_search/crates/ss-bench/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-cli/Cargo.toml"), "native/subtitle_search/crates/ss-cli"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-cli/src/main.rs"), "native/subtitle_search/crates/ss-cli/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-cli/src/service.rs"), "native/subtitle_search/crates/ss-cli/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-cli/src/show.rs"), "native/subtitle_search/crates/ss-cli/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-cli/tests/cli.rs"), "native/subtitle_search/crates/ss-cli/tests"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/Cargo.toml"), "native/subtitle_search/crates/ss-core"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/data/everyday.txt"), "native/subtitle_search/crates/ss-core/data"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/data/fold.txt"), "native/subtitle_search/crates/ss-core/data"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/data/pinyin.txt"), "native/subtitle_search/crates/ss-core/data"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/engine.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/exec.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/find.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/fold.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/index.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/lib.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/nl.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/number.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/pattern.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/pinyin.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/postings.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/query.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/replace.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/service.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/store.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/src/terms.rs"), "native/subtitle_search/crates/ss-core/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/tests/model.rs"), "native/subtitle_search/crates/ss-core/tests"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/tests/replace.rs"), "native/subtitle_search/crates/ss-core/tests"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-core/tests/versions.rs"), "native/subtitle_search/crates/ss-core/tests"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-files/Cargo.toml"), "native/subtitle_search/crates/ss-files"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-files/src/glossary.rs"), "native/subtitle_search/crates/ss-files/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-files/src/lib.rs"), "native/subtitle_search/crates/ss-files/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-files/src/project.rs"), "native/subtitle_search/crates/ss-files/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-files/src/subtitles.rs"), "native/subtitle_search/crates/ss-files/src"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-files/tests/scenarios.rs"), "native/subtitle_search/crates/ss-files/tests"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-wasm/Cargo.toml"), "native/subtitle_search/crates/ss-wasm"))
datas.append((str(ROOT / "native/subtitle_search/crates/ss-wasm/src/lib.rs"), "native/subtitle_search/crates/ss-wasm/src"))
datas.append((str(ROOT / "moss_firered_pipeline.py"), "."))
datas.append((str(ROOT / "mlx_worker.py"), "."))
datas.append((str(ROOT / "native/tb_tempo/src/lib.rs"), "native/tb_tempo/src"))
datas.append((str(ROOT / "twobyteasr/media/understanding/navigator.html"), "twobyteasr/media/understanding"))
datas.append((str(ROOT / "native/tb_tempo/artifacts/tb_tempo.dll"), "native/tb_tempo/artifacts"))
datas.append((str(ROOT / "native/tb_tempo/artifacts/tb_tempo.json"), "native/tb_tempo/artifacts"))
datas.append((str(ROOT / "native/libtwobyte_cut_plan.rlib"), "native"))
datas.append((str(ROOT / "native/tubai-proxy.exe"), "native"))
datas.append((str(ROOT / "native/twobyte_timeline.dll"), "native"))
datas.append((str(ROOT / "native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd"), "native/tb_timeline_canvas/artifacts"))
datas.append((str(ROOT / "native/tb_playback.pyd"), "native"))
datas.append((str(ROOT / "tb_caption_fx.pyd"), "."))
datas.append((str(ROOT / "native/tb_media_runtime.dll"), "native"))
datas.append((str(ROOT / "native/tb_hevc_worker.exe"), "native"))
datas.append((str(ROOT / "native/tb_media_export.exe"), "native"))
from twobyteasr.diagnostics.build_identity import _is_source_file
for folder in [ROOT / 'native', *ROOT.glob('rust-*')]:
    for src in folder.rglob('*'):
        rel = src.relative_to(ROOT)
        if src.is_file() and _is_source_file(rel.as_posix()):
            datas.append((str(src), rel.parent.as_posix()))
for src in (ROOT / 'twobyteasr' / 'exports').glob('*.cu'):
    datas.append((str(src), 'twobyteasr/exports'))
datas.append((str(ROOT / "native/twobyte-document.exe"), "native"))
datas.append((str(ROOT / "cv2"), "cv2"))
datas.append((str(ROOT / "rust-render/snapshot.py"), "rust-render"))
a = Analysis(
    [str(ROOT / "quick_start.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["regex", "regex._regex", "twobyteasr.acceptance.w19_daily_audit", "twobyteasr.acceptance.turbo_export_audit", "twobyteasr.acceptance.n15_product_audit", "twobyteasr.acceptance.n15_workspace_audit", "twobyteasr.acceptance.n15_review_audit", "tkinter", "tkinter.messagebox", "PySide6.QtNetwork", "PIL.Image", "PIL.GifImagePlugin", "PIL.PngImagePlugin", "sqlite3", "qtawesome", "oss2", "oss2.defaults", "crcmod", *_mcp_hidden],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(ROOT / "packaging/rust_hook.py")],
    excludes=excluded_modules,
    noarchive=False,
    optimize=1,
)
# Expanded directory inputs must not leak developer Git metadata, generated
# previews, logs, or user projects. Chromium under node_modules is retained.
def distributable(entry):
    target = Path(entry[0])
    parts = {part.lower() for part in target.parts}
    if parts & {'.git', '__pycache__', '.pytest_cache', '.mimosa', '.cache', 'tmp', 'logs', 'reports'}:
        return False
    if target.suffix.lower() in {'.pyc', '.pyo', '.log', '.2byteproj', '.2byteasr'}:
        return False
    if target.name.lower() in {'secrets.json', 'secrets.dat', '.env'}:
        return False
    return True

a.datas = [entry for entry in a.datas if distributable(entry)]
# Only jieba reaches pkg_resources, and it reads its dictionary through the loader's own get_data(). These two
# start-up hooks loaded all of setuptools before quick_start.py on every start, helper processes included.
a.scripts = [entry for entry in a.scripts if entry[0] not in {"pyi_rth_pkgres", "pyi_rth_setuptools"}]
# Keep the independent executable and its private dependencies together.
# PyInstaller's Analysis would otherwise scan these binaries as dependencies
# of the GUI and place a second OpenBLAS DLL in its global load directory.
sys.path.insert(0, str(ROOT))
from twobyteasr.local_models.haas_runtime import BUNDLED_CPU_FILES, CRT_FILES, verify_bundled_cpu
_crispasr_root = verify_bundled_cpu(ROOT)
for _name in {**BUNDLED_CPU_FILES, **CRT_FILES}:
    _file = _crispasr_root / _name
    a.datas.append((_file.relative_to(ROOT).as_posix(), str(_file), 'DATA'))
# QtGui's hook sweeps platforminputcontexts, including an unused GPL-only
# virtual keyboard. Keep Windows native IME and every other Qt plugin intact.
# These four precise files were absent in the independently verified payload copy.
_unused_qt_binaries = {
    "PySide6/QtDataVisualization.pyd",
    "PySide6/Qt6DataVisualization.dll",
    "PySide6/Qt6VirtualKeyboard.dll",
    "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
}
a.binaries = [entry for entry in a.binaries
              if Path(entry[0]).as_posix() not in _unused_qt_binaries]
# A local daily may retain validated native/Tcl bytes while rebuilding its
# Python/archive and external scripts. Pin before COLLECT, never splice DLLs
# into the frozen output afterwards. Every selected file must already exist.
_pin_root = os.environ.get('TWOBYTEASR_PIN_PACKAGE_ROOT')
if _pin_root:
    _pin_root = Path(_pin_root).resolve()
    _data_sources = {Path(dest).as_posix(): Path(path) for dest, path, _ in a.datas}
    for marker in _pin_root.glob('*.dist-info/REQUESTED'):
        relative = marker.relative_to(_pin_root).as_posix()
        metadata = marker.with_name('METADATA')
        current = _data_sources.get(metadata.relative_to(_pin_root).as_posix())
        if (relative not in _data_sources and marker.stat().st_size == 0 and current
                and metadata.is_file() and metadata.read_bytes() == current.read_bytes()):
            a.datas.append((relative, str(marker), 'DATA'))

    def pinned_entry(entry):
        # The 3D engine module is native code built from this commit (scripts/build_native_engine.py).
        # The baseline only holds an older build of it, so it always ships as built, never pinned.
        if Path(entry[0]).as_posix().startswith(('native/twobyte_gpu', 'native/subsearch')) or Path(entry[0]).as_posix().startswith('native/tubai_core.'):
            return entry
        previous = _pin_root / entry[0]
        if not previous.is_file():
            # The timing journal now uses the pre-existing Windows orjson
            # 3.11.9 wheel. Check the exact native bytes before COLLECT.
            if (entry[0].replace('\\','/') == 'orjson/orjson.cp310-win_amd64.pyd'
                    and hashlib.sha256(Path(entry[1]).read_bytes()).hexdigest()
                    == 'd73df7bc311f6dfbf613446830dd76ed2cf2da79269296b7ed9a4cabc404e2af'):
                return entry
            raise RuntimeError('Baseline package lacks build dependency: '+entry[0])
        return (entry[0], str(previous), *entry[2:])
    a.binaries = [pinned_entry(entry) for entry in a.binaries]
    a.datas = [pinned_entry(entry) if (entry[0].replace('\\', '/').startswith(('_tcl_data/', '_tk_data/'))
               or entry[0] == 'base_library.zip') else entry for entry in a.datas]
    # Source-only snapshots omit unmodified images and API-guide assets.
    # Retain the verified predecessor's resources before collection too.
    _known = {entry[0].replace('\\', '/') for entry in a.binaries + a.datas}
    for _resource_folder in ('assets', 'docs', 'licenses/python', '_tcl_data', '_tk_data', 'tcl8',
                             'renderer/prebuilt-export', 'renderer/public/fonts', 'third_party'):
        for _resource in sorted((_pin_root / _resource_folder).rglob('*')):
            if not _resource.is_file():
                continue
            _relative = _resource.relative_to(_pin_root)
            if _resource.suffix.lower() in {'.pyc', '.pyo'} or any(
                    part in {'.git', '__pycache__', '.pytest_cache', '.cache'} for part in _relative.parts):
                continue
            _destination = _relative.as_posix()
            if _destination not in _known:
                if _resource.suffix.lower() in {'.dll', '.pyd'}:
                    a.binaries.append((_destination, str(_resource), 'BINARY'))
                else:
                    a.datas.append((_destination, str(_resource), 'DATA'))
                _known.add(_destination)
    _retained_native = ['_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll']
    if build_metadata.resolve().is_relative_to(ROOT.resolve()):
        _retained_native.append('2ByteASRUpdater.exe')
    # The release pipeline compiles the updater from the staged sources.
    for _retained_name in _retained_native:
        _retained_file = _pin_root / _retained_name
        if _retained_name not in _known and _retained_file.is_file():
            a.binaries.append((_retained_name, str(_retained_file), 'BINARY'))
            _known.add(_retained_name)
    # Analysis can omit compatibility/OpenSSL libraries on a newer build
    # machine even though the validated daily includes them for other hosts.
    # Preserve the complete pinned DLL/PYD set before COLLECT, including
    # dependencies not selected by this machine's import analysis.
    for _native_input in sorted(_pin_root.rglob('*')):
        if not _native_input.is_file() or _native_input.suffix.lower() not in {'.dll', '.pyd'}:
            continue
        if any(part.lower() in {'rc1-data', 'tmp', 'runtimes', 'models', 'cache', 'logs'}
               for part in _native_input.relative_to(_pin_root).parts):
            continue
        _native_destination = _native_input.relative_to(_pin_root).as_posix()
        if _native_destination not in _known:
            a.binaries.append((_native_destination, str(_native_input), 'BINARY'))
            _known.add(_native_destination)
    # Finalize provenance after a valid Analysis cache is reused; changing
    # only build identity must not force analysis of unchanged Python code.
    from twobyteasr.diagnostics.build_identity import source_snapshot_sha256, write_build_metadata
    if build_metadata.resolve().is_relative_to(ROOT.resolve()):
        write_build_metadata(ROOT, build_metadata, channel=os.environ.get('TWOBYTEASR_BUILD_CHANNEL', ''))
    else:
        # Immutable release snapshots have a source-only Git index. Preserve
        # the producing checkout's identity after verifying every runtime byte.
        _origin = json.loads(build_metadata.read_text('utf8'))
        _actual_source = source_snapshot_sha256(ROOT)
        if _actual_source != (_origin.get('source_sha256'), _origin.get('source_file_count')):
            raise RuntimeError('Fixed snapshot differs from its build identity')
        if len(str(_origin.get('git_sha', ''))) != 40 or _origin.get('git_dirty'):
            raise RuntimeError('Fixed snapshot requires a clean producing commit')
    print('Validated native/Tcl inputs pinned before collection:', _pin_root)
# Pinning can reintroduce files. Filter loose DATA only after Analysis and
# before COLLECT, with the actual module list used to construct the PYZ.
from scripts.frozen_payload import omit_data
_compiled = {name for name, _source, kind in a.pure if kind.startswith("PYMODULE")}
a.datas = [entry for entry in a.datas if not omit_data(entry[0], _compiled)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="2ByteASR",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str((_pin_root if _pin_root else ROOT) / "assets" / "app_icon.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
    contents_directory=".",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="2ByteASR",
)
