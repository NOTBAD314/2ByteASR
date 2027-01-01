"""Real encode/decode, deterministic OCR replay and optional offline Windows OCR."""
from dataclasses import replace
from pathlib import Path

from PIL import Image, ImageChops, ImageStat
import pytest

from tests.test_w11_multimodal_context import encode, make_clip, scene
from twobyteasr.glossary import scheme_glossary
from twobyteasr.glossary.terminology import snapshot_from_pairs
from twobyteasr.projects.series_store import SeriesStore
from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.recognition import visual_ocr
from twobyteasr.recognition.visual_glossary_bridge import (
    VisualGlossary, VisualTerm, analyze_project, analyze_with_glossary,
)


class Replay:
    """Use the *decoded* sign's nearest template, not the call count or file name."""
    def __init__(self):
        self.templates = [(scene("#163C70", "装备：月影剑", bar=True),
                           (visual_ocr.OcrLine("装 备 ： 月 影 剑", .95), visual_ocr.OcrLine("角色：噪声", .34))),
                          (scene("#b53525", "地点：白雪港"), (visual_ocr.OcrLine("地点：白雪港"),))]
        self.seen = []
        self.closed = False

    def recognize(self, path, cancel):
        assert not cancel.is_set()
        assert path not in self.seen
        self.seen.append(path)
        with Image.open(path) as image:
            for template, lines in self.templates:
                diff = ImageChops.difference(image, template).crop((40, 34, 390, 105))
                if max(ImageStat.Stat(diff).mean) < 8:
                    return lines
        return ()

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")


@pytest.fixture()
def source(tmp_path):
    return make_clip(tmp_path/"测试.mp4")


def test_picture_words_are_local_and_only_a_preview(source, tmp_path):
    ocr, feeds = Replay(), []
    context, glossary = analyze_with_glossary(source, backend=ocr, scratch=tmp_path, on_terms=feeds.append)
    assert context.cuts_ms == (1000, 2000)
    assert ocr.closed and len(ocr.seen) == glossary.ocr_calls == 4 < len(context.keyframes)
    assert all(not file.exists() for file in ocr.seen)
    assert [(t.text, t.start_ms, t.end_ms, t.category) for t in glossary.terms] == [
        ("月影剑", 400, 1000, "装备"), ("白雪港", 1000, 2000, "地点")]
    assert [g.terms[0].text for g in feeds][:2] == ["月影剑", "白雪港"]
    text = "拿到月影箭了"
    row = glossary.for_caption(600, 1000, text)
    assert row.resolution.text == "拿到月影剑了"
    assert row.resolution.hits[0].library_ids == ("visual:preview",)
    assert "白雪港" not in row.prompt and "月影剑" in row.prompt and text in row.prompt
    assert glossary.for_caption(0, 400, text).prompt == ""
    assert glossary.for_caption(1000, 1600, text).resolution.text == text
    assert glossary.for_caption(2000, 3000, text).prompt == ""
    assert glossary.for_caption(400, 700, text, protected=True).resolution.text == text
    assert not glossary.for_caption(400, 700, text+text).resolution.hits
    snapshot = snapshot_from_pairs([("月影箭", "月影鉴")])
    assert glossary.for_caption(400, 700, text, snapshot=snapshot).resolution.text == "拿到月影鉴了"
    assert snapshot.canonical_terms == ("月影鉴",)
    library = snapshot.libraries[0]
    disabled = replace(library.terms[0], correction_enabled=False)
    snapshot = replace(snapshot, libraries=(replace(library, terms=(disabled,)),))
    assert glossary.for_caption(400, 700, text, snapshot=snapshot).resolution.text == text


def test_visual_alias_collision_and_overlapping_intervals():
    terms = [VisualTerm("月影剑", 50, 900, .91, "装备"), VisualTerm("月影鉴", 60, 240, .9, "道具"),
             VisualTerm("白雪港", 150, 400, .98, "地点")]
    glossary = VisualGlossary(tuple(terms))
    row = glossary.for_caption(120, 160, "月影箭")
    assert len(row.terms) == 3 and row.resolution.conflicts and row.resolution.text == "月影箭"
    assert glossary.for_caption(240, 270, "月影箭").resolution.text == "月影剑"
    assert glossary.for_caption(430, 440, "月影箭").terms == (terms[0],)
    with pytest.raises(ValueError):
        glossary.for_caption(200, 200, "")


def test_explicit_add_is_series_only_and_does_not_learn_an_asr_alias(source, tmp_path, monkeypatch):
    import subtitle_core as legacy
    path = tmp_path/"glossary"/"terms.json"
    monkeypatch.setattr(legacy, "LEARNED_TERMS_PATH", str(path))
    store = SeriesStore(tmp_path/"series")
    own = scheme_glossary.create_library("直播专名")
    shared = legacy.create_learned_content("公共词汇", "game", create_new=True)
    series = store.create("直播", glossary_ids=[own, shared])
    before = path.read_bytes()
    _, glossary = analyze_with_glossary(source, backend=Replay(), scratch=tmp_path)
    term = glossary.terms[0]

    def accept(item=term, **kwargs):
        return glossary.accept(item, series.id, store=store, **kwargs)

    with pytest.raises(ValueError):
        accept(confirmed=False)
    with pytest.raises(ValueError):
        accept(replace(term, text="伪造"), confirmed=True)
    with pytest.raises(ValueError):
        accept(confirmed=True, expected_library_id=shared)
    assert path.read_bytes() == before
    assert accept(confirmed=True, expected_library_id=own)
    saved = path.read_bytes()
    assert not accept(confirmed=True)
    assert path.read_bytes() == saved
    assert [(m["from"], m["to"]) for m in legacy.learned_mappings_for_game(own)] == [("月影剑", "月影剑")]
    assert not legacy.learned_mappings_for_game(shared)
    series.glossary_ids = [shared]
    store.save(series)
    with pytest.raises(ValueError):
        accept(glossary.terms[1], confirmed=True)
    assert path.read_bytes() == saved


def edited_project(path):
    project = SubtitleProject(media=StudioMedia(str(path), duration_ms=3000))
    project.media_pool = [MediaAsset("file", str(path), duration_ms=3000)]
    project.video_tracks = [
        VideoTrack("main", "主画面", clips=[VideoClip("fast", "file", 400, 1000, 0, 300, 2),
                                         VideoClip("normal", "file", 1000, 2000, 500, 1500),
                                         VideoClip("again", "file", 400, 1000, 1500, 2100)]),
        VideoTrack("above", "上层", z_index=1, clips=[VideoClip("hide", "file", 2000, 2200, 700, 900)])]
    return project


def test_project_time_speed_top_layer_gaps_repeats_and_real_frame_callback(source, tmp_path):
    project = edited_project(source)
    captured = []
    ctx, glossary = analyze_project(project, ocr=True, backend=Replay(), scratch=tmp_path,
                                    on_keyframe=lambda info, frame: captured.append(info))
    assert ctx.duration_ms == 2100 and ctx.cuts_ms == (700, 900, 1500)
    assert not ctx.failed_clips
    assert tuple(captured) == ctx.keyframes
    assert [(k.at_ms, k.source_ms) for k in captured] == [
        (0, 400), (500, 1000), (700, 2000), (900, 1400), (1500, 400)]
    assert [(t.clip_id, t.start_ms, t.end_ms) for t in glossary.terms] == [
        ("main/fast", 0, 300), ("main/normal", 500, 700),
        ("main/normal", 900, 1500), ("main/again", 1500, 2100)]
    assert not glossary.for_caption(300, 500, "月影箭").terms
    assert not glossary.for_caption(700, 900, "白雪港").terms
    ctx, glossary = analyze_project(project, start_ms=80, end_ms=200)
    assert glossary.status == "off" and not glossary.terms
    assert ctx.keyframes[0].source_ms == 560 and ctx.keyframes[0].at_ms == 80


def test_missing_overlay_and_empty_project_never_revert_to_hidden_video(source):
    project = edited_project(source)
    project.media_pool.append(MediaAsset("gone", str(source.with_name("gone.mp4")), offline=True))
    project.video_tracks[1].clips[0].asset_id = "gone"
    ctx, _ = analyze_project(project, start_ms=700, end_ms=900)
    assert not ctx.keyframes
    project.media_pool[-1].offline = False
    ctx, _ = analyze_project(project, start_ms=700, end_ms=900)
    assert not ctx.keyframes and ctx.failed_clips == ("above/hide",)
    for track in project.video_tracks:
        track.clips.clear()
    assert analyze_project(project)[0].frame_count == 0


def test_unavailable_backend_keeps_visual_metrics_and_cancel_closes_worker(source, tmp_path):
    class Missing(Replay):
        def recognize(self, path, cancel):
            raise visual_ocr.BackendUnavailable()
    backend = Missing()
    context, glossary = analyze_with_glossary(source, backend=backend, scratch=tmp_path)
    assert backend.closed and glossary.status == "unavailable" and not glossary.terms
    assert context.cuts_ms == (1000, 2000)
    backend = Replay()
    with pytest.raises(InterruptedError):
        analyze_project(edited_project(source), ocr=True, backend=backend, scratch=tmp_path,
                        cancelled=lambda: bool(backend.seen))
    assert backend.closed and all(not path.exists() for path in backend.seen)


@pytest.mark.skipif(not Path("C:/Windows/Fonts/msyh.ttc").is_file(), reason="Requires Chinese Windows font")
def test_real_offline_windows_ocr_when_available(source, tmp_path):
    backend = visual_ocr.WinRTOcr()
    _, glossary = analyze_with_glossary(source, backend=backend, scratch=tmp_path)
    if not any(code.lower().startswith("zh") for code in backend.languages):
        pytest.skip("No Windows Chinese OCR language pack")
    assert glossary.status == "ok"
    assert [term.text for term in glossary.terms if term.category != "其他"] == ["月影剑", "白雪港"]
    assert glossary.for_caption(420, 900, "月影箭").resolution.text == "月影剑"
    assert not list(tmp_path.glob("local-ocr-*"))


@pytest.mark.parametrize("disabled", ("0", "true", "1 ", None))
def test_disabled_entry_cannot_scan_or_save(monkeypatch, disabled):
    if disabled is None:
        monkeypatch.delenv("TWOBYTEASR_ASR_NEXTGEN")
    else:
        monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", disabled)
    context, glossary = analyze_project(object(), ocr=True, backend=object())
    assert glossary.status == "off" and not context.pts_ms
    with pytest.raises(PermissionError):
        glossary.accept(None, "", confirmed=True)


@pytest.mark.parametrize("error", (OSError, ValueError, RuntimeError))
def test_worker_errors_must_not_change_edit_timing_or_abort_other_clips(source, tmp_path, error):
    class Broken(Replay):
        def recognize(self, path, cancel):
            self.seen.append(path)
            raise error("worker failure")
    project = edited_project(source)
    reference, _ = analyze_project(project)
    backend = Broken()
    actual, glossary = analyze_project(project, ocr=True, backend=backend, scratch=tmp_path)
    assert actual == reference
    assert glossary.status == "unavailable" and not glossary.terms
    assert backend.closed and len(backend.seen) == 1


def test_no_writable_scratch_and_consumer_errors_are_distinct(source):
    project = edited_project(source)
    reference, _ = analyze_project(project)
    actual, glossary = analyze_project(project, ocr=True, backend=Replay(), scratch=source)
    assert actual == reference and glossary.status == "unavailable"

    def broken_callback(info, frame):
        raise ValueError("not a media error")
    with pytest.raises(RuntimeError, match="callback"):
        analyze_project(project, on_keyframe=broken_callback)


def test_flash_words_never_reach_incremental_or_final_evidence(tmp_path):
    plain, title = scene("#128326"), scene("#b53525", "地点：白雪港")
    source = encode(tmp_path/"flash.mkv", [plain]*12 + [title]*3 + [plain]*12)
    events = []
    context, result = analyze_with_glossary(source, backend=Replay(), scratch=tmp_path, keyframe_ms=40,
                                            on_terms=events.append)
    assert context.flashes == ((480, 600),)
    assert not result.terms and not events


def test_repeated_frame_keeps_one_occurrence_and_incremental_windows(tmp_path):
    image = scene("#b53525", "地点：白雪港")
    source = encode(tmp_path/"still.mkv", [image]*50)
    events = []
    _, glossary = analyze_with_glossary(source, scratch=tmp_path, backend=Replay(),
                                        keyframe_ms=400, on_terms=events.append)
    assert glossary.ocr_calls == 1
    assert [(t.start_ms, t.end_ms) for t in glossary.terms] == [(0, 2000)]
    assert [(e.terms[0].start_ms, e.terms[0].end_ms) for e in events] == [
        (0, 400), (400, 800), (800, 1200), (1200, 1600), (1600, 2000)]

    class Weak(Replay):
        def recognize(self, path, cancel):
            return (visual_ocr.OcrLine("白雪港", .99),)
    _, weak = analyze_with_glossary(source, scratch=tmp_path, backend=Weak(), keyframe_ms=400)
    assert not weak.terms


def test_auto_can_fall_back_to_local_windows_worker(source, tmp_path, monkeypatch):
    class Rapid(Replay):
        def recognize(self, path, cancel):
            raise visual_ocr.BackendUnavailable()
    rapid, windows = Rapid(), Replay()
    monkeypatch.setattr(visual_ocr, "RapidOcr", Rapid)
    monkeypatch.setattr(visual_ocr, "select_backend", lambda: rapid)
    monkeypatch.setattr(visual_ocr, "WinRTOcr", lambda: windows)
    ctx, glossary = analyze_with_glossary(source, scratch=tmp_path)
    assert ctx.cuts_ms == (1000, 2000)
    assert glossary.status == "ok" and len(glossary.terms) == 2
    assert rapid.closed and windows.closed


def test_script_private_short_cache_and_disabled_terms_never_enter_prompts(monkeypatch):
    from twobyteasr.glossary import literal_automaton
    from twobyteasr.recognition import visual_context, visual_glossary_bridge as bridge

    glossary = VisualGlossary((VisualTerm("银月剑", 100, 1000, .91, "装备"),
                               VisualTerm("白雪港", 600, 900, .94, "地点")))
    snapshot = snapshot_from_pairs([("月之门", "月之门")])
    made = []
    resolver = bridge._PreviewResolver

    def build(*args, **kwargs):
        made.append(1)
        return resolver(*args, **kwargs)

    monkeypatch.setattr(bridge, "_PreviewResolver", build)
    global_before = literal_automaton.compiled.cache_info()
    syllables_before = visual_context._syllables.cache_info()
    for i in range(10):
        reply = glossary.for_caption(150+i, 320, "這把銀月箭很好", snapshot=snapshot, script="zh-Hant")
        assert reply.resolution.text == "這把銀月劍很好"
        assert reply.resolution.hits[0].reason == "visual_suggestion"
    assert len(made) == 1
    assert glossary.for_caption(200, 300, "银月箭", snapshot=snapshot).resolution.text == "银月剑"
    assert len(made) == 2  # Another script must not reuse Traditional output.
    assert not glossary.for_caption(200, 300, "無關", snapshot=snapshot).resolution.hits
    assert len(made) == 3  # Different aliases, even for the same picture.
    other_scan = VisualGlossary(glossary.terms)
    other_scan.for_caption(250, 300, "银月箭", snapshot=snapshot)
    assert len(made) == 4
    assert global_before == literal_automaton.compiled.cache_info()
    assert syllables_before == visual_context._syllables.cache_info()

    forbidden = snapshot_from_pairs([("銀月箭", "銀月劍")])
    library = forbidden.libraries[0]
    disabled = replace(library.terms[0], correction_enabled=False)
    frozen = replace(forbidden, libraries=(replace(library, terms=(disabled,)),))
    hidden = glossary.for_caption(200, 300, "銀月箭", snapshot=frozen, script="zh-Hant")
    assert not hidden.terms and not hidden.prompt and hidden.resolution.text == "銀月箭"
    mixed = glossary.for_caption(610, 840, "目的地", snapshot=frozen)
    assert mixed.terms == (glossary.terms[1],) and "白雪港" in mixed.prompt
    assert "银月剑" not in mixed.prompt

@pytest.mark.parametrize("result,expected", [("获得：星辉石", ["星辉石"]), ("获得：星尘石", []), ("星辉石", [])])
def test_small_label_scaled_read_requires_the_same_name_and_a_real_label(tmp_path, result, expected):
    source = encode(tmp_path / "small.mp4", [scene("#23715a", "获得：星辉石", bar=True)] * 45)
    sizes = []

    class Small(Replay):
        def recognize(self, path, cancel):
            with Image.open(path) as picture:
                sizes.append(picture.width)
            return (visual_ocr.OcrLine("狄 得 · 星 辉 石" if sizes[-1] == 640 else result),)

    backend = Small()
    _, glossary = analyze_with_glossary(source, backend=backend)
    assert sizes == [640, 960] and backend.closed
    assert [t.text for t in glossary.terms] == expected
