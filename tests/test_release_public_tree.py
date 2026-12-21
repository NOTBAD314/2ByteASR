"""The public release tree carries what the packaging ships and drops what the source deleted (2026-12-19)."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _only_the_made_up_repository(monkeypatch):
    """A shell (or a git hook) that names a repository with GIT_DIR would have ``_git`` commit there: it did."""
    for name in [name for name in os.environ if name.startswith('GIT_')]:
        monkeypatch.delenv(name)


def _module():
    spec = importlib.util.spec_from_file_location('release_public_tree_rules', ROOT / 'scripts' / 'release_public_tree.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(repo, *args):
    return subprocess.run(['git', '-c', 'safe.directory=*', '-c', 'core.autocrlf=false', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                           *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))


def test_runtime_assets_and_reviewed_test_inputs_are_in_scope():
    module = _module()
    for rel in ('assets/brushes/index.json', 'assets/mascot/bunny/sounds.pcm.zip', 'assets/diagnostics/speech_zh.wav',
                'assets/browser-helper-host.json', 'assets/model_logos/mfa.svg', 'assets/app_icon.ico',
                'tests/package_layering_baseline.json'):
        assert module.in_scope(rel), rel
    for rel in ('assets/tools/helper.exe', 'docs/media/demo.wav', 'tests/fixtures/new_real_task.json',
                'tests/data/sample.json', 'tools/ffmpeg/bin/ffmpeg.exe'):
        assert not module.in_scope(rel), rel


def test_dry_run_from_another_checkout_removes_only_what_the_snapshot_lost(tmp_path, monkeypatch):
    module = _module()
    public = tmp_path / 'public'
    public.mkdir()
    _git(public, 'init', '-q')
    _write(public, {
        'tests/test_kept.py': 'kept\n', 'tests/test_deleted.py': 'old\n', 'assets/old.png': 'old',
        'twobyteasr/gone.py': 'old\n', 'docs/releases/1.0.md': 'notes\n', 'puppet/engine/index.ts': 'pack\n',
        'licenses/a.txt': 'licence\n', 'README.md': 'curated\n'})
    _git(public, 'add', '-A')
    _git(public, 'commit', '-q', '-m', 'public base')
    stage = tmp_path / 'build' / 'source'
    _write(stage, {'tests/test_kept.py': 'kept\n', 'tests/package_layering_baseline.json': '{}\n',
                   'assets/brushes/index.json': '[]\n', 'twobyteasr/new.py': 'new\n'})
    objects = sorted(p.name for p in (public / '.git' / 'objects').rglob('*') if p.is_file())
    report = tmp_path / 'report.json'
    # Run from this checkout with the public clone named by --repo: where the base is checked
    # out, every base file exists, which is how stale files used to survive.
    monkeypatch.setattr(sys, 'argv', ['release_public_tree.py', '--repo', str(public), '--stage', str(stage),
                                      '--base', 'HEAD', '--dry-run', '--report', str(report)])
    module.main()
    result = json.loads(report.read_text('utf-8'))
    assert result['dry_run'] is True
    assert sorted(result['added']) == ['assets/brushes/index.json', 'tests/package_layering_baseline.json',
                                       'twobyteasr/new.py']
    assert sorted(result['removed']) == ['assets/old.png', 'tests/test_deleted.py', 'twobyteasr/gone.py']
    assert sorted(p.name for p in (public / '.git' / 'objects').rglob('*') if p.is_file()) == objects
    assert _git(public, 'branch', '--list') == '* ' + _git(public, 'branch', '--show-current')


def test_publishing_still_needs_a_branch_and_message(tmp_path, monkeypatch):
    module = _module()
    monkeypatch.setattr(sys, 'argv', ['release_public_tree.py', '--stage', str(tmp_path), '--report', str(tmp_path / 'r')])
    with pytest.raises(SystemExit):
        module.main()
