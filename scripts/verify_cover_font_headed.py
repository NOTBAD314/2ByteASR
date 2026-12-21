"""Exercise the two font popup hit targets on a real Windows cover window."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify(out):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.cover.cover_document import CoverDocument
    from twobyteasr.cover.cover_editor import CoverEditor
    from twobyteasr.design.theme_manager import apply_application_theme

    from twobyteasr.test_isolation import install
    install()
    app = QApplication([])
    assert app.platformName() == "windows"
    for file in (ROOT / "assets/fonts").glob("*"):
        if file.suffix in (".otf", ".ttf"):
            QFontDatabase.addApplicationFont(str(file))
    apply_application_theme(app, "warm")
    doc = CoverDocument(width=960, height=540)
    title = doc.add_text("中文标题 · Font test")
    editor = CoverEditor(doc)
    editor.resize(1280, 820)
    editor.show()
    editor.session.selected = {title.id}
    editor.view.sync_document()
    editor.refresh()
    editor.show_side_tab("properties")
    combo = editor.font_family
    editor.scroll.ensureWidgetVisible(combo)
    editor.activateWindow()
    QTest.qWait(400)
    assert editor.windowHandle().isExposed() and combo.isVisible()
    print("Windows", editor.winId(), combo.currentText(), combo.count())

    def click(widget, pos):
        # Native messages only to this window, never move the desktop pointer.
        window = widget.window()
        pt = widget.mapTo(window, pos)
        assert window.rect().contains(pt)
        pt *= window.devicePixelRatioF()
        coord = pt.x() | (pt.y() << 16)
        for msg, buttons in ((0x200, 0), (0x201, 1), (0x202, 0)):
            assert ctypes.windll.user32.PostMessageW(int(window.winId()), msg, buttons, coord)
            QTest.qWait(45)

    try:
        for i, (target, pos) in enumerate([
                (combo.lineEdit(), combo.lineEdit().rect().center()),
                (combo, QPoint(combo.width() - 9, combo.height() // 2)),
                (combo.lineEdit(), combo.lineEdit().rect().center())]):
            old = editor.view.grab().toImage()
            click(target, pos)
            QTest.qWait(450)
            view = combo.view()
            print("popup", i, view.isVisible(), view.window().geometry())
            pop = view.window()
            assert view.isVisible() and ctypes.windll.user32.IsWindowVisible(int(pop.winId()))
            pop.grab().save(str(out / f"popup-{i}.png"))
            if i == 0:
                row = combo.findData("ZCOOL QingKe HuangYou")
                assert row >= 0
                index = combo.model().index(row, 0)
                view.scrollTo(index)
                QTest.qWait(120)
                click(view.viewport(), view.visualRect(index).center())
            elif i == 1:
                QTest.keyClick(view, Qt.Key_Up)
                QTest.keyClick(view, Qt.Key_Down)
                QTest.keyClick(view, Qt.Key_Home)
                row = view.currentIndex().row()
                QTest.keyClick(view, Qt.Key_Return)
            else:
                QTest.keyClick(view, Qt.Key_A)
                QTest.keyClicks(combo.lineEdit(), "rial")
                QTest.qWait(160)
                popup = combo.completer().popup()
                print("filter", combo.currentText(), popup.isVisible())
                assert popup.isVisible()
                row = combo.findData("Arial")
                assert row >= 0
                index = combo.completer().completionModel().index(0, 0)
                click(popup.viewport(), popup.visualRect(index).center())
            QTest.qWait(250)
            family = editor.selected_layer().style["family"]
            print("selected", family, "expected", combo.itemData(row))
            assert family == combo.itemData(row) and old != editor.view.grab().toImage()
            editor.grab().save(str(out / f"applied-{i}.png"))
    finally:
        editor.session.saved_signature = editor.session.document.signature()
        editor.close()


if __name__ == "__main__":
    out = ROOT / "tmp" / "cover-font" / sys.argv[-1]
    if out.resolve().parent != ROOT / "tmp" / "cover-font":
        raise ValueError("Supply a fresh run name")
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        verify(out)
    else:
        out.mkdir(parents=True)
        env = dict(os.environ, QT_QPA_PLATFORM="windows", TWOBYTEASR_TEST_ROOT=str(out),
                   LOCALAPPDATA=str(out), **{"2BYTEASR_USER_DATA_ROOT": str(out)})
        subprocess.run([sys.executable, "-X", "utf8", __file__, "--worker", out.name],
                       env=env, timeout=20, check=True)
