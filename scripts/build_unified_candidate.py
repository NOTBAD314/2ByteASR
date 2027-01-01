"""Build an isolated Studio onedir from a clean commit, with no installer or swap.

Run with scripts/unified_sandbox.py scripts/build_unified_candidate.py --tag rc7a.
Use --verify to recheck that exact payload, or --source for a local unfrozen trial.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from scripts import build_release as release
from scripts import studio_worker_identity as workers
from scripts.unified_candidate_entry import DEV, GPU, WORKER, directory
from twobyteasr.diagnostics import build_identity as identity

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]
BASE = ROOT / 'candidates/Studio-RC1'
INVENTORY = '6ce99d8e8dd37bd708bd64dbbbfffbccee704acf1aa87f8d9a0064a1b9a919b7'
SPEC = 'packaging/2byteasr_main.spec'
HOOK = 'from scripts.unified_candidate_entry import activate\nactivate()\n'
GUARD = """import os
try:
    from scripts.unified_candidate_entry import activate
    activate()
except BaseException:
    os._exit(79)
"""


def defaults_path(source, home):
    expected = source.parents[1] / 'tmp/rust7' / source.name
    path = home / 'frozen-defaults'
    if (source.parent.name != 'sources' or source.resolve() != source or home != expected
            or path.resolve() != path or not (home/f'roots-{os.getpid()}.json').is_file()):
        raise ValueError('Invalid defaults destination')
    return path


def candidate_spec(text, daily=False):
    """Use the production Analysis and quick_start; change only this build's inputs."""
    original = '''runtime_hooks=([str(ROOT / "scripts" / "rc1_runtime_hook.py")]
                   if os.environ.get("TWOBYTEASR_RC1_BUILD") == "1" else []),'''
    if text.count(original) != 1 or text.count('a = Analysis(') != 1:
        raise ValueError('Review changed production spec before building')
    default_line = "defaults_dir = ROOT / 'tmp' / 'frozen-defaults'"
    if text.count(default_line) != 1:
        raise ValueError('Review changed default settings path')
    text = text.replace(default_line,
        "from scripts.build_unified_candidate import defaults_path\n"
        "defaults_dir = defaults_path(ROOT, Path(os.environ['TWOBYTE_UNIFIED_HOME']))")
    if daily:
        if text.count('hiddenimports=[') != 1:
            raise ValueError('Review changed hidden imports')
        text = text.replace('hiddenimports=[', 'hiddenimports=["regex", "regex._regex", "twobyteasr.acceptance.w19_daily_audit", "twobyteasr.acceptance.turbo_export_audit", "twobyteasr.acceptance.n15_product_audit", "twobyteasr.acceptance.n15_workspace_audit", "twobyteasr.acceptance.n15_review_audit", ')
        prefix = "".join(f'datas.append((str(ROOT / "{path}"), "{Path(path).parent.as_posix()}"))\n'
                         for path in (*workers.SEARCH_SOURCES, "moss_firered_pipeline.py", "mlx_worker.py", workers.TEMPO_SOURCE, "twobyteasr/media/understanding/navigator.html", *map(workers.bundled, workers.TEMPO + workers.EXTRA)))
        # Ship the exact native inputs alongside the binaries for onedir verification.
        prefix += """from twobyteasr.diagnostics.build_identity import _is_source_file
for folder in [ROOT / 'native', *ROOT.glob('rust-*')]:
    for src in folder.rglob('*'):
        rel = src.relative_to(ROOT)
        if src.is_file() and _is_source_file(rel.as_posix()):
            datas.append((str(src), rel.parent.as_posix()))
for src in (ROOT / 'twobyteasr' / 'exports').glob('*.cu'):
    datas.append((str(src), 'twobyteasr/exports'))
"""
        text = text.replace('a = Analysis(', prefix + 'a = Analysis(')
    return text.replace(original, 'runtime_hooks=[str(ROOT / "packaging/rust_hook.py")],').replace(
        'a = Analysis(', f'''datas.append((str(ROOT / "native/{WORKER}"), "native"))
datas.append((str(ROOT / "cv2"), "cv2"))
datas.append((str(ROOT / "rust-render/snapshot.py"), "rust-render"))
a = Analysis(''')


DAILY_GUARD = '''import os
if os.environ.get("TWOBYTE_UNIFIED_HOME") or os.environ.get("TWOBYTEASR_RC1_AUDIT_ROOT"):
    try:
        import sys
        from pathlib import Path
        app = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(app))
        from scripts.studio_daily_entry import install_worker
        install_worker(app)
    except BaseException:
        os._exit(79)
'''


LOCKED_AT = '1.3.3'                        # the product version in the lock file of the reference dependencies


def _lock_digest(path):
    """The lock file apart from our own version number, which every release changes in its first two entries."""
    own = f'"version": "{json.loads(path.read_bytes())["version"]}"'.encode()
    return hashlib.sha256(path.read_bytes().replace(own, f'"version": "{LOCKED_AT}"'.encode(), 2)).hexdigest()


def dependencies():
    # Exact dependency allowlist. Never traverse a previous app's runtime data.
    inventory = BASE/'SHA256SUMS.txt'
    if release.digest(inventory) != INVENTORY:
        raise ValueError('Reference dependency list changed')
    records = {}
    for line in inventory.read_text('utf-8-sig').splitlines():
        sha, name = line.split('  ', 1)
        if name.startswith(('tools/', 'renderer/node_modules/', 'cv2/',
                            'licenses/python/opencv-python-headless-4.11.0.86/',
                            'third_party/vulkan-loader/', 'wheels/')):
            records[name] = sha
        if name == 'renderer/package-lock.json' and _lock_digest(TREE/name) != sha:
            raise ValueError('Renderer dependencies must be refreshed')
    wheels = json.loads((TREE/'packaging/model_wheels.json').read_bytes())['wheels']
    for item in wheels:
        if records.get('wheels/'+item['file']) != item['sha256']:
            raise ValueError('Model wheel mismatch: '+item['file'])
    return records


def copy_file(source, target, expected=None):
    if source.resolve() != source or not source.is_file():
        raise ValueError(f'Missing or redirected input: {source}')
    target.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(source, target)
    if expected and release.digest(target) != expected:
        raise ValueError(f'Input checksum mismatch: {source}')


def _daily_inputs(folder, info):
    if folder.resolve() != folder or not folder.is_relative_to(ROOT/'artifacts/studio-daily-native'):
        raise ValueError('Unrecognized daily native inputs')
    manifest = json.loads((folder/'native.json').read_bytes())
    tree = subprocess.check_output(['git', 'rev-parse','HEAD^{tree}'], cwd=TREE, timeout=15).decode().strip()
    if info['git_dirty'] or manifest['commit'] != info['git_sha'] or manifest['tree'] != tree:
        raise RuntimeError('Native inputs and clean source commit must match')
    workers.verify_roles(manifest['files'], manifest.get('workers',{}))
    for name in workers.NATIVE:
        if (folder/name).resolve() != folder/name or release.digest(folder/name) != manifest['files'][name]:
            raise ValueError('Changed native input: '+name)
    if workers.inspect(folder, info['git_sha'], tree) != manifest['workers']:
        raise ValueError('Daily worker provenance mismatch')
    tempo = json.loads((folder/'tb_tempo.json').read_bytes())
    if (tempo.get('abi') != 0x10001 or tempo.get('host') != 'x86_64-pc-windows-msvc'
            or tempo.get('source') != release.digest(TREE/workers.TEMPO_SOURCE)
            or tempo.get('binary') != manifest['files']['tb_tempo.dll']):
        raise ValueError('Tempo source, ABI or binary mismatch')
    return manifest


_BUNDLE_FONT_GAPS = (
    'public/fonts/MaShanZheng-Regular.woff2',
    'public/fonts/Orbitron-Variable.ttf',
    'public/fonts/Oxanium-Variable.ttf',
    'public/fonts/ZCOOLXiaoWei-Regular.woff2',
    'public/fonts/ZhiMangXing-Regular.woff2',
    'public/fonts/ZhuqueFangsong-Regular.woff2',
)


def check_search_inputs(stage, sources):
    listed = sorted(p.as_posix() for p in sources if p.as_posix().startswith('native/subtitle_search/'))
    if tuple(listed) != workers.SEARCH_SOURCES:
        raise ValueError("Search input inventory changed")
    for name in listed:
        src, received = TREE / name, stage / name
        if (src.resolve() != src or received.resolve() != received or not received.is_file()
                or release.digest(received) != release.digest(src)):
            raise ValueError("Missing or incorrect search input: " + name)


def complete_renderer_inputs(stage, home):
    """Fill only the six indexed duplicate fonts in a fresh private snapshot."""
    if (not home.is_absolute() or home.resolve() != home or home.parent != ROOT / 'tmp/rust7/runs'
            or not (home / f'roots-{os.getpid()}.json').is_file()
            or stage.parent != home / 'sources' or stage.resolve() != stage or not stage.is_dir()):
        raise ValueError("Renderer staging outside the private build snapshot")
    folder = stage / 'renderer/prebuilt-export'
    index = folder / 'bundle.json'
    if (index.resolve() != index or not index.is_file()
            or release.digest(index) != '348c12bd3f459d5e83bbfc70100504eb05df5229016c53d01d8ba99b9e8ee95d'):
        raise ValueError("Review changed prebuilt renderer index")
    data = json.loads(index.read_bytes())
    pending = []
    for name, digest in data['assets'].items():
        src = stage / 'renderer/public' / name
        if src.resolve() != src or not src.is_file() or release.digest(src) != digest:
            raise ValueError("Missing or incorrect renderer input: " + name)
    for name, digest in data['files'].items():
        dest = folder / name
        if dest.resolve() != dest or not dest.is_relative_to(folder):
            raise ValueError("Redirected renderer asset")
        if dest.exists():
            if not dest.is_file() or release.digest(dest) != digest:
                raise ValueError("Existing renderer entry differs: " + name)
            continue
        if name not in _BUNDLE_FONT_GAPS or data['assets'].get(name.removeprefix('public/')) != digest:
            raise ValueError("Unapproved renderer gap: " + name)
        src = stage / 'renderer' / name
        if src.resolve() != src or not dest.parent.is_dir():
            raise ValueError("Invalid font directory")
        pending.append((src, dest, digest))
    for src, dest, checksum in pending:
        with src.open('rb') as original, dest.open('xb') as duplicate:
            shutil.copyfileobj(original, duplicate)
        if release.digest(dest) != checksum:
            raise ValueError("Staged font checksum mismatch")
    return tuple(dest.relative_to(folder).as_posix() for _, dest, _ in pending)


def snapshot(stage, worker=None, daily=None, release_version=None):
    info = identity.create_build_metadata(TREE, channel='rust-studio-isolated')
    if daily:
        from importlib.metadata import version
        if version("regex") != "2026.7.19":
            raise ValueError("Batch editing requires the pinned regex extension")
        manifest = _daily_inputs(daily, info)
        info['build_channel'] = 'studio-2-daily-rc'
        if release_version:
            if info['app_version'] != release_version:
                raise RuntimeError('2byteasr_version.json says ' + info['app_version'])
            info['build_channel'] = 'release-' + release_version
        info['studio_tree'] = manifest['tree']
        info['studio_workers'] = manifest['workers']
        info['studio_core'] = {workers.bundled(name): sha for name,sha in manifest['files'].items()}
        for rel in ('twobyteasr/projects/project_fields.json', 'rust-render/snapshot.py',
                    workers.TEMPO_SOURCE, 'sensevoice_worker.py'):
            info['studio_core'][rel] = release.digest(TREE/rel)
    if len(info['git_sha']) != 40:
        raise RuntimeError('Missing source commit')
    sources = [p.relative_to(TREE) for p in identity.source_snapshot_files(TREE)]
    names = set(sources) | {Path('rust-render/snapshot.py')}
    if daily:
        names.add(Path('launcher/2ByteASRUpdater.cs'))
    output = subprocess.check_output(['git', 'ls-files', '-z'], cwd=TREE, timeout=20)
    for name in output.decode('utf8').split('\0'):
        rel = Path(name)
        if (name in release.ROOT_FILES or name.startswith(('assets/', 'licenses/', 'lexicons/',
                'renderer/', 'scripts/', 'twobyteasr/', 'packaging/', 'third_party/',
                'docs/api-setup/', 'docs/design/caption-preferences.json'))
                or (len(rel.parts) == 1 and (name.endswith('.py') or name.startswith('requirements-')))):
            if release.release_input_allowed(rel) and identity.is_current_delivery_file(name):
                names.add(rel)
    for rel in sorted(names):
        copy_file(TREE/rel, stage/rel)
    # A sibling may be updating notes or tests. Never include uncommitted
    # application code or mislabel the checkout as clean in that case.
    changed = subprocess.check_output(['git', 'diff', '--no-renames', '--name-only', '-z',
                                       info['git_sha']], cwd=TREE, timeout=30)
    extras = set(names).difference(Path(s) for s in output.decode('utf8').split('\0'))
    dirty = set(Path(s) for s in changed.decode('utf8').split('\0') if s)
    if extras or dirty.intersection(names) or any(identity._is_source_file(p.as_posix()) for p in dirty):
        raise RuntimeError('Commit candidate inputs before building')
    if (identity.source_snapshot_sha256(stage, [stage/p for p in sources])
            != (info['source_sha256'], info['source_file_count'])):
        raise RuntimeError('Source changed during snapshot')
    for ext in ('dll', 'json'):
        name = 'native/tubai_core/artifacts/tubai_core.'+ext
        copy_file(daily/Path(name).name if daily else TREE/name, stage/name)
    for name in (GPU, WORKER):
        origin = daily/name if daily else (worker if name == WORKER and worker else ROOT/DEV/name)
        copy_file(origin, stage/'native'/name)
    if daily:
        copy_file(daily/workers.SEARCH, stage/'native/subtitle_search/artifacts'/workers.SEARCH,
                  manifest['files'][workers.SEARCH])
        for name in workers.TEMPO + workers.EXTRA:
            copy_file(daily/name, stage/workers.bundled(name), manifest['files'][name])
        copy_file(daily/'twobyte-render-worker.exe', stage/'native/twobyte-render-worker.exe')
    else:
        copy_file(ROOT/'artifacts/rust-core-next-1224/twobyte-render-worker.exe',
                  stage/'native/twobyte-render-worker.exe',
                  'd90fb7db4121e9c881f0cd7c793eff1609a586923cea6648e42c8eb27f554004')
    copy_file(stage/'native'/GPU, stage/'native/twobyte_engine/artifacts'/GPU)
    print('Checking local dependencies', flush=True)
    for name, sha in dependencies().items():
        copy_file(BASE/'2ByteASR'/name, stage/name, sha)
    for name, sha in release.PUBLIC_DIAGNOSTIC_AUDIO.items():
        if release.digest(stage/name) != sha:
            raise ValueError('Diagnostic sample mismatch: '+name)
    release.validate_renderer_fonts(stage)
    if daily:
        check_search_inputs(stage, sources)
        complete_renderer_inputs(stage, Path(os.environ["TWOBYTE_UNIFIED_HOME"]))
    release.validate_renderer_audio(stage)
    guard = stage/'scripts/candidate_guard/sitecustomize.py'
    guard.parent.mkdir()
    guard.write_text(DAILY_GUARD if daily else GUARD, encoding='utf8')
    if daily:
        from scripts.studio_audit_worker import NAMES, worker_source
        for name in sorted(NAMES):
            info['studio_core'][name + '.py'] = release.digest(worker_source(stage, name))
        for name in ('scripts/studio_audit_worker.py', 'scripts/candidate_guard/sitecustomize.py', 'scripts/studio_daily_entry.py',
                     'scripts/unified_sandbox.py', 'scripts/unified_candidate_entry.py'):
            info['studio_core'][name] = release.digest(stage/name)
    return info


def prepare(stage, work, info):
    metadata = stage/'2byteasr_build.json'
    metadata.write_text(json.dumps(info, indent=2), 'utf8')
    # Use the snapshot's sandbox and source paths in PyInstaller analysis children.
    env = {k:v for k,v in os.environ.items() if not k.startswith(
        ('TWOBYTEASR_', '2BYTEASR_', 'TWOBYTE_', '_PYI_', 'PYINSTALLER_', 'NODE_'))}
    env.update(TWOBYTEASR_BUILD_METADATA=str(metadata), PYINSTALLER_CONFIG_DIR=str(work/'pyi'),
               TWOBYTE_UNIFIED_HOME=str(stage.parents[1]/'tmp/rust7'/work.name),
               PYTHONPATH=os.pathsep.join((str(stage/'scripts/unified_guard'), str(stage))),
               PYTHONNOUSERSITE='1', PIP_NO_INDEX='1', npm_config_offline='true',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    if work != Path(env['TWOBYTE_UNIFIED_HOME']) or work.resolve() != work:
        raise ValueError('Unfenced analysis tree')
    models = work/'analysis-models'
    if not work.is_absolute() or models.resolve() != models or models.exists():
        raise ValueError('Expected a fresh private model directory')
    models.mkdir()
    if models.resolve() != models or any(models.iterdir()):
        raise ValueError('Unsafe analysis model directory')
    env['2BYTEASR_MODEL_ROOT'] = str(models)
    for key in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP'):
        target = work/key.lower()
        target.mkdir(exist_ok=True)
        env[key] = str(target)
    subprocess.run([stage/'tools/node/node.exe', 'prebuild-export.mjs', '--reuse-verified'],
                   env=env, cwd=stage/'renderer', check=True, timeout=90)
    return env


def freeze(stage, work, env, daily=None):
    spec = stage/'packaging/unified_candidate.spec'
    spec.write_text(candidate_spec((stage/SPEC).read_text('utf8'), bool(daily)), 'utf8')
    hook = HOOK
    if daily:
        import hashlib
        metadata = (stage/'2byteasr_build.json').read_bytes()
        stamp = hashlib.sha256(metadata).hexdigest()
        info = json.loads(metadata)
        hook = ('from scripts.studio_daily_entry import activate\n'
                f"activate(expected=({info['git_sha']!r}, {info['studio_tree']!r}, {stamp!r}))\n")
    (stage/'packaging/rust_hook.py').write_text(hook, 'utf8')
    subprocess.run([sys.executable, '-B', '-X', 'utf8', '-m', 'PyInstaller',
                    '--distpath', work/'out', '--workpath', work/'build', spec],
                   cwd=stage, env=env, check=True, timeout=590)
    return work/'out/2ByteASR'


def finish_daily(stage, app, env, info):
    """Reproduce the local helper recipe from the locked snapshot without pinning a previous app."""
    from twobyteasr.app.update_manifest import (COMPONENTS_FILENAME, build_installed_manifest,
                                                validate_installed_manifest)
    source = stage/'launcher/2ByteASRUpdater.cs'
    icon = stage/'assets/app_icon.ico'
    helper = app/'2ByteASRUpdater.exe'
    components = app/COMPONENTS_FILENAME
    if helper.exists() or components.exists() or env.get('TWOBYTEASR_PIN_PACKAGE_ROOT'):
        raise ValueError('Daily artifacts must come from this snapshot')
    for path in (source, icon):
        if path.resolve() != path or release.digest(path) != release.digest(TREE/path.relative_to(stage)):
            raise ValueError('Updater source changed')
    compilers = [Path(os.environ['SystemRoot'])/'Microsoft.NET'/folder/'v4.0.30319/csc.exe'
                 for folder in ('Framework64', 'Framework')]
    compiler = next((p for p in compilers if p.is_file() and p.resolve() == p), None)
    if not compiler:
        raise FileNotFoundError('Windows .NET Framework C# compiler')
    subprocess.run([str(compiler), '/nologo', '/target:winexe', '/optimize+', f'/win32icon:{icon}',
                    '/codepage:65001', '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
                    '/reference:System.Web.Extensions.dll', f'/out:{helper}', str(source)],
                   cwd=app, env=env, check=True, timeout=100)
    if helper.resolve() != helper or helper.read_bytes()[:2] != b'MZ':
        raise RuntimeError('Missing daily updater')
    manifest = build_installed_manifest(app, version=info['app_version'], build=info)
    validate_installed_manifest(manifest)
    components.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf8')
    return {str(name.relative_to(stage)): release.digest(name) for name in (source, icon)}


def verify(folder):
    if folder.resolve() != folder or (folder/'candidate.json').resolve() != folder/'candidate.json':
        raise ValueError('Unexpected candidate path')
    info = json.loads((folder/'candidate.json').read_bytes())
    base = folder.parents[2]
    if base != ROOT and base.parent != ROOT/'tmp/rust7/runs':
        raise ValueError('Unexpected candidate root')
    if info['root'] != str(base) or directory(base, info['tag']) != folder:
        raise ValueError('Unexpected candidate location')
    for name, sha in info['native'].items():
        if info['files'].get('2ByteASR/native/'+name) != sha:
            raise ValueError('Candidate native metadata changed')
    for name, sha in info['files'].items():
        path = folder/name
        if not path.is_relative_to(folder) or path.resolve() != path or release.digest(path) != sha:
            raise ValueError('Candidate changed: '+name)
    return info


def build_paths(home, tag):
    # The snapshot guard derives ROOT from source.parents[1]. Use a
    # private checkout layout so child output stays in its own profile.
    if (not home.is_absolute() or home.resolve() != home or home.parent != ROOT/'tmp/rust7/runs'
            or not (home/f'roots-{os.getpid()}.json').is_file()):
        raise ValueError('Use a fresh isolated build session')
    folder = directory(home, tag)
    work = home/'tmp/rust7'/tag
    stage = home/'sources'/tag
    for path in (folder, work, stage):
        if path.resolve() != path or path.exists():
            raise FileExistsError('Choose fresh private build paths')
    return folder, work, stage


def build(folder, source, worker=None, daily=None, release_version=None):
    base = Path(os.environ['TWOBYTE_UNIFIED_HOME'])
    checked, work, stage = build_paths(base, folder.name)
    if checked != folder:
        raise ValueError('Mismatched build output')
    if work.resolve() != work or folder.exists() or work.exists():
        raise FileExistsError('Choose a new candidate tag')
    work.mkdir(parents=True)
    stage.mkdir(parents=True)
    folder.parent.mkdir(parents=True, exist_ok=True)
    info = snapshot(stage, worker, daily, release_version)
    env = prepare(stage, work, info)
    bundle = work/'deliverable'
    bundle.mkdir()
    app = bundle/'2ByteASR'
    if source:
        stage.rename(app)
        launcher = bundle/'Studio-Source.cmd'
        launcher.write_text(
            '@echo off\ncd /d "%~dp0"\n'
            'start "" "..\\..\\..\\..\\..\\..\\..\\.venv-main\\Scripts\\pythonw.exe" -I -B -X utf8 '
            '"2ByteASR\\scripts\\unified_candidate_entry.py"\n', 'ascii')
    else:
        freeze(stage, work, env, daily).rename(app)
        copy_file(stage/'native/twobyte-render-worker.exe',app/'native/twobyte-render-worker.exe')
        launcher = app/'2ByteASR.exe'
        for name in ('twobyteasr/projects/project_fields.json', 'native/tubai_core.dll', 'native/tubai_core.json', 'scripts/candidate_guard/sitecustomize.py',
                     'tools/ffmpeg/bin/ffmpeg.exe', 'tools/mpv/mpv.exe', 'tools/node/node.exe',
                     'renderer/prebuilt-export/bundle.json', 'cv2/cv2.pyd', 'PySide6/plugins/platforms/qwindows.dll'):
            if not (app/name).is_file():
                raise FileNotFoundError(name)
    if not launcher.is_file() or json.loads((app/'2byteasr_build.json').read_bytes()) != info:
        raise RuntimeError('Incomplete candidate')
    native = {name:release.digest(app/'native'/name) for name in (GPU, WORKER)}
    if daily:
        if not any((app/'regex').glob('_regex*.pyd')):
            raise FileNotFoundError('Missing regex extension')
        actual = {p.name for p in (app/'native').glob('*.exe')}
        if actual != {name for name in workers.NATIVE if name.endswith('.exe')}:
            raise RuntimeError('Unexpected worker in frozen folder')
        for rel, sha in info['studio_core'].items():
            if release.digest(app/rel) != sha:
                raise ValueError('Frozen file differs from fixed inputs: '+rel)
        if workers.inspect(app/'native', info['git_sha'], info['studio_tree']) != info['studio_workers']:
            raise RuntimeError('Wrong worker in frozen folder')
    elif any(sha != release.digest(worker if name == WORKER and worker else ROOT/DEV/name)
           for name, sha in native.items()):
        raise ValueError('Rust dependencies changed during build')
    render_worker = 'twobyte-render-worker.exe'
    native[render_worker] = release.digest(app/'native'/render_worker)
    if not daily and (native[render_worker] != release.digest(ROOT/'artifacts/rust-core-next-1224'/render_worker)
            or release.digest(app/'rust-render/snapshot.py') != release.digest(TREE/'rust-render/snapshot.py')):
        raise ValueError('Unexpected render inputs')
    entry = launcher.relative_to(bundle).as_posix()
    kind = '未凍結，需本機 .venv-main' if source else 'Windows 獨立資料夾'
    if release_version:
        (bundle/'正式版候選說明.txt').write_text(
            f'兔白字幕 {release_version} 正式版程式夾。由 release_pipeline.py adopt 接手做安裝包。\n', 'utf-8-sig')
    elif daily:
        (bundle/'日常候選說明.txt').write_text(
            'Studio 2.0.0-dev 本機日常候選。驗收前請勿放到日常位置。\n'
            '開啟舊工程時保留原件。要回到舊版，請先右鍵保存按鈕另存相容副本。\n', 'utf-8-sig')
    else:
        (bundle/'試用與回退.txt').write_text(
            f'Rust Studio 隔離候選（{kind}）\n雙擊 {entry}，從首頁打開工程。只在副本剪輯，匯出請使用新檔名。\n'
            f'設定、工程副本與復原資料在 ../trials/{folder.name}/tmp/profile，請勿清除或搬移。\n'
            '回退時關閉候選，從原有日常入口開啟原工程。候選內修改不會自動回寫原檔。\n'
            '試用預設離線，不沿用正式帳號、模型或服務金鑰。請勿修改檔案關聯。\n', 'utf-8-sig')
    updater_inputs = finish_daily(stage, app, env, info) if daily else {}
    files = {p.relative_to(bundle).as_posix():release.digest(p)
             for p in sorted(bundle.rglob('*')) if p.is_file()}
    payload = dict(root=str(base), tag=folder.name, entry=entry, frozen=not source,
                   identity=info, native=native, files=files, updater_inputs=updater_inputs)
    (bundle/'candidate.json').write_text(json.dumps(payload, indent=1), 'utf8')
    bundle.rename(folder)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--verify-run', help='Original isolated run ID to verify from a fresh guard')
    parser.add_argument('--worker', type=Path, help='Release worker in the checkout artifact tree')
    parser.add_argument('--release', metavar='VERSION', help='Released program: runs wherever it is installed')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--source', action='store_true')
    modes.add_argument('--verify', action='store_true')
    modes.add_argument('--daily-native', type=Path)
    args = parser.parse_args()
    if args.daily_native and args.worker:
        parser.error('Daily inputs must be a complete native manifest')
    if args.release and not args.daily_native:
        parser.error('A release is built from fixed native components (--daily-native)')

    home = Path(os.environ.get('TWOBYTE_UNIFIED_HOME', ''))
    if not home.is_relative_to(ROOT/'tmp/rust7') or not (home/f'roots-{os.getpid()}.json').is_file():
        parser.error('Run through scripts/unified_sandbox.py')
    base = home
    if args.verify_run:
        from uuid import UUID
        if not args.verify or UUID(args.verify_run).hex != args.verify_run:
            parser.error('A verified run ID requires --verify')
        base = ROOT/'tmp/rust7/runs'/args.verify_run
        if base.resolve() != base or not base.is_dir():
            parser.error('Unexpected original run path')
    folder = directory(base, args.tag)
    if args.worker:
        args.worker = args.worker.resolve(strict=True)
        if args.worker.name != WORKER or not args.worker.is_relative_to(ROOT/'artifacts'):
            parser.error('Use a worker from the isolated artifacts directory')
    result = verify(folder) if args.verify else build(
        folder, args.source, args.worker, args.daily_native, args.release)
    print(json.dumps({**result, 'files':len(result['files']), 'folder':str(folder)}, indent=2))


if __name__ == '__main__':
    main()
