"""F91: after 「全部改好」 in the proofreading page, undo does nothing on the Rust line.

The step leaves a receipt that names the AI service. The identity of a service holds a tuple (its capabilities); the history
keeps that as a list, so "is the field still what this step wrote" is never true and the step is refused. The history goes
back to where it was, the words stay changed, and the page says 「已撤销」. Without a receipt of the AI undo works.
"""
from types import SimpleNamespace

from tests import translation_layers as walk
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _issue
from twobyteasr.glossary.proofread_decisions import StartProofreadRoundCommand


def words(page):
    return [cue.text for cue in page.project.cues][:3]


def adopted(tmp_path, monkeypatch, *, new_round=True, arrive=True, receipt=None, drawer=False):
    path = walk.film(tmp_path)
    with walk.opened(path, monkeypatch) as page:
        walk.pump(.4)
        review = GlossaryProofreadPage(SimpleNamespace(studio_page=page))
        try:
            review._project, review._project_path = page.project, str(path)
            review._bind_stack(page.undo_stack)
            if new_round:
                page.undo_stack.push(StartProofreadRoundCommand(page.project, changed=page._changed))
            review._build_rows(page.project, start_checks=False)
            before = words(page)
            review._by_id['c1']['issues'] = [_issue('ai', (0, 5), 'Today', 'Tonight', checked=False)]
            if arrive:
                review._apply_filter()              # as when an answer arrives
            review._receipt = receipt
            at = page.undo_stack._bind() and page.undo_stack.graph['head']
            review._set_all(True)
            walk.pump(.3)
            assert words(page)[1] == 'Tonight we open the gate', review.status.text() if hasattr(review, 'status') else ''
            if receipt:
                current = page.project.generation_metadata['glossary_review_jobs'][-1]
                assert current['provider']['capabilities'] == ['chat', 'json']
                assert receipt['provider']['capabilities'] == ('chat', 'json')
            def refuse_once(action):
                from twobyteasr.projects.unified_document import attached
                owner = attached(page.project)
                def current():
                    return owner.head, page.undo_stack.graph['head'], page.undo_stack.index(), words(page)
                state = current()
                def refused(*args, **kwargs):
                    raise RuntimeError('F91-denied')
                with monkeypatch.context() as blocker:
                    blocker.setattr(type(owner), 'checkout', refused)
                    action()
                    assert current() == state
                    assert 'F91-denied' in review.status_label.text()
            if drawer:
                page.undo_stack.checkout(at)
            else:
                if receipt:
                    refuse_once(review._undo)
                review._undo()
            walk.pump(.5)
            said = page.save_state.text()
            assert page.undo_stack.graph['head'] == at, said
            assert words(page) == before, said
            if drawer:
                return
            if receipt:
                refuse_once(review._redo)
            review._redo()
            walk.pump(.5)
            assert words(page)[1] == 'Tonight we open the gate'
        finally:
            review._save_timer.stop(), review._rematch_timer.stop()
            review.shutdown(), review.deleteLater()


def test_undo_after_adopting_in_a_new_round(tmp_path, monkeypatch):
    adopted(tmp_path, monkeypatch, new_round=True)


def test_undo_after_adopting_without_a_new_round(tmp_path, monkeypatch):
    adopted(tmp_path, monkeypatch, new_round=False)


def test_undo_when_nothing_was_written_beside_the_history(tmp_path, monkeypatch):
    adopted(tmp_path, monkeypatch, new_round=True, arrive=False)


def test_undo_after_an_answer_of_the_ai(tmp_path, monkeypatch):
    """The receipt of a real run names the service. Its identity holds a tuple, which a file and the history make a list."""
    adopted(tmp_path, monkeypatch, receipt=dict(job_id='j', provider=identity(), asr_run=False))


def test_back_to_before_it_in_the_history_drawer(tmp_path, monkeypatch):
    adopted(tmp_path, monkeypatch, receipt=dict(job_id='j', provider=identity(), asr_run=False), drawer=True)


def identity():
    from twobyteasr.providers.asr_provider_snapshot import ProviderSnapshot
    import dataclasses
    needed = {f.name: '' for f in dataclasses.fields(ProviderSnapshot)
              if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
    found = ProviderSnapshot(**{**needed, 'capabilities': ('chat', 'json')}).public_identity()
    return found


def test_refused_history_change_is_not_reported_as_success():
    statuses = []
    stack = SimpleNamespace(index=lambda: 2, canUndo=lambda: True, canRedo=lambda: True,
                            undoText=lambda: 'item', redoText=lambda: 'item',
                            undo=lambda: None, redo=lambda: None)
    page = SimpleNamespace(list=SimpleNamespace(commit_pending_edit=lambda: None),
                           _live_stack=lambda: stack, _set_status=statuses.append,
                           _refusal=lambda: 'refused')
    GlossaryProofreadPage._undo(page)
    GlossaryProofreadPage._redo(page)
    assert statuses == ['refused', 'refused']
