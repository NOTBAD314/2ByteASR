# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import os
import shutil

from PyInstaller.utils.hooks import collect_data_files


ROOT = Path(SPECPATH).resolve().parent
NODE = ROOT / 'tools/node/node.exe'
if not NODE.is_file():
    raise RuntimeError("The application-owned tools/node/node.exe is required to build the renderer")

datas = []
build_metadata = Path(
    os.environ.get("TWOBYTEASR_BUILD_METADATA", ROOT / "build" / "2byteasr_build.json")
)
if not build_metadata.is_file():
    raise RuntimeError(f"Build identity metadata is missing: {build_metadata}")
datas.append((str(build_metadata), "."))
for source, destination in (
    ("assets", "assets"),
    ("docs/design/caption-preferences.json", "docs/design"),
    ("lexicons", "lexicons"),
    ("renderer", "renderer"),
    ("scripts", "scripts"),
    ("third_party", "third_party"),
    ("tools/ffmpeg", "tools/ffmpeg"),
    ("tools/mpv", "tools/mpv"),
    ("tools/gimp-3.2.6", "tools/gimp-3.2.6"),
):
    path = ROOT / source
    if path.exists():
        datas.append((str(path), destination))

for filename in (
    "2byteasr_settings.json",
    "2byteasr_version.json",
    "dependencies.lock.json",
    "game_profiles.json",
    "glossary.txt",
    "requirements-main.txt",
    # 2026-09-19: asr_api_worker.py runs under the external .venv-main python
    # and imports the repo-root facade module directly; without this copy the
    # frozen API-primary path dies with "No module named 'subtitle_core'".
    "subtitle_core.py",
    "moss_worker.py",
    "firered_llm_worker.py",
    "firered_aed_worker.py",
    "firered_vad_worker.py",
    "asr_api_worker.py",
    "qwen_asr_worker.py",
    "sensevoice_worker.py",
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
for _source_file in sorted((ROOT / "twobyteasr").glob("*.py")):
    datas.append((str(_source_file), "twobyteasr"))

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
for _asr_worker in (ROOT / "firered_aed_worker.py", ROOT / "firered_vad_worker.py", ROOT / "qwen_asr_worker.py", ROOT / "sensevoice_worker.py", ROOT / "asr_api_worker.py"):
    if _asr_worker.is_file():
        datas.append((str(_asr_worker), "."))
        datas.append((str(_asr_worker), "workers"))

datas += collect_data_files("qtawesome")
# Optional, isolated acceptance-only WASAPI loopback recorder.
import importlib.util
if importlib.util.find_spec('soundcard') is not None:
    datas += collect_data_files('soundcard')
binaries = [(str(Path(NODE).resolve()), "tools/node")]

excluded_modules = [
    # Photopea was the sole QtWebEngine consumer. Subtitle HTML rendering uses
    # the separately shipped Remotion/Chromium route, which is unchanged.
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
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
]

a = Analysis(
    [str(ROOT / "quick_start.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["PySide6.QtNetwork", "PIL.Image", "qtawesome", "oss2", "oss2.defaults", "crcmod"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excluded_modules,
    noarchive=False,
    optimize=1,
)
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
    icon=str(ROOT / "assets" / "app_icon.ico"),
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
