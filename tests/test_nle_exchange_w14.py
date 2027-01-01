"""W14. Verify persisted Studio data, editable standard nodes, and foreign files separately."""
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree as ET

import pytest

from twobyteasr.exports import cut_frames
from twobyteasr.exports.nle_exchange import dumps_nle, export_nle, timeline_from_project
from twobyteasr.projects.nle_import import import_nle, loads_nle, parse_nle
from twobyteasr.projects.studio_project import (
    AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
    VideoClip, VideoTrack, load_project, save_project,
)
from twobyteasr.subtitle_rules import subtitle_translation as tr
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, projected_cues, sequence_of

FORMATS = ("otio", "fcpxml", "xml")
RATES = [(23.976, Fraction(24000, 1001)), (29.97, Fraction(30000, 1001)), (30, Fraction(30)),
         (59.94, Fraction(60000, 1001)), (60, Fraction(60))]
SOURCE = r"D:\素材\甲 & 乙 #1% 中文.mov"
OTHER = "/Volumes/B roll/第二轨.mp4"


def example(fps=29.97):
    assets = [
        MediaAsset("main", SOURCE, "主机位", duration_ms=65000,
                   video_metadata=dict(fps=fps, width=1920, height=1080),
                   audio_metadata=dict(has_audio=True, streams=[
                       dict(ordinal=0, index=1, codec="aac", channels=2, default=True),
                       dict(ordinal=1, index=3, codec="aac", channels=2)])),
        MediaAsset("inset", OTHER, "副机位", duration_ms=9000, audio_metadata=dict(has_audio=False)),
        MediaAsset("mix", "/Volumes/环境/声音.wav", "环境", duration_ms=72000,
                   video_metadata=dict(has_video=False), audio_metadata=dict(has_audio=True)),
    ]
    videos = [
        VideoTrack("V1", "主画面", [
            VideoClip("c1", "main", 0, 1001, 0, 1001),
            VideoClip("c2", "main", 2002, 6006, 1001, 3003, 2),
            VideoClip("c3", "main", 8087, 9187, 3500, 5700, .5),
        ], locked=True),
        VideoTrack("V2", "副画面", [
            VideoClip("b1", "inset", 111, 1110, 111, 1110, audio_enabled=False),
            VideoClip("b2", "inset", 1000, 4000, 2000, 4000, 1.5, enabled=False, audio_enabled=False),
        ], z_index=1),
    ]
    mix = AudioTrack("A3", "环境", [AudioClip("s1", "mix", 525, 4025, 111, 3611, gain_db=-4.5)],
                     enabled=False, locked=True, z_index=2)
    people = [StudioSpeaker("A", "张三 & 甲", color="#aabcff", name_bold=True, is_host=True),
              StudioSpeaker("B", "Rémi", color="#fdbc23", name_color="#446688")]
    cues = [StudioCue("one", 0, 505, "开场\n你好 <你好> & \U0001f44b", "A"),
            StudioCue("two", 204, 977, "Élévation", "B"),
            StudioCue("three", 1001, 3003, "对白", "A"),
            StudioCue("end", 3440, 5647, "结尾", "B")]
    project = SubtitleProject(
        StudioMedia(SOURCE, "剪辑测试", 65000, width=1920, height=1080), media_pool=assets,
        video_tracks=videos, audio_tracks=[mix], speakers=people, cues=cues,
        render_settings={"_cue_domain": "timeline", "fps": fps},
        generation_metadata={"language": {"code": "zh"}, "private_settings": {"api_key": "NO_PRIVATE_SETTINGS"}},
        studio_state={"speaker_roles": {"manual": {"A": "main", "B": "secondary"}, "expanded": True},
                      "chapter_bar": {"enabled": True, "chapters": [
                          dict(id="chap1", title="开篇", start_ms=0, end_ms=2000, color="#fedcba", summary="概述"),
                          dict(id="chap2", title="第二节", start_ms=2000, end_ms=5700)]}},
        asr_evidence={"opaque": "NO_PRIVATE_EVIDENCE"})
    project.validate()
    sequence_of(project).markers = [TimelineMarker("m1", 1001, "转场 & 角色", "cut"),
                                    TimelineMarker("m2", 3581, "段落", "note")]
    linked = next(t for t in project.audio_tracks if t.id == "A1")
    linked.muted = True
    linked.clips[0].enabled = False
    linked.clips[-1].gain_db = -2.0
    project.generation_metadata["translation_records"] = tr._empty_container("en")
    tr.set_manual(project, "end", "NO_PRIVATE_CLEARED", target="en")
    for cue, text in zip(cues, ["Hello\nWorld", "Rise", "Dialogue", ""]):
        tr.set_manual(project, cue.id, text, target="en")
    return project


def _values(project, fps):
    def frames(ms):
        return cut_frames.frame_index(ms, 0, fps)

    return dict(
        video=[asdict(t) for t in project.video_tracks], audio=[asdict(t) for t in project.audio_tracks],
        groups=[asdict(g) for g in project.av_track_groups],
        frame_spans=[(t.id, c.id, frames(c.timeline_in_ms), frames(c.timeline_out_ms),
                      frames(c.source_in_ms), frames(c.source_out_ms))
                     for t in project.video_tracks + project.audio_tracks for c in t.clips],
        urls={a.asset_id: a.canonical_source for a in project.media_pool},
        cues=[(c.id, c.text, c.speaker_id, c.start_ms, c.end_ms, frames(c.start_ms), frames(c.end_ms))
              for c in projected_cues(project)],
        people=[asdict(s) for s in project.speakers], roles=project.studio_state["speaker_roles"],
        markers=[asdict(m) for m in sequence_of(project).markers],
        chapters=project.studio_state["chapter_bar"], translations=project.generation_metadata["translations"],
        segments=[asdict(s) for s in sequence_of(project).segments])


@pytest.mark.parametrize("format", FORMATS)
@pytest.mark.parametrize("fps,rate", RATES)
def test_roundtrip_through_disk_preserves_tracks_frames_and_words(tmp_path, format, fps, rate):
    source = save_project(example(fps), tmp_path / "source.2byteproj")
    old = source.read_bytes()
    original = load_project(source)
    expected = _values(original, rate)
    export = export_nle(source, tmp_path / f"交流.{format}")
    raw = export.read_bytes()
    assert b"NO_PRIVATE" not in raw
    parsed = parse_nle(raw)
    assert parsed.fps == rate
    assert {lane.kind for lane in parsed.lanes} == {"video", "audio", "original", "translation"}
    assert sum(1 for lane in parsed.lanes if lane.kind == "original") == 2
    clips = next(lane for lane in parsed.lanes if lane.name == "主画面").items
    assert [i.speed for i in clips] == [1, 2, Fraction(1, 2)]
    assert [(c.first, c.last) for c in clips] == [
        cut_frames.clip_frames(vars(c), 0, rate, 10000) for c in original.video_tracks[0].clips]
    destination = tmp_path / "回导.2byteproj"
    imported = import_nle(export, destination)
    reopened = load_project(destination)
    assert original.project_id != imported.project_id == reopened.project_id
    assert _values(reopened, rate) == expected
    assert tr.records_of(reopened)["end"]["cleared"]
    assert timeline_from_project(reopened).fps == rate
    assert source.read_bytes() == old
    with pytest.raises(FileExistsError):
        import_nle(export, source)
    assert source.read_bytes() == old
    with pytest.raises(FileExistsError):
        export_nle(original, export)
    assert export.read_bytes() == raw


def _edit(data, fmt):
    """Remove a middle picture only, shorten the last one, edit text and move a marker."""
    if fmt == "otio":
        root = json.loads(data)
        stack = root["tracks"]
        track = stack["children"][0]["children"]
        removed = track.pop(1)
        assert removed["name"] == "主机位"
        track[-1]["source_range"]["duration"]["value"] -= 1
        captions = next(t for t in stack["children"] if t["name"].startswith("原文"))
        captions["children"][0]["media_references"]["DEFAULT_MEDIA"]["parameters"]["text"] = "剪辑师已修改"
        stack["markers"][0]["marked_range"]["start_time"]["value"] = 9
        return json.dumps(root).encode()
    root = ET.fromstring(data)
    if fmt == "fcpxml":
        track = root.find(".//spine/gap")
        clips = track.findall("asset-clip[@lane='1']")
        track.remove(clips[1])
        last = clips[2]
        last.set("duration", f"{Fraction(last.get('duration')[:-1]) - Fraction(1001, 30000)}s")
        track.find("caption/text/text-style").text = "剪辑师已修改"
        track.find("marker").set("start", "9009/30000s")
    else:
        track = root.find("sequence/media/video/track")
        clips = track.findall("clipitem")
        track.remove(clips[1])
        for tag in ("end", "out"):
            value = clips[2].find(tag)
            value.text = str(int(value.text) - 1)
        root.find(".//generatoritem/effect/parameter/value").text = "剪辑师已修改"
        root.find("sequence/marker/in").text = "9"
    return ET.tostring(root)


@pytest.mark.parametrize("fmt", FORMATS)
def test_native_edit_is_not_replaced_by_the_old_metadata(tmp_path, fmt):
    p = example()
    fps = Fraction(30000, 1001)
    data = dumps_nle(p, fmt)
    edited = tmp_path / ("edited." + fmt)
    edited.write_bytes(_edit(data, fmt))
    target = tmp_path / "new.2byteproj"
    import_nle(edited, target)
    actual = load_project(target)
    track = actual.video_tracks[0]
    assert [c.id for c in track.clips] == ["c1", "c3"]
    assert actual.cues[0].text == "剪辑师已修改"
    assert cut_frames.frame_index(sequence_of(actual).markers[0].time_ms, 0, fps) == 9
    assert actual.generation_metadata["translations"]["one"] == "Hello\nWorld"
    c3 = track.clips[-1]
    # OTIO is sequential, so a removal ripples only the edited track. XML
    # start/end and offset/duration specify explicit positions.
    offset = 60 if fmt == "otio" else 0
    assert cut_frames.frame_index(c3.timeline_in_ms, 0, fps) == 105 - offset
    assert cut_frames.frame_index(c3.timeline_out_ms, 0, fps) == 170 - offset
    assert c3.playback_rate == .5
    assert [s.id for s in sequence_of(actual).segments] == ["c1", "c3"]
    for original, sound in zip(p.audio_tracks, actual.audio_tracks):
        assert [(c.id, c.timeline_in_ms, c.timeline_out_ms) for c in original.clips] == [
            (c.id, c.timeline_in_ms, c.timeline_out_ms) for c in sound.clips]
    assert not actual.av_track_groups[0].linked


@pytest.mark.parametrize("fmt", FORMATS)
def test_only_audio_removed_is_not_resurrected_on_validate(tmp_path, fmt):
    data = dumps_nle(example(), fmt)
    if fmt == "otio":
        root = json.loads(data)
        lane = next(t for t in root["tracks"]["children"] if t["name"] == "A1")
        lane["children"].pop()
        data = json.dumps(root)
    else:
        root = ET.fromstring(data)
        if fmt == "fcpxml":
            owner = root.find(".//spine/gap")
            owner.remove(owner.findall("clip[@lane='-2']")[-1])
        else:
            owner = root.findall(".//media/audio/track")[1]
            owner.remove(owner.findall("clipitem")[-1])
        data = ET.tostring(root)
    p = loads_nle(data)
    reopened = load_project(save_project(p, tmp_path / "删声音.2byteproj"))
    assert len(reopened.video_tracks[0].clips) == 3
    assert len(next(t for t in reopened.audio_tracks if t.id == "A1").clips) == 2


def test_foreign_fcpxml_local_clocks_native_captions_and_nonzero_source_tc():
    p = loads_nle("""<fcpxml version="1.11">
      <resources>
        <format id="r1" frameDuration="1/30s" width="1080" height="1920"/>
        <asset id="v" name="原片" start="3600s" duration="10s" hasVideo="1" hasAudio="1">
          <media-rep kind="original-media" src="file:///Volumes/Film%20A.mov"/>
        </asset>
      </resources>
      <project name="新片"><sequence format="r1" tcStart="100s"><spine>
        <gap offset="100s" duration="1s"/>
        <asset-clip ref="v" offset="101s" start="3602s" duration="3s">
          <caption lane="1" offset="3603s" role="ITT?captionFormat=ITT.en" duration="1s">
            <text><text-style>A &amp; B</text-style><text-style>!</text-style></text>
          </caption>
          <marker value="剪口" start="3604s"/>
        </asset-clip>
      </spine></sequence></project></fcpxml>""")
    assert p.media.path == "/Volumes/Film A.mov"
    assert p.media.width == 1080 and p.media.height == 1920
    assert len(p.audio_tracks) == len(p.video_tracks) == 1
    for t in p.video_tracks + p.audio_tracks:
        c = t.clips[0]
        assert (c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) == (1000, 4000, 2000, 5000)
    assert [(c.text, c.start_ms, c.end_ms) for c in p.cues] == [("A & B!", 2000, 3000)]
    assert sequence_of(p).markers[0].time_ms == 3000


def test_foreign_premiere_references_and_disabled_sound():
    p = loads_nle("""<!DOCTYPE xmeml><xmeml version="5"><sequence>
        <rate><ntsc>TRUE</ntsc><timebase>24</timebase></rate>
        <media><video><track>
          <clipitem><start>0</start><end>24</end><in>48</in><out>72</out>
            <file id="movie"><pathurl>file://localhost/C%3A/test.mov</pathurl></file>
          </clipitem>
          <clipitem><start>50</start><end>100</end><in>60</in><out>110</out><file id="movie"/>
          <filter><effect><effectid>timeremap</effectid>
          <parameter><parameterid>speed</parameterid><value>150</value></parameter>
          </effect></filter></clipitem>
        </track></video>
        <audio><track><enabled>FALSE</enabled>
          <clipitem><start>0</start><end>24</end><in>48</in><file id="movie"/></clipitem>
        </track></audio></media>
      </sequence></xmeml>""")
    assert p.media.path == "C:/test.mov" and len(p.media_pool) == 1
    assert len(p.audio_tracks) == 1 and not p.audio_tracks[0].enabled
    a, b = p.video_tracks[0].clips
    assert a.timeline_out_ms == 1001 and a.source_in_ms == 2002
    assert b.playback_rate == 1.5
    assert b.source_in_ms == round(Fraction(90 * 1001, 24))


def test_foreign_otio_legacy_clip_and_audio_sample_clock():
    def time(n):
        return {"value": n, "rate": 48000}

    item = dict(OTIO_SCHEMA="Clip.1", media_reference=dict(target_url="file:///C:/sound.wav"),
                source_range=dict(start_time=time(96000), duration=time(48000)))
    lane = dict(OTIO_SCHEMA="Track.1", kind="Audio", children=[item, deepcopy(item)])
    source = dict(OTIO_SCHEMA="Timeline.1", global_start_time=dict(rate=60, value=0),
                  tracks=dict(OTIO_SCHEMA="Stack.1", children=[lane]))
    p = loads_nle(json.dumps(source))
    assert not p.video_tracks
    assert [(c.source_in_ms, c.timeline_in_ms) for c in p.audio_tracks[0].clips] == [(2000, 0), (2000, 1000)]
    assert len({c.id for c in p.audio_tracks[0].clips}) == 2


@pytest.mark.parametrize("fmt", FORMATS)
def test_source_cues_use_projection_and_overlapping_video_never_ripples(fmt):
    p = example()
    p.render_settings.pop("_cue_domain")
    p.video_tracks[1].clips.append(VideoClip("overlap", "inset", 0, 500, 402, 902, audio_enabled=False))
    p.validate()
    expected = [(c.id, c.start_ms, c.end_ms) for c in projected_cues(p)]
    before = [(c.id, c.start_ms, c.end_ms) for c in p.cues]
    q = loads_nle(dumps_nle(p, fmt))
    assert [(c.id, c.start_ms, c.end_ms) for c in projected_cues(q)] == expected
    assert [(c.id, c.start_ms, c.end_ms) for c in p.cues] == before
    assert q.generation_metadata["translations"]["one#c1"] == "Hello\nWorld"
    assert [asdict(c) for c in q.video_tracks[1].clips] == [asdict(c) for c in p.video_tracks[1].clips]


@pytest.mark.parametrize("fmt", FORMATS)
def test_subframe_sliver_and_six_hour_frame_edges(fmt):
    fps = Fraction(60000, 1001)
    p = SubtitleProject(StudioMedia(SOURCE, duration_ms=21600000))
    p.validate()
    clip = p.video_tracks[0].clips[0]
    clip.timeline_in_ms = 3
    clip.source_out_ms = 21599997
    p.validate()
    sequence_of(p).markers = [TimelineMarker("last", 21599980, "末尾")]
    wire = dumps_nle(p, fmt, fps=fps)
    tl = parse_nle(wire)
    q = loads_nle(wire)
    assert q.video_tracks == p.video_tracks
    assert q.audio_tracks == p.audio_tracks and q.av_track_groups == p.av_track_groups
    assert tl.lanes[0].items[0].first == 0
    assert tl.lanes[0].items[0].last == cut_frames.frame_index(21600000, 0, fps)
    assert tl.marks[0].first == cut_frames.frame_index(21599980, 0, fps)


@pytest.mark.parametrize("bad", [
    b'<!DOCTYPE xmeml SYSTEM "external.dtd"><xmeml/>',
    '<!DOCTYPE fcpxml [<!ENTITY a "bad">]><fcpxml>&a;</fcpxml>'.encode("utf-16"),
    b"<xmeml><sequence><transitionitem/></sequence></xmeml>",
    b'{"OTIO_SCHEMA":"Timeline.1","tracks":{}}',
    b'<fcpxml><project><sequence><spine/></sequence></project></fcpxml>',
])
def test_bad_inputs_never_publish_or_load_external_definitions(tmp_path, bad):
    source, target = tmp_path / "bad.xml", tmp_path / "absent.2byteproj"
    source.write_bytes(bad)
    with pytest.raises(ValueError):
        import_nle(source, target)
    assert not target.exists()


def test_nonlinear_speed_cannot_silently_become_normal():
    root = ET.fromstring(dumps_nle(example(), "fcpxml"))
    root.find(".//timept").set("interp", "smooth2")
    with pytest.raises(ValueError, match="线性"):
        loads_nle(ET.tostring(root))
    data = json.loads(dumps_nle(example(), "otio"))
    data["tracks"]["children"][0]["children"][1]["effects"][0]["time_scalar"] = -1
    with pytest.raises(ValueError, match="正向"):
        loads_nle(json.dumps(data))


def test_stdlib_only_process():
    code = """
from twobyteasr.exports.nle_exchange import dumps_nle
from twobyteasr.projects.nle_import import loads_nle
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue
p = SubtitleProject(StudioMedia("clip.mp4", duration_ms=4000), cues=[StudioCue("a", 0, 400, "text")])
p.validate()
for fmt in ("otio", "fcpxml", "xml"):
    q = loads_nle(dumps_nle(p, fmt))
    assert q.cues[0].text == "text"
"""
    subprocess.run([sys.executable, "-S", "-X", "utf8", "-c", code],
                   cwd=Path(__file__).resolve().parents[1], timeout=30, check=True)


def test_deleting_whole_xmeml_track_keeps_both_subtitle_layers_distinct():
    p = example()
    media = ET.fromstring(dumps_nle(p, "xml"))
    video = media.find("sequence/media/video")
    video.remove(video.findall("track")[1])
    q = loads_nle(ET.tostring(media))
    assert [t.id for t in q.video_tracks] == ["V1"]
    assert [c.text for c in q.cues] == [c.text for c in p.cues]
    assert q.generation_metadata["translations"] == p.generation_metadata["translations"]


def test_fcpxml_replaced_file_new_length_and_only_one_component_enabled():
    root = ET.fromstring(dumps_nle(example(), "fcpxml"))
    asset = root.find("resources/asset")
    asset.set("duration", "360s")
    asset.find("media-rep").set("src", "file:///Volumes/new.mov")
    voices = root.findall(".//clip[@lane='-2']")
    assert {c.find("audio").get("srcID") for c in voices} == {"1"}
    assert {c.get("srcID") for c in root.findall(".//clip[@lane='-3']/audio")} == {"2"}
    voices[-1].set("enabled", "1")
    q = loads_nle(ET.tostring(root))
    assert q.media.path == "/Volumes/new.mov" and q.media.duration_ms == 360000
    sound = next(t for t in q.audio_tracks if t.id == "A1")
    assert sound.enabled and not sound.muted
    assert [c.enabled for c in sound.clips] == [False, False, True]


@pytest.mark.parametrize("fmt", FORMATS)
def test_muted_picture_owns_all_linked_streams_even_after_save(tmp_path, fmt):
    from twobyteasr.playback.audio_graph import capture_audio_graph

    p = example()
    p.video_tracks[0].clips[1].audio_enabled = False
    for track in p.audio_tracks:
        track.muted = False
    p.validate()
    expected = capture_audio_graph(p)
    result = dumps_nle(p, fmt)
    wire = parse_nle(result)
    pictures = {c.meta["id"]: c for lane in wire.lanes if lane.kind == "video" for c in lane.items}
    linked = [c for lane in wire.lanes if lane.kind == "audio" for c in lane.items
              if c.meta["linked_video_clip_id"]]
    assert len(linked) == 6
    for c in linked:
        v = pictures[c.meta["linked_video_clip_id"]]
        assert (v.first, v.last, v.source) == (c.first, c.last, c.source)
        if v.meta["id"] == "c2":
            assert not c.enabled
    q = load_project(save_project(loads_nle(result), tmp_path / "audio.2byteproj"))
    assert [asdict(t) for t in q.audio_tracks] == [asdict(t) for t in p.audio_tracks]
    assert capture_audio_graph(q) == expected


def test_native_fcpxml_time_representation_is_bounded():
    p = example()
    clip = p.video_tracks[0].clips[-1]
    clip.playback_rate = 1 / 3
    clip.timeline_out_ms = clip.timeline_in_ms + 3300
    p.validate()
    data = dumps_nle(p, "fcpxml")
    root = ET.fromstring(data)
    for point in root.iter("timept"):
        for attr in ("time", "value"):
            value = Fraction(point.get(attr)[:-1])
            assert value.numerator < 2**63 and value.denominator < 2**31
    result = loads_nle(data).video_tracks[0].clips[-1]
    assert asdict(result) == asdict(clip)


def test_audio_sample_rate_alone_does_not_define_otio_frame_rate():
    time = dict(rate=48000, value=0)
    item = dict(OTIO_SCHEMA="Clip.1", media_reference=dict(target_url="file:///Volumes/dialog.wav"),
                source_range=dict(start_time=time, duration=dict(rate=48000, value=96000)))
    lane = dict(OTIO_SCHEMA="Track.1", kind="Audio", children=[item])
    raw = dict(OTIO_SCHEMA="Timeline.1", tracks=dict(OTIO_SCHEMA="Stack.1", children=[lane]))
    p = loads_nle(json.dumps(raw))
    assert p.render_settings["fps"] == 30 and p.audio_tracks[0].clips[0].timeline_out_ms == 2000


def test_otio_foreign_metadata_loss_keep_only_surviving_objects():
    root = json.loads(dumps_nle(example(), "otio"))
    stack = root["tracks"]
    # VSE retains timeline and clip metadata, and reorders video before audio.
    stack["children"].sort(key=lambda track: track["kind"] == "Audio")
    for track in stack["children"]:
        track.pop("metadata")
    first = next(t for t in stack["children"] if t["name"].startswith("原文"))["children"][0]
    first["metadata"]["blender"]["strip"]["text"] = "片场改字"
    first["media_references"]["DEFAULT_MEDIA"]["parameters"] = {}
    stack["markers"].pop(0)
    for mark in stack["markers"]:
        mark["metadata"] = {}
        mark["marked_range"]["duration"]["value"] = 1
    got = loads_nle(json.dumps(root))
    assert len(got.cues) == 4 and got.cues[0].text == "片场改字"
    assert got.generation_metadata["translations"]["one"] == "Hello\nWorld"
    assert [m.id for m in sequence_of(got).markers] == ["m2"]
    assert [row["end_ms"] for row in got.studio_state["chapter_bar"]["chapters"]] == [2000, 5700]


def test_resolve_title_html_is_plain_text_and_never_executed():
    root = json.loads(dumps_nle(example(), "otio"))
    first = next(t for t in root["tracks"]["children"] if t["name"].startswith("原文"))["children"][0]
    params = first["media_references"]["DEFAULT_MEDIA"]["parameters"]
    rich = params["Resolve_OTIO"][0]["Parameters"][0]
    rich["Title HTML"] = '<span style="font-size:40pt">A &amp; B<br/>第二行</span>'
    assert loads_nle(json.dumps(root)).cues[0].text == "A & B\n第二行"
    params["text"] = "不同的编辑"
    with pytest.raises(ValueError, match="不同内容"):
        loads_nle(json.dumps(root))


_VSE_EDIT = """
import bpy
from pathlib import Path
root = Path(__file__).parent
assert bpy.ops.wm.otio_import(filepath=str(root / 'in.otio')) == {'FINISHED'}
scene = next(s for s in bpy.data.scenes if s.sequence_editor and len(s.sequence_editor.strips))
bpy.context.workspace.sequencer_scene = scene
seq = scene.sequence_editor
n = round(scene.render.fps / scene.render.fps_base)
assert sorted(s.text for s in seq.strips if s.type == 'TEXT') == sorted(['第1段', 'Part one', '再见', 'Bye'])
for kind in ('MOVIE', 'SOUND'):
    victim = next(s for s in seq.strips if s.type == kind and s.left_handle == n)
    assert victim.right_handle == 2 * n
    seq.strips.remove(victim)
next(s for s in seq.strips if s.type == 'TEXT' and s.text == '再见').text = '外部改字'
for resolve, filename in ((False, 'edited.otio'), (True, 'resolve.otio')):
    assert bpy.ops.wm.otio_export(filepath=str(root / filename), use_resolve_metadata=resolve) == {'FINISHED'}
"""


@pytest.mark.skipif(not os.environ.get("TWOBYTE_W14_BLENDER"), reason="Opt-in isolated external Blender 5.3 VSE")
@pytest.mark.parametrize("fps,rate", RATES)
def test_external_vse_real_cut_and_text_edit(tmp_path, fps, rate):
    from twobyteasr.system.processes import hidden_subprocess_kwargs

    movie = tmp_path / "W14 温度 %20.mp4"
    n = round(rate)
    ms = round(1000 * n / rate)
    subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=s=320x180:r={rate}:d=7", "-f", "lavfi", "-i", "sine=frequency=440:duration=7",
                    "-c:v", "libx264", "-threads", "2", "-c:a", "aac", movie],
                   check=True, timeout=20, **hidden_subprocess_kwargs())
    p = SubtitleProject(
        StudioMedia(str(movie), duration_ms=7000, width=320, height=180),
        render_settings=dict(fps=fps, _cue_domain="timeline"),
        cues=[StudioCue("a1", 200, 800, "第1段", "H"), StudioCue("a2", 2170, 2800, "再见", "G")],
        speakers=[StudioSpeaker("H", "播主", color="#DE4422"), StudioSpeaker("G", "嘉宾", color="#AB00CF")],
        generation_metadata={"translations": {"a1": "Part one", "a2": "Bye"}, "language": {"code": "zh"}},
        studio_state={"speaker_roles": {"manual": {"H": "main", "G": "secondary"}},
                      "chapter_bar": {"enabled": True, "chapters": [
                          dict(id="sec", title="新章节", start_ms=0, end_ms=3*ms)]}})
    p.validate()
    asset = p.media_pool[0]
    asset.video_metadata.update(fps=float(rate))
    p.video_tracks[0].clips = [VideoClip(f"clip{i}", asset.asset_id, k*ms, (k+speed)*ms, i*ms, (i+1)*ms, speed)
                               for i, (k, speed) in enumerate([(0, 1), (2, 1), (4, 2)])]
    p.validate()
    sequence_of(p).markers = [TimelineMarker("mark", 2300, "one-cut")]
    export_nle(p, tmp_path / "in.otio")
    check = tmp_path / "edit.py"
    check.write_text(_VSE_EDIT, encoding="utf-8")
    env = dict(os.environ)
    for key in ("BLENDER_USER_RESOURCES", "BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_DATAFILES",
                "BLENDER_USER_EXTENSIONS", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_CACHE_HOME"):
        (tmp_path / key).mkdir()
        env[key] = str(tmp_path / key)
    run = subprocess.run([env["TWOBYTE_W14_BLENDER"], "--background", "--factory-startup", "--disable-autoexec",
                          "--offline-mode", "--threads", "2", "--python-exit-code", "5", "--python", check],
                         cwd=tmp_path, env=env, capture_output=True, timeout=90, **hidden_subprocess_kwargs())
    assert run.returncode == 0, (run.stdout[-1500:], run.stderr[-1500:])
    for label in ("edited", "resolve"):
        out = tmp_path / f"{label}.2byteproj"
        if label == "resolve":
            with pytest.warns(UserWarning, match="Resolve"):
                import_nle(tmp_path / "resolve.otio", out)
        else:
            import_nle(tmp_path / "edited.otio", out)
        q = load_project(out)
        assert Path(q.media.path).samefile(movie)
        assert timeline_from_project(q).fps == rate
        assert len(q.video_tracks) == len(q.audio_tracks) == 1
        for track in q.video_tracks + q.audio_tracks:
            assert [(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, c.playback_rate)
                    for c in track.clips] == [(0, ms, 0, ms, 1), (2*ms, 3*ms, 4*ms, 6*ms, 2)]
        assert [(c.id, c.speaker_id, c.text, c.start_ms, c.end_ms) for c in q.cues] == [
            ("a1", "H", "第1段", 200, 800), ("a2", "G", "外部改字", 2170, 2800)]
        assert q.generation_metadata["translations"] == p.generation_metadata["translations"]
        assert q.speakers == p.speakers
        assert sequence_of(q).markers == sequence_of(p).markers
        assert q.studio_state["chapter_bar"] == p.studio_state["chapter_bar"]


def test_cli_reopens_legacy_without_site_packages(tmp_path):
    from twobyteasr.system.processes import hidden_subprocess_kwargs

    source = save_project(example(), tmp_path / "in.2byteproj")
    path = tmp_path / "sub" / "edit.fcpxml"
    target = tmp_path / "back.2byteproj"
    for module, args in [("exports.nle_exchange", [source, path, "--fps", "30000/1001"]),
                         ("projects.nle_import", [path, target])]:
        result = subprocess.run([sys.executable, "-S", "-X", "utf8", "-m", "twobyteasr." + module, *args],
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=30,
                                **hidden_subprocess_kwargs())
        assert result.returncode == 0, result.stderr
    assert _values(load_project(target), Fraction(30000, 1001)) == _values(load_project(source), Fraction(30000, 1001))


def test_unvalidated_legacy_source_gets_identity_cut_without_mutating_input():
    p = SubtitleProject(StudioMedia(SOURCE, duration_ms=5000))
    q = loads_nle(dumps_nle(p, "otio"))
    assert not p.video_tracks and not p.audio_tracks and not p.media_pool and not p.edit_sequence
    assert q.video_tracks[0].clips[0].timeline_out_ms == 5000


@pytest.mark.parametrize("fmt", FORMATS)
def test_external_stream_selection_becomes_independent_and_survives_validation(tmp_path, fmt):
    raw = dumps_nle(example(), fmt)
    if fmt == "otio":
        root = json.loads(raw)
        track = next(t for t in root["tracks"]["children"] if t["name"] == "A4")
        track["children"][1]["metadata"]["blender"]["strip"]["stream_index"] = 0
        raw = json.dumps(root)
    else:
        root = ET.fromstring(raw)
        if fmt == "xml":
            root.findall("sequence/media/audio/track")[2].findall("clipitem/sourcetrack/trackindex")[1].text = "1"
        else:
            root.findall(".//clip[@lane='-3']/audio")[1].set("srcID", "1")
        raw = ET.tostring(root)
    got = load_project(save_project(loads_nle(raw), tmp_path / "changed.2byteproj"))
    follower = next(t for t in got.audio_tracks if t.id == "A4")
    assert [c.stream_index for c in follower.clips] == [1, 0, 1]
    assert follower.stream_ordinal == -1
    assert len(got.audio_tracks) == 3


@pytest.mark.parametrize("fmt", ("xml", "otio"))
def test_external_layer_order_wins_over_old_z_index(fmt):
    p = example()
    p.video_tracks[1].z_index = 9
    raw = dumps_nle(p, fmt)
    assert loads_nle(raw).video_tracks[1].z_index == 9
    if fmt == "otio":
        doc = json.loads(raw)
        tracks = doc["tracks"]["children"]
        tracks[:2] = reversed(tracks[:2])
        raw = json.dumps(doc)
    else:
        doc = ET.fromstring(raw)
        media = doc.find("sequence/media/video")
        first, second = media.findall("track")[:2]
        media.remove(second)
        media.insert(list(media).index(first), second)
        raw = ET.tostring(doc)
    got = loads_nle(raw)
    assert [lane.meta["id"] for lane in timeline_from_project(got).lanes
            if lane.kind == "video"] == ["V2", "V1"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_surviving_clip_notes_keep_language_speaker_and_role_after_header_loss(fmt):
    p = example()
    raw = dumps_nle(p, fmt)
    if fmt == "otio":
        doc = json.loads(raw)
        doc["metadata"] = {}
        for t in doc["tracks"]["children"]:
            t["metadata"] = {}
        raw = json.dumps(doc)
    else:
        doc = ET.fromstring(raw)
        seq = doc.find(".//sequence")
        seq.remove(seq.find("metadata" if fmt == "fcpxml" else "comments"))
        raw = ET.tostring(doc)
    got = loads_nle(raw)
    assert [c.text for c in got.cues] == [c.text for c in p.cues]
    assert got.generation_metadata["translations"] == p.generation_metadata["translations"]
    assert [(s.id, s.name, s.color) for s in got.speakers] == [(s.id, s.name, s.color) for s in p.speakers]
    assert got.studio_state["speaker_roles"]["manual"] == p.studio_state["speaker_roles"]["manual"]
