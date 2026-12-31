from copy import deepcopy

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from tests.test_listen_candidates import project
from tests.test_listen_check_ui import studio, sample, enter
from tests.test_studio_manual_save import drain
from twobyteasr.projects.studio_project import load_project
from twobyteasr.studio.caption_trace import inspect_caption
from twobyteasr.studio.caption_trace_ui import CaptionTraceDialog, difference
from twobyteasr.studio.studio_translation_edit import build_cue_list_menu
from twobyteasr.subtitle_rules.subtitle_translation import set_manual, read_records
from twobyteasr.timeline.studio_commands import split_cue_command, merge_cues_command


def fixture():
    p = sample()
    p.cues[0].original_text = p.cues[0].text
    p.cues[0].text = '人工定稿'
    return p


def select(dialog, prefix):
    index = next(i for i, s in enumerate(dialog.trace.stages) if s.name.startswith(prefix))
    dialog.list.setCurrentRow(index)
    return dialog.trace.stages[index]


def answer(dialog, yes=True, during=None):
    seen = []
    def click():
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox):
            seen.append(box.defaultButton() == box.button(QMessageBox.Cancel))
            if during:
                during()
            box.button(QMessageBox.Yes if yes else QMessageBox.Cancel).click()
    QTimer.singleShot(30, click)
    dialog.confirm()
    assert seen == [True]


def test_routes(studio):
    page = studio(sample())
    menu = QMenu(page)
    build_cue_list_menu(page, menu, 'c0')
    action = next(a for a in menu.actions() if '追溯' in a.text())
    action.trigger()
    QApplication.processEvents()
    dialog = page.findChild(CaptionTraceDialog)
    assert dialog.isVisible() and dialog.key == 'c0'
    dialog.reject()
    QTest.qWait(25)
    control, _ = enter(page)
    assert control.strip.trace_button.isVisible()
    control.strip.trace_button.click()
    QApplication.processEvents()
    dialog = page.findChild(CaptionTraceDialog)
    assert dialog.isVisible() and dialog.key == control.current_item()['cue_id']
    dialog.reject()


def test_restore_save(studio, monkeypatch):
    page = studio(fixture())
    p = page.project
    before = deepcopy(p.asr_evidence['segment:1'])
    dialog = CaptionTraceDialog(page, 'c0')
    dialog.show()
    value = select(dialog, '原始 ASR').value
    assert value and value != '人工定稿'
    answer(dialog, False)
    assert inspect_caption(p, 'c0').original == '人工定稿'
    answer(dialog)
    assert inspect_caption(p, 'c0').original == value, dialog.message.text()
    page.undo_stack.undo()
    assert inspect_caption(p, 'c0').original == '人工定稿'
    page.undo_stack.redo()
    assert inspect_caption(p, 'c0').original == value
    from twobyteasr.projects.unified_document import FrozenTicket
    path = page.session.project_path
    old = path.read_bytes()
    def save():
        done = []
        assert page.project_controller.save(on_finished=lambda path, error: done.append(error))
        drain(page)
        assert len(done) == 1
        return done[0]
    with monkeypatch.context() as patch:
        def interrupt(ticket):
            raise OSError('simulated interruption')
        patch.setattr(FrozenTicket, 'read', interrupt)
        assert save()
        assert path.read_bytes() == old and not page.undo_stack.isClean()
    assert not save()
    reopened = load_project(path)
    assert inspect_caption(reopened, 'c0').original == value
    assert reopened.asr_evidence['segment:1'] == before


def test_late_lock_replacement_and_interruption(studio, monkeypatch):
    page = studio(fixture())
    dialog = CaptionTraceDialog(page, 'c0')
    dialog.show()
    answer(dialog, during=lambda: page.timeline.locked_speakers.add('S00'))
    assert inspect_caption(page.project, 'c0').original == '人工定稿'
    page.timeline.locked_speakers.discard('S00')
    with monkeypatch.context() as patch:
        def interrupt(*args, **kwargs):
            raise OSError('disk full')
        patch.setattr(type(page.cue_controller), 'set_text', interrupt)
        answer(dialog)
        assert '未确认' in dialog.message.text()
    answer(dialog, during=lambda: page.cue_controller.set_translation('c0', '新回复'))
    assert inspect_caption(page.project, 'c0').original == '人工定稿'
    assert not dialog.current()
    other = studio(fixture(), name='other')
    dialog.page = other
    assert not dialog.current()
    assert inspect_caption(other.project, 'c0').original == '人工定稿'
    dialog.reject()


def test_manual_empty(studio):
    p = fixture()
    set_manual(p, 'c0', '人工旧译')
    set_manual(p, 'c0', '')
    page = studio(p)
    dialog = CaptionTraceDialog(page, 'c0')
    dialog.show()
    assert '人工留空' in select(dialog, '翻译').detail
    assert select(dialog, '历史译文').value == '人工旧译'
    answer(dialog, False)
    assert read_records(page.project)['c0']['cleared']
    answer(dialog)
    assert inspect_caption(page.project, 'c0').translation == '人工旧译'
    page.undo_stack.undo()
    assert read_records(page.project)['c0']['cleared']
    page.undo_stack.redo()
    assert inspect_caption(page.project, 'c0').translation == '人工旧译'


def test_ownership():
    p = project(['甲乙', '丙丁'])
    split_cue_command(p, 'c0', 1500, '甲', '乙').redo()
    right = p.cues[1].id
    merge_cues_command(p, [right, 'c1']).redo()
    merged = inspect_caption(p, p.cues[1].id)
    assert 'c0' in merged.stages[0].detail and right in merged.stages[0].detail
    assert 'segment:2' in str(merged)
    assert not any(s.value for s in merged.stages if s.name.startswith('原始'))
    p.asr_evidence = {}
    p.cues[0].evidence_refs = []
    assert inspect_caption(p, 'c0').stages[0].detail == '无记录'
    assert '&lt;' in difference('<', '>')


def test_spans_and_decisions():
    p = project(['甲乙', '丙丁'])
    p.cues[0].original_text = '乙丙'
    p.generation_metadata['segmentation_source_spans'] = {'cues': {'c0': {'parts': [
        dict(source_id=1, char_start=1, char_end=2, raw_text='乙'),
        dict(source_id=2, char_start=0, char_end=1, raw_text='丙')]}}}
    p.studio_state['glossary_proofread_decisions'] = {'c0': [
        dict(state='ignored', original='甲', replacement='假')]}
    trace = inspect_caption(p, 'c0')
    assert 'ignored' in str(trace)
    assert next(s for s in trace.stages if s.name.startswith('断句')).value == '乙丙'
    assert '0.250' in str(trace)
    p.generation_metadata['segmentation_source_spans']['cues']['c0']['parts'][1]['char_end'] = 10
    assert next(s for s in inspect_caption(p, 'c0').stages if s.name.startswith('断句')).value is None


def test_late_response_cannot_replace_manual_blank():
    from tests.test_subtitle_translation import make_project, run, FakeProvider
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result
    p = make_project()
    pending = run(p, FakeProvider(), ['c0'])
    set_manual(p, 'c0', '校订译文')
    set_manual(p, 'c0', '')
    apply_translation_result(p, pending)
    assert read_records(p)['c0']['cleared']
    assert '人工留空' in str(inspect_caption(p, 'c0'))
    assert 'c0' not in p.generation_metadata['translations']


def test_dense_and_alignment():
    p = project(['汉字'] * 1000)
    p.cues[0].evidence_refs.append('cue-align:c0')
    p.asr_evidence['cue-align:c0'] = dict(words=[dict(text='汉', start_ms=0, end_ms=230)])
    p.generation_metadata['asr_replacement_receipts'] = {
        'temp': dict(source_ids=[1], final_ids=['c0', 'c9'], status='needs_confirmation')}
    trace = inspect_caption(p, 'c0')
    assert '0–230 ms' in str(trace) and 'needs_confirmation' in str(trace)
    assert 'temp → c0, c9' in str(trace)
    assert 'segment:1000' in str(inspect_caption(p, 'c999'))
    assert 'segment:501' in str(inspect_caption(p, 'c500'))

def test_position_and_clipped_audio():
    from twobyteasr.studio.caption_trace_ui import audio_position
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    p = project(['甲乙'])
    part = sequence_of(p).segments[0]
    part.source_in_ms = 1000
    part.source_out_ms = 3000
    part.timeline_out_ms = 1000
    assert audio_position(p, 900, 0) is None
    assert audio_position(p, 1500, 0) == 250
    assert audio_position(p, 3000, 0) is None


def test_foreign_menu_and_stale_generation(studio):
    page = studio(fixture())
    menu = QMenu(page)
    build_cue_list_menu(page, menu, 'c0')
    action = next(a for a in menu.actions() if '追溯' in a.text())
    old = CaptionTraceDialog(page, 'c0')
    other = studio(fixture(), name='second')
    assert other.project is not page.project
    from types import SimpleNamespace
    old.page = SimpleNamespace(project=other.project, session=page.session)
    assert not old.current()
    old.page = SimpleNamespace(project=page.project, session=SimpleNamespace(generation=old.generation+1))
    assert not old.current()
    assert action.isEnabled()


def test_listen_records_and_suggestions_not_decisions():
    from twobyteasr.subtitle_rules.current_issues import DECISIONS
    from twobyteasr.subtitle_rules.listen_candidates import item_id
    p = fixture()
    p.studio_state[DECISIONS] = {item_id('tail', 'c0', 0, '字'): dict(
        made_by='user', decision='correct', text_before='旧', text_after='新')}
    p.studio_state['glossary_proofread_review'] = dict(version=1, rows={'c0': dict(
        layer='original', base='校对稿', issues=[dict(original='甲', replacement='乙', checked=True)])})
    trace = inspect_caption(p, 'c0')
    assert next(s for s in trace.stages if s.name == '人工听校').value == '新'
    assert next(s for s in trace.stages if s.name == '校对决定').detail == '无记录'
    assert next(s for s in trace.stages if s.name == '词库与建议').value is None
    assert '旧' not in str(inspect_caption(p, 'c1'))
    assert trace.original == '人工定稿'
