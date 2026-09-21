"""Focused optional-editor checks. No GIMP processes, desktop input or network."""
import io
import json
from pathlib import Path
import re
from types import SimpleNamespace

from PIL import Image
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QFileDialog

from twobyteasr.cover_document import CoverDocument
from twobyteasr import cover_gimp_runtime as runtime_module
from twobyteasr.cover_gimp_runtime import inspect_runtime, seed_profile
from twobyteasr import cover_workbench as entry_module
from twobyteasr.cover_workbench import CoverWorkbench


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def isolated_preferences_and_no_launch(app, monkeypatch):
    settings = QSettings('2ByteASR', '2ByteASR')
    for key in ('cover/gimp_path', 'cover/editor', 'cover/gimp_workspace'):
        settings.remove(key)
    def forbidden(*args, **kwargs):
        pytest.fail('This check must not launch a process or open a URL')
    monkeypatch.setattr('subprocess.Popen', forbidden)
    monkeypatch.setattr(entry_module.QDesktopServices, 'openUrl', forbidden)
    monkeypatch.setattr(entry_module, 'discover_runtimes', lambda: [])


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    root = tmp_path / '安装' / 'GIMP 3'
    for name in ('bin/gimp-3.exe', 'bin/python.exe', 'lib/girepository-1.0/Gimp-3.0.typelib'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'fixture')
    defaults = root / 'etc/gimp/3.0'
    defaults.mkdir(parents=True)
    names = list(runtime_module.COVER_TOOLS) + ['paintbrush', 'eraser', 'pencil', 'airbrush', 'clone', 'heal']
    (defaults / 'toolrc').write_text('(file-version 1)\n' + '\n'.join(
        f'(GimpToolInfo "gimp-{name}-tool" (icon-name "gimp-tool-{name}") (visible yes))' for name in names))
    (defaults / 'sessionrc').write_text('(single-window-mode yes)\n# full workspace')
    monkeypatch.setattr(runtime_module, 'file_version', lambda path: '3.2.6')
    return inspect_runtime(root)


def document():
    output = io.BytesIO()
    Image.new('RGB', (640, 360), (80, 120, 90)).save(output, format='PNG')
    doc = CoverDocument(width=640, height=360)
    doc.add_image(output.getvalue(), '当前帧.png', (640, 360), background=True)
    doc.add_text('保留文字')
    return doc


def test_unavailable_local_and_frame_save_do_not_launch(tmp_path, monkeypatch):
    doc = document()
    gate = CoverWorkbench(doc)
    assert gate.runtime_state == 'unavailable' and not gate.gimp_button.isEnabled()
    assert gate.local_button.isEnabled() and gate.save_frame_button.isEnabled()
    target = tmp_path / '当前帧.png'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (str(target), 'PNG'))
    gate.save_frame()
    assert Image.open(target).size == (640, 360)
    local = gate.use_local()
    assert local.session.document.signature() == doc.signature()
    local.session.document.save(tmp_path / '封面.2bytecover')
    assert CoverDocument.load(tmp_path / '封面.2bytecover').signature() == doc.signature()
    assert gate.settings.value('cover/editor') == 'local'
    assert not gate.settings.value('cover/gimp_path')


def test_detected_install_does_not_configure_or_launch(runtime, monkeypatch):
    monkeypatch.setattr(entry_module, 'discover_runtimes', lambda: [runtime])
    gate = CoverWorkbench(document())
    assert gate.runtime_state == 'detected' and gate.gimp_button.isEnabled()
    assert not gate.settings.value('cover/gimp_path')
    assert gate.gimp is None


def test_explicit_choice_is_remembered_and_stale_path_is_not_replaced(runtime, monkeypatch):
    gate = CoverWorkbench()
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **k: (str(runtime.executable), 'GIMP'))
    gate.choose_path()
    assert gate.runtime_state == 'configured'
    reopened = CoverWorkbench()
    assert reopened.runtime.root == runtime.root
    runtime.executable.unlink()
    monkeypatch.setattr(entry_module, 'discover_runtimes', lambda: [runtime])
    reopened.refresh_runtime()
    assert reopened.runtime_state == 'unavailable' and not reopened.gimp_button.isEnabled()
    assert reopened.local_button.isEnabled()
    runtime.executable.write_bytes(b'restored')
    reopened.choose_path()
    assert reopened.runtime_state == 'configured'


def test_incompatible_version_and_incomplete_install_are_rejected(runtime, monkeypatch):
    monkeypatch.setattr(runtime_module, 'file_version', lambda path: '3.0.8')
    with pytest.raises(ValueError, match='3.2.6'):
        inspect_runtime(runtime.executable)
    monkeypatch.setattr(runtime_module, 'file_version', lambda path: '3.2.8')
    assert inspect_runtime(runtime.executable).version == '3.2.8'
    (runtime.root / 'bin/python.exe').unlink()
    with pytest.raises(ValueError, match='安装不完整'):
        inspect_runtime(runtime.executable)


def test_only_explicit_use_passes_current_frame_and_pending_path(runtime, monkeypatch, app):
    from twobyteasr import cover_gimp_workbench
    seen = []
    class FakeWorkbench:
        def __init__(self, doc, parent, **kwargs):
            seen.append((doc, kwargs))
            self.session = SimpleNamespace(dead=False, is_ready=True, runtime=runtime, mode='cover')
        def show(self): pass
        def new_frame(self, doc): seen.append(('frame', doc))
        def open_document(self, path, **kwargs): seen.append(('path', path))
    monkeypatch.setattr(cover_gimp_workbench, 'CoverWorkbench', FakeWorkbench)
    monkeypatch.setattr(entry_module, 'discover_runtimes', lambda: [runtime])
    doc = document()
    gate = CoverWorkbench(doc)
    app.processEvents()
    assert seen == []
    gate.use_gimp()
    assert seen[0][0].signature() == doc.signature()
    assert gate.settings.value('cover/gimp_path') == str(runtime.executable)
    assert gate.settings.value('cover/editor') == 'gimp'
    gate.open_document('模板副本.xcf')
    assert len(seen) == 1
    gate.use_gimp()
    assert seen[-1] == ('path', '模板副本.xcf')


def test_profile_hides_tools_only_in_private_directory_and_can_restore(runtime, tmp_path):
    original = {p.relative_to(runtime.root): p.read_bytes() for p in runtime.root.rglob('*') if p.is_file()}
    workspace = tmp_path / 'workspace'
    profile = seed_profile(workspace, runtime, dark=False)
    assert profile.is_relative_to(workspace)
    tools = (profile / 'toolrc').read_text()
    visible = re.findall(r'GimpToolInfo "([^"]+)"[^\n]+\(visible yes\)', tools)
    assert visible == ['gimp-' + name + '-tool' for name in runtime_module.COVER_TOOLS]
    assert '(visible no)' in tools and 'gimp-paintbrush-tool' in tools
    session = (profile / 'sessionrc').read_text()
    assert 'gimp-layer-list' in session and 'gimp-tool-options' in session
    assert 'brush-grid' not in session and 'undo-history' not in session
    assert '(theme-color-scheme light)' in (profile / 'gimprc').read_text()
    assert (profile / 'plug-ins/2byte-cover-bridge/2byte-cover-bridge.py').is_file()
    (profile / 'sessionrc').write_text(session + '\n# personal adjustment in our profile')
    seed_profile(workspace, runtime, dark=True)
    assert 'personal adjustment' in (profile / 'sessionrc').read_text()
    seed_profile(workspace, runtime, mode='full')
    assert (profile / 'toolrc').read_text() == (runtime.root / 'etc/gimp/3.0/toolrc').read_text()
    assert (profile / 'sessionrc').read_text() == (runtime.root / 'etc/gimp/3.0/sessionrc').read_text()
    assert (profile / 'sessionrc.previous').exists()
    assert original == {p.relative_to(runtime.root): p.read_bytes() for p in runtime.root.rglob('*') if p.is_file()}


def test_launch_environment_and_reconnect_are_private(runtime, tmp_path, monkeypatch):
    from twobyteasr.cover_gimp import GimpSession
    calls = []
    def launch(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr('subprocess.Popen', launch)
    session = GimpSession(tmp_path / 'workspace', runtime)
    try:
        session.start()
        args, options = calls[0]
        assert args == [str(runtime.executable), '--new-instance', '--no-splash']
        assert Path(options['env']['GIMP3_DIRECTORY']) == session.profile
        assert Path(options['env']['GIMP3_CACHEDIR']).is_relative_to(session.workspace)
        cfg = json.loads((session.root / 'session.json').read_text())
        assert cfg['runtime'] == str(runtime.root) and cfg['profile'] == str(session.profile)
    finally:
        session.timer.stop()
        if session.log: session.log.close()


def test_document_mismatch_cannot_complete_a_save(runtime, tmp_path):
    from twobyteasr.cover_gimp import GimpSession
    session = GimpSession(tmp_path / 'workspace', runtime)
    session.is_ready = True
    results = []
    request = session.request('snapshot', 'doc-a', results.append, output='outputs/a.xcf')
    event = dict(session=session.id, token=session.token, event='result', request=request,
                 document='doc-b', ok=True, result={'file': 'outputs/a.xcf'})
    (session.root / 'events/0001.json').write_text(json.dumps(event))
    session.poll()
    assert results == [] and session.pending[0]['document'] == 'doc-a'


def test_reconnecting_with_current_frame_opens_that_frame(runtime, tmp_path, monkeypatch):
    from twobyteasr.cover_gimp_workbench import CoverWorkbench as GimpWorkbench
    from twobyteasr.cover_gimp import GimpSession
    session = GimpSession(tmp_path / 'workspace', runtime)
    session.is_ready = True
    session.documents = [{'document': 'previous', 'layers': [], 'dirty': True}]
    monkeypatch.setattr(GimpSession, 'acquire', lambda *a, **k: session)
    opened = []
    monkeypatch.setattr(GimpWorkbench, 'open_model', lambda self, doc: opened.append(doc.signature()))
    doc = document()
    work = GimpWorkbench(doc, runtime=runtime)
    work.initialize()
    assert opened == [doc.signature()]
    assert 'previous' in work.documents


@pytest.mark.parametrize('key', ['warm', 'plum'])
def test_entry_inherits_application_theme(key):
    from twobyteasr.theme_manager import save_theme_key
    from twobyteasr.ui_theme import theme_definition
    save_theme_key(key)
    gate = CoverWorkbench(document())
    assert theme_definition(key).app_background in gate.styleSheet()
    assert gate.gimp is None


def test_theme_switch_with_both_cover_windows_keeps_qt_actions_callable(runtime, tmp_path, monkeypatch, app):
    from twobyteasr.theme_manager import apply_application_theme
    from twobyteasr.cover_gimp import GimpSession
    from twobyteasr.cover_gimp_workbench import CoverWorkbench as GimpWorkbench
    from twobyteasr.cover_editor import CoverEditor
    session = GimpSession(tmp_path / 'workspace', runtime)
    session.is_ready = True
    monkeypatch.setattr(GimpSession, 'acquire', lambda *a, **k: session)
    work = GimpWorkbench(runtime=runtime)
    local = CoverEditor(document())
    assert callable(work.actions) and callable(local.actions)
    for key in ('warm', 'plum'):
        apply_application_theme(app, key)
        local.refresh_theme_palette()
        from twobyteasr.ui_theme import theme_definition
        assert theme_definition(key).app_background in local.styleSheet()
