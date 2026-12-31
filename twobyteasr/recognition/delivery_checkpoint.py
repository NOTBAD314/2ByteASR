"""Retry final translation/project/report publication without repeating ASR."""
from __future__ import annotations

import copy
import time

from .task_journal import public_config, digest

_FIELDS = ('task_language', 'requested_language', 'language_evidence', 'language_mode', 'language_decision',
           'review_items', 'speech_coverage', 'speaker_recovery', 'transcript_acceptance', 'terminology_status', 'polishing_summary',
           'asr_manifest_key', 'asr_provisional_cues', 'recognition_snapshot', 'media_identity', 'studio_project_path',
           'grouping_pending')


def dependency(context):
    import subtitle_core
    from ..providers.asr_provider_snapshot import GROUP_CACHE_VERSION,GROUP_PROMPT_VERSION,POLISH_PROMPT_VERSION
    from ..subtitle_rules.segmentation_profiles import VERSION as LANGUAGE_RULE_VERSION
    from ..subtitle_rules.number_fidelity import RULE_VERSION as NUMBER_RULE_VERSION
    from ..glossary.source_review_policy import VERSION as review_policy
    from .transcript_fidelity import RULE_VERSION as FIDELITY_RULE_VERSION
    settings = public_config(context.asr_settings_snapshot)
    switches = settings.get('switches', {})
    if switches.get('grouping_ai_editor') is False:
        switches.pop('grouping_ai_editor')
    if switches.get('background_lyrics') is True:
        switches.pop('background_lyrics')
    # Throughput and rerun switches do not change the already computed text.
    for key in ('performance', 'cache', 'updates', 'ui', 'storage'):
        settings.pop(key, None)
    dependency = {'version': 2, 'input': context.media_identity.get('fingerprint'),
            'rules':{'group_cache':GROUP_CACHE_VERSION,'group_prompt':GROUP_PROMPT_VERSION,
                     'polish_prompt':POLISH_PROMPT_VERSION,'language':LANGUAGE_RULE_VERSION,
                     'numbers':NUMBER_RULE_VERSION,'fidelity':FIDELITY_RULE_VERSION,'review_policy':review_policy,
                     'timing':getattr(subtitle_core,'TIMING_LOGIC_VERSION','')},
            'settings': settings, 'language': context.requested_language,
            'output': context.subtitle_output, 'translation': context.translation_script,
            'script': context.chinese_script, 'glossary': (context.glossary_snapshot.to_dict()
                if context.glossary_snapshot is not None else {})}
    from . import mai_boundaries
    if mai_boundaries.enabled(context, subtitle_core):
        dependency['rules']['timing'] = [dependency['rules']['timing'], mai_boundaries.PAUSE_VERSION,
                                         mai_boundaries.DISPLAY_VERSION]
    if switches.get('enable_ai_polish', True):
        from .polish_input_windows import MAX_SECONDS, MAX_CHARACTERS
        dependency['rules']['polish_input_limits'] = [MAX_SECONDS, MAX_CHARACTERS]
    models = settings.get('models') or {}
    if models.get('firered_asr_backend') == 'local' or models.get('primary_asr_backend') == 'firered':
        from .firered_checkpoints import VERSION
        dependency['rules']['firered_evidence'] = VERSION
    return dependency


def save(context, legacy, arguments, *, translation=None):
    journal = getattr(context, 'task_journal', None)
    if journal is None:
        return
    values = {k:v for k,v in arguments.items() if k not in {'legacy','runtime_context','started','cues','segments'}}
    values['cues'] = legacy.serialize_cues(arguments['cues'])
    for row, cue in zip(values['cues'], arguments['cues']):
        if hasattr(cue, 'forced_alignment'):
            row['forced_alignment'] = copy.deepcopy(cue.forced_alignment)
    values['segments'] = legacy.serialize_segments(arguments['segments'])
    for row, segment in zip(values['segments'], arguments['segments']):
        if hasattr(segment, 'caption_arbitration'):
            row['caption_arbitration'] = copy.deepcopy(segment.caption_arbitration)
    report = getattr(legacy.task_reporting, '_active_report', None) or {}
    payload = {'arguments': values, 'context': {k:copy.deepcopy(getattr(context,k)) for k in _FIELDS if hasattr(context,k)},
               'report': {k:copy.deepcopy(v) for k,v in report.items() if k != 'events'}, 'translation': translation}
    if translation is not None:
        from .translation_overlap import stored_binding
        from ..subtitle_rules.recognition_translation import metadata_complete
        payload['translation_binding'] = stored_binding(arguments['cues'], context)
        payload['translation_complete'] = metadata_complete(translation, arguments['cues'], context)
        payload['translation_owner'] = _translation_owner(context)
    journal.publish(f'delivery:{context.media_index}', payload, dependency(context))


def _translation_owner(context):
    return digest([getattr(context, 'job_id', ''), context.media_index,
                   (context.media_identity or {}).get('fingerprint'),
                   str(getattr(context, 'studio_project_path', '') or '')])



def load(context):
    journal = getattr(context, 'task_journal', None)
    if not journal or not getattr(context, 'resume', False) or context.retry_incomplete:
        return None
    key = f'delivery:{context.media_index}'
    binding = dependency(context)
    payload = journal.load_artifact(key, binding)
    # A delivery retry publishes the already accepted text, never a new
    # recognition. Only the exact artifact recorded by an older rule may be resumed.
    from ..subtitle_rules.number_fidelity import OLDER_RULE_VERSIONS, RULE_VERSION
    for numbers in OLDER_RULE_VERSIONS if not payload and binding["rules"].get("numbers") == RULE_VERSION else ():
        receipt = journal.record["task"]["artifacts"].get(key)
        old = copy.deepcopy(binding)
        old["rules"]["numbers"] = numbers
        if receipt and receipt.get("dependency") == digest(old):
            payload = journal.load_artifact(key, old)
            if not payload or digest(payload) != receipt.get("sha256"):
                raise ValueError("旧版交付检查点损坏，已保留原始记录。")
            break
    if payload:
        from .caption_arbitration import placeholder_transcript
        if any(placeholder_transcript(row.get('text')) for row in payload['arguments']['segments']):
            # Reject only this polluted artifact; raw ASR/unaffected stage
            # caches are retained for delivery without paid retranscription.
            return None
    return payload


def resume(context, legacy, payload):
    from .pipeline_runtime import complete_media_run
    owner = payload.get('translation_owner')
    if owner and getattr(context, 'studio_project_path', '') and owner != _translation_owner(context):
        raise ValueError('交付记录属于另一个任务或工程，请重新核对。')
    arguments = dict(payload['arguments'])
    arguments['cues'] = legacy.deserialize_cues(arguments['cues'])
    arguments['segments'] = legacy.deserialize_segments(arguments['segments'])
    for cue, row in zip(arguments['cues'], payload['arguments']['cues']):
        if 'forced_alignment' in row:
            cue.forced_alignment = row['forced_alignment']
    for segment, row in zip(arguments['segments'], payload['arguments']['segments']):
        if 'caption_arbitration' in row:
            segment.caption_arbitration = row['caption_arbitration']
    for key, value in payload['context'].items():
        setattr(context, key, value)
    # The compatibility facade keeps aliases to mutable runtime lists. Rebind
    # them after restoring a checkpoint, or review/failure records disappear
    # from the final report even though they still exist on the context.
    from .run_context import sync_legacy_runtime
    sync_legacy_runtime(legacy,context)
    from .shard_identity import repair_terminal
    if repair_terminal(arguments['segments'],arguments['cues'],context.task_journal.record['task'].get('remote_requests',{})):
        from pathlib import Path
        context.studio_project_path=str(Path(context.studio_project_path).parent/'recovered-evidence'/'project.2byteproj')
        legacy.record_run_event('delivery_source_ids_recovered',segments=len(arguments['segments']),model_calls=0)
    legacy.task_reporting._active_report = dict(payload['report'], events=[])
    legacy.task_reporting._active_report['status'] = 'running'
    if context.polishing_summary:
        legacy.task_reporting._active_report['polishing_summary']=copy.deepcopy(context.polishing_summary)
    # Use the same identity as the overlap producer and the finalizer. Even
    # an absent translation is a recovery, not a new paid task.
    from .translation_overlap import binding
    context.translation_ready = {"binding": binding(arguments["cues"], context),
                                 "metadata": payload.get("translation"), "delivery_resume": True,
                                 "recorded": payload.get("translation_binding"),
                                 "complete": payload.get("translation_complete") is True,
                                 "same_owner": bool(owner and owner == _translation_owner(context))}
    try:
        arguments.update(legacy=legacy, runtime_context=context, started=time.perf_counter())
        legacy.record_run_event('delivery_checkpoint_resumed', cues=len(arguments['cues']), model_calls=0)
        return complete_media_run(**arguments)
    finally:
        context.translation_ready = None


def all_ready(context, paths, *, progress=None):
    """Check the real input before bypassing model/environment preparation."""
    if not context.resume or context.recognition_snapshot or not paths:
        return False
    from .recognition_result import media_identity_for_task
    previous=(context.media_index,context.media_identity)
    try:
        for index,path in enumerate(paths,1):
            context.media_index=index
            context.media_identity=media_identity_for_task(path,context,progress=progress)
            from .grouping_checkpoint import load as load_grouping
            if load(context) is None and load_grouping(context) is None:
                return False
        return True
    finally:
        context.media_index,context.media_identity=previous
