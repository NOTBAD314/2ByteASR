"""Choosing a clip while AI sentence breaking runs changes nothing its answer rests on (QA F80, 2026-12-26)."""
from tests.test_studio_subtitle_tasks import app, outcome_for, page  # noqa: F401
from twobyteasr.studio.studio_sentence_refine_ui import StudioSentenceRefineMixin


def really(page, monkeypatch):  # noqa: F811
    monkeypatch.setattr(page, '_refine_configuration', StudioSentenceRefineMixin._refine_configuration.__get__(page))


def test_the_paid_answer_is_used_after_a_click_on_a_clip(page, monkeypatch):  # noqa: F811
    really(page, monkeypatch)
    cues, outcome, task = outcome_for(page, monkeypatch)
    task.configuration = page._refine_configuration()
    page._video_clip_selected('V1', 'clip')
    page._apply_sentence_refine(outcome, cues, task=task)
    assert task.counts()['applied'] == 1, [row.get('error') or row.get('phase') for row in task.rows.values()]


def test_what_was_refined_is_not_sent_again_after_a_click(page, monkeypatch):  # noqa: F811
    really(page, monkeypatch)
    cues, outcome, task = outcome_for(page, monkeypatch)
    task.configuration = page._refine_configuration()
    page._apply_sentence_refine(outcome, cues, task=task)
    assert page._collect_refine_scope(True) == []
    page._video_clip_selected('V1', 'clip')
    assert page._collect_refine_scope(True) == []

