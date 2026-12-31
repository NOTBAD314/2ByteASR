"""Production ASS transport: detached snapshots, ordered deltas and recovery."""
from dataclasses import replace
from multiprocessing.reduction import ForkingPickler
from threading import Event

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore, freeze_json, preview_render_revision
from twobyteasr.rendering import ass_preview_wire as wire
from twobyteasr.rendering.ass_compile_actor import AssCompileActor
from twobyteasr.rendering.ass_compiler import compile_ass, compile_ass_revision


def project():
    doc = SubtitleProject(
        media=StudioMedia("fixture.mp4", duration_ms=15000),
        cues=[StudioCue(f"cue-{i}", 1000*i, 1000*i+900, f"第{i}句") for i in range(12)],
    )
    doc.validate()
    return doc


def roundtrip(packet):
    return ForkingPickler.loads(ForkingPickler.dumps(packet))


def test_delta_preserves_cut_timing_reorder_translation_visibility_style_and_undo():
    doc = project()
    revision = StudioRevisionStore(doc).render
    previous = wire.inputs(revision)
    received = roundtrip(wire.snapshot(previous))
    assert compile_ass_revision(received) == compile_ass(doc)
    a, b, c, *rest = revision.cues
    changed = replace(
        revision,
        cues=(replace(b, end_ms=1400), replace(b, id="new", start_ms=1400, text="切开"),
              replace(a, text="变更"), *(row.with_interval(row.start_ms-700, row.end_ms-700) for row in rest)),
        timeline_cues=None, visual_revision=2, mapping_revision=2,
        studio_state=freeze_json({"bilingual": {"mode": "bilingual"}, "show_speaker_names": True}),
        generation_metadata=freeze_json({"translations": {a.id: "Hello", b.id: "World"}}),
    )
    moved = replace(changed, styles=tuple(replace(style, font_size=87) for style in changed.styles),
                    generation_metadata=freeze_json({"translations": {a.id: "Goodbye"}}))
    hidden = replace(moved, studio_state=freeze_json({"subtitle_track_visibility": {"speaker:"+b.speaker_id: False}}))
    for serial, current in enumerate((changed, moved, hidden, revision, changed, revision)):
        new = wire.inputs(current)
        patch = roundtrip(wire.delta(serial, previous, new))
        if current is changed:
            assert (3, 12, -700) in patch.chunks
        with pytest.raises(ValueError):
            patch.apply(serial+1, received)
        received = patch.apply(serial, received)
        assert received == wire.snapshot(new)
        assert compile_ass_revision(received) == compile_ass_revision(current)
        previous = new


def test_payload_size_tracks_edit_not_recognition_archive_or_translation_bank():
    doc = project()
    proof = "PROOF_ONLY" * 4000
    doc.cues[0].transform["display_timing_receipt"] = {"acoustic_word_spans": {"words": [proof]}}
    doc.studio_state["review_risks"] = {"receipts": proof}
    doc.generation_metadata["translations"] = {f"cue-{i}": "unchanged" * 1000 for i in range(1, 100)}
    revision = StudioRevisionStore(doc).render
    previous = wire.inputs(revision)
    snapshot = wire.snapshot(previous)
    assert b"PROOF_ONLY" not in bytes(ForkingPickler.dumps(snapshot))
    assert compile_ass_revision(roundtrip(snapshot)) == compile_ass_revision(revision)
    doc.generation_metadata["translations"]["cue-3"] = "Hi"
    doc.cues[0].text = "改字"
    new = wire.inputs(StudioRevisionStore(doc).render)
    packet = wire.delta(1, previous, new)
    assert len(ForkingPickler.dumps(packet)) < 2048
    assert roundtrip(packet).apply(1, snapshot) == wire.snapshot(new)
    assert doc.cues[0].transform["display_timing_receipt"]["acoustic_word_spans"]["words"] == [proof]


@pytest.mark.parametrize("before,after", [
    ("", ""), ("头", ""), ("", "🙂"), ("a", "长" * 700), ("长" * 700, "a"),
    ("头" * 20000 + "A" + "尾" * 21000, "头" * 20000 + "新字幕" + "尾" * 21000),
], ids=["empty", "delete", "insert", "grow", "shrink", "middle"])
def test_output_delta_is_lossless(before, after):
    start, stop, text = wire.output_patch(before, after)
    assert before[:start] + text + before[stop:] == after
    if len(before) > 20000:
        assert text == "新字幕"


def test_process_reuses_baseline_across_cache_hit_and_resyncs_bad_version():
    first = StudioRevisionStore(project()).render
    second = preview_render_revision(first, text_overrides={"cue-2": "新的"})
    third = preview_render_revision(first, text_overrides={"cue-2": "再改"})
    empty = replace(first, cues=())
    ready, failed = [], []
    actor = AssCompileActor(ready.append, lambda *args: failed.append(args))
    try:
        for n, revision in enumerate((first, first, second, third, empty, replace(empty, visual_revision=99)), 1):
            if n == 4:
                actor._base = (-1, actor._base[1])
            actor.submit(n, revision)
            assert actor.wait_idle(5) and not failed, failed
            assert ready[-1].generation == n
            assert ready[-1].content == compile_ass_revision(revision)
        metrics = actor.telemetry()
        assert [m["mode"] for m in metrics] == ["snapshot", "cache", "delta", "snapshot", "delta", "cache"]
        assert metrics[2]["sent_bytes"] < metrics[0]["sent_bytes"]
        assert metrics[2]["received_bytes"] < metrics[0]["received_bytes"]
        assert metrics[1]["sent_bytes"] == metrics[-1]["sent_bytes"] == 0
        assert actor.restart_count == 1
    finally:
        actor.close()


def test_project_invalidation_drops_pending_and_dequeued_replies(monkeypatch):
    revision = StudioRevisionStore(project()).render
    started, resume = Event(), Event()
    results = []
    actor = AssCompileActor(results.append, lambda *args: results.append(args))

    def hold(generation, revision):
        started.set()
        assert resume.wait(3)
        return generation

    monkeypatch.setattr(actor, "_compile", hold)
    try:
        actor.submit(1, revision)
        assert started.wait(2)
        actor.submit(2, revision)
        actor.invalidate_cache()
        resume.set()
        assert actor.wait_idle(3) and not results
        assert [row["status"] for row in actor.telemetry()] == ["stale", "stale"]
    finally:
        resume.set()
        actor.close()


@pytest.mark.parametrize("mode", ["bilingual", "translation"])
def test_translation_eye_matches_export_and_survives_target_only_changes(tmp_path, mode):
    from twobyteasr.exports.export_timeline import write_export_ass
    from twobyteasr.projects.studio_revisions import CaptionField
    from twobyteasr.rendering.caption_playback_cache import materialize_captions
    from twobyteasr.timeline.caption_revision import CaptionRevision

    doc = project()
    doc.studio_state.update(bilingual={"mode": mode},
                            subtitle_track_visibility={"translation:en": False, "translation:zh-Hans": True})
    doc.generation_metadata.update(
        translations={"cue-0": "EnglishHidden"},
        translation_records={"version": 1, "target": "en", "records": {
            "cue-0": {"text": "EnglishHidden", "previous": [{"text": "NEVER_SEND_THIS"}]}}},
    )
    exported = tmp_path / "visible.ass"
    write_export_ass(doc, exported)
    golden = compile_ass(doc)
    assert "EnglishHidden" not in golden
    assert ("第0句" in golden) == (mode == "bilingual")
    assert exported.read_text(encoding="utf-8-sig") == golden
    store = StudioRevisionStore(doc)
    revision = store.render
    assert compile_ass_revision(revision) == golden
    first = wire.inputs(revision)
    packet = ForkingPickler.dumps(wire.snapshot(first))
    assert b"NEVER_SEND_THIS" not in bytes(packet)
    received = ForkingPickler.loads(packet)
    assert compile_ass_revision(received) == golden

    doc.render_settings["_cue_domain"] = "timeline"
    root = CaptionRevision.capture(doc)
    managed = replace(revision, cues=root.tree, generation_metadata=CaptionField(root, "render_metadata"))
    assert compile_ass_revision(roundtrip(wire.snapshot(wire.inputs(managed)))) == golden
    assert root.field("generation_metadata")["translation_records"]["records"]["cue-0"]["previous"]

    # Keep the same text, DTOs and visibility map. Only the active target changes.
    old, _, _ = materialize_captions(revision)
    assert all(row.text != "EnglishHidden" for row in old.project.cues)
    doc.generation_metadata["translation_records"]["target"] = "zh-Hans"
    changed = replace(revision, generation_metadata=store._render_metadata(), visual_revision=2)
    current, _, _ = materialize_captions(changed, old)
    assert any(row.text == "EnglishHidden" for row in current.project.cues)
    restored = roundtrip(wire.delta(1, first, wire.inputs(changed))).apply(1, received)
    assert "EnglishHidden" in compile_ass(doc)
    assert compile_ass_revision(restored) == compile_ass(doc)


def test_narrow_window_keeps_target_without_thawing_record_bank(monkeypatch):
    from twobyteasr.caption_style.subtitle_visibility import translation_key
    from twobyteasr.projects.studio_revisions import CaptionField
    from twobyteasr.rendering.caption_playback_cache import _caption_source_project
    from twobyteasr.rendering.caption_window_revision import for_ids
    from twobyteasr.timeline.caption_revision import CaptionRevision

    doc = project()
    doc.render_settings["_cue_domain"] = "timeline"
    doc.generation_metadata.update(translations={"cue-0": "Hello", "cue-1": "Other"},
                                   translation_records={"target": "en", "records": {}})
    root = CaptionRevision.capture(doc)
    revision = replace(StudioRevisionStore(doc).render, generation_metadata=CaptionField(root, "render_metadata"))
    monkeypatch.setattr(CaptionRevision, "field", lambda *a, **kw: pytest.fail("thawed unrelated fields"))
    source = _caption_source_project(for_ids(revision, root, ("cue-0#tr",)))
    assert source.generation_metadata["translations"] == {"cue-0": "Hello"}
    assert translation_key(source) == "translation:en"
