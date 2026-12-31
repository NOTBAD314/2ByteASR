from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from tests.test_proofread_retention import page, APP


def test_the_second_press_of_a_double_click_never_answers_the_next_remark(page):
    w, p = page
    w.resize(1400, 850)
    w.show()
    w.list.current = 'middle'       # its proposals are written out under the sentence looked at
    APP.processEvents()
    def point():
        w.list.repaint()
        return next(rect.center().toPoint() for rect, action, key, index in w.list._hit_boxes
                    if action == 'check' and key == 'middle')
    original = p.cues[0].text
    QTest.mouseClick(w.list, Qt.LeftButton, pos=point())
    assert p.cues[0].text == '大骨龙和火龙来了'
    # The next remark has slid to where the first one was: the second press of the same double click leaves it alone.
    QTest.mouseDClick(w.list, Qt.LeftButton, pos=point())
    assert p.cues[0].text == '大骨龙和火龙来了' and not w.list.editing()
    assert w._live_stack().count() == 1
    QTest.mouseClick(w.list, Qt.LeftButton, pos=point())
    assert p.cues[0].text == '大骨龙和火笼来了'
    assert w._live_stack().count() == 2
    w._undo(); w._undo()
    assert p.cues[0].text == original
