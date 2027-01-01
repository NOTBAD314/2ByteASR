"""Recovery and live proofreading must not depend on the size of the last answer."""
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _StandalonePage
from twobyteasr.glossary.proofread_retention import REVIEW_KEY
from twobyteasr.glossary.studio_glossary_service import GlossaryReviewPreview
from twobyteasr.glossary.terminology import snapshot_from_pairs
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project_revision
from twobyteasr.projects.studio_revisions import FrozenBlob, StudioRevisionStore, thaw_json
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.studio.studio_text_tools import TextOccurrence


APP = QApplication.instance() or QApplication([])


def project(n=100):
    p = SubtitleProject(StudioMedia('', duration_ms=n*1000),
                        cues=[StudioCue(str(i), i*1000, i*1000+900, '古龙和火龙来到了精灵王国') for i in range(n)])
    p.validate()
    return p


def test_recovery_keeps_large_review_detached_even_when_words_change(tmp_path):
    p = project()
    # These word intervals belong to the edited timeline. Current readers
    # reject ambiguous old recordings instead of inferring a coordinate system.
    p.render_settings['_cue_domain'] = 'timeline'
    p.studio_state[REVIEW_KEY] = dict(version=1, round_id='round',
        rows={c.id: dict(base=c.text, issues=[dict(reason='候选'*32)]) for c in p.cues})
    p.studio_state['caption_timeline'] = dict(instances={'0': dict(words=[])})
    page = SimpleNamespace(_revision_store=StudioRevisionStore(p))
    before = capture_manual_save(page, p, 1)
    frozen = dict(before.studio_state.items)[REVIEW_KEY]
    assert isinstance(frozen, FrozenBlob)
    p.studio_state['caption_timeline']['instances']['0']['words'].append(dict(text='古'))
    middle = capture_manual_save(page, p, 2)
    assert dict(middle.studio_state.items)[REVIEW_KEY] is frozen
    p.studio_state[REVIEW_KEY]['rows']['0']['issues'][0]['reason'] = '人工'
    after = capture_manual_save(page, p, 3)
    assert thaw_json(frozen)['rows']['0']['issues'][0]['reason'] == '候选'*32
    assert thaw_json(after.studio_state) == p.studio_state
    path, _ = save_project_revision(after, tmp_path/'review.2byteproj')
    assert load_project(path).studio_state[REVIEW_KEY] == p.studio_state[REVIEW_KEY]


@pytest.fixture
def page():
    p = project()
    w = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    w._project = p
    w._standalone = _StandalonePage(p)
    w._bind_stack(w._standalone.session.undo_stack)
    w._build_rows(p, start_checks=False)
    w._snapshot = snapshot_from_pairs([('古龙', '骨龙')])
    w._apply_filter()
    yield w, p
    w._save_timer.stop()
    w._rematch_timer.stop()
    if hasattr(w, '_local_timer'):
        w._local_timer.stop()
    w.shutdown()
    w.deleteLater()
    APP.processEvents()


def preview(ids):
    return GlossaryReviewPreview(tuple(
        TextOccurrence(key, int(key)*1000, '古龙', '骨龙', (0, 2), source='ai_review', content_evidence_verified=True)
        for key in ids), dict(successful_cues=len(ids), run_state='completed'))


@pytest.mark.parametrize('cancel', [False, True])
def test_ai_answer_delivered_on_gui_one_slice_at_a_time(page, monkeypatch, cancel):
    w, p = page
    calls, chunks = [], []
    def stand_in(_, ids, *args, **kwargs):
        calls.append(len(ids))
        return preview(ids)
    w.ai_stand_in = stand_in
    original = w._show_result
    def display(result, *args, **kwargs):
        chunks.append((len(result.hits), QThread.currentThread() == APP.thread()))
        original(result, *args, **kwargs)
        if len(chunks) == 1:
            if cancel:
                w._cancel_run()
            else:
                w._edit_committed('76', '已人工修改')
    monkeypatch.setattr(w, '_show_result', display)
    w._run(True, list(w._by_id))
    deadline = time.monotonic() + 5
    while w._worker is not None and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(.002)
    assert w._worker is None and calls == [100]
    assert chunks == ([(48, True)] if cancel else [(48, True), (48, True), (4, True)])
    assert w._by_id['0']['issues'] and not w._by_id['76']['issues']
    assert p.cues[0].text.startswith('古龙')
    if cancel:
        assert w.ai_review_outcome == 'cancelled' and not w._by_id['99']['issues']
    else:
        assert p.cues[76].text == '已人工修改' and w._by_id['99']['issues']
        assert w.ai_review_outcome == 'complete'


def test_inline_draft_survives_late_results_and_cache_rebinds_hits(page):
    w, p = page
    w.resize(1400, 800)
    w.show()
    w.filter_buttons['suggested'].setChecked(True)
    texts = {c.id: c.text for c in p.cues}
    w._show_result(preview(list(texts)), p, True, texts)
    APP.processEvents()
    w.list.grab()
    marked = [owner for _, action, owner, _ in w.list._hit_boxes if action == 'mark']
    assert len(set(marked)) >= 2
    w.list.ensure_visible('50')
    w.list.current = '50'
    w.list.start_edit('50', '输入中的文字')
    anchor = w.list._top_anchor()[0]
    w._show_result(preview([]), p, True, texts, {'50'})
    APP.processEvents()
    assert w.list._top_anchor()[0] == anchor and w.list.current == '50'
    assert w.list.editing() == '50' and w.list.editor.text() == '输入中的文字'
    w.list.cancel_edit()


def test_undo_across_batches_does_not_replace_unrelated_review(page):
    w, p = page
    texts = {c.id: c.text for c in p.cues}
    w._show_result(preview(['0']), p, True, texts, {'0'})
    former = p.studio_state[REVIEW_KEY]
    w._toggle_issue('0', 0)
    assert not former['rows']['0']['issues'][0]['checked']
    w._show_result(preview(['80']), p, True, texts, {'80'})
    w._toggle_issue('80', 0)
    w._undo()
    assert [p.cues[i].text[:2] for i in (0, 80)] == ['骨龙', '古龙']
    w._undo()
    assert set(p.studio_state[REVIEW_KEY]['rows']) == {'0', '80'}
    w._redo()
    w._redo()
    assert all(p.cues[i].text.startswith('骨龙') for i in (0, 80))


def test_undo_review_round_rejects_later_slices_even_if_text_is_unchanged(page, monkeypatch):
    from PySide6.QtCore import QTimer
    from twobyteasr.glossary.proofread_retention import review_state
    w, p = page
    texts = {c.id: c.text for c in p.cues}
    w._show_result(preview(['5']), p, True, texts, {'5'})
    original_round = review_state(p)['round_id']
    w.ai_stand_in = lambda _, ids, *args, **kwargs: preview(ids)
    calls = []
    original = w._show_result

    def display(result, *args, **kwargs):
        calls.append(len(result.hits))
        original(result, *args, **kwargs)
        if len(calls) == 1:
            QTimer.singleShot(0, w._undo)

    monkeypatch.setattr(w, '_show_result', display)
    w._restart_review(True, list(texts))
    deadline = time.monotonic() + 5
    while w._worker is not None and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(.002)
    APP.processEvents()
    assert w._worker is None and review_state(p)['round_id'] == original_round
    assert calls == [48]
    assert set(review_state(p)['rows']) == {'5'}
    assert w._by_id['5']['issues'] and not w._by_id['0']['issues'] and not w._by_id['99']['issues']
    w._redo()
    assert review_state(p)['round_id'] != original_round
    assert w._by_id['0']['issues'] and not w._by_id['99']['issues']
    assert calls == [48]
    assert {c.id: c.text for c in p.cues} == texts
