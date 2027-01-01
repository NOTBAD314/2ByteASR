"""Observe successful submissions. A source directory or an environment flag is not a receipt."""
import json
import os
from types import SimpleNamespace

import pytest

from twobyteasr.diagnostics.native_ownership import capabilities


def test_installed_is_not_active_and_diagnostics_never_start_workers(monkeypatch):
    import subprocess
    import sys
    from twobyteasr.playback import gpu_engine
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **kw: pytest.fail('started a worker'))
    monkeypatch.setattr(gpu_engine, 'shared', lambda: pytest.fail('opened the GPU'))
    monkeypatch.setenv('TWOBYTE_TIMELINE_DLL', sys.executable)
    monkeypatch.setenv('TWOBYTE_RENDER_WORKER', sys.executable)
    monkeypatch.setenv('TWOBYTE_DISABLE_RUST_RENDER', '1')
    monkeypatch.setenv('TWOBYTEASR_COMPOSITOR', 'off')
    monkeypatch.delenv('TUBAI_PROXY_CACHE', raising=False)
    report = capabilities(SimpleNamespace(timeline=SimpleNamespace()))
    modules = report['modules']
    assert set(modules) == {'rust-document', 'rust-render', 'rust-subtitles', 'rust-timeline',
                            'rust-cut-plan', 'rust-proxy', 'native/media_index', 'native/twobyte_engine'}
    assert modules['rust-render']['present'] and not modules['rust-render']['enabled']
    assert modules['rust-render']['selected'] is None
    assert modules['rust-timeline']['present'] and not modules['rust-timeline']['bound']
    assert modules['rust-subtitles']['linked_into'] == 'rust-document'
    assert modules['native/twobyte_engine']['choice'] == 'off'
    assert not modules['rust-cut-plan']['enabled'] and not modules['rust-proxy']['enabled']
    assert not any(report['accepted'].values())
    assert sys.executable not in json.dumps(report)


def test_bound_history_counts_the_route_taken_not_the_command_label(tmp_path):
    from scripts.verify_document_matched import fixture
    from tests.writer_desk import Desk, needs_writer
    from twobyteasr.studio.project_defaults import ProjectDefaultsCommand
    from twobyteasr.timeline.studio_commands import SetSpeakerCommand

    if os.environ.get('TWOBYTE_REQUIRE_NATIVE_CONTRACT'):
        assert os.getenv('TWOBYTE_UNIFIED_HOME') and os.getenv('TWOBYTE_DOCUMENT_EXE')
    needs_writer()
    desk = Desk(fixture(tmp_path / 'input.mp4', 3, 3), tmp_path / 'test.2byteproj', rust=True)
    try:
        assert capabilities(desk.page)['modules']['rust-document']['bound']
        desk.key('split', 2000)
        desk.push(lambda p: ProjectDefaultsCommand(p, {'project_name': 'secret-value'}, 'secret-label'))
        desk.push(lambda p: SetSpeakerCommand(p, p.speakers[0].id, {'name': 'sample'}))
        desk.stack.beginMacro('same label')
        try:
            desk.push(lambda p: ProjectDefaultsCommand(p, {'project_name': 'second'}, 'secret-label'))
        finally:
            desk.stack.endMacro()
        desk.stack.undo()
        report = capabilities(desk.page)
        assert report['accepted'] == dict(native=1, delta=1, rehearsal=1, staged=1, checkout=1)
        assert 'secret' not in json.dumps(report)
        desk.copies_agree('accepted all four routes')
    finally:
        desk.close()
