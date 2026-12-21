"""Run this file directly to check the Windows mask canvas, or under isolated pytest."""
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    root = Path('tmp/mask-box-check').resolve()
    root.mkdir(exist_ok=True, parents=True)
    os.environ.update(QT_QPA_PLATFORM="windows", LOCALAPPDATA=str(root),
                      TWOBYTEASR_HANG_DUMP="0", **{"2BYTEASR_USER_DATA_ROOT": str(root)})

import pytest
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from tests.test_w2e_object_mask_and_tracking import await_gui, movie, on_canvas, studio_masks


def test_box_ops(studio_masks):
    page, c = studio_masks
    page.activateWindow()
    QTest.qWait(120)
    if __name__ == '__main__':
        assert page.windowHandle().isExposed() and QApplication.platformName() == 'windows'
    canvas = c.canvas

    def plane():
        return c.current().alpha(0, (144, 88), styled=False)

    def draw(a, b, mod=Qt.NoModifier):
        index = page.undo_stack.index()
        QTest.mousePress(canvas, Qt.LeftButton, mod, on_canvas(c, *a))
        assert canvas.start, (canvas.dock.island_at(on_canvas(c,*a)), c.panel.status.text())
        QTest.mouseMove(canvas, on_canvas(c, *b))
        QTest.qWait(45)
        assert canvas.start, (c.tool,c.target_token)
        QTest.mouseRelease(canvas, Qt.LeftButton, mod, on_canvas(c, *b))
        await_gui(lambda: page.undo_stack.index() == index+1, c.panel.status.text, seconds=22 if '--sam' in sys.argv else 4)
        QTest.qWait(70)
        print(c.tool, mod, int(plane()[35,39]), int(plane()[61,117]), c.panel.status.text())

    for tool in (('box',) if '--sam' in sys.argv else ('rect', 'ellipse', 'box')):
        QTest.qWait(250)
        c.new_mask()
        c.set_tool(tool)
        QTest.qWait(200)
        draw((20,20), (59,51))
        first = plane()
        assert first[35,39] and not first[61,117]
        draw((132,78), (103,45), Qt.ShiftModifier)
        both = plane()
        assert np.all(both >= first) and both[61,117]
        draw((20,20), (59,51), Qt.AltModifier)
        last = plane()
        assert not last[35,39] and last[61,117] and c.tool == tool
        page.undo_stack.undo()
        np.testing.assert_array_equal(plane(), both)
        page.undo_stack.redo()
        np.testing.assert_array_equal(plane(), last)
        QTest.keyClick(canvas, Qt.Key_Alt)
        assert c.tool != tool
        QTest.qWait(200)
        print(tool, 'undo/redo + Alt tap OK')


if __name__ == "__main__":
    import tempfile
    app = QApplication([])
    if '--sam' in sys.argv:
        from twobyteasr.media import sam2_engine as engine
        engine.model_path = lambda: Path("../../models/SAM2/sam2.1_hiera_base_plus.pt").resolve()
        engine.worker_script = lambda: Path("scripts/sam2_mask_worker.py").resolve()
        engine.runtime_python = lambda: sys.executable
        assert engine.warm(), engine.status()
        print(engine.shared().device)
        app.aboutToQuit.connect(engine.shutdown)
    with tempfile.TemporaryDirectory(dir=root) as folder, pytest.MonkeyPatch.context() as patch:
        path = Path(folder)
        session = studio_masks.__wrapped__(movie.__wrapped__(path), path, patch)
        try:
            test_box_ops(next(session))
        finally:
            session.close()
            if '--sam' in sys.argv:
                engine.shutdown()
