"""Export-only timestamp index and sequential decoder.

Preview's latest-frame mailbox is intentionally not an export RPC. This reader
owns its container, retains one past/one future frame, and returns a receipt for
every request, including two timeline samples that address the same source PTS.
"""
from dataclasses import dataclass
from fractions import Fraction
from .mp4_source_ranges import truncated_recording
from pathlib import Path
from bisect import bisect_right
from collections import OrderedDict
import json
import os
import time
import uuid
import threading
from ..system.processes import run_hidden_subprocess


class ExportMediaError(RuntimeError):
    def __init__(self, category, receipt, detail):
        self.receipt = dict(receipt, category=category, detail=str(detail))
        super().__init__(f"视频预检/解码失败 [{category}] clip={receipt.get('clip_id', '')} "
            f"frame={receipt.get('timeline_frame_index', '')} source={receipt.get('source_ms', '')}ms: {detail}")


@dataclass(frozen=True)
class MediaIndex:
    path: str
    origin: Fraction
    time_base: Fraction
    pts: tuple[int, ...]
    fps: Fraction
    probe_json: str
    elapsed: float
    # Packets the decoder rejected (PTS of the packet that reported it) and
    # pictures it marked corrupt; neither is in pts. damaged_head: the damage
    # came before the first decodable picture.
    rejected_packets: tuple = ()
    corrupt_frames: int = 0
    damaged_head: bool = False
    animation_duration_ms: int = 0
    # 'decoded': every picture of the file was decoded. 'packets': the file's own packet table, its
    # head and tail decoded; the exporter checks each picture it uses, and distrusts the table at
    # the first one that is not where the table says.
    basis: str = 'decoded'

    @property
    def last(self): return self.pts[-1] * self.time_base - self.origin
    @property
    def interval(self):
        if self.animation_duration_ms:
            return Fraction(self.animation_duration_ms, 1000) - self.last
        return (self.pts[-1]-self.pts[-2])*self.time_base if len(self.pts)>1 else 1/self.fps

    def target(self, seconds):
        value = Fraction(seconds)
        if self.animation_duration_ms:
            return max(Fraction(0), value)
        first = self.pts[0]*self.time_base-self.origin
        # A clip follows the container clock. Its video can start later or end
        # earlier than its audio; the visible boundary picture is held there.
        return min(self.last, max(first, value))


_PROBE_CACHE = OrderedDict()
_PROBE_CACHE_LOCK = threading.Lock()
_PROBE_CACHE_LIMIT = 24
_DISTRUSTED = set()             # files whose packet table was wrong once: (path, size, mtime_ns)
# One packet is one shown picture in these. (VP9 and AV1 have hidden ones.)
_ONE_PICTURE_PER_PACKET = frozenset(('h264', 'hevc', 'prores', 'dnxhd', 'mjpeg'))


def _check_cancel(cancelled):
    if cancelled and cancelled():
        raise InterruptedError('render cancelled')


def probe_media(ffmpeg, path, *, cancelled=None, truncation_check=truncated_recording, ranges=None, report=None):
    """``ranges``: the seconds [(lo, hi)] an export reads. A long simple recording is then
    decoded only there; its index is kept in memory for this film and these ranges, never on
    disk. ``report(fraction)`` follows the check."""
    try:
        _check_cancel(cancelled)
        from ..media.animated_gif import is_frame_image
        if is_frame_image(path):
            from ..media.animated_gif import prepare_gif
            _, data = prepare_gif(path, cancelled=cancelled)
            return MediaIndex(str(Path(path).resolve()), Fraction(0), Fraction(1,1000),
                tuple(data['frame_starts_ms']), Fraction(data['frame_count']*1000, data['duration_ms']),
                json.dumps(dict(streams=[dict(codec_type='video', codec_name='gif', width=data['width'],
                    height=data['height'], duration=data['duration_ms']/1000)], format=dict(duration=data['duration_ms']/1000))),
                0., animation_duration_ms=data['duration_ms'])
        stat = Path(path).stat()
        if truncation_check(path):
            raise ExportMediaError('TRUNCATED_SOURCE', {'path': str(path)}, '素材已截断，索引指向文件末尾之外')
        return _probe(str(ffmpeg), str(Path(path).resolve()), stat.st_size, stat.st_mtime_ns, cancelled,
                      ranges=ranges, report=report)
    except (InterruptedError, ExportMediaError):
        raise
    except Exception as exc:
        raise ExportMediaError('MEDIA_PROBE', {'path':str(path)}, exc) from exc


def _probe(ffmpeg, path, size, modified, cancelled, *, ranges=None, report=None, warm=None):
    # A cancellation callback belongs to one export, not to the media index.
    # Only successful, unchanged full scans enter this bounded cache.
    _check_cancel(cancelled)
    from ..system.cache_identity import file_revision
    revision = file_revision(path)
    key = (ffmpeg, path, size, modified, revision)
    with _PROBE_CACHE_LOCK:
        partial = (*key, tuple(ranges)) if ranges else None
        cached = _PROBE_CACHE.get(key)
        if cached is None and partial:
            cached = _PROBE_CACHE.get(partial)
        if cached is not None:
            _PROBE_CACHE.move_to_end(key if key in _PROBE_CACHE else partial)
    if cached is not None:
        _check_cancel(cancelled)
        from .export_run_log import note_export
        note_export('timestamp_index', dict(path=path, cache='hit', frames=len(cached.pts), original_build_seconds=cached.elapsed))
        return cached
    from . import export_index_cache
    value = export_index_cache.restore(key)
    restored = value is not None
    if value is None and key[1:4] not in _DISTRUSTED:
        value = (_packet_index(ffmpeg, path, cancelled, warm=warm) if warm is not None
                 else _packet_index(ffmpeg, path, cancelled))
    if warm is not None and value is None:
        return None  # speculation never scans the file or starts a full decode
    if value is None and partial:
        # The table cannot be believed as a whole: decode only what this film uses.
        from .export_media_ranges import packet_index
        value = packet_index(ffmpeg, path, ranges, cancelled=cancelled, report=report)
        if value is not None:
            key = partial
    if value is None:
        value = _build_probe(ffmpeg, path, cancelled, **({'report': report} if report else {}))
    _check_cancel(cancelled)
    current = Path(path).stat()
    if (current.st_size, current.st_mtime_ns) != (size, modified) or file_revision(path) != revision:
        raise ValueError('media changed during full decode preflight')
    if not restored and key != partial and value.basis == 'decoded':
        export_index_cache.save(key,value)
    _check_cancel(cancelled)
    with _PROBE_CACHE_LOCK:
        if warm is not None and (key in _PROBE_CACHE or key[1:4] in _DISTRUSTED):
            return None
        _PROBE_CACHE[key] = value
        _PROBE_CACHE.move_to_end(key)
        while len(_PROBE_CACHE) > _PROBE_CACHE_LIMIT:
            _PROBE_CACHE.popitem(last=False)
    from .export_run_log import note_export
    note_export('timestamp_index', dict(path=path, cache='disk' if restored else 'used_ranges' if key == partial else 'miss', frames=len(value.pts),
                                        seconds=value.elapsed, basis=value.basis))
    return value


def distrust(index):
    """The packet table of this file was wrong for a picture the film needs: decode all of it next time."""
    try:
        stat = Path(index.path).stat()
    except OSError:
        return                              # the file is gone: that is the error to tell, not this one
    _DISTRUSTED.add((index.path, stat.st_size, stat.st_mtime_ns))
    with _PROBE_CACHE_LOCK:
        for key in [key for key, value in _PROBE_CACHE.items() if key[1] == index.path and value.basis == 'packets']:
            del _PROBE_CACHE[key]


def distrusted_table(error):
    """The file whose packet table was wrong when an export failed for that alone, or ''. It can start over then."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, ExportMediaError) and error.receipt.get('index_basis') == 'packets':
            return str(error.receipt.get('index_path') or '?')
        error = error.__cause__ or error.__context__
    return ''


def describe(ffmpeg, path):
    """Streams and container as ffprobe reports them; nothing is decoded."""
    result = run_hidden_subprocess([str(Path(ffmpeg).with_name('ffprobe.exe' if os.name=='nt' else 'ffprobe')),
        '-v','error','-show_streams','-show_format','-of','json',path], purpose='export media preflight',
        capture_output=True, check=True, timeout=15)
    return json.loads(result.stdout)


def _mp4_table(path, stream, fps, cancelled):
    """Read the MP4 timing boxes, then decode both ends just like the packet scan.

    Index entries are in decode order. Use their keyframe DTS only for seeking
    and checking the entire tail, never as presentation timestamps.
    """
    from .mp4_frame_clock import sample_grid
    if Path(path).suffix.lower() not in ('.mp4', '.mov') or stream.start_time is None:
        return None
    entries = getattr(stream, 'index_entries', ())
    if not stream.frames or len(entries) != stream.frames:
        return None
    keys = []
    for i in range(len(entries)-1, max(-1, len(entries)-4097), -1):
        entry = entries[i]
        if entry.is_keyframe and not entry.is_discard:
            keys.append(entry.timestamp)
            if len(keys) == 2:
                break
    if len(keys) < 2:
        return None
    _check_cancel(cancelled)
    grid = sample_grid(path, Path(path).stat().st_size, fps, stream.frames, recording=True)
    if grid is None or stream.time_base * grid[0] != 1:
        return None
    points = (grid[1] + stream.start_time).tolist()
    if not _table_holds(path, points, keys[::-1], cancelled):
        return None
    return tuple(points)


def _packet_index(ffmpeg, path, cancelled, *, warm=None):
    """Where every picture is, from the packets alone, or None when only decoding can tell.

    2026-12-23: decoding a whole recording before the first encoded picture took a third of a second
    for every ten seconds of 1080p60, minutes for a long one, while the film uses part of it. The
    table is read in a second or two. The head and the last group are decoded here and compared; each
    picture of the film is compared while it is encoded (``SequentialExportDecoder.read``).
    """
    import av
    from .export_steps import enter_step
    started = time.perf_counter()
    points, keys = [], []
    try:
        with av.open(path) as container:
            stream = container.streams.video[0]
            if stream.codec_context.name not in _ONE_PICTURE_PER_PACKET:
                return None
            origin = Fraction(container.start_time or 0, 1_000_000)
            time_base = Fraction(stream.time_base)
            fps = Fraction(stream.average_rate or stream.base_rate or 30)
            length = float(container.duration or 0) / 1_000_000
            if stream.frames >= 36000:
                try:
                    table = _mp4_table(path, stream, fps, cancelled)
                except InterruptedError:
                    raise
                except Exception:
                    table = None
                if table is not None:
                    probe_start = time.perf_counter()
                    probe = describe(ffmpeg, path)
                    if warm is not None:
                        warm['ffprobe_seconds'] = time.perf_counter()-probe_start
                    from .export_run_log import note_export
                    note_export('mp4_timing_boxes', dict(frames=len(table)))
                    return MediaIndex(path, origin, time_base, table, fps, json.dumps(probe),
                                      time.perf_counter()-started, basis='packets')
            if warm is not None:
                return None
            for number, packet in enumerate(container.demux(stream)):
                if not number % 512:
                    _check_cancel(cancelled)
                    where = 0. if not points else max(0., float(points[-1] * time_base - origin))
                    enter_step('table', done=min(where, length), total=length, media=path)
                if packet.size == 0:
                    continue                # the flush at the end
                if packet.pts is None or packet.is_corrupt or packet.is_discard:
                    return None
                points.append(packet.pts)
                if packet.is_keyframe:
                    keys.append(packet.pts)
        points.sort()
        if not points or not keys or any(a == b for a, b in zip(points, points[1:])):
            return None
        if not _table_holds(path, points, sorted(keys), cancelled):
            return None
        probe = describe(ffmpeg, path)
    except InterruptedError:
        raise
    except Exception:
        return None                         # the full check says what is wrong with it
    return MediaIndex(path, origin, time_base, tuple(points), fps, json.dumps(probe), time.perf_counter()-started,
                      basis='packets')


def _table_holds(path, points, keys, cancelled):
    """The first pictures and the last group come out of the decoder exactly where the table says."""
    import av
    from ..playback.video_decode_worker import decode_skipping_damaged

    def decoded(seek, wanted, since):
        """The pictures from ``since`` on, or None when one of them is broken. ``seek`` may land inside a group."""
        rejected, found = [], []
        with av.open(path) as container:
            stream = container.streams.video[0]
            stream.thread_type = 'AUTO'; stream.thread_count = _decode_threads()
            if seek is not None:
                container.seek(seek, stream=stream, backward=True)
            for frame in decode_skipping_damaged(container, stream, rejected):
                _check_cancel(cancelled)
                if frame.pts is not None and frame.pts < since:
                    continue
                if frame.pts is None or getattr(frame, 'is_corrupt', False):
                    return None
                found.append(frame.pts)
                if wanted and len(found) >= wanted:
                    break
        return None if any(point is None or point >= since for point in rejected) else found

    head = points[:24]
    if decoded(None, len(head), points[0]) != head:
        return False
    # Some containers seek to a picture inside a group: start one group early.
    return decoded(keys[-2] if len(keys) > 1 else keys[-1], 0, keys[-1]) == [p for p in points if p >= keys[-1]]


def _decode_threads():
    return max(4, min(16, os.cpu_count() or 8))


def _build_probe(ffmpeg, path, cancelled, *, report=None):
    import av
    from .export_steps import enter_step
    from ..playback.video_decode_worker import decode_skipping_damaged
    started = time.perf_counter()
    probe = describe(ffmpeg, path)
    points=[];rejected=[];corrupt=0;damaged_head=False
    try:
        with av.open(path) as container:
            stream = container.streams.video[0]
            stream.thread_type='AUTO';stream.thread_count=_decode_threads()
            origin = Fraction(container.start_time or 0, 1_000_000)
            length = float(container.duration or 0)/1_000_000
            time_base = Fraction(stream.time_base)
            fps = Fraction(stream.average_rate or stream.base_rate or 30)
            expected = stream.frames or int((container.duration or 0) / 1_000_000 * fps)
            for frame in decode_skipping_damaged(container, stream, rejected):
                if cancelled and cancelled(): raise InterruptedError('render cancelled')
                if frame.pts is None: raise ValueError('frame without PTS')
                # The export decoder skips the same picture and holds the
                # previous one, so the index stays the source of truth.
                if getattr(frame,'is_corrupt',False):
                    corrupt+=1;continue
                if points and frame.pts <= points[-1]: raise ValueError('non-monotonic decoded PTS')
                if not points and (rejected or corrupt): damaged_head=True
                points.append(frame.pts)
                if len(points)%64==1:
                    enter_step('media',done=min(length,max(0.,float(frame.pts*time_base-origin))),total=length,media=path)
                if report and expected and len(points) % 60 == 0:
                    report(min(1., len(points) / expected))
    except InterruptedError: raise
    except Exception as exc:
        raise ExportMediaError('MEDIA_DECODE', {'path':path, 'source_ms':''}, exc) from exc
    if not points:
        raise ExportMediaError('NO_VIDEO_FRAMES',{'path':path},'no decodable video'
            + (f' ({len(rejected)} damaged packets, {corrupt} corrupt pictures)' if rejected or corrupt else ''))
    declared = next(s for s in probe['streams'] if s['codec_type']=='video').get('nb_frames')
    # Skipped packets and pictures are why fewer frames decode than declared.
    if declared not in (None, 'N/A') and int(declared) != len(points) and not (rejected or corrupt):
        from .export_run_log import note_export
        note_export('source_frame_count', dict(path=path, declared=int(declared), decoded=len(points)))
    return MediaIndex(path,origin,time_base,tuple(points),fps,json.dumps(probe),time.perf_counter()-started,
                      tuple(rejected),corrupt,damaged_head)


class SequentialExportDecoder:
    def __init__(self, index, *, backend='cpu', cancelled=None):
        from ..playback.video_decode_worker import open_decoder
        self.index=index
        self.cancelled=cancelled
        self.gif = None
        _check_cancel(cancelled)
        if index.animation_duration_ms:
            from ..media.animated_gif import GifFrames
            self.gif = GifFrames(index.path, cancelled=cancelled)
            self.request_id = 0
            self.decoded_frames = 0
            return
        self.container,self.stream,self.backend=open_decoder(index.path,backend)
        self.last_target=None;self.request_id=0;self.generation=uuid.uuid4().hex
        self.cached=None;self.cached_pts=None;self.decoded_frames=0;self.rejected=[]
        try:
            self._seek(0)
        except BaseException:
            self.close()
            raise

    def _seek(self, pts):
        from ..playback.video_decode_worker import decode_skipping_damaged
        _check_cancel(self.cancelled)
        self.container.seek(pts,stream=self.stream,backward=True)
        _check_cancel(self.cancelled)
        # Same skipping rule as the full index (_build_probe).
        self.frames=decode_skipping_damaged(self.container,self.stream,self.rejected)
        self.current=self.future=None;self.eof=False

    def _advance(self, target):
        while not self.eof:
            _check_cancel(self.cancelled)
            if self.future is None:
                try:
                    self.future=next(self.frames)
                except StopIteration:
                    self.eof=True
                    break
                self.decoded_frames+=1
                _check_cancel(self.cancelled)
                if self.future.pts is None:
                    raise ValueError('invalid frame after seek')
                if getattr(self.future,'is_corrupt',False):
                    self.future=None  # left out of the index as well
                    continue
            if self.future.pts*self.future.time_base>target:
                if self.current is None:self.current=self.future
                break
            self.current,self.future=self.future,None

    def _restart(self, target, expected):
        """Decode again from an earlier start; returns the start PTS used."""
        starts=[0]
        if self.index.rejected_packets or self.index.corrupt_frames:
            # Pictures after a damaged keyframe lean on the group before it.
            # Half a minute back is enough there; the head of a long recording
            # could outlast the compose watchdog.
            earlier=expected-round(30/self.index.time_base)
            if earlier>self.index.pts[0]:starts.insert(0,earlier)
        for start in starts:
            try:
                self._seek(start)
                self._advance(target)
            except InterruptedError:
                raise
            except Exception:
                if start==starts[-1]:raise
                continue
            if self.current is not None and self.current.pts==expected:break
        return start

    def read(self, seconds, *, context=None, fit=None, fit_key=None, planes=None):
        """Exact frame at ``seconds``; ``fit(display_w, display_h)`` bounds only its BGRA size."""
        if self.gif is not None:
            _check_cancel(self.cancelled)
            self.request_id += 1
            pixels, start, end, frame_id = self.gif.frame_at(float(seconds)*1000)
            return pixels, dict(context or {}, request_id=self.request_id, backend='gif-indexed-rgba',
                source_ms=float(seconds)*1000, frame_pts=start, frame_seconds=start/1000,
                frame_end_ms=end, gif_frame_id=frame_id, state='FRAME', cache_bytes=self.gif.cached_bytes,
                source_opaque=False)     # a picture may have clear parts: the canvas is filled under it
        from ..playback.video_decode_worker import display_bgra
        self.request_id+=1;started=time.perf_counter()
        decoded_before,rejected_before=self.decoded_frames,len(self.rejected)
        receipt=dict(context or {}, request_id=self.request_id, generation=self.generation,
            decoder_pid=os.getpid(), command_type='export_frame', source_ms=float(seconds)*1000,
            time_base=str(self.index.time_base), source_duration=float(self.index.last+self.index.interval),
            worker_restarts=0,retries=0,**self.backend)
        try:
            _check_cancel(self.cancelled)
            target=self.index.target(seconds)+self.index.origin
            receipt['boundary_clamped']=target != Fraction(seconds)+self.index.origin
            expected=self.index.pts[max(0,bisect_right(self.index.pts,target/self.index.time_base)-1)]
            receipt.update(expected_frame_pts=expected,seek_fallback=False)
            seek_needed=(self.last_target is None and expected!=self.index.pts[0]
                         or self.last_target is not None and target<self.last_target)
            try:
                if seek_needed:
                    self._seek(0 if expected==self.index.pts[0] else expected)
                self._advance(target)
            except InterruptedError:
                raise
            except Exception:
                if not seek_needed:raise
                receipt['seek_fallback']=True
                receipt['restart_pts']=self._restart(target,expected)
            # Some FLV/container indexes seek past the desired boundary. The
            # successful full decode index, not a plausible nearby frame,
            # decides correctness. Retry from an earlier start (the head last),
            # then fail closed.
            if self.current is None or self.current.pts!=expected:
                if not receipt['seek_fallback']:
                    receipt['seek_fallback']=True
                    receipt['restart_pts']=self._restart(target,expected)
                if self.current is None or self.current.pts!=expected:
                    raise ValueError(f'decoded frame does not match full index PTS {expected}')
            self.last_target=target
            pts=self.current.pts
            cache_key = (pts, fit_key) if planes is None else (pts, fit_key, planes)
            if self.cached_pts != cache_key:
                sar = float(self.stream.sample_aspect_ratio or 1)
                raw = planes(self.current, sar) if planes is not None else None
                self.cached = ((self.current.width, self.current.height, raw) if raw is not None else
                               display_bgra(self.current, sar, fit or (max(self.current.width,self.current.height)*16,)*2,
                                            copy=False))
                self.cached_pts = cache_key
            source_format = self.current.format
            source_opaque = not source_format.has_palette and not any(
                component.is_alpha for component in source_format.components
            )
            receipt.update(frame_pts=pts,frame_seconds=float(pts*self.current.time_base-self.index.origin),
                source_opaque=source_opaque,
                next_pts=self.future.pts if self.future else None, state='FRAME', eof=self.eof,
                decoded_frames=self.decoded_frames-decoded_before,
                rejected_packets=len(self.rejected)-rejected_before,
                elapsed_ms=(time.perf_counter()-started)*1000)
            return self.cached,receipt
        except InterruptedError:
            raise
        except Exception as exc:
            if self.index.basis == 'packets':
                receipt.update(index_basis='packets', index_path=self.index.path)
                distrust(self.index)
            raise ExportMediaError('FRAME_REQUEST',receipt,exc) from exc

    def close(self):
        if self.gif is not None:
            self.gif.close()
            return
        box, self.container = self.container, None
        # The decoder closes with its last reference, not with the file, and every picture it made is one.
        self.stream = self.frames = self.current = self.future = self.cached = None
        if box is not None:
            box.close()


def identity_video_graph(graph, media_path):
    """Prove a V1 graph is equivalent to the original media, including audio."""
    from ..media.animated_gif import is_frame_image
    if is_frame_image(media_path) or graph.get('chapter_bar'):
        return False                        # 章节进度条 is painted over the picture
    tracks=[t for t in graph.get('video_tracks',[]) if t.get('enabled',True)]
    if len(tracks)!=1: return False
    clips=[c for c in tracks[0].get('clips',[]) if c.get('enabled',True)]
    if len(clips)!=1: return False
    c=clips[0];assets={a['asset_id']:a for a in graph['media_pool']}
    if Path(assets[c['asset_id']]['canonical_source']).resolve()!=Path(media_path).resolve():return False
    if c['source_in_ms']!=0 or c['timeline_in_ms']!=0 or c['source_out_ms']!=c['timeline_out_ms'] or c.get('playback_rate',1)!=1:return False
    t=c.get('transform',{});e=c.get('effects',{})
    defaults=dict(anchor_x=.5,anchor_y=.5,position_x=.5,position_y=.5,scale_x=1.,scale_y=1.,rotation=0.,opacity=1.,fit_mode='contain')
    if any(t.get(k,v)!=v for k,v in defaults.items()):return False
    if e.get('blendMode','normal')!='normal' or (e.get('chromaKey') or {}).get('enabled'):return False
    if e.get('redactions') or e.get('crop') or e.get('parentRef') or e.get('looksV1') or e.get('trackMatte') or e.get('matteSource'):return False
    audio=graph.get('audio_mix')
    if audio is None:return True
    if len(audio)!=1:return False
    a=audio[0]
    return (Path(a['source_path']).resolve()==Path(media_path).resolve() and a['source_in_ms']==0
        and a['timeline_in_ms']==0 and a['timeline_out_ms']==c['timeline_out_ms']
        and 'playbackPitchV1' not in a
        and a.get('gain_db',0)==0 and a.get('playback_rate',1)==1 and int(a.get('stream_index',0))==0)
