"""AI 校對只完成一部分、整批失敗，或跑到一半規則改了，畫面不能當成全部完成。"""
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_bilingual_text_targets import make_project
from twobyteasr.glossary import translation_terms
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _StandalonePage
from twobyteasr.glossary.studio_glossary_service import GlossaryReviewPreview
from twobyteasr.glossary.terminology import snapshot_from_pairs
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_text_tools import TextOccurrence
from twobyteasr.studio.subtitle_text_targets import text_entries

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def open_page():
    pages = []

    def build(project):
        page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
        page._project = project
        page._standalone = _StandalonePage(project)
        page._bind_stack(page._standalone.session.undo_stack)
        page._build_rows(project, start_checks=False)
        page._snapshot = snapshot_from_pairs([("古龙", "骨龙")])
        page._apply_filter()
        pages.append(page)
        return page
    yield build
    for page in pages:
        page._save_timer.stop()
        page._rematch_timer.stop()
        page.shutdown()
        page.deleteLater()
    APP.processEvents()


def transcript(count):
    project = SubtitleProject(StudioMedia("", duration_ms=count * 1000), cues=[
        StudioCue(str(n), n * 1000, n * 1000 + 900, "古龙和火龙来到了精灵王国") for n in range(count)])
    project.validate()
    return project


def answer(ids, state):
    return GlossaryReviewPreview(tuple(
        TextOccurrence(key, 0, "古龙", "骨龙", (0, 2), source="ai_review", content_evidence_verified=True) for key in ids),
        dict(successful_cues=len(ids), run_state=state))


def review(page, reply):
    page.ai_stand_in = reply
    page._run(True, list(page._by_id))
    deadline = time.monotonic() + 10
    while page._worker is not None and time.monotonic() < deadline:
        APP.processEvents()
        time.sleep(0.002)
    assert page._worker is None


# 48 條以內一次交付，超過就分段交付；兩條路都要說實話。
@pytest.mark.parametrize("count", [6, 100])
@pytest.mark.parametrize("state, outcome", [("completed", "complete"), ("partial", "partial"), ("failed", "failed")])
def test_the_page_says_how_much_was_really_reviewed(open_page, count, state, outcome):
    page = open_page(transcript(count))
    answered = [str(n) for n in range(count) if state == "completed" or n % 2 == 0]
    review(page, lambda _, ids, *rest, **more: answer(answered, state))
    assert page.ai_review_outcome == outcome
    assert [key for key in map(str, range(count)) if page._by_id[key]["issues"]] == answered


def test_an_answer_for_other_libraries_is_dropped(open_page):
    page = open_page(transcript(6))

    def reply(_, ids, *rest, **more):
        page._snapshot = snapshot_from_pairs([("火龙", "红龙")])
        return answer(ids, "completed")
    review(page, reply)
    assert not any(row["issues"] for row in page._by_id.values())
    assert page.ai_review_outcome != "complete"


@pytest.mark.parametrize("changed", [False, True])
def test_translation_advice_from_old_terms_is_dropped(open_page, changed):
    project = make_project()
    page = open_page(project)
    page.text_targets.mode.setCurrentIndex(page.text_targets.mode.findData("both"))
    page._build_rows(project, start_checks=False)
    translated = next(entry for entry in text_entries(project, mode="both") if entry.target.layer == "translation")
    at = translated.text.index("那维来特")
    advice = TextOccurrence(translated.target.cue_id, 0, "那维来特", "那维莱特", (at, at + 4), source="translation_ai",
                            content_evidence_verified=True, target=translated.target, baseline=translated.text)

    def reply(view, ids, *rest, **more):
        if changed:
            project.generation_metadata[translation_terms.KEY] = {
                "libraries": [{"id": "new", "name": "新規則", "source_language": "en", "target_language": "zh-Hans",
                               "terms": [{"source": "Neuvillette", "target": "那维莱特", "confirmed": True}]}]}
        return GlossaryReviewPreview((advice,), dict(successful_cues=len(ids), run_state="completed"))
    review(page, reply)
    assert (page.ai_review_outcome == "complete") is not changed
    assert bool(page._by_id[translated.key]["issues"]) is not changed
