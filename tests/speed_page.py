"""一個真的 Studio 頁面：二十秒的片子、四句逐字字幕、三段片段。給變速面板的測試用。"""
from contextlib import contextmanager

import av
import numpy as np
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from .layer_parity import SIZE, pattern
from .studio_layers import opened

LONG = 20_000
CUTS = (6_000, 13_000)
WORDS = {"c0": (1_000, 2_000, 3_000), "c1": (5_000, 5_500, 5_900), "c2": (7_000, 8_500, 9_000), "c3": (14_000, 15_000, 16_000)}


def write_film(path):
    """二十秒，每秒十格，畫面每秒換一張；右聲道不同於左聲道。"""
    with av.open(str(path), "w") as output:
        picture = output.add_stream("mpeg4", rate=10)
        picture.width, picture.height, picture.pix_fmt = SIZE[0] // 2 * 2, SIZE[1] // 2 * 2, "yuv420p"
        sound = output.add_stream("pcm_s16le", rate=8000)
        sound.layout = "mono"
        pictures = [pattern(number)[:SIZE[1] // 2 * 2, :SIZE[0] // 2 * 2].copy() for number in range(20)]
        for number in range(LONG // 100):
            output.mux(picture.encode(av.VideoFrame.from_ndarray(pictures[number // 10], format="rgb24")))
            wave = (8_000 * np.sin(np.arange(800) * (.05 + .01 * (number // 10)))).astype(np.int16)
            frame = av.AudioFrame.from_ndarray(wave[None], format="s16", layout="mono")
            frame.sample_rate, frame.pts = 8000, number * 800
            output.mux(sound.encode(frame))
        output.mux(picture.encode())
        output.mux(sound.encode())
    return path


def write_project(folder, *, cuts=CUTS, over=()):
    """``over``：上面那條軌上的片段，同一部片的這幾段。"""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoClip, VideoTrack
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    movie = write_film(folder / "film.mkv")
    evidence, cues = {}, []
    for number, (name, edges) in enumerate(WORDS.items()):
        speaker = f"S0{number % 2}"
        words = [dict(text=f"{chr(0x7530 + number)}{chr(0x5c71 + k)}", start_ms=a, end_ms=b) for k, (a, b) in enumerate(zip(edges, edges[1:]))]
        text = "".join(word["text"] for word in words)
        evidence[f"segment:{number}"] = dict(
            start_ms=edges[0], end_ms=edges[-1], text=text, speaker_id=speaker, primary_source="moss", moss_text=text,
            moss_start=edges[0] / 1000, moss_end=edges[-1] / 1000, firered_text=text, firered_start=edges[0] / 1000,
            firered_end=edges[-1] / 1000, words=words)
        cues.append(StudioCue(name, edges[0], edges[-1], text, speaker, evidence_refs=[f"segment:{number}"]))
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, LONG, "speed", width=SIZE[0], height=SIZE[1]), cues=cues,
                              asr_evidence=evidence, speakers=[StudioSpeaker("S00", "甲"), StudioSpeaker("S01", "乙")])
    project.render_settings.update(play_res_x=SIZE[0] * 4, play_res_y=SIZE[1] * 4)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=10)
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    for moment in cuts:
        playhead_edit_command(project, "split", moment).redo()
    if over:
        project.video_tracks.append(VideoTrack("V2", "V2", [
            VideoClip(f"over{number}", project.media_pool[0].asset_id, start, end, start, end, audio_enabled=False)
            for number, (start, end) in enumerate(over)], z_index=1))
    return save_project(project, folder / "speed.2byteproj")


@contextmanager
def speed_page(folder, monkeypatch, **choices):
    QApplication.instance() or QApplication([])
    monkeypatch.setenv("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")          # 沒裝播放器、又是真的視窗時，頁面不設這個開不了
    with opened(write_project(folder, **choices), monkeypatch, seconds=30) as page:
        page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
        QApplication.processEvents()
        yield page
    # 用完就放掉。不然整個檔案的頁面會堆到第一次 qWait 才一起刪，一頁約一秒：
    # 等存檔的那條測試就在那一次等待裡把二十秒用完，明明存好了也算沒回報（2026-12-29 在 GitHub 上失敗的原因）。
    QCoreApplication.sendPostedEvents(page, QEvent.Type.DeferredDelete)


def spans(project):
    return [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in project.video_tracks[0].clips]


def word_times(project):
    from twobyteasr.recognition.cue_word_alignment import cue_words
    return {cue.id: [(word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]] for cue in project.cues}
