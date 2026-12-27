"""右鍵選單、軌道順序、重試範圍、別人的證詞：說的、做的都要是眼前這一個，不是旁邊那一個。"""
import copy
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_glossary_fixes_only_what_it_can_prove import allowed, roster, row
from tests.test_locks_hold_for_every_edit import app, project, song_lane  # noqa: F401  (fixture)
from tests.test_w2c_glossary_autoflow import harvest, record, store  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project


# ---- 右鍵選單 ----------------------------------------------------------------------------------------------------

class Entry:
    def __init__(self, run=None):
        self.run, self.checkable, self.checked, self.enabled, self.triggered = run, False, False, True, self

    def connect(self, run):
        self.run = run

    def setCheckable(self, on):
        self.checkable = on

    def setChecked(self, on):
        self.checked = on

    def setEnabled(self, on):
        self.enabled = on


@pytest.fixture
def menu(app, project, monkeypatch):  # noqa: F811
    """打開選單，拿到每一項；只有外觀是假的，內容和按下去做的事都是真的。"""
    from twobyteasr.design import studio_theme
    from twobyteasr.studio import clip_gain_popup, studio_speaker_roles
    from twobyteasr.timeline.studio_track_delete import track_menu
    monkeypatch.setattr(clip_gain_popup, "chosen", lambda _page: [])
    monkeypatch.setattr(studio_speaker_roles, "role_menu", lambda *_args: None)
    relinked = []
    page = SimpleNamespace(project=project, undo_stack=QUndoStack(), media_availability=SimpleNamespace(choose_relink=relinked.append), _shortcut_key_text=lambda _key: "",
                           timeline=SimpleNamespace(playhead_ms=0, selected_audio_clip_ids=set(), locked_speakers=set()))

    def opened(kind, track_id):
        entries = {}

        class Menu:
            def addAction(self, text, run=None):
                entries[text.strip()] = Entry(run)
                return entries[text.strip()]

            def addSeparator(self):
                pass

            def exec(self, _at):
                pass
        monkeypatch.setattr(studio_theme, "create_studio_menu", lambda _page: Menu())
        track_menu(page, kind, track_id, None)
        return entries
    yield page, opened, relinked
    page.undo_stack.clear()


def test_a_missing_sound_can_be_found_again_from_its_own_place_only(menu, project):  # noqa: F811
    """「重新链接素材」只在播放頭底下那一段的檔案不見時出現，換的也是那一段的檔案。"""
    page, opened, relinked = menu
    lane = song_lane(project)
    first = lane.clips[0]
    later = copy.deepcopy(first)
    there = next(asset for asset in project.media_pool if asset.asset_id == first.asset_id)
    lost = copy.deepcopy(there)
    lost.asset_id, lost.offline, there.offline = "lost", True, False
    project.media_pool.append(lost)
    a, b = first.timeline_out_ms + 500, first.timeline_out_ms + 1500
    later.id, later.asset_id, later.timeline_in_ms, later.timeline_out_ms = "later", "lost", a, b
    lane.clips.append(later)
    offered = {}
    for at in (first.timeline_in_ms, a - 1, a, a + 500, b - 1, b):
        page.timeline.playhead_ms = at
        offered[at] = opened("audio", lane.id).get("重新链接素材…")
    assert [at for at, entry in offered.items() if entry] == [a, a + 500, b - 1]
    offered[a].run()
    assert relinked == ["lost"]


def test_the_ripple_tick_of_a_caption_track_shows_and_changes_what_is_set(menu, project):  # noqa: F811
    page, opened, _relinked = menu
    from twobyteasr.i18n import tr
    entry = lambda track: opened("subtitle", track)[tr("跟随波纹编辑")]
    ours, other = "S1", "S2"
    assert entry(ours).checkable and entry(ours).checked and entry(other).checked
    entry(ours).run(False)
    assert not entry(ours).checked and entry(other).checked
    page.undo_stack.undo()
    assert entry(ours).checked
    page.undo_stack.redo()
    entry(ours).run(True)
    assert entry(ours).checked


def test_undoing_a_moved_caption_track_brings_back_the_order_that_was_saved(app, project):  # noqa: F811
    """復原要回到存著的順序；目前畫面上只列出有字幕的軌道，不能拿它當原本的順序。"""
    from twobyteasr.timeline.subtitle_track_drag import ReorderSubtitleTracksCommand
    page = SimpleNamespace(project=project, timeline=SimpleNamespace(speaker_ids=lambda: ["S1", "S2"], reindex_project=lambda: None, update=lambda: None))
    stack = QUndoStack()
    order = lambda: list(project.studio_state.get("speaker_track_order") or ())
    stack.push(ReorderSubtitleTracksCommand(page, ["S3", "S2", "S1"]))
    assert order() == ["S3", "S2", "S1"]
    stack.push(ReorderSubtitleTracksCommand(page, ["S2", "S1", "S3"]))
    stack.undo()
    assert order() == ["S3", "S2", "S1"]
    stack.undo()
    assert order() == ["S1", "S2"], "沒存過順序：回到畫面上原本的順序"


def test_a_sound_cannot_grow_over_the_one_it_touches(project):  # noqa: F811
    from twobyteasr.timeline.audio_clip_trim import room
    lane = song_lane(project)
    middle = lane.clips[0]
    middle.source_in_ms, middle.source_out_ms, middle.timeline_in_ms, middle.timeline_out_ms = 2000, 4000, 12_000, 14_000
    asset = next(asset for asset in project.media_pool if asset.asset_id == middle.asset_id)
    assert asset.duration_ms > 6000 and room(project, lane, middle) == (10_000, 14_000 + asset.duration_ms - 4000)
    before, after = copy.deepcopy(middle), copy.deepcopy(middle)
    before.id, before.timeline_in_ms, before.timeline_out_ms = "before", 11_000, 12_000
    after.id, after.timeline_in_ms, after.timeline_out_ms = "after", 14_000, 15_000
    lane.clips[:] = [before, middle, after]
    assert room(project, lane, middle) == (12_000, 14_000)


# ---- 重試 --------------------------------------------------------------------------------------------------------

def unfinished():
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, f"第{n}句", evidence_refs=[f"segment:{n}"]) for n in range(10)],
                        asr_evidence={f"segment:{n}": dict(text=f"第{n}句", start_ms=n * 1000, end_ms=n * 1000 + 900) for n in range(10)}, generation_metadata=dict(job_id="j"))
    p.validate()
    return p, dict(job_id="j", events=[dict(event="grouping_api_fallback", batch_index=2, segment_start=7.0, segment_end=9.9, category="timeout")])


def test_the_last_captions_are_retried_too_and_in_time_order():
    """退回的範圍一直到片尾：最後一句也要重試；字幕清單順序亂掉時，送出去的文字仍照時間。"""
    from twobyteasr.recognition.processing_recovery import recover_units
    p, report = unfinished()
    unit, = [unit for unit in recover_units(p, report) if unit["stage"] == "grouping"]
    assert unit["cue_ids"] == ["c7", "c8", "c9"] and unit["input"]["text"] == "第7句第8句第9句"
    p.cues[7:] = [p.cues[9], p.cues[7], p.cues[8]]
    unit, = [unit for unit in recover_units(p, report) if unit["stage"] == "grouping"]
    assert unit["input"]["text"] == "第7句第8句第9句" and [part["cue_id"] for part in unit["input"]["parts"]] == ["c7", "c8", "c9"]


def test_a_finished_retry_is_known_to_the_open_project_and_to_the_file(tmp_path):
    from twobyteasr.recognition.processing_recovery import failure_summary, recover_units, save_unit_states
    p, report = unfinished()
    waiting = lambda which: failure_summary(which, report)["failed_tasks"]
    unit, = [unit for unit in recover_units(p, report) if unit["stage"] == "grouping"]
    assert waiting(p) == 1
    path = tmp_path / "a.2byteproj"
    save_unit_states(p, report, [dict(unit, status="completed_no_change")], path=path)
    assert waiting(p) == 0 and waiting(load_project(path)) == 0


# ---- 名詞 --------------------------------------------------------------------------------------------------------

def bridged(*segments, rows=None):
    from twobyteasr.glossary.terminology_support import enrich_reference_bridges
    rows = rows or [roster(cue=segments[0].segment_id)]
    enrich_reference_bridges(rows, list(segments))
    return rows


def test_another_listener_who_heard_someone_else_stops_the_correction():
    """一個程式聽到相近的名字，另一個在同一個位置聽到別人：不能改。多聽到的別處的字不算反對。"""
    heard = lambda other: row(1, "快看stu点掉了一个", moss_text="快看stw点掉了一个", firered_text=other)
    fine, against, more = heard("快看stew点掉了一个"), heard("快看panda点掉了一个"), heard("快看stew点掉了一个hello")
    assert allowed(bridged(fine), fine) and allowed(bridged(more), more)
    assert allowed(bridged(against), against) is None


def test_the_same_mistake_nearby_is_found_late_in_a_long_film_too():
    first, near = row(300, "stu点掉了一个", moss_text="stw点掉了一个"), row(305, "stu也过来了", firered_text="stew也过来了")
    assert allowed(bridged(first, near), near)["rule_id"] == "confirmed_id_batch_entity_bridge"


def test_one_of_several_waiting_names_can_be_accepted_alone(store):  # noqa: F811
    """清單上還有別的候選在等，不影響收下選的這一個；證據已經變了的不收。"""
    record(store, token="one")
    record(store, "芙宁哪", "芙宁娜", token="two")
    cards = {card.term: card for card in harvest(store).cards}
    assert set(cards) == {"那维莱特", "芙宁娜"}
    chosen, other = cards["那维莱特"], cards["芙宁娜"]
    assert store.accept(chosen.ids, "game", project_id="film", expected=dict(chosen.expected), add_mapping=lambda *_args, **_more: True) == 1
    record(store, "芙宁哪", "芙宁娜", token="three")
    with pytest.raises(ValueError, match="证据已变化"):
        store.accept(other.ids, "game", project_id="film", expected=dict(other.expected), add_mapping=lambda *_args, **_more: True)


@pytest.mark.parametrize("score, confidence, reason, sure", [(.16, 1.25, "", True), (.15, 2., "", False), (.9, 1.24, "", False), (.9, 2., "太短", False)])
def test_a_time_shift_is_only_called_sure_when_it_stands_out(score, confidence, reason, sure):
    from twobyteasr.subtitle_rules.subtitle_sync import SyncEstimate
    assert SyncEstimate(mapping=None, score=score, baseline=.1, confidence=confidence, reason=reason).reliable is sure
