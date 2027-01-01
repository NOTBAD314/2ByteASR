"""Read-only cue projection of independent ASR observations.

References and ranges survive cue split/merge in the existing evidence store.
The project text, LLM edits, alternate copies and web sources do not vote.
Projection using stored words is text alignment, never new acoustic timing.
"""
from collections import defaultdict
from collections.abc import Mapping
from types import SimpleNamespace

from .caption_arbitration import content, usable_transcript
from .cue_evidence_slice import slice_evidence
from .model_execution import canonical_model_id, primary_model_id, review_model_id, timeline_model_id


MODEL_LABELS = {'moss': 'MOSS', 'firered': 'FireRed', 'qwen3-asr': 'Qwen',
    'firered_llm': 'FireRedASR2-LLM',
    'whisper-turbo': 'Whisper', 'sensevoice': 'SenseVoice', 'funasr-nano': 'FunASR Nano',
    'paraformer': 'Paraformer', 'haas-ja-v1.0': 'Haas-ja',
    'cohere_transcribe': 'Cohere Transcribe', 'cohere_transcribe_nano': 'Cohere Transcribe Nano',
    'mlx_qwen3_asr': 'MLX Qwen3-ASR', 'mlx_qwen3_asr_1_7b': 'MLX Qwen3-ASR 1.7B'}
_NON_ASR = {'current', '当前', '当前字幕', 'alternate', 'alternate_text',
    'firered 校对', 'final', 'final_text',
    'polished', 'llm', 'web', 'terminology'}


def independent_model(value):
    raw = str(value or '').strip()
    if raw.casefold() in _NON_ASR or 'consensus' in raw.casefold() or '+' in raw:
        return ''
    model = canonical_model_id(raw)
    if raw.startswith('asr-api:') and raw[8:].strip() not in {'', 'unrecorded'}:
        return raw
    return model if model in MODEL_LABELS else ''


def _confidence(row, model):
    decision=row.get('caption_arbitration') or {}
    provider=decision.get('provider_source') or row.get('provider_source') or {}
    if (provider.get('confidence_available') is not True
            and 'moss-transcribe-diarize-pro' in str(model).casefold()
            and row.get('confidence') in (0.78,'0.78')):
        return None  # old MOSI adapter receipt, before provenance was persisted
    if model != 'qwen3-asr' and (provider.get('confidence_available') is False
            or decision.get('confidence_kind') in {'adapter_compatibility_default','not_reported','unknown'}):
        return None
    key = {'moss': 'moss_confidence', 'firered': 'firered_confidence',
        'qwen3-asr': 'qwen_confidence'}.get(model, 'confidence')
    value = row.get(key)
    # The old qwen_confidence=0 default means not provided, not failed ASR.
    if value is None or (model == 'qwen3-asr' and value == 0
                         and not row.get('qwen_confidence_available')):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= 1 else None


def _observations(row, role_models=None):
    # A caption's own forced-alignment row (cue_forced_alignment, ``cue-align:``)
    # times the caption text; its text is the project text, not a reading.
    # Counted as the primary model it doubled MOSS's sentence (2026-10-27).
    if isinstance(row.get('cue_alignment'), Mapping):
        return
    decision = row.get('caption_arbitration') or {}
    original = decision.get('independent_input_evidence') or {}
    coverage = decision.get('source_coverage') or row.get('source_coverage') or {}
    primary = primary_model_id(row.get('primary_source'))
    recorded = decision.get('source_models')
    role_models = role_models or {}
    if recorded is not None:
        role_models = {slot: independent_model(recorded.get(slot)) for slot in ('primary', 'timeline', 'review')}
        primary = role_models['primary']
    if not primary and row.get('primary_source'):
        primary = role_models.get('primary', '')
    if not primary and not row.get('primary_source') and row.get('moss_text'):
        primary = 'moss'
    # The stored field is a role. A Paraformer/Whisper clock is not FireRed,
    # and a forced alignment of the primary transcript adds no reading.
    timeline = role_models.get('timeline', 'firered')
    values = [
        (primary, original.get('primary', row.get('moss_text') or row.get('text')), 'primary'),
        (timeline, original.get('firered', row.get('firered_text')), 'firered'),
        (role_models.get('review', 'qwen3-asr'), original.get('qwen', row.get('qwen_asr_text') or row.get('qwen_text')), 'qwen'),
    ]
    # A recorded review backend replaces a historical Qwen role label.
    review_models = [independent_model(key) for key in coverage
                     if independent_model(key) not in {'', primary, timeline, 'firered'}]
    if recorded is None and len(review_models) == 1:
        values[2] = (review_models[0], values[2][1], 'qwen')
    if isinstance(row.get('hypotheses'), (tuple, list)):
        for hypothesis in row['hypotheses']:
            if not isinstance(hypothesis, Mapping):
                continue
            model = independent_model(hypothesis.get('model') or hypothesis.get('source'))
            if model and usable_transcript(hypothesis.get('text')):
                yield model, str(hypothesis['text']), 'hypotheses', [hypothesis]
        return
    if not any(usable_transcript(text) for model, text, _field in values if model):
        model = independent_model(row.get('model') or row.get('source'))
        if model and usable_transcript(row.get('text')):
            yield model, str(row['text']), 'text', [row]
        return
    seen = set()
    for model, text, field in values:
        if not model or model in seen or not usable_transcript(text):
            continue
        seen.add(model)
        windows = coverage.get(model)
        yield model, str(text), field, windows


def _recorded_number_text(value, row):
    """Replay only equivalent, exactly located number-normalization receipts."""
    from ..subtitle_rules.studio_qc import normalize_spoken_text
    polish = (row.get('caption_arbitration') or {}).get('terminology_polish') or {}
    events = sorted(polish.get('number_events') or (), key=lambda e: int(e.get('start', 0)), reverse=True)
    for event in events:
        a, b = event.get('start'), event.get('end')
        old, new = str(event.get('source') or ''), str(event.get('value') or '')
        if (isinstance(a, int) and isinstance(b, int) and 0 <= a < b <= len(value)
                and value[a:b] == old and old and new
                and normalize_spoken_text(old) == normalize_spoken_text(new)):
            value = value[:a] + new + value[b:]
    return value


def project_row_observations(reference, row, cue, *, role_models=None, projection_words=None, text_range=None):
    from ..subtitle_rules.studio_qc import normalize_spoken_text
    start, end = int(cue.start_ms), int(cue.end_ms)
    current = normalize_spoken_text(cue.text)
    a, b = int(row.get('start_ms', 0) or 0), int(row.get('end_ms', 0) or 0)
    timed = b > a
    if timed and max(0, min(end, b)-max(start, a)) < min(50, (end-start)*.2):
        return []
    output = []
    for model, value, field, windows in _observations(row, role_models):
        observed_text = value
        value = _recorded_number_text(value, row)
        # Legacy segment scope is recoverable evidence; it is explicitly not
        # a newly recovered per-model native alignment.
        scopes = list(windows) if isinstance(windows, (list, tuple)) else [
            dict(start_ms=a, end_ms=b, coverage_basis='legacy_segment_scope')]
        for scope in scopes:
            if not isinstance(scope, Mapping):
                continue
            left = int(scope.get('start_ms', a) or 0)
            right = int(scope.get('end_ms', b) or 0)
            if right > left:
                low, high = max(start, left, a) if timed else max(start, left), min(end, right, b) if timed else min(end, right)
                if high <= low:
                    continue
            else:
                low, high = start, end
            # One original segment can feed several cues. Preserve its source
            # range, and align only the requested part against the stored words.
            proxy = dict(row, _observation=value)
            if projection_words is not None:
                proxy['words'] = projection_words
            selection = SimpleNamespace(start_ms=low, end_ms=high)
            if text_range is not None:
                text = slice_evidence(proxy, selection, '_observation', caption=cue.text, text_range=text_range)
            elif not timed or (low <= a and b <= high):
                text = value
            else:
                text = slice_evidence(proxy, selection, '_observation', caption=cue.text)
            context_only = False
            if not text and not row.get('words'):
                text, context_only = value, True
            if not text:
                continue
            decision = row.get('caption_arbitration') or {}
            original = decision.get('independent_input_evidence') or {}
            comparison_source = original.get('primary') or row.get('moss_text') or row.get('text', '')
            comparison_source = _recorded_number_text(comparison_source, row)
            comparison = slice_evidence(dict(proxy, _comparison=comparison_source),
                selection, '_comparison', caption=cue.text, text_range=text_range) if timed else str(cue.text)
            # Stored word midpoints may omit a displayed suffix even while
            # the clipped model window covers the cue's entire time range.
            # Record only a unique textual match; these are normalized text
            # offsets, never newly inferred acoustic timestamps.
            normalized_comparison = normalize_spoken_text(comparison)
            text_start = current.find(normalized_comparison) if normalized_comparison else -1
            if text_start >= 0 and current.find(normalized_comparison, text_start+1) >= 0:
                text_start = -1
            payload = dict(model=model, text=text, source=field, reference=reference,
                observed_text=observed_text,
                start_ms=low, end_ms=high, cue_start_ms=start, cue_end_ms=end,
                original_start_ms=left, original_end_ms=right,
                coverage_basis=scope.get('coverage_basis', 'observed_model_window'),
                coverage_unknown=(not timed and right <= left) or context_only,
                context_only=context_only,
                cue_text_length=len(current),
                cue_text_start=text_start if text_start >= 0 else None,
                cue_text_end=text_start+len(normalized_comparison) if text_start >= 0 else None,
                text_projection_basis='unique_normalized_primary_text_match',
                comparison_text=comparison,
                reference_speaker_id=str(row.get('speaker_id') or ''),
                speaker_id=str(scope.get('project_speaker_id') or (
                    scope.get('speaker_id') if scope.get('speaker_independent') or scope.get('speaker_verified') else '') or (
                    row.get('speaker_id') if field == 'primary' or row.get('speaker_independent') is True else '') or ''),
                speaker_verified=bool(scope.get('project_speaker_id') or scope.get('speaker_independent') or
                    scope.get('speaker_verified') or field == 'primary' or row.get('speaker_independent') is True),
                confidence=scope.get('confidence', _confidence(row, model)))
            output.append(payload)
    return output


def _timeline_row_observations(project, cue, reference, row, role_models, receipt=None):
    """Recover source character ranges from the existing caption receipt.

    Caption word clocks may have moved after ripple editing; the evidence_ref
    and immutable source words identify the original observation. This avoids
    confusing the current video's clock with an independently moved caption.
    """
    if receipt is None:
        from ..projects.document_read import read_fields
        receipt = ((read_fields(project, 'studio_state').get('caption_timeline') or {}).get('instances') or {}).get(cue.id) or {}
        spans = receipt.get('source_spans') or []
        if spans:
            return [observation for span in spans if reference in span.get('evidence_refs', ())
                for observation in _timeline_row_observations(project, cue, reference, row, role_models,
                    {**receipt, **span})]
    words = receipt.get('word_base_words') or receipt.get('words') or []
    selected = [word for word in words if word.get('evidence_ref') == reference]
    # The words that prove the caption's clock; normally this row's own.
    clock_reference, clock_row = reference, row
    if words and not selected:
        # Words timed by the caption's own forced alignment (cue-align:, which
        # is not a reading) place every recognition row: they share the task
        # clock. Before, those rows were skipped and only the caption's own
        # text looked like a model reading (2026-10-27).
        owners = {word.get('evidence_ref') for word in words}
        clock_reference = owners.pop() if len(owners) == 1 else ''
        clock_row = project.asr_evidence.get(clock_reference) if clock_reference in cue.evidence_refs else None
        if not (isinstance(clock_row, Mapping) and isinstance(clock_row.get('cue_alignment'), Mapping)):
            return []
        selected = list(words)
    acoustic = receipt.get('acoustic_word_observation') or {}
    from .word_timing_provenance import estimated_word_timing, observation_words
    observed = acoustic.get('words') if clock_reference in acoustic.get('evidence_refs', ()) else None
    original_words = observed or observation_words(clock_row)
    if (estimated_word_timing(clock_row) and not acoustic
            and not (clock_row.get('caption_arbitration') or {}).get('acoustic_words')):
        original_words = []
    wanted = ''.join(content(word.get('text') or '') for word in selected)
    base = ''.join(content(word.get('text') or '') for word in original_words)
    matches = []
    if wanted and base:
        cursor = base.find(wanted)
        while cursor >= 0:
            matches.append((cursor, cursor+len(wanted)))
            cursor = base.find(wanted, cursor+1)
    selected_original = []
    if len(matches) == 1:
        low, high = matches[0]
        cursor = 0
        for word in original_words:
            size = len(content(word.get('text') or ''))
            if cursor < high and cursor+size > low:
                selected_original.append(word)
            cursor += size
    proven = bool(selected_original) and len(selected_original) == len(selected) and all(
        content(left.get('text') or '').casefold() == content(right.get('text') or '').casefold()
        for left, right in zip(selected_original, selected))
    frozen_start = int(receipt.get('source_start_ms', 0) or 0)
    frozen_end = int(receipt.get('source_end_ms', 0) or 0)
    if proven:
        base_start, base_end = receipt.get('word_base_interval') or [cue.start_ms, cue.end_ms]
        delta = int(cue.start_ms)-int(base_start) if cue.end_ms-cue.start_ms == base_end-base_start else 0
        # The receipt's actual word clock survives independent moves/cuts.
        # A character proportion inside the cue would stretch word coverage
        # and pull words beyond its frozen source boundary back into view.
        anchors = sorted(set((int(original[key]), int(recorded[key])+delta)
            for original, recorded in zip(selected_original, selected)
            for key in ('start_ms', 'end_ms')))
        proven = len(anchors) > 1 and all(
            right[0] > left[0] and right[1] > left[1]
            for left, right in zip(anchors, anchors[1:]))
    if proven:
        def project_clock(value, reverse=False):
            points = [(b, a) for a, b in anchors] if reverse else anchors
            pair = next(((left, right) for left, right in zip(points, points[1:])
                if left[0] <= value <= right[0]), (points[0], points[1]) if value < points[0][0] else (points[-2], points[-1]))
            (a, x), (b, y) = pair
            return round(x+(value-a)*(y-x)/(b-a))
        source_start = project_clock(int(cue.start_ms), True)
        source_end = project_clock(int(cue.end_ms), True)
        from ..subtitle_rules.studio_qc import normalize_spoken_text
        original=(row.get('caption_arbitration') or {}).get('independent_input_evidence') or {}
        primary=original.get('primary') or row.get('moss_text') or row.get('text') or ''
        exact_other_source=(reference!=clock_reference and normalize_spoken_text(primary)==normalize_spoken_text(cue.text))
        if not exact_other_source:
            source_start=max(anchors[0][0],source_start)
            source_end=min(anchors[-1][0],source_end)
        # Another provider's native words can extend beyond the forced
        # aligner's word edges. An exact full source sentence is bounded by
        # the cue / frozen source interval, not that other clock's last word.
        if frozen_end > frozen_start:
            source_start, source_end = max(source_start, frozen_start), min(source_end, frozen_end)
        if source_end <= source_start:
            return []
    else:
        source_start, source_end = frozen_start, frozen_end
        if source_end <= source_start:
            return []
        # Without a proven word mapping this is context for the whole display
        # cue, never a proportional estimate of acoustic word positions.
    source_cue = SimpleNamespace(start_ms=source_start, end_ms=source_end, text=cue.text)
    # The receipt was constructed from the measured FireRed clock, while the
    # old row.words may be uniformly spread API display estimates. Feeding
    # the recovered FireRed interval back through that different clock loses
    # the last character (300.020 vs estimated midpoint 300.045 in the case).
    # Keep the exact source text range only for the complete receipt; trims
    # still use the proven clock and its bounded source interval.
    from .word_timing_provenance import estimated_word_timing
    projection_words = original_words if proven and estimated_word_timing(clock_row) else None
    text_range = None
    if (proven and clock_reference == reference
            and cue.end_ms-cue.start_ms == base_end-base_start
            and int(selected_original[-1]['end_ms']) <= frozen_end
            and int(selected_original[0]['end_ms']) > frozen_start
            and wanted == content(receipt.get('text') or '')):
        text_range = matches[0]
        projection_words = original_words
    observations = project_row_observations(reference, row, source_cue, role_models=role_models,
        projection_words=projection_words, text_range=text_range)
    if not observations and clock_reference == reference:
        # An exact task/parent receipt still owns the original transcript when
        # its old word stream cannot be sliced (e.g. corrected text differs).
        # Expose context explicitly; it cannot vote as cue-local alignment.
        context_cue = SimpleNamespace(start_ms=int(row.get('start_ms', source_start)),
            end_ms=int(row.get('end_ms', source_end)), text=cue.text)
        observations = project_row_observations(reference, row, context_cue, role_models=role_models)
        for observation in observations:
            observation.update(context_only=True, coverage_unknown=True)
    for observation in observations:
        a, b = observation['start_ms'], observation['end_ms']
        observation['source_start_ms'], observation['source_end_ms'] = a, b
        observation['start_ms'] = max(int(cue.start_ms), project_clock(a)) if proven else int(cue.start_ms)
        observation['end_ms'] = min(int(cue.end_ms), project_clock(b)) if proven else int(cue.end_ms)
        observation['cue_start_ms'], observation['cue_end_ms'] = int(cue.start_ms), int(cue.end_ms)
        observation['projection_basis'] = 'existing_caption_receipt_word_clock' if proven else 'frozen_caption_source_interval'
        for key in ('job_id', 'result_revision', 'task_fingerprint', 'source_cue_id', 'instances'):
            if key in receipt:
                observation[key] = receipt[key]
        observation['coverage_unknown'] = observation['coverage_unknown'] or not proven
    return observations


def _mark_neighbor_context(observations, cue):
    """A weak legacy neighbor must not contaminate an exact current reading.

    Keep the row and original source interval for diagnostics. This is not a
    new acoustic alignment: only a full same-source textual receipt plus an
    unmapped, out-of-cue original interval establishes neighboring context.
    """
    full = {r['model'] for r in observations if r.get('cue_text_start') == 0
            and r.get('cue_text_end') == r.get('cue_text_length') and r.get('cue_text_length')
            and not r.get('context_only')}
    for row in observations:
        if (row.get('model') in full and row.get('cue_text_start') is None
                and row.get('projection_basis') == 'frozen_caption_source_interval'
                and (row.get('original_start_ms', cue.start_ms) < cue.start_ms-50
                     or row.get('original_end_ms', cue.end_ms) > cue.end_ms+50)):
            row['context_only'] = True
            row['coverage_unknown'] = True
    return observations


def _has_competing_speaker(project, cue):
    # Project snapshots retain a cue-local temporal index; never scan all
    # captions for each reference or infer ownership from a display colour.
    runtime = getattr(project, '_studio_state_runtime', None)
    if runtime is not None and runtime.read_by_id:
        peers = runtime.visible_cues(cue.start_ms, cue.end_ms)
    else:
        from ..timeline.studio_edit_sequence import TemporalIntervalIndex
        cues = getattr(project, 'cues', ())
        key = (id(cues),len(cues))
        cached = getattr(project, '_speaker_overlap_index', None)
        if cached is None or cached[0] != key:
            cached = key,TemporalIntervalIndex((c.start_ms,c.end_ms,c) for c in cues)
            project._speaker_overlap_index = cached
        peers = cached[1].query(cue.start_ms, cue.end_ms)
    return any(other.id != cue.id and other.speaker_id != cue.speaker_id for other in peers)


def _bind_observation_owner(observation, cue, competing):
    owner = observation.get('speaker_id')
    reason = None
    if owner and owner != cue.speaker_id:
        reason = 'other_speaker'
    elif competing and not (owner == cue.speaker_id and observation.get('speaker_verified')):
        reason = 'mixed_reference_without_speaker_attribution'
    observation.update(cue_id=cue.id, cue_speaker_id=cue.speaker_id,
        ownership_reason=observation.get('ownership_reason') or reason or observation.get('ownership') or 'same_source_local_range')
    if reason:
        observation.update(context_only=True,coverage_unknown=True,ownership='needs_confirmation')
    return observation


def _partial_agreement_is_context(observation, cue):
    from ..subtitle_rules.studio_qc import normalize_spoken_text
    current=normalize_spoken_text(cue.text)
    comparison=normalize_spoken_text(observation.get('comparison_text') or '')
    reading=normalize_spoken_text(observation.get('text') or '')
    if (not observation.get('candidate_partial') and comparison and comparison != current
            and (comparison in current or current in comparison) and reading==comparison):
        observation.update(context_only=True,coverage_unknown=True,
            ownership_reason='partial_reference_agreement_does_not_delete_unobserved_words')
    return observation


def full_text_scope(observation):
    return (not observation.get('context_only') and not observation.get('coverage_unknown')
        and observation.get('cue_text_start')==0 and observation.get('cue_text_length')
        and observation.get('cue_text_end')==observation.get('cue_text_length'))


def unsupported_projected_shortening(cue, text, observations):
    from ..subtitle_rules.machine_text_policy import compliant_candidate
    from ..subtitle_rules.studio_qc import normalize_spoken_text
    safe=compliant_candidate(cue.text,text)
    return (len(normalize_spoken_text(safe)) < len(normalize_spoken_text(cue.text))
            and not any(full_text_scope(row) for row in observations))


def cue_source_hypotheses(project, cue, *, index=None):
    from .source_candidate_mapping import associations, project_candidate, local_match, source_text
    assigned, suppressed = associations(project)
    refs = list(dict.fromkeys(getattr(cue, 'evidence_refs', ()) or ()))
    from ..projects.subtitle_import import imported_track
    if not refs and imported_track(project, getattr(cue, 'speaker_id', '')):
        # The same time is not an acoustic association. Imported originals,
        # translations and independent languages retain their own identity.
        return ()
    evidence = getattr(project, 'asr_evidence', {})
    settings = (getattr(project, 'generation_metadata', {}) or {}).get('models') or {}
    role_models = {}
    if settings:
        def identity(backend):
            if backend in {'api', 'qwen_api'}:
                actual = str(settings.get('qwen_asr_api_model') or '').strip()
                return f'asr-api:{actual}' if actual else ''
            return independent_model(review_model_id(backend))
        if settings.get('firered_asr_backend'):
            role_models['timeline'] = independent_model(timeline_model_id(
                settings['firered_asr_backend'], project.generation_metadata.get('model_statuses')))
        if settings.get('qwen_asr_backend'):
            role_models['review'] = identity(settings['qwen_asr_backend'])
        if settings.get('primary_asr_backend'):
            role_models['primary'] = identity(settings['primary_asr_backend'])
    if refs:
        candidates = [(ref, evidence.get(ref)) for ref in refs]
    elif index is not None:
        candidates = [(ref, row) for _start, ref, row in index.overlapping(cue.start_ms, cue.end_ms, 0)]
    else:
        candidates = list(evidence.items())
    result, seen = [], set()
    competing = _has_competing_speaker(project, cue)
    aliases = (project.generation_metadata.get('speaker_organization') or {}).get('current_speaker_ids') or {}
    overlapping_sources = {str(row.get('speaker_id') or '') for _, row in candidates
                           if isinstance(row, Mapping) and not row.get('cue_alignment')}
    for ref, row in candidates:
        if not isinstance(row, Mapping):
            continue
        if not refs and not (int(row.get('end_ms', 0) or 0) > int(cue.start_ms)
                             and int(row.get('start_ms', 0) or 0) < int(cue.end_ms)):
            continue
        observations = (_timeline_row_observations(project, cue, ref, row, role_models)
            if (getattr(project, 'render_settings', {}) or {}).get('_cue_domain') == 'timeline'
            else project_row_observations(ref, row, cue, role_models=role_models))
        for observation in observations:
            owner = observation.get('speaker_id')
            if owner in aliases:
                observation.update(source_speaker_id=owner, speaker_id=aliases[owner])
            _partial_agreement_is_context(observation, cue)
            _bind_observation_owner(observation, cue, competing)
            if ref in suppressed and observation.get('source') == 'firered':
                continue
            if (len(overlapping_sources) > 1 and not row.get('cue_alignment')
                    and not local_match(source_text(row), cue.text)
                    and not local_match(cue.text, source_text(row))):
                observation.update(context_only=True, coverage_unknown=True,
                                   ownership='other_source_context')
            key = tuple(observation.get(name) for name in ('model', 'reference', 'start_ms', 'end_ms', 'text'))
            if key not in seen:
                seen.add(key)
                result.append(observation)
        for candidate in assigned.get(ref, ()):
            projected = project_candidate(candidate, cue)
            if projected is None:
                continue
            owner = projected.get('speaker_id')
            if owner in aliases:
                projected.update(source_speaker_id=owner, speaker_id=aliases[owner])
            _bind_observation_owner(projected, cue, competing)
            key = ('candidate', projected['candidate_id'], projected['text'])
            if key not in seen:
                seen.add(key)
                result.append(projected)
    result.sort(key=lambda item: (item['start_ms'], item['reference']))
    return tuple(_mark_neighbor_context(result, cue))


def _complete_fragment_partition(rows):
    """Several source intervals may tile one merged cue without a whole-cue vote.

    Keep every fragment context-only. Prove the aggregate coverage only when
    the original clocks and the normalized character positions meet exactly.
    """
    parts = {}
    for row in rows:
        owner = row.get('reference')
        if (not owner or row.get('ownership_reason') != 'partial_reference_agreement_does_not_delete_unobserved_words'
                or row.get('ownership') in {'needs_confirmation', 'other_source_context'}
                or row.get('projection_basis') == 'frozen_caption_source_interval'
                or row.get('reference_speaker_id') not in ('', None, row.get('cue_speaker_id'))):
            return False
        span = tuple(row.get(k) for k in ('start_ms','end_ms','cue_text_start','cue_text_end'))
        if (any(type(x) is not int for x in span) or span[0] >= span[1] or span[2] >= span[3]
                or (row.get('original_start_ms'), row.get('original_end_ms')) != span[:2]
                or parts.setdefault(owner, span) != span):
            return False
    if len(parts) < 2:
        return False
    first = rows[0]
    if any(any(row.get(k) != first.get(k) for k in
               ('cue_id', 'cue_speaker_id', 'cue_start_ms', 'cue_end_ms', 'cue_text_length'))
           for row in rows):
        return False
    clock, text = first.get('cue_start_ms'), 0
    for a, b, i, j in sorted(parts.values()):
        if (a, i) != (clock, text):
            return False
        clock, text = b, j
    return (clock, text) == (first.get('cue_end_ms'), first.get('cue_text_length'))


def coverage_summary(hypotheses):
    from ..subtitle_rules.studio_qc import normalize_spoken_text
    rows = [dict(row) for row in hypotheses or () if isinstance(row, Mapping)]
    rows = [dict(row, model=independent_model(row.get('model') or row.get('source')))
            for row in rows]
    rows = [row for row in rows if row['model']]
    unique = {}
    for row in rows:
        key = (row['model'], str(row.get('text') or ''), row.get('start_ms'),
               row.get('end_ms'), row.get('reference'))
        unique.setdefault(key, row)
    rows = list(unique.values())
    present = set(row['model'] for row in rows)
    intervals = defaultdict(list)
    timed_rows = [row for row in rows if row.get('cue_end_ms') is not None]
    spans = []
    if timed_rows:
        start = min(int(row['cue_start_ms']) for row in timed_rows)
        end = max(int(row['cue_end_ms']) for row in timed_rows)
        points = {start, end}
        for row in timed_rows:
            left, right = max(start, int(row['start_ms'])), min(end, int(row['end_ms']))
            if right > left:
                intervals[row['model']].append((left, right))
                points.update((left, right))
        ordered = sorted(points)
        for left, right in zip(ordered, ordered[1:]):
            supporting = sorted(model for model, ranges in intervals.items()
                if any(a <= left and right <= b for a, b in ranges))
            spans.append(dict(start_ms=left, end_ms=right, models=supporting, source_count=len(supporting)))
        minimum = min((span['source_count'] for span in spans), default=0)
        maximum = max((span['source_count'] for span in spans), default=0)
    else:
        minimum = maximum = len(present)
    temporal_minimum = minimum
    # Keep text ranges distinct from time spans. A full clipped time window
    # cannot guarantee independent support for words lost during projection.
    text_intervals = defaultdict(list)
    text_length = max((int(row.get('cue_text_length') or 0) for row in rows), default=0)
    for row in rows:
        left, right = row.get('cue_text_start'), row.get('cue_text_end')
        if left is not None and right is not None and 0 <= int(left) < int(right) <= text_length:
            text_intervals[row['model']].append((int(left), int(right)))
    text_spans = []
    current_text_supported = None
    if text_intervals and text_length:
        points = {0, text_length}
        points.update(point for ranges in text_intervals.values() for pair in ranges for point in pair)
        ordered = sorted(points)
        for left, right in zip(ordered, ordered[1:]):
            supporting = sorted(model for model, ranges in text_intervals.items()
                if any(a <= left and right <= b for a, b in ranges))
            text_spans.append(dict(normalized_char_start=left, normalized_char_end=right,
                models=supporting, source_count=len(supporting)))
        text_minimum = min(span['source_count'] for span in text_spans)
        minimum = min(minimum, text_minimum)
        current_text_supported = text_minimum > 0
    grouped = defaultdict(list)
    for row in rows:
        grouped[row['model']].append(row)
    # Compare each partial observation with its own aligned primary range.
    local_comparisons = [(normalize_spoken_text(row.get('text') or ''), normalize_spoken_text(row.get('comparison_text') or ''))
        for row in rows if row.get('comparison_text')]
    texts = [''.join(normalize_spoken_text(row.get('text') or '') for row in model_rows)
             for model_rows in grouped.values()]
    known_texts = [value for value in texts if value]
    conflict = any(left != right for left, right in local_comparisons) if local_comparisons else len(set(known_texts)) > 1
    unknown_coverage = (any(row.get('coverage_unknown') for row in rows)
                        and not _complete_fragment_partition(rows))
    partial = bool((spans or text_spans) and minimum < len(present))
    return dict(models=sorted(present), known_count=len(present), minimum_count=minimum,
        maximum_count=maximum, spans=spans, text_spans=text_spans,
        temporal_minimum_count=temporal_minimum, current_text_supported=current_text_supported,
        conflict=conflict,
        missing=not present, partial=partial, coverage_unknown=unknown_coverage,
        agreement=bool(present and known_texts and not conflict),
        single_source=bool(minimum == maximum == 1 and not unknown_coverage))


def annotate_suggestions(project, cue, suggestions):
    """Runtime provenance; no persisted project format or recognition schema change."""
    from dataclasses import replace
    if cue is None: return ()
    observations = None
    result=[]
    for row in suggestions:
        options=[]
        for option in row.options:
            provenance=[]
            if row.kind == 'model':
                from ..subtitle_rules.review_suggestions import _content
                if len(_content(option.text or '')) < len(_content(row.original)):
                    if observations is None: observations=cue_source_hypotheses(project,cue)
                    supported = [observed for observed in observations
                        if not observed.get('context_only') and not observed.get('coverage_unknown')
                        and observed.get('cue_text_start')==0
                        and observed.get('cue_text_end')==observed.get('cue_text_length')
                        and (not option.sources or MODEL_LABELS.get(observed['model'],observed['model']) in option.sources
                             or observed['model'] in option.sources)]
                    if not supported:continue
                if observations is None: observations=cue_source_hypotheses(project,cue)
                for observed in observations:
                    if observed.get('context_only'):continue
                    label=MODEL_LABELS.get(observed['model'],observed['model'])
                    if option.sources and label not in option.sources and observed['model'] not in option.sources:continue
                    from difflib import SequenceMatcher
                    from ..subtitle_rules.review_suggestions import _map
                    operations=SequenceMatcher(None,cue.text,str(observed.get('text') or ''),autojunk=False).get_opcodes()
                    offered=str(observed.get('text') or '')[_map(operations,row.start):_map(operations,row.end)]
                    if offered != option.text:continue
                    provenance.append(tuple(dict(cue_id=cue.id,speaker_id=cue.speaker_id,
                        reference=observed['reference'],model=observed['model'],
                        start_ms=observed['start_ms'],end_ms=observed['end_ms'],
                        reference_text=observed.get('observed_text',observed['text']),
                        reference_speaker_id=observed.get('speaker_id',''),
                        suggestion_type=row.kind,reason=observed.get('ownership_reason','same_source_local_range')).items()))
            else:
                provenance.append(tuple(dict(cue_id=cue.id,speaker_id=cue.speaker_id,
                    start_ms=cue.start_ms,end_ms=cue.end_ms,suggestion_type=row.kind,
                    reason='confirmed_glossary' if row.kind=='glossary' else 'explicit_pronoun_tool').items()))
            if row.kind=='model' and option.sources and not provenance:continue
            options.append(replace(option,provenance=tuple(provenance)))
        if options:result.append(replace(row,options=tuple(options)))
    return tuple(result)


def current_suggestion_option(project,cue,row,index):
    if cue is None or not 0 <= index < len(row.options):return False
    accepted=annotate_suggestions(project,cue,(row,))
    if not accepted:return False
    selected=row.options[index]
    return any((value.text,value.operation,value.sources)==(selected.text,selected.operation,selected.sources)
        and (not selected.provenance or selected.provenance==value.provenance) for value in accepted[0].options)
