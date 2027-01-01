"""Detached W11 voice work. Only the two command builders touch a live document."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from types import SimpleNamespace

from ..i18n import tr
from ..projects.document_read import read_cues, read_fields
from ..recognition.nextgen_audio import read_floats, timeline_audio, timeline_pcm
from ..recognition.nextgen_delivery import (_original_clock, _raw_activity, _regions, bound_series,
                                             enabled, voice_bank, voice_features)
from ..recognition.overlap_separation import Activity, PrimaryASR, SepFormer, resolve_episode
from ..recognition.speaker_vault import EcapaEmbedder, apply_speaker_matches
from ..recognition.transcript_data import SpeechSegment
from ..subtitle_rules.machine_text_policy import machine_text_allowed
from ..timeline.studio_caption_timeline import locked_caption_speakers
from ..timeline.studio_commands import BatchReplaceTextCommand, MutationOrigin, SpeakerStateCommand
from ..timeline.studio_edit_sequence import projected_cues, sequence_of, source_cue_id_of
from .director_guard import editor_idle
from .studio_reasr import protected_reasr_ids


@dataclass
class Scan:
    samples: list
    windows: list
    profiles: tuple
    probes: dict
    matches: dict
    series: str
    voice_error: bool = False
    clock_warning: bool = False


@dataclass(frozen=True)
class Lane:
    speaker: str
    before: str
    after: str
    target: str = ""
    addition: Addition | None = None


@dataclass
class Preview:
    lanes: list[Lane]
    audio: tuple
    archive: str
    missing: bool = False


def stamp(page):
    """Also invalidate non-command edits, source replacements, locks and new sessions."""
    from ..playback.audio_graph import capture_audio_graph
    from ..recognition.recognition_input import _graph_sources
    from .text_search_snapshot import text_key

    project = page.project
    graph = capture_audio_graph(project)
    return (id(project), project.project_id, getattr(getattr(page, "session", None), "generation", None),
            getattr(getattr(project, "_studio_state_runtime", None), "revision", 0),
            page.undo_stack.index(), text_key(project), bound_series(project),
            locked_caption_speakers(project, page), deepcopy(project.speakers), deepcopy(project.styles),
            deepcopy(sequence_of(project).to_dict()), graph, _graph_sources(graph))


def _delivered_without_deletion(project, token):
    """Worker check. Existing text may have changed, but every original ID and time must survive."""
    from ..recognition.recognition_result import (cue_identity, digest_payload, input_graph_identity,
                                                  media_identity_for_task)

    meta = project.generation_metadata
    receipt = meta.get("recognition_result") or {}
    identity = meta.get("media_identity") or {}
    if (not _original_clock(project) or not receipt.get("job_id")
            or receipt.get("project_id") != project.project_id
            or receipt.get("input_graph_digest") != digest_payload(input_graph_identity(project))
            or not identity.get("sha256") or identity.get("fingerprint") != receipt.get("media_fingerprint")):
        return False
    rows = cue_identity(project)
    accepted = {receipt.get("cue_digest"), meta.get("source_cue_digest")}
    originals = [dict(row, text=c.original_text or c.text) for row, c in zip(rows, project.cues)]
    if len(rows) != receipt.get("cue_count") or not {digest_payload(rows), digest_payload(originals)} & accepted:
        return False
    observed = media_identity_for_task(project.media.path, context=SimpleNamespace(cancellation_token=token),
                                       selection=identity.get("selection") or {})
    return observed["fingerprint"] == receipt["media_fingerprint"]


@dataclass(frozen=True)
class Addition:
    ref: str
    start_ms: int
    end_ms: int
    identity: str
    delivery: tuple


def _delivery_stamp(project):
    meta = read_fields(project, "generation_metadata")
    receipt = meta.get("recognition_result") or {}
    source = meta.get("media_identity") or {}
    return (tuple(receipt.get(k) for k in ("job_id", "project_id", "result_revision", "cue_count",
                                            "cue_digest", "input_graph_digest", "media_fingerprint")),
            source.get("sha256"), source.get("fingerprint"), meta.get("source_cue_digest"))


def _gap(project, label, start, end, answers):
    """Only propose a single *whole* utterance. An overlapping fragment is for listening."""
    from ..recognition.recognition_result import digest_payload

    matching = [ref for ref, row in _raw_activity(project) if row.speaker == label
                and round(row.start * 1000) < end and start < round(row.end * 1000)]
    if len(matching) != 1 or len(answers) != 1:
        return None
    ref = matching[0]
    raw = project.asr_evidence[ref]
    proposed = answers[0]
    if (raw["start_ms"] != start or raw["end_ms"] != end
            or round(proposed.start * 1000) != start or round(proposed.end * 1000) != end):
        return None
    prior = str(raw.get("text") or "")
    if (not machine_text_allowed(prior, proposed.text)
            or sum(c.isalnum() for c in proposed.text) < .60 * sum(c.isalnum() for c in prior)):
        return None
    return Addition(ref, start, end, digest_payload(raw), _delivery_stamp(project))


def _can_insert(page, lane):
    """The live journal is not in a worker snapshot. Check it here, including after reopening."""
    from ..projects.document_read import EDIT_JOURNAL_KEY
    from ..recognition.recognition_result import digest_payload

    project, gap = page.project, lane.addition
    if (not gap or lane.speaker in locked_caption_speakers(project, page)
            or lane.target in (project.studio_state.get("locked_cue_ids") or ())
            or gap.delivery != _delivery_stamp(project)
            or not _original_clock(project) or not editor_idle(page)):
        return False
    raw = project.asr_evidence.get(gap.ref)
    if (not raw or digest_payload(raw) != gap.identity or raw.get("speaker_id") != lane.speaker
            or (raw["start_ms"], raw["end_ms"]) != (gap.start_ms, gap.end_ms)):
        return False
    if any(c.id == lane.target or (c.speaker_id == lane.speaker and c.start_ms < gap.end_ms
                                  and gap.start_ms < c.end_ms) for c in read_cues(project)):
        return False
    speaker = next((s for s in project.speakers if s.id == lane.speaker), None)
    meta = read_fields(project, "generation_metadata")
    names = (meta.get("speaker_names") or {}).get("entries") or {}
    if (speaker and speaker.hidden) or (not speaker and lane.speaker in names):
        return False
    if (lane.target in (meta.get("translations") or {})
            or lane.target in ((meta.get("translation_records") or {}).get("records") or {})):
        return False

    def touched(row):
        return (row.get("id") == lane.target or
                row.get("speaker_id") == lane.speaker and row.get("start_ms", 0) < gap.end_ms
                and row.get("end_ms", gap.end_ms) > gap.start_ms)

    removed = (meta.get("speaker_organization") or {}).get("deleted_cues") or []
    if any(touched(c) for c in removed):
        return False
    history = project.studio_state.get(EDIT_JOURNAL_KEY) or {}
    head, nodes, seen = history.get("head"), history.get("nodes") or {}, set()
    while head and head != "root":
        if head in seen or head not in nodes:
            return False
        seen.add(head)
        node = nodes[head]
        for path, before, after, *_ in node.get("delta") or ():
            if path == ["cues"] and before and not after and any(touched(r) for r in before):
                return False
        head = node.get("parent")
    return True


def scan(project, token):
    """Run outside Qt, sampling only solo speech for identity. Overlap is still useful without ECAPA."""
    samples, overlaps, clock_warning = _regions(project)
    windows = []
    for a, b, left, right in overlaps:
        count = (b - a + 19999) // 20000
        for i in range(count):
            windows.append((a + (b-a) * i // count, a + (b-a) * (i+1) // count, left, right))
    bank = voice_bank()
    result = Scan(samples, windows, bank.profiles(), {}, {}, bound_series(project), clock_warning=clock_warning)
    if not samples:
        return result
    try:
        embedder = EcapaEmbedder.local(cancel_check=lambda: token.is_cancelled)
        with timeline_audio(project, token=token) as stream:
            parts = []
            for sample in samples:
                token.raise_if_cancelled()
                stream.setpos(round(sample["start"] * 16000))
                parts.append(read_floats(stream, round((sample["end"] - sample["start"]) * 16000)))
        result.probes = voice_features(samples, parts, embedder)
        result.matches = bank.identify_vectors(result.probes, series=result.series)
    except (RuntimeError, ValueError, OSError, EOFError, KeyError):
        token.raise_if_cancelled()
        result.voice_error = True
    return result


def _protected(project, cues, locks):
    from .studio_cue_table import _cue_explicitly_confirmed

    held = protected_reasr_ids(project, cues, locks)
    meta = read_fields(project, "generation_metadata")
    translated = meta.get("translations") or {}
    records = (meta.get("translation_records") or {}).get("records") or {}
    for cue in cues:
        # The presence of an explicit, even blank, translation is intentional.
        if (cue.id in translated or cue.id in records or _cue_explicitly_confirmed(project, cue)
                or cue.original_text and cue.original_text != cue.text):
            held.add(cue.id)
    return held


def separate(project, samples, window, model, token):
    """Process only the chosen overlap. Keep the raw mix and both unscaled stems."""
    from ..recognition.asr import _join_word_texts

    start, end, left, right = window
    labels = (left, right)
    rows = list(projected_cues(project))
    timeline = project.render_settings.get("_cue_domain") == "timeline"
    repeats = Counter(c.id if timeline else source_cue_id_of(c.id) for c in rows)
    targets = [c for c in rows if c.start_ms < end and start < c.end_ms]
    original = [SpeechSegment(i, c.start_ms / 1000, c.end_ms / 1000, c.text, 1., [], speaker=c.speaker_id,
                              caption_arbitration={"studio_cue_id": c.id}, primary_source="studio")
                for i, c in enumerate(targets, 1)]
    activities = [Activity(s["start"], s["end"], s["speaker"]) for s in samples if s["speaker"] in labels]
    activities += [Activity(start / 1000, end / 1000, label) for label in labels]
    # This is a fresh local-only run; never use the configured cloud primary here.
    with timeline_pcm(project, token=token) as pcm:
        token.raise_if_cancelled()
        result = resolve_episode(pcm, 16000, original, activities=activities,
                                 backend=SepFormer.local(cancellation_token=token),
                                 transcribe=PrimaryASR(model, cancellation_token=token),
                                 evidence_dir=voice_bank().path.parent / "overlap")
    token.raise_if_cancelled()
    if len(result.evidence) != 1:
        raise ValueError("no audible overlapping speech")
    evidence = result.evidence[0]
    tracks = evidence.audio()
    if len(tracks) != 3:
        raise RuntimeError("separation unavailable")
    assigned = evidence.status in {"partial", "merged"}
    live = {c.id: c for c in project.cues}
    held = _protected(project, project.cues, locked_caption_speakers(project))
    missing = len({c.speaker_id for c in targets}) < 2
    verified = assigned and missing and bool(targets) and _delivered_without_deletion(project, token)
    lanes = []
    for i in range(2):
        speaker = evidence.speakers[i] if evidence.speakers else ""
        source = [c for c in targets if c.speaker_id == speaker]
        answers = [s for s in evidence.candidates if s.caption_arbitration["overlap"]["channel"] == i]
        after = _join_word_texts(s.text for s in answers)
        before = " ".join(c.text for c in source)
        target = ""
        if assigned and len(source) == 1 and after and after != before:
            row = source[0]
            key = row.id if timeline else source_cue_id_of(row.id)
            # Never replace a complete sentence with one clipped by a cut or
            # by the other speaker's arrival. Repeated instances are shared.
            current = live.get(key)
            if (current and current.text == before and key not in held and repeats[key] == 1
                    and row.start_ms == start and row.end_ms == end
                    and current.end_ms - current.start_ms == end - start
                    and machine_text_allowed(before, after)):
                target = key
        gap = None
        if verified and not source and speaker and after:
            gap = _gap(project, speaker, start, end, answers)
            if gap is not None:
                target = "overlap-" + gap.identity[:24]
        lanes.append(Lane(speaker, before, after, target, gap))
    return Preview(lanes, tracks, evidence.path, missing)


def voice_command(page, speaker_id, match):
    """Use the standard Studio speaker history, retaining manual names and per-cue overrides."""
    project = page.project
    locks = locked_caption_speakers(project, page)
    if not enabled() or not editor_idle(page) or speaker_id in locks:
        return None
    held = list(read_cues(project))
    selected = [c for c in held if c.speaker_id == speaker_id]
    protected = _protected(project, selected, locks)
    draft = SimpleNamespace(studio_state={}, speakers=deepcopy(project.speakers), styles=project.styles,
                            generation_metadata={"speaker_names": deepcopy(
                                read_fields(project, "generation_metadata").get("speaker_names", {}))},
                            cues=[deepcopy(c) for c in selected if c.id not in protected])
    apply_speaker_matches(draft, {speaker_id: match})
    by_id = {c.id: c for c in draft.cues}
    after = [by_id.get(c.id, c) for c in held]
    if draft.speakers == project.speakers and after == held:
        return None
    return SpeakerStateCommand(project, draft.speakers, after, tr("套用声纹名字和字幕样式"),
                               changed=page._speaker_structure_changed, held=held)


def adoption_command(page, lanes):
    """Recheck against the current document just before enqueueing one atomic step."""
    if not enabled() or not editor_idle(page) or not lanes or any(lane.addition for lane in lanes):
        return None
    project = page.project
    cues = {c.id: c for c in read_cues(project)}
    selected = [cues[lane.target] for lane in lanes if lane.target in cues]
    if len(selected) != len(lanes) or _protected(project, selected, locked_caption_speakers(project, page)):
        return None
    changes = {}
    for lane, cue in zip(lanes, selected):
        if (cue.text != lane.before or cue.speaker_id != lane.speaker or not lane.after.strip()
                or cue.id in changes or not machine_text_allowed(cue.text, lane.after)):
            return None
        changes[cue.id] = lane.after
    command = BatchReplaceTextCommand(project, changes, changed=page._changed,
                                      origin=MutationOrigin.MODEL_ADOPTION)
    command.setText(tr("采用叠话分轨转写"))
    return command


def prepare_preview(page, preview):
    """A partial overlap, withdrawn subtitle or uncertain source is strictly audition-only."""
    if preview.missing and not any(l.addition and _can_insert(page, l) for l in preview.lanes):
        preview.lanes = [Lane(l.speaker, l.before, l.after) for l in preview.lanes]
    return preview


def adopt(page, lanes):
    """Use native insertion and speaker commands in the same atomic Studio step as edits."""
    from ..projects.document_read import read_cue_by_id
    from ..projects.studio_project import StudioCue, StudioSpeaker
    from ..timeline.studio_commands import add_cue_command
    from .rehearsal import one_step

    if not lanes or not enabled() or not editor_idle(page) or not all(l.target for l in lanes):
        return False
    extras = [l for l in lanes if l.addition]
    existing = [l for l in lanes if not l.addition]
    edit = adoption_command(page, existing) if existing else None
    if existing and not edit:
        return False
    stack = page.undo_stack
    if not extras:
        stack.push(edit)
    else:
        if len(extras) != 1 or not _can_insert(page, extras[0]):
            return False
        lane = extras[0]
        gap = lane.addition
        source = page.project.asr_evidence[gap.ref]
        speaker = next((s for s in page.project.speakers if s.id == lane.speaker), None)
        cue = StudioCue(lane.target, gap.start_ms, gap.end_ms, lane.after, speaker_id=lane.speaker,
                        original_text=source.get("text") or lane.after, evidence_refs=[gap.ref],
                        style_id=speaker.style_id if speaker else "default")
        if speaker and speaker.color:
            cue.appearance_override["primary_color"] = speaker.color
        cue.validate()
        refresh = getattr(getattr(page, "cue_controller", None), "model_changed", page._changed)
        with one_step(stack, page.project, tr("补入缺失声道")) as step:
            if speaker is None:
                added = StudioSpeaker(lane.speaker)
                step.push(SpeakerStateCommand(step.project, [*step.project.speakers, added], None,
                                              tr("补入缺失声道"), changed=page._speaker_structure_changed))
            insert = add_cue_command(step.project, cue, refresh)
            insert.origin = MutationOrigin.MODEL_ADOPTION
            step.push(insert)
            if existing:
                step.push(BatchReplaceTextCommand(step.project, {l.target: l.after for l in existing},
                                                  changed=page._changed, origin=MutationOrigin.MODEL_ADOPTION))
    return all(read_cue_by_id(page.project, l.target).text == l.after for l in lanes)
