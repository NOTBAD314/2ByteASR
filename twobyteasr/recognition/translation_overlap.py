"""Translate an immutable text version while acoustic timing is refined."""
from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace
from dataclasses import replace
from ..glossary.translation_terms import normalize


def _inputs(cues, context, terms):
    return [context.task_language, context.subtitle_output, context.translation_script, terms,
            [(str(cue.cue_id), cue.text, str(getattr(cue, 'speaker', 'S00'))) for cue in cues]]


def binding(cues, context):
    # A queue can contain two films with identical subtitles. A timing
    # adjustment is harmless, changing the source or queue item is not.
    owner = (getattr(context, "job_id", ""), getattr(context, "media_index", None),
             (getattr(context, "media_identity", None) or {}).get("fingerprint"),
             str(getattr(context, "studio_project_path", "") or ""))
    material = [owner, context.task_language, context.subtitle_output, context.translation_script,
                normalize(context.translation_terminology),
                [(str(cue.cue_id), cue.text, str(getattr(cue, 'speaker', 'S00'))) for cue in cues]]
    return hashlib.sha256(json.dumps(material,ensure_ascii=False).encode('utf-8')).hexdigest()


def stored_binding(cues, context):
    """What a finished translation was made from, kept beside it for after a restart.

    The task's own options come back from the journal in their public form
    (no credentials, no URL queries), so the terms are compared in that form.
    The style is not one of those options: it is the one chosen at the moment.
    """
    from .task_journal import digest, public_config
    from ..subtitle_rules.translation_styles import default_style, style_digest
    terms = public_config(normalize(context.translation_terminology))
    style = style_digest(default_style(context.translation_script).get('prompt'))
    return digest([*_inputs(cues, context, terms), style])


class TranslationTask:
    def __init__(self, cues, context, legacy):
        from .run_context import ContextExecutor
        self.live_context, self.legacy = context, legacy
        self.context = replace(context, root_context=getattr(context,"root_context",None) or context,
            translation_terminology=normalize(context.translation_terminology))
        self.binding = binding(cues, context)
        # Only translation's actual inputs: no project/evidence deep copy.
        frozen = [SimpleNamespace(cue_id=cue.cue_id, text=cue.text, start=cue.start, end=cue.end,
                                  speaker=str(getattr(cue,'speaker','S00'))) for cue in cues]
        self.pool = ContextExecutor(max_workers=1,thread_name_prefix='ready-translation')
        self.future = self.pool.submit(self._run, frozen)

    def _run(self, cues):
        from .pipeline_activity import work
        from ..subtitle_rules.recognition_translation import translate_runtime_cues
        with self.legacy.capture_review_items() as reviews:
            with work(self.legacy, 'translation', '字幕翻译', total=len(cues)):
                result = translate_runtime_cues(cues, self.context, self.legacy)
        return result, list(reviews)

    def result(self, cues):
        from .run_context import context_is_current
        value, reviews = self.future.result()
        if not context_is_current(self.live_context) or binding(cues,self.live_context) != self.binding:
            self.legacy.record_run_event('translation_late_result_rejected', input_version=self.binding)
            return None
        self.legacy.extend_review_items(reviews)
        return value

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)


def start(cues, context, legacy):
    if context.subtitle_output == 'original' or not cues:
        return None
    return TranslationTask(cues,context,legacy)
