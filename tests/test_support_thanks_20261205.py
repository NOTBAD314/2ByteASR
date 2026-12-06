"""「支持我！」 thanks the 爱发电 supporters by name in a section of its own (2026-12-05)."""
import json
import os
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QFontMetricsF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr import i18n

ROOT = Path(__file__).resolve().parents[1]


def test_every_supporter_is_named_once_and_whole(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(i18n, '_CURRENT_LANGUAGE_CACHE', 'zh')
    from twobyteasr.app.support_entry import SPECIAL_THANKS, SupportDialog
    assert len(SPECIAL_THANKS) == len(set(SPECIAL_THANKS)) == 7
    assert '爱发电用户_85rn' in SPECIAL_THANKS and 'M' in SPECIAL_THANKS
    dialog = SupportDialog(None)
    try:
        dialog.show()
        for _ in range(20):
            app.processEvents()
            QTest.qWait(10)
        thanks = dialog.thanks
        assert dialog.thanks_title.text() == '特别感谢'
        tags = thanks.tags()
        assert [name for _, name in tags] == list(SPECIAL_THANKS)
        assert thanks.height() >= thanks.heightForWidth(thanks.width()), 'no row cut off'
        metrics = QFontMetricsF(thanks._font(), thanks)
        for rect, name in tags:          # room for the heart, the padding and the whole name
            assert rect.width() >= metrics.horizontalAdvance(name) + 2 * 11, name
            assert 0 <= rect.left() and rect.right() <= thanks.width() + 0.5
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()


def test_the_heading_is_translated():
    for language in ('en', 'ja', 'ko', 'de', 'es', 'fr', 'it', 'pt', 'ru', 'zh-Hant'):
        catalog = json.loads((ROOT / 'twobyteasr' / 'locales' / f'{language}.json').read_text('utf-8'))
        assert catalog.get('特别感谢') and catalog.get('这些朋友在爱发电支持了兔白字幕'), language
