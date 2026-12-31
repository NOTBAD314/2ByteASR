"""Space and live delivery information shared by the page and the queue."""
from __future__ import annotations

import math
from pathlib import Path
import shutil
import time

from .export_checkpoints import RESERVE, segment_root, unavailable_reason


def as_number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n >= 0 else 0.
    except (ValueError, TypeError, OverflowError):
        return 0.


def capacity(size):
    if size >= 1024**3:
        return f'{size/1024**3:.1f} GiB'
    return f'{math.ceil(size/1024**2)} MiB'


def estimate(job):
    """Worst working set of the selected route, not a promise about CQ bytes."""
    from .parallel_export_policy import temporary_space_estimate
    s = job.settings
    if s.output_kind == 'audio':
        rate = max(48000, s.audio_sample_rate) * max(2, s.audio_channels) * 4
        return int(rate * (job.duration_seconds or 0) * 2), 0
    if s.quality_mode in {'limited', 'target'}:
        from dataclasses import replace
        # These are bitrate settings too. Only the estimate uses the peak.
        maximum = s.max_bitrate_kbps if s.quality_mode == 'limited' else s.bitrate_kbps
        job = replace(job, settings=replace(s, quality_mode='vbr', max_bitrate_kbps=maximum))
    budget = temporary_space_estimate(job)
    film = budget['video_bytes'] + budget['audio_bytes']
    required = budget['required_bytes']
    cache = film if s.incremental and not unavailable_reason(job) else 0
    return required, cache


def _volume(path):
    folder = Path(path)
    while not folder.is_dir() and folder != folder.parent:
        folder = folder.parent
    return folder


class SpaceWatch:
    """Sample only on the export worker. Never stat a network disk in a repaint."""
    def __init__(self, job):
        self.last = -math.inf
        self.warning = ''
        self.volumes = []
        output, cache = estimate(job)
        folder = _volume(Path(job.output_path).parent)
        if cache:
            data = _volume(segment_root(job))
            if folder.stat().st_dev == data.stat().st_dev:
                output += cache
            else:
                self.volumes.append(('断点缓存盘', data, cache + RESERVE))
        self.volumes.insert(0, ('输出盘', folder, output))
        self.reserve = RESERVE if cache else 16 * 1024**2
        self.summary = ''

    def check(self):
        now = time.monotonic()
        if now-self.last < 2:
            return self.warning
        first = self.last < 0
        self.last = now
        warnings, summary = [], []
        for label, folder, estimate_bytes in self.volumes:
            free = shutil.disk_usage(folder).free
            line = f'{label}预计需 {capacity(estimate_bytes)}，可用 {capacity(free)}'
            summary.append(line)
            if free < self.reserve:
                raise OSError(f'{label}空间不足，仅余 {capacity(free)}。请释放空间后重试，已保留原成片。')
            if first and free < estimate_bytes:
                warnings.append(line + '，空间可能不足')
            elif not first and free < max(self.reserve * 2, min(2 * 1024**3, estimate_bytes // 8)):
                warnings.append(f'{label}仅余 {capacity(free)}，请及时释放空间')
        self.summary = ' · '.join(summary)
        self.warning = ' · '.join(warnings)
        return self.warning


def observe_space(job, progress):
    """Queue, foreground and multi-output renders use the same disk checks."""
    watch = SpaceWatch(job)
    warned = watch.check()
    if not progress:
        return progress
    from .studio_render import export_progress
    progress(export_progress('prepare_project', stage_label='检查磁盘空间',
                             message=warned or watch.summary, space=watch.summary, space_warning=warned))

    def report(payload):
        if job.completion_metadata.get('published_monotonic') or payload.get('notice'):
            return progress(payload)
        warning = watch.check()
        return progress(dict(payload, space=watch.summary, space_warning=warning))
    return report


def advice_for(item):
    if item.status != 'Failed':
        return ''
    failure = item.job.export_context.get('failure') or {}
    # FFmpeg's appended generic suggestion itself mentions the disk.
    # Classify the cause only, never that footer.
    text = str(failure.get('reason') or item.error or '').strip().partition('\n')[0].casefold()
    if any(word in text for word in ('unrecognized option', 'option not found', 'error parsing option',
                                      'unknown option', 'unknown encoder', 'invalid encoder')):
        return '当前 FFmpeg 不支持这个编码参数。请核对编码设置与工具版本，修改参数后从导出页重新提交。'
    if any(word in text for word in ('空间不足', '磁盘已满', '磁盘空间不够', '无可用空间',
                                      'disk full', 'no space left', 'disk quota', 'errno 28', 'winerror 112')):
        return '清理输出盘和断点缓存盘，保留已完成段，再重试此项。'
    if item.restart_error:
        return item.restart_error
    if any(word in text for word in ('素材', '快照', '源文件', '字幕已', '字体')):
        return '核对素材和字幕，恢复送出时的版本或从工程重新送出。'
    if any(word in text for word in ('被占用', '被其它程序占用', 'permission denied', 'access is denied', 'winerror 32')):
        return '关闭占用文件的程序，检查输出目录的写入权限后重试。'
    if failure.get('suggestion'):
        return str(failure['suggestion'])
    if any(word in text for word in ('nvenc', '显卡', 'gpu')):
        return '关闭占用编码器的任务后重试，改用 CPU 会重新编码视频。'
    return '检查素材、编码器及输出目录是否可用，再重试此项。'


class DeliveryMeter:
    """Recent speed from adjacent media ticks; average includes this attempt's preparation."""
    def __init__(self, started):
        self.started = started
        self.anchor = None
        self.speed = None

    def update(self, job, payload, now):
        from .studio_render import parse_ffmpeg_out_time_seconds
        if payload.get('stage') != 'encode':
            return
        seconds = parse_ffmpeg_out_time_seconds(payload)
        duration = as_number(job.duration_seconds)
        if seconds is None or not duration:
            return
        value = min(duration, as_number(seconds))
        if self.anchor is None or value < self.anchor[1]:
            self.anchor = now, value
            self.speed = None
        elapsed = now - self.anchor[0]
        if elapsed >= .35:
            self.speed = (value-self.anchor[1])/elapsed
            self.anchor = now, value
        if self.speed is not None:
            payload['instant_speed'] = f'{self.speed:.3f}'
        if value > 0 and now > self.started:
            average = value / (now-self.started)
            payload['average_speed'] = f'{average:.3f}'
            payload['eta_seconds'] = str(math.ceil((duration-value) / average))


def summary_fields(item):
    data = item.progress
    job = item.job
    current = item.status == 'Rendering'
    done = int(as_number(data.get('completed_segments')))
    total = int(as_number(data.get('total_segments')))
    audio = data.get('audio_ready') == '1'
    reusable = bool((done or audio) and not item.restart_error and item.status in
                    {'Interrupted', 'Failed', 'Paused', 'Cancelled'} and job.settings.incremental)
    reason = data.get('recovery_reason') or ('' if total else unavailable_reason(job))
    return dict(stage_label=data.get('stage_label', ''), message=data.get('message', ''),
                delta_summary=data.get('delta_summary', ''),
                completed_segments=done, total_segments=total, audio_ready=audio,
                encoded_segments=int(as_number(data.get('encoded_segments'))),
                reused_segments=int(as_number(data.get('reused_segments'))),
                checkpoint_percent=min(100., as_number(data.get('checkpoint_percent'))),
                resumable=reusable, recovery_reason=reason, advice=advice_for(item),
                encoder=data.get('encoder') or job.settings.encoder,
                instant_speed=as_number(data['instant_speed']) if current and 'instant_speed' in data else None,
                average_speed=as_number(data.get('average_speed')) or None,
                eta_seconds=as_number(data['eta_seconds']) if current and data.get('stage') == 'encode'
                and 'eta_seconds' in data else None,
                space=data.get('space', ''), space_warning=data.get('space_warning', ''))


# Lightweight values outlive the last encode tick as the container is checked.
PERSIST = ('completed_segments', 'total_segments', 'audio_ready', 'encoded_segments',
           'reused_segments', 'checkpoint_percent', 'encoder', 'recovery_reason',
           'average_speed', 'space', 'space_warning')
