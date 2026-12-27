"""長工程（64 條字幕以上）用另一套字幕結構編輯；同一段內容的剪輯結果必須和短工程一樣。

兩個工程前 40 條字幕完全相同，長的那個在很後面多 40 條。做同樣的剪輯，前段的文字、時間、
逐字時間與待檢查標記都要一致，復原後都要回到原樣。
"""
import random

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project, sync_linked_av_contract)
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, move_selection_command

SHORT, LONG, FAR = 40, 80, 200_000


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def project(folder, seed, count):
    rng = random.Random(seed)
    media = folder / "main.mp4"
    media.write_bytes(b"x")
    p = SubtitleProject(media=StudioMedia(str(media), duration_ms=400_000, width=1920, height=1080),
                        speakers=[StudioSpeaker("S01", "甲"), StudioSpeaker("S02", "乙")])
    at, evidence, cues = 0, {}, []
    for n in range(count):
        if n == SHORT:
            at = FAR
        at += rng.choice([0, 0, 60, 400])
        words = ["甲乙丙丁"[rng.randrange(4)] + str(n % 10) for _ in range(rng.randint(1, 4))]
        start, tokens = at, []
        for word in words:
            length = rng.randint(120, 400)
            tokens.append({"text": word, "start_ms": at, "end_ms": at + length})
            at += length
        # 三條裡有一條沒有逐字時間，走「只能保留時間、請人檢查」的路。
        refs = [] if n % 3 == 2 else [f"segment:{n}"]
        cues.append(StudioCue(f"cue-{n}", start, at, "".join(words), speaker_id="S02" if n % 5 == 4 else "S01",
                              evidence_refs=refs))
        if refs:
            evidence[refs[0]] = {"text": "".join(words), "start_ms": start, "end_ms": at,
                                 "final_timing_owner": "FireRed",
                                 "caption_arbitration": {"acoustic_words": tokens}, "words": []}
    p.cues, p.asr_evidence = cues, evidence
    p.validate()
    p.video_tracks[0].locked = False
    sequence_of(p).video_track_locked = False
    assert ensure_independent_captions(p)
    main = p.media_pool[0].asset_id
    lane = create_video_track(p)
    clip = add_video_clip(p, lane.id, main, timeline_in_ms=0)
    clip.source_in_ms, clip.source_out_ms, clip.timeline_out_ms = 0, 400_000, 400_000
    p.video_tracks[0].clips.clear()
    sync_linked_av_contract(p)
    p.validate()
    return p


def captions(p, before):
    """前段字幕；被切開的後半段編號是隨機的，只比內容。"""
    rows = []
    for cue in p.cues:
        if cue.start_ms >= before:
            continue
        words, reason = cue_words(p, cue)
        review = p.studio_state.get("caption_timeline", {}).get("instances", {}).get(cue.id, {}).get("needs_review")
        rows.append((cue.id.split("-part-")[0], cue.start_ms, cue.end_ms, cue.text, cue.speaker_id,
                     [(word.text, word.start_ms, word.end_ms) for word in words], reason, review,
                     p.studio_state.get("cue_statuses", {}).get(cue.id)))
    return rows


def compare(short, long, half=FAR // 2):
    assert captions(long, half) == captions(short, half)


def moments(rng, p):
    """切點：字幕中間、恰好在邊界、或隨意一點。"""
    front = [cue for cue in p.cues if cue.start_ms < FAR // 2]
    cue = rng.choice(front)
    return rng.choice([cue.start_ms, cue.end_ms, (cue.start_ms + cue.end_ms) // 2, rng.randint(1, front[-1].end_ms)])


def both(folder, seed):
    pair = project(folder, seed, SHORT), project(folder, seed, LONG)
    compare(*pair)
    assert sum(bool(row[5]) for row in captions(pair[0], FAR // 2)) > SHORT // 2  # 多數字幕有逐字時間可以驗
    return pair


@pytest.mark.parametrize("seed", range(16))
def test_removing_ranges(tmp_path, seed):
    rng = random.Random(seed)
    pair = both(tmp_path, seed)
    original = captions(pair[0], FAR // 2)
    locked = ("S02",) if seed % 4 == 3 else ()
    commands = ([], [])
    for _ in range(2):
        a, b = sorted((moments(rng, pair[0]), moments(rng, pair[0])))
        b = max(b, a + 50)
        for p, done in zip(pair, commands):
            command = ripple_ranges_command(p, [(a, b)], locked_speakers=locked)
            command.redo()
            done.append(command)
        compare(*pair)
        tail = [cue for cue in pair[1].cues if cue.speaker_id == "S01"][-1]
        assert tail.id == "cue-78"
    for p, done in zip(pair, commands):
        after = captions(p, FAR // 2)
        for command in reversed(done):
            command.undo()
        assert captions(p, FAR // 2) == original
        for command in done:
            command.redo()
        assert captions(p, FAR // 2) == after


@pytest.mark.parametrize("seed", range(8))
def test_moving_and_deleting_captions(tmp_path, seed):
    rng = random.Random(100 + seed)
    pair = both(tmp_path, seed)
    original = captions(pair[0], FAR // 2)
    chosen = {f"cue-{n}" for n in rng.sample(range(SHORT), 5)}
    delta = rng.choice([-700, 35, 1200])
    for build in (lambda p: move_selection_command(p, ClipSelection(cue_ids=set(chosen)), delta),
                  lambda p: delete_selection_command(p, ClipSelection(cue_ids=set(chosen)))):
        commands = [build(p) for p in pair]
        for command in commands:
            command.redo()
        compare(*pair)
        assert captions(pair[0], FAR // 2) != original
        for command, p in zip(commands, pair):
            command.undo()
            assert captions(p, FAR // 2) == original


@pytest.mark.parametrize("seed", range(8))
def test_cutting_then_saving(tmp_path, seed):
    rng = random.Random(200 + seed)
    pair = both(tmp_path, seed)
    playhead = moments(rng, pair[0]) + 1
    for p in pair:
        playhead_edit_command(p, "split", playhead).redo()
    compare(*pair)
    for name, p in zip(("short", "long"), pair):
        expected = captions(p, FAR // 2)
        save_project(p, tmp_path / f"{name}.2byteproj")
        assert captions(load_project(tmp_path / f"{name}.2byteproj"), FAR // 2) == expected
