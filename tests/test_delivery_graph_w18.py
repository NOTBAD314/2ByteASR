"""Offline W18 master/target dependency checks, plus real W6 range exports."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import time

import pytest

from tests.automation_fixtures import movie
from twobyteasr.automation import native_asr, postprocess
from twobyteasr.automation.queue_store import QueueStore
from twobyteasr.projects.delivery_graph import DeliveryGraph, DeliveryQueue, DeliveryTarget
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.system.platform_media import ffmpeg_tool


@pytest.fixture(scope="module", autouse=True)
def qt():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("Unexpected ASR or translation request")

    monkeypatch.setattr(native_asr, "recognize", forbidden)
    monkeypatch.setattr(postprocess, "postprocess", forbidden)
    monkeypatch.setattr(subtitle_translation, "translate", forbidden)
    yield calls
    assert calls == []


def master(source="local.mp4", count=3):
    p = SubtitleProject(StudioMedia(str(source), width=480, height=270, duration_ms=count * 2000),
                        cues=[StudioCue(f"cue-{i}", 2000 * i + 200, 2000 * i + 1400, "小林来了")
                              for i in range(count)])
    p.validate()
    return p


def test_six_versions_rename_60_minutes(offline):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    p = master(count=1800)
    layers = {"en": {cue.id: "Lin arrived." for cue in p.cues}, "ja": {"cue-901": ""}}
    graph = DeliveryGraph.standard(p, highlights=[(1_800_000, 1_820_000)], layers=layers)
    SetCueFieldsCommand(p, "cue-901", {"text": "小琳来了"}, "Correct name").redo()
    assert p.cues[901].appearance_override["text_alignment"]["text"] == "小琳来了"
    timings, scans = [], []
    for _ in range(9):
        start = time.perf_counter()
        change = graph.diff(p)
        begin = time.perf_counter()
        items = graph.analyze_impact(change)
        finish = time.perf_counter()
        timings.append((finish - begin) * 1000)
        scans.append((begin - start) * 1000)
    print(json.dumps(dict(diff_ms=scans, analyze_ms=timings, translation_calls=len(offline),
                          expected_targets=6, cues=len(p.cues))))
    assert max(timings) < 100
    assert change.changed_ids == {"cue-901"}
    assert items["bilibili"].ranges_ms == ((1_802_200, 1_803_400),)
    assert items["douyin"].ranges_ms == ((2200, 3400),)
    for key in ("bilibili", "douyin"):
        assert items[key].reflow_cues == ("cue-901",)
    for key in ("youtube-en", "shorts-en"):
        assert items[key].review == items[key].protected == ("cue-901",)
        assert not items[key].ranges_ms
    assert items["youtube-ja"].protected == ("cue-901",)
    assert items["youtube-ja"].cleared == ("cue-901",)
    assert {k for k, v in items.items() if not v.affected} == {"clean", "youtube-ja"}
    assert not offline


def test_w6_real_range_movies(tmp_path):
    source = movie(tmp_path / "source.mp4")
    p = master(source, count=1)
    graph = DeliveryGraph(p, (DeliveryTarget("wide", width=480, height=270),
                              DeliveryTarget("phone", width=270, height=480, ranges_ms=((1000, 1800),),
                                             safe_area=(.07, .10, .16, .20)),
                              DeliveryTarget("clean", "clean")))
    p.cues[0].text = "小琳来了"
    queue = graph.enqueue(p, tmp_path / "out", exports=("srt", "ass", "video"))
    trace = []
    report = queue.run(emit=trace.append)
    assert report["counts"]["done"] == 2, [row["error"] for row in report["items"]]
    assert not any(row.get("state") in ("recognizing", "postprocessing") for row in trace)
    assert not report["impacts"]["clean"]["ranges_ms"]
    for row, size, frames in zip(report["items"], [(480, 270), (270, 480)], [30, 10]):
        video = Path(row["outputs"]["video"])
        receipt = json.loads(video.with_suffix(".delivery.json").read_text("utf-8"))
        assert receipt["mode"] == "patches"
        assert receipt["patches"] == [dict(file=video.name, master_ms=[200 if frames == 30 else 1000, 1400],
                                            output_ms=[200, 1400] if frames == 30 else [0, 400])]
        assert "小琳来了" in Path(row["outputs"]["srt"]).read_text("utf-8-sig")
        assert "小琳来了" in Path(row["outputs"]["ass"]).read_text("utf-8-sig")
        probe = subprocess.run([str(ffmpeg_tool("ffprobe")), "-v", "error", "-show_streams", "-of", "json",
                                str(video)], check=True, capture_output=True, timeout=20)
        streams = json.loads(probe.stdout)["streams"]
        assert {s["codec_type"] for s in streams} == {"video", "audio"}
        stream = next(s for s in streams if s["codec_type"] == "video")
        assert (stream["width"], stream["height"]) == size and int(stream["nb_frames"]) == frames
        frame = subprocess.run([str(ffmpeg_tool()), "-v", "error", "-i", str(video), "-frames:v", "1",
                                "-pix_fmt", "gray", "-f", "rawvideo", "-"], check=True, capture_output=True,
                               timeout=20).stdout
        assert max(frame) > 150  # white caption on the synthetic dark source
        bottom = max(i // size[0] for i, pixel in enumerate(frame) if pixel > 160)
        assert bottom <= size[1] * (1 - receipt["target"]["safe_area"][3]) + 1
    assert queue.store.profile.translation == "off" and queue.store.max_cost_usd == 0


def test_project_translation_records_cleared_slots_and_locale_switch(tmp_path):
    p = master()
    p.generation_metadata["translation_records"] = dict(version=1, target="en", records={})
    subtitle_translation.set_manual(p, "cue-0", "Lin arrived.")
    subtitle_translation.set_manual(p, "cue-1", "Previous answer.")
    subtitle_translation.set_manual(p, "cue-1", "")
    graph = DeliveryGraph.standard(p, layers={"en": {"cue-1": "must stay hidden"}, "ja": {"cue-1": "リンです"}})
    p.cues[0].text = p.cues[1].text = "小琳到了"
    old = json.dumps(p.generation_metadata, sort_keys=True)
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["youtube-en"].protected == ("cue-0", "cue-1")
    assert impacts["youtube-en"].cleared == ("cue-1",)
    assert impacts["youtube-en"].review == ("cue-0",)
    assert impacts["youtube-ja"].protected == ("cue-1",)
    assert not impacts["youtube-en"].ranges_ms
    assert json.dumps(p.generation_metadata, sort_keys=True) == old
    graph = graph.rebased(p)
    subtitle_translation.set_manual(p, "cue-0", "Lynn is here.")
    impacts = graph.analyze_impact(graph.diff(p))
    assert {k for k, v in impacts.items() if v.affected} == {"youtube-en", "shorts-en"}
    assert impacts["youtube-en"].ranges_ms == ((200, 1400),)
    queue = graph.enqueue(p, tmp_path, exports=("srt",))
    report = queue.run()
    assert report["counts"]["done"] == 2, report
    for item in report["items"]:
        contents = Path(item["outputs"]["srt"]).read_text("utf-8-sig")
        lines = contents.splitlines()
        assert lines[:2] == ["1", "00:00:00,200 --> 00:00:01,400"]
        assert "".join(lines[2:]) == "Lynn is here."
        assert len(lines) == (3 if item["index"] == 1 else 4)  # tighter vertical wrapping
    assert p.generation_metadata["translation_records"]["records"]["cue-1"]["cleared"]


def test_missing_translations_queue_nothing(tmp_path):
    p = master()
    graph = DeliveryGraph(p, [DeliveryTarget("ja", "ja"), DeliveryTarget("en", "en")],
                          layers={"en": {"cue-0": "Jean"}})
    p.cues[0].text = "张三"
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["ja"].review == impacts["en"].protected == ("cue-0",)
    assert not impacts["ja"].ranges_ms and not impacts["en"].ranges_ms
    assert graph.enqueue(p, tmp_path) is None and not list(tmp_path.iterdir())


def test_no_change_does_not_enqueue_and_roundtrip_keeps_baseline(tmp_path):
    p = master()
    graph = DeliveryGraph.standard(p)
    path = graph.save(tmp_path / "master.delivery.json")
    loaded = DeliveryGraph.load(path)
    assert not any(item.affected for item in loaded.analyze_impact(loaded.diff(p)).values())
    p.updated_at = "later"
    p.edit_history.append({"command": "review"})
    p.studio_state["cue_statuses"] = {"cue-0": "reviewed"}
    assert loaded.enqueue(p, tmp_path / "empty") is None
    assert not (tmp_path / "empty").exists()
    p.cues[0].text = "改变"
    assert loaded.analyze_impact(loaded.diff(p))["bilibili"].affected
    advance = loaded.rebased(p)
    assert not advance.analyze_impact(advance.diff(p))["bilibili"].affected
    with pytest.raises(ValueError, match="Stale"):
        loaded.analyze_impact(advance.diff(p))
    with pytest.raises(ValueError, match="different master"):
        loaded.diff(master())
    with pytest.raises(ValueError, match="another master"):
        DeliveryGraph.standard(master()).save(path)
    assert DeliveryGraph.load(path).project_id == p.project_id
    broken = json.loads(path.read_text("utf-8"))
    broken["baseline"]["cues"]["cue-0"]["start"] += 1
    path.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ValueError, match="digest"):
        DeliveryGraph.load(path)
    with pytest.raises(ValueError, match="separate"):
        loaded.save(tmp_path / "master.2byteproj")


@pytest.mark.parametrize("kwargs", [
    dict(key="../target"), dict(key="a.b"), dict(key=""), dict(key="quote name"),
    dict(ranges_ms=((400, 400),)), dict(ranges_ms=((-1, 1),)), dict(width=181),
    dict(safe_area=(.09, .10, .15, .70)), dict(chars_per_second=float("nan")),
    dict(chars_per_second=0), dict(line_limit=True), dict(bilingual=True),
    dict(framing="unknown"), dict(language="unknown"),
])
def test_declaration_rejects_bad_inputs(kwargs):
    with pytest.raises(ValueError):
        DeliveryTarget(**dict({"key": "target"}, **kwargs))


def test_style_delta_excludes_clean_preset_and_out_of_scope():
    p = master()
    p.styles.append(replace(p.styles[0], id="alt", name="Alternate"))
    p.cues[1].style_id = p.cues[1].base_preset_id = "alt"
    graph = DeliveryGraph(p, [
        DeliveryTarget("all"),
        DeliveryTarget("fixed", style_preset="default"),
        DeliveryTarget("highlights", ranges_ms=((0, 2000), (3500, 4000))),
        DeliveryTarget("clean", "clean"),
        DeliveryTarget("en", "en"),
    ], layers={"en": {"cue-1": "Jean"}})
    p.styles[1].primary_color = "#33CCFF"
    impacts = graph.analyze_impact(graph.diff(p))
    assert {key for key, item in impacts.items() if item.affected} == {"all", "en"}
    assert impacts["all"].ranges_ms == impacts["en"].ranges_ms == ((2200, 3400),)
    assert impacts["all"].reflow_cues == ("cue-1",)
    graph = graph.rebased(p)
    p.styles[0].font_size = 66
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["fixed"].reflow_cues == ("cue-0", "cue-1", "cue-2")
    assert impacts["all"].reflow_cues == ("cue-0", "cue-2")
    assert not impacts["en"].affected and not impacts["clean"].affected


def test_time_edits_and_overlapping_reflow():
    p = master()
    p.cues.insert(1, StudioCue("overlap", 400, 1700, "新字幕"))
    p.validate()
    graph = DeliveryGraph.standard(p)
    p.cues[0].text = "周五到"
    changed = graph.analyze_impact(graph.diff(p))["bilibili"]
    assert changed.reflow_cues == ("cue-0", "overlap")
    assert changed.ranges_ms == ((200, 1700),)
    graph = graph.rebased(p)
    p.cues[0].start_ms, p.cues[0].end_ms = 4400, 4600
    changed = graph.analyze_impact(graph.diff(p))["bilibili"]
    assert changed.reflow_cues == ("cue-0", "cue-2", "overlap")
    assert changed.ranges_ms == ((200, 1700), (4200, 5400))


def test_insert_delete_half_open_repeated_shots_and_layout_change(tmp_path):
    p = master()
    target = DeliveryTarget("edit", ranges_ms=((4200, 5400), (200, 1400), (4200, 5400)),
                            line_limit=3, chars_per_second=3)
    graph = DeliveryGraph(p, [target, DeliveryTarget("clean", "clean")])
    p.cues[2].text = "小林来到这里"
    p.cues.append(StudioCue("edge", 1400, 1700, "片外"))
    p.validate()
    impact = graph.analyze_impact(graph.diff(p))["edit"]
    assert impact.ranges_ms == ((0, 1200), (2400, 3600))
    assert impact.review == impact.slow_reading == ("cue-2",)
    q = graph.enqueue(p, tmp_path, exports=("srt", "ass"))
    report = q.run()
    assert report["counts"]["done"] == 1, report
    outputs = report["items"][0]["outputs"]
    text = Path(outputs["srt"]).read_text("utf-8-sig")
    assert text.count("小林来\n到这里") == 2
    assert "00:00:02,400 --> 00:00:03,600" in text
    assert "片外" not in text
    graph = graph.rebased(p)
    p.cues = [c for c in p.cues if c.id != "cue-0"]
    p.cues.append(StudioCue("new", 4300, 4700, "新"))
    impact = graph.analyze_impact(graph.diff(p))["edit"]
    assert impact.ranges_ms == ((0, 3600),)
    assert impact.reflow_cues == ("cue-2", "new")
    graph = graph.rebased(p)
    change = graph.diff(p, targets=(replace(target, safe_area=(.1, .1, .1, .1)), graph.targets[1]))
    assert graph.analyze_impact(change)["edit"].ranges_ms == ((0, 3600),)
    assert not graph.analyze_impact(change)["clean"].affected


def test_track_scope_color_and_muting():
    p = master()
    graph = DeliveryGraph.standard(p, highlights=((0, 2000),))
    p.studio_state["subtitle_track_visibility"] = {"S00": False}
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["bilibili"].ranges_ms == ((200, 1400), (2200, 3400), (4200, 5400))
    assert not impacts["clean"].affected
    graph = graph.rebased(p)
    p.cues[0].text = "隐藏"
    assert not graph.analyze_impact(graph.diff(p))["bilibili"].affected
    p.video_tracks[0].clips[0].effects["grade"] = {"gain": .2}
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["clean"].ranges_ms == ((0, 6000),)
    assert impacts["douyin"].ranges_ms == ((0, 2000),)
    graph = graph.rebased(p)
    p.audio_tracks[0].muted = True
    assert all(v.ranges_ms for v in graph.analyze_impact(graph.diff(p)).values())


def test_clip_split_then_different_color_only_invalidates_local_region():
    from twobyteasr.timeline.studio_clip_edit import clip_edit_command
    p = master()
    graph = DeliveryGraph.standard(p, highlights=((0, 2000),))
    track = p.video_tracks[0]
    clip_edit_command(p, track.id, "split", clip_id=track.clips[0].id, time_ms=2500).redo()
    track = p.video_tracks[0]
    assert len(track.clips) == len(p.audio_tracks[0].clips) == 2
    assert not any(item.affected for item in graph.analyze_impact(graph.diff(p)).values())
    track.clips[1].effects = {"grade": {"gain": .3}}
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["clean"].ranges_ms == ((2500, 6000),)
    assert not impacts["shorts-en"].affected and not impacts["douyin"].affected


def test_w6_cancel_reopen_resume_and_external_edit(tmp_path):
    from twobyteasr.automation.runner import BatchControl
    p = master()
    graph = DeliveryGraph.standard(p)
    p.cues[0].text = "新版"
    queue = graph.enqueue(p, tmp_path, exports=("srt", "ass"))
    assert isinstance(queue.store, QueueStore)
    assert not (queue.directory / "queue.json").exists()
    control = BatchControl()

    def cancel(event):
        if event.get("index") == 2 and event.get("target") == "srt":
            control.cancel()

    report = queue.run(control=control, emit=cancel)
    assert report["cancelled"] and report["counts"]["done"] == report["counts"]["pending"] == 1
    preserved = Path(report["items"][0]["outputs"]["srt"])
    stamp = preserved.stat().st_mtime_ns
    p.cues[0].text = "入队后的改动"
    resumed = DeliveryQueue.open(queue.directory).run()
    assert resumed["counts"]["done"] == 2
    assert preserved.stat().st_mtime_ns == stamp
    second = Path(resumed["items"][1]["outputs"]["srt"])
    assert "新版" in second.read_text("utf-8-sig")
    assert not list(tmp_path.rglob(".batch-*"))
    second.write_text("independent edit", encoding="utf-8")
    failed = queue.run(only=2)
    assert failed["counts"]["failed"] == 1
    assert "DeliveryQueue.open" in failed["items"][1]["retry_command"]
    assert second.read_text("utf-8") == "independent edit"


def test_queue_invalid_input_snapshot_fails_without_asr_fallback(tmp_path):
    p = master()
    graph = DeliveryGraph.standard(p)
    p.cues[1].text = "更正"
    queue = graph.enqueue(p, tmp_path, exports=("srt",))
    item = queue.store.items()[0]
    Path(item.source).write_text("{}", encoding="utf-8")
    report = queue.run()
    assert report["counts"]["failed"] == report["counts"]["done"] == 1
    assert not report["items"][0]["outputs"]


def test_media_wrong_size_changed_or_removed_never_published(tmp_path):
    source = movie(tmp_path / "master.mp4")
    p = master(source, count=1)
    target = DeliveryTarget("phone", width=270, height=480)
    graph = DeliveryGraph(p, (target,))
    p.cues[0].text = "新文字"
    queue = graph.enqueue(p, tmp_path, clean_masters={"phone": source})
    report = queue.run()
    assert report["counts"]["failed"] == 1 and "frame size" in report["items"][0]["error"]
    assert "video" not in report["items"][0]["outputs"]
    source.write_bytes(b"new content")
    again = queue.run()
    assert "clean master has changed" in again["items"][0]["error"]
    assert "video" not in again["items"][0]["outputs"]


def test_translation_styles_and_native_approval_are_layer_specific(tmp_path):
    p = master()
    p.generation_metadata.update(
        translations={"cue-0": "Jean"},
        translation_records={"version": 1, "target": "en", "records": {
            "cue-0": {"text": "Jean", "target": "en", "origin": "model", "confirmed": True}}})
    graph = DeliveryGraph.standard(p)
    p.cues[0].text = "让"
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["youtube-en"].review == impacts["youtube-en"].protected == ("cue-0",)
    assert not impacts["youtube-en"].ranges_ms
    graph = graph.rebased(p)
    p.cues[0].appearance_override["translation"] = {"style": {"primary_color": "#22DD88"}}
    impacts = graph.analyze_impact(graph.diff(p))
    assert {k for k, v in impacts.items() if v.affected} == {"youtube-en", "shorts-en"}
    q = graph.enqueue(p, tmp_path, exports=("ass",))
    report = q.run()
    assert report["counts"]["done"] == 2, report
    prepared = load_project(report["items"][0]["outputs"]["project"])
    assert prepared.cues[0].text == "Jean"
    assert prepared.cues[0].appearance_override["primary_color"] == "#22DD88"


def test_mutations_are_limited_to_owned_snapshot(tmp_path):
    p = master()
    graphs = DeliveryGraph(p, [DeliveryTarget("bilingual", "en", bilingual=True, line_limit=6)],
                           layers={"en": {"cue-0": "First English text", "cue-1": ""}})
    p.cues[0].text = "改变"
    before = p.to_dict()
    queue = graphs.enqueue(p, tmp_path, exports=("srt",))
    report = queue.run()
    assert report["counts"]["done"] == 1, report
    assert p.to_dict() == before
    delivered = load_project(report["items"][0]["outputs"]["project"])
    assert delivered.project_id != p.project_id
    assert delivered.cues[0].text.replace("\n", "") == "改变First English text"
    assert delivered.cues[1].text == p.cues[1].text


def test_track_gain_and_transition_invalidate_only_intersections():
    from twobyteasr.timeline.studio_transitions import set_transition
    p = master()
    graph = DeliveryGraph.standard(p, highlights=[(1300, 3000)])
    track = p.video_tracks[0]
    set_transition(p, "video", track.id, right_clip_id=track.clips[0].id, edge="in", duration_ms=500)
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["bilibili"].ranges_ms == impacts["clean"].ranges_ms == ((0, 500),)
    assert not impacts["douyin"].affected
    graph = graph.rebased(p)
    p.studio_state["audio_track_gain_db"] = {p.audio_tracks[0].id: -3}
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["clean"].ranges_ms == ((0, 6000),)
    assert impacts["shorts-en"].ranges_ms == ((0, 1700),)


def test_derived_timeline_instances_retain_master_cue_id(tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
    from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence
    p = master()
    sequence = EditSequence(source_path=p.media.path, source_duration_ms=6000)
    sequence.segments = [VideoSegment("a", p.media.path, 4000, 6000, 0, 2000),
                         VideoSegment("b", p.media.path, 0, 2000, 2000, 4000),
                         VideoSegment("c", p.media.path, 4000, 6000, 4000, 6000)]
    store_sequence(p, sequence)
    sync_primary_video_track_from_sequence(p, sequence)
    graph = DeliveryGraph.standard(p, highlights=((4000, 6000),), layers={"en": {"cue-2": "Jean"}})
    p.cues[2].text = "新名字"
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["bilibili"].ranges_ms == ((200, 1400), (4200, 5400))
    assert impacts["bilibili"].reflow_cues == ("cue-2",)
    assert impacts["shorts-en"].protected == impacts["shorts-en"].review == ("cue-2",)
    assert impacts["douyin"].ranges_ms == ((200, 1400),)
    q = graph.enqueue(p, tmp_path, exports=("srt",))
    report = q.run()
    assert report["counts"]["done"] == 2, report
    for row, count in zip(report["items"], [2, 1]):
        assert Path(row["outputs"]["srt"]).read_text("utf-8-sig").count("新名字") == count


def test_removed_only_line_publishes_empty_track(tmp_path):
    p = master(count=1)
    graph = DeliveryGraph(p, (DeliveryTarget("web"),))
    p.cues.clear()
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["web"].ranges_ms == ((200, 1400),)
    q = graph.enqueue(p, tmp_path, exports=("srt",))
    report = q.run()
    assert report["counts"]["done"] == 1, report
    assert Path(report["items"][0]["outputs"]["srt"]).read_text("utf-8-sig") == ""


def test_manual_clear_has_priority_over_legacy_and_group_text(tmp_path):
    p = master()
    p.cues[0].appearance_override["translation_group"] = {"text": "Shared", "target": "en"}
    p.generation_metadata.update(
        translations={"cue-0": "Earlier"},
        translation_records={"target": "en", "version": 1, "records": {
            "cue-0": {"origin": "manual", "text": "", "cleared": True, "target": "en"}}})
    graph = DeliveryGraph(p, [DeliveryTarget("web", "en")], layers={"en": {"cue-0": "Older"}})
    change = graph.diff(p, layers={"en": {"cue-1": "Corrected"}})
    assert graph.analyze_impact(change)["web"].ranges_ms == ((2200, 3400),)
    q = graph.enqueue(p, tmp_path, layers={"en": {"cue-1": "Corrected"}}, exports=("srt",))
    report = q.run()
    output = load_project(report["items"][0]["outputs"]["project"])
    assert [(c.id, c.text) for c in output.cues] == [("cue-1", "Corrected")]


def test_stale_submission_does_not_publish_queue(monkeypatch, tmp_path):
    from twobyteasr.projects import delivery_graph
    p = master()
    graph = DeliveryGraph.standard(p)
    p.cues[0].text = "已改"
    original = delivery_graph._target_project

    def late_edit(*args):
        result = original(*args)
        p.cues[0].text = "下一次修改"
        return result

    monkeypatch.setattr(delivery_graph, "_target_project", late_edit)
    with pytest.raises(ValueError, match="Master changed"):
        graph.enqueue(p, tmp_path, exports=("srt",))
    assert not list(tmp_path.rglob("delivery-queue.json"))
    assert p.cues[0].text == "下一次修改"


def test_names_and_individual_speaker_edits():
    from twobyteasr.projects.studio_project import StudioSpeaker
    p = master()
    p.speakers.append(StudioSpeaker("S02", "李先生"))
    p.cues[2].speaker_id = "S02"
    p.studio_state["show_speaker_names"] = True
    graph = DeliveryGraph.standard(p, highlights=((0, 2000),), layers={"en": {"cue-2": "Hello"}})
    p.speakers[-1].name = "王先生"
    impacts = graph.analyze_impact(graph.diff(p))
    assert {k for k, v in impacts.items() if v.affected} == {"youtube-en", "bilibili"}
    assert impacts["youtube-en"].ranges_ms == ((4200, 5400),)
    assert impacts["bilibili"].reflow_cues == ("cue-2",)


def test_master_media_replaced_after_enqueue(tmp_path):
    path = movie(tmp_path / "changed.mp4")
    p = master(path, count=1)
    graph = DeliveryGraph(p, (DeliveryTarget("web", width=480, height=270),))
    p.cues[0].text = "已改"
    queue = graph.enqueue(p, tmp_path)
    path.write_bytes(b"substituted")
    item, = queue.run()["items"]
    assert item["state"] == "failed" and "Media changed" in item["error"]
    assert "video" not in item["outputs"]
    assert path.read_bytes() == b"substituted"


def test_style_name_and_source_edit_bookkeeping_are_not_pixel_dependencies():
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    p = master()
    p.styles.append(replace(p.styles[0], id="alternate"))
    p.cues[0].base_preset_id = "alternate"
    graph = DeliveryGraph.standard(p, layers={"en": {"cue-0": "Approved"}})
    p.styles[0].name = "Display name only"
    assert not any(item.affected for item in graph.analyze_impact(graph.diff(p)).values())
    command = SetCueFieldsCommand(p, "cue-0", {"text": "小林修正"}, "Fix name")
    command.redo()
    impacts = graph.analyze_impact(graph.diff(p))
    assert {k for k, v in impacts.items() if v.ranges_ms} == {"bilibili", "douyin"}
    assert impacts["shorts-en"].protected == impacts["shorts-en"].review == ("cue-0",)
    command.undo()
    assert not any(item.affected for item in graph.analyze_impact(graph.diff(p)).values())


@pytest.mark.parametrize(("record", "expected"), [
    ({"origin": "manual"}, "Manual"),
    ({"origin": "model", "confirmed": True}, "Manual"),
    ({"origin": "manual", "group_id": "first", "split_estimate": True}, "Shared"),
    ({"origin": "manual", "group_id": "different", "split_estimate": True}, "Manual"),
    ({"origin": "manual", "cleared": True}, ""),
])
def test_stale_shared_text_never_replaces_explicit_decision(record, expected):
    from twobyteasr.projects.delivery_graph import _target_project
    p = master()
    p.generation_metadata.update(translations={"cue-0": "Manual"},
                                 translation_records=dict(target="en", version=1, records={
                                     "cue-0": dict(record, target="en", text="Manual")}))
    p.cues[0].appearance_override["translation_group"] = dict(target="en", text="Shared", id="first")
    graph = DeliveryGraph(p, (DeliveryTarget("en", "en"),), layers={"en": {"cue-0": "Earlier"}})
    p.cues[0].text = "改字"
    change = graph.diff(p)
    project = _target_project(p, change, graph.targets[0])
    assert [c.text for c in project.cues] == ([expected] if expected else [])
    assert graph.analyze_impact(change)["en"].protected == ("cue-0",)


def test_editing_audio_envelopes_tracks_interpolation_audibility_and_hold():
    from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command, track_curve
    p = master()
    p.audio_tracks[0].locked = p.video_tracks[0].locked = False
    lane = p.audio_tracks[0].id
    graph = DeliveryGraph.standard(p, highlights=((0, 1300),))
    gain = GainCurve((Keyframe(0, -10), Keyframe(1400, -3)))
    manual = replace_curve_command(p, lane, "manual", gain)
    manual.redo()
    assert track_curve(p, lane).at(200) == -9
    impacts = graph.analyze_impact(graph.diff(p))
    assert all(v.ranges_ms == ((0, v.duration_ms),) for v in impacts.values())
    manual.undo()
    assert not any(v.affected for v in graph.analyze_impact(graph.diff(p)).values())
    duck = GainCurve((Keyframe(0, 0, "hold"), Keyframe(2000, -12, "smooth"), Keyframe(3500, 0)))
    replace_curve_command(p, lane, "duck", duck).redo()
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["clean"].ranges_ms == ((2000, 3500),)
    assert not impacts["douyin"].affected and not impacts["shorts-en"].affected
    p.audio_tracks[0].muted = True
    muted = graph.rebased(p)
    replace_curve_command(p, lane, "manual", gain).redo()
    assert not any(v.affected for v in muted.analyze_impact(muted.diff(p)).values())


def test_stacking_changes_reflow_both_visible_rows_and_not_clean_master():
    from twobyteasr.projects.studio_project import StudioSpeaker
    p = master(count=2)
    p.speakers = [StudioSpeaker("S00", "First"), StudioSpeaker("S01", "Second")]
    p.cues[1].start_ms, p.cues[1].end_ms, p.cues[1].speaker_id = 500, 1800, "S01"
    p.studio_state["auto_subtitle_stacking"] = True
    graph = DeliveryGraph.standard(p)
    p.studio_state["auto_subtitle_stacking"] = False
    impacts = graph.analyze_impact(graph.diff(p))
    assert impacts["bilibili"].ranges_ms == ((200, 1800),)
    assert impacts["douyin"].reflow_cues == ("cue-0", "cue-1")
    assert not impacts["clean"].affected
