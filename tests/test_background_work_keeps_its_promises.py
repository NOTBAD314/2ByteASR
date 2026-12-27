"""在背後默默做的事：打字草稿定時存一份，詞庫索引壞了照樣存得進去，取消的匯出標成已取消，
翻譯快取滿了只丟最舊的，已補完的翻譯不再提醒，兩筆金額不會加成一筆，波形上看得到選中的字幕。"""
import json
import sqlite3
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QWidget

import subtitle_core as core
from tests.test_correction_second_opinion_20261122 import SNAPSHOT, edit, judge, segment
from tests.test_waveform_clicks_set_the_right_times import Desk
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


# ---- 打字草稿 -----------------------------------------------------------------------------------

@pytest.fixture
def writing(tmp_path, monkeypatch):
    from twobyteasr.projects import editor_recovery
    monkeypatch.setattr(editor_recovery, "draft_root", lambda: tmp_path / "drafts")
    page = QWidget()
    cue = StudioCue("c1", 0, 1000, "原句")
    page.project = SubtitleProject(StudioMedia("a.mp4", duration_ms=5000), cues=[cue])
    page.project_path, page.selected_cue_id, page._cue_lookup = "a.2byteproj", "c1", {"c1": cue}
    page.subtitle_edit_input = page._canvas_editor = QPlainTextEdit("原句", page)
    page._autosave_worker_running, page._autosave_generation, page.asked = False, 0, []
    recovery = editor_recovery.DraftRecovery(page)

    def worker(generation, draft_only=False):
        page.asked.append(draft_only)
        recovery.persist(recovery.snapshot(), "auto.2byteproj")
    page._start_autosave_worker = worker

    def type_in(text):
        page.subtitle_edit_input.setPlainText(text)
        recovery.changed()
    yield page, recovery, type_in, lambda: [json.loads(path.read_text("utf-8"))["text"] for path in sorted((tmp_path / "drafts").glob("*.json"))]
    recovery.timer.stop()
    page.deleteLater()


def test_what_is_being_typed_is_kept_and_only_written_again_when_it_changed(writing):
    page, recovery, type_in, kept = writing
    type_in("打到一半")
    recovery._tick()
    assert kept() == ["打到一半"] and page.asked == [True]
    recovery._tick()
    recovery._tick()
    assert page.asked == [True] and recovery.timer.isActive()
    type_in("打到一半又多了")
    recovery._tick()
    assert kept() == ["打到一半又多了"] and page.asked == [True, True]


def test_a_draft_waits_for_the_save_that_is_running(writing):
    page, recovery, type_in, kept = writing
    type_in("打到一半")
    recovery.timer.stop()
    page._autosave_worker_running = True
    recovery._tick()
    assert not page.asked and not kept() and recovery.timer.isActive()
    page._autosave_worker_running = False
    recovery._tick()
    assert kept() == ["打到一半"]


def test_nothing_is_written_when_the_text_is_unchanged_or_the_page_is_closing(writing):
    page, recovery, type_in, kept = writing
    type_in("原句")
    recovery._tick()
    type_in("打到一半")
    page._close_requested = True
    recovery._tick()
    assert not page.asked and not kept()


# ---- 詞庫 ---------------------------------------------------------------------------------------

@pytest.fixture
def glossary(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "LEARNED_TERMS_PATH", str(tmp_path / "terms.json"))
    core.atomic_write_json(core.LEARNED_TERMS_PATH, {"schema": 2, "games": {"mine": {"game": "我的", "library_id": "mine", "mappings": []}}})
    return core


def pairs(glossary):
    return [(row["from"], row["to"]) for row in glossary.load_learned_term_payload()["games"]["mine"]["mappings"]]


@pytest.mark.parametrize("damage", ["garbage", "a folder in its place", "another table"])
def test_a_damaged_index_never_stops_a_word_from_being_saved(glossary, damage):
    """索引只是為了快，壞了就直接讀原本的詞庫；使用者不應該看到「無法儲存」。"""
    from twobyteasr.glossary.mapping_transaction import commit
    from twobyteasr.glossary.query_index import cache_file
    assert commit(glossary, "mine", [{"from": "落克", "to": "洛克"}]) == 1
    index = cache_file(glossary.LEARNED_TERMS_PATH, "mine").with_suffix(".claims.sqlite")
    assert index.is_file()
    for path in index.parent.glob(index.name + "*"):
        path.unlink()
    if damage == "garbage":
        index.write_bytes(b"not a database" * 400)
    elif damage == "another table":
        with sqlite3.connect(index) as db:
            db.execute("CREATE TABLE claim(other TEXT)")
        db.close()
    else:
        index.mkdir()
    assert commit(glossary, "mine", [{"from": "艾丽呀", "to": "艾莉娅"}]) == 1
    assert pairs(glossary) == [("落克", "洛克"), ("艾丽呀", "艾莉娅")]
    with pytest.raises(ValueError, match="别名冲突"):
        commit(glossary, "mine", [{"from": "落克", "to": "别的"}])
    assert pairs(glossary) == [("落克", "洛克"), ("艾丽呀", "艾莉娅")]


def test_a_pasted_ai_list_stops_at_the_limit():
    from twobyteasr.glossary.smart_glossary import parse_ai_glossary_tsv
    text = "\n".join(f"名字{'甲乙丙丁戊己庚辛'[i]}\t角色\t" for i in range(8))
    assert [row.term for row in parse_ai_glossary_tsv(text, limit=3)] == ["名字甲", "名字乙", "名字丙"]
    assert len(parse_ai_glossary_tsv(text, limit=50)) == 8


# ---- 匯出佇列 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, payload, status, error", [
    ("cancelled", None, "Cancelled", ""), ("success", None, "Completed", ""), ("failure", "磁碟滿了\n\n很長的內部紀錄", "Failed", "磁碟滿了")])
def test_an_export_handed_to_the_queue_ends_with_what_really_happened(tmp_path, kind, payload, status, error):
    import threading
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
    queue = StudioRenderQueue(tmp_path / "ffmpeg", store=RenderQueueStore(tmp_path / "queue.json"), runner=lambda *a, **k: None)
    handle = queue.adopt(RenderJob(str(tmp_path / "in.mp4"), "", str(tmp_path / "out.mp4"), RenderSettings(encoder="libx264")), threading.Event(), duration_seconds=5.)
    assert [row["status"] for row in queue.summaries()] == ["Rendering"]
    handle.deliver("progress", {"out_time_us": "1000000"})
    handle.deliver(kind, payload)
    saved, = RenderQueueStore(tmp_path / "queue.json").load()
    assert (saved.status, saved.error or "") == (status, error)
    assert [row["status"] for row in queue.summaries()] == [status]


# ---- 翻譯 --------------------------------------------------------------------------------------

def test_a_full_translation_cache_forgets_the_oldest_first(tmp_path, monkeypatch):
    from twobyteasr.subtitle_rules import recognition_translation as store
    monkeypatch.setattr(store, "cache_path", lambda: tmp_path / "translations.json")
    monkeypatch.setattr(store, "CACHE_LIMIT", 5)
    store.save_cache({f"k{i}": i for i in range(4)})
    assert store.load_cache() == {f"k{i}": i for i in range(4)}
    store.save_cache({f"k{i}": i for i in range(4, 8)})
    assert store.load_cache() == {f"k{i}": i for i in range(3, 8)}


@pytest.mark.parametrize("language, text, amounts", [
    ("zh", "3万5万", [30_000, 50_000]), ("zh", "1亿2500万", [125_000_000]), ("zh", "2500万1亿", [25_000_000, 100_000_000]), ("zh", "3万2000", [30_000, 2000])])
def test_two_amounts_written_together_are_not_added_up(language, text, amounts):
    from twobyteasr.subtitle_rules.translation_fidelity import quantities
    found = [value for (kind, value), count in quantities(text, language).items() for _ in range(count) if kind == "number"]
    assert sorted(found) == sorted(map(Decimal, amounts))


@pytest.mark.parametrize("status, missing", [("completed", 0), ("failed", 3)])
def test_the_count_of_missing_translations_is_cleared_once_they_are_done(status, missing):
    from twobyteasr.recognition.processing_recovery import effective_report
    project = SubtitleProject(StudioMedia("", duration_ms=6000), cues=[StudioCue("a", 0, 3000, "一句普通的话")])
    report = dict(job_id="job", status="degraded_success", result={"cue_count": 1},
                  events=[{"event": "subtitle_translation", "failed": 3}],
                  review_items=[dict(category="翻译未全部完成", severity="review", text="3 条没有译文", timestamp=0)])
    summary = dict(units=[dict(stage="translation", status=status, original_ids=["a"], cue_ids=["a"], key="t")], failed_tasks=0, pending_proposals=0)
    now = effective_report(project, report, summary=summary)
    assert [row["failed"] for row in now["events"]] == [missing]
    assert report["events"] == [{"event": "subtitle_translation", "failed": 3}] and len(report["review_items"]) == 1


# ---- 取消 --------------------------------------------------------------------------------------

def test_cancelling_a_second_opinion_sends_nothing_more():
    from twobyteasr.recognition.service import CancelledError
    from twobyteasr.subtitle_rules import correction_verification as check
    text = "可以直接那个给他手里画好了"
    rows = [segment(1, text, edit(text, "手里画", "首领化"))]
    provider, calls = judge({"首领化"})
    with pytest.raises(CancelledError):
        check.verify_rejected_edits(rows, SNAPSHOT, provider=provider, cancel_check=lambda: True)
    assert not calls and "second_opinion_verdicts" not in rows[0].caption_arbitration["terminology_polish"]


# ---- 波形 --------------------------------------------------------------------------------------

def test_the_waveform_shows_where_the_chosen_caption_is():
    desk = Desk()
    timeline = desk.timeline
    row = list(timeline._audio_track_rects().values())[0]

    def picture():
        image = timeline.grab().toImage()
        scale = image.width() / timeline.width()
        return [image.pixelColor(round(timeline._time_to_x(ms) * scale), round(row.center().y() * scale)).name() for ms in (1500, 2300, 2700, 3500)]
    on = picture()
    timeline.waveform_timing.enabled = False
    off = picture()
    assert on[0] == off[0] and on[3] == off[3] and on[1] != off[1] and on[2] != off[2]
    timeline.waveform_timing.enabled = True
    timeline.selected_id, timeline.selected_ids = "c", {"c"}
    assert picture() == off
