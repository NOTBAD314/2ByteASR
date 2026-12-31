"""Every way to a translation, from the button to the file: what the window calls done is in every layer, and stays there."""
import pytest

from tests import translation_layers as walk
from tests.translation_layers import SAID, LINES
from scripts.fixed_ai_service import FixedAIService


@pytest.fixture
def service(monkeypatch):
    found = FixedAIService(SAID)
    walk.use(found, monkeypatch)
    yield found
    found.close()


def one(page, service):
    from twobyteasr.studio.translation_actions import retranslate_cue
    page.select_cue('c2')
    assert retranslate_cue(page, 'c2')
    assert walk.pump(30, lambda: 'c2' not in page._retranslating_cue_ids)
    assert walk.in_python(page)['c2']['translation'] == SAID[LINES['c2']]


def selected(page, service):
    walk.translated(page, 'selected', ['c1', 'c4'])
    assert service.asked == [['c1', 'c4']]


def pending(page, service):
    page.cue_controller.set_translation('c0', '早')
    walk.translated(page, 'pending')
    assert 'c0' not in service.asked[0] and len(service.asked[0]) == 7


def everything(page, service):
    walk.translated(page, 'all')
    assert [row['translation'] for row in walk.in_python(page).values()] == list(SAID.values())


def again(page, service):
    walk.translated(page, 'all')
    walk.closed(page)
    service.table = {text: '新译：' + words for text, words in SAID.items()}
    from twobyteasr.subtitle_rules.recognition_translation import cache_path
    cache_path().unlink(missing_ok=True)
    walk.translated(page, 'all')
    assert walk.in_python(page)['c5']['translation'] == '新译：刚才好险'


def failed_then_retried(page, service):
    """Two captions come back empty; only they are sent again."""
    service.table = {**SAID, LINES['c3']: '', LINES['c6']: ''}
    dialog = walk.translated(page, 'all')
    assert dialog._failed_ids == ['c3', 'c6'], dialog.status.text()
    service.table, sent = dict(SAID), len(service.asked)
    dialog._retry(['c3', 'c6'])
    walk.settle(dialog)
    assert service.asked[sent:] == [['c3', 'c6']] and not dialog._failed_ids


def suggestion_taken(page, service):
    """A person's wording stays until the person takes the one of the service."""
    page.cue_controller.set_translation('c5', '我自己翻的')
    dialog = walk.translated(page, 'all')
    assert walk.in_python(page)['c5']['translation'] == '我自己翻的'
    dialog.accept_suggestions_button.click()
    assert walk.in_python(page)['c5'] == dict(text=LINES['c5'], translation='刚才好险', record='刚才好险', origin='manual', status=None)


def typed(page, service):
    walk.translated(page, 'all')
    walk.closed(page)
    page.cue_controller.set_translation('c1', '今天开门')
    assert walk.in_python(page)['c1']['origin'] == 'manual'


WAYS = dict(one=one, selected=selected, pending=pending, everything=everything, again=again, failed_then_retried=failed_then_retried,
            suggestion_taken=suggestion_taken, typed=typed)


@pytest.mark.parametrize('start', ['fresh', 'after a cut and a save'])
@pytest.mark.parametrize('way', WAYS)
def test_translated_saved_opened_again_undone_and_exported(tmp_path, monkeypatch, service, way, start):
    walk.needs_writer()
    path = walk.film(tmp_path)
    with walk.opened(path, monkeypatch) as page:
        if start != 'fresh':
            from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
            push_playhead_edit(page.undo_stack, page.project, 'split', 5000, page=page)
            page.flush_autosave()
            walk.save(page, 'before')
        before, steps = walk.agree(page, 'before'), page.undo_stack.count()
        WAYS[way](page, service)
        walk.closed(page)
        after, saved, kind = walk.everywhere(page, way, tmp_path)
        assert kind == b'2BYTES01'
        walk.back_and_forth(page, before, after, way, page.undo_stack.count() - steps)
        page.cue_controller.set_translation('c7', '再见啦')        # unsaved, then the automatic save
        recovery = walk.recovery_point(page, way)
        assert walk.in_file(recovery)['c7']['translation'] == '再见啦'
        page.undo_stack.undo()
        walk.save(page, 'at the end')
    with walk.opened(saved, monkeypatch) as page:
        walk.same(walk.agree(page, 'opened again'), after, f'{way}: opened again')
        page.cue_controller.set_translation('c0', '早安')
        walk.everywhere(page, f'{way}, the next edit', tmp_path)
