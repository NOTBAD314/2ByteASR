"""Check the project-switch timer block on a stand-in page, without a GUI."""
import ast
from pathlib import Path
import subprocess
import sys


def _probe():
    import weakref
    import json
    from PySide6.QtCore import QCoreApplication, QObject, QTimer, QEvent
    from shiboken6 import isValid

    source = Path(__file__).resolve().parents[1] / "twobyteasr/studio/studio_project_flow.py"
    module = ast.parse(source.read_bytes())
    close, = (n for n in ast.walk(module) if isinstance(n, ast.FunctionDef)
              and n.name == "_close_project_session_owned")
    start, = (i for i, n in enumerate(close.body) if isinstance(n, ast.For)
              and "_ai_variant_motion_timers" in ast.unparse(n.iter))
    assert "_ai_variant_motion_timers.clear()" in ast.unparse(close.body[start + 1])
    assert "_autosave_timer" in ast.unparse(close.body[start - 1])
    retire = compile(ast.Module(body=close.body[start - 1:start + 2], type_ignores=[]),
                     str(source), "exec")
    app = QCoreApplication([])
    page = QObject()
    page._ai_variant_motion_timers = {}
    reusable = page._autosave_timer = QTimer(page)
    gone = []
    probes = []

    class Payload:
        pass

    def add(slot):
        payload = Payload()
        timer = QTimer(page)
        timer.timeout.connect(lambda: (payload, timer.isActive()))
        timer.destroyed.connect(lambda: gone.append(1))
        timer.start(33000)
        page._ai_variant_motion_timers[slot] = timer
        probes.append(weakref.ref(payload))
        return timer

    def drain():
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    checks = []
    for _ in range(3):
        reusable.start(33000)
        timers = [add(j) for j in range(2)]
        exec(retire, {"self": page})
        assert not page._ai_variant_motion_timers
        assert all(not t.isActive() for t in timers)
        exec(retire, {"self": page})
        drain()
        checks.append([len(page.findChildren(QTimer)) - 1, len(gone),
                       sum(x() is not None for x in probes)])
        assert isValid(reusable) and not reusable.isActive()
    # A new session may reuse a slot before the previous deferred delete.
    if checks[-1][0] == 0:
        retired = add(0)
        exec(retire, {"self": page})
        current = add(0)
        drain()
        assert not isValid(retired) and current.isActive()
        assert page._ai_variant_motion_timers[0] is current
        exec(retire, {"self": page})
        drain()
        assert len(gone) == 8 and all(x() is None for x in probes)
    page.deleteLater()
    drain()
    after = [len(gone), sum(x() is not None for x in probes)]
    print(json.dumps(dict(switches=checks, after_parent=after,
                          gui_imported="PySide6.QtWidgets" in sys.modules)), flush=True)
    assert "PySide6.QtWidgets" not in sys.modules
    assert after == [8, 0]
    assert checks == [[0, 2, 0], [0, 4, 0], [0, 6, 0]]


def test_switch_releases_transient_timers_and_callbacks():
    subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve())],
                   check=True, timeout=20)


if __name__ == "__main__":
    _probe()
