"""Only public generation events may feed the candidate stage."""
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from twobyteasr.caption_design import candidate_words as words
from twobyteasr.caption_design.theme_concept_dialog import ThemeConceptDialog


@pytest.mark.parametrize('stage,n', [('planning',0),('implementation',1),('technical_validation',2),('rendering',3),('',0)])
def test_no_false_progress(stage,n):
    state = dict(stage=stage, activity={'production_state':'尚未开始校验/渲染'})
    assert words.step_of(state)==n


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    old = app.property('reduceMotion')
    app.setProperty('reduceMotion', True)
    rows = [dict(id=f'planning-{i}', name=f'方向 {i}', pending=True, planning=True, composition='',
                 technical_status='pending') for i in (1,2)]
    dialog = ThemeConceptDialog(rows, {})
    dialog.resize(852,592)
    dialog.show()
    QTest.qWait(80)
    yield dialog
    dialog.close()
    dialog.deleteLater()
    app.setProperty('reduceMotion',old)
    app.processEvents()


def push(window, text):
    window.set_task_states({'planning-1':dict(stage='planning',status='running',
        activity=dict(preview=dict(name='山间落雨',keywords=['晨雾','微光'],colors=['#DABBCC'],text='细字悬在山前'),
                      public_summary='让字落在山脚的暗处',output_chars=len(text),raw_tail=text,
                      reasoning_content='PRIVATE',production_state='尚未开始校验/渲染'))})


def test_public_stream_and_cancel(window):
    push(window,'<b>literal</b>')
    page = window.picture.generation
    assert page.isVisible() and not page.timer.isActive()
    assert not window.note.isVisible()
    assert window.rail.steps.rows.step == 0
    assert window.primary.text()=='取消生成'
    assert '山间落雨' in page.accessibleName() and '晨雾' in page.accessibleName()
    assert '让字落在山脚的暗处' in page.accessibleName() and '细字悬在山前' in page.accessibleName()
    assert 'PRIVATE' not in page.accessibleName()
    stream = window.rail.steps.stream
    assert not stream.body.isVisible()
    stream.toggle.click()
    assert stream.body.toPlainText()=='<b>literal</b>'
    stream.pause.click()
    push(window,'updated')
    assert stream.body.toPlainText()=='<b>literal</b>'
    stream.pause.click()
    assert stream.body.toPlainText()=='updated'
    stream.pause.click()
    push(window,'[已隐藏]')
    assert stream.body.toPlainText()=='[已隐藏]'
    window.candidate_list.setCurrentRow(1)
    assert '山间落雨' not in page.accessibleName() and 'updated' not in stream.body.toPlainText()
    events=[]
    window.cancel_requested.connect(events.append)
    window.primary.click()
    assert events==['planning-2']


def test_latest_body_keeps_its_place_and_preview_hides_when_ready(window):
    push(window,'one\n'*60)
    stream=window.rail.steps.stream
    stream.toggle.click()
    QTest.qWait(40)
    bar=stream.body.verticalScrollBar()
    assert bar.maximum()>0
    bar.setValue(2)
    push(window,'two\n'*60)
    assert bar.value()==2 and stream.pause.isChecked()
    stream.pause.click()
    assert bar.value()==bar.maximum()
    window.update_concepts([dict(id='A',name='新稿',composition='纤细笔画',pending=True)],{})
    window.set_task_states({'A':dict(stage='rendering',status='running')})
    assert window.rail.steps.rows.step==3
    assert '纤细笔画' in window.picture.generation.accessibleName()
    window.set_task_states({'A':dict(status='cancelled')})
    assert not window.picture.generation.isVisible() and not window.rail.steps.isVisible()


def test_planning_summary_model_and_next_directions(window):
    event = dict(model='DeepSeek V4',transport_connected=True,public_summary='选象牙白 #ECF8FF。')
    state = dict(stage='planning',status='running',activity=event)
    window.set_task_states({'planning-1':state,'planning-2':state})
    assert '已连接' in window.picture.generation.accessibleName()
    assert 'DeepSeek V4' in window.picture.generation.accessibleName()
    assert '等待方向' in window.candidate_list.item(1).data(Qt.AccessibleTextRole)
    text = '把字放在海平面下方'
    event.update(output_chars=64,preview=dict(name='海风',text=text+'（#ECF8FF）。',colors=['#ECF8FF'],
                                              keywords=[text,'落雨','微光','落雨']))
    window.set_task_states({'planning-1':state})
    page=window.picture.generation
    assert '正文' in page.accessibleName() and '#ECF8FF' not in page.content[2]
    assert text not in page.content[4] and page.content[4].count('落雨')==1
    assert page.content[5] == ('#ecf8ff',)
    assert '#ECF8FF' not in window.rail.about.text()
