"""使用者自己寫的內容，不會被稍後才到的東西蓋掉：正在路上的 AI 翻譯、只重試失敗的那一輪、下載來的字幕、失敗的操作、AI 校對。"""
import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

from tests.test_ai_corrections_stay_within_what_was_heard import correct, edit
from tests.test_manual_translation_track import app, page, pending, project  # noqa: F401  (fixture)
from twobyteasr.app.stage_retry_commit import apply_unit
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.recognition.processing_recovery import KEY
from twobyteasr.studio.studio_translation_edit import TranslationTextEdit
from twobyteasr.subtitle_rules import subtitle_translation as st


def test_a_draft_pasted_in_one_go_wins_over_a_translation_already_on_its_way(page):
    """整段貼進譯文欄、還沒送出，這時先前要求的 AI 譯文才回來：不能蓋掉，草稿也還在。"""
    result = pending(page.project)
    editor = TranslationTextEdit(page)
    editor.bind(page.project, "171", "")
    editor.insertPlainText("我自己寫的")
    st.apply_translation_result(page.project, result)
    assert "171" not in st.records_of(page.project) and set(result.discarded) == {"171"}
    assert editor.commit() is True and not editor.dirty
    assert st.records_of(page.project)["171"]["text"] == "我自己寫的"
    assert page.save_state.text() == "", "成功送出，不可以說沒送出"
    editor.deleteLater()


def test_a_draft_that_could_not_be_stored_stays_in_the_editor(page):
    """寫到一半，那一句被刪了：草稿留在欄位裡，並且說出來；換到別句之前也不會悄悄清掉。"""
    editor = TranslationTextEdit(page)
    editor.bind(page.project, "171", "")
    editor.insertPlainText("還沒存下的譯文")
    page.project.cues = [cue for cue in page.project.cues if cue.id != "171"]
    page.timeline.set_project(page.project)
    assert editor.commit() is False
    assert editor.dirty and editor.toPlainText() == "還沒存下的譯文"
    assert "草稿已保留" in page.save_state.text()
    assert editor.clear_binding() is False
    assert editor.toPlainText() == "還沒存下的譯文"
    editor.dirty = False
    editor.deleteLater()


def retry(p, *, overwrite):
    """完成頁的「只重試失敗的翻譯」跑完，送回這一句的新譯文。"""
    unit = dict(key="translation:1", stage="translation", project_id=p.project_id, cue_ids=["171"], status="completed", reason="",
                translation_result=pending(p, overwrite=overwrite))
    return apply_unit(p, unit)[0]


def test_a_retry_never_replaces_a_translation_written_by_hand():
    """重試回來時那一句已經有人工譯文：保留人工的，這一項仍算沒完成，並說明原因。"""
    p = project()
    done = retry(p, overwrite=False)
    assert done["status"] == "completed" and st.records_of(p)["171"]["text"] == "旧 AI 译文"
    p = project()
    st.set_manual(p, "171", "人工譯文")
    done = retry(p, overwrite=False)
    assert st.records_of(p)["171"]["text"] == "人工譯文"
    assert done["status"] == "failed" and "人工译文" in done["reason"]
    assert p.generation_metadata[KEY]["units"]["translation:1"]["status"] == "failed", "之後還找得到這一項"


def test_downloaded_subtitles_only_fill_what_is_empty():
    """下載來的對照字幕只補空的：已有的譯文一個字都不動，工程裡沒有的句子不會憑空出現。"""
    p = project()
    st.set_manual(p, "171", "我改過的")
    kept = copy.deepcopy(st.records_of(p)["171"])
    row = lambda text: dict(text=text, source_intervals=[[0, 1000]], source_indices=[0])
    st.import_downloaded_translations(p, {"before": row("之前"), "171": row("下載的"), "gone": row("不存在")}, target="zh-Hans", track={"id": "zh"})
    records = st.records_of(p)
    assert records["171"] == kept
    assert records["before"]["text"] == "之前" and set(records) == {"before", "171"}
    assert p.generation_metadata["translations"] == {"before": "之前", "171": "我改過的"}


def test_a_failed_action_leaves_links_between_picture_and_sound_as_they_were():
    """操作做到一半失敗，全部退回：畫面和聲音的連動也要退回，不只是片段。"""
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000))
    p.validate()
    p.media_pool[0].audio_metadata["has_audio"] = True
    before = copy.deepcopy(p.to_dict())
    assert p.av_track_groups and p.av_track_groups[0].linked
    with pytest.raises(RuntimeError, match="stop"):
        with state_for(p).transaction(p, action_id="unlink", dirty=DirtyDomain.VIDEO_TRACKS | DirtyDomain.AUDIO_TRACKS):
            p.av_track_groups[0].linked = False
            p.video_tracks[0].name = "changed"
            raise RuntimeError("stop")
    assert p.to_dict() == before


@pytest.mark.parametrize("text, change, heard", [
    ("我觉得没问题吧", edit("没问题", "梅文蒂"), "我觉得梅文蒂吧"),
    ("这个小保底歪了", edit("小保底", "小宝迪"), "这个小宝迪歪了"),
    ("他有双黄了", edit("双黄", "霜煌"), "他有霜煌了"),
])
def test_well_known_words_are_not_turned_into_something_that_sounds_alike(text, change, heard):
    """常用詞與抽卡用語，要兩套獨立辨識都聽成別的，才可以改；詞庫裡有對應也不例外。"""
    assert correct(text, change, heard=heard, sources=("firered",)) == (text, [], ["protected_phrase_removed"])
    mapping = [{"from": change["from"], "to": change["to"]}]
    assert correct(text, change, approved_global_mappings=mapping) == (text, [], ["protected_phrase_removed"])
    assert correct(text, change, heard=heard)[0] == heard, "兩套都這樣聽，就可以改"
