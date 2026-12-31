"""One answer that is odd, one batch that breaks, one cache that cannot be written: the other paid answers are kept."""
import re

import pytest

from scripts.fixed_ai_service import FixedAIService
from tests import translation_layers as walk
from tests.translation_layers import LINES, SAID

ALL = {cue_id: SAID[words] for cue_id, words in LINES.items()}


@pytest.fixture
def service(monkeypatch):
    found = FixedAIService(SAID)
    walk.use(found, monkeypatch)
    yield found
    found.close()


def shown(page):
    return {cue_id: row['translation'] for cue_id, row in walk.agree(page, 'shown').items()}


@pytest.mark.parametrize('odd, kept', [('注意\ud83d左边', '注意左边'), ('注意\x00左边', '注意左边'), ('\ufeff注意\x07左边', '注意左边'),
                                       ('注意\u2028左边', '注意\n左边')])
def test_a_character_no_file_can_hold_costs_no_answer(tmp_path, monkeypatch, service, odd, kept):
    walk.needs_writer()
    service.table = {**SAID, LINES['c2']: odd}
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        walk.translated(page)
        walk.closed(page)
        assert shown(page) == {**ALL, 'c2': kept}
        path = walk.save(page, odd)
        assert walk.in_file(path)['c2']['translation'] == kept


def test_a_cache_that_cannot_be_written_costs_no_answer(tmp_path, monkeypatch, service):
    walk.needs_writer()
    from twobyteasr.studio import studio_translation_dialog as window
    def broken(_cache):
        raise UnicodeEncodeError('utf-8', '\ud83d', 0, 1, 'on purpose')
    monkeypatch.setattr(window, 'save_cache', broken)
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        walk.translated(page)
        assert shown(page) == ALL


@pytest.mark.parametrize('kind', ['cut', 'cut streamed', 'dead streamed'])
def test_the_finished_captions_of_an_answer_that_was_cut_off_are_kept(tmp_path, monkeypatch, service, kind):
    kind, streamed = kind.split()[0], 'streamed' in kind
    if streamed:
        from twobyteasr.providers import ai_providers
        whole = ai_providers.OpenAICompatibleProvider._complete_once
        def once(self, *args, **options):
            self.endpoint['relay_stream'] = 'on'
            return whole(self, *args, **options)
        monkeypatch.setattr(ai_providers.OpenAICompatibleProvider, '_complete_once', once)
    service.plan = [f'{kind}:3']
    result = translate(loaded(tmp_path))
    assert {key: item.text for key, item in result.translations.items()} == ALL and not result.failed
    # c4 is asked again although it is whole: the caption before a missing one may hold the words of both.
    assert service.asked == [list(LINES), ['c4', 'c5', 'c6', 'c7']]


def test_an_answer_wrapped_in_talk_is_not_paid_for_twice(tmp_path, monkeypatch, service):
    service.plan = ['talk'] * 9
    result = translate(loaded(tmp_path))
    assert {key: item.text for key, item in result.translations.items()} == ALL and not result.failed
    assert service.asked == [list(LINES)]


def test_one_broken_line_costs_that_line_only(tmp_path, monkeypatch, service):
    service.plan = ['quotes']
    result = translate(loaded(tmp_path))
    assert {key: item.text for key, item in result.translations.items()} == ALL and not result.failed
    assert service.asked == [list(LINES), ['c4']]


def test_the_window_says_why_when_the_service_is_down_or_resting(tmp_path, monkeypatch, service):
    walk.needs_writer()
    service.plan = ['status:503'] * 9
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        for expected in ('503', r'先暂停发送，\d+ 秒后可以再试'):
            dialog = walk.window(page, 'pending')
            dialog.start_button.click()
            walk.settle(dialog)
            assert re.search(expected, dialog.status.text())
            walk.closed(page)


def test_a_service_that_says_slow_down_is_asked_again(tmp_path, monkeypatch, service):
    service.plan = ['status:429']
    result = translate(loaded(tmp_path), max_items=4, workers=1)
    assert {key: item.text for key, item in result.translations.items()} == ALL and not result.failed
    assert service.asked == [['c0', 'c1', 'c2', 'c3'], ['c0', 'c1'], ['c2', 'c3'], ['c4', 'c5', 'c6', 'c7']]


def translate(project, provider=None, **options):
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.local_models import local_translation
    from twobyteasr.subtitle_rules import subtitle_translation
    provider = provider or local_translation.translation_provider(GLOBAL_PROVIDER_REGISTRY.settings())
    return subtitle_translation.translate(project, None, provider, target='zh-Hans', **options)


def loaded(folder):
    from twobyteasr.projects.studio_project import load_project
    return load_project(walk.film(folder))


@pytest.mark.parametrize('workers', [1, 3])
def test_a_batch_that_breaks_costs_only_itself(tmp_path, monkeypatch, service, workers):
    from twobyteasr.subtitle_rules import subtitle_translation as st
    real = st.validate_response
    def broken(batch, *args, **options):
        if 'c2' in batch.target_ids:
            raise RuntimeError('nobody foresaw this')
        return real(batch, *args, **options)
    monkeypatch.setattr(st, 'validate_response', broken)
    result = translate(loaded(tmp_path), max_items=2, workers=workers)
    assert {key: item.text for key, item in result.translations.items()} == {key: ALL[key] for key in ALL if key not in ('c2', 'c3')}
    assert set(result.failed) == {'c2', 'c3'} and 'nobody foresaw this' in result.failed['c2']
