"""智能听校 plays the sound the recognizer heard, from the recognised file.

Not the edited mix: a cut, another clip, a speed change, a deleted stretch,
a second audio track or added music must not change which file and which
seconds are played. A file that is gone or is no longer the recognised one
gets a plain sentence and no sound.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QTimer, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from twobyteasr.playback import listen_clip  # noqa: E402
from twobyteasr.playback.cue_audio_preview import preview_cache_key, preview_command  # noqa: E402
from twobyteasr.playback.listen_clip import (ClipUnavailable, ListenPlayer, confirm_identity, identity_status,  # noqa: E402
                                             peaks_of, plan_clip, source_window, waveform)
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject  # noqa: E402
from twobyteasr.system.platform_media import ffmpeg_tool  # noqa: E402

FFMPEG = ffmpeg_tool()
RATE = 16000


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _tone(path, pieces):
    """A WAV whose pitch changes per (seconds, hz) piece, written without any tool."""
    parts, start = [], 0.0
    for seconds, hz in pieces:
        t = np.arange(int(seconds * RATE)) / RATE + start
        parts.append(np.sin(2 * np.pi * hz * t) * 12000)
        start += seconds
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(np.concatenate(parts).astype("<i2").tobytes())
    return str(path)


def _identity(path, **extra):
    stat = os.stat(path)
    return dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(), selection={}, **extra)


def _project(tmp_path, cues=(), *, domain="timeline", rate=1.0):
    """V1/A1: timeline 0-3 s = first.wav 10-13 s (600 Hz), timeline 3-6 s = second.wav 1-4 s (900 Hz).

    first.wav 0-10 s is 300 Hz; with ``rate`` 2 the first clip shows first.wav 10-16 s instead."""
    first = _tone(tmp_path / "first.wav", [(10, 300), (10, 600)])
    second = _tone(tmp_path / "second.wav", [(5, 900), (5, 1200)])
    base = SubtitleProject(media=StudioMedia(path=first, duration_ms=20000))
    base.validate()
    data = base.to_dict()
    asset = dict(data["media_pool"][0], offline=False, audio_metadata={"has_audio": True, "channels": 1,
                 "sample_rate": RATE, "stream_index": 0}, video_metadata={"has_video": False})
    other = dict(asset, asset_id="asset-b", canonical_source=second, display_name="second.wav", duration_ms=10000)
    data["media_pool"] = [asset, other]
    video = data["video_tracks"][0]["clips"][0]
    audio = data["audio_tracks"][0]["clips"][0]
    spans = [("clip-a", asset["asset_id"], (0, 3000), (10000, 10000 + round(3000 * rate)), rate),
             ("clip-b", "asset-b", (3000, 6000), (1000, 4000), 1.0)]
    data["video_tracks"][0]["clips"] = [dict(video, id=cid, asset_id=aid, timeline_in_ms=t[0], timeline_out_ms=t[1],
                                             source_in_ms=s[0], source_out_ms=s[1], playback_rate=r)
                                        for cid, aid, t, s, r in spans]
    data["audio_tracks"][0]["clips"] = [dict(audio, id="audio-" + cid, linked_video_clip_id=cid, asset_id=aid,
                                             timeline_in_ms=t[0], timeline_out_ms=t[1], source_in_ms=s[0],
                                             source_out_ms=s[1], playback_rate=r) for cid, aid, t, s, r in spans]
    data["video_tracks"][0]["locked"] = False
    segment = data["edit_sequence"]["segments"][0]
    data["edit_sequence"].update(video_track_locked=False, segments=[
        dict(segment, id=cid, source_path=first if aid != "asset-b" else second, timeline_in_ms=t[0],
             timeline_out_ms=t[1], source_in_ms=s[0], source_out_ms=s[1]) for cid, aid, t, s, _r in spans])
    data["render_settings"] = {"_cue_domain": domain} if domain == "timeline" else {}
    data["cues"] = [dict(id=cue_id, start_ms=a, end_ms=b, text=text) for cue_id, a, b, text in cues]
    project = SubtitleProject.from_dict(data)
    project.generation_metadata["media_identity"] = _identity(first)
    project.generation_metadata["input_source_identities"] = {first: _identity(first), second: _identity(second)}
    return project


def _item(start, end, *, clock="source", cue=None, prev=None, nxt=None, lane=None, key="x"):
    return dict(id=f"listen:extra_tail:{cue}:{round(start * 1000)}:{key}", kind="extra_tail", cue_id=cue,
                prev_cue_id=prev, next_cue_id=nxt, text="示例字幕啊", source_range=[start, end], clock=clock,
                media={"identity": None, "lane": lane})


def _name(window):
    return Path(window["path"]).name


def _span(window):
    return round(window["start_s"], 3), round(window["end_s"], 3)


# ------------------------------------------------------------------ the recognised file, not the edit

def test_a_source_item_plays_the_recognised_file_with_padding_whatever_the_edit_shows(tmp_path):
    project = _project(tmp_path)
    window = source_window(project, _item(11.2, 11.4))
    assert _name(window) == "first.wav" and _span(window) == (10.4, 12.0)
    assert window["suspect"] == (11.2, 11.4) and window["clock"] == "source" and window["scope"] == "suspect"
    assert window["stream_index"] == 0 and window["vocals"] is False
    # A stretch that was deleted from the timeline is still in the file the recognizer heard.
    deleted = source_window(project, _item(5.0, 5.2))
    assert _name(deleted) == "first.wav" and _span(deleted) == (4.2, 5.8)


def test_added_music_is_never_part_of_the_clip(tmp_path):
    project = _project(tmp_path)
    music = _tone(tmp_path / "bgm.wav", [(8, 2000)])
    project.media_pool.append(MediaAsset("bgm", music, "bgm.wav", duration_ms=8000,
                                         video_metadata={"has_video": False}, audio_metadata={"has_audio": True}))
    project.audio_tracks.append(AudioTrack("A-bgm", "BGM", [AudioClip("bgm-clip", "bgm", 0, 8000, 0, 8000)]))
    plan = plan_clip(project, _item(11.2, 11.4))
    assert [(Path(layer["source_path"]).name, layer["track_id"]) for layer in plan.layers] == [
        ("first.wav", "listen-source")]
    assert plan.clock == "source" and plan.diagnostic()["layers"][0]["played_source_ms"] == [10400, 12000]
    # Also for an item that only knows its place on the edited timeline: the music lies over it, the clip is the source.
    timeline = plan_clip(project, _item(1.2, 1.4, clock="timeline"))
    assert [Path(layer["source_path"]).name for layer in timeline.layers] == ["first.wav"]


def test_padding_is_clamped_and_never_cuts_inside_the_suspect(tmp_path):
    project = _project(tmp_path)
    assert _span(source_window(project, _item(0.3, 0.5))) == (0.0, 1.1)             # file start
    assert _span(source_window(project, _item(19.7, 19.9))) == (18.9, 20.0)         # file end (20 s)
    assert _span(source_window(project, _item(11.2, 11.4), before=0, after=0)) == (11.2, 11.4)
    assert _span(source_window(project, _item(11.2, 11.4), before=2.0, after=0.25)) == (9.2, 11.65)
    assert _span(source_window(project, _item(11.2, 11.4), before=99, after=-3)) == (6.2, 11.4)   # bounded padding
    assert _span(source_window(project, _item(11.3, 11.3))) == (10.5, 11.9)         # a word with no length
    for bad in ([], [5.0], [5.0, 4.0], None, ["a", "b"]):
        with pytest.raises(ClipUnavailable) as caught:
            source_window(project, dict(_item(1, 2), source_range=bad))
        assert caught.value.code == "no_range" and "位置" in str(caught.value)
    with pytest.raises(ClipUnavailable) as caught:
        source_window(project, _item(1.0, 80.0))
    assert caught.value.code == "too_long"


# ------------------------------------------------------------------ items that only know the timeline

def test_timeline_items_map_through_a_cut_timeline_and_two_clips(tmp_path):
    project = _project(tmp_path)
    early = source_window(project, _item(1.2, 1.4, clock="timeline"))
    assert _name(early) == "first.wav" and early["suspect"] == (11.2, 11.4) and _span(early) == (10.4, 12.0)
    late = source_window(project, _item(4.2, 4.4, clock="timeline"))
    assert _name(late) == "second.wav" and late["suspect"] == (2.2, 2.4) and _span(late) == (1.4, 3.0)


def test_a_range_across_a_cut_or_in_a_deleted_stretch_is_refused_not_played_elsewhere(tmp_path):
    project = _project(tmp_path)
    for start, end in ((2.9, 3.1), (6.5, 6.7)):
        with pytest.raises(ClipUnavailable) as caught:
            source_window(project, _item(start, end, clock="timeline"))
        assert caught.value.code == "unmapped" and "不提供试听" in str(caught.value)
    # A clip of a file the recognizer never heard is not evidence either.
    project.generation_metadata["input_source_identities"].pop(str(tmp_path / "second.wav"))
    with pytest.raises(ClipUnavailable) as caught:
        source_window(project, _item(4.2, 4.4, clock="timeline"))
    assert caught.value.code == "unmapped"


def test_a_speed_change_is_undone_when_mapping_to_the_source(tmp_path):
    project = _project(tmp_path, rate=2.0)           # timeline 0-3 s shows first.wav 10-16 s
    window = source_window(project, _item(1.0, 1.2, clock="timeline"))
    assert _name(window) == "first.wav" and window["suspect"] == (12.0, 12.4)
    assert _span(window) == (11.2, 13.0)             # padding is in real seconds of the recording
    assert plan_clip(project, _item(1.0, 1.2, clock="timeline")).layers[0]["playback_rate"] == 1.0


def test_two_audio_tracks_play_the_track_that_was_recognised(tmp_path):
    project = _project(tmp_path)
    video = project.video_tracks[0]
    dub = AudioTrack(id="A2", name="A2", stream_ordinal=1, linked_video_track_id=video.id, muted=True)
    dub.clips = [AudioClip(**dict(vars(clip), id="dub-" + clip.id, stream_index=1))
                 for clip in project.audio_tracks[0].clips]
    project.audio_tracks.append(dub)
    main = project.audio_tracks[0].id
    assert source_window(project, _item(1.2, 1.4, clock="timeline", lane="A2"))["stream_index"] == 1
    assert source_window(project, _item(1.2, 1.4, clock="timeline", lane=main))["stream_index"] == 0
    # A source-clock item learns its track from the speaker it belongs to.
    first = str(tmp_path / "first.wav")
    project.studio_state["speaker_audio_sources"] = {
        "S00": dict(lane_id=main, source_path=first, ordinal=0, stream_index=1),
        "S01": dict(lane_id="A2", source_path=first, ordinal=1, stream_index=2)}
    window = source_window(project, _item(11.2, 11.4, lane="A2"))
    assert _name(window) == "first.wav" and window["stream_index"] == 1 and _span(window) == (10.4, 12.0)
    assert plan_clip(project, _item(11.2, 11.4, lane="A2")).layers[0]["stream_index"] == 1
    assert source_window(project, _item(11.2, 11.4, lane=main))["stream_index"] == 0
    # The file-level choice of recognition is used when no track is named.
    project.studio_state.pop("speaker_audio_sources")
    project.generation_metadata["media_identity"]["selection"] = {"audio_stream": 1, "audio_stream_index": 2}
    assert source_window(project, _item(11.2, 11.4))["stream_index"] == 1


def test_recognition_of_an_edited_timeline_maps_through_the_timeline_it_was_given(tmp_path):
    project = _project(tmp_path)
    first, second = str(tmp_path / "first.wav"), str(tmp_path / "second.wav")
    # The recognizer heard a rendered mix of the edit; later the edit changed completely.
    project.generation_metadata["timeline_recognition"] = {"sequence": project.to_dict()["edit_sequence"]}
    project.generation_metadata["media_identity"] = dict(path=str(tmp_path / "timeline.wav"), size=1, mtime_ns=1,
                                                         sha256="0" * 64, selection={})
    for track in (*project.video_tracks, *project.audio_tracks):
        track.clips = track.clips[:1]
        track.clips[0].timeline_in_ms, track.clips[0].timeline_out_ms = 50000, 53000
    late = source_window(project, _item(4.2, 4.4))
    assert late["path"] == second and late["suspect"] == (2.2, 2.4) and _span(late) == (1.4, 3.0)
    early = source_window(project, _item(1.2, 1.4))
    assert early["path"] == first and early["suspect"] == (11.2, 11.4)
    with pytest.raises(ClipUnavailable) as caught:
        source_window(project, _item(2.9, 3.1))
    assert caught.value.code == "unmapped"
    with pytest.raises(ClipUnavailable) as caught:
        source_window(project, _item(7.0, 7.2))          # past the end of what was recognised
    assert caught.value.code == "unmapped"


# ------------------------------------------------------------------ scopes

def test_line_and_neighbour_scopes_use_the_captions_own_source_times(tmp_path):
    cues = [("prev", 10000, 10800, "上一句"), ("cur", 11000, 12000, "这一句啊"), ("next", 12200, 13000, "下一句"),
            ("far", 19000, 19500, "很远")]
    project = _project(tmp_path, cues, domain="source")
    item = _item(11.8, 12.0, cue="cur", prev="prev", nxt="next")
    assert _span(source_window(project, item, "suspect")) == (11.0, 12.6)
    line = source_window(project, item, "line")
    assert _span(line) == (10.75, 12.25) and line["scope"] == "line" and line["suspect"] == (11.8, 12.0)
    around = source_window(project, item, "neighbours")
    assert _span(around) == (9.75, 13.25) and around["scope"] == "neighbours"
    # The suspect is never cut, even when it lies outside its line's own times.
    late = _item(12.05, 12.3, cue="cur", prev="prev", nxt="next")
    assert _span(source_window(project, late, "line")) == (10.75, 12.55)
    # No caption (a speech gap), a missing neighbour, an unknown caption: the shorter scope, said openly.
    gap = source_window(project, _item(15.0, 16.0), "neighbours")
    assert gap["scope"] == "suspect" and _span(gap) == (14.2, 16.6)
    lonely = source_window(project, _item(11.8, 12.0, cue="cur"), "neighbours")
    assert lonely["scope"] == "line" and _span(lonely) == (10.75, 12.25)
    with pytest.raises(ValueError):
        source_window(project, item, "everything")


def test_scopes_follow_edited_captions_through_their_receipts(tmp_path):
    from twobyteasr.timeline.studio_caption_timeline import CLOCK, KEY
    cues = [("prev", 200, 900, "上一句"), ("cur", 1000, 2000, "这一句啊"), ("next", 2100, 2800, "下一句"),
            ("other", 4000, 5000, "另一个素材")]
    project = _project(tmp_path, cues)
    first = str(tmp_path / "first.wav")
    # Captions live on the timeline; each remembers how far it is from the recognizer's clock.
    project.studio_state[KEY] = {"version": 1, "instances": {
        cue_id: {"source_path": first, CLOCK: -10000} for cue_id in ("prev", "cur")}}
    item = _item(11.8, 12.0, cue="cur", prev="prev", nxt="next")
    assert _span(source_window(project, item, "line")) == (10.75, 12.25)
    # "next" has no receipt: it is found through the clip under it (timeline 2.1-2.8 = first.wav 12.1-12.8).
    assert _span(source_window(project, item, "neighbours")) == (9.95, 13.05)
    # A neighbour that sits in another file is left out; the line alone remains.
    crossing = _item(11.8, 12.0, cue="cur", prev="other", nxt=None)
    assert source_window(project, crossing, "neighbours")["scope"] == "line"


def test_a_window_longer_than_a_minute_falls_back_to_a_shorter_scope(tmp_path):
    first = _tone(tmp_path / "long.wav", [(1, 300)])
    project = SubtitleProject(media=StudioMedia(path=first, duration_ms=200000))
    project.validate()
    data = project.to_dict()
    data["cues"] = [dict(id="prev", start_ms=1000, end_ms=2000, text="上"),
                    dict(id="cur", start_ms=90000, end_ms=95000, text="中"),
                    dict(id="long", start_ms=100000, end_ms=170000, text="很长的一句")]
    project = SubtitleProject.from_dict(data)
    item = _item(94.0, 94.5, cue="cur", prev="prev", nxt=None)
    window = source_window(project, item, "neighbours")
    assert window["scope"] == "line" and _span(window) == (89.75, 95.25)
    lengthy = source_window(project, _item(120.0, 120.5, cue="long"), "line")
    assert lengthy["scope"] == "suspect" and _span(lengthy) == (119.2, 121.1)


# ------------------------------------------------------------------ rate

def test_rate_changes_the_played_length_not_the_source_range(tmp_path):
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    lengths = {}
    for rate in listen_clip.RATES:
        plan = plan_clip(project, item, rate=rate)
        layer = plan.layers[0]
        assert (layer["source_in_ms"], layer["source_out_ms"], layer["playback_rate"]) == (10400, 12000, rate)
        assert plan.diagnostic()["layers"][0]["played_source_ms"] == [10400, 12000]
        lengths[rate] = plan.play_range_ms[1] - plan.play_range_ms[0]
    assert lengths == {1.0: 1600, 0.75: 2133, 0.5: 3200}
    assert len({preview_cache_key(plan_clip(project, item, rate=rate)) for rate in listen_clip.RATES}) == 3


@pytest.mark.skipif(not FFMPEG.is_file(), reason="bundled ffmpeg missing")
def test_decoded_sound_is_the_right_place_and_half_speed_keeps_the_pitch(tmp_path):
    project = _project(tmp_path)

    def decode(plan):
        command, _receipts = preview_command(plan, FFMPEG)
        command = command[:-7] + ["-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
        return np.frombuffer(subprocess.run(command, capture_output=True, check=True).stdout,
                             dtype=np.int16).astype(np.float64)

    def pitches(samples, window=0.2):
        size, found = int(16000 * window), []
        for start in range(0, len(samples) - size + 1, size):
            spectrum = np.abs(np.fft.rfft(samples[start:start + size] * np.hanning(size)))
            if spectrum.max() > 1e3:
                found.append(round(float(np.argmax(spectrum) * 16000 / size), -1))
        return found

    # 9.6-10.4 s of first.wav: 300 Hz up to 10.0 s, then 600 Hz. Timeline 0 would be 600 Hz from the start.
    edge = decode(plan_clip(project, _item(9.9, 10.1), before=0.3, after=0.3))
    assert abs(len(edge) / 16000 - 0.8) < 0.02
    heard = pitches(edge)
    assert heard[0] == 300 and heard[-1] == 600
    late = decode(plan_clip(project, _item(4.2, 4.4, clock="timeline")))
    assert set(pitches(late)) == {900}
    slow = decode(plan_clip(project, _item(11.2, 11.4), rate=0.5))
    assert abs(len(slow) / 16000 - 3.2) < 0.05          # 1.6 s of the recording, heard in 3.2 s
    assert set(pitches(slow)) == {600}                   # stretched in time, same pitch


# ------------------------------------------------------------------ identity

def _refused(project, item, code):
    with pytest.raises(ClipUnavailable) as caught:
        source_window(project, item)
    assert caught.value.code == code
    status = identity_status(project, item)
    assert status["state"] == code and status["message"] == str(caught.value)
    with pytest.raises(ClipUnavailable):
        plan_clip(project, item)
    return status


def test_the_same_file_plays_and_a_missing_one_says_so(tmp_path):
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    status = identity_status(project, item)
    assert status["state"] == "same" and status["message"] == "" and status["recorded"] is True
    os.remove(tmp_path / "first.wav")
    status = _refused(project, item, "missing")
    assert "first.wav" in status["message"] and "找不到" in status["message"]
    # Sound of another file under the same timeline place is never offered instead.
    _refused(project, _item(1.2, 1.4, clock="timeline"), "missing")


def test_a_replaced_file_of_the_same_name_is_refused(tmp_path):
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    _tone(tmp_path / "first.wav", [(3, 440)])                      # another recording, another size
    assert "不是识别时的那个文件" in _refused(project, item, "replaced")["message"]


def test_same_name_and_size_but_other_content_is_refused(tmp_path):
    project = _project(tmp_path)
    _tone(tmp_path / "first.wav", [(10, 310), (10, 610)])          # same length, other sound
    assert os.stat(tmp_path / "first.wav").st_size == project.generation_metadata["media_identity"]["size"]
    _refused(project, _item(11.2, 11.4), "replaced")


def test_a_touched_but_unchanged_file_is_the_same_once_its_content_is_proved(tmp_path, monkeypatch):
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    path = tmp_path / "first.wav"
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    assert identity_status(project, item)["state"] == "same"       # small: hashed on the spot
    # Too large to read on the GUI thread: no sound until the whole file was compared.
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 9_000_000_000))
    monkeypatch.setattr(listen_clip, "SMALL_HASH_BYTES", 0)
    status = _refused(project, item, "unconfirmed")
    assert status["confirmable"] is True and "还没确认" in status["message"]
    assert confirm_identity(project, item)["state"] == "same"
    assert identity_status(project, item)["state"] == "same"       # remembered for this very file state
    assert _span(source_window(project, item)) == (10.4, 12.0)


def test_a_relinked_copy_counts_only_with_the_same_content(tmp_path):
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    moved = tmp_path / "moved" / "first.wav"
    moved.parent.mkdir()
    os.replace(tmp_path / "first.wav", moved)
    assert identity_status(project, item)["state"] == "missing"    # nothing points at the new place yet
    project.media.path = str(moved)
    project.media_pool[0].canonical_source = str(moved)
    status = identity_status(project, item)
    assert status["state"] == "same" and status["relinked"] is True and status["path"] == str(moved)
    assert source_window(project, item)["path"] == str(moved)
    _tone(moved, [(10, 310), (10, 610)])                           # relinked to something else of the same size
    _refused(project, item, "replaced")


def test_a_project_without_a_recorded_identity_plays_its_own_media(tmp_path):
    project = _project(tmp_path)
    project.generation_metadata.pop("media_identity")
    project.generation_metadata.pop("input_source_identities")
    status = identity_status(project, _item(11.2, 11.4))
    assert status["state"] == "same" and status["recorded"] is False
    assert _name(source_window(project, _item(11.2, 11.4))) == "first.wav"
    os.remove(tmp_path / "first.wav")
    _refused(project, _item(11.2, 11.4), "missing")


def test_a_file_changed_after_planning_never_plays_from_an_old_cache_entry(tmp_path):
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    before = preview_cache_key(plan_clip(project, item))
    path = tmp_path / "first.wav"
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 3_000_000_000))
    after = preview_cache_key(plan_clip(project, item))            # same content: allowed again, but a new key
    assert after != before


# ------------------------------------------------------------------ vocals

def test_vocals_are_looked_up_and_never_started(tmp_path, monkeypatch):
    from twobyteasr.media import vocal_separation_service
    monkeypatch.setattr(vocal_separation_service.SeparationService, "separate",
                        lambda *a, **k: pytest.fail("a listen clip must never start a separation"))
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    plain = source_window(project, item, vocals=True)
    assert plain["vocals"] is False and _name(plain) == "first.wav"
    # A separated vocal track lies on the timeline from 0.2 s to 2.9 s (it was made from timeline 0.2-2.9).
    stem = _tone(tmp_path / "vocal.wav", [(2.7, 600)])
    project.media_pool.append(MediaAsset("stem", stem, "人声.wav", duration_ms=2700, video_metadata={"has_video": False},
                                         audio_metadata={"has_audio": True, "stem_role": "vocal"}))
    project.audio_tracks.append(AudioTrack("A-stem", "人声", [AudioClip("stem-clip", "stem", 0, 2700, 200, 2900)]))
    window = source_window(project, item, vocals=True)
    # Source 10.4-12.0 s is timeline 0.4-2.0 s, which is 0.2-1.8 s of the stem.
    assert window["vocals"] is True and _name(window) == "vocal.wav" and _span(window) == (0.2, 1.8)
    assert tuple(round(x, 3) for x in window["suspect"]) == (1.0, 1.2)
    assert Path(window["original_path"]).name == "first.wav" and window["original_range"] == (10.4, 12.0)
    assert [Path(layer["source_path"]).name for layer in plan_clip(project, item, vocals=True).layers] == ["vocal.wav"]
    assert _name(source_window(project, item, vocals=False)) == "first.wav"
    # The stem does not cover this window: the original, never half of each.
    edge = source_window(project, _item(12.6, 12.8), vocals=True)
    assert edge["vocals"] is False and _name(edge) == "first.wav"
    # Music or other stems are not vocals.
    project.media_pool[-1].audio_metadata["stem_role"] = "music"
    assert source_window(project, item, vocals=True)["vocals"] is False


# ------------------------------------------------------------------ the player

class _FakeCuePlayer(QObject):
    """CuePlayer's public face: states arrive when the test says so."""
    state_changed = Signal(str, str)
    failed = Signal(str)
    prefetched = Signal(str)

    def __init__(self):
        super().__init__()
        self.cue_id = self.state = ""
        self.last_plan = None
        self.plans, self.fetched, self.stops = [], [], 0
        self.cache = {}
        self.played_ms = None
        self.fetching = None

    def _emit(self, state):
        self.state = state
        self.state_changed.emit(self.cue_id, state)

    def play_plan(self, plan, key):
        self.stop()
        self.cue_id, self.last_plan = str(key), plan
        self.plans.append(plan)
        self._emit("loading")

    def start_output(self):
        self.cache[preview_cache_key(self.last_plan)] = b"\x00\x10" * 4800
        self._emit("playing")

    def finish(self):
        self._emit("")
        self.cue_id = ""

    def pause(self):
        self._emit("paused")

    def resume(self):
        self._emit("loading")

    def stop(self):
        self.stops += 1
        if self.cue_id:
            self._emit("")
        self.cue_id = ""

    def cached(self, plan):
        return self.cache.get(preview_cache_key(plan))

    def position_ms(self):
        return self.played_ms

    def prefetch(self, plan):
        if self.fetching is not None or preview_cache_key(plan) in self.cache:
            return False
        self.fetching = plan
        self.fetched.append(plan)
        return True

    def finish_prefetch(self):
        key = preview_cache_key(self.fetching)
        self.cache[key] = b"\x00\x20" * 9600
        self.fetching = None
        self.prefetched.emit(key)

    def shutdown(self):
        self.stop()


def _listen(app):
    fake = _FakeCuePlayer()
    player = ListenPlayer(player=fake)
    states, failures, positions = [], [], []
    player.state_changed.connect(lambda item_id, state: states.append((item_id[-1], state)))
    player.failed.connect(lambda item_id, message: failures.append((item_id[-1], message)))
    player.position.connect(lambda item_id, seconds: positions.append(round(seconds, 3)))
    return player, fake, states, failures, positions


def test_player_plays_reports_the_requested_range_and_ends(app, tmp_path):
    project = _project(tmp_path)
    player, fake, states, failures, positions = _listen(app)
    item = _item(11.2, 11.4, key="a")
    assert player.play(project, item) is True
    request = player.last_request
    assert request["item_id"] == item["id"] and Path(request["path"]).name == "first.wav"
    assert request["source_range"] == [10.4, 12.0] and request["suspect"] == [11.2, 11.4]
    assert (request["scope"], request["rate"], request["cache_hit"], request["stream_index"]) == ("suspect", 1.0, False, 0)
    assert request["requested_at"] > 0 and len(fake.plans) == 1 and len(fake.plans[0].layers) == 1
    fake.start_output()
    fake.played_ms = 500.0
    QTest.qWait(80)
    assert positions and positions[-1] == 10.9                     # seconds of first.wav, not of the clip
    fake.finish()
    assert states == [("a", "loading"), ("a", "playing"), ("a", "")] and not failures
    assert player.state == ""
    # Replay comes from the cache and says so; scope and rate are the ones set now.
    player.rate, player.scope = 0.5, "suspect"
    player.replay()
    assert player.last_request["cache_hit"] is False and player.last_request["rate"] == 0.5   # another rate, another clip
    fake.start_output()
    fake.played_ms = 1000.0                                        # one second heard at half speed
    QTest.qWait(80)
    assert positions[-1] == 10.9
    fake.finish()
    player.replay()
    assert player.last_request["cache_hit"] is True
    player.shutdown()


def test_only_the_verified_played_clip_can_supply_short_audio_evidence(app, tmp_path):
    project = _project(tmp_path)
    player, fake, *_ = _listen(app)
    item = _item(11.2, 11.4, key="a")
    try:
        assert player.play(project, item)
        fake.start_output()
        # Four seconds of stereo PCM in the playback cache. The captured evidence is mono and bounded.
        fake.cache[preview_cache_key(fake.last_plan)] = b"\x00\x10\x00\x20" * (4 * 48000)
        assert player.evidence_clip(project, item) is None
        fake.finish()
        data, seconds = player.evidence_clip(project, item)
        assert seconds == 3. and data == b"\x00\x18" * (3 * 16000)
        assert player.evidence_clip(project, dict(item, id="someone-else")) is None
        player.last_request["vocals"] = True
        assert player.evidence_clip(project, item) is None
        player.last_request["vocals"] = False
        player.last_request["plan_request"] = "stale"
        assert player.evidence_clip(project, item) is None
    finally:
        player.shutdown()


def test_loop_restarts_after_the_pause_and_stop_ends_it(app, tmp_path):
    project = _project(tmp_path)
    player, fake, states, _failures, _positions = _listen(app)
    player.loop, player.repeat_pause_ms = True, 60
    player.play(project, _item(11.2, 11.4, key="a"))
    fake.start_output()
    fake.finish()
    assert states[-1] == ("a", "waiting") and len(fake.plans) == 1
    QTest.qWait(20)
    assert len(fake.plans) == 1                                    # still inside the pause
    QTest.qWait(120)
    assert len(fake.plans) == 2 and states[-1] == ("a", "loading")
    fake.start_output()
    fake.finish()
    assert states[-1] == ("a", "waiting")
    player.stop()
    assert states[-1] == ("a", "") and player.state == ""
    QTest.qWait(150)
    assert len(fake.plans) == 2                                    # no repeat after stop
    # Pause inside the gap holds the loop; continuing replays.
    player.play(project, _item(11.2, 11.4, key="a"))
    fake.start_output()
    fake.finish()
    player.toggle()
    assert player.state == "paused"
    QTest.qWait(150)
    assert len(fake.plans) == 3
    player.toggle()
    assert len(fake.plans) == 4 and player.state == "loading"
    # Loop switched off while playing: the clip ends for good.
    player.loop = False
    fake.start_output()
    fake.finish()
    assert player.state == ""
    player.shutdown()


def test_pause_resume_toggle_and_switching_items(app, tmp_path):
    project = _project(tmp_path)
    player, fake, states, _failures, _positions = _listen(app)
    first, second = _item(11.2, 11.4, key="a"), _item(4.0, 4.2, key="b")
    player.play(project, first)
    fake.start_output()
    player.toggle()
    assert player.state == "paused"
    player.toggle()
    assert player.state == "loading"
    fake.start_output()
    player.play(project, second)                                   # the next item cuts the current one off
    assert ("a", "") in states and states[-1] == ("b", "loading")
    assert player.last_request["source_range"] == [3.2, 4.8]
    fake.start_output()
    fake.finish()
    assert states[-1] == ("b", "")
    player.toggle()                                                # Space on a finished item: again
    assert states[-1] == ("b", "loading") and len(fake.plans) == 3
    player.shutdown()


def test_an_unavailable_item_fails_with_its_sentence_and_plays_nothing(app, tmp_path):
    project = _project(tmp_path)
    player, fake, states, failures, _positions = _listen(app)
    player.play(project, _item(11.2, 11.4, key="a"))
    fake.start_output()
    os.remove(tmp_path / "first.wav")
    assert player.play(project, _item(12.0, 12.2, key="b")) is False
    assert states[-2:] == [("a", ""), ("b", "failed")] and failures[-1][0] == "b" and "找不到" in failures[-1][1]
    assert len(fake.plans) == 1 and player.last_request is None and fake.cue_id == ""
    # A decoder failure reaches the same signal with the item's id.
    assert player.play(project, _item(4.0, 4.2, key="c", clock="timeline")) is True
    fake.state = "failed"
    fake.failed.emit("这一句的音频无法读取：示例")
    assert player.state == "failed" and failures[-1] == ("c", "这一句的音频无法读取：示例")
    player.shutdown()


def test_prefetch_is_bounded_and_does_not_touch_what_plays(app, tmp_path):
    project = _project(tmp_path)
    player, fake, states, _failures, _positions = _listen(app)
    player.play(project, _item(11.2, 11.4, key="a"))
    fake.start_output()
    before = list(states)
    assert player.prefetch(project, _item(12.0, 12.2, key="b")) is True
    assert player.prefetch(project, _item(13.0, 13.2, key="c")) is False        # one decode ahead at a time
    assert len(fake.fetched) == 1 and len(fake.plans) == 1 and states == before and fake.stops == 1
    fake.finish_prefetch()
    assert states == before and player.state == "playing"
    assert player.prefetch(project, _item(12.0, 12.2, key="b")) is False         # already there
    player.play(project, _item(12.0, 12.2, key="b"))
    assert player.last_request["cache_hit"] is True
    os.remove(tmp_path / "second.wav")
    assert player.prefetch(project, _item(4.0, 4.2, key="d", clock="timeline")) is False   # nothing to fetch, no error
    player.shutdown()


def test_waveform_comes_from_the_decoded_clip(app, tmp_path):
    project = _project(tmp_path)
    player, fake, _states, _failures, _positions = _listen(app)
    item = _item(11.2, 11.4, key="a")
    assert waveform(project, item) is None                         # no player, no second decoder
    got = []
    assert waveform(project, item, player=player, ready=lambda item_id, data: got.append((item_id, data))) is None
    assert len(fake.fetched) == 1
    fake.finish_prefetch()
    assert got and got[0][0] == item["id"]
    data = waveform(project, item, player=player, bins=40)
    assert len(data["peaks"]) == 40 and data["suspect"] == (0.5, 0.625)        # 11.2-11.4 inside 10.4-12.0
    player.play(project, item)
    fake.start_output()
    assert player.waveform(bins=16)["suspect"] == (0.5, 0.625)
    loud = np.concatenate([np.zeros(960, "<i2"), np.full(960, 16384, "<i2")]).tobytes()
    assert peaks_of(loud, bins=2) == [0.0, 0.5] and peaks_of(b"", 8) == []
    player.shutdown()


def test_identity_can_be_confirmed_off_the_gui_thread(app, tmp_path, monkeypatch):
    project = _project(tmp_path)
    item = _item(11.2, 11.4, key="a")
    path = tmp_path / "first.wav"
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 7_000_000_000))
    monkeypatch.setattr(listen_clip, "SMALL_HASH_BYTES", 0)
    player, _fake, _states, failures, _positions = _listen(app)
    assert player.play(project, item) is False and "还没确认" in failures[-1][1]
    answers = []
    player.identity_checked.connect(lambda item_id, status: answers.append((item_id, status["state"])))
    assert player.confirm_identity(project, item) is True
    for _ in range(100):
        if answers:
            break
        QTest.qWait(20)
    assert answers == [(item["id"], "same")]
    assert player.play(project, item) is True
    player.shutdown()


# ------------------------------------------------------------------ CuePlayer: decoding ahead

class _StubThread(QObject):
    """Stands in for the ffmpeg thread: the test decides when a decode ends."""
    decoded = Signal(str, bytes)
    failed = Signal(str, str)
    finished = Signal()
    made = []

    def __init__(self, request_id, plan, parent=None):
        super().__init__(parent)
        self.request_id, self.plan, self.cancelled, self.running = request_id, plan, False, False
        _StubThread.made.append(self)

    def start(self):
        self.running = True

    def isRunning(self):
        return self.running

    def cancel(self):
        self.cancelled = True

    def wait(self, _ms=0):
        return True

    def complete(self, payload=None):
        self.running = False
        if payload is not None:
            self.decoded.emit(self.request_id, payload)
        self.finished.emit()


def test_cue_player_decodes_one_clip_ahead_into_its_cache(app, tmp_path, monkeypatch):
    from twobyteasr.playback import cue_player
    monkeypatch.setattr(cue_player, "_PreviewThread", _StubThread)
    _StubThread.made.clear()
    project = _project(tmp_path)
    player = cue_player.CuePlayer()
    started = []
    monkeypatch.setattr(player, "_start", lambda request, payload: started.append((request, len(payload))))
    current = plan_clip(project, _item(11.2, 11.4, key="a"))
    player.play_plan(current, "a")
    assert player.state == "loading" and len(_StubThread.made) == 1
    ahead, third = plan_clip(project, _item(12.0, 12.2, key="b")), plan_clip(project, _item(13.0, 13.2, key="c"))
    signals = []
    player.prefetched.connect(signals.append)
    assert player.prefetch(ahead) is True
    assert player.prefetch(ahead) is False                                          # it is being decoded already
    assert player.prefetch(third) is True                                           # waits its turn: one decode ahead at a time
    assert len(_StubThread.made) == 2 and not _StubThread.made[0].cancelled
    assert (player.request_id, player.state, player.cue_id) == (current.request_id, "loading", "a")
    _StubThread.made[1].complete(b"\x01\x00" * 4800)
    assert player.cached(ahead) is not None and signals == [preview_cache_key(ahead)] and not started
    assert (player.request_id, player.state) == (current.request_id, "loading")     # the current request is untouched
    assert len(_StubThread.made) == 3                                               # the one that waited started by itself
    assert player.prefetch(ahead) is False and player.prefetch(third) is False      # cached / being decoded
    # Asking to play the clip that is being decoded ahead waits for it; no second decoder starts.
    player.play_plan(third, "c")
    assert len(_StubThread.made) == 3 and player.state == "loading"
    _StubThread.made[2].complete(b"\x02\x00" * 9600)
    assert started == [(third.request_id, 19200)] and player.cached(third) is not None
    # A decode ahead that fails hands the waiting request to an ordinary decode.
    fourth = plan_clip(project, _item(14.0, 14.2, key="d"))
    assert player.prefetch(fourth) is True
    player.play_plan(fourth, "d")
    assert len(_StubThread.made) == 4
    _StubThread.made[3].complete(None)
    # The decoder of the first request was told to stop when it was replaced; the new one starts when it has.
    assert _StubThread.made[0].cancelled and len(_StubThread.made) == 4
    _StubThread.made[0].complete(None)
    assert len(_StubThread.made) == 5 and _StubThread.made[4].request_id == fourth.request_id
    assert player.position_ms() is None
    player.stop()


# ------------------------------------------------------------------ 第二次复查（G3）证明过的错处，各留一条

def _char_words(start, text, step=.25):
    return [dict(text=c, start=round(start + i * step, 3), end=round(start + (i + 1) * step, 3))
            for i, c in enumerate(text)]


def test_a_stretch_recognised_again_plays_its_place_on_the_timeline_not_the_stretchs_own_clock(tmp_path):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.recognition.range_recognition import range_payload
    from twobyteasr.subtitle_rules import listen_candidates
    from twobyteasr.timeline.studio_caption_timeline import CLOCK, KEY
    project = _project(tmp_path)            # timeline 0-3 s = first.wav 10-13 s
    result = SubtitleProject(media=StudioMedia(path=str(tmp_path / "range.wav"), duration_ms=2000),
                             cues=[StudioCue("k0", 200, 1200, "好的没问", evidence_refs=["segment:1"])])
    result.validate()
    raw = "好的没问啊"
    result.asr_evidence = {"segment:1": dict(
        start_ms=200, end_ms=1450, text="好的没问", speaker_id="S00", primary_source="api-primary",
        caption_arbitration=dict(
            provider_source=dict(raw_sentence_text=raw, timestamp_source="qwen31_native_word",
                                 valid_word_times=_char_words(.2, raw)),
            recording_edit=dict(kind="remove_verified_tail", before=raw, after="好的没问", start=1.2, end=1.45,
                                verified_by="tail-evidence-v3", words=[dict(text="啊", start=1.2, end=1.45)])))}
    payload = range_payload(result, 1000, 3000, prefix="r1")     # the stretch was timeline 1.0-3.0 s
    project.cues.extend(payload.cues)
    project.asr_evidence.update(payload.evidence)
    project.studio_state.setdefault(KEY, {"version": 1, "instances": {}}).setdefault("instances", {}).update(payload.receipts)
    cue = payload.cues[0]
    assert (cue.start_ms, cue.end_ms, payload.receipts[cue.id][CLOCK]) == (1200, 2200, 1000)
    # An entry of the main recognition's edge-word list at the same number of seconds is another place.
    project.generation_metadata["speech_coverage"] = {"final_words": [dict(
        start=1.2, end=1.45, text="别的话啊", suffix="啊", action="remove", policy="tail-evidence-v3", where="final_word")]}

    def mine():
        return [item for item in listen_candidates.build(project).items if item["cue_id"] == cue.id]

    for captured in (False, True):
        if captured:      # the same with the timeline the recognizer was given on record
            project.generation_metadata["timeline_recognition"] = {"sequence": project.to_dict()["edit_sequence"]}
        items = mine()
        assert [(item["kind"], item["clock"], item["source_range"]) for item in items] == [("extra_tail", "timeline", [2.2, 2.45])]
        assert "final_words" not in items[0]["evidence"]["sources"]
        window = source_window(project, items[0])
        # The stretch's 1.2 s is timeline 2.2 s, which is first.wav 12.2 s; the clip ends where the cut does.
        assert _name(window) == "first.wav" and tuple(window["suspect"]) == (12.2, 12.45) and _span(window) == (11.4, 13.0)
        line = source_window(project, items[0], "line")
        assert line["scope"] == "line" and _span(line) == (10.95, 12.7)

    # A project without a speech check of its own keeps the stretch's: that list counts from the start of
    # the stretch. The same second of the main recognition is another sentence and gets nothing from it.
    project.generation_metadata.pop("timeline_recognition")
    row = project.asr_evidence[payload.cues[0].evidence_refs[0]]
    row["caption_arbitration"].pop("recording_edit")
    main = StudioCue("m1", 200, 1150, "好的没问")
    project.cues.append(main)
    project.studio_state[KEY]["instances"]["m1"] = dict(source_cue_id="m1", source_start_ms=10200, source_end_ms=11150)
    project.generation_metadata["speech_coverage"]["input_offset_ms"] = 1000
    assert [(i["cue_id"], i["source_range"], i["evidence"]["sources"]) for i in listen_candidates.build(project).items
            if "final_words" in i["evidence"]["sources"]] == [(cue.id, [2.2, 2.45], ["final_words"])]
    # Half a second is taken out in front of it afterwards: the captions move, the list does not.
    receipt = project.studio_state[KEY]["instances"][cue.id]
    cue.start_ms, cue.end_ms, receipt[CLOCK] = 700, 1700, 500
    found = [i for i in listen_candidates.build(project).items if "final_words" in i["evidence"]["sources"]]
    assert [(i["cue_id"], i["source_range"]) for i in found] == [(cue.id, [1.7, 1.95])]


def test_a_caption_heard_on_a_track_that_is_another_file_plays_that_file_or_nothing(tmp_path):
    from twobyteasr.playback.listen_clip import sound_verified
    project = _project(tmp_path)
    mic = _tone(tmp_path / "mic.wav", [(6, 1500)])
    project.media_pool.append(MediaAsset("mic", mic, "mic.wav", duration_ms=6000, video_metadata={"has_video": False},
                                         audio_metadata={"has_audio": True, "channels": 1, "sample_rate": 16000}))
    track = AudioTrack("A2", "麦克风", [AudioClip("mic-clip", "mic", 0, 6000, 0, 6000)])
    project.audio_tracks.append(track)
    project.generation_metadata["input_source_identities"][mic] = _identity(mic)
    project.studio_state["speaker_audio_sources"] = {
        "A2-S00": dict(lane_id="A2", source_path=mic, ordinal=0, stream_index=0, asset_id="mic")}
    # As the candidate builder makes it: the project's one media identity plus the speaker's track.
    item = dict(_item(1.2, 1.4, lane="A2"), media={"identity": project.generation_metadata["media_identity"], "lane": "A2"})
    window = source_window(project, item)
    assert _name(window) == "mic.wav" and _span(window) == (0.4, 2.0) and sound_verified(project, item) is True
    project.generation_metadata["timeline_recognition"] = {"sequence": project.to_dict()["edit_sequence"]}
    captured = dict(item, media=dict(item["media"], basis="captured_timeline"))
    assert _name(source_window(project, captured)) == "mic.wav"
    project.generation_metadata.pop("timeline_recognition")
    # The track's file has its own identity check.
    recorded = project.generation_metadata["input_source_identities"].pop(mic)
    assert sound_verified(project, item) is False
    project.generation_metadata["input_source_identities"][mic] = dict(recorded, size=recorded["size"] + 2, sha256="0" * 64)
    with pytest.raises(ClipUnavailable) as replaced:
        source_window(project, item)
    assert replaced.value.code == "replaced" and sound_verified(project, item) is False
    project.generation_metadata["input_source_identities"][mic] = recorded
    # The clip was moved on its track: file time and timeline time no longer agree there, so the
    # place cannot be proved. Nothing is played - never the main file.
    clip = track.clips[0]
    clip.timeline_in_ms, clip.timeline_out_ms = 500, 6500
    for one in (item, captured):
        with pytest.raises(ClipUnavailable) as moved:
            source_window(project, one)
        assert moved.value.code == "other_track"
        assert sound_verified(project, one) is False


def test_the_clip_never_leaves_the_stretch_recognition_was_given(tmp_path):
    project = _project(tmp_path)
    project.generation_metadata["timeline_recognition"] = {"sequence": project.to_dict()["edit_sequence"]}
    # The recognizer was given second.wav 1.0-4.0 s (timeline 3-6 s). A first word right after the cut:
    assert _span(source_window(project, _item(3.05, 3.25))) == (1.0, 1.85)
    assert _span(source_window(project, _item(3.05, 3.25), before=2.0, after=1.5)) == (1.0, 2.75)
    # ... and a last word right before the end of the stretch.
    assert _span(source_window(project, _item(5.7, 5.9))) == (2.9, 4.0)
    project.generation_metadata.pop("timeline_recognition")
    assert _span(source_window(project, _item(3.05, 3.25, clock="timeline"))) == (1.0, 1.85)
    assert _span(source_window(project, _item(3.05, 3.25, clock="timeline"), before=2.0, after=1.5)) == (1.0, 2.75)
    assert _span(source_window(project, _item(5.7, 5.9, clock="timeline"))) == (2.9, 4.0)
    # A whole line or its neighbours are cut at the same place.
    cues = [("c1", 2000, 2900, "前一句"), ("c2", 3050, 3900, "这一句"), ("c3", 5200, 5950, "后一句")]
    project = _project(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path, cues)
    item = _item(3.05, 3.25, clock="timeline", cue="c2", prev="c1", nxt="c3")
    line = source_window(project, item, "line")
    assert line["scope"] == "line" and _span(line) == (1.0, 2.15)
    near = source_window(project, item, "neighbours")
    assert _name(near) == "second.wav" and near["start_s"] == 1.0 and near["end_s"] <= 4.0
    # The file itself was recognised whole: only its own ends limit the clip.
    whole = _project(tmp_path / "c" if (tmp_path / "c").mkdir() is None else tmp_path)
    assert _span(source_window(whole, _item(0.3, 0.5))) == (0.0, 1.1)


def test_heard_means_the_recognised_file_played_past_the_doubtful_part(app, tmp_path):
    project = _project(tmp_path)
    player, fake, _states, _failures, _positions = _listen(app)
    passed = []
    player.passed.connect(passed.append)
    one, two, three, four = (_item(11.2, 11.4, key=key) for key in "abcd")
    assert player.play(project, one) is True
    fake.start_output()
    assert passed == []                                    # the sound has only started
    fake.played_ms = 700.0                                 # first.wav 11.1 s: the doubtful part is 11.2-11.4 s
    QTest.qWait(80)
    assert passed == []
    fake.played_ms = 1050.0                                # 11.45 s: past its end
    QTest.qWait(80)
    assert passed == [one["id"]]
    QTest.qWait(80)
    fake.finish()
    assert passed == [one["id"]]                           # once per play
    # Stopped (the next item, Esc, a decision) before the doubtful part: not heard.
    assert player.play(project, two) is True
    fake.start_output()
    fake.played_ms = 300.0
    QTest.qWait(80)
    player.stop()
    assert passed == [one["id"]]
    # The clip ran to its end between two position readings: heard.
    assert player.play(project, three) is True
    fake.start_output()
    fake.finish()
    assert passed == [one["id"], three["id"]]
    # Separated vocals help the ear and prove nothing about the recognised file: never "heard".
    stem = _tone(tmp_path / "vocal.wav", [(2.7, 600)])
    project.media_pool.append(MediaAsset("stem", stem, "人声.wav", duration_ms=2700, video_metadata={"has_video": False},
                                         audio_metadata={"has_audio": True, "stem_role": "vocal"}))
    project.audio_tracks.append(AudioTrack("A-stem", "人声", [AudioClip("stem-clip", "stem", 0, 2700, 200, 2900)]))
    player.vocals = True
    assert player.play(project, four) is True and player.last_request["vocals"] is True
    fake.start_output()
    fake.played_ms = 1500.0
    QTest.qWait(80)
    fake.finish()
    assert passed == [one["id"], three["id"]]
    player.vocals = False
    assert player.play(project, four) is True and player.last_request["vocals"] is False
    fake.start_output()
    fake.finish()
    assert passed == [one["id"], three["id"], four["id"]]
    player.shutdown()


# ---------------------------------------------------------------- 同大小、同时间的另一个文件（G3 第 5 条）

def _swap(path, pieces):
    """Other sound of the same length under the same name, with the modification time put back."""
    before = os.stat(path)
    _tone(path, pieces)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = os.stat(path)
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)


def _wait(test, ms=4000):
    for _ in range(ms // 20):
        if test():
            return True
        QTest.qWait(20)
    return test()


def test_another_file_with_the_same_size_and_time_is_refused(tmp_path):
    from twobyteasr.playback.listen_clip import sound_verified
    project = _project(tmp_path)
    item = _item(11.2, 11.4)
    status = identity_status(project, item)
    assert status["state"] == "same" and status["checked"] is True and sound_verified(project, item) is True
    decoded = preview_cache_key(plan_clip(project, item))
    _swap(tmp_path / "first.wav", [(10, 310), (10, 610)])
    # Also right after the good file was compared in this very session.
    assert sound_verified(project, item) is False
    _refused(project, item, "replaced")
    # And sound decoded from the good file is not what this file sounds like.
    project.generation_metadata["media_identity"] = _identity(tmp_path / "first.wav")
    project.generation_metadata["input_source_identities"] = {}
    assert preview_cache_key(plan_clip(project, item)) != decoded


def test_a_large_file_plays_at_once_and_counts_only_after_its_content_was_compared(app, tmp_path, monkeypatch):
    from twobyteasr.playback.listen_clip import sound_verified
    monkeypatch.setattr(listen_clip, "SMALL_HASH_BYTES", 0)
    project = _project(tmp_path)
    item, second = _item(11.2, 11.4, key="a"), _item(12.2, 12.4, key="b")
    player, _fake, states, failures, _positions = _listen(app)
    answers = []
    player.content_checked.connect(answers.append)
    window = source_window(project, item)
    assert window["identity"]["state"] == "same" and window["identity"]["checked"] is False
    assert player.content_state(window) == "waiting" and sound_verified(project, item) is False
    assert player.play(project, item) is True and states[0] == ("a", "loading")
    assert player.prefetch(project, second) is True                # the same file: read once, not twice
    assert _wait(lambda: answers)
    QTest.qWait(60)
    assert [answer["checked"] for answer in answers] == [True] and failures == []
    assert sound_verified(project, item) is True
    assert player.content_state(source_window(project, second)) == "checked"
    player.shutdown()


def test_a_large_file_that_is_another_one_stops_playing_when_the_comparison_says_so(app, tmp_path, monkeypatch):
    from twobyteasr.playback.listen_clip import sound_verified
    monkeypatch.setattr(listen_clip, "SMALL_HASH_BYTES", 0)
    project = _project(tmp_path)
    item = _item(11.2, 11.4, key="a")
    _swap(tmp_path / "first.wav", [(10, 310), (10, 610)])
    player, fake, states, failures, _positions = _listen(app)
    answers = []
    player.content_checked.connect(answers.append)
    assert player.play(project, item) is True
    fake.start_output()
    assert _wait(lambda: answers)
    assert answers[0]["state"] == "replaced" and states[-1] == ("a", "failed") and fake.cue_id == ""
    assert "不是识别时的那个文件" in failures[-1][1] and sound_verified(project, item) is False
    assert player.play(project, item) is False
    player.shutdown()


def test_a_comparison_that_cannot_finish_is_not_repeated_and_says_so(app, tmp_path, monkeypatch):
    from twobyteasr.playback.listen_clip import sound_verified
    monkeypatch.setattr(listen_clip, "SMALL_HASH_BYTES", 0)
    reads = []
    monkeypatch.setattr(listen_clip, "_sha256", lambda path, cancel=None: reads.append(path))
    project = _project(tmp_path)
    item = _item(11.2, 11.4, key="a")
    player, _fake, _states, _failures, _positions = _listen(app)
    answers = []
    player.content_checked.connect(answers.append)
    assert player.play(project, item) is True and _wait(lambda: answers)
    assert player.content_state(source_window(project, item)) == "unproved" and sound_verified(project, item) is False
    assert player.play(project, item) is True
    QTest.qWait(80)
    assert len(reads) == 1
    # A project that wrote no SHA-256 down plays too, and nothing heard from it is proof.
    project.generation_metadata["media_identity"].pop("sha256")
    window = source_window(project, item)
    assert player.content_state(window) == "unproved" and sound_verified(project, item) is False
    player.shutdown()


# ---------------------------------------------------------------- 试听日志有上限

def test_the_preview_log_is_bounded_and_holds_no_caption_text(tmp_path, monkeypatch):
    import json
    from twobyteasr import runtime_paths
    from twobyteasr.playback import cue_audio_preview as preview
    monkeypatch.setattr(runtime_paths, "user_data_root", lambda: tmp_path)
    monkeypatch.setattr(preview, "LOG_BYTES", 20_000)
    log = tmp_path / "logs" / "proofread-preview.jsonl"
    log.parent.mkdir()
    log.write_bytes(b'{"event": "old"}\n' * 20_000)                  # it grew without a limit before
    project = _project(tmp_path)
    row = plan_clip(project, _item(11.2, 11.4)).diagnostic()
    assert "示例字幕" not in json.dumps(row, ensure_ascii=False)
    for number in range(400):
        preview.record_preview({"event": "proofread_preview_prepare", "number": number, **row})
    older = log.with_name("proofread-preview.1.jsonl")
    assert sorted(path.name for path in log.parent.iterdir()) == [older.name, log.name]
    assert log.stat().st_size <= 22_000 and older.stat().st_size <= 20_000
    kept = [json.loads(line) for path in (older, log) for line in path.read_text("utf-8").splitlines()]
    assert kept[-1]["number"] == 399 and [r["number"] for r in kept] == list(range(kept[0]["number"], 400))


# ---------------------------------------------------------------- 听不到原声的情况都有一行说明

def _codes(source, names):
    """The codes given to these calls ({name: which argument}). A call that names no code fails the test."""
    import ast
    found = set()
    for node in ast.walk(ast.parse(source)):
        name = isinstance(node, ast.Call) and (getattr(node.func, "id", "") or getattr(node.func, "attr", ""))
        if name not in names:
            continue
        assert len(node.args) > names[name], f"line {node.lineno}: a refusal without a code: {ast.unparse(node)}"
        given = [node.args[names[name]]]
        while given:
            value = given.pop()
            if isinstance(value, ast.IfExp):
                given += [value.body, value.orelse]
            elif isinstance(value, ast.BoolOp):
                given += value.values
            elif isinstance(value, ast.Constant):
                found.add(value.value)
    return found - {""}


def test_every_refusal_has_a_row_in_the_table_and_the_document_shows_it():
    from twobyteasr.playback import cue_audio_preview, cue_player
    rows = listen_clip.REFUSALS
    read = lambda path: Path(path).read_text("utf-8")
    used = _codes(read(listen_clip.__file__), {"ClipUnavailable": 0, "_status": 0}) - {"same"}
    used |= set(listen_clip._MESSAGES) | set(listen_clip.CONTENT_NOTES)
    assert used == {code for code in used if code in rows}, sorted(used - set(rows))
    # The decoder and the sound device below it: every sentence that can come up while a clip plays.
    # (The one exception, a caption that changed while its own preview decoded, is the proofreading
    # page's: the listen check gives the player a finished plan.)
    source = read(cue_audio_preview.__file__)
    below = _codes(source[source.index("def preview_command("):], {"PreviewUnavailable": 1})
    player = read(cue_player.__file__).replace('self._fail("字幕时间或素材已改变，请重新点击试听")', "pass")
    below |= _codes(player, {"PreviewUnavailable": 1, "_fail": 1})
    assert {"no_device", "output_silent", "decode_failed", "clock_failed"} <= below
    assert below <= set(rows), sorted(below - set(rows))
    assert set(rows) == used | below | {"vocals"}, "a row for a code nothing uses"
    for code, row in rows.items():
        assert row.case and row.reason and row.says and row.needs, code
        if code in listen_clip._MESSAGES:
            assert row.says == listen_clip._MESSAGES[code]
    document = (Path(__file__).resolve().parents[1] / "docs/architecture/listen-check.md").read_text("utf-8")
    assert listen_clip.refusal_table() in document, "put listen_clip.refusal_table() between the two marks in the document"


def _no_place(project, item, code):
    with pytest.raises(ClipUnavailable) as caught:
        source_window(project, item)
    assert caught.value.code == code


def test_a_blade_cut_that_moved_nothing_is_not_a_cut_for_the_ear(tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import delete_timeline_range, sequence_of, split_at_playhead
    from twobyteasr.timeline.studio_edit_commands import _replace_primary_sequence
    project = _project(tmp_path)
    _replace_primary_sequence(project, split_at_playhead(sequence_of(project), 1500), "切一刀").redo()
    assert len(sequence_of(project).segments) == 3
    over = _item(1.4, 1.6, clock="timeline")
    window = source_window(project, over)
    assert _name(window) == "first.wav" and window["suspect"] == (11.4, 11.6) and _span(window) == (10.6, 12.2)
    captured = _project(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path)
    captured.generation_metadata["timeline_recognition"] = {"sequence": sequence_of(project).to_dict()}
    assert _span(source_window(captured, _item(1.4, 1.6))) == (10.6, 12.2)
    # Something was taken out there: the two sides are not one sound.
    _replace_primary_sequence(project, delete_timeline_range(sequence_of(project), 1500, 1700), "剪掉").redo()
    _no_place(project, over, "unmapped")
    # Two different files next to each other never are.
    _no_place(project, _item(2.7, 2.9, clock="timeline"), "unmapped")


def test_a_track_of_another_file_is_heard_where_it_lay_when_it_was_recognised(tmp_path):
    """The mic file starts 0.5 s into the timeline, from its own 1.0 s on; words carry timeline times."""
    from twobyteasr.playback.listen_clip import sound_verified
    project = _project(tmp_path)
    mic = _tone(tmp_path / "mic.wav", [(8, 1500)])
    project.media_pool.append(MediaAsset("mic", mic, "mic.wav", duration_ms=8000, video_metadata={"has_video": False},
                                         audio_metadata={"has_audio": True, "channels": 1, "sample_rate": 16000}))
    track = AudioTrack("A2", "麦克风", [AudioClip("mic-clip", "mic", 1000, 6000, 500, 5500)])
    project.audio_tracks.append(track)
    project.generation_metadata["input_source_identities"][mic] = _identity(mic)
    project.studio_state["speaker_audio_sources"] = {
        "A2-S00": dict(lane_id="A2", source_path=mic, ordinal=0, stream_index=0, asset_id="mic", source_key="mic:a0")}
    project.generation_metadata["timeline_recognition"] = {"sequence": project.to_dict()["edit_sequence"]}
    item = dict(_item(2.0, 2.2, lane="A2"), media={"identity": project.generation_metadata["media_identity"], "lane": "A2"})
    _no_place(project, item, "other_track")                       # where it lay then is not known
    result = tmp_path / "track.2byteproj"
    result.write_text(json.dumps(project.to_dict(), ensure_ascii=False), encoding="utf-8")
    project.generation_metadata["audio_stream_recognition"] = {"lanes": [
        dict(lane_id="A2", source_key="mic:a0", lane_project=str(result))]}
    window = source_window(project, item)
    assert _name(window) == "mic.wav" and window["suspect"] == (2.5, 2.7) and _span(window) == (1.7, 3.3)
    assert sound_verified(project, item) is True
    # The track was moved afterwards: the words still name the timeline of then. Moved so that file time and
    # timeline time agree, it used to play the file's second 2.0 instead of 2.5.
    clip = track.clips[0]
    clip.timeline_in_ms, clip.timeline_out_ms = 1000, 6000
    assert source_window(project, item)["suspect"] == (2.5, 2.7)
    _no_place(project, dict(item, source_range=[5.4, 5.6]), "unmapped")      # past the end of the clip
    result.unlink()
    assert source_window(project, item)["suspect"] == (2.0, 2.2)             # not known any more: the rule of before
