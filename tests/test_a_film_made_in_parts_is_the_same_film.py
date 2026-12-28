"""分段同時壓制：接起來的影片要和一次壓完的一模一樣——每一格都在、順序對、跨接縫的字幕不斷、聲音沒有接痕；
任何一段失敗或按了取消，舊的成片原封不動，也不留下暫存檔與程序。

用 CPU 編碼器真的走完整條流程（分段、連續音訊、接合、檢查、發布），不需要顯示卡。"""
import os
import shutil
import stat
import subprocess
from dataclasses import replace
from pathlib import Path

import av
import numpy as np
import psutil
import pytest

from twobyteasr.exports.parallel_video_export import render_parallel_native
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.system.platform_media import ffmpeg_tool

FFMPEG = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="需要 ffmpeg")
BITS, CELL = 8, 40


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    """每一格上半部用八個黑白格子寫著自己的號碼；聲音每秒換一個音高。"""
    path = tmp_path_factory.mktemp("film") / "source.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s={BITS * CELL}x180:r=30:d=8",
                    "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*(300+100*floor(t))*t):s=48000:d=8",
                    "-vf", f"geq=lum='if(lt(Y,90)*gte(mod(floor(N/pow(2,floor(X/{CELL}))),2),1),235,16)':cb=128:cr=128,format=yuv420p",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-c:a", "aac", str(path)], check=True, timeout=120)
    return path


@pytest.fixture
def job(film, tmp_path):
    """從第 1 秒起做 6 秒；一條白色橫條當字幕，2.5–4.5 秒，會跨過分段的接縫。"""
    caption = tmp_path / "caption.ass"
    caption.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, "
                       "PrimaryColour, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\nStyle: D,Arial,20,&H00FFFFFF,0,0,7,0,0,0\n\n[Events]\n"
                       "Format: Layer, Start, End, Style, Text\nDialogue: 0,0:00:01.50,0:00:03.50,D,{\\pos(0,120)\\p1}m 0 0 l 320 0 320 40 0 40\n", "utf-8")
    folder = tmp_path / "out"
    folder.mkdir()
    return RenderJob(str(film), str(caption), str(folder / "out.mp4"),
                     RenderSettings(encoder="libx264", preset="ultrafast", quality_mode="crf", quality=14, width=320, height=180, fps=30, audio_codec="aac"),
                     start_seconds=1, duration_seconds=6, overwrite_existing=True)


def pictures(path):
    """(這一格寫的號碼, 有沒有字幕, 顯示時間)"""
    found = []
    with av.open(str(path)) as media:
        for frame in media.decode(video=0):
            grey = frame.to_ndarray(format="gray")
            number = sum(1 << bit for bit in range(BITS) if grey[20:70, bit * CELL + 10:(bit + 1) * CELL - 10].mean() > 125)
            found.append((number, bool(grey[125:155].mean() > 125), float(frame.pts * frame.time_base)))
    return found


def sound(path):
    with av.open(str(path)) as media:
        return np.concatenate([frame.to_ndarray() for frame in media.decode(audio=0)], axis=1)


def leftovers(job):
    return sorted(p.name for p in Path(job.output_path).parent.iterdir() if p != Path(job.output_path))


def running():
    return [p.pid for p in psutil.Process().children(recursive=True) if p.is_running() and p.status() != psutil.STATUS_ZOMBIE and "ff" in p.name()]


def parts(job, count, **changes):
    return replace(job, export_context=dict(parallel_segments=count), completion_metadata={}, **changes)


@pytest.mark.parametrize("count", [2, 4])
def test_the_joined_film_equals_the_one_made_in_one_go(job, tmp_path, count):
    whole = replace(job, output_path=str(tmp_path / "whole.mp4"), export_context=dict(parallel_segments=1), completion_metadata={})
    run_render_job(FFMPEG, whole)
    ready, reports = parts(job, count), []
    assert render_parallel_native(FFMPEG, ready, progress=reports.append) == Path(job.output_path).resolve()
    made = pictures(job.output_path)
    assert [number for number, _, _ in made] == list(range(30, 210)), "一格不少、不重複、不倒退"
    assert [(number, caption) for number, caption, _ in made] == [(number, caption) for number, caption, _ in pictures(whole.output_path)]
    assert 55 <= sum(caption for _, caption, _ in made) <= 65, "字幕兩秒，跨過接縫也不中斷"
    assert np.allclose([at for _, _, at in made], np.arange(180) / 30, atol=1e-3)
    assert np.array_equal(sound(job.output_path), sound(whole.output_path)), "聲音只能整條壓一次，不能在接縫重壓"
    assert ready.completion_metadata["parallel_segments"] == count and leftovers(job) == [] and running() == []
    counted = [int(row["frame"]) for row in reports if str(row.get("frame", "")).isdigit()]
    assert counted and counted == sorted(counted) and counted[-1] == 180, "進度只會往前，最後剛好全部"


def broken_tool(folder, last):
    """和真的一樣的 ffmpeg，只有第二段會壞掉；其他段壓得很久，要等著被停下來。"""
    folder.mkdir()
    (folder / "ffprobe").symlink_to(Path(FFMPEG).with_name("ffprobe"))
    tool = folder / "ffmpeg"
    tool.write_text(f'#!/bin/sh\ncase "$*" in *segment-001*) echo "{last}" >&2; exit 1;; *segment-000*) exec sleep 60;; esac\nexec "{FFMPEG}" "$@"\n')
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    return str(tool)


@pytest.mark.skipif(os.name == "nt", reason="假的 ffmpeg 用 shell 寫成")
def test_one_broken_part_stops_the_others_and_keeps_the_old_film(job, tmp_path):
    Path(job.output_path).write_bytes(b"the film from yesterday")
    tool = broken_tool(tmp_path / "tools", "[error] Error while decoding: Invalid data found when processing input")
    ready = parts(job, 3)
    with pytest.raises(RuntimeError, match="Invalid data found") as caught:  # 不能說成使用者取消
        render_parallel_native(tool, ready)
    assert not isinstance(caught.value, InterruptedError)
    assert Path(job.output_path).read_bytes() == b"the film from yesterday" and leftovers(job) == []
    assert not [p for p in psutil.Process().children(recursive=True) if p.name() in ("sleep", "ffmpeg") and p.status() != psutil.STATUS_ZOMBIE]


def test_stopping_halfway_leaves_nothing_behind(job):
    Path(job.output_path).write_bytes(b"the film from yesterday")
    asked = []

    def stop():
        asked.append(1)
        return len(asked) > 6
    with pytest.raises(InterruptedError):
        render_parallel_native(FFMPEG, parts(job, 3), cancelled=stop)
    assert Path(job.output_path).read_bytes() == b"the film from yesterday" and leftovers(job) == [] and running() == []


def test_a_film_without_sound_is_joined_too(job):
    ready = parts(job, 2, settings=replace(job.settings, audio_codec="none"))
    render_parallel_native(FFMPEG, ready)
    with av.open(job.output_path) as media:
        assert not media.streams.audio
    assert [number for number, _, _ in pictures(job.output_path)] == list(range(30, 210)) and leftovers(job) == []
