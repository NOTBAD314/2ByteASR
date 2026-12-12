"""2026-12-09 素材库网格: cards stretch to fill each row at any panel width."""
from types import SimpleNamespace
import time

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QUndoStack, QWheelEvent
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.studio.media_pool_view import CARD_IDEAL, CARD_MIN, CARD_MOST, card_columns, card_height

APP = QApplication.instance() or QApplication([])


def test_columns_fill_the_row_and_never_go_under_the_minimum():
    for width in range(140, 1600, 7):
        columns, card = card_columns(width)
        assert card >= CARD_MIN
        assert columns == 1 or width - columns * card < columns            # the row is filled to the pixel
        assert columns <= CARD_MOST                                           # 2026-12-10: about three a row, never five
        assert abs(card - CARD_IDEAL) <= CARD_IDEAL / 2 or columns in (1, CARD_MOST) or card < CARD_IDEAL
    assert card_columns(300) == (2, 150)
    assert card_columns(600, 200)[0] == 3 and card_columns(600, 128) == (4, 150)
    assert card_columns(1600) == (4, 400) and card_columns(1600, most=6)[0] == 6       # wide: bigger cards, not more
    assert round((card_height(156) - 64) / (156 - 18) * 16) == 9                 # 16:9 picture


def wait(seconds=.2):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        APP.processEvents(); time.sleep(.01)


@pytest.fixture
def panel(tmp_path):
    from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject
    from twobyteasr.studio.source_media_cache import SourceWaveCache
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / 'main.mp4'), duration_ms=60000))
    project.validate()
    project.media_pool = [MediaAsset(asset_id=f'a{i}', canonical_source=str(tmp_path / f'clip-{i}-有点长的文件名.mp4'),
                                     duration_ms=10000, video_metadata={'has_video': True}) for i in range(14)]
    page = QWidget(); page.project = project; page.undo_stack = QUndoStack(page)
    cache = SourceWaveCache(page)
    page.source_monitor = SimpleNamespace(wave_cache=cache, asset_id='', project=None, asset=None,
                                          refresh_targets=lambda: None)
    panel = StudioMediaPoolPanel(page); page.media_pool_panel = panel
    panel.refresh(); page.resize(1300, 800); page.show(); panel.show()
    yield panel
    panel.shutdown(); cache.close(); page.close(); page.deleteLater(); APP.processEvents()


def first_row(view):
    rects = [view.visualRect(view.model().index(row, 0)) for row in range(view.model().rowCount())]
    return [rect for rect in rects if rect.top() == rects[0].top()]


@pytest.mark.parametrize('width', (260, 420, 640, 1100))
def test_cards_fill_the_row_in_a_narrow_medium_and_wide_pool(panel, width):
    panel.resize(width, 700); wait()
    view = panel.assets
    row = first_row(view)
    columns, card = card_columns(view.row_width(), panel.thumbnail_size.value())
    assert len(row) == columns and view.card_width == card                   # Qt did not wrap a card early
    assert view.row_width() - (row[-1].right() + 1) < columns                # no strip left at the right
    assert view.gridSize().height() == card_height(card)


def test_bigger_cards_take_fewer_columns_and_list_mode_drops_the_grid(panel):
    panel.resize(640, 700); wait()          # under four columns, where the card size still decides
    view = panel.assets
    before = len(first_row(view))
    for _ in range(4):
        wheel = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
        APP.sendEvent(view.viewport(), wheel)
    wait()
    assert panel.thumbnail_size.value() == CARD_IDEAL + 48
    assert len(first_row(view)) < before
    panel._presentation(False); wait()
    assert not view.gridSize().isValid() and len(first_row(view)) == 1
