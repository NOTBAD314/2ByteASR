"""Story Cut Plan indexing, using Studio's real document and measurement types."""
from copy import deepcopy
import json
from time import perf_counter

import pytest
from PIL import Image

from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.recognition.live_acoustics import EnergyPoint
from twobyteasr.recognition.visual_glossary_bridge import VisualGlossary, VisualTerm
from twobyteasr.studio.harness_dossier import L0_BYTES, L1_BYTES, build_dossier, export_evidence, project_revision
from twobyteasr.subtitle_rules.multimodal_context import KeyFrame, VisualContext
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, TimelineMarker, sequence_of


def recording(tmp_path, *, length=12000, cues=None):
    # A non-empty file for identity checks, never decoded as audio or video.
    source = tmp_path / "录播.mp4"
    source.write_bytes(b"identity fixture")
    if cues is None:
        cues = [StudioCue("one", 300, 2400, "如果打开这扇门……", "A", original_text="原始字幕一"),
                StudioCue("two", 1900, 3650, "等等！", "B"),
                StudioCue("three", 3500, 4600, "没想到后面有人，吓死我了！", "A"),
                StudioCue("four", 6200, 7900, "哈哈！", "B"),
                StudioCue("five", 8400, 10600, "刚才有人说不怕。", "A")]
    p = SubtitleProject(StudioMedia(str(source), duration_ms=length), cues=cues,
                        speakers=[StudioSpeaker("A", "小白"), StudioSpeaker("B", "兔兔")])
    p.validate()
    return p


def evidence(tmp_path):
    frame = tmp_path / "door.png"
    Image.new("RGB", (32, 16), "purple").save(frame)
    return dict(peaks=[EnergyPoint(3500, -8., 3., .94, ("scream", "surge")),
                       EnergyPoint(4000, -20., 4., .55), EnergyPoint(4500, -54., 0., .18),
                       EnergyPoint(5000, -12., 0., .38), EnergyPoint(5500, -50., 0., .02),
                       EnergyPoint(6000, -16., 6., .75, ("laugh",))],
                scenes=VisualContext(12000, (2000, 4900, 9100),
                                     (KeyFrame(3510, 3510, .4, .7, .1, False, "门开了", "V1/c"),)),
                frames={3510: frame},
                ocr=VisualGlossary((VisualTerm("灵堂", 1950, 4230, .95, "place"),)))


def test_read_only_compilation_search_and_complete_words(tmp_path):
    p = recording(tmp_path)
    p.generation_metadata["translations"] = {"one": "If we open this door…", "two": ""}
    p.studio_state["locked_cue_ids"] = ["four"]
    p.audio_tracks[0].locked = True
    seq = sequence_of(p)
    seq.markers.append(TimelineMarker("intro", 100, "片头"))
    seq.clip_candidates.append(HighlightCandidate("chosen", "门外有人", 0, 4800, .96, status="accepted",
                                                   source_path=p.media.path, key_moment_ms=3900, origin="manual"))
    before = deepcopy((p, seq))
    book = build_dossier(p, **evidence(tmp_path))
    assert p == before[0] and seq == before[1]
    assert book.overview["chapters"] == [dict(start_ms=100, end_ms=12000, title="片头")]
    assert {row["kind"] for row in book.locks} == {"caption", "audio"}
    assert book.valleys == (5500,)
    assert {1900, 2000, 2400, 3500, 3650, 4500, 9100}.isdisjoint(book.cut_points)
    assert {0, 300, 4600, 4900, 5500, 6200, 7900, 8400, 10600, 12000} <= set(book.cut_points)
    row = book.inspect("L1", query="OPEN", speaker_id="B", tag="互动")["events"][0]
    assert book.inspect("L1", query="灵堂")["events"] == [row]
    assert book.inspect("L1", query="门开了")["events"] == [row]
    assert row["highlight_id"] == "chosen" and row["quote"] == p.cues[2].text
    assert row["turns"] == 2 and row["start_ms"] == 300 and row["end_ms"] == 4600
    assert {"惊吓", "伏笔", "scream", "高光", "OCR"} <= set(row["tags"])
    assert row["emotion"] == .94
    event = row["event_id"]
    window = book.inspect("L2", event_id=event)
    assert window["cues"][0]["original_text"] == "原始字幕一"
    assert window["cues"][0]["translation"] == "If we open this door…"
    assert window["cues"][1]["translation"] == "" and window["cues"][2]["translation"] is None
    assert window["peaks"][0] == dict(at_ms=3500, score=.94, events=["scream", "surge"], dbfs=-8., units_s=3.)
    assert window["frames"] == [dict(at_ms=3510, path=str(tmp_path / "door.png"), summary="门开了")]
    assert window["scene_cuts"] == [2000, 4900]
    assert book.inspect("L2", start_ms=2400, end_ms=3500)["cues"] == [window["cues"][1]]
    assert book.inspect("L2", start_ms=2400, end_ms=3500)["peaks"] == []
    row["tags"].clear()
    window["cues"][0]["text"] = "changed"
    assert book.by_id[event]["tags"] and book.inspect("L2", event_id=event)["cues"][0]["text"] == p.cues[0].text


def test_sidecar_reopens_with_the_saved_project_and_cannot_supply_source_or_script(tmp_path):
    p = recording(tmp_path)
    data = evidence(tmp_path)
    target = save_project(p, tmp_path / "episode.2byteproj")
    payload = export_evidence(p, **data, evidence_dir=tmp_path)
    assert not any(value in json.dumps(payload, ensure_ascii=False)
                   for value in (str(tmp_path), p.media.path, p.cues[0].text))
    q = load_project(target)
    owner = vars(q).get("_formal_owner")
    exposed = set(owner.exposed) if owner else None
    book = build_dossier(q, evidence=json.loads(json.dumps(payload)), evidence_dir=tmp_path)
    assert project_revision(q) == payload["source_revision"] == book.source_revision
    if owner:
        assert set(owner.exposed) == exposed
    assert book.revision == build_dossier(p, **data).revision
    assert book.events == build_dossier(p, **data).events
    assert build_dossier(p).revision != book.revision
    for section in ("events", "asset_id", "cut_points", "locks", "peaks"):
        bad = deepcopy(payload)
        bad["measurements"][section] = [12]
        with pytest.raises(ValueError):
            build_dossier(p, evidence=bad, evidence_dir=tmp_path)
    p.cues[0].text = "作者已修改"
    assert project_revision(p) != book.source_revision
    with pytest.raises(ValueError):
        build_dossier(p, evidence=payload, evidence_dir=tmp_path)
    (tmp_path / "录播.mp4").write_bytes(b"replaced source")
    assert project_revision(q) != book.source_revision
    with pytest.raises(ValueError):
        build_dossier(q, evidence=payload, evidence_dir=tmp_path)


def test_thumbnail_traversal_and_malformed_measurements_fail_closed(tmp_path):
    from twobyteasr.studio.harness_dossier import _digest
    p = recording(tmp_path)
    payload = export_evidence(p, **evidence(tmp_path), evidence_dir=tmp_path)
    for path in ("../door.png", "C:\\outside.jpg", "\\\\host\\share\\x.jpg", "door.png:other"):
        payload["measurements"]["frames"][-1][1] = path
        payload["digest"] = _digest([payload["source_revision"], payload["measurements"]])
        with pytest.raises(ValueError, match="thumbnail"):
            build_dossier(p, evidence=payload, evidence_dir=tmp_path)
    for args in (dict(peaks=[(1000, float("nan"))]), dict(peaks=[(True, 0.)]), dict(scenes=[12000]),
                 dict(peaks=[(200, .4), (100, .6)]), dict(ocr=[(-1, "not valid")])):
        with pytest.raises(ValueError):
            build_dossier(p, **args)


def test_clip_projection_speed_and_gaps(tmp_path):
    p = recording(tmp_path)
    for lane in (p.video_tracks[0], p.audio_tracks[0]):
        lane.clips[0].source_in_ms = 5000
        lane.clips[0].timeline_in_ms = 2000
        lane.clips[0].timeline_out_ms = 5500
        lane.clips[0].playback_rate = 2
    p.generation_metadata["translations"] = {"four": "Ha!"}
    book = build_dossier(p)
    assert len(book.spans) == 1 and book.spans[0]["start_ms"] == 2000
    assert [r["text"] for r in book.inspect("L2", start_ms=0, end_ms=5500)["cues"]] == ["哈哈！", "刚才有人说不怕。"]
    assert book.inspect("L2", start_ms=2600, end_ms=2601)["cues"][0]["translation"] == "Ha!"
    assert book.events[0]["start_ms"] == 2600 and book.events[0]["source_in_ms"] == 6200
    assert book.events[0]["source_out_ms"] == 7900
    assert min(book.cut_points) >= 2000


def test_no_spurious_shots_or_offline_sources(tmp_path):
    p = recording(tmp_path, cues=[])
    book = build_dossier(p, scenes=[5500], peaks=[])
    assert book.overview["modalities"]["peaks"] == 0
    assert [(e["start_ms"], e["end_ms"]) for e in book.events] == [(0, 5500), (5500, 12000)]
    assert all(not e["quote"] for e in book.events)
    p.media_pool[0].offline = True
    assert not build_dossier(p).events
    p.media_pool[0].offline = False
    p.video_tracks[0].clips[0].source_out_ms += 1
    assert not build_dossier(p).spans


def test_large_inventories_paginate_and_bad_windows_are_rejected(tmp_path):
    p = recording(tmp_path)
    p.studio_state["chapter_bar"] = {"chapters": [dict(start_ms=i*100, end_ms=(i+1)*100, title="章节"*100)
                                                  for i in range(120)]}
    locked = [dict(event_id=f"e{i}", start_ms=i*100, end_ms=(i+1)*100) for i in range(90)]
    book = build_dossier(p, locks=locked)
    summary = book.inspect()
    assert len(json.dumps(summary).encode()) <= L0_BYTES
    assert summary["totals"]["chapters"] == 120 and summary["totals"]["locks"] == 90
    page = book.inspect(section="locks", offset=80, limit=40)
    assert page["total"] == 90 and page["locks"][-1]["event_id"] == "e89"
    assert book.inspect(section="chapters", offset=117, limit=1)["chapters"][0]["start_ms"] == 11700
    offset, chapters = 0, []
    while offset is not None:
        page = book.inspect(section="chapters", offset=offset)
        assert len(json.dumps(page).encode()) <= L0_BYTES
        offset = page["next_offset"]
        chapters.extend(page["chapters"])
    assert chapters == p.studio_state["chapter_bar"]["chapters"]
    assert book.inspect("L2", start_ms=0, end_ms=12000, limit=1, offset=4)["cues"][0]["id"] == "five"
    for query in (dict(level="L2", start_ms=0, end_ms=12001), dict(level="L2", event_id="missing"),
                  dict(level="L2", start_ms=True, end_ms=500), dict(level="L2"), dict(level="L3"),
                  dict(level="L1", section="locks"), dict(offset=-1), dict(limit=0)):
        with pytest.raises(ValueError):
            book.inspect(**query)


def test_eight_hours_full_curve_index_and_exact_lookup(tmp_path):
    rows = [StudioCue(f"line{i}", i*2880 + 50, i*2880 + 2050,
                      (f"没想到是第{i}次见到这把钥匙！" if i % 43 == 20 else f"这是第{i}句"),
                      "A" if i % 2 else "B") for i in range(10000)]
    p = recording(tmp_path, length=28800000, cues=rows)
    p.generation_metadata["translations"] = {c.id: f"line {i}" for i, c in enumerate(rows)}
    peaks = [EnergyPoint(i*500, -10. if i % 100 == 40 else -50., 1.,
                         .94 if i % 100 == 40 else .02, ("surge",) if i % 100 == 40 else ())
             for i in range(57600)]
    scenes = tuple(range(15000, 28800000, 15000))
    started = perf_counter()
    book = build_dossier(p, peaks=peaks, scenes=scenes)
    built = perf_counter() - started
    size = len(json.dumps(book.inspect(), ensure_ascii=False, separators=(",", ":")).encode())
    wire = book.inspect("L1", format="jsonl")["jsonl"]
    assert 80 <= len(book.events) <= 250 and len(book.events) == len(book.by_id)
    assert [json.loads(line) for line in wire.splitlines()] == book.events
    assert size <= L0_BYTES and len(wire.encode()) <= L1_BYTES
    assert book.inspect("L1", offset=30, limit=5)["events"] == book.events[30:35]
    points = set(book.cut_points)
    assert all(e["start_ms"] in points and e["end_ms"] in points for e in book.events)
    assert all(e["source_in_ms"] == e["start_ms"] < e["end_ms"] == e["source_out_ms"] for e in book.events)
    assert all(a["end_ms"] <= b["start_ms"] for a, b in zip(book.events, book.events[1:]))
    started = perf_counter()
    for e in book.events:
        window = book.inspect("L2", event_id=e["event_id"])
        assert all(c["text"] == rows[int(c["id"][4:])].text for c in window["cues"])
    looked_up = perf_counter() - started
    last = book.inspect("L2", start_ms=28799000, end_ms=28800000)
    assert last["cues"][-1]["translation"] == "line 9999"
    print(f"8h: index={built:.3f}s events={len(book.events)} bytes={size}+{len(wire.encode())}"
          f" all-L2={looked_up:.3f}s")
    assert built < 5 and looked_up < 2
    assert book.revision == build_dossier(p, peaks=peaks, scenes=scenes).revision


def test_explicit_local_scan_real_pts_mix_thumbnail_and_cancellation(tmp_path, monkeypatch):
    from tests.test_w11_live_ingest import movie
    from twobyteasr.recognition.service import CancellationToken, CancelledError
    from twobyteasr.studio.harness_dossier import collect_w11_evidence

    p = SubtitleProject(StudioMedia(str(movie(tmp_path)), duration_ms=8000, width=160, height=90),
                        cues=[StudioCue("line1", 250, 3300, "找到入口了吗？"),
                              StudioCue("line2", 4300, 7500, "没想到出口在这里！")])
    p.validate()
    before = deepcopy(p)
    monkeypatch.delenv("TWOBYTEASR_ASR_NEXTGEN", raising=False)
    with pytest.raises(PermissionError):
        collect_w11_evidence(p, evidence_dir=tmp_path)
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    token = CancellationToken()
    token.cancel()
    with pytest.raises(CancelledError):
        collect_w11_evidence(p, evidence_dir=tmp_path, token=token)
    with pytest.raises(TimeoutError):
        collect_w11_evidence(p, evidence_dir=tmp_path, timeout_s=.0000001)
    assert not list(tmp_path.glob("director-*"))
    stages = set()
    payload = collect_w11_evidence(p, evidence_dir=tmp_path, timeout_s=45,
                                   progress=lambda stage, *_: stages.add(stage))
    assert stages == {"picture", "sound", "thumbnails"}
    assert p == before
    book = build_dossier(p, evidence=payload, evidence_dir=tmp_path)
    body = book.inspect("L2", start_ms=0, end_ms=8000)
    assert len(body["peaks"]) >= 15
    assert any("scream" in row["events"] for row in body["peaks"])
    thumbnails = [r for r in body["frames"] if r["path"]]
    assert thumbnails
    assert body["thumbnails"] == [r["path"] for r in thumbnails]
    for picture in thumbnails:
        with Image.open(picture["path"]) as image:
            assert image.format == "JPEG" and image.size == (160, 90)
    assert not list(tmp_path.glob("director-stage-*"))
    from pathlib import Path
    path = Path(thumbnails[0]["path"])
    path.write_bytes(path.read_bytes() + b"modified")
    with pytest.raises(ValueError, match="thumbnail"):
        build_dossier(p, evidence=payload, evidence_dir=tmp_path)


def test_dense_multilingual_l1_keeps_a_balanced_story_and_lossless_l2(tmp_path):
    p = recording(tmp_path, length=28800000, cues=[])
    cast = [f"角色{i}" + "部落的挑战者" * 12 for i in range(6)]
    p.speakers = [StudioSpeaker(s, f"角色{i}") for i, s in enumerate(cast)]
    p.cues = [StudioCue(f"s{i}", i * 2880, i * 2880 + 2100,
                        ("没想到有人吓我！" if i < 8000 else "灯光渐渐熄灭，") + "荒村的那条长廊" * 16 + f"第{i}句",
                        cast[i % 6]) for i in range(10000)]
    p.validate()
    words = [(c.start_ms, f"字幕牌{i}|" + "机密档案" * 16) for i, c in enumerate(p.cues)]
    book = build_dossier(p, ocr=words)
    wire = book.inspect("L1", format="jsonl")["jsonl"]
    assert len(wire.encode()) <= L1_BYTES and 80 <= len(book.events) < 200
    assert book.events[0]["start_ms"] < 144000
    assert book.events[-1]["end_ms"] > 28800000 - 144000
    bands = [sum(i * 1800000 <= e["start_ms"] < (i + 1) * 1800000 for e in book.events) for i in range(16)]
    assert min(bands) > 0 and max(bands) - min(bands) <= 1
    print(f"dense: events={len(book.events)} bytes={len(wire.encode())} distribution={bands}")
    for event in (book.events[0], book.events[len(book.events) // 2], book.events[-1]):
        assert event["excerpt"] and len(event["quote"]) == 24
        assert event["speaker_count"] == 6 and all(s in cast for s in event["speakers"])
        window = book.inspect("L2", event_id=event["event_id"])
        assert {r["speaker_id"] for r in window["cues"]} == set(cast)
        for row in window["cues"]:
            assert row["text"] == p.cues[int(row["id"][1:])].text
        for word in window["ocr"]:
            assert word["text"] == words[word["start_ms"] // 2880][1]


def test_overlay_never_becomes_the_primary_events_thumbnail(tmp_path, monkeypatch):
    from tests.test_w11_live_ingest import movie
    from twobyteasr.projects.studio_project import VideoClip, VideoTrack
    from twobyteasr.recognition.visual_context import picture_spans
    from twobyteasr.studio.harness_dossier import collect_w11_evidence

    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    p = SubtitleProject(StudioMedia(str(movie(tmp_path)), duration_ms=8000, width=160, height=90),
                        cues=[StudioCue("line1", 250, 3300, "上层覆盖主轨。"),
                              StudioCue("line2", 4300, 7500, "这里只显示主轨。")])
    p.validate()
    overlay = VideoClip("cover", p.media_pool[0].asset_id, 4000, 8000, 0, 4000, audio_enabled=False)
    p.video_tracks.append(VideoTrack("V2", "上层", [overlay], z_index=1))
    p.validate()
    assert picture_spans(p)[0].clip_id == "V2/cover"
    raw = collect_w11_evidence(p, evidence_dir=tmp_path, timeout_s=45)
    book = build_dossier(p, evidence=raw, evidence_dir=tmp_path)
    assert not book.inspect("L2", start_ms=0, end_ms=4000)["frames"]
    assert not book.inspect("L2", event_id=book.events[0]["event_id"])["thumbnails"]
    assert book.inspect("L2", start_ms=4000, end_ms=8000)["thumbnails"]
