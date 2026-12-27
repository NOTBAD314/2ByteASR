"""Drive the application's own entry points against the loopback service and record what happened.

Four entries, none of them the "test connection" button:

* ``run_client``    provider_for_stage(...).complete / structured_complete
* ``run_refine``    the workbench's AI line breaking, with the worker's own arguments
* ``run_proofread`` the correction pass (polish_subtitles)
* ``run_grouping``  the AI line breaking inside a recognition task (group_subtitles)

Every run also has a second loopback service, the decoy, configured as the *other* text role.
A request that lands there means the application switched service.
"""
from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

try:
    from .loopback_service import LoopbackService
except ImportError:                                             # run as a plain script
    from loopback_service import LoopbackService

MODEL = 'qwen3.5-9b'
OTHER_MODEL = 'local-model-b'
DECOY_MODEL = 'decoy-model'
# Synthetic captions. Each has a word that occurs nowhere else, so a leak can be traced to its line.
CAPTIONS = ('今天先把蓝莓蛋糕放进烤箱', '然后我们去看望远镜店', '他说钥匙挂在门后面',
            '这次比赛大家要在接在厉', '下午三点记得收快递', '最后把阳台的灯关掉',
            '周末想去河边骑脚踏车', '晚饭就吃番茄鸡蛋面')
SECRET = '蓝莓蛋糕'                                             # from the first caption
WRONG, RIGHT = '在接在厉', '再接再厉'                           # planted in the fourth caption


@dataclass
class Seen:
    """The outcome of one run, in the terms the report uses."""
    posts: int = 0
    decoy_posts: int = 0
    asked: list = field(default_factory=list)                   # ids of each POST
    models: list = field(default_factory=list)
    formats: list = field(default_factory=list)
    adopted: dict = field(default_factory=dict)                 # id -> action or corrected text
    failed: dict = field(default_factory=dict)                  # id -> category
    status: str = ''
    error: str = ''
    category: str = ''
    texts: list = field(default_factory=list)                   # everything a user or a log could read
    seconds: float = 0.0
    circuit: str = ''
    result: object = None

    def resent_after_success(self, cue_ids) -> list:
        """Ids asked for again although an earlier reply had already settled them."""
        return [cue_id for cue_id in cue_ids if sum(cue_id in ids for ids in self.asked) > 1]

    def leaks(self, secret=SECRET) -> list:
        return [text for text in self.texts if secret in text]

    def brief(self) -> dict:
        return {'posts': self.posts, 'decoy_posts': self.decoy_posts, 'asked': [list(ids) for ids in self.asked],
                'adopted': sorted(map(str, self.adopted)), 'failed': {str(k): v for k, v in self.failed.items()},
                'status': self.status, 'category': self.category, 'circuit': self.circuit,
                'seconds': round(self.seconds, 1), 'leaks': len(self.leaks())}


def settings_for(group: str, polish: str | None = None, *, model=MODEL, polish_model=None) -> dict:
    """Two custom endpoints, one per text role, as the settings page stores them."""
    from twobyteasr.providers import llm_config
    polish = polish or group
    polish_model = polish_model or model
    models = {llm_config.ACTIVE_SERVICE_KEY: 'custom',
              llm_config.PROFILES_KEY: {'custom': dict(provider='custom', base_url=polish, model=polish_model,
                                                       protocol='openai_compatible_chat', transport='openai_compatible')}}
    for role, base, name in (('group', group, model), ('polish', polish, polish_model)):
        models.update({f'{role}_provider': 'custom', f'{role}_base_url': base, f'{role}_model': name,
                       f'{role}_protocol': 'openai_compatible_chat', f'{role}_transport': 'openai_compatible'})
    return {'switches': {'unified_glm_processing': False}, 'models': models}


@contextlib.contextmanager
def fresh_application(service=None):
    """One run must not inherit what another run taught the process-wide caches and breakers."""
    from twobyteasr.providers import llm_adapter, provider_service
    remembered = [getattr(llm_adapter, name) for name in ('_RESPONSE_FORMAT_REJECTED', '_STREAM_USAGE_REJECTED')
                  if hasattr(llm_adapter, name)]
    before = provider_service.GLOBAL_PROVIDER_SERVICE
    for item in remembered:
        item.clear()
    provider_service.GLOBAL_PROVIDER_SERVICE = service or provider_service.ProviderService(workers=4)
    try:
        yield provider_service.GLOBAL_PROVIDER_SERVICE
    finally:
        provider_service.GLOBAL_PROVIDER_SERVICE = before
        for item in remembered:
            item.clear()


def _finish(seen: Seen, server, decoy, broker, printed='', events=()):
    seen.posts, seen.decoy_posts = server.posts, decoy.posts if decoy else 0
    seen.asked = server.asked()
    seen.models = [call.model for call in server.calls]
    seen.formats = [call.response_format for call in server.calls]
    seen.circuit = _circuit_state(broker)
    seen.texts += [text for text in (seen.error, printed, *events) if text]
    return seen


def _circuit_state(broker) -> str:
    """'' while nothing counted against the service, else the failure count and whether it is paused."""
    rows = [runtime for runtime in broker._runtimes.values() if runtime.failure_count]
    if not rows:
        return ''
    worst = max(rows, key=lambda runtime: runtime.failure_count)
    paused = worst.circuit_open_until > time.monotonic()
    return f"{worst.failure_count} counted{', paused' if paused else ''}"


def run_client(server, *, stage='polish', decoy=None, settings=None, structured=None, messages=None, broker=None, **options):
    """One call through provider_for_stage. ``structured`` is a schema, or None for plain text."""
    from twobyteasr.providers.ai_providers import provider_for_stage
    settings = settings or (settings_for(decoy.base if decoy else server.base, server.base) if stage == 'polish'
                            else settings_for(server.base, decoy.base if decoy else server.base))
    messages = messages or [{'role': 'user', 'content': '只返回 JSON：' + CAPTIONS[0]}]
    options = {'max_tokens': 400, 'temperature': 0.0, 'timeout': 5, 'request_diagnostics': {}, **options}
    seen = Seen()
    scope = contextlib.nullcontext(broker) if broker is not None else fresh_application()
    with scope as current:
        client = (current.client_for_stage(settings, stage) if broker is not None else provider_for_stage(settings, stage))
        started = time.monotonic()
        try:
            seen.result = (client.structured_complete(messages, structured, **options) if structured is not None
                           else client.complete(messages, **options))
            seen.status = 'completed'
        except TypeError:
            raise                                               # a wrong call from the lab is not an outcome
        except Exception as exc:
            seen.status, seen.error, seen.category = 'failed', str(exc), str(getattr(exc, 'category', ''))
        seen.seconds = time.monotonic() - started
        seen.texts.append(json.dumps(options['request_diagnostics'], ensure_ascii=False, default=str))
        return _finish(seen, server, decoy, current)


def cues(count=4, texts=CAPTIONS):
    from twobyteasr.projects.studio_project import StudioCue
    # Different speakers, so each caption stays its own range and its id is what goes on the wire.
    return [StudioCue(f'c{i + 1}', i * 4000, i * 4000 + 2500, texts[i % len(texts)], speaker_id=f'S{i:02d}')
            for i in range(count)]


def run_refine(server, *, count=4, decoy=None, settings=None, cancel=None, rows=None, broker=None, **options):
    """What SentenceRefineWorker.run asks for, without the window around it."""
    from twobyteasr.subtitle_rules.sentence_refine import refine_cues_with_llm
    rows = rows or cues(count)
    options = {'boundary_only': True, 'max_attempts': 3, 'max_extra_calls': min(32, max(4, len(rows) // 20 + 2)),
               'max_extra_tokens': min(100000, max(14000, 160 * len(rows))), **options}
    settings = settings or settings_for(server.base, decoy.base if decoy else server.base, polish_model=DECOY_MODEL)
    seen = Seen()
    scope = contextlib.nullcontext(broker) if broker is not None else fresh_application()
    with scope as current:
        started = time.monotonic()
        try:
            outcome = refine_cues_with_llm(rows, runtime_settings=settings, cancel_check=cancel, **options)
        except TypeError:
            raise                                               # a wrong call from the lab is not an outcome
        except Exception as exc:
            seen.status, seen.error, seen.category = 'raised', str(exc), str(getattr(exc, 'category', ''))
        else:
            seen.result, seen.status, seen.error = outcome, outcome.llm_status, outcome.llm_error
            seen.adopted = {action.cue_id: action.action for action in outcome.actions}
            seen.failed = {row['range_id']: row.get('category', '') for row in outcome.results.values()
                           if row['status'] != 'validated'}
            seen.category = ', '.join(sorted(set(seen.failed.values())))
            seen.texts += [str(row.get('error') or '') for row in outcome.results.values()]
            seen.texts += [json.dumps(_said_by_service(r), ensure_ascii=False, default=str) for r in outcome.requests]
        seen.seconds = time.monotonic() - started
        return _finish(seen, server, decoy, current)


def _said_by_service(receipt) -> dict:
    """The error of one request and what the service's own error object said."""
    boundary = (receipt.get('transport') or {}).get('response_boundary') or {}
    return {'error': receipt.get('error'), 'provider_error': boundary.get('provider_error'),
            'provider_error_message': boundary.get('provider_error_message')}


class CancelToken:
    def __init__(self):
        self._event = threading.Event()

    @property
    def is_cancelled(self):
        return self._event.is_set()

    def cancel(self):
        self._event.set()

    def raise_if_cancelled(self):
        if self.is_cancelled:
            from twobyteasr.recognition.service import CancelledError
            raise CancelledError('cancelled')


def segments(count=4, texts=CAPTIONS, spacing=4.0):
    from twobyteasr.recognition.transcript_data import SpeechSegment
    # Both other recognisers heard the planted misspelling correctly, so the correction has evidence.
    return [SpeechSegment(i + 1, i * spacing, i * spacing + 2.5, texts[i % len(texts)], 0.95, [], speaker=f'S{i:02d}',
                          qwen_asr_text=texts[i % len(texts)].replace(WRONG, RIGHT),
                          firered_text=texts[i % len(texts)].replace(WRONG, RIGHT))
            for i in range(count)]


def _task_context(settings, stage, token, total):
    """What a recognition task freezes at its start for one text role."""
    from twobyteasr.providers.asr_provider_snapshot import TimeoutPolicy, resolve_provider_snapshot
    from twobyteasr.recognition.run_context import RuntimeContext
    policy = TimeoutPolicy(connect=5, read_idle=total, total=total, queue=total)
    log = Path(tempfile.mkdtemp(prefix='protocol-lab-')) / 'events.jsonl'
    context = RuntimeContext(event_log_path=str(log), cancellation_token=token)
    context.asr_settings_snapshot = settings
    context.provider_snapshots = {stage: resolve_provider_snapshot(settings, timeout_policy=policy, stage=stage)}
    return context, log


def _said_in_task(context, log) -> list:
    """The event log and the review list keep the caption itself on purpose; only what the service
    said back is a leak, so the caption fields are left out before looking for one."""
    rows = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []
    named = ('event', 'error', 'reason', 'message', 'provider_error', 'error_message')
    return [json.dumps({key: row.get(key) for key in named if key in row}, ensure_ascii=False) for row in rows] + [
        str(item.get('detail') or '') for item in context.review_items]


def run_grouping(server, *, count=40, decoy=None, settings=None, token=None, rows=None, total=20.0, broker=None):
    """group_subtitles for a Chinese task; 40 lines make four requests that run side by side."""
    import subtitle_core as core
    from twobyteasr.recognition.run_context import activate_runtime_context
    from twobyteasr.subtitle_rules.grouping import group_subtitles
    rows = rows or segments(count, texts=[a + b for a, b in zip(CAPTIONS, CAPTIONS[1:] + CAPTIONS[:1])], spacing=8.0)
    settings = settings or settings_for(server.base, decoy.base if decoy else server.base)
    seen, printed = Seen(), io.StringIO()
    context, log = _task_context(settings, 'group', token, total)
    context.task_language = 'zh'
    scope = contextlib.nullcontext(broker) if broker is not None else fresh_application()
    with scope as current, activate_runtime_context(context, legacy=core), contextlib.redirect_stdout(printed):
        started = time.monotonic()
        try:
            lines = group_subtitles(rows, use_ai=True)
        except TypeError:
            raise                                               # a wrong call from the lab is not an outcome
        except Exception as exc:
            seen.status, seen.error = 'raised', str(exc)
            seen.category = str(getattr(exc, 'category', '')) or type(exc).__name__
        else:
            seen.result, seen.status = lines, 'completed'
            waiting = {source for item in context.review_items if item.get('category') == '断句待重试'
                       for source in item.get('source_segment_ids') or ()}
            seen.failed = {source: 'waiting' for source in sorted(waiting)}
            seen.adopted = {row.segment_id: row.text for row in rows if row.segment_id not in waiting}
        seen.seconds = time.monotonic() - started
        _finish(seen, server, decoy, current)
    seen.texts += [printed.getvalue(), *_said_in_task(context, log)]
    return seen


def run_proofread(server, *, count=4, decoy=None, settings=None, token=None, rows=None, total=20.0, cache=None,
                  broker=None):
    """polish_subtitles with the role snapshot a recognition task freezes at its start."""
    import subtitle_core as core
    from twobyteasr.recognition.run_context import activate_runtime_context
    from twobyteasr.subtitle_rules.polishing import polish_subtitles
    rows = rows or segments(count)
    settings = settings or settings_for(decoy.base if decoy else server.base, server.base)
    seen, printed = Seen(), io.StringIO()
    context, log = _task_context(settings, 'polish', token, total)
    if cache:
        cache = {'cache_dir': str(cache), 'identity': {'hash': 'protocol-lab'}}
    scope = contextlib.nullcontext(broker) if broker is not None else fresh_application()
    with scope as current, activate_runtime_context(context, legacy=core), contextlib.redirect_stdout(printed):
        started = time.monotonic()
        try:
            polished, summary = _polished(polish_subtitles(rows, '合成素材', cache))
        except TypeError:
            raise                                               # a wrong call from the lab is not an outcome
        except Exception as exc:
            seen.status, seen.error = 'raised', str(exc)
            seen.category = str(getattr(exc, 'category', '')) or type(exc).__name__
        else:
            seen.result, seen.status = summary, 'completed'
            for row in polished:
                receipt = row.caption_arbitration.get('terminology_polish') or {}
                if receipt.get('response_state') == 'fallback':
                    seen.failed[row.segment_id] = receipt.get('failure_category', '')
                elif str(receipt.get('response_state', '')).startswith('validated'):
                    seen.adopted[row.segment_id] = row.text
            # Lines of a batch that was never sent have no receipt; the summary of the task names them.
            for row in (json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()):
                for line in row.get('fallback_ids') or () if row.get('event') == 'polishing_summary' else ():
                    if line not in seen.adopted:
                        seen.failed.setdefault(line, 'not_sent')
            seen.category = ', '.join(sorted(set(seen.failed.values())))
        seen.seconds = time.monotonic() - started
        _finish(seen, server, decoy, current)
    seen.texts += [printed.getvalue(), *_said_in_task(context, log)]
    return seen


def _polished(answer):
    if isinstance(answer, tuple):
        return answer[0], answer[1] if len(answer) > 1 else None
    return answer, None


def run_queue(server, files, *, broker=None):
    """The recognition queue itself over several files. Sound recognition is replaced; line breaking
    of every file goes through last_good_result and group_subtitles to the service, as in a real run."""
    from tests.test_service_layer import FakeLegacy, FakePipeline, run_media_queue
    import subtitle_core as core
    from twobyteasr.recognition import last_good_result
    from twobyteasr.recognition.run_context import activate_runtime_context
    from twobyteasr.recognition.service import RunOptions
    from twobyteasr.subtitle_rules.grouping import group_subtitles
    folder, settings = Path(tempfile.mkdtemp(prefix='protocol-lab-queue-')), settings_for(server.base)
    lines = {}

    class Pipeline(FakePipeline):
        def process_media(self, media_path, *args):
            rows = segments(40, texts=[a + b for a, b in zip(CAPTIONS, CAPTIONS[1:] + CAPTIONS[:1])], spacing=8.0)
            context, _log = _task_context(settings, 'group', None, 20.0)
            context.task_language = 'zh'
            with activate_runtime_context(context, legacy=core):
                cues = last_good_result.grouped(lambda: group_subtitles(rows, use_ai=True), rows, core, context, True)
            lines[Path(media_path).name] = len(cues)
            return super().process_media(media_path, *args)

    media = []
    for name in files:
        (folder / name).write_bytes(b'synthetic')
        media.append(str(folder / name))
    scope = contextlib.nullcontext(broker) if broker is not None else fresh_application()
    with scope, contextlib.redirect_stdout(io.StringIO()):
        result = run_media_queue(media, RunOptions(), _legacy=FakeLegacy(folder), _pipeline=Pipeline(),
                                 _skip_environment_preflight=True)
    return [(Path(row.media_path).name, row.status, row.error) for row in result.results], lines
