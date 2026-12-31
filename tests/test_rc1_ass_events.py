"""Pre-collision preview reuse must be byte-identical to a fresh compile."""
from dataclasses import replace
from fractions import Fraction

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore, freeze_json
from twobyteasr.rendering.ass_compile_actor import AssCompileActor
from twobyteasr.rendering.ass_compiler import compile_ass_revision
from twobyteasr.rendering.ass_preview_events import PreviewEvents


def revision():
    doc = SubtitleProject(
        media=StudioMedia("fixture.mp4", duration_ms=9000),
        speakers=[StudioSpeaker("S00", name="旧名字"), StudioSpeaker("S01", name="另一位")],
        cues=[StudioCue(f"id{i}", i*1000, i*1000+985, f"原文{i}") for i in range(5)],
    )
    doc.validate()
    return replace(StudioRevisionStore(doc).render, timeline_cues=None)


def compare(cache, rev):
    result = compile_ass_revision(rev, preview_events=cache)
    assert result == compile_ass_revision(rev)
    return result


def test_same_id_text_split_delete_reorder_batch_ripple_and_undo():
    cache = PreviewEvents()
    rev = revision()
    original = compare(cache, rev)
    a, b, c, d, e = rev.cues
    changed = replace(b, text=r"编辑{\pos(3,5)}")
    edited = replace(rev, cues=(a, changed, c, d, e))
    assert compare(cache, edited) != original
    assert cache.reused == 4
    left = replace(changed, end_ms=1497)
    right = replace(changed, id="new", start_ms=1497, text="后半")
    compare(cache, replace(rev, cues=(a, left, right, c, d, e)))
    assert cache.reused == 4
    compare(cache, replace(rev, cues=(e, a, right, d)))
    assert cache.reused == 4
    compare(cache, replace(rev, cues=(a, d.with_interval(1500, 2485), e.with_interval(2500, 3485))))
    assert cache.reused == 1
    assert compare(cache, rev) == original
    assert cache.reused == 1


@pytest.mark.parametrize("mode", ["translation", "bilingual"])
def test_display_language_and_speaker_changes(mode):
    cache = PreviewEvents()
    rev = replace(revision(), studio_state=freeze_json({"bilingual": {"mode": mode},
                                                       "show_speaker_names": True}),
                  generation_metadata=freeze_json({"translations": {"id0": "one", "id1": "two"}}))
    assert "one" in compare(cache, rev)
    update = replace(rev, generation_metadata=freeze_json({"translations": {"id0": "three", "id1": "two"}}))
    assert "three" in compare(cache, update)
    assert cache.reused > 0
    speakers = tuple(replace(s, name="新名字") for s in update.speakers)
    compare(cache, replace(update, speakers=speakers))
    assert cache.reused == 0


def test_global_style_effect_timing_and_local_changes():
    cache = PreviewEvents()
    rev = revision()
    a, b, *tail = rev.cues
    effects = freeze_json({"slide": {"entry": {"type": "slide", "duration": 220}}})
    rev = replace(rev, effects=effects, cues=(replace(a, effect_id="slide"), b, *tail))
    assert r"\move" in compare(cache, rev)
    local = replace(b, appearance_override=freeze_json({"primary_color": "#00FFCC", "font_size": 70.0}),
                    transform=freeze_json({"caption_opacity": .7}))
    changed = replace(rev, cues=(rev.cues[0], local, *tail))
    compare(cache, changed)
    assert cache.reused == 4
    styles = tuple(replace(style, font_family="Arial", font_size=90, outline_width=5, shadow=3)
                   for style in rev.styles)
    for update in (dict(styles=styles), dict(frame_rate=Fraction(30000, 1001)),
                   dict(effects=freeze_json({"slide": {"entry": {"type": "fade"}}})),
                   dict(play_res_y=720), dict(word_animations=freeze_json({"id0": {}}))):
        changed = replace(changed, **update)
        compare(cache, changed)
        assert cache.reused == 0
    compare(cache, changed)
    assert cache.reused == 0


def test_reused_neighbour_reflows_after_overlap_is_removed():
    cache = PreviewEvents()
    rev = revision()
    a, b = rev.cues[:2]
    b = replace(b, speaker_id="S01")
    overlap = replace(rev, cues=(replace(a, end_ms=1800), b))
    stacked = compare(cache, overlap)
    single = compare(cache, replace(rev, cues=(b,)))
    assert cache.reused == 1
    assert stacked.split("; CollisionCue=id1")[-1] != single.split("; CollisionCue=id1")[-1]


def test_real_worker_restarts_from_scratch_after_losing_the_cache():
    ready, failed = [], []
    actor = AssCompileActor(ready.append, lambda *error: failed.append(error))
    rev = revision()
    try:
        for generation in range(1, 4):
            if generation == 3:
                worker = actor._process
                worker.terminate()
                worker.join(2)
                assert not worker.is_alive()
            current = replace(rev, visual_revision=generation,
                              cues=(replace(rev.cues[0], text=f"编辑{generation}"), *rev.cues[1:]))
            actor.submit(generation, current)
            assert actor.wait_idle(5) and not failed, failed
            assert ready[-1].generation == generation
            assert ready[-1].content == compile_ass_revision(current)
        assert actor.restart_count == 1
        assert [row["reused_events"] for row in actor.telemetry()] == [0, 4, 0]
    finally:
        actor.close()
