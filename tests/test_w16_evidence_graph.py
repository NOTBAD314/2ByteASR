"""Occurrence-scoped evidence and read-only arbitration against actual Studio storage."""
from dataclasses import asdict, replace

import numpy as np
import pytest

from twobyteasr.glossary.creator_memory import Choice, CreatorMemory
from twobyteasr.glossary.project_entity_confirmations import confirmation_receipt
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
from twobyteasr.projects.studio_project import project_from_runtime_cues
from twobyteasr.recognition.evidence_graph import build_graph, ConfidenceCalibration, HistoryHit, voice_decision
from twobyteasr.recognition.speaker_vault import SpeakerVault, VoiceMatch, VoiceProfile
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.recognition.visual_glossary_bridge import VisualGlossary, VisualTerm


def movie(tmp_path, *lines):
    cues = [SubtitleCue(i + 1, i, i + 1, text, speaker="A") for i, text in enumerate(lines)]
    project = project_from_runtime_cues(tmp_path / "movie.mkv", cues, initialize_layout=False)
    project.media.duration_ms = len(cues) * 1000
    return project


def library(*entries):
    return GlossarySnapshot((GlossaryLibrary("series", "游戏系列", "42", tuple(entries)),))


WORD = TermEntry("月影剑", ("月影箭",), category="装备", concept_id="sword-42")
FRAME = VisualTerm("月影剑", 0, 1000, .97, "装备")


def test_w11_delivery_and_live_project_graph_are_read_only(tmp_path):
    p = movie(tmp_path, "💡月影箭和月影箭", "还用月影箭", "去白雪港")
    meta = p.generation_metadata
    meta["media_identity"] = {"selection": {"audio_stream": 2}}
    meta["terminology_snapshot"] = library(WORD).to_dict()
    meta["asr_nextgen"] = dict(picture={"terms": [asdict(FRAME)]},
                                voices={"A": {"status": "auto", "key": "host", "score": .98}})
    meta["glossary_review_jobs"] = [confirmation_receipt(p, "月影箭", "月影剑", ["2"])]
    before = p.to_dict()
    graph = build_graph(p, fallback_ids=["3"])
    first, second = graph.for_cue("1")
    assert [(c.start, c.end, c.before, c.after) for c in (first, second)] == [
        (1, 4, "月影箭", "月影剑"), (5, 8, "月影箭", "月影剑")]
    assert first.high_confidence and first.libraries == ("series",)
    assert set(first.reasons) == {"phonetic", "ocr", "glossary", "history", "voice"}
    assert first.voice.key == "host" and first.voice.status == "auto"
    assert first.frames[0].at_ms == 0 and first.frames[0].path == p.media.path
    assert first.original.stream == 2 and first.original.end_ms == 1000
    assert first.history_count == 1
    assert not graph.for_cue("2")[0].frames
    assert graph.related(first) == (second, graph.for_cue("2")[0])
    assert graph.related(replace(first, text="obsolete")) == ()
    assert not graph.for_cue("3")[0].after
    assert p.to_dict() == before


def test_ocr_source_scope_and_repeated_observations_never_vote_twice(tmp_path):
    p = movie(tmp_path, "月影箭", "月影箭")
    visual = VisualGlossary((FRAME,) * 5 + (replace(FRAME, start_ms=1000, end_ms=2000, confidence=.4),))
    graph = build_graph(p, visual=visual, visual_domain="source")
    assert len(graph.cards) == 1
    card, = graph.cards
    assert card.after == "月影剑" and len(card.frames) == 1
    assert not card.high_confidence and card.candidates[0].families == 1
    assert not build_graph(p, visual=visual, visual_domain="source", source_path="other.mkv").cards
    assert not build_graph(p, visual=visual, visual_domain="source",
                           glossary=library(replace(WORD, correction_enabled=False))).cards


def test_live_timeline_ocr_must_be_visible_and_is_mapped_to_source(tmp_path):
    p = movie(tmp_path, "月影箭")
    track = p.video_tracks[0]
    clip = track.clips[0]
    clip.source_in_ms, clip.source_out_ms, clip.timeline_out_ms = 1500, 3500, 1000
    p.media_pool[0].offline = False
    name = f"{track.id}/{clip.id}"
    visual = VisualGlossary((replace(FRAME, start_ms=150, clip_id=name),))
    card, = build_graph(p, visual=visual).cards
    assert card.frames[0].at_ms == 1800
    track.enabled = False
    assert not build_graph(p, visual=visual).cards


def test_conflicts_stay_visible_but_out_of_batch(tmp_path):
    p = movie(tmp_path, "月影箭", "月影箭")
    rules = library(WORD, TermEntry("月影鉴", ("月影箭",), category="道具"))
    graph = build_graph(p, visual=VisualGlossary((FRAME,)), visual_domain="source", glossary=rules)
    card = graph.for_cue("1")[0]
    assert card.after == "月影剑" and card.alternatives == ("月影鉴",)
    assert len(card.candidates) == 2 and card.candidates[0].raw_score > card.candidates[1].raw_score
    assert "conflict" in card.reasons and card.confidence < .5 and not card.high_confidence
    assert graph.related(card) == ()
    assert not graph.for_cue("2")[0].batchable


def test_explicit_confirmations_and_memory_respect_scope_and_opt_out(tmp_path):
    p = movie(tmp_path, "拿起月影箭", "月影箭")
    memory = CreatorMemory(tmp_path)
    memory.set_enabled(True)
    memory.bind_series(p, "本系列")
    for name in ("本系列", "另一系列"):
        item = Choice("correction", "月影箭", "月影剑", "episode", "evt", "series", name)
        memory.record(item, origin="user_edit", decision="remember")
    card, = build_graph(p, memory=memory, cue_ids=["1"]).cards
    assert card.after == "月影剑" and card.history_count == 1 and not card.high_confidence
    memory.set_enabled(False)
    assert not build_graph(p, memory=memory).cards
    p.studio_state["series_binding"] = {"series_id": "game"}
    hit = HistoryHit("月影箭", "月影剑", "episode", "evt", "game")
    other = replace(hit, series="game-2", target="月影鉴")
    jobs = [confirmation_receipt(p, hit.source, hit.target, ["1"])]
    p.generation_metadata["glossary_review_jobs"] = [*jobs, *jobs, dict(jobs[0], source="model"),
                                                    dict(jobs[0], project_id="other", canonical="月影鉴")]
    graph = build_graph(p, history=[hit, hit, other], memory=memory)
    assert graph.for_cue("2")[0].history_count == 2
    assert graph.for_cue("2")[0].alternatives == ()


def test_local_review_receipt_honors_applied_ids(tmp_path):
    p = movie(tmp_path, "月影剑", "月影箭")
    receipt = dict(kind="evidence_proofread", source="user_confirmed", project_id=p.project_id,
                   media_path=p.media.path, canonical="月影剑", applied_cue_ids=["1"],
                   confirmed_occurrences=[{"cue_id": s, "text": "月影箭", "alias": "月影箭"} for s in ("1", "2")])
    p.generation_metadata["glossary_review_jobs"] = [receipt]
    card, = build_graph(p).cards
    assert card.cue_id == "2" and card.history_count == 1
    receipt["media_path"] = "wrong.wav"
    assert not build_graph(p).cards


@pytest.mark.parametrize("protection", ["locked_cue_ids", "locked_speakers", "review_confirmations",
                                         "manual_caption_text", "cue_statuses", "original_text"])
def test_protected_text_is_read_only_and_absent_from_bulk(tmp_path, protection):
    p = movie(tmp_path, "月影箭", "拿着月影箭")
    if protection == "original_text":
        p.cues[1].original_text = "原稿"
    else:
        p.studio_state[protection] = (["A"] if protection == "locked_speakers" else ["2"]
                                      if protection == "locked_cue_ids" else {"2": "done"})
    before = p.to_dict()
    graph = build_graph(p, glossary=library(WORD))
    held = graph.for_cue("2")[0]
    assert held.protected and "protected" in held.reasons and not held.high_confidence
    assert not graph.related(graph.for_cue("1")[0]) and not graph.related(held)
    assert before == p.to_dict()


def test_original_acoustic_model_only_counts_for_exact_source_owner(tmp_path):
    p = movie(tmp_path, "拿起月影箭")
    p.cues[0].evidence_refs = ["segment:1"]
    row = dict(start_ms=0, end_ms=1000, speaker_id="A", text="拿起月影箭",
               qwen_asr_text="拿起月影剑", primary_source="sensevoice")
    p.asr_evidence["segment:1"] = row
    visual = VisualGlossary((FRAME,))

    def card():
        return build_graph(p, visual=visual, visual_domain="source").for_cue("1")[0]

    assert card().high_confidence and card().candidates[0].acoustic_models == ("qwen3-asr",)
    row["speaker_id"] = "B"
    assert not card().high_confidence
    row["speaker_id"] = "A"
    row["start_ms"] = 200
    assert not card().high_confidence
    row["start_ms"] = 0
    row["cue_alignment"] = {}
    assert not card().high_confidence


def test_unmapped_timeline_retains_review_without_guessing_source(tmp_path):
    p = movie(tmp_path, "月影箭")
    p.render_settings["_cue_domain"] = "timeline"
    p.studio_state["caption_timeline"] = {"instances": {"1": {"evidence_clock_spliced": True}}}
    p.generation_metadata["asr_nextgen"] = {"picture": {"terms": [asdict(FRAME)]}}
    card, = build_graph(p, glossary=library(WORD)).cards
    assert not card.original and not card.frames and not card.high_confidence and "unmapped" in card.reasons


def test_unknowns_margin_and_duplicate_voice_assignments(tmp_path, monkeypatch):
    assert voice_decision(.95, .88) == "candidate"
    assert voice_decision(.97, .89) == "candidate"
    assert voice_decision(.97, .85) == "auto"
    assert voice_decision(.80, threshold=.55) == "candidate"
    assert voice_decision(float("nan")) == "unknown"
    assert voice_decision(.96, float("nan")) == "unknown"
    monkeypatch.setenv("TWOBYTEASR_EVIDENCE_PROOFREAD", "1")
    bank = SpeakerVault(tmp_path / "voices.sqlite", margin=.01, candidate_threshold=.20)
    host = VoiceProfile("host", "Host", threshold=.6)
    bank.enroll(host, [[1, 0]])
    assert bank.match([.8, .6]).status == "candidate"
    assert bank.match([.25, 1.]).status == "unknown"
    bank.enroll(VoiceProfile("close", "Close"), [[.95, np.sqrt(1 - .95**2)]])
    assert bank.match([1, 0]).status == "candidate"
    p = movie(tmp_path, "one", "two")
    p.cues[1].speaker_id = "B"
    matches = {s: VoiceMatch("auto", host, .99, 4) for s in ("A", "B")}
    graph = build_graph(p, matches=matches, cue_ids=["1", "2"])
    assert all(c.voice.status == "candidate" for c in graph.cards)
    matches["B"] = VoiceMatch("auto", host, .2, 4)
    assert build_graph(p, matches=matches, cue_ids=["2"]).cards[0].voice.key == ""


def test_calibration_is_monotone_and_cannot_erase_hard_gates(tmp_path):
    calibration = ConfidenceCalibration.fit([(.2, True), (.4, False), (.6, True)] + [(.8, True)] * 32)
    assert calibration.predict(.2) == calibration.predict(.4) < calibration.predict(.6)
    assert calibration.predict(.8) > .95
    with pytest.raises(ValueError):
        ConfidenceCalibration.fit([])
    with pytest.raises(ValueError):
        ConfidenceCalibration.fit([(1.01, False)])
    p = movie(tmp_path, "月影箭")
    card, = build_graph(p, glossary=library(WORD), calibration=calibration).cards
    assert card.confidence < .85 and not card.high_confidence
    graph = build_graph(p, glossary=library(WORD), calibration=calibration, visual_domain="source",
                        visual=VisualGlossary((FRAME,)))
    assert graph.cards[0].high_confidence
    assert graph.cards[0].raw_score != graph.cards[0].confidence


def test_active_listening_warning_uses_exact_current_characters(tmp_path):
    p = movie(tmp_path, "同名同名")
    one = dict(cue_id="1", text="同名同名", span=[2, 4], state="open")
    cards = build_graph(p, listen_items=[one, dict(one, state="done", span=[0, 2]), dict(one, text="old")]).cards
    assert [(c.start, c.end, c.before, c.after) for c in cards] == [(2, 4, "同名", "")]


def test_focus_uses_actual_words_and_no_interpolation(tmp_path):
    p = movie(tmp_path, "拿起月影箭")
    p.cues[0].evidence_refs = ["segment:1"]
    row = dict(start_ms=0, end_ms=1000, speaker_id="A", text="拿起月影箭", primary_source="sensevoice",
               words=[dict(text="拿起", start_ms=40, end_ms=219), dict(text="月影", start_ms=311, end_ms=670),
                      dict(text="箭", start_ms=712, end_ms=873)])
    p.asr_evidence["segment:1"] = row
    card = build_graph(p, glossary=library(WORD)).cards[0]
    assert (card.focus.start_ms, card.focus.end_ms) == (311, 873)
    assert (card.original.start_ms, card.original.end_ms) == (0, 1000)
    row["words"] = [dict(text="拿起月影箭", start_ms=40, end_ms=873)]
    assert build_graph(p, glossary=library(WORD)).cards[0].focus is None


def test_original_spelling_in_picture_conflicts_with_suggestion(tmp_path):
    p = movie(tmp_path, "月影箭")
    visual = VisualGlossary((FRAME, replace(FRAME, text="月影箭")))
    card, = build_graph(p, glossary=library(WORD), visual=visual, visual_domain="source").cards
    assert "conflict" in card.reasons and not card.high_confidence and not card.batchable


def test_old_vault_margin_cannot_promote_ambiguous_name_in_manual_entry(tmp_path, monkeypatch):
    monkeypatch.delenv("TWOBYTEASR_EVIDENCE_PROOFREAD", raising=False)
    bank = SpeakerVault(tmp_path / "voices.sqlite", margin=.02)
    bank.enroll(VoiceProfile("host", "Host"), [[1, 0]])
    bank.enroll(VoiceProfile("close", "Close"), [[.95, np.sqrt(1 - .95**2)]])
    match = bank.match([1, 0])
    assert match.status == "auto"
    card, = build_graph(movie(tmp_path, "Hi"), matches={"A": match}, cue_ids=["1"]).cards
    assert card.voice.status == "candidate"


def test_duplicate_spelling_across_concepts_cannot_form_batch(tmp_path):
    p = movie(tmp_path, "月影箭", "月影箭")
    graph = build_graph(p, glossary=library(WORD, replace(WORD, concept_id="skill-5", category="技能")))
    assert len(graph.cards) == 2
    assert all(not c.batchable and not c.high_confidence and not graph.related(c) for c in graph.cards)


def test_span_history_deduplicates_receipts_not_distinct_approved_hits(tmp_path):
    p = movie(tmp_path, "月影剑月影剑", "月影箭")
    job = dict(kind="evidence_proofread", source="user_confirmed", project_id=p.project_id,
               media_path=p.media.path, canonical="月影剑", applied_cue_ids=["1"],
               confirmed_occurrences=[{"cue_id": "1", "text": "月影箭月影箭", "alias": "月影箭",
                                       "span": [x, x+3]} for x in (0, 1, 3)])
    p.generation_metadata["glossary_review_jobs"] = [job, job]
    assert build_graph(p).cards[0].history_count == 2


def test_cancelled_graph_never_returns_partially_scanned_actions(tmp_path):
    p = movie(tmp_path, "月影箭")
    changes = iter((False, False, True))
    with pytest.raises(InterruptedError):
        build_graph(p, glossary=library(WORD), cancelled=lambda: next(changes))
    assert p.cues[0].text == "月影箭"


def test_copied_instance_different_speaker_is_not_a_duet(tmp_path):
    p = movie(tmp_path, "甲", "乙")
    p.render_settings["_cue_domain"] = "timeline"
    track = p.video_tracks[0]
    first = track.clips[0]
    first.source_out_ms = first.timeline_out_ms = 1000
    track.clips.append(replace(first, id="another-use", timeline_in_ms=1000, timeline_out_ms=2000))
    p.cues[1].speaker_id = "B"
    graph = build_graph(p, cue_ids=["1", "2"])
    assert graph.cards[0].original == graph.cards[1].original
    assert graph.cards[0].original is not None and not any(c.overlap for c in graph.cards)
    p.generation_metadata["asr_nextgen"] = dict(overlap_ranges=[[100, 700, "A", "B"]])
    graph = build_graph(p, cue_ids=["1", "2"])
    assert graph.cards[0].overlap == (100, 700, "B")
    assert graph.cards[1].overlap == (100, 700, "A")


def test_home_ordinal_absolute_stream_and_lane_ownership(tmp_path):
    p = movie(tmp_path, "甲", "乙")
    p.cues[1].speaker_id = "B"
    p.cues[1].start_ms = 500
    p.generation_metadata["media_identity"] = dict(path=p.media.path,
                                                   selection={"audio_stream": 1, "audio_stream_index": 3})
    original = build_graph(p, cue_ids=["1"]).cards[0].original
    assert original.home_clock and original.stream == 1 and original.home_stream_index == 3
    p.studio_state["speaker_audio_sources"] = {"A": dict(ordinal=0, stream_index=1, source_path=p.media.path),
                                               "B": dict(ordinal=1, stream_index=3, source_path=p.media.path)}
    first, second = build_graph(p, cue_ids=["1", "2"]).cards
    assert not first.overlap and not second.overlap
    assert first.original.home_clock and first.original.stream == 0 and first.original.home_stream_index == 1
    assert second.original == replace(original, start_ms=500, end_ms=2000)
    p.studio_state["speaker_audio_sources"]["A"]["source_path"] = "another.wav"
    assert build_graph(p, cue_ids=["1"]).cards[0].original is None
    p.studio_state["speaker_audio_sources"].clear()
    p.generation_metadata["media_identity"]["path"] = "another.wav"
    detached = build_graph(p, cue_ids=["1"]).cards[0].original
    assert not detached.home_clock and detached.stream == 0 and detached.home_stream_index is None


@pytest.mark.parametrize("concept", ["", "sword-42"])
def test_equipment_is_not_a_character_even_when_glossary_has_one_concept(tmp_path, concept):
    p = movie(tmp_path, "月影箭", "月影箭", "月影箭")
    supplied = VisualGlossary((FRAME, replace(FRAME, start_ms=1000, end_ms=2000, category="角色"),
                              replace(FRAME, start_ms=2000, end_ms=3000, category="武器")))
    graph = build_graph(p, glossary=library(replace(WORD, concept_id=concept)),
                        visual=supplied, visual_domain="source")
    sword, character, weapon = graph.cards
    assert sword.high_confidence and weapon.high_confidence
    assert not character.high_confidence and "conflict" in character.reasons
    assert not graph.related(character) and graph.related(sword) == (weapon,)
    untyped = build_graph(p, glossary=library(replace(WORD, concept_id=concept, category="其他")),
                         visual=supplied, visual_domain="source")
    assert untyped.related(untyped.cards[0]) == (untyped.cards[2],)
    assert not untyped.related(untyped.cards[1])


def _warning(**kwargs):
    item = dict(cue_id="1", text="再来一瓶", span=[3, 4], state="open",
                reason={"code": "suspect_word", "params": {"word": "瓶"}},
                suggestion={"action": "replace", "text": "局"},
                evidence={"sources": ["issue_view"], "others": [{"model": "SenseVoice", "text": "再来一局"}]})
    return {**item, **kwargs}


def test_listening_suggestion_keeps_reason_and_sources_without_authority(tmp_path):
    p = movie(tmp_path, "再来一瓶", "再来一瓶")
    calibration = ConfidenceCalibration.fit([(.0, True)] * 50)
    graph = build_graph(p, listen_items=[_warning(), _warning(cue_id="2")], calibration=calibration)
    assert len(graph.cards) == 2
    card = graph.cards[0]
    assert card.after == "局" and card.before == "瓶" and card.reasons == ("listen",)
    assert card.review_only and not card.entity_id and not card.batchable and not graph.related(card)
    assert card.confidence == 0 and not card.high_confidence
    claim, = card.candidates
    assert claim.families == 0 and "瓶" in claim.listen_reason
    assert claim.listen_sources == ("issue_view", "SenseVoice · 再来一局")
    assert [c.text for c in p.cues] == ["再来一瓶", "再来一瓶"]


def test_listening_never_duplicates_or_hides_stronger_independent_evidence(tmp_path):
    p = movie(tmp_path, "月影箭", "月影箭")
    item = _warning(text="月影箭", span=[0, 3], reason={}, suggestion={"action": "replace", "text": "月影剑"})
    graph = build_graph(p, glossary=library(WORD), listen_items=[item])
    first, second = graph.cards
    assert first.raw_score == second.raw_score and graph.related(first) == (second,)
    assert first.candidates[0].listen_sources and not first.review_only
    conflict = dict(item, suggestion={"action": "replace", "text": "月影鉴"})
    graph = build_graph(p, glossary=library(WORD), listen_items=[conflict])
    assert graph.cards[0].alternatives == ("月影鉴",) and not graph.cards[0].batchable
    assert not graph.cards[0].high_confidence


def test_stale_delete_and_move_listening_drafts_cannot_become_replacements(tmp_path):
    p = movie(tmp_path, "再来一瓶")
    items = [_warning(state="done"), _warning(span=[0, 1]), _warning(text="另一个版本"),
             _warning(suggestion={"action": "remove", "text": "瓶"}),
             _warning(suggestion={"action": "move", "text": "局"})]
    card, = build_graph(p, listen_items=items).cards
    assert card.before == "瓶" and not card.after and not card.batchable


@pytest.mark.parametrize("selection", [None, ["2#left"]])
def test_locked_legacy_source_is_protected_on_its_derived_use(tmp_path, selection):
    project = movie(tmp_path, "月影箭", "再拿一把月影箭")
    project.cues[-1].id = "2#left"
    project.studio_state["locked_cue_ids"] = ["2"]
    graph = build_graph(project, glossary=library(WORD), cue_ids=selection)
    card = graph.for_cue("2#left")[0]
    assert card.protected and not card.high_confidence and not card.batchable
    assert not graph.related(card)


@pytest.mark.parametrize("text, kind", [
    ("我游戏名叫月影箭。", "chosen_name"),
    ("我的暱稱是 月影箭。", "chosen_name"),
    ("画面是月影剑，我说的是月影箭。", "contrast"),
    ("月影箭和月影剑不一样。", "contrast"),
])
def test_identity_and_deliberate_contrast_cannot_join_a_batch(tmp_path, text, kind):
    p = movie(tmp_path, text, "获得月影箭")
    rows = build_graph(p, glossary=library(WORD), visual=VisualGlossary((
        FRAME, replace(FRAME, start_ms=1000, end_ms=2000))), visual_domain="source")
    current, = rows.for_cue("1")
    assert current.raw_score > .85
    assert kind in current.reasons and "conflict" in current.reasons
    assert not current.batchable and not current.high_confidence
    assert not rows.related(rows.for_cue("2")[0])


def test_only_reviewed_vault_samples_can_relax_the_one_enrolment_floor(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_EVIDENCE_PROOFREAD", "1")
    bank = SpeakerVault(tmp_path/"one.sqlite")
    bank.enroll(VoiceProfile("a", "A"), [[1, 0]])
    probe = [.94, np.sqrt(1 - .94**2)]
    tentative = bank.match(probe)
    assert tentative.status == "candidate" and tentative.profile.key == "a"
    # Asking twice for the same evidence must not improve its reliability.
    assert bank.match(probe).status == "candidate"
    bank.enroll(VoiceProfile("a", "A"), [[.999, .02]])
    assert bank.match(probe).status == "auto"
    assert voice_decision(.95, samples=1) == "candidate"
    assert voice_decision(.95, samples=2, threshold=.97) == "candidate"


@pytest.mark.parametrize("counter", ["glossary", "acoustic", "history"])
def test_keep_spelling_is_a_first_class_conflicting_hypothesis(tmp_path, counter):
    project = movie(tmp_path, "拿到月影箭")
    word = "月影箭"
    terms = [WORD]
    events = ()
    if counter == "glossary":
        terms.append(TermEntry(word, (), category="道具"))
    elif counter == "history":
        events = (HistoryHit(word, word, project.project_id, "human-7"),)
    else:
        project.cues[0].evidence_refs = ["segment:1"]
        project.asr_evidence["segment:1"] = dict(text="拿到月影箭", speaker_id="A", start_ms=0, end_ms=1000,
                                                    primary_source="sensevoice", qwen_asr_text="拿到月影箭")
    card, = build_graph(project, glossary=library(*terms), history=events, visual=VisualGlossary((FRAME,)),
                        visual_domain="source").cards
    assert "as_written" in card.reasons and not card.high_confidence and not card.batchable
    kept, = [c for c in card.candidates if c.target == word]
    assert counter in kept.reasons and not kept.entity_id
    assert not kept.acoustic_models or kept.acoustic_models == ("qwen3-asr",)


@pytest.mark.parametrize('end, cause', [(5150, 'cut_word'), (5500, 'cut_sentence')])
def test_real_cut_reaches_listening_queue_and_restoration_retires_flag(end, cause):
    from tests.test_highlight_recut_state import recording
    from tests.test_highlights_make_the_cut_they_promise import pick
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
    p = recording()
    generate_edit_command(p, [pick('short', 4000, end)]).redo()
    card, = build_graph(p, memory=False, listen_items=()).cards
    assert card.cue_id == 'pass1' and cause in card.reasons
    assert not card.batchable and not card.high_confidence
    restore_full_sequence_command(p).redo()
    assert not build_graph(p, memory=False, listen_items=()).cards
