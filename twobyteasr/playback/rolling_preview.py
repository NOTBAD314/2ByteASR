"""Bounded project-time A/V production for a continuous transport.

This renderer owns the source cursors and encoder for one uninterrupted
session. It can write straight to a backpressured stream and never creates a
render file or queues a frame per timeline position. The caller owns the
transport, playback clock, and cancellation of a replaced session.
"""
from __future__ import annotations

from bisect import bisect_right
from contextlib import ExitStack
from fractions import Fraction
from time import perf_counter

from .cut_preview import PrimaryCutPreview
from .video_decode_worker import EXACT, display_bgra

SAMPLE_RATE = 48000
AUDIO_PREROLL_S = 2


class UnsupportedStream(ValueError):
    """The source clock cannot yet be safely represented by this renderer."""


class TimelineRuns:
    def __init__(self, preview: PrimaryCutPreview):
        self.runs = preview.runs
        stops = []
        end = 0
        for run in self.runs:
            length = (run.end_ms-run.start_ms)*48
            if length <= 0:
                raise ValueError('invalid retained range')
            end += length
            stops.append(end)
        if end != preview.duration_ms*48:
            raise ValueError('retained ranges disagree with the project length')
        self.stops = tuple(stops)

    def at(self, sample):
        index = bisect_right(self.stops, sample)
        start = self.stops[index-1] if index else 0
        return self.runs[index], start, self.stops[index]

    def audio_ranges(self, start, end):
        while start < end:
            run, origin, stop = self.at(start)
            take = min(stop, end)
            yield run, run.start_ms*48+start-origin, run.start_ms*48+take-origin
            start = take


class AudioCursor:
    """Seek to a short decoder preroll and retain the fractional sample clock."""
    def __init__(self, path, ordinal):
        import av
        self.container = av.open(path)
        try:
            self.stream = self.container.streams.audio[ordinal]
            if self.stream.codec_context.sample_rate != SAMPLE_RATE or self.stream.start_time is None:
                raise UnsupportedStream('audio needs a verified 48 kHz content origin')
            self.origin = self.stream.start_time * self.stream.time_base
            self.codec = self.stream.codec_context.name
            self.resampler = av.AudioResampler(format='fltp', layout='stereo', rate=SAMPLE_RATE)
        except BaseException:
            self.container.close()
            raise
        self.position = None
        self.pending = None
        self.frames = None
        self.seeks = 0

    def close(self):
        self.container.close()

    def _seek(self, sample):
        import av
        target = max(self.origin, self.origin+Fraction(sample, SAMPLE_RATE)-AUDIO_PREROLL_S)
        self.container.seek(int(target/self.stream.time_base), stream=self.stream)
        # Same-rate resampling only normalizes layout/sample format. Reset on
        # discontinuity so no left-over converter state crosses an edit.
        self.resampler = av.AudioResampler(format='fltp', layout='stereo', rate=SAMPLE_RATE)
        self.frames = iter(self.container.decode(self.stream))
        self.pending = None
        self.seeks += 1

    def _read_frame(self):
        frame = next(self.frames, None)
        if frame is None or frame.pts is None:
            raise UnsupportedStream('retained audio has no decodable timestamp')
        instant = (frame.pts*frame.time_base-self.origin)*SAMPLE_RATE
        if frame.time_base*SAMPLE_RATE > 1:
            # FLV and Matroska round the audio packet PTS to milliseconds. A
            # fixed AAC/PCM block recovers its exact sample lattice only if
            # the timestamp lies within one container tick of it. Sequential
            # coverage is checked separately at every requested position.
            if frame.samples != 1024 or not (self.codec == 'aac' or self.codec.startswith('pcm_')):
                raise UnsupportedStream('coarse audio timestamps without a verified block size')
            start = round(instant/1024)*1024
            if abs(instant-start) > frame.time_base*SAMPLE_RATE:
                raise UnsupportedStream('audio packets are not on the expected sample lattice')
        else:
            start = round(instant)
        frames = self.resampler.resample(frame)
        if len(frames) != 1 or frames[0].samples != frame.samples:
            raise UnsupportedStream('audio normalization changed sample count')
        self.pending = start, frames[0].to_ndarray()

    def read(self, begin, end, cancelled):
        import numpy
        # For a short forward jump a seek would decode its longer preroll
        # again. Consume past the removed samples without copying them out.
        if (self.position is None or begin < self.position
                or begin-self.position > SAMPLE_RATE*AUDIO_PREROLL_S//4):
            self._seek(begin)
        result = numpy.empty((2, end-begin), dtype=numpy.float32)
        cursor = begin
        while cursor < end:
            if cancelled():
                raise InterruptedError('rolling preview superseded')
            if self.pending is None:
                self._read_frame()
            base, block = self.pending
            after = base+block.shape[1]
            if after <= cursor:
                self.pending = None
                continue
            if base > cursor:
                raise UnsupportedStream('audio discontinuity in retained content')
            until = min(after, end)
            result[:, cursor-begin:until-begin] = block[:, cursor-base:until-base]
            cursor = until
        self.position = end
        return result


class VideoCursor:
    def __init__(self, path):
        import av
        from av.video.reformatter import VideoReformatter
        self.container = av.open(path)
        try:
            self.stream = self.container.streams.video[0]
            self.stream.thread_type = 'FRAME'
            self.stream.codec_context.thread_count = 4
            self.sar = float(self.stream.sample_aspect_ratio or 1)
            self.origin_us = self.container.start_time or 0
            self.reformatter = VideoReformatter()
        except BaseException:
            self.container.close()
            raise
        self.frames = None
        self.before = self.after = None
        self._scale_input = self._scale_output = self._scale_size = None
        self.seeks = 0

    def close(self):
        self.container.close()

    def seek(self, milliseconds):
        self._scale_input = self._scale_output = self._scale_size = None
        self.container.seek(self.origin_us+milliseconds*1000)
        self.frames = iter(self.container.decode(self.stream))
        self.before = self.after = None
        self.seeks += 1

    def select_range(self, start, previous_end, target):
        rate = self.stream.average_rate or self.stream.base_rate
        if (self.frames is not None and previous_end is not None
                and target >= start >= previous_end and rate
                and (target-previous_end)*rate <= 12000):
            # A few unwanted decoded pictures are cheaper than starting a
            # long-GOP seek. Retire the last retained picture and discard
            # every decoded picture outside the new half-open range.
            self.before = None
            if self.after is not None and self.after[0] < start:
                self.after = None
            return
        self.seek(target)

    def at(self, target, start, end, cancelled):
        while self.after is None or self.after[0] <= target:
            if cancelled():
                raise InterruptedError('rolling preview superseded')
            if self.after is not None:
                self.before = self.after
            frame = next(self.frames, None)
            if frame is None:
                self.after = None
                break
            if frame.pts is None:
                raise UnsupportedStream('retained video has no presentation timestamp')
            pts = frame.pts*frame.time_base*1000-Fraction(self.origin_us, 1000)
            if pts < start:
                continue
            self.after = pts, frame
        selected = self.before if self.before is not None else self.after
        if selected is None or not start <= selected[0] < end:
            raise UnsupportedStream('no valid source picture at the retained interval')
        return selected[1]

    def scale(self, frame, width, height):
        # A 30 fps source at a 60 Hz project cadence needs one conversion
        # per source picture. Keep ownership of that picture until replaced.
        if self._scale_input is not frame or self._scale_size != (width,height):
            self._scale_output = self._scale(frame,width,height)
            self._scale_input, self._scale_size = frame,(width,height)
        return self._scale_output

    def _scale(self, frame, width, height):
        if frame.color_trc not in (1, 2) or frame.color_primaries not in (1, 2):
            raise UnsupportedStream('source requires a transfer or gamut conversion')
        source_matrix = {1: 'ITU709', 5: 'ITU601', 6: 'ITU601'}.get(frame.colorspace)
        if source_matrix is None:
            if frame.colorspace != 2:
                raise UnsupportedStream('source matrix is outside the SDR preview formats')
            from .video_decode_worker import sdr_matrix
            source_matrix = 'ITU709' if sdr_matrix(frame.colorspace, frame.height) == 1 else 'ITU601'
        source_range = 'JPEG' if frame.color_range == 2 or frame.format.name.startswith('yuvj') else 'MPEG'
        from .video_decode_worker import display_matrix
        if (self.sar == 1 and frame.width*height == frame.height*width
                and display_matrix(frame) is None):
            return self.reformatter.reformat(frame, width=width, height=height, format='yuv420p',
                src_colorspace=source_matrix, dst_colorspace='ITU709',
                src_color_range=source_range, dst_color_range='MPEG', threads=2, interpolation=EXACT)
        return _letterbox(frame, self.sar, width, height, source_matrix, source_range)


def _letterbox(frame, sar, width, height, source_matrix, source_range):
    import av
    import numpy
    source_w, source_h, bgra = display_bgra(frame, sar, (width, height),
        src_colorspace=source_matrix, src_color_range=source_range)
    image = numpy.zeros((height, width, 4), dtype=numpy.uint8)
    left, top = (width-source_w)//2, (height-source_h)//2
    image[top:top+source_h, left:left+source_w] = numpy.frombuffer(
        bgra, dtype=numpy.uint8).reshape(source_h, source_w, 4)
    return av.VideoFrame.from_ndarray(image, format='bgra').reformat(format='yuv420p',
        dst_colorspace='ITU709', src_color_range='JPEG', dst_color_range='MPEG', threads=2)


def stream_primary_preview(preview, target, *, start_ms=0, width=640, height=360, fps=60,
                           cancelled=lambda: False, on_progress=None, prepared_audio=()):
    """Write a continuous, non-seekable NUT stream to a bounded transport.

    A video cursor and one audio cursor are retained at most. Queuing and
    delivery are explicitly owned by the caller; no GUI or Qt clock lives here.
    """
    import av
    import numpy
    from av.video.reformatter import ColorPrimaries, ColorRange, ColorTrc, Colorspace
    from ..timeline.studio_track_gain import gain_amplitude

    index = TimelineRuns(preview)
    if not 0 <= start_ms < preview.duration_ms or width < 2 or height < 2 or width % 2 or height % 2:
        raise ValueError('invalid stream geometry or starting position')
    if fps <= 0 or SAMPLE_RATE % fps:
        raise ValueError('stream cadence must divide the audio sample rate')
    start_sample = start_ms*48
    last_sample = index.stops[-1]
    step = SAMPLE_RATE//fps
    video = audio = None
    current_picture = current_audio = None
    switches = frames = 0
    video_seeks = 0
    cursor = start_sample
    began = perf_counter()
    first_picture_ms = None
    cached_samples = 0
    with ExitStack() as stack:
        mux = stack.enter_context(av.open(target, 'w', format='nut', options={'flush_packets': '1'}))
        image_stream = mux.add_stream('libx264', rate=fps, options={'preset':'ultrafast', 'tune':'zerolatency'})
        image_stream.width = width
        image_stream.height = height
        image_stream.pix_fmt = 'yuv420p'
        image_stream.codec_context.colorspace = int(Colorspace.ITU709)
        image_stream.codec_context.color_range = int(ColorRange.MPEG)
        image_stream.codec_context.color_primaries = int(ColorPrimaries.BT709)
        image_stream.codec_context.color_trc = int(ColorTrc.BT709)
        image_stream.codec_context.thread_count = 3
        image_stream.codec_context.gop_size = fps
        image_stream.codec_context.max_b_frames = 0
        sound_stream = mux.add_stream('pcm_f32le', rate=SAMPLE_RATE) if preview.audible else None
        if sound_stream is not None:
            sound_stream.layout = 'stereo'
        video_owner = stack.enter_context(ExitStack())
        audio_owner = stack.enter_context(ExitStack())
        from .rolling_audio_cache import PreparedAudioReader
        cached = PreparedAudioReader(prepared_audio)
        stack.callback(cached.close)
        while cursor < last_sample:
            if cancelled():
                raise InterruptedError('rolling preview superseded')
            until = min(cursor+step, last_sample)
            run, origin, _ = index.at(cursor)
            if run is not current_picture:
                previous_end = None
                if video is None or current_picture.path != run.path:
                    if video is not None:
                        video_seeks += video.seeks
                    video_owner.close()
                    video = VideoCursor(run.path)
                    video_owner.callback(video.close)
                else:
                    previous_end = current_picture.end_ms
                video.select_range(run.start_ms, previous_end, run.start_ms+int((cursor-origin)/48))
                switches += 1
                current_picture = run
            source_time = run.start_ms+Fraction(cursor-origin,48)
            selected = video.at(source_time, run.start_ms, run.end_ms, cancelled)
            frame = video.scale(selected, width, height)
            # reformat may return the original AVFrame. Keep its input PTS
            # intact for the next request at the same source picture.
            old_pts,old_base=frame.pts,frame.time_base
            try:
                frame.pts=frames
                frame.time_base=Fraction(1,fps)
                for packet in image_stream.encode(frame):
                    mux.mux(packet)
            finally:
                frame.pts=old_pts
                if old_base is not None:frame.time_base=old_base
            if first_picture_ms is None:
                first_picture_ms = (perf_counter()-began)*1000
            if sound_stream is not None:
                pieces = []
                for segment, lo, hi in index.audio_ranges(cursor, until):
                    if segment.audio_stream is None:
                        pieces.append(numpy.zeros((2,hi-lo), dtype=numpy.float32))
                        continue
                    route = (segment.path, segment.audio_stream)
                    pcm = cached.read(route,lo,hi)
                    if pcm is None:
                        if current_audio != route:
                            audio_owner.close()
                            audio = AudioCursor(*route)
                            audio_owner.callback(audio.close)
                            current_audio = route
                        pcm = audio.read(lo, hi, cancelled)
                    else:
                        cached_samples += hi-lo
                    if segment.gain_db:
                        pcm *= gain_amplitude(segment.gain_db)
                    pieces.append(pcm)
                pcm = pieces[0] if len(pieces) == 1 else numpy.concatenate(pieces, axis=1)
                sound = av.AudioFrame.from_ndarray(numpy.ascontiguousarray(pcm.T).reshape(1, -1),
                                                    format='flt', layout='stereo')
                sound.sample_rate = SAMPLE_RATE
                sound.time_base = Fraction(1,SAMPLE_RATE)
                sound.pts = cursor-start_sample
                for packet in sound_stream.encode(sound):
                    mux.mux(packet)
            cursor = until
            frames += 1
            if on_progress is not None and frames % fps == 0:
                on_progress(cursor//48)
        for stream in (image_stream, sound_stream):
            if stream is not None:
                for packet in stream.encode(None):
                    mux.mux(packet)
    return {'video_frames':frames, 'audio_samples':last_sample-start_sample if preview.audible else 0,
            'first_encoded_ms':first_picture_ms, 'video_switches':switches,
            'video_seeks':video_seeks+video.seeks, 'origin_pcm_samples':cached_samples,
            'elapsed_ms':(perf_counter()-began)*1000}
