"""Bounded loopback transport for sampled, actual FFmpeg output frames."""
import socket
import threading

# The sampled picture fits inside 1920x1920 and is never enlarged, so the page shows it at the size it
# is being encoded. (640 wide until 2026-12-08: soft once the page showed it a thousand pixels wide.)
# To BGRA in the scale itself: a conversion FFmpeg inserts afterwards rounds down and shows the film a little dark.
# Written ``pix_fmts=`` so ``exact_graph`` does not take a film that never passes through RGB for one that does.
PREVIEW_SCALE = ("scale='min(1920,iw)':'min(1920,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
                 ':flags=bicubic+accurate_rnd+full_chroma_int,format=pix_fmts=bgra')


STATIC_PREVIEW_SCALE = PREVIEW_SCALE.replace('1920', '960')


def preview_enabled(job):
    """Only the GUI thread polls QWidget visibility. Workers read its last observation."""
    callback = job.preview_callback
    owner = getattr(callback, '__self__', None)
    return bool(callback) and getattr(owner, '_export_preview_visible', True)


class _PreviewInput:
    """The encoder can disappear while PyAV is inside its Python read callback."""
    def __init__(self, stream):
        self.stream = stream

    def read(self, size):
        try:
            return self.stream.read(size)
        except ConnectionResetError:
            return b''  # EOF; the process owner reports the encoding error.


class ExportPreview:
    def __init__(self, callback, start=0, *, job=None, warning=None, phase='已烧录字幕'):
        from .export_run_log import current_export_log
        self.callback, self.start = callback, start
        self.job, self.warning, self.logger = job, warning, current_export_log()
        self.phase = phase              # shown beside the frame's time under the picture
        self.failure = None
        self.last_received_ms = self.last_delivered_ms = None
        self.server = socket.socket()
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(1)
        self.server.settimeout(.25)
        self.url = f'tcp://127.0.0.1:{self.server.getsockname()[1]}'
        self.closed = threading.Event()
        self.connection = None
        self.thread = threading.Thread(target=self._read, daemon=True, name='export-frame-preview')
        self.thread.start()

    def _warn(self, error):
        if self.failure is not None or self.closed.is_set():
            return
        import traceback
        self.failure = dict(observer='export_preview', exception_type=type(error).__name__,
            reason=str(error), last_received_ms=self.last_received_ms, last_delivered_ms=self.last_delivered_ms,
            traceback=''.join(traceback.format_exception(type(error),error,error.__traceback__)))
        if self.job is not None:
            self.job.export_context['preview_warning'] = self.failure
            self.job.completion_metadata.setdefault('completion_warnings', []).append(self.failure)
        try:
            if self.logger is not None:
                self.logger.note('preview_failed_export_continues',self.failure)
        except Exception as reporting_error:
            if self.job is not None:
                self.job.export_context['preview_diagnostics_error'] = str(reporting_error)
        try:
            if self.warning:
                self.warning('导出预览已停止，成片继续编码；预览错误已保存在诊断信息中。')
        except Exception as reporting_error:
            if self.job is not None:
                self.job.export_context['preview_notice_error'] = str(reporting_error)

    def _drain(self):
        # The preview is a nonessential observer, but FFmpeg still writes this
        # TCP output. Keep consuming bytes after decode failure so the main
        # video output cannot deadlock on a full socket receive buffer.
        try:
            while not self.closed.is_set() and self.connection.recv(65536):
                pass
        except OSError as error:
            self._warn(error)

    def _read(self):
        try:
            while not self.closed.is_set():
                try:
                    self.connection, _ = self.server.accept()
                    break
                except socket.timeout:
                    continue
            if self.connection is None:
                return
        except OSError as error:
            self._warn(error)
            return
        try:
            if self.closed.is_set():
                return
            import av
            from PySide6.QtGui import QImage
            from ..playback.video_decode_worker import exact
            with self.connection.makefile('rb') as stream, av.open(_PreviewInput(stream), format='nut') as container:
                for frame in container.decode(video=0):
                    if self.closed.is_set():
                        break
                    if self.failure is not None:
                        continue
                    try:
                        milliseconds=(self.start+float(frame.pts*frame.time_base))*1000
                        self.last_received_ms=milliseconds
                        pixels = frame.to_ndarray(format='bgra', **exact(frame))
                        image = QImage(pixels.data, frame.width, frame.height, pixels.strides[0], QImage.Format.Format_ARGB32).copy()
                        self.callback(image, milliseconds, self.phase)
                        self.last_delivered_ms=milliseconds
                    except Exception as error:
                        self._warn(error)
        except Exception as error:
            self._warn(error)
            self._drain()
        finally:
            self.connection.close()

    def close(self):
        self.closed.set()
        if self.connection:
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.server.close()
        self.thread.join(timeout=2)


def run_streaming_with_preview(command, job, runner, *, warning=None, **kwargs):
    """Sample the final composite in static/animated export using the same transport."""
    from .video_export import composed_stream_feeder
    feeder = composed_stream_feeder(job)
    if feeder:
        kwargs['stdin_feeder'] = feeder
    if not preview_enabled(job):
        return runner(command, **kwargs)
    preview = ExportPreview(job.preview_callback, job.start_seconds or 0, job=job, warning=warning)
    try:
        command = list(command)
        map_at = command.index('-map') + 1
        original = command[map_at]
        scale = STATIC_PREVIEW_SCALE if job.completion_metadata.get('caption_assets', {}).get('static') else PREVIEW_SCALE
        preview_graph = (f';{original}split=2[finalpreviewbase][previewfull];'
            '[previewfull]fps=2:round=up:start_time=0:eof_action=pass,'+scale+'[exportpreview]')
        if '-/filter_complex' in command:
            # A long graph lives in a script file (many streamed caption windows).
            from pathlib import Path
            script = Path(command[command.index('-/filter_complex') + 1])
            script.write_text(script.read_text(encoding='utf-8') + preview_graph, encoding='utf-8')
        else:
            graph_at = command.index('-filter_complex') + 1
            command[graph_at] += preview_graph
        command[map_at] = '[finalpreviewbase]'
        if job.duration_seconds:
            command += ['-t', f'{job.duration_seconds:.9f}']
        command += ['-map','[exportpreview]','-an','-c:v','rawvideo','-pix_fmt','bgra',
                    '-threads','1','-f','nut',preview.url]
        return runner(command, **kwargs)
    finally:
        preview.close()
