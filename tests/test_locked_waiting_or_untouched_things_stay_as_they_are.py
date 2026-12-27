"""不該動的就不動：鎖住的軌道不能加轉場或收掉空隙、還在排隊的任務不算中斷、沒改過的譯文不會被當成人工修改；
片段不照時間順序存放時，播放清單與交給別的軟體的檔案仍照時間走。"""
import copy
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import random
import uuid
from dataclasses import asdict
from fractions import Fraction

import pytest

from tests.test_cut_preview import project_for
from tests.test_manual_translation_track import app, page  # noqa: F401  (fixture)
from tests.test_other_editors_get_the_same_cut import STILLS
from tests.test_other_editors_get_the_same_cut import project as other_editors  # noqa: F401  (fixture)
from tests.test_ripple_keeps_every_moment import timeline
from twobyteasr.exports import cut_interchange
from twobyteasr.playback import project_edl
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.recognition import task_journal as tasks
from twobyteasr.recognition.service import RunOptions
from twobyteasr.studio.studio_translation_edit import TranslationTextEdit
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline.clip_time_mapper import project_to_source_exact, source_to_project
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_transitions import set_transition


def everything(project):
    return copy.deepcopy((project.studio_state, [asdict(t) for t in (*project.video_tracks, *project.audio_tracks)],
                          [asdict(c) for c in project.cues]))


# ---- 鎖住的軌道 ----
def test_a_locked_track_takes_no_transition(tmp_path):
    project = project_for(tmp_path / "a.mp4", [(0, 500), (500, 1000)])
    seam = dict(left_clip_id="clip-0", right_clip_id="clip-1", duration_ms=300)
    assert set_transition(copy.deepcopy(project), "video", "V1", **seam)["duration_ms"] == 300, "沒鎖的時候可以加"
    project.video_tracks[0].locked = True
    before = everything(project)
    with pytest.raises(ValueError, match="锁定"):
        set_transition(project, "video", "V1", **seam)
    assert everything(project) == before


def test_the_gap_on_a_locked_audio_track_stays(tmp_path):
    project = timeline(random.Random(3), tmp_path)
    linked = {group.audio_track_id for group in project.av_track_groups if group.linked}
    lane = next(t for t in project.audio_tracks if t.clips and t.id not in linked)
    for clip in {id(clip): clip for track in (*project.video_tracks, *project.audio_tracks) for clip in track.clips}.values():
        clip.timeline_in_ms, clip.timeline_out_ms = clip.timeline_in_ms + 900, clip.timeline_out_ms + 900
    lane.clips[0].timeline_in_ms, lane.clips[0].timeline_out_ms = 900, 3900
    lane.locked = False
    assert clip_edit_command(project, lane.id, "gap", start=0, end=900) is not None, "沒鎖的時候可以收掉"
    lane.locked = True
    before = everything(project)
    with pytest.raises(ValueError, match="锁定"):
        clip_edit_command(project, lane.id, "gap", start=0, end=900)
    assert everything(project) == before


# ---- 還在排隊的任務 ----
def test_a_waiting_task_is_not_called_interrupted_while_its_program_lives(tmp_path):
    media = tmp_path / "a.wav"
    media.write_bytes(b"x")
    job = uuid.uuid4().hex
    journal = tasks.TaskJournal(job, tmp_path / "tasks").create([str(media)], RunOptions(job_id=job))
    assert tasks.reconcile(journal.path)["status"] == "queued", "程式還開著，只是還沒輪到"
    row = json.loads(journal.path.read_text("utf-8"))
    row["task"]["owner"]["created"] -= 1000  # 編號被別的程式拿去用了：原本的程式早就結束
    journal.path.write_text(json.dumps(row), "utf-8")
    assert tasks.reconcile(journal.path)["status"] == "interrupted"


# ---- 沒改過的譯文 ----
def test_leaving_an_untouched_translation_changes_nothing(page):
    editor = TranslationTextEdit(page)
    editor.bind(page.project, "171", "自動翻譯的內容")
    before, steps = copy.deepcopy(page.project.generation_metadata), page.undo_stack.count()
    editor.commit()
    assert page.project.generation_metadata == before and page.undo_stack.count() == steps, "只是點進去再離開，不算修改"
    editor.insertPlainText("改過的")
    editor.commit()
    assert st.records_of(page.project)["171"]["text"].startswith("改過的") and page.undo_stack.count() == steps + 1
    editor.deleteLater()


# ---- 素材時間 ----
@pytest.mark.parametrize("rate", [1.0, 2.0, 0.5])
def test_a_moment_outside_the_clip_has_no_picture(rate):
    clip = dict(timeline_in_ms=1000, timeline_out_ms=3000, source_in_ms=5000, source_out_ms=5000 + round(2000 * rate), playback_rate=rate)
    assert project_to_source_exact(clip, Fraction(999, 1000)) is None and project_to_source_exact(clip, Fraction(3)) is None
    assert project_to_source_exact(clip, Fraction(1)) == 5
    assert project_to_source_exact(clip, Fraction(2)) == Fraction(5) + Fraction(str(rate))
    assert source_to_project(clip, 4999) is None and source_to_project(clip, clip["source_out_ms"] + 1) is None
    assert source_to_project(clip, 5000) == 1000 and source_to_project(clip, clip["source_out_ms"]) == 3000


# ---- 片段不照時間順序存放 ----
def test_playing_the_cut_follows_time_not_the_stored_order(tmp_path):
    project = project_for(tmp_path / "a.mp4", [(0, 500), (2000, 2700), (1000, 1300)])
    expected = project_edl.describe(project, playback_plan(project)).runs
    assert [(run.start_ms, run.end_ms) for run in expected] == [(0, 500), (2000, 2700), (1000, 1300)]
    project.video_tracks[0].clips.reverse()
    assert project_edl.describe(project, playback_plan(project)).runs == expected


def test_a_clip_whose_material_is_gone_is_not_played_from_the_cut_list(tmp_path):
    project = project_for(tmp_path / "a.mp4", [(0, 500), (2000, 2700)])
    plan = playback_plan(project)
    plan.assets = {}
    assert project_edl.describe(project, plan) is None


def test_every_media_link_says_what_it_is(other_editors):
    """別的軟體靠 OTIO_SCHEMA 分辨每一塊是什麼，少了就整個檔打不開。"""
    document = json.loads(json.dumps(cut_interchange.to_otio(other_editors, 25, STILLS)))
    clips, pending = [], [document]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            if str(node.get("OTIO_SCHEMA", "")).startswith("Clip."):
                clips.append(node)
            pending += node.values()
        elif isinstance(node, list):
            pending += node
    assert clips and all(reference["OTIO_SCHEMA"] == "ExternalReference.1" and reference["target_url"]
                         for clip in clips for reference in clip["media_references"].values())
