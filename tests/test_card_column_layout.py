"""Showing one card of a scrolled column lays the column out once, in its final height."""
import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from twobyteasr.design.soft_widgets import show_card


class Sizes(QObject):
    def __init__(self, *widgets):
        super().__init__()
        self.seen = []
        for widget in widgets:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self.seen.append((watched.objectName(), event.size().height()))
        return False


@pytest.fixture
def column():
    app = QApplication.instance() or QApplication([])
    area = QScrollArea()
    area.setWidgetResizable(True)
    panel, inner = QWidget(), QWidget()
    outer = QVBoxLayout(panel)
    outer.addWidget(inner)
    outer.addStretch(1)
    stack = QVBoxLayout(inner)
    cards = []
    for name in ('one', 'two', 'three'):
        card = QFrame()
        card.setObjectName(name)
        QVBoxLayout(card).addWidget(QLabel('text\n' * 8))
        stack.addWidget(card)
        cards.append(card)
    cards[1].hide()
    area.setWidget(panel)
    area.resize(300, 200)
    area.show()
    app.processEvents()
    app.processEvents()
    yield app, area, cards
    area.close()
    area.deleteLater()


def test_a_card_joins_the_column_without_squeezing_the_others(column):
    app, area, (one, two, three) = column
    before = [one.height(), three.height()]
    panel = area.widget().height()
    sizes = Sizes(one, three)
    show_card(two, True)
    assert not two.isHidden() and two.height() == two.sizeHint().height() and area.widget().height() > panel
    places = [card.geometry() for card in (one, two, three)]
    app.processEvents()
    app.processEvents()
    assert places == [card.geometry() for card in (one, two, three)]
    assert [one.height(), three.height()] == before and not sizes.seen

    show_card(two, False)
    app.processEvents()
    app.processEvents()
    assert two.isHidden() and area.widget().height() == panel and not sizes.seen


def test_asking_again_or_before_the_column_is_shown_changes_nothing_else(column):
    app, area, (_one, two, _three) = column
    show_card(two, False)
    assert two.isHidden()
    area.hide()
    show_card(two, True)
    area.show()
    app.processEvents()
    assert two.isVisible()
