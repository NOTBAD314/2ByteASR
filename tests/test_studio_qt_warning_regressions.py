import json

import pytest
from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QLabel

from twobyteasr.design.studio_qss import build_studio_component_qss
from twobyteasr.exports.studio_export_ui import _export_workspace_qss, _workspace_theme
from twobyteasr.recognition.recognition_history import RecognitionHistoryPage, parse_recognition_report


@pytest.fixture
def qt_messages():
    app = QApplication.instance() or QApplication([])
    messages = []
    previous = qInstallMessageHandler(lambda kind, context, text: messages.append(text))
    try:
        yield messages
    finally:
        qInstallMessageHandler(previous)


def test_numeric_labels_use_qt_properties(qt_messages):
    theme = _workspace_theme()
    styles = build_studio_component_qss(theme) + _export_workspace_qss(theme)
    for name in ('rangeStatus', 'exportPercentBadge', 'exportRollCount', 'exportSuccessMeta'):
        label = QLabel('100%')
        label.setObjectName(name)
        label.setStyleSheet(styles)
        label.ensurePolished()
        label.close()
    assert 'font-variant-numeric' not in styles
    assert not [msg for msg in qt_messages if 'Unknown property' in msg]


def test_async_regroup_reuses_card_after_deferred_first_row(tmp_path, qt_messages):
    page = RecognitionHistoryPage(tmp_path)
    try:
        records = []
        for index, name in enumerate(('a.mp4', 'b.mp4', 'b.mp4')):
            path = tmp_path / f'{index}.json'
            path.write_text(json.dumps({'schema_version': 1, 'media': {'name': name}, 'status': 'success'}))
            records.append(parse_recognition_report(path))
        page._view = 'time'
        page.records = records[-1:]
        page._apply_filter()
        page._async_scan = True
        page._view = 'media'
        page.records = records
        page._apply_filter()
        assert page._groups['b.mp4'].rows.count() == 1
        page._apply_filter()
        assert page._groups['b.mp4'].rows.count() == 2
        assert not [msg for msg in qt_messages if 'QBoxLayout::insert' in msg]
    finally:
        page.close()
