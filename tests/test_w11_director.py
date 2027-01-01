"""Actual Studio commands and provider adapter. The transport is a local screenplay replay."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
import time

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_w11_live_ingest import movie
from twobyteasr.projects.studio_project import (PROJECT_SUFFIX, StudioCue, StudioMedia, StudioSpeaker,
                                                 SubtitleProject, load_project, save_project)
from twobyteasr.providers.ai_providers import OpenAICompatibleProvider
from twobyteasr.recognition.live_acoustics import EnergyPoint
from twobyteasr.recognition.service import CancellationToken, CancelledError
from twobyteasr.studio.director_agent import (MAX_WIRE_BYTES, InvalidPlan, compile_dossier,
                                                generate_plan, parse_plan)
from twobyteasr.studio.director_commands import Refused, apply_selected
from twobyteasr.studio.director_frames import closed_eyes
from twobyteasr.studio.director_scan import project_key, scan_project
from twobyteasr.subtitle_rules.multimodal_context import KeyFrame, VisualContext
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of
from twobyteasr.timeline.video_keyframes import MOTION, sampled_transform


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def stack(app):
    undo = QUndoStack()
    yield undo
    undo.clear()


def episode(source):
    project = SubtitleProject(
        StudioMedia(str(source), duration_ms=8000, width=160, height=90),
        cues=[StudioCue("a", 100, 2200, "拿到月影剑了吗？", "S99"),
              StudioCue("b", 1700, 3850, "拿到了，等一下！", "S88"),
              StudioCue("c", 4120, 7450, "这里还有一把。", "S99")],
        speakers=[StudioSpeaker("S99", "真人姓名甲"), StudioSpeaker("S88", "真人姓名乙")],
    )
    project.validate()
    sequence_of(project).markers.append(TimelineMarker("kept", 2500, "我的原标记"))
    return project


def scene_book(project):
    frames = [KeyFrame(at, at, .56, .75, .09, False, "角色打开宝箱", "V1/clip")
              for at in (500, 800, 1500, 2200, 2500, 3950, 5500)]
    frames[0] = replace(frames[0], luma=.01)
    frames[1] = replace(frames[1], sharpness=.01)
    frames[2] = replace(frames[2], transition=True)
    context = VisualContext(duration_ms=8000, cuts_ms=(4000,), keyframes=tuple(frames))
    energy = [EnergyPoint(1500, -17, 5., .62, ("rapid",)), EnergyPoint(2500, -6, 8., .99, ("laugh", "surge")),
              EnergyPoint(5000, -20, 4., .58, ("scream",))]
    return compile_dossier(project.cues, energy, context, project_id=project.project_id, duration_ms=8000,
                           revision=project_key(project), closed_eyes={2200: True, 2500: False, 5500: False},
                           terms_by_cue={"a": ["月影剑"]})


def screenplay(book):
    one = book.scenes[0]

    def item(kind, title, reason, **kwargs):
        return dict(dict(kind=kind, scene=one.id, title=title, reason=reason, score=91, frame_ms=0,
                         zoom=1., hold_ms=0, mood=""), **kwargs)
    return {"items": [
        item("clip", "抢到最后一把剑", "保留开箱和搭档的回答"),
        item("camera", "缓推到宝箱", "笑声最响时停留", zoom=1.16, hold_ms=420),
        item("cover", "全队只有我开到了？", "避开转场，保留惊喜", frame_ms=one.covers_ms[0]),
        item("music", "对白后接重拍", "在两人抢话处落拍", mood="俏皮"),
    ]}


def replay(book, sent=None):
    def send(messages, **kwargs):
        if sent is not None:
            sent.append(deepcopy(messages))
        return json.dumps(screenplay(book), ensure_ascii=False)

    return OpenAICompatibleProvider({"provider": "custom", "model": "replay", "api_key": "offline-fixture",
                                     "url": "https://offline.invalid/v1/chat/completions",
                                     "base_url": "https://offline.invalid/v1"}, sender=send)


def test_dossier_and_real_provider_to_one_undo_redo_and_reopen(tmp_path, stack):
    project = episode(movie(tmp_path))
    before = project_key(project)
    book, sent = scene_book(project), []
    assert len(book.scenes) == 2
    first, second = book.scenes
    assert first.start_ms == 100 and first.end_ms == second.start_ms == 4000
    assert first.covers_ms == (2500,) and first.frames[0].at_ms == 2500
    assert first.terms == ("月影剑",) and first.overlap_ms == 500 and first.turns == 1
    assert not book.unchecked_eyes
    provider = replay(book, sent)
    with pytest.raises(PermissionError):
        generate_plan(book, provider=provider)
    assert not sent and project_key(project) == before
    plan = generate_plan(book, provider=provider, allow_remote=True)
    assert len(sent) == 1 and len(plan.items) == 4
    wire = sent[0][-1]["content"]
    assert all(s in wire for s in ("月影剑", "laugh", "角色打开宝箱", "turns_per_s", "4000"))
    assert all(s not in wire for s in ("S99", "S88", "真人姓名", "offline-fixture", "clip", str(tmp_path)))
    result = apply_selected(project, stack, plan, [item.id for item in plan.items])
    assert result.index == 1 and result.count == 4 and result.motion_clips == 1
    seq = sequence_of(project)
    assert seq.clip_candidates[0].clip_range == (100, 4000)
    assert seq.clip_candidates[0].score == .91
    assert any(m.time_ms == 2500 and m.label == "我的原标记" for m in seq.markers)
    assert any(m.time_ms == 2500 and "全队" in m.label for m in seq.markers)
    assert any(m.time_ms == 2500 and "俏皮" in m.label for m in seq.markers)
    clip = project.video_tracks[0].clips[0]
    assert sampled_transform({}, clip.effects, 2550)["scale_x"] == 1.16
    assert sampled_transform({}, clip.effects, 3750)["scale_y"] == 1
    after = project_key(project)
    assert after != before
    stack.undo()
    assert project_key(project) == before and len(sequence_of(project).markers) == 1
    stack.redo()
    assert project_key(project) == after
    new = load_project(save_project(project, tmp_path / ("result" + PROJECT_SUFFIX)))
    assert sequence_of(new).clip_candidates[0].clip_range == (100, 4000)
    assert new.video_tracks[0].clips[0].effects[MOTION] == clip.effects[MOTION]
    assert [c.text for c in new.cues] == [c.text for c in project.cues]


def test_real_muxed_scan_audio_picture_and_explicit_subset(tmp_path, stack):
    source = movie(tmp_path)
    project = episode(source)
    before = project_key(project)
    started = time.monotonic()
    scan = scan_project(project, ocr=False, eye_reader=lambda image, token: False)
    assert scan.context.frame_count == 200
    assert scan.sound and len(scan.previews) >= 1
    assert all(raw.startswith(b"\xff\xd8") for raw in scan.previews.values())
    assert project_key(project) == before
    assert any("scream" in p.events for s in scan.dossier.scenes for p in s.peaks)
    result = generate_plan(scan.dossier)
    assert {item.kind for item in result.items} == {"clip", "camera", "music", "cover"}
    choice = next(item for item in result.items if item.kind == "cover")
    receipt = apply_selected(project, stack, result, [choice.id])
    assert (receipt.markers, receipt.motion_clips, receipt.candidates) == (1, 0, 0)
    assert not sequence_of(project).clip_candidates
    assert MOTION not in project.video_tracks[0].clips[0].effects
    stack.undo()
    assert project_key(project) == before
    print("W11 scan+apply+undo", round(time.monotonic()-started, 3), "sec, wire bytes",
          len(scan.dossier.wire().encode("utf8")), "frames", scan.context.frame_count)


@pytest.mark.parametrize("kind", ["video", "audio", "existing_keys", "stale_text", "other_project", "late_lock",
                                  "replaced_media", "forged_beat", "unknown_id", "empty"])
def test_preflight_keeps_every_target_and_history_intact(tmp_path, stack, kind):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"old")
    project = episode(source)
    if kind == "video":
        project.video_tracks[0].locked = True
    elif kind == "audio":
        project.audio_tracks[0].locked = True
    elif kind == "existing_keys":
        project.video_tracks[0].clips[0].effects[MOTION] = {"scale_x": [[30, 1.3, "linear"]]}
    book = scene_book(project)
    plan = parse_plan(book, screenplay(book))
    ids = [s.id for s in plan.items]
    if kind == "stale_text":
        project.cues[1].text = "保留人工修订"
    elif kind == "other_project":
        project.project_id = "different"
    elif kind == "late_lock":
        project.audio_tracks[0].locked = True
    elif kind == "replaced_media":
        source.write_bytes(b"a different video")
    elif kind == "forged_beat":
        plan = replace(plan, items=(*plan.items[:-1], replace(plan.items[-1], beats_ms=(-1,))))
    elif kind == "unknown_id":
        ids.append("bogus")
    elif kind == "empty":
        ids.clear()
    before = project_key(project)
    with pytest.raises(Refused):
        apply_selected(project, stack, plan, ids)
    assert not stack.count() and project_key(project) == before


@pytest.mark.parametrize("field,value", [
    ("kind", "run_script"), ("zoom", 30.), ("hold_ms", -1), ("score", float("nan")), ("score", True),
    ("frame_ms", 2200), ("title", "https://unsafe.invalid/"), ("scene", 88), ("scene", True),
    ("reason", " "), ("mood", "surprise"), ("path", "arbitrary"), ("title", "x" * 80),
])
def test_invalid_ai_suggestion_rejects_whole_plan(field, value):
    book = scene_book(episode("offline.mkv"))
    payload = screenplay(book)
    payload["items"][2][field] = value
    with pytest.raises(InvalidPlan):
        parse_plan(book, payload)


def test_multi_hour_story_is_bounded_and_samples_across_the_timeline():
    cues = [StudioCue(str(i), i * 9000, i * 9000 + 2000,
                      r"C:\private\input.mp4 api_key=secret" + " 真的太惊险了！" * 35) for i in range(2000)]
    book = compile_dossier(cues, [], VisualContext(), duration_ms=18_000_000,
                           project_id="not-for-upload", revision="private")
    encoded = book.wire().encode("utf8")
    assert book.total_scenes == 2000 and len(book.scenes) >= 8 and book.scenes[-1].id > 1700
    assert len(encoded) <= MAX_WIRE_BYTES
    assert b"private" not in encoded and b"secret" not in encoded
    print("W11 budget", len(encoded), "bytes,", len(book.scenes), "of", book.total_scenes)


def test_blink_geometry_and_low_confidence_are_separate():
    points = [[0, 0, .9] for _ in range(133)]
    for dy, expected in ((.6, True), (3., False)):
        for offset in (59, 65):
            points[offset:offset+6] = [[x, y, .95] for x, y in
                                       [(0, 0), (5, dy), (13, dy), (18, 0), (13, -dy), (5, -dy)]]
        assert closed_eyes(points) is expected
    points[59][2] = .07
    assert closed_eyes(points) is None


def test_off_cancellation_and_user_consent(tmp_path, monkeypatch, stack):
    source = tmp_path / "movie.mp4"
    project = episode(source)
    book = scene_book(project)
    plan = parse_plan(book, screenplay(book))
    calls = []
    token = CancellationToken()
    token.cancel()
    with pytest.raises(CancelledError):
        scan_project(project, token=token)
    with pytest.raises(InterruptedError):
        generate_plan(book, provider=replay(book, calls), allow_remote=True, cancelled=lambda: True)
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "0")
    with pytest.raises(PermissionError):
        apply_selected(project, stack, plan, [i.id for i in plan.items])
    with pytest.raises(PermissionError):
        generate_plan(book, provider=replay(book, calls), allow_remote=True)
    assert calls == [] and not stack.count()

def test_long_unpunctuated_stream_prefers_cuts_and_never_splits_a_cue():
    cues = [StudioCue(str(i), 3000*i, 3000*i + 2950, "连续讲话没有标点") for i in range(1200)]
    context = VisualContext(duration_ms=3600000, cuts_ms=tuple(range(9000, 3600000, 9000)))
    book = compile_dossier(cues, [], context, project_id="t", revision="r", duration_ms=3600000)
    assert book.total_scenes == 400
    assert all(0 < s.end_ms - s.start_ms <= 9000 for s in book.scenes)
    assert all(s.start_ms % 9000 == 0 for s in book.scenes)
    assert any(s.start_ms >= 3000000 for s in book.scenes)
    no_cuts = compile_dossier(cues, [], VisualContext(), project_id="t", revision="r", duration_ms=3600000)
    assert all(s.end_ms - s.start_ms < 18000 for s in no_cuts.scenes)


@pytest.mark.parametrize("text", [r"C:\Users\Two Byte\Desktop\hidden.wav", "/mnt/private/hidden.mp4",
                                   "API Key：hidden", "BEARER hidden", r"\\machine\project\hidden"])
def test_private_data_is_scrubbed_before_scene_budgeting(text):
    book = compile_dossier([StudioCue("x", 0, 1000, text)], [], VisualContext(),
                           project_id="hidden", revision="hidden", duration_ms=1000)
    assert "hidden" not in book.wire()


def test_full_undo_stack_accepts_a_new_entry_without_increasing_index(tmp_path, stack):
    from PySide6.QtGui import QUndoCommand
    stack.setUndoLimit(1)
    stack.push(QUndoCommand("older edit"))
    project = episode(movie(tmp_path))
    book = scene_book(project)
    plan = parse_plan(book, screenplay(book))
    receipt = apply_selected(project, stack, plan, ["cover-1"])
    assert receipt.count == 1 and stack.index() == 1
    stack.undo()
    assert project_key(project) == book.revision
