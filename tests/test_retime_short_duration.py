"""Do not display a non-empty, fast timeline as 0:00."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel
from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin


@pytest.mark.parametrize('milliseconds, expected', [
    (0, ''), (1, '/ 0:00.001'), (751, '/ 0:00.751'), (1000, '/ 0:01'),
    (4004, '/ 0:04.004'), (6010, '/ 0:06.010'), (59999, '/ 0:59.999'),
    (60001, '/ 1:00'), (21750010, '/ 6:02:30')])
def test_the_short_timeline_readout_shows_changed_ms_and_preserves_long_layout(milliseconds, expected):
    app = QApplication.instance() or QApplication([])
    page = SimpleNamespace(timeline_duration_label=QLabel())
    StudioPlaybackFlowMixin._sync_timeline_duration_label(page, milliseconds)
    assert page.timeline_duration_label.text() == expected
    assert page._timeline_duration_label_ms == milliseconds
    page.timeline_duration_label.close()
    app.processEvents()
