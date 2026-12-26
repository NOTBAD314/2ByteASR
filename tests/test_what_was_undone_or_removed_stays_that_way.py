"""失敗、復原、移除之後：最後一條字幕不會少，審核標記回到原樣，移除的匯出不會重開又出現；
損壞但大小相同的識別證據認得出來；詞庫重新匯入不會改掉自己確認過的名字。"""
import copy
import gzip
import json
import math

import pytest
from PySide6.QtWidgets import QApplication

import subtitle_core  # noqa: F401
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def film(count=4, **values):
    made = SubtitleProject(media=StudioMedia(path="talk.mp4", duration_ms=600_000),
                           cues=[StudioCue(f"c{i}", i * 3000, i * 3000 + 2000, f"第{i}句", speaker_id="S1") for i in range(count)], **values)
    made.validate()
    made.render_settings["_cue_domain"] = "timeline"
    return made


# ---- 中途失敗 -----------------------------------------------------------------------------------

def test_a_step_that_grows_while_running_and_then_fails_keeps_every_caption():
    """先只說要改一條，做到一半又動到整份字幕，最後失敗：每一條都要回來，包括最後一條。"""
    from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
    made = film()
    before = [(c.id, c.start_ms, c.end_ms, c.text) for c in made.cues]
    state = state_for(made)
    with pytest.raises(RuntimeError, match="寫到一半"):
        with state.transaction(made, action_id="改時間", dirty=DirtyDomain.CUE_TIMING, affected_cue_ids=["c1"]):
            made.cues[1].start_ms += 500
            with state.transaction(made, action_id="重排", dirty=DirtyDomain.CUE_MODEL | DirtyDomain.CUE_TIMING):
                made.cues[:] = [made.cues[2], made.cues[0]]
                made.cues[0].text = "被改掉"
                raise RuntimeError("寫到一半")
    assert [(c.id, c.start_ms, c.end_ms, c.text) for c in made.cues] == before


# ---- 審核 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("status, confirmed", [(None, None), ("needs_review", None), ("done", "2026-01-01"), ("needs_review", "2026-01-01")])
def test_undoing_an_adopted_suggestion_gives_the_review_mark_back(status, confirmed):
    from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
    made = film()
    if status:
        made.studio_state.setdefault("cue_statuses", {})["c1"] = status
    if confirmed:
        made.studio_state.setdefault("review_confirmations", {})["c1"] = confirmed
    seen = lambda: (made.cues[1].text, made.studio_state.get("cue_statuses", {}).get("c1"),
                    made.studio_state.get("review_confirmations", {}).get("c1"),
                    "c1" in made.studio_state.get("cue_statuses", {}), "c1" in made.studio_state.get("review_confirmations", {}))
    before = seen()
    command = AdoptReviewCandidateCommand(made, "c1", "第1局", "2026-12-26T10:00:00")
    command.redo()
    assert seen()[:3] == ("第1局", "done", "2026-12-26T10:00:00")
    command.undo()
    assert seen() == before
    command.redo()
    assert seen()[:3] == ("第1局", "done", "2026-12-26T10:00:00")


# ---- 匯出佇列 -----------------------------------------------------------------------------------

def test_a_removed_export_does_not_come_back_after_a_restart(tmp_path):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.exports.studio_render_queue import QueuedRenderJob, RenderQueueStore, StudioRenderQueue
    job = lambda name: RenderJob(str(tmp_path / "in.mp4"), "", str(tmp_path / name), RenderSettings(encoder="libx264"))
    store = RenderQueueStore(tmp_path / "queue.json")
    store.save([QueuedRenderJob(job=job("one.mp4"), status="Completed"), QueuedRenderJob(job=job("two.mp4"), status="Failed")])
    queue = StudioRenderQueue(tmp_path / "ffmpeg", store=store, runner=lambda *a, **k: None)
    first, second = [row["id"] for row in queue.summaries()]
    assert queue.remove(first) and not queue.remove(first) and not queue.remove("沒有這個")
    assert [row["id"] for row in queue.summaries()] == [second]
    assert [item.id for item in RenderQueueStore(tmp_path / "queue.json").load()] == [second]


@pytest.mark.parametrize("field, value", [("start_seconds", math.nan), ("start_seconds", -1), ("duration_seconds", 0)])
def test_an_audio_export_with_an_impossible_range_is_refused_and_writes_nothing(tmp_path, field, value):
    from twobyteasr.exports.audio_delivery import run_audio_job
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    folder = tmp_path / "out"
    job = RenderJob(str(tmp_path / "in.mp4"), "", str(folder / "sound.mp4"), RenderSettings(encoder="libx264"),
                    **dict(dict(start_seconds=0, duration_seconds=5), **{field: value}))
    with pytest.raises(ValueError, match=field):
        run_audio_job("ffmpeg", job)
    assert not folder.exists()


# ---- 字幕檔 -------------------------------------------------------------------------------------

def test_a_translated_text_file_keeps_untranslated_lines_in_their_place(tmp_path):
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from twobyteasr.subtitle_rules import subtitle_translation
    made = film()
    made.cues[0].end_ms = 20_000                                      # 第一句很長、還沒翻，後面的都在它說完之前
    for name, text in (("c1", "one"), ("c3", "three")):
        subtitle_translation.set_manual(made, name, text)
    made.studio_state["bilingual"] = {"mode": "translation"}
    found = {}
    for artifact in export_subtitle_artifacts(made, tmp_path, "talk", SubtitleExportOptions(formats=frozenset({"txt", "srt"}))):
        found[artifact.format] = [line for line in artifact.path.read_text("utf-8-sig").splitlines()
                                  if line in ("第0句", "one", "第2句", "three")]
    assert found == {"txt": ["第0句", "one", "第2句", "three"], "srt": ["第0句", "one", "第2句", "three"]}


def test_the_lowest_line_of_a_draft_stays_at_the_usual_height():
    """剪映草稿：不管有幾個人說話，最下面那一行都在同一個高度，其他的依序往上疊。"""
    from twobyteasr.exports.subtitle_formats_extra import Row, compile_jianying
    def heights(tracks):
        rows = [Row(0, 2000, f"第{n}人", track=f"人{n}") for n in range(tracks)]
        content = json.loads(compile_jianying(rows, name="草稿")[0])
        lanes = [t for t in content["tracks"] if t["type"] == "text"]
        assert len(lanes) == tracks
        return [t["segments"][0]["clip"]["transform"]["y"] for t in lanes]
    assert heights(1) == [-0.8]
    assert heights(3) == [-0.48, -0.64, -0.8]


# ---- 識別證據 -----------------------------------------------------------------------------------

def test_an_attachment_damaged_without_changing_its_size_is_written_again(tmp_path):
    from twobyteasr.projects.recognition_evidence_store import write_blob
    value = {f"row{i}": "字" * 40 for i in range(2000)}
    ref = write_blob(tmp_path, value)
    path = tmp_path / ref["file"]
    good = gzip.decompress(path.read_bytes())
    path.write_bytes(gzip.compress(good.replace("字".encode(), "宇".encode(), 1)))
    assert len(gzip.decompress(path.read_bytes())) == len(good) and gzip.decompress(path.read_bytes()) != good
    assert write_blob(tmp_path, value) == ref
    assert gzip.decompress(path.read_bytes()) == good
    assert len([p for p in tmp_path.iterdir() if ".damaged-" in p.name]) == 1


def test_two_files_of_the_same_length_have_different_fingerprints(tmp_path):
    import hashlib
    from twobyteasr.recognition.task_journal import file_digest
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"x" * 3_000_000)
    b.write_bytes(b"x" * 2_999_999 + b"y")
    assert file_digest(a) == hashlib.sha256(a.read_bytes()).hexdigest() != file_digest(b)


# ---- 詞庫 ---------------------------------------------------------------------------------------

@pytest.fixture
def glossary(tmp_path, monkeypatch):
    import subtitle_core as legacy
    path = tmp_path / "terms.json"
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(path))
    legacy.atomic_write_json(str(path), {"schema": 2, "games": {
        name: {"game": name, "library_id": name, "mappings": []} for name in ("mine", "shared")}})
    return legacy


def test_importing_an_update_never_changes_a_name_i_confirmed(glossary):
    from twobyteasr.glossary import multilingual_terms as terms
    row = terms.concept("艾莉娅", "zh-Hans")
    row["names"]["zh-Hans"].update(user_modified=True, aliases=["小艾"])
    row["names"]["en"] = terms.name_record("Aria")
    saved = terms.save_concept(glossary, "mine", row)
    update = copy.deepcopy(saved)
    update["names"]["zh-Hans"].update(user_modified=False, aliases=["别人的叫法"], mishearings=["艾丽呀"])
    update["names"]["en"].update(aliases=["Arya"], user_modified=False)
    update["names"]["ja"] = terms.name_record("アリア")
    terms.import_concepts(glossary, "mine", [update])
    names = terms.read_concepts(glossary, "mine")[0]["names"]
    assert names["zh-Hans"] == saved["names"]["zh-Hans"]                # 自己確認過的：一字不動
    assert names["en"]["name"] == "Aria" and "Arya" in names["en"]["aliases"]   # 沒改過的：補上新叫法
    assert names["ja"]["name"] == "アリア"


def test_the_longest_wrong_name_is_corrected_first():
    """「洛克王国手游」整個聽錯時，不可以先把裡面的「洛克王国」換掉。"""
    from types import SimpleNamespace
    from twobyteasr.glossary.domain_terms import apply_global_domain_term_mappings
    segment = SimpleNamespace(segment_id=1, text="今天玩落克王国手游和落克王国")
    rule = lambda wrong, right: {"from": wrong, "to": right, "source_ids": [1], "apply_all": True}
    apply_global_domain_term_mappings([segment], [rule("落克王国", "洛克王国"), rule("落克王国手游", "洛克王国世界")])
    assert segment.text == "今天玩洛克王国世界和洛克王国"
