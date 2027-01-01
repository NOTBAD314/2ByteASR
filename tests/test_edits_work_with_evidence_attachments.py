"""識別紀錄存成附件的工程，編輯、復原和跳回歷史都要和紀錄存在工程檔裡時一樣。

超過 64 KiB 的識別紀錄存在工程旁邊的附件，打開後 ``generation_metadata`` 是一個目錄
（``EvidenceDirectory``），不是一般 dict。工作台只有走「受管字幕」路徑時才換成別的形式；
不到 64 句、從連結匯入、或確認過空字幕的工程不走那條路，目錄會一直留著。

``to_dict()`` 會把目錄換成一般 dict，問題就看不見了，所以這裡只看工程的複本。
"""
import copy
import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content as whole_content
from tests.test_history_returns_to_every_step import head, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.recognition_evidence_store import EvidenceDirectory
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.projects.studio_runtime_state import DirtyDomain, encode_snapshot, state_for
from twobyteasr.recognition import speech_coverage as coverage
from twobyteasr.studio.history_drawer_ui import ROOT
from twobyteasr.timeline import studio_commands as commands


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def with_coverage(project):
    """聲音檢查的紀錄：大到會存成附件。"""
    project.generation_metadata[coverage.KEY] = coverage.make_state(
        [dict(start=10 + i * .1, end=10.05 + i * .1) for i in range(4000)], [], duration=600)
    return project


def spoken(count):
    """辨識出來的字幕，彼此不重疊：重疊時跳轉會動到別句的結束時間，那是另一個已知的缺陷。"""
    project = recognised(13, count)
    for cue, following in zip(project.cues, project.cues[1:]):
        cue.end_ms = min(cue.end_ms, following.start_ms - 40)
        cue.transform.pop("display_handoff", None)
    project.validate()
    return project


def imported(count):
    """只有匯入的字幕，沒有辨識過。"""
    project = SubtitleProject(StudioMedia("sample.mp4", duration_ms=600000, width=1280, height=720),
                              speakers=[StudioSpeaker("S00", "A"), StudioSpeaker("S01", "B")])
    project.cues = [StudioCue(f"c{i}", i * 2400, i * 2400 + 1700, f"第{i}句字幕", speaker_id=f"S0{i % 2}") for i in range(count)]
    return project


def from_a_link():
    project = spoken(100)
    project.studio_state["link_imports"] = {"version": 1, "tasks": {}, "scopes": {}}
    return project


def with_a_confirmed_empty_caption():
    project = spoken(100)
    project.studio_state["intentional_empty_sources"] = {"c50": {"input_version": "x", "disposition": "intentional_empty"}}
    return project


def with_large_recognition_rows_only():
    """附件只有逐句的辨識紀錄；``generation_metadata`` 自己沒有任何附件，也一樣是目錄。"""
    project = spoken(40)
    for row in project.asr_evidence.values():
        row["tokens"] = [dict(text="字", start_ms=i, end_ms=i + 1) for i in range(40)]
    return project


PROJECTS = {
    "short import": lambda: with_coverage(imported(40)),
    "short recognition": lambda: with_coverage(spoken(40)),
    "short recognition, rows only": with_large_recognition_rows_only,
    "from a link": lambda: with_coverage(from_a_link()),
    "confirmed empty caption": lambda: with_coverage(with_a_confirmed_empty_caption()),
}


def attached(folder, project):
    path = save_project(project, folder / "work.2byteproj")
    assert list(folder.glob("recognition_evidence.*.json.gz"))
    return path


def in_studio(path):
    project = opened(path)
    assert isinstance(project.generation_metadata, EvidenceDirectory)
    return project


def content(project):
    payload = whole_content(copy.deepcopy(project))
    for record in (payload["generation_metadata"].get("translation_records") or {}).get("records", {}).values():
        record.pop("updated_at", None)                    # 以整秒記錄，每次執行都不同
    return payload


# ---- 在操作歷史裡跳轉 -------------------------------------------------------------

@pytest.mark.parametrize("kind", list(PROJECTS))
def test_the_history_goes_back_to_the_start_and_forward_again(tmp_path, kind):
    project = in_studio(attached(tmp_path, PROJECTS[kind]()))
    _page, stack = workspace(project)
    before = content(project)
    stack.push(commands.SetCueFieldsCommand(project, "c3", {"text": "改過的文字"}, "字幕"))
    edited, after = head(project), content(project)

    assert stack.checkout(ROOT)
    assert head(project) == ROOT and content(project) == before
    assert stack.checkout(edited)
    assert head(project) == edited and content(project) == after
    stack.undo()
    assert head(project) == ROOT and content(project) == before


def test_the_step_shown_in_the_history_is_the_one_that_was_saved(tmp_path):
    project = in_studio(attached(tmp_path, PROJECTS["short import"]()))
    _page, stack = workspace(project)
    original = read_cue_by_id(project, "c3").text
    stack.push(commands.SetCueFieldsCommand(project, "c3", {"text": "改過的文字"}, "字幕"))
    edited = head(project)
    stack.checkout(ROOT)
    again = in_studio(save_project(project, tmp_path / "saved.2byteproj"))
    assert head(again) == ROOT and read_cue_by_id(again, "c3").text == original
    assert len(again.generation_metadata[coverage.KEY]["speech_ranges"]) == 4000
    _page, stack = workspace(again)
    assert stack.checkout(edited) and read_cue_by_id(again, "c3").text == "改過的文字"


# ---- 其他沒有指定欄位、所以要整份備份的操作 ---------------------------------------

def ai_translation(project):
    from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand
    from twobyteasr.subtitle_rules.subtitle_translation import snapshot
    before = snapshot(project)
    after = copy.deepcopy(before)
    after["translation_records"]["records"]["c3"]["text"] = after["translations"]["c3"] = "a new line"
    return ApplyTranslationSnapshotCommand(project, before, after, ("c3",))


def import_captions(project):
    from types import SimpleNamespace
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
    return ImportSubtitlesCommand(project, SimpleNamespace(
        cues=[StudioCue("new", 1000, 2000, "匯入的一句", speaker_id="IMP")], speakers=[StudioSpeaker("IMP", "匯入")],
        replace_track_id="", replacement_name="", tracks={"IMP": {}}, instances={}, cue_sources={}))


def one_sentence(project):
    from twobyteasr.timeline.sentence_refine_command import RefineCuesCommand
    first, second = project.cues[3:5]
    return RefineCuesCommand(project, [(3, 2, [replace(first, id="joined", end_ms=second.end_ms, text=first.text + second.text)])])


def clean_up(project):
    from twobyteasr.timeline.caption_tidy import prepare_cleanup_command
    return prepare_cleanup_command(project, {"c3": "整理過的文字"}, [])


def punctuation(project):
    from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
    return SetPunctuationStyleCommand(project, "spaces")


def term_libraries(project):
    from twobyteasr.glossary.translation_terms_ui import TerminologySettingsCommand
    return TerminologySettingsCommand(project, source_enabled=False)


def stay_on_ripple(project):
    from twobyteasr.timeline.studio_caption_timeline import set_caption_ripple_command
    return set_caption_ripple_command(project, "S00", False)


def track_language(project):
    from twobyteasr.studio.subtitle_track_metadata import SetSubtitleTrackMetadataCommand
    return SetSubtitleTrackMetadataCommand(project, "S01", "乙", "en")


def empty_people(project):
    """重新識別一段後留下、沒有任何字幕的人物。這個命令自己記下錯誤，不會丟出來。"""
    from twobyteasr.projects.range_speakers import register_range_speakers
    from twobyteasr.timeline.speaker_cleanup import CleanRangeSpeakersCommand
    left_over = StudioSpeaker("range-S09", "局部识别 · S09（待确认）")
    project.speakers.append(left_over)
    register_range_speakers(project, [left_over])
    return CleanRangeSpeakersCommand(project)


def end_of(project, key):
    return read_cue_by_id(project, key).end_ms


EDITS = {
    "merge captions": lambda p: commands.merge_cues_command(p, ["c24", "c27"]),
    "replace all captions": lambda p: commands.ReplaceCuesCommand(p, [cue for cue in p.cues if cue.id != "c9"], "整批替換"),
    "import captions": import_captions,
    "AI translation": ai_translation,
    "AI sentence breaks": one_sentence,
    "clean up captions": clean_up,
    "bridge short gaps": lambda p: commands.BridgeShortGapsCommand(p, {"c3": end_of(p, "c3") + 50}),
    "repair hand-offs": lambda p: commands.RepairDisplayHandoffsCommand(p, {"c3": end_of(p, "c3") - 50}, {"pairs_before": ()}),
    "punctuation": punctuation,
    "term libraries": term_libraries,
    "stay on ripple": stay_on_ripple,
    "language of a track": track_language,
    "empty people": empty_people,
}


@pytest.mark.parametrize("name", list(EDITS))
def test_an_edit_and_its_undo_give_what_they_give_without_attachments(tmp_path, name):
    path = attached(tmp_path, PROJECTS["short recognition"]())
    results = []
    for plain in (True, False):
        project = in_studio(path)
        if plain:
            project.generation_metadata = dict(project.generation_metadata)
        before = content(project)
        command = EDITS[name](project)
        command.redo()
        done = content(project)
        assert done != before
        command.undo()
        results.append((done, content(project)))
    assert results[0] == results[1]


def test_the_repair_after_a_recognition_can_move_sentence_breaks_in_a_long_project(tmp_path):
    """「兔白處理」直接讀檔案，不經過工作台，所以再長的工程也是目錄。"""
    project = load_project(attached(tmp_path, with_coverage(spoken(160))))
    assert isinstance(project.generation_metadata, EvidenceDirectory)
    one_sentence(project).redo()
    assert len(project.cues) == 159 and project.cues[3].id == "joined"


# ---- 備份本身 ---------------------------------------------------------------------

def test_a_snapshot_holds_the_whole_content_of_the_attachments(tmp_path):
    project = load_project(attached(tmp_path, PROJECTS["short import"]()))
    directory = project.generation_metadata
    assert coverage.KEY in directory.refs                 # 還沒有人讀過附件
    before = directory.attachments()
    packed = encode_snapshot(directory)
    assert directory.attachments() == before
    assert packed == encode_snapshot(dict(directory))


@pytest.mark.parametrize("missing", [False, True])
def test_failed_full_snapshot_does_not_consume_earlier_attachments(tmp_path, missing):
    project = PROJECTS["short import"]()
    project.generation_metadata["independent_asr_runs"] = [{"text": "x" * 100000}]
    directory = load_project(attached(tmp_path, project)).generation_metadata
    assert isinstance(directory, EvidenceDirectory) and len(directory.refs) == 2
    refs = directory.attachments()
    last = list(directory.refs)[-1]
    blob = tmp_path / directory.refs[last]["file"]
    good = blob.read_bytes()
    if missing:
        blob.unlink()
    else:
        blob.write_bytes(good[:-38])
    with pytest.raises(FileNotFoundError if missing else ValueError):
        encode_snapshot(directory)
    assert directory.attachments() == refs
    blob.write_bytes(good)
    assert encode_snapshot(directory)
    assert directory.attachments() == refs


def test_an_edit_that_fails_leaves_the_recognition_record_as_it_was(tmp_path):
    project = in_studio(attached(tmp_path, PROJECTS["short recognition"]()))
    before = content(project)
    with pytest.raises(RuntimeError, match="中途失敗"):
        with state_for(project).transaction(project, action_id="edit", dirty=DirtyDomain.PROJECT_METADATA):
            project.generation_metadata[coverage.KEY]["speech_ranges"].clear()
            project.generation_metadata["language"] = {"code": "ja"}
            raise RuntimeError("中途失敗")
    assert content(project) == before


@pytest.mark.parametrize("damage, error, message", [
    (lambda blob: blob.write_bytes(blob.read_bytes()[:-40]), ValueError, "识别证据附件损坏"),
    (lambda blob: blob.unlink(), FileNotFoundError, "recognition_evidence"),
], ids=["cut off", "gone"])
def test_a_damaged_attachment_is_reported_as_such(tmp_path, damage, error, message):
    """錯誤要照原樣傳出去，不能變成「有無法保存的資料」；工程也不能改到一半。"""
    project = load_project(attached(tmp_path, PROJECTS["short import"]()))
    texts = [cue.text for cue in project.cues]
    blob, = tmp_path.glob("recognition_evidence.*.json.gz")
    good = blob.read_bytes()
    damage(blob)
    with pytest.raises(error, match=message):
        import_captions(project).redo()
    assert [cue.text for cue in project.cues] == texts and state_for(project)._active is None
    blob.write_bytes(good)                                # 附件回來了，就能照常編輯
    import_captions(project).redo()
    assert len(project.cues) == len(texts) + 1
