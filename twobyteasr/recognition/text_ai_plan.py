"""One non-secret decision about optional text AI for a recognition task.

Formerly ``twobyteasr/recognition_plan.py``; not to be confused with
recognition_plans.py, which lists the user-selectable recognition presets.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TextAIPlan:
    polish: bool
    group: bool

    @property
    def roles(self) -> tuple[str, ...]:
        return tuple(role for role in ("polish", "group") if getattr(self, role))


def text_ai_plan(settings: dict, *, purpose: str = "final") -> TextAIPlan:
    switches = settings.get("switches", {})
    # Old configurations used unconditional polishing. Preserve that behavior
    # until the user explicitly turns it off; do not infer consent from keys.
    return TextAIPlan(
        polish=purpose != "analysis" and bool(switches.get("enable_ai_polish", True)),
        group=purpose != "analysis" and bool(switches.get("use_ai_grouping", True)),
    )


def bind_text_ai_snapshots(context, settings: dict, *, resolver=None) -> TextAIPlan:
    from ..providers.asr_provider_snapshot import resolve_provider_snapshot
    plan = text_ai_plan(settings, purpose=context.recognition_purpose)
    resolver = resolver or resolve_provider_snapshot
    roles = list(plan.roles)
    # Freeze the translator before a background job can observe a settings change.
    translating = getattr(context, 'subtitle_output', 'original') != 'original'
    context.local_translator = None
    if translating and context.recognition_purpose != 'analysis':
        from ..local_models import local_translation
        identity, choice = local_translation.selection()
        if getattr(context, 'translation_engine', '') not in ('', identity):
            raise local_translation.LocalServiceError('翻译引擎已更换或不可用，请重新选择后再翻译。')
        context.local_translator = choice
        context.translation_engine = identity
        if identity == 'local-missing':
            raise local_translation.LocalServiceError('本机翻译未就绪，请检查 Hy-MT3 模型和引擎。')
    # Only cloud translation and search borrow the polish service.
    if (context.recognition_purpose != 'analysis' and
            ((translating and context.local_translator is None) or
             bool(getattr(context, 'enable_term_search', False)))):
        if 'polish' not in roles:
            roles.append('polish')
    context.provider_snapshots = {role: resolver(settings, stage=role) for role in roles}
    context.provider_snapshot = context.provider_snapshots.get("group")
    return plan
