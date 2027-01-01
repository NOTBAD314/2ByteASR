"""Issues #26 / #28: the translation window finds, explains and repairs what a run did not finish.

A real workbench page and window, a fake service that records what was sent. The captions are made up: the
reporter's own project was not available.
"""
import json
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                save_project)
from twobyteasr.studio import studio_translation_dialog as dialogs
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.subtitle_rules import translation_failures as failures

LINES = ['今日はこのゲームをやっていきます', 'まずは装備を見ていきましょう', 'あ、敵が来た', 'ここで回復しておこう']
GOOD = '这一句已经翻译成中文了'


class Service:
    provider_id, model = 'fake', 'fake'

    def __init__(self):
        self.answers, self.drop, self.down, self.sent, self.before = {}, set(), False, [], None
        self.bodies = []

    def structured_complete(self, messages, _schema=None, **_options):
        body = json.loads(messages[-1]['content'])
        self.bodies.append(body)
        self.sent.append(list(body['output_ids']))
        if self.before:
            self.before()
        if self.down:
            raise RuntimeError('connection reset by peer')
        text = {row['id']: str(row.get('text', '')) for row in body['lines']}
        return {'items': [dict(id=cue_id, source_head=text[cue_id][:8], translation=self.answers.get(cue_id, GOOD))
                          for cue_id in body['output_ids'] if cue_id not in self.drop]}

    @property
    def asked(self):
        return {cue_id for call in self.sent for cue_id in call}


def _project(count=12, **special):
    project = SubtitleProject(media=StudioMedia(path='synthetic.mp4', duration_ms=count * 3000 + 5000),
        cues=[StudioCue(f'c{i}', i * 3000, i * 3000 + 2500, special.get(f'c{i}', LINES[i % 4]),
                        speaker_id='S01' if i % 3 == 1 else 'S00') for i in range(count)],
        speakers=[StudioSpeaker('S00', 'A'), StudioSpeaker('S01', 'B')])
    project.validate()
    project.generation_metadata['language'] = {'code': 'ja'}
    return project


@pytest.fixture
def service(monkeypatch):
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.providers import ai_providers, llm_config
    fake = Service()
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda *_a, **_k: fake)
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda *_a, **_k: False)
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY, 'selection', lambda *_a, **_k: SimpleNamespace(
        service='Fake', provider='fake', model='fake', transport='fixture', credential_ready=True,
        credential_source='fixture'))
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY, 'credential', lambda *_a, **_k: (True, 'fixture'))
    monkeypatch.setattr(dialogs, 'load_cache', dict)
    monkeypatch.setattr(dialogs, 'save_cache', lambda _cache: None)
    return fake


@pytest.fixture
def workbench(monkeypatch, tmp_path):
    """Opens the project from a file, as the app does: ``page.project`` is not the object that was handed in."""
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MpvCanvas, 'load', lambda *_a, **_k: None)
    monkeypatch.setattr(SubtitleStudioPage, '_generate_waveform', lambda *_a, **_k: None)
    pages = []

    def open_page(project):
        path = save_project(project, tmp_path / f'page{len(pages)}.2byteproj')
        page, ready = SubtitleStudioPage(), []
        pages.append(page)
        page.resize(1400, 850)
        page.show()
        page.open_project(path, on_ready=lambda: ready.append(1))
        end = time.monotonic() + 20
        while not ready and time.monotonic() < end:
            time.sleep(.005)
            app.processEvents()
        assert ready and page.cue_model.row_for_cue_id('c0') >= 0
        for _ in range(5):
            app.processEvents()
        return page
    yield open_page
    for page in pages:
        if getattr(page, '_translation_dialog', None) is not None:
            page._translation_dialog.close()
        page.close_page()
        page.close()
        page.deleteLater()
    app.processEvents()


def _saved(page):
    """Ctrl+S, and the file it wrote."""
    done = []
    page.project_controller.save(on_finished=lambda path, error: done.append(error))
    end = time.monotonic() + 20
    while not done and time.monotonic() < end:
        time.sleep(.005)
        QApplication.processEvents()
    assert done == [None]
    return page.session.project_path


def _edit(page):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'c10', {'text': 'an edit'}, 'an edit'))


def _window(page, scope='pending'):
    page._open_translation_dialog(scope=scope)
    QApplication.processEvents()
    return page._translation_dialog


def _settle(dialog):
    end = time.monotonic() + 30
    while dialog._thread is not None and time.monotonic() < end:
        time.sleep(.005)
        QApplication.processEvents()
    assert dialog._thread is None
    end = time.monotonic() + 2
    while dialog._stale.isActive() and time.monotonic() < end:
        time.sleep(.01)
        QApplication.processEvents()


def _run(dialog):
    dialog.start_button.click()
    _settle(dialog)


def _numbers(dialog):
    return {key: int(number.text()) for key, (cell, number) in dialog.run_numbers.cells.items() if not cell.isHidden()}


def _apply(project, service):
    st.apply_translation_result(project, st.translate(project, None, service, target='zh-Hans',
                                                      retry_wait=lambda _seconds: True))


def test_from_the_request_to_the_exported_srt(service, workbench, tmp_path):
    project = _project(c3='3時に集合ね')
    st.set_manual(project, 'c5', '人工翻的一句')
    service.answers, service.drop = {'c3': '四点集合', 'c9': 'What a nice day'}, {'c7'}
    page = workbench(project)
    project = page.project
    dialog = _window(page, 'all')
    _run(dialog)
    panel = dialog.failed_box
    assert panel.ids == ['c3', 'c7', 'c9'] and not dialog.failed_box.isHidden()
    assert _numbers(dialog) == dict(total=12, done=8, failed=3, manual=1)
    assert dialog.scope_buttons['pending'].count() == 3 and dialog.run_note.isHidden()

    seen = []
    for _ in range(4):                                             # round and round
        (dialog.locate_failed_button if panel.next_button.isHidden() else panel.next_button).click()
        assert page.selected_cue_id == page.timeline.selected_id == panel.opened
        assert page.timeline.playhead_ms == next(cue for cue in project.cues if cue.id == panel.opened).start_ms
        assert page.cue_table.currentIndex().row() == page.cue_model.row_for_cue_id(panel.opened) >= 0
        seen.append((panel.opened, panel.position.text()))
    assert seen == [('c3', '1/3'), ('c7', '2/3'), ('c9', '3/3'), ('c3', '1/3')]
    panel.previous_button.click()
    assert panel.opened == 'c9'
    panel.previous_button.click()
    panel.previous_button.click()
    texts = {key: value.text() for key, (_name, value) in panel.fields.items()}
    assert (texts['source'], texts['candidate']) == ('3時に集合ね', '四点集合')
    assert texts['verdict'] and 'number_mismatch' not in texts['verdict']

    steps = page.undo_stack.count()
    panel.adopt_button.click()                                     # the refused answer, as it is
    assert page.undo_stack.count() == steps + 1 and panel.ids == ['c7', 'c9']
    assert st.records_of(project)['c3']['origin'] == 'manual'
    assert not dialog.run_note.isHidden() and _numbers(dialog)['failed'] == 3        # the run's own number stands

    dialog.locate_failed_button.click()                            # the one after it, not the first again
    assert panel.opened == 'c7' and panel.adopt_button.isHidden()   # nothing came back: nothing to take over
    panel.edit_button.click()
    assert (page._caption_draft.target.cue_id, page._caption_draft.target.layer) == ('c7', 'translation')
    page.subtitle_edit_input.setPlainText('手改的译文')
    assert page._submit_caption_draft()
    _settle(dialog)
    assert panel.ids == ['c9'] and dialog.scope_buttons['pending'].count() == 1

    service.sent, service.answers = [], {'c9': '天气真好'}
    dialog.locate_failed_button.click()
    panel.retry_button.click()
    _settle(dialog)
    assert service.asked == {'c9'} and panel.ids == [] and dialog.failed_box.isHidden()
    assert st.records_of(project)['c5']['text'] == '人工翻的一句'

    again = load_project(_saved(page))
    from twobyteasr.exports.studio_subtitle_export import export_language_layers
    exported = export_language_layers(again, tmp_path, '成片', ('translation',))
    assert exported.missing_translation_ids == ()
    srt = next(tmp_path.glob('成片*.srt')).read_text(encoding='utf-8-sig')
    for words in ('四点集合', '手改的译文', '天气真好', '人工翻的一句'):
        assert words in srt
    assert srt.count('-->') == 12


def test_a_failed_retry_that_keeps_its_text_counts_once_and_is_still_there_after_reopening(service, workbench, tmp_path):
    project = _project(c3='3時に集合ね')
    service.answers = {'c3': '三点集合'}
    _apply(project, service)
    service.answers, service.drop = {'c3': '四点集合'}, {'c8'}
    page = workbench(project)
    project = page.project
    dialog = _window(page, 'all')
    _run(dialog)

    def check(dialog):
        assert dialog.failed_box.ids == ['c3', 'c8']
        assert '原来的译文还在' in dialog.failed_note.text()
        card = dialog.scope_buttons['pending']
        assert card.count() == 2 and '失败\u00a02' in card.detail.text()
        assert dialog.scope_buttons['all'].count() == 12
        card.setChecked(True)
        assert dialog._scope_ids() == ['c3', 'c8']                  # what the big number promises to send
    check(dialog)
    dialog.close()
    dialog = _window(page)
    check(dialog)
    assert _numbers(dialog) == dict(total=12, done=10, failed=2, manual=0)       # the run, from its record
    dialog.close()
    loaded = load_project(_saved(page))
    page = workbench(loaded)
    dialog = _window(page)
    check(dialog)
    dialog.locate_failed_button.click()
    assert page.selected_cue_id == 'c3' and dialog.failed_box.fields['kept'][1].text() == '三点集合'
    service.sent, service.answers, service.drop = [], {'c3': '三点集合'}, set()
    dialog.failed_box.retry_all_button.click()
    _settle(dialog)
    assert service.asked == {'c3', 'c8'} and dialog.failed_box.ids == []


def test_locate_says_what_it_changed_and_what_hides_the_caption(service, workbench):
    project = _project()
    project.cues.append(StudioCue('late', 6100, 8000, '3時に集合ね', speaker_id='S01'))     # not in time order
    service.answers, service.drop = {'late': '四点集合'}, {'c8'}
    _apply(project, service)
    page = workbench(project)
    project = page.project
    dialog = _window(page)
    panel = dialog.failed_box
    assert panel.ids == ['late', 'c8']
    page.cue_search.setText('敵')
    assert page.cue_model.row_for_cue_id('late') < 0
    dialog.locate_failed_button.click()
    assert page.selected_cue_id == 'late' and page.cue_model.row_for_cue_id('late') >= 0
    assert page.cue_search.text() == '' and '搜索' in panel.message.text()
    page._activate_filter('critical')
    assert page.cue_model.row_for_cue_id('c8') < 0
    panel.next_button.click()
    assert page.selected_cue_id == 'c8' and page.cue_model.row_for_cue_id('c8') >= 0
    assert page.cue_model.filter_status == 'all' and '显示全部' in panel.message.text()
    page._apply_subtitle_visibility('S01', False)
    panel.locate.emit('late')
    assert page.selected_cue_id == 'late' and '隐藏' in panel.message.text()
    assert 'S01' in page.timeline.hidden_speakers                    # hiding also decides what is exported


def test_locked_captions_are_shown_but_never_changed_or_sent(service, workbench):
    project = _project(c4='3時に集合ね')
    service.answers, service.drop = {'c4': '四点集合'}, {'c8'}
    _apply(project, service)
    page = workbench(project)
    project = page.project
    page.timeline.locked_speakers.add('S01')                          # c4's track
    dialog = _window(page)
    panel, steps = dialog.failed_box, page.undo_stack.count()
    dialog.locate_failed_button.click()
    assert panel.opened == page.selected_cue_id == 'c4'
    service.sent = []
    for button in (panel.adopt_button, panel.edit_button, panel.retry_button):
        button.click()
        _settle(dialog)
        assert '已锁定' in panel.message.text()
    assert page.undo_stack.count() == steps and service.sent == [] and panel.ids == ['c4', 'c8']
    service.drop = set()
    panel.retry_all_button.click()
    _settle(dialog)
    assert service.asked == {'c8'} and panel.ids == ['c4']


def test_uncertain_delivery_sends_no_second_request(service, workbench):
    page = workbench(_project(6))
    dialog = _window(page, 'all')
    service.down = True
    _run(dialog)
    ids = [cue.id for cue in page.project.cues]
    assert service.asked == set(ids) and dialog.failed_box.ids == ids
    assert 'connection' not in dialog.result_title.text() and _numbers(dialog)['done'] == 0
    service.down, service.sent = False, []
    dialog.failed_box.retry_all_button.click()
    _settle(dialog)
    assert service.sent == [] and dialog.scope_buttons['pending'].count() == len(ids)
    assert not page.project.generation_metadata.get('translations')


def test_everything_failed_and_a_cancelled_run_can_be_taken_up_again(service, workbench):
    project = _project(6)
    page = workbench(project)
    project = page.project
    dialog = _window(page, 'all')
    # A completed reply with missing items is distinct from uncertain delivery.
    service.drop = {cue.id for cue in project.cues}
    _run(dialog)
    assert dialog.failed_box.ids == [cue.id for cue in project.cues]
    assert 'connection' not in dialog.result_title.text() and _numbers(dialog)['done'] == 0
    service.drop, service.sent = set(), []
    service.before = lambda: dialog._cancel.set()
    dialog.failed_box.retry_all_button.click()
    _settle(dialog)
    left = dialog.scope_buttons['pending'].count()
    # The fake cancels while the request is running, then returns all six answers.
    # A subsequent command must reuse these paid results, never resubmit them.
    assert service.asked == {cue.id for cue in project.cues}
    service.before, service.sent = None, []
    dialog.scope_buttons['pending'].setChecked(True)
    if left:
        _run(dialog)
        assert service.sent == []
    assert project.generation_metadata['translations'] == {cue.id: GOOD for cue in project.cues}
    assert dialog.failed_box.ids == [] and dialog.scope_buttons['pending'].count() == 0


def test_a_kept_answer_is_checked_again_on_opening_without_a_request(service, workbench, monkeypatch):
    project = _project()
    real = st.validate_translation
    with monkeypatch.context() as patch:
        patch.setattr(st, 'validate_translation', lambda source, text, *a, **k:
                      'number_mismatch' if text == '旧规则退回的译文' else real(source, text, *a, **k))
        service.answers = {'c2': '旧规则退回的译文'}
        _apply(project, service)
    service.sent = []
    page = workbench(project)
    project = page.project
    assert list(st.failed_translations(project)) == ['c2']
    dialog = _window(page)
    assert service.sent == [] and dialog.failed_box.ids == [] and dialog.failed_box.isHidden()
    assert not dialog.news.isHidden() and '1 条通过' in dialog.news.text() and '数值相同' in dialog.news.text()
    assert st.records_of(project)['c2']['text'] == '旧规则退回的译文' and page.undo_stack.count() == 1
    page.undo_stack.undo()
    _settle(dialog)
    assert dialog.failed_box.ids == ['c2']                             # and it does not come back by itself
    dialog.failed_box.recheck_button.click()
    assert dialog.failed_box.ids == []


def _old_refusal(project, service, monkeypatch):
    real = st.validate_translation
    with monkeypatch.context() as patch:
        patch.setattr(st, 'validate_translation', lambda source, text, *a, **k:
                      'number_mismatch' if text == '旧规则退回的译文' else real(source, text, *a, **k))
        service.answers = {'c2': '旧规则退回的译文'}
        _apply(project, service)


def test_opening_the_window_never_clears_what_can_be_redone(service, workbench, monkeypatch):
    project = _project()
    _old_refusal(project, service, monkeypatch)
    page = workbench(project)
    _edit(page)
    page.undo_stack.undo()
    dialog = _window(page)
    assert page.undo_stack.canRedo() and dialog.failed_box.ids == ['c2'] and not dialog.failed_box.recheck_button.isHidden()
    dialog.failed_box.recheck_button.click()                           # asked for: written
    assert dialog.failed_box.ids == [] and not page.undo_stack.canRedo()


def test_an_undone_recheck_is_not_written_again_in_the_same_session(service, workbench, monkeypatch):
    project = _project()
    _old_refusal(project, service, monkeypatch)
    page = workbench(project)
    dialog = _window(page)
    assert dialog.failed_box.ids == [] and page.undo_stack.count() == 1
    page.undo_stack.undo()
    _edit(page)                                                       # nothing left to redo
    dialog.close()
    dialog = _window(page)
    assert dialog.failed_box.ids == ['c2'] and page.undo_stack.count() == 1 and dialog.failed_box.message.isHidden()
    assert st.records_of(page.project)['c2']['status'] == 'failed'
    dialog.failed_box.recheck_button.click()
    assert dialog.failed_box.ids == []


def test_a_good_text_is_kept_without_paying_after_a_run_that_failed(service, workbench):
    project = _project(6)
    st.set_manual(project, 'c5', '人工翻的一句')
    _apply(project, service)
    page = workbench(project)
    project = page.project
    dialog = _window(page, 'all')
    service.down = True
    _run(dialog)
    panel = dialog.failed_box
    assert panel.ids == ['c0', 'c1', 'c2', 'c3', 'c4'] and dialog.scope_buttons['pending'].count() == 5
    service.sent, steps = [], page.undo_stack.count()
    dialog.locate_failed_button.click()
    panel.keep_button.click()
    assert panel.ids == ['c1', 'c2', 'c3', 'c4'] and page.undo_stack.count() == steps + 1
    page.timeline.locked_speakers.add('S01')                           # c1 and c4
    panel.keep_all_button.click()
    assert panel.ids == ['c1', 'c4'] and page.undo_stack.count() == steps + 2
    page.timeline.locked_speakers.clear()
    panel.keep_all_button.click()
    assert panel.ids == [] and dialog.scope_buttons['pending'].count() == 0 and '2' in dialog.news.text()
    assert service.sent == [] and {record['origin'] for record in st.records_of(project).values()} == {'ai', 'manual'}
    page.undo_stack.undo()
    _settle(dialog)
    assert panel.ids == ['c1', 'c4']


def test_unsure_numbers_are_listed_to_look_at_and_never_count_as_failed(service, workbench, monkeypatch):
    project = _project()
    _apply(project, service)
    monkeypatch.setattr(failures, 'review_rows', lambda project, *, target=None: [
        dict(id=cue_id, reason='number_unsure', kind=failures.UNSURE, title='数字没法判断', detail='读法不只一种',
             source='一二三', candidate='', kept=GOOD) for cue_id in ('c1', 'c6')])
    page = workbench(project)
    project = page.project
    dialog = _window(page)
    panel = dialog.review_box
    assert dialog.failed_box.isHidden() and panel.ids == ['c1', 'c6'] and not panel.isHidden()
    assert dialog.scope_buttons['pending'].count() == 0 and '2\u00a0条待复核' in dialog.scope_buttons['pending'].detail.text()
    assert panel.retry_all_button.isHidden() and panel.recheck_button.isHidden()
    panel.locate_button.click()
    assert page.selected_cue_id == 'c1' and '读法不只一种' in panel.fields['verdict'][1].text()
    panel.adopt_button.click()
    assert panel.ids == ['c6'] and st.cue_status(project, 'c1') == 'manual' and page.undo_stack.count() == 1
    page.undo_stack.undo()
    _settle(dialog)
    assert panel.ids == ['c1', 'c6']


def test_an_edited_source_is_no_longer_that_failure_until_it_fails_again(service, workbench):
    project = _project(c3='3時に集合ね')
    service.answers = {'c3': '四点集合'}
    _apply(project, service)
    next(cue for cue in project.cues if cue.id == 'c3').text = '5時に集合ね'
    page = workbench(project)
    project = page.project
    dialog = _window(page)
    assert dialog.scope_buttons['pending'].count() >= 1 and 'c3' in dialog._scope_ids()
    assert service.sent and st.records_of(project)['c3'].get('text') != '四点集合'    # the old answer was not used
    _run(dialog)
    assert dialog.failed_box.ids == ['c3']
    dialog.locate_failed_button.click()
    assert dialog.failed_box.fields['source'][1].text() == '5時に集合ね'


def test_going_to_the_next_failure_does_not_look_at_the_whole_project_again(service, workbench, monkeypatch):
    project = _project()
    service.drop = {'c2', 'c5', 'c9'}
    _apply(project, service)
    page = workbench(project)
    project = page.project
    dialog = _window(page)
    calls, real = [], st.statuses
    monkeypatch.setattr(st, 'statuses', lambda *a, **k: calls.append(1) or real(*a, **k))
    dialog.locate_failed_button.click()
    dialog.failed_box.next_button.click()
    dialog.failed_box.previous_button.click()
    QApplication.processEvents()
    assert calls == [] and dialog.failed_box.opened == 'c2'


def test_old_projects_open_without_a_run_or_records(service, workbench):
    project = _project(4)
    project.generation_metadata['translations'] = {'c0': '早就有的译文'}
    page = workbench(project)
    project = page.project
    dialog = _window(page)
    assert dialog.result_card.isHidden() and dialog.failed_box.isHidden() and dialog.review_box.isHidden()
    assert dialog.scope_buttons['all'].count() == 4 and page.undo_stack.count() == 0


def test_the_english_window_keeps_the_locate_button_inside(service, workbench, monkeypatch):
    from twobyteasr import i18n
    monkeypatch.setattr(i18n, '_CURRENT_LANGUAGE_CACHE', 'en')
    service.drop = {'c2', 'c5'}
    project = _project()
    _apply(project, service)
    dialog = _window(workbench(project))
    assert dialog.overview.isVisible() and dialog.locate_failed_button.text().startswith('Locate')
    room = dialog._scroll.viewport()
    dialog.locate_failed_button.click()
    QApplication.processEvents()
    for button in (dialog.failed_box.next_button, dialog.failed_box.again_button, dialog.refine_check):
        assert button.isVisible() and button.mapTo(room, button.rect().topRight()).x() < room.width(), button.text()


# -- locked tracks --------------------------------------------------------------
S01 = {'c1', 'c4', 'c7', 'c10'}


def _kept(project, ids):
    """All that is stored about these translations, and how they look."""
    records, view = st.records_of(project), project.generation_metadata.get('translations') or {}
    looks = {cue.id: cue.appearance_override for cue in project.cues}
    return json.dumps([(cue_id, records.get(cue_id), view.get(cue_id), looks[cue_id]) for cue_id in sorted(ids)],
                      ensure_ascii=False, sort_keys=True)


def _lock(page, *tracks):
    """As a click on the lock in the track header does it."""
    from twobyteasr.studio.unified_caption_lock import toggle
    timeline = page.timeline
    for wrong in (set(tracks) - set(timeline.locked_speakers), set(timeline.locked_speakers) - set(tracks)):
        if wrong:
            toggle(timeline, wrong, locked=bool(wrong & set(timeline.locked_speakers)))
    assert set(timeline.locked_speakers) == set(tracks)


@pytest.mark.parametrize('scope', ['all', 'pending', 'selected'])
def test_a_run_neither_sends_nor_changes_what_is_locked(service, workbench, tmp_path, scope):
    project = _project()
    service.drop = {'c4', 'c8'}                                         # c4 is locked and failed, c8 only failed
    _apply(project, service)
    service.bodies.clear()
    service.drop, service.sent = set(), []
    service.answers = {cue.id: '重新翻的一句' for cue in project.cues}
    page = workbench(project)
    project = page.project
    page.selected_cue_ids = lambda: ['c1', 'c2', 'c3']
    dialog = _window(page, scope)
    before = _kept(project, S01)
    open_ids = {'all': {cue.id for cue in project.cues} - S01, 'pending': {'c8'}, 'selected': {'c2', 'c3'}}[scope]
    _lock(page, 'S01')
    _settle(dialog)
    card = dialog.scope_buttons[scope]
    assert card.isChecked() and card.count() == len(open_ids) and str(len(open_ids)) in dialog.start_button.text()
    steps = page.undo_stack.count()
    _run(dialog)
    assert service.asked == open_ids and _kept(project, S01) == before
    assert not S01.intersection(row['id'] for body in service.bodies for row in body['lines'])
    assert {cue_id for cue_id, text in project.generation_metadata['translations'].items() if text == '重新翻的一句'} == open_ids
    assert dialog.status.text() == '跳过锁定的字幕 %d 条，未发送。' % dict(all=4, pending=1, selected=1)[scope]
    done = page.undo_stack.count()
    assert done == steps + 1                                           # translation and bilingual view together
    page.undo_stack.setIndex(steps)
    assert _kept(project, S01) == before and '重新翻的一句' not in project.generation_metadata['translations'].values()
    page.undo_stack.setIndex(done)
    path = _saved(page)
    assert _kept(project, S01) == _kept(load_project(path), S01) == before
    _lock(page)
    _settle(dialog)
    assert dialog.scope_buttons['all'].count() == 12


def test_with_everything_locked_nothing_is_sent(service, workbench):
    project = _project(6)
    _apply(project, service)
    service.sent = []
    page = workbench(project)
    before = _kept(page.project, {cue.id for cue in page.project.cues})
    _lock(page, 'translation')
    dialog = _window(page, 'all')
    assert dialog.scope_buttons['all'].count() == 0
    steps = page.undo_stack.count()
    _run(dialog)
    assert service.sent == [] and page.undo_stack.count() == steps and '已锁定' in dialog.status.text()
    assert _kept(page.project, {cue.id for cue in page.project.cues}) == before


def test_a_track_locked_while_the_request_is_out_is_not_written(service, workbench):
    project = _project()
    _apply(project, service)
    service.answers, service.drop = {cue.id: '重新翻的一句' for cue in project.cues}, {'c4'}
    page = workbench(project)
    project = page.project
    dialog = _window(page, 'all')
    before = _kept(project, S01)
    service.before = lambda: project.studio_state.update(locked_speakers=['S01'])
    _run(dialog)
    view = project.generation_metadata['translations']
    assert _kept(project, S01) == before and view['c0'] == view['c11'] == '重新翻的一句'
    assert dialog.status.text() == '跳过锁定的字幕 4 条，翻译期间已锁定，未写入。'
    assert '已修改' not in dialog.status.text()
    assert dialog.failed_box.ids == []


def test_single_retranslation_and_ai_suggestions_respect_the_lock(service, workbench):
    from twobyteasr.studio.translation_actions import retranslate_cue
    project = _project()
    _apply(project, service)
    for cue_id in ('c0', 'c1'):
        st.set_manual(project, cue_id, '人工翻的一句')
    service.answers = {cue.id: '重新翻的一句' for cue in project.cues}
    page = workbench(project)
    project = page.project
    dialog = _window(page, 'all')
    _run(dialog)
    view = lambda: project.generation_metadata['translations']          # noqa: E731
    assert view()['c0'] == view()['c1'] == '人工翻的一句' and dialog.accept_suggestions_button.isVisible()
    _lock(page, 'S01')
    before, service.sent = _kept(project, S01), []
    assert retranslate_cue(page, 'c1', provider=service, sync=True) is False and service.sent == []
    dialog.accept_suggestions_button.click()
    assert view()['c0'] == '重新翻的一句' and _kept(project, S01) == before
    assert dialog.accept_suggestions_button.isVisible() and '锁住的 1 条' in dialog.status.text()
    _lock(page)
    dialog.accept_suggestions_button.click()
    assert view()['c1'] == '重新翻的一句' and not dialog.accept_suggestions_button.isVisible()
    service.before = lambda: project.studio_state.update(locked_speakers=['S01'])
    service.answers['c4'], before = '再翻一次', _kept(project, {'c4'})
    assert retranslate_cue(page, 'c4', provider=service, sync=True) is False
    assert service.asked == {'c4'} and _kept(project, {'c4'}) == before


def test_hand_commands_on_a_locked_translation_are_refused(service, workbench, monkeypatch):
    from twobyteasr.app import bunny_subtitle_tools
    from twobyteasr.app.bunny_tools import ToolError
    from twobyteasr.studio import studio_translation_edit as edit
    project = _project()
    _apply(project, service)
    page = workbench(project)
    _lock(page, 'S01')
    page.timeline.translation_selected_ids = {'c1'}
    QApplication.clipboard().setText('贴上来的译文')
    before, text, steps = _kept(page.project, S01), page.project.cues[1].text, page.undo_stack.count()
    assert edit.clear_translation(page) is False and edit.paste_translation(page) is False
    monkeypatch.setattr(bunny_subtitle_tools, '_studio', lambda _window: page)
    for layer in ('translation', 'original'):
        with pytest.raises(ToolError, match='第 2 条锁定了，未修改。请先在时间轴上解锁字幕或轨道。'):
            bunny_subtitle_tools._edit_cue(SimpleNamespace(_bunny_question=''), dict(number=2, layer=layer, text='改掉它'))
    assert _kept(page.project, S01) == before and page.project.cues[1].text == text and page.undo_stack.count() == steps
