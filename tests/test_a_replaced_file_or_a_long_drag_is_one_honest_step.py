"""重新連結素材、一直拖著字幕、匯入字幕、AI 重新斷句：畫面上看到的要跟著變，按一次復原就完全回到之前。"""
import os
import shutil
import subprocess

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_moving_many_captions_moves_each_as_asked import film
from twobyteasr.caption_style.caption_layer_transform import resolved_values, transform_command
from twobyteasr.exports import smart_gop
from twobyteasr.exports.studio_render import RenderSettings
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import relink_media_asset

FFMPEG = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def state(p):
    sequence = sequence_of(p)
    clip, = p.video_tracks[0].clips
    return (p.media.path, p.media.duration_ms, p.media.fingerprint, (p.media.width, p.media.height),
            [(part.source_path, part.source_in_ms, part.source_out_ms, part.timeline_out_ms) for part in sequence.segments],
            (clip.source_out_ms, clip.timeline_out_ms))


@pytest.mark.parametrize("same_place", [True, False], ids=["the file itself was replaced", "the file moved"])
@pytest.mark.parametrize("length", [12_000, 5_000], ids=["longer", "shorter"])
def test_a_relinked_video_changes_the_whole_project_in_one_step(tmp_path, same_place, length):
    old = str((tmp_path / "舊.mp4").absolute())
    new = old if same_place else str((tmp_path / "新.mp4").absolute())
    p = SubtitleProject(StudioMedia(old, duration_ms=8000, width=640, height=360, fingerprint="first"))
    p.validate()
    asset, before = p.media_pool[0], state(p)
    assert before[1] == before[5][1] == 8000
    identity = dict(fingerprint="second", duration_ms=length, has_video=True, has_audio=False, width=1920, height=1080)
    stack = QUndoStack()
    stack.push(media_graph_command(p, "重新链接素材", lambda working: relink_media_asset(
        working, asset.asset_id, new, fingerprint="second", identity=identity)))
    after = state(p)
    assert after == (new, length, "second", (1920, 1080), [(new, 0, length, length)], (length, length))
    p.validate()
    stack.undo()
    assert state(p) == before
    stack.redo()
    assert state(p) == after


def test_one_drag_is_one_step_and_the_next_drag_is_another():
    p, stack = film(), QUndoStack()
    shown = lambda: [resolved_values(p, cue, "original")["position_x"] for cue in p.cues[:2]]
    start = shown()
    for x in (300., 420., 555.):
        stack.push(transform_command(p, ["c0"], "original", dict(position_x=x), merge_token="第一次拖動"))
    assert stack.count() == 1 and shown()[0] == pytest.approx(555., abs=.02)
    stack.push(transform_command(p, ["c0"], "original", dict(position_x=700.), merge_token="第二次拖動"))
    stack.push(transform_command(p, ["c0"], "original", dict(position_x=710.)))
    stack.push(transform_command(p, ["c0"], "original", dict(position_x=720.)))
    assert stack.count() == 4, "放開後再拖、直接輸入數值，各自是一步"
    stack.push(transform_command(p, ["c1"], "original", dict(position_x=99.), merge_token="第二次拖動"))
    assert stack.count() == 5, "拖別句不可以併進前一句"
    stack.setIndex(1)
    assert shown()[0] == pytest.approx(555., abs=.02) and shown()[1] == pytest.approx(start[1], abs=.02)
    stack.undo()
    assert shown() == pytest.approx(start, abs=.02), "一次復原就回到拖動之前"


def test_letting_go_of_a_turn_puts_the_line_straight_again():
    p, stack = film(), QUndoStack()
    before = [resolved_values(p, cue, "original") for cue in p.cues]
    stack.push(transform_command(p, ["c0", "c1"], "original", dict(rotation=30., scale_x=150., position_y=200.)))
    assert [resolved_values(p, cue, "original")["rotation"] for cue in p.cues[:3]] == [30., 30., before[2]["rotation"]]
    stack.push(transform_command(p, ["c0"], "original", {}, reset=True))
    values = [resolved_values(p, cue, "original") for cue in p.cues]
    assert values[0] == before[0] and values[1]["rotation"] == 30. and values[2:] == before[2:]


@pytest.mark.skipif(not FFMPEG, reason="沒有 ffmpeg")
@pytest.mark.parametrize("place", [40, -1], ids=["near the start", "last byte"])
def test_an_edited_file_is_no_longer_the_one_this_program_made(tmp_path, monkeypatch, place):
    """快速匯出只能複製本程式自己編碼的檔；檔案內容被改過就不能再相信，即使大小和日期都沒變。"""
    from types import SimpleNamespace
    from twobyteasr.exports import export_run_log
    notes = []
    monkeypatch.setattr(export_run_log, "note_export", lambda name, values: notes.append((name, values)))
    monkeypatch.setattr(smart_gop, "_receipts", smart_gop.OrderedDict())
    path = tmp_path / "成品.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(path)], check=True, timeout=60)
    settings = RenderSettings(encoder="libx264", width=160, height=90, fps=30, audio_codec="none", gop=15)
    key = smart_gop.seal_encoded_source(path, FFMPEG, settings)
    content, dates = bytearray(path.read_bytes()), path.stat()
    content[place] ^= 1
    path.write_bytes(content)
    os.utime(path, ns=(dates.st_atime_ns, dates.st_mtime_ns))
    clip = dict(id="v", asset_id="a", timeline_in_ms=0, timeline_out_ms=2000, source_in_ms=0, source_out_ms=2000)
    graph = dict(audio_mix=[], duration_ms=2000, video_tracks=[dict(id="V1", clips=[clip])], media_pool=[
        dict(asset_id="a", canonical_source=str(path), video_metadata=dict(has_video=True, width=160, height=90))])
    job = SimpleNamespace(export_context=dict(smart_gop_receipt=key), direct_video_graph=graph, settings=settings, ass_path=None, preview_callback=None,
                          preview_url=None, edit_segments=None, composition_resolved=None, video_graph=None, duration_seconds=2.0, start_seconds=0.0,
                          completion_metadata={}, output_path=str(tmp_path / "出.mp4"), media_path=str(path))
    assert smart_gop.attempt(FFMPEG, job) is None
    (name, values), = notes
    assert name == "smart_gop_fallback" and "source bytes" in values["reason"]
