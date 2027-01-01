"""Last boundary before a diagnostic leaves the local viewer.

A journal can predate the current scrubber. Rebuild public strings from
technical fields, including in nested attachments, rather than trusting its
message, client data, exception text, an arbitrary file name or a new key.
"""
from __future__ import annotations

import builtins
import re
import sys
from urllib.parse import unquote

from .event_log import _LABELS

_EVENTS = frozenset(_LABELS) | frozenset("""
    ai.fallback ai.validation async.exception audio.endpoint.lifecycle background.result background.start
    command.received command.result data.begin data.commit data.rollback diagnostics.loss diagnostics.mode
    diagnostics.observer diagnostics.range.empty diagnostics.records.unavailable diagnostics.retention
    export.end export.start gc.pause grouping.api.fallback gui.stall gui.stall.ongoing gui.hang.dump
    header.fixture host qt screens graphics modules input.received input.paint input.method.query
    media media.clock.position media.contract.probe.ready open.finished open.request operation.end operation.start
    playback.health playback.short.capture playback.tick player.command player.intent player.ipc player.modules
    player.state player.seek player.toggle playhead position.changed process.end process.failure process.start
    project.load project.loaded project.open project.save project.saved project.save.failed project.scale
    problem.marked python.exception python.log python.logging qt.message report.dialog report.save.dialog
    session.end session.start session.build startup.interactive studio.leave studio.open.stage studio.state
    subtitle.export subtitle.export.readback system.pause thread.exception timeline.paint timing.validation
    translation.links unraisable.exception video.export video.export.started video.export.completed
    video.export.cancelled video.export.failed video.export.warning video.export.studio.route
    video.export.export.config video.export.export.click video.export.target.validated video.export.button.clicked
    video.export.caption.pixels video.export.export.failure video.export.worker.started video.export.export.standstill
    view.applied view.begin view.failed view.refresh view.snapshot window.motion worker.fault native.fault
""".split())
_CODES = frozenset("""
    text_conflict parse_failure validation_failed before_publication after_publication published
    prepare_project prepare_subtitles render_video encode_audio timeout permission_denied cancelled
    input_media split_mismatch unsupported visible_difference service_unavailable
    unsupported_codec invalid_response invalid_json rate_limit stale_revision
""".split())
_EXCEPTIONS = frozenset(name for name, obj in vars(builtins).items()
                        if isinstance(obj, type) and issubclass(obj, BaseException)) | {
    'JSONDecodeError', 'GroupingContractError', 'MpvCommandError', 'MpvUnavailableError',
    'ProjectValidationError', 'TimeoutExpired', 'CalledProcessError', 'BadZipFile'}
_FUNCTIONS = frozenset("""
    run main paintEvent eventFilter closeEvent showEvent load save read write update render
    wait waitForReadyRead start exec parse_grouping_response processEvents _send emit <module>
""".split())
_MODULES = frozenset(module.rsplit('.', 1)[-1] + '.py' for module in tuple(sys.modules)
                     if module.startswith('twobyteasr.')) | frozenset(n + '.py' for n in sys.stdlib_module_names) | {
    'worker.py', 'reader.py', 'quick_start.py', 'subtitle_core.py', 'auto_asr.py', 'studio_video_canvas.py',
    'studio_mpv.py', 'studio_render.py', 'studio_project.py', 'grouping_contract.py'}
_MISSING = frozenset("""
    alias_key attachment budget collection environment export_manifest playback_capture readable
    selected_content serialization session_listing session_snapshot settings_serialization settings_summary
    attachment_truncated environment_records_limited_to_latest_64 invalid_event invalid_loss_counter
    invalid_or_partial_line invalid_readable_event invalid_selected_record invalid_setting_value
    invalid_settings_section missing_session_metadata no_events no_events_in_selected_range
    no_retained_unclean_session no_serializable_events optional_attachment_omitted playback_capture_exceeds_4MiB
    scan_limit selected_content_exceeds_256KiB size_limit writer_error invalid_record unterminated_final_line
    models settings switches subtitle_language recognition_language
""".split()) | _EXCEPTIONS
LOSSES = frozenset("""
    legacy_dropped coalesced_snapshots sampled_events debug_not_collected storm_suppressed critical_dropped
    queue_dropped evicted_dropped format_failed truncated_events rotated_files rotated_bytes write_failed
    writer_failed previous_tail_omitted_by_budget context_omitted_by_budget export_events_omitted_by_budget
    readable_omitted_by_budget
""".split())
_ID = re.compile(r'(?:(?:report|project|path|fingerprint)-[a-f0-9]{16}|'
                 r'(?:op|task|child|session|report|edit)-[a-z0-9]{1,12}|[a-z]{1,12}-(?:task|failure))$')
_VERSION = re.compile(r'\d+(?:\.\d+){1,5}(?:[+-][0-9a-z.]{1,20})?$')
_DATE = re.compile(r'\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?)?$')
_ENUMS = frozenset("""
    started completed failed cancelled skipped not_run waiting unknown observed accepted partial received
    running closed ended clean previous_not_cleanly_ended not_cleanly_ended retained not_observed
    UNVERIFIED PASS FAIL INFO DEBUG WARN ERROR CRITICAL MainThread legacy source daily release production
    stable development preview beta local build ok studio exports app worker player mpv gpu gpu-next no
    h264 hevc av1 vp9 prores libx264 libx265 aac opus wav flac mp4 mov mkv auto copy native advanced
    rust audio video published yuv420p yuv444p yuv420p10le yuv422p crf cbr vbr target limited
    d3d11va nvdec cuda vulkan dxva2 vaapi videotoolbox yes off on win32 Windows Linux Darwin
    deepseek openai qwen qwen_audio_4 qwen-audio-4-asr deepseek-flash deepseek-chat zh en ja ko
    true false x86_64 AMD64 arm64 enabled disabled available unavailable
    <omitted> <credential> <depth-limit> <redacted> <module>
""".split())
_IDS = frozenset("""
    session_id operation_id project_id report_id task_id parent_session_id parent_operation_id
    child_operation_id edit_session_id job_id directory session subtitle_id track_id selected_subtitle_id
""".split())
_LABELLED = frozenset("""
    event_name kind module action phase stage source status result level thread role performance_pass
    engine backend actual_encoder requested_encoder encoder codec container audio_codec pixel_format
    quality_mode output_kind preset profile language primary_asr_backend qwen_asr_backend firered_asr_backend
    polish_model polish_provider group_model group_provider hwdec-current current-vo video-codec
    exit_code exit_code_source native_dump_path previous_exit platform architecture
    channel build_channel error_code reason_code type function command purpose
""".split())
_NESTED = frozenset("""
    headers exception chain frames stacks native player audio video stats timeline before after media
    cues problems samples issue errors counters translation_links playback metrics timings build versions
    settings switches models requested_settings requested_encoder runtime last_encoding caption_canvas
    burn_in render_backend identity ui_delay_ms value coverage performance delays loop pending preview
    operation totals system environment resources memory output input codes sessions report frames_ms
""".split())


# A dictionary key can itself be a subtitle, custom effect or user-supplied
# label. An arbitrary lower-case key is not a public diagnostic field.
_FIELDS = _IDS | _LABELLED | _NESTED | frozenset('''
    format_version time monotonic_ms started ended started_at built build_time marked_at version
    python system_release app_version commit git_sha source_sha256 source_file_count dirty git_dirty
    packaged frozen pid thread_id request_id sequence revision_before revision_after revision index
    duration_ms total_ms elapsed_ms latency_ms wait_ms queue_ms delay_ms paint_ms render_ms cpu_ms
    slow generation bytes samples line errno winerror http_status body_characters api_key
    loss_count dropped previous_abnormal_tail context_only elapsed_seconds seconds count peak
    width height fps sample_rate channels video_track_count audio_track_count cue_count
    speaker_count subtitle_count speakers audio_tracks video_tracks source_epoch session_generation
    active_translation_sample_count valid_translation_sample_count translation_record_count
    translation_view_count characters translation_characters sampled sample_limit bitrate_kbps
    video_bitrate_kbps max_bitrate_kbps audio_bitrate_kbps audio_channels audio_sample_rate
    audio_bit_depth b_frames gop quality worker_pid enabled paused seeking position_ms start_ms end_ms
    source_ms project_ms playhead_ms project_playhead_ms media_duration_ms
    logical_cpus ram_gb rss_bytes cpu_s private_bytes available_bytes p50 p90 p95 p99 max min mean
    recovered failed complete partial ok epoch flags attempts attempt process_id signal returncode
    use_ai_grouping use_ai_polish subtitle_punctuation X-Request-ID decoder-frame-drop-count
    frame-drop-count vo-delayed-frame-count
'''.split())


# Explicit descriptions and checked caption attachments are the only prose
# fields. Hide the whole value when it contains account or path material so
# spaces, quoting and encoded separators cannot leave pieces behind.
_SENSITIVE = re.compile(
    r"(?i)(?:[a-z]:[\\/]|\\\\|/(?:users|home|tmp|private|var|mnt|media|opt)/|~/|%userprofile%|"
    r"(?:api[ _-]*key|access[ _-]*key|client[ _-]*secret|authorization|cookie|password|passwd|"
    r"token|密钥|密鑰|令牌|私钥|私鑰|api密钥|api金鑰|bearer\s+|secret\s*[:=]|key\s*[:=])|"
    r"(?:sk|xai|ghp|gho|github_pat|glpat|gsk)[_-][a-z0-9_-]{5,}|"
    r"(?:AKIA|AIza|LTAI|ya29\.|eyJ)[a-z0-9_.-]{10,}|[a-z0-9_-]{24,})")


def explicit_text(value, sanitizer):
    if not isinstance(value, str):
        return ''
    candidate = value[:12000]
    for _ in range(3):
        if _SENSITIVE.search(candidate):
            return '<omitted>'
        decoded = unquote(candidate)
        if decoded == candidate:
            break
        candidate = decoded
    return sanitizer.string(value)


def selected_row(row, sanitizer):
    if not isinstance(row, dict):
        raise ValueError('invalid selected caption')
    result = {k: explicit_text(row.get(k), sanitizer) for k in ('subtitle_id', 'text', 'translation')}
    for key in ('start_ms', 'end_ms'):
        if type(row.get(key)) is int:
            result[key] = row[key]
    return result


def identity(value, sanitizer):
    if not isinstance(value, str) or not value:
        return None
    return value if _ID.fullmatch(value) else sanitizer.alias(value, 'fingerprint')


def module_name(path):
    name = path.replace('\\', '/').rsplit('/', 1)[-1]
    return name if name in _MODULES else '<module>'


def crash_lines(raw):
    """Faulthandler includes arbitrary trailing text and sometimes source paths."""
    for line in raw.splitlines():
        match = re.match(r'\s*File "([^"]+)", line (\d{1,8})\b', line)
        if match:
            yield f'File "{module_name(match[1])}", line {match[2]}'
        else:
            header = re.match(r'(?:Windows fatal exception(?:: access violation)?|Fatal Python error|'
                              r'(?:Current thread|Thread) 0x[0-9a-fA-F]{1,16}|Timeout \([\d:.]+\)|Stack )', line)
            if header:
                yield header[0]


def _string(key, value, sanitizer):
    if key in ('subtitle_id', 'track_id', 'selected_subtitle_id'):
        return sanitizer.alias('track-or-cue:' + value, 'fingerprint')
    if key in _IDS:
        return identity(value, sanitizer)
    if key in ('time', 'started', 'ended', 'started_at', 'built', 'build_time', 'marked_at'):
        return value if _DATE.fullmatch(value) else 'unknown'
    if key in ('version', 'app_version', 'python', 'system_release'):
        return value if _VERSION.fullmatch(value) else 'unknown'
    if key in ('commit', 'git_sha', 'source_sha256'):
        return value if re.fullmatch(r'(?:[a-fA-F0-9]{7,64}|confirmed)', value) else 'unknown'
    if key in ('event_name', 'kind'):
        return value if value.lower().replace('_', '.') in _EVENTS else sanitizer.alias('event:' + value, 'fingerprint')
    if key == 'X-Request-ID':
        return value if re.fullmatch(r'public-[a-z]{1,24}', value) else sanitizer.alias('header:' + value, 'fingerprint')
    if key == 'hwdec-current' and value.removesuffix('-copy') in _ENUMS:
        return value
    if key == 'module' and value.endswith('.py'):
        return module_name(value)
    if key == 'frames':
        frame = re.fullmatch(r'([a-z_]+\.py):(\d{1,8}):([a-z_]{1,60}|<module>)', value)
        if not frame:
            return '<omitted>'
        function = frame[3] if frame[3] in _FUNCTIONS else '<omitted>'
        return f'{module_name(frame[1])}:{frame[2]}:{function}'
    if key == 'type' and value in _EXCEPTIONS:
        return value
    if key == 'function' and value in _FUNCTIONS:
        return value
    if key in ('action', 'command', 'purpose'):
        from .support_triage import ACTION_LABELS, COMMAND_LABELS, PROCESS_NAMES
        if value in ACTION_LABELS or value in COMMAND_LABELS or value in PROCESS_NAMES:
            return value
    if key in ('error_code', 'reason_code', 'phase', 'stage'):
        return value if value in _CODES or value in _ENUMS else sanitizer.alias('code:' + value, 'fingerprint')
    if key in ('actual_encoder', 'encoder', 'requested_encoder') and re.fullmatch(
            r'(?:h264|hevc|av1)_(?:nvenc|amf|qsv|videotoolbox)', value):
        return value
    if key in _LABELLED and value in _ENUMS:
        return value
    return '<omitted>'


def technical(mapping, sanitizer):
    """Project both journals and optional attachments onto known technical fields."""
    def take(key, item):
        if item is None or type(item) is bool:
            return item
        if type(item) in (int, float):
            if key in _IDS or (key in _LABELLED and key != 'exit_code') or key in ('api_key', 'time', 'git_sha', 'source_sha256'):
                return '<omitted>'
            return item
        if isinstance(item, str):
            return _string(key, item, sanitizer)
        if isinstance(item, list):
            return [take(key, x) for x in item[:64]]
        if isinstance(item, dict):
            return technical(item, sanitizer)
        return None
    result = {}
    for key, item in mapping.items():
        if key not in _FIELDS:
            continue
        if isinstance(item, (dict, list)) and key not in _NESTED:
            continue
        if key == 'exception' and not isinstance(item, dict):
            continue
        if key in ('chain', 'stacks'):
            if not isinstance(item, list):
                continue
            item = [entry for entry in item if isinstance(entry, dict)]
        result[key] = take(key, item)
    if 'event_name' in result:
        result['message'] = _LABELS.get(result['event_name'], '技術狀態記錄')
    return result


def missing(rows, sanitizer):
    """Only our own reason codes, never names of files or broken user fields."""
    output = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item = {}
        for key in ('reason', 'stage', 'detail', 'field', 'line', 'sequence', 'bytes', 'omitted_bytes', 'task_id'):
            value = row.get(key)
            if type(value) is int and key in ('line', 'sequence', 'bytes', 'omitted_bytes'):
                item[key] = value
            elif isinstance(value, str):
                if key == 'task_id':
                    item[key] = identity(value, sanitizer)
                elif value in _MISSING:
                    item[key] = value
        item.setdefault('reason', 'unknown')
        output.append(item)
    return output
