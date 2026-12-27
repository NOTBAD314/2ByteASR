"""失敗要說失敗、停止要真的停、別人的東西不能當成自己的：畫面編碼、匯出佇列、復原檔、聲紋、譯名。"""
import json
import subprocess
import sys
import threading
import time

import pytest

import subtitle_core  # noqa: F401
from tests.test_a_saved_scheme_knows_the_right_people import basis, heard, scheme, store  # noqa: F401  (fixture)
from tests.test_studio_audit_recovery import fixture as opened_page, recovery
from tests.test_studio_render_queue import _job
from tests.test_translation_name_contract import policy
from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.series_store import CastMember


@pytest.fixture(autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 匯出 ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code", [0, 3])
def test_an_encoder_that_reports_an_error_is_never_a_finished_picture(tmp_path, monkeypatch, code):
    """編碼器收完所有畫面、也寫出了檔案，最後卻回報錯誤（例如磁碟滿）：檔案不完整，不能當成匯出成功。"""
    from twobyteasr.exports import video_export
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    output = tmp_path / "out.mkv"
    program = f"import sys; sys.stdin.buffer.read(); open({str(output)!r}, 'wb').write(b'half'); sys.exit({code})"
    monkeypatch.setattr(video_export, "popen_hidden_subprocess", lambda _command, *, purpose, **options: subprocess.Popen([sys.executable, "-c", program], **options))
    graph = dict(media_pool=[], video_tracks=[dict(id="V1", clips=[])], width=64, height=36, fps=10, duration_ms=500)
    job = RenderJob("", "", str(output), RenderSettings(width=64, height=36, fps=10, audio_codec="none"), duration_seconds=.5, video_graph=graph)
    if code:
        with pytest.raises(RuntimeError, match=str(code)):
            video_export.compose_video("ffmpeg", job, output)
    else:
        assert video_export.compose_video("ffmpeg", job, output)


def test_an_export_stopped_by_closing_the_program_is_cancelled_not_failed(tmp_path):
    """關閉程式時選擇停止匯出：編碼器被中斷而回報的錯誤，不能寫成「匯出失敗」留在清單上。"""
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
    running = threading.Event()

    def runner(_ffmpeg, _job, *, progress, cancelled):
        running.set()
        end = time.monotonic() + 20
        while time.monotonic() < end and not cancelled():
            time.sleep(.01)
        raise RuntimeError("the encoder was interrupted")
    kept = RenderQueueStore(tmp_path / "queue.json")
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=kept, runner=runner)
    queue.enqueue(_job(tmp_path))
    assert running.wait(10)
    queue.stop(cancel_current=True, timeout=15)
    assert not queue._thread.is_alive()
    assert [(item.status, item.error) for item in kept.load()] == [("Cancelled", "")]


# ---- 復原檔 --------------------------------------------------------------------------------------------

def test_not_saving_keeps_a_recovery_file_that_was_exchanged_meanwhile(tmp_path):
    """按「不儲存」只能清掉自己載入的那一份；同名檔案已經換成別的內容（時間還一樣）時要留下。"""
    import os
    from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard
    from twobyteasr.projects.project_read_cache import identity
    page = opened_page(tmp_path)
    other = recovery(page, "other")
    page._recovered_autosave_pending = True
    page.project._loaded_recovery_source = other, identity(other), sp.autosave_effective_mtime_ns(other)
    dates = other.stat()
    changed = json.loads(other.read_text("utf-8"))
    changed["cues"][0]["text"] = "另一個視窗後來寫的，比較長的內容"
    other.write_text(json.dumps(changed, ensure_ascii=False), "utf-8")
    os.utime(other, ns=(dates.st_atime_ns, dates.st_mtime_ns))
    ProjectDirtyGuard(page)._discard_autosaves()
    assert other.exists()


# ---- 聲紋與譯名 -----------------------------------------------------------------------------------------

def test_two_programmes_never_share_their_voices(store):  # noqa: F811
    """兩個節目各自記住各自的人；刪掉或重錄其中一個，不能動到另一個。"""
    first = scheme(store, "甲")
    other = store.create("另一個節目")
    other.cast = [CastMember("m0", "乙")]
    store.save(other)
    second = other.id
    store.enroll_voiceprint(first, "m0", heard("?", basis(0)))
    store.enroll_voiceprint(second, "m0", heard("?", basis(1)))
    kept = json.dumps(store.load_voiceprints(first), sort_keys=True, default=str)
    assert kept != json.dumps(store.load_voiceprints(second), sort_keys=True, default=str)
    found, = store.match_episode_speakers(first, [heard("S00", basis(0))])
    assert (found.tier, found.cast_name) == ("automatic", "甲")
    stranger, = store.match_episode_speakers(first, [heard("S00", basis(1))])
    assert stranger.tier == "new", "別的節目的人在這裡是陌生人"


def test_a_name_from_the_library_wins_over_an_old_pair_for_each_of_its_spellings():
    from twobyteasr.glossary import translation_terms as terms
    library = policy(aliases=["エイミス", "アメイス"])
    for spelling in ("エイミスさん", "エイミス", "アメイス"):
        chosen = terms.effective_policy(library, [(spelling, "艾米")], "ja", "zh-Hans")
        assert {row["target"] for row in terms.relevant(chosen, "ja", "zh-Hans", f"{spelling}です")} == {"爱弥斯小姐"}
    other = terms.effective_policy(library, [("ボブ", "鲍勃")], "ja", "zh-Hans")
    assert {row["target"] for row in terms.relevant(other, "ja", "zh-Hans", "ボブです")} == {"鲍勃"}


# ---- 字幕 ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("scale_y, lines, too_tall", [(100, 1, False), (50, 6, False), (100, 14, True), (300, 6, True)])
def test_a_caption_with_a_highlighted_word_is_too_tall_only_when_it_is(scale_y, lines, too_tall):
    """有個別上色的字時走另一條排版：直向縮放過的字幕，高度也要照縮放後的算。"""
    from tests.test_caption_export_layout import project
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    made = project("\n".join(f"第{number}行" for number in range(lines)), canvas=(1920, 1080), size=80)
    made.styles[0].scale_y = scale_y
    made.cues[0].appearance_override = {**(made.cues[0].appearance_override or {}), "text_marks": [dict(start=0, end=2, color="#ffcc00")]}
    caption = build_visual_cue_snapshot(made, made.cues[0].id).resolved_caption
    assert caption.line_count == lines and caption.requires_split is too_tall is caption.layout["overflow"]


@pytest.mark.parametrize("next_step", ["edit another line", "save"])
def test_a_late_write_to_a_held_caption_is_announced(tmp_path, next_step):
    """有人在交接前就拿著一句字幕，之後才改：這個改動要通知畫面和存檔，不能只留在那個物件上。"""
    from tests.test_caption_reclaim_20261207 import take
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.projects.studio_runtime_state import state_for
    made = opened(sp.save_project(recognised(3), tmp_path / "a.2byteproj"), True)
    made.__dict__["_test_store"] = StudioRevisionStore(made)
    state_for(made).subscribe(made.__dict__["_test_store"].consume)
    held = next(cue for cue in made.cues if cue.id == "c15")
    assert take(made) == "taken"
    heard_about = []
    state_for(made).subscribe(lambda change: heard_about.extend(change.affected_cue_ids))
    held.raw_ass_override = "{\\b1}"
    if next_step == "save":
        path = sp.save_project(made, tmp_path / "b.2byteproj")
    else:
        from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
        SetCueFieldsCommand(made, "c12", {"text": "改過"}, "字幕").redo()
        assert "c15" in heard_about
        path = sp.save_project(made, tmp_path / "b.2byteproj")
    assert next(cue for cue in sp.load_project(path).cues if cue.id == "c15").raw_ass_override == "{\\b1}"
