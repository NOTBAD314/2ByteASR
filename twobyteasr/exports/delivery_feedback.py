"""A cancellable preview of the same plan that the worker verifies before publication."""
from dataclasses import replace
from threading import Event, Thread

from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt


AUDIO = {
    'AUDIO_COPY': '音频原样复制',
    'AUDIO_NATIVE_FILTER': '音频重编码',
    'AUDIO_STREAM_MIX': '多轨混音',
    'AUDIO_BOUNDARY_PROCESS': '仅处理音频剪口',
    'AUDIO_NONE': '移除音频',
}


def _audio_text(stats, tracks):
    plan = stats.get('audio_plan')
    if plan in AUDIO:
        return AUDIO[plan]
    audio = stats.get('audio')
    if audio == 'none':
        return '移除音频'
    if audio == 'copy':
        return '音频原样复制'
    if tracks > 1:
        return '多轨混音'
    return '音频重编码'


def _video_text(stats):
    if stats.get('strategy') == 'FULL_RENDER':
        return '完整重新编码'
    return '局部智能编码' if stats.get('encoded_frames') else '原始视频复制'


def describe(ffmpeg, job, graph, cancelled):
    from .precise_export import inspect_plan
    clips = [clip for track in graph.get('video_tracks', ()) for clip in track['clips']]
    layers = graph.get('audio_mix', ())
    tracks = len({row.get('audio_track_id') or row.get('track_id') or row.get('stream_index') for row in layers})
    ids = {clip['asset_id'] for clip in clips}
    paths = {asset['canonical_source'] for asset in graph['media_pool'] if asset['asset_id'] in ids}
    if job.settings.audio_codec != 'none':
        paths.update(row['source_path'] for row in layers)
    start = round(job.start_seconds * 1000)
    end = start + round(job.duration_seconds * 1000)
    cuts = {clip[key] for clip in clips for key in ('timeline_in_ms', 'timeline_out_ms')
            if start < clip[key] < end}
    durations = {a['asset_id']: a.get('duration_ms') for a in graph['media_pool']}
    for clip in clips:
        if clip['timeline_in_ms'] <= start < clip['timeline_out_ms'] and (
                clip['timeline_in_ms'] < start or clip.get('source_in_ms', 0) > 0):
            cuts.add(start)
        duration = durations.get(clip['asset_id'])
        if clip['timeline_in_ms'] < end <= clip['timeline_out_ms'] and (
                clip['timeline_out_ms'] > end or (duration and clip.get('source_out_ms', duration) < duration)):
            cuts.add(end)
    counts = f'{len(paths)} 份素材 · {len(cuts)} 处剪切'
    reason = ''
    try:
        stats = inspect_plan(ffmpeg, job, graph, cancelled)
    except ValueError as exc:
        reason = str(exc).splitlines()[0] if str(exc) else '素材或输出参数不兼容'
        if job.export_context.get('delivery_mode') == 'lossless' or job.export_context.get('preserve_audio_streams'):
            return f'无法按当前设置导出 · {reason} · {counts} · 请返回修改'
        stats = dict(strategy='FULL_RENDER')
    if stats.get('strategy') == 'FULL_RENDER':
        if job.settings.audio_codec == 'none' or not layers:
            sound = '移除音频'
        elif job.settings.audio_codec == 'copy' and tracks < 2:
            sound = '音频复制资格待核验'
        else:
            sound = _audio_text(stats, tracks)
        if stats.get('audio_plan') in AUDIO:
            sound = AUDIO[stats['audio_plan']]
        return ' · '.join(['完整重新编码', reason or '已指定完整编码', sound, counts,
                           '原画面复制 0%，重编码 100%', '暂存成片'])
    copied = stats.get('copied_packets', 0)
    encoded = stats.get('encoded_frames', 0)
    if encoded:
        share = 100 * encoded / (copied + encoded)
        quality = f'预计原画质 {100-share:.2f}% · 重编码 {share:.2f}%'
        if stats.get('fps'):
            quality += f"（{encoded/stats['fps']:.2f} 秒）"
    else:
        quality = '预计原画质 100% · 重编码 0%'
    scratch = {True: '另存中间视频', False: '无中间视频'}.get(stats.get('temporary_video'), '暂存成片')
    return ' · '.join((_video_text(stats), _audio_text(stats, tracks), quality, counts, scratch))


def encoding_title(job, *, encoder='', lanes=0, packet_failed=False):
    """Report the selected video encoder, independent of packet-copy eligibility."""
    from ..i18n import tr
    context = getattr(job, 'export_context', {}) or {}
    receipt = getattr(job, 'completion_metadata', {}) or {}
    settings = getattr(job, 'settings', None)
    encoder = str(encoder or receipt.get('actual_encoder') or getattr(settings, 'encoder', ''))
    if encoder.startswith('lib') and context.get('cpu_retry_from'):
        return tr('硬件编码失败 · 已改用 CPU')
    if packet_failed or context.get('packet_fallback'):
        title = tr('视频复制已回退 · 完整重新编码')
    elif getattr(job, 'ass_path', ''):
        title = tr('烧录字幕 · 完整编码')
    else:
        title = tr('完整重新编码')
    method = next((label for suffix, label in (('_nvenc', 'NVENC'), ('_qsv', 'QSV'), ('_amf', 'AMF'),
                  ('_videotoolbox', 'VideoToolbox'), ('_mf', 'Media Foundation')) if encoder.endswith(suffix)),
                  'CPU' if encoder.startswith('lib') else '')
    if method == 'NVENC' and getattr(settings, 'preset', '') == 'p2':
        method += ' p2'
    count = receipt.get('parallel_segments') or lanes
    if isinstance(count, int) and isinstance(lanes, int) and lanes > 0:
        count = min(lanes, count)
    sessions = tr('{count} 路', count=count) if count and method else ''
    return ' · '.join(filter(None, (title, method, sessions)))


def summary(job, receipt):
    stats = receipt.get('packet_export') or {'strategy': 'FULL_RENDER'}
    full = stats.get('strategy') == 'FULL_RENDER'
    count = (next((row.get('nb_frames') for row in receipt.get('streams', [])
                   if row.get('codec_type') == 'video'), None) if full else stats.get('encoded_frames'))
    if full:
        audio = next((s for s in receipt.get('streams', []) if s.get('codec_type') == 'audio'), None)
        sound = f"音频 {audio['codec_name'].upper()}" if audio and audio.get('codec_name') else '无音频'
    else:
        sound = _audio_text(stats, 0)
    duration, elapsed = receipt.get('duration_seconds'), receipt.get('elapsed_seconds')
    speed = f' · 平均 {duration / elapsed:.1f}×' if duration and elapsed and elapsed > 0 else ''
    sound = AUDIO.get(stats.get('audio_plan') or receipt.get('audio_plan'), sound)
    delta = receipt.get('delta') or {}
    if 'encoded' in delta:
        copied = sum(b-a for a,b in delta['reused'])
        encoded = sum(b-a for a,b in delta['encoded'])
        return f"复用 {copied} 帧 · 重编码 {encoded} 帧{speed}"
    fallback = job.export_context.get('packet_fallback')
    first = f"{_video_text(stats)} · {sound}{speed}"
    second = f"复制 {stats.get('copied_packets', 0)} 帧 · 重编码 {count or 0} 帧"
    if full and not count:
        second = '全片重编码'
    encoder = receipt.get('actual_encoder') or getattr(getattr(job, 'settings', None), 'encoder', '')
    if full and job.export_context.get('cpu_retry_from') and encoder.startswith('lib'):
        return first + '\n' + second + ' · ' + encoding_title(job, encoder=encoder)
    if full and job.export_context.get('full_encode_reason'):
        return first + '\n' + second + ' · ' + job.export_context['full_encode_reason']
    return first + '\n' + second + (f' · 已回退（{fallback}）' if fallback else ' · 未回退')


class PlanPreview(QObject):
    """One worker per page. Ignore stale results after any newer settings snapshot."""

    finished = Signal(object, str)

    def __init__(self, page):
        super().__init__(page)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._launch)
        self.finished.connect(self._show, Qt.ConnectionType.QueuedConnection)
        self._active = None
        self._pending = None

    def stop(self):
        self._timer.stop()
        self._pending = None
        if self._active is not None:
            self._active.set()

    def schedule(self, frozen, settings):
        self.stop()
        page = self.parent()
        if page.output_kind.currentData() != 'video' or page._running:
            return
        page.delivery_summary.setText('正在分析视频、音轨和剪切边界…')
        self._pending = (frozen, replace(settings), page.in_ms, page.out_ms, page.ffmpeg, dict(
            delivery_mode=page.delivery_mode.currentData(), force_video_encode=page._requires_encoding(),
            preserve_audio_streams=page.audio.currentData() == 'separate'))
        self._timer.start(200)

    @Slot()
    def _launch(self):
        if self._active is not None or self._pending is None:
            return
        snapshot, self._pending = self._pending, None
        event = self._active = Event()
        emit = self.finished.emit

        def work():
            try:
                message = _inspect(snapshot, event.is_set)
            except InterruptedError:
                message = ''
            except Exception:
                message = '无法预估，开始导出时将重新检查素材与参数'
            try:
                emit(event, message)
            except RuntimeError:
                pass  # The page and its receiver have been destroyed.

        try:
            Thread(target=work, daemon=True, name='studio-export-plan').start()
        except RuntimeError:
            self._show(event, '预检未启动，开始导出时重新检查')

    @Slot(object, str)
    def _show(self, event, message):
        self._active = None
        page = self.parent()
        if not event.is_set() and page.output_kind.currentData() == 'video' and not page._released:
            page.delivery_summary.setText(message)
        if self._pending is not None and not self._timer.isActive():
            self._launch()


def _inspect(snapshot, cancelled):
    from .video_export import capture_video_graph
    from .timeline_media import export_range_graph
    from .studio_render import RenderJob
    project, settings, start_ms, end_ms, ffmpeg, context = snapshot
    start, duration = start_ms / 1000, (end_ms - start_ms) / 1000
    if duration <= 0:
        return '请检查导出范围'
    graph = export_range_graph(capture_video_graph(project), start, duration)
    if not (settings.width or settings.height) and 0 < project.media.width < project.media.height:
        from ..playback.video_effects_engine import portrait_output_settings
        settings = portrait_output_settings(settings, graph)
    if cancelled():
        raise InterruptedError()
    job = RenderJob(project.media.path, 'preview.ass' if project.cues else '', '', settings,
                    start_seconds=start, duration_seconds=duration, video_graph=graph, export_context=context)
    return describe(ffmpeg, job, graph, cancelled)
