"""Windows DATA pruning must preserve live diagnostics, workers and renderer inputs."""
from pathlib import Path
import hashlib
import json

import pytest

from scripts import frozen_payload as policy
from scripts import install_managed_backend as installer


ROOT = Path(__file__).resolve().parents[1]


def test_filter_after_pinning_on_real_analysis_toc():
    spec = (ROOT / 'packaging/2byteasr_main.spec').read_text('utf8')
    start = spec.index('from scripts.frozen_payload import omit_data')
    assert spec.index("print('Validated native/Tcl inputs pinned") < start < spec.index('pyz = PYZ(a.pure)')
    paths = ['twobyteasr/acceptance/panel_layout_audit.py', 'twobyteasr/acceptance/other_audit.py',
             'twobyteasr/acceptance/blank_project_audit.py', 'twobyteasr/acceptance/native_clipboard_probe.py',
             'scripts/verify_panel_layout_headed.py', 'scripts/benchmark_studio_save_lag.py',
             'scripts/verify_playback_cadence.py', 'scripts/verify_visible_playback.py',
             'scripts/verify_subtitle_tasks_headed.py', 'scripts/verify_cli_diagnostics_runtime.py',
             'scripts/studio_daily_entry.py', 'scripts/candidate_guard/sitecustomize.py',
             'scripts/sam2_mask_worker.py', 'workers/moss_worker.py', 'twobyteasr/environment_probe.py']
    from types import SimpleNamespace
    analysis = SimpleNamespace(
        pure=[('twobyteasr.acceptance.panel_layout_audit', '', 'PYMODULE-1'),
              ('twobyteasr.acceptance.blank_project_audit', '', 'PYMODULE')],
        datas=[(p.replace('/', '\\'), '', 'DATA') for p in paths])
    exec(spec[start:spec.index('pyz = PYZ(a.pure)')], {'a': analysis})
    assert [p.replace('\\', '/') for p, *_ in analysis.datas] == paths[1:4] + paths[6:]
    assert not policy.build_only(paths[0])  # missing raw AND compiled must fail Build Truth
    for name in policy._RUNTIME_CHECKS:
        assert (ROOT / 'scripts' / name).is_file() and not policy.build_only('scripts/' + name)


def test_only_renderer_development_material():
    for path in ('pkg/file.js.map', 'pkg/file.d.ts', 'pkg/file.d.mts.map',
                 'zod/src/v4/core/tests/a.ts', 'events/tests/test.js'):
        assert policy.omit_data('renderer/node_modules/' + path, set())
    for path in ('renderer/node_modules/.remotion/chrome-headless-shell/win64/shell.exe',
                 'renderer/node_modules/@remotion/renderer/package.json', 'renderer/node_modules/pkg/NOTICE',
                 'renderer/node_modules/minimist/index.js', 'renderer/node_modules/pkg/index.ts',
                 'renderer/prebuilt-export/bundle.js.map', 'renderer/src/file.d.ts',
                 'renderer/public/fonts/a.ttf', 'assets/fonts/a.ttf', 'scripts/runtime_package_files.json',
                 'twobyteasr/acceptance/new_audit.py', 'twobyteasr/studio/x.py', 'licenses/package/test.py'):
        assert not policy.omit_data(path, set())


def test_only_python312_extensions_move_to_existing_locked_downloads():
    manifest = json.loads((ROOT / 'packaging/model_wheels.json').read_bytes())
    hashes = json.loads((ROOT / installer.PACKAGE_HASHES).read_bytes())['environments']
    table = installer.load_package_files(ROOT)['files']
    bundled = {row['file'] for row in manifest['wheels']}
    assert {'torch-2.11.0+cpu-cp310-cp310-win_amd64.whl', 'torchaudio-2.11.0+cpu-cp310-cp310-win_amd64.whl'} <= bundled
    for row in manifest['on_demand']:
        name, digest = row['file'], row['sha256']
        assert name not in bundled
        consumers = [(key, package, item) for key, entry in hashes.items()
                     for package, item in entry['packages'].items() if digest in item['sha256']]
        assert consumers
        for key, package, item in consumers:
            role, version, tag = key.split('|')
            assert version.startswith('3.12.') and role in {'canary', 'cohere', 'glm_asr', 'moss'}
            if package in ('torch', 'torchaudio'):
                assert tag == 'cpu'
                assert installer.pytorch_wheel_name(package + '==' + item['version'], version) == name
            else:
                assert table[digest][0] == name and table[digest][2] == row['size_bytes']


def test_omitted_wheels_and_verified_previous_copies(tmp_path):
    folder = tmp_path / 'wheels'
    folder.mkdir()
    mandatory = {'file': 'main.whl', 'sha256': hashlib.sha256(b'main').hexdigest()}
    optional = {'file': 'extra.whl', 'sha256': hashlib.sha256(b'extra').hexdigest()}
    (folder / 'model_wheels.json').write_text(json.dumps({'wheels': [mandatory], 'on_demand': [optional]}))
    with pytest.raises(RuntimeError):
        installer.verified_wheel_hashes(tmp_path)
    (folder / 'main.whl').write_bytes(b'main')
    assert installer.verified_wheel_hashes(tmp_path) == {mandatory['sha256']}
    (folder / 'extra.whl').write_bytes(b'extra')
    assert installer.verified_wheel_hashes(tmp_path) == {mandatory['sha256'], optional['sha256']}
    (folder / 'extra.whl').write_bytes(b'wrong')
    with pytest.raises(RuntimeError):
        installer.verified_wheel_hashes(tmp_path)
