"""One clock-following PCM decoder and one Windows audio sink for Studio."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
import math
import os
import subprocess
import sys
import threading
import time
import numpy as np
from typing import Any, Mapping

from PySide6.QtCore import QCoreApplication, QIODevice, QObject, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from ..runtime_paths import get_runtime_paths
from ..system.qt_threads import delete_after, outlives
from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
from ..diagnostics.playback_probe import measured
from .playback_clock import decoder_speed


SAMPLE_RATE = 48_000
CHANNELS = 2
BYTES_PER_SAMPLE = 2
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * BYTES_PER_SAMPLE
# PCM that must be queued before the sink starts and before the transport
# treats audio as ready. 2026-12-06: 80 ms -> 40 ms. The in-process decoder
# fills this within a few milliseconds of a seek; the native sink keeps its
# own 80 ms buffer (SINK_BUFFER_SECONDS) against callback jitter.
PREBUFFER_SECONDS = 0.04
SINK_BUFFER_SECONDS = 0.08
#: Longest way from a jump's target to the picture it lands on (a frame at 10 fps).
LANDING_MS = 100.
PREBUFFER_BYTES = round(BYTES_PER_SECOND * PREBUFFER_SECONDS)

DRIFT_RESTART_THRESHOLD_PAUSED_MS = 80.0
DRIFT_RESTART_THRESHOLD_PLAYING_MS = 280.0


# 2026-12-06: steady playback emits these states dozens of times a second.
# They carry only the scalars the clock and the readiness gate read; the full
# diagnostic record (lists, command line, device description) is sent when a
# generation or state changes and at most every FULL_TELEMETRY_INTERVAL_S.
_HOT_TELEMETRY_STATES = frozenset({'SYNCED', 'PLAYING', 'PAUSED', 'BUFFERED'})
FULL_TELEMETRY_INTERVAL_S = 0.5
_TELEMETRY_OWNER_KEYS = ('session_generation', 'source_generation', 'endpoint_generation')


def merge_telemetry(previous, payload) -> dict:
    """Lay a partial (hot-path) record over the last full one of the same owner.

    Readers keep seeing every field: the hot scalars are current and the
    diagnostic fields are at most FULL_TELEMETRY_INTERVAL_S old.
    """
    if not payload.get('telemetry_partial'):
        return dict(payload)
    if not previous or any(previous.get(key) != payload.get(key) for key in _TELEMETRY_OWNER_KEYS):
        return dict(payload)
    merged = {**previous, **payload}
    if not previous.get('telemetry_partial'):
        merged.pop('telemetry_partial', None)
    return merged


def decoder_restart_required(
    *,
    process_alive: bool,
    same_source: bool,
    same_rate: bool,
    drift_ms: float,
    paused: bool,
    previous_drift_ms: float | None,
    decoder_ready: bool = True,
    allow_drift_restart: bool = True,
) -> bool:
    """Decide whether the ffmpeg decoder must be restarted.

    Hard conditions (dead process, source/rate change) restart immediately.
    Drift must exceed the threshold on two consecutive synchronize samples in
    the *audio-lagging* direction.  ``drift_ms`` is ``requested - estimated``:
    a positive value means the sink is behind the project clock and a restart
    can catch it up.  A negative value means the sink is already ahead;
    restarting at the earlier requested position would replay old audio and,
    on a long FLV seek, discard the only decoder that has begun producing PCM.
    """
    if not process_alive or not same_source or not same_rate:
        return True
    if not decoder_ready:
        return False
    if not allow_drift_restart:
        return False
    threshold = (
        DRIFT_RESTART_THRESHOLD_PAUSED_MS if paused else DRIFT_RESTART_THRESHOLD_PLAYING_MS
    )
    if drift_ms <= threshold:
        return False
    return previous_drift_ms is not None and previous_drift_ms > threshold


@dataclass(frozen=True)
class AudioOutputSpec:
    sample_rate: int
    channels: int
    sample_format: QAudioFormat.SampleFormat
    bytes_per_sample: int
    ffmpeg_format: str

    @property
    def bytes_per_frame(self) -> int:
        return self.channels * self.bytes_per_sample

    @property
    def bytes_per_second(self) -> int:
        return self.sample_rate * self.bytes_per_frame


def _audio_output_spec(audio_format: QAudioFormat) -> AudioOutputSpec | None:
    mapping = {
        QAudioFormat.SampleFormat.UInt8: (1, "u8"),
        QAudioFormat.SampleFormat.Int16: (2, "s16le"),
        QAudioFormat.SampleFormat.Int32: (4, "s32le"),
        QAudioFormat.SampleFormat.Float: (4, "f32le"),
    }
    sample_format = audio_format.sampleFormat()
    encoded = mapping.get(sample_format)
    if encoded is None or audio_format.sampleRate() <= 0 or audio_format.channelCount() <= 0:
        return None
    return AudioOutputSpec(
        sample_rate=int(audio_format.sampleRate()),
        channels=int(audio_format.channelCount()),
        sample_format=sample_format,
        bytes_per_sample=encoded[0],
        ffmpeg_format=encoded[1],
    )


_RMS_FORMATS = {
    QAudioFormat.SampleFormat.UInt8: (np.dtype("u1"), 128.),
    QAudioFormat.SampleFormat.Int16: (np.dtype("<i2"), 32768.),
    QAudioFormat.SampleFormat.Int32: (np.dtype("<i4"), 2147483648.),
    QAudioFormat.SampleFormat.Float: (np.dtype("<f4"), 1.),
}


def _pcm_rms(payload: bytes, sample_format: QAudioFormat.SampleFormat) -> float:
    """Normalized RMS for the exact PCM representation written to the sink."""

    spec = _RMS_FORMATS.get(sample_format)
    if not payload or spec is None:
        return 0.0
    dtype, scale = spec
    count = len(payload) // dtype.itemsize
    if not count:
        return 0.0
    # Both producer and sink sample the complete callback. One private
    # float64 array prevents integer overflow and preserves decoder bytes.
    values = np.frombuffer(payload, dtype=dtype, count=count).astype(np.float64)
    if sample_format == QAudioFormat.SampleFormat.UInt8:
        values -= 128.
    elif sample_format == QAudioFormat.SampleFormat.Float:
        np.fmin(values, 1., out=values)
        np.fmax(values, -1., out=values)
    np.square(values, out=values)
    return math.sqrt(float(values.sum()) / count) / scale


def studio_ffmpeg_path() -> Path:
    from ..system.platform_media import ffmpeg_tool
    bundled = ffmpeg_tool(root=get_runtime_paths().install_root)
    if bundled.is_file() or getattr(sys, 'frozen', False):
        return bundled
    for directory in os.get_exec_path():
        folder = Path(directory.strip('"'))
        if folder.is_absolute() and folder != Path.cwd():
            candidate = folder / bundled.name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
    return bundled


def _atempo_chain(rate: float) -> str:
    remaining = decoder_speed(rate)
    if abs(remaining-1.) < .000001:
        return "anull"
    values: list[float] = []
    while remaining > 2.0:
        values.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        values.append(0.5)
        remaining /= 0.5
    values.append(remaining)
    # Six digits are 10 ms off after six hours at 1.0333333: a speed they cannot write gets twelve.
    return ",".join(f"atempo={value:.6f}" if float(f"{value:.6f}") == value else f"atempo={value:.12f}" for value in values)


def _decode_input(source, seek_ms, stream_index, decode_source):
    """Read an indexed audio-only copy of an unindexed FLV when one is ready.

    ``decode_source`` = {"path", "offset_ms"} from IndexedMediaCache: the copy
    keeps the original audio timestamps, and ``offset_ms`` (container start of
    the original minus start of the copy) keeps ``-ss`` in the SAME source
    time domain. FFmpeg's FLV seek scans from the file head (0.3-1.5 s per
    seek on an hour-long recording); the copy seeks in ~20 ms. Positions below
    the head threshold decode from the first sample in both files.
    """
    if not isinstance(decode_source, Mapping) or (int(stream_index or 0) != 0 and not decode_source.get('all_streams')):
        # The seek copy holds the first audio stream only (2026-10-24).
        return source, seek_ms, stream_index
    path = str(decode_source.get("path") or "")
    if not path or not os.path.isfile(path):
        return source, seek_ms, stream_index
    if seek_ms >= 250:
        seek_ms = max(0, int(seek_ms) + int(decode_source.get("offset_ms") or 0))
    return path, seek_ms, stream_index


# An input seek decodes this much before the target and trims it by timestamp:
# FFmpeg's own accurate seek drops the AAC frame that holds the target in some
# containers (an M4A started up to 23 ms early, 2026-12-18).
SEEK_PREROLL_MS = 100


def _seek_preroll_ms(seek_ms) -> int:
    return min(SEEK_PREROLL_MS, max(0, int(seek_ms)))


def stream_lead_filter(stream_start_ms, source_ms) -> str:
    """Silence a late-starting stream keeps before its first sample (2026-10-24).

    FFmpeg starts a decoded stream at its first sample, so a dub track that
    begins 3 s into the file would play 3 s early from any position before
    that. ``stream_start_ms`` is the stream start relative to the container
    (0 = nothing to add, which is every first audio stream: they keep their
    earlier behaviour). Placed right after ``asetpts=PTS-STARTPTS``.
    """
    lead = float(stream_start_ms or 0.0) - max(0.0, float(source_ms or 0.0))
    return f"adelay={round(lead)}:all=1," if lead >= 1.0 else ""


def _with_decode_source(layer: dict) -> dict:
    """Attach a ready audio seek copy (FLV only); the source stays the identity."""
    span=layer.get('decoder_span')
    if span:
        # The editor still exposes each child's own bounds and IDs. The
        # decoder reads through a split only if the plan proved continuity.
        layer.setdefault('editor_source_out_ms',layer.get('source_out_ms'))
        layer['source_out_ms']=span[3]
    source = str(layer.get("source_path") or "")
    if source.lower().endswith((".flv", ".ts", ".m2ts", ".mts")):
        try:
            from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
            decode = GLOBAL_INDEXED_MEDIA.audio_seek_source(source)
        except Exception:
            decode = None
        if decode:
            layer["decode_source"] = dict(decode)
    return layer


def _decoder_owner(layer):
    span=layer.get('decoder_span')
    return tuple(span) if span else (layer.get('clip_id'),layer.get('audio_clip_id'))


def build_audio_decode_command(
    ffmpeg: str | os.PathLike[str],
    source: str | os.PathLike[str],
    *,
    source_ms: int,
    rate: float,
    sample_rate: int = SAMPLE_RATE,
    channels: int = CHANNELS,
    pcm_format: str = "s16le",
    gain_db: float = 0.,
    source_out_ms: int | None = None,
    av_sync_map=None,
    audio_envelopes=(), project_ms=0, transport_rate=1., stream_index=0,
    decode_source=None, stream_start_ms=0.,
) -> list[str]:
    from ..timeline.studio_track_gain import gain_amplitude
    # Window positions are audio-content ms; a gappy recording's file
    # timestamps need the AV sync map translation before the input seek.
    seek_ms = int(source_ms)
    if av_sync_map is not None and not av_sync_map.is_identity and seek_ms >= 250:
        seek_ms = int(av_sync_map.content_to_source_ms(seek_ms))
    use_seek = seek_ms >= 250
    source, seek_ms, stream_index = _decode_input(source, seek_ms, stream_index, decode_source)
    filters = []
    preroll_ms = _seek_preroll_ms(seek_ms) if use_seek else 0
    if preroll_ms:
        filters.extend((f"atrim=start={preroll_ms/1000:.6f}", "asetpts=PTS-STARTPTS"))
    # Input -ss at/near zero skips AAC priming twice in the bundled FFmpeg.
    # Decode the short head normally and trim samples after decoding instead.
    head_ms = max(0, int(source_ms)) if source_ms < 250 else 0
    if head_ms:
        filters.extend((f"atrim=start={head_ms/1000:.6f}", "asetpts=PTS-STARTPTS"))
    lead = stream_lead_filter(stream_start_ms, source_ms)
    if lead:
        filters.extend(([] if head_ms or preroll_ms else ["asetpts=PTS-STARTPTS"]) + [lead.rstrip(",")])
    if source_out_ms is not None:
        filters.append(f"atrim=duration={max(0, source_out_ms-source_ms)/1000.0:.6f}")
    if source_out_ms is not None and abs(rate-1.) > .000001:
        filters.append("apad=pad_dur=0.1")
    filters.append(_atempo_chain(rate))
    if gain_db:
        filters.append(f"volume={gain_amplitude(gain_db):.9f}")
    if source_out_ms is not None:
        filters.append(f"atrim=duration={max(0, source_out_ms-source_ms)/1000.0/decoder_speed(rate):.6f}")
    from .audio_envelope import envelope_filter
    envelope = envelope_filter(audio_envelopes, origin_ms=project_ms, clock_rate=transport_rate, channels=channels)
    if envelope:
        filters.append(envelope.rstrip(','))
    return [
        str(Path(ffmpeg)), "-hide_banner", "-loglevel", "error", "-nostdin",
        *(["-ss", f"{max(0, seek_ms - preroll_ms) / 1000.0:.6f}"] if use_seek else []),
        "-i", str(Path(source)),
        "-map", f"0:a:{int(stream_index)}", "-vn", "-sn", "-dn", "-af", ",".join(filters),
        "-f", str(pcm_format), "-ac", str(max(1, int(channels))),
        "-ar", str(max(1, int(sample_rate))), "pipe:1",
    ]


def build_audio_mix_command(ffmpeg, layers, *, transport_rate=1.0,
                            sample_rate=SAMPLE_RATE, channels=CHANNELS, pcm_format="s16le", separate=False,
                            av_sync_map=None):
    """Align each input at the same project instant before a single PCM mix."""
    from ..timeline.studio_track_gain import gain_amplitude
    command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin"]
    filters = []
    durations = []
    rates = [decoder_speed(float(x.get('playback_rate') or 1.) * transport_rate) for x in layers]
    # A common WSOLA state preserves relative phase of correlated recordings.
    # Independent states selected different overlap offsets even when both
    # clocks/start positions were correct. Do not collapse legitimate clips.
    joint_rate = rates[0] if len(rates) > 1 and max(rates)-min(rates) < 1e-8 else None
    # amerge ends at its shortest input. Pad each lane to the *longest*
    # bounded clip duration so one short audio stream cannot silence V1+V2.
    mix_duration = max((max(0, int(x['source_out_ms'])-int(x.get('source_ms',0)))/1000/
                        decoder_speed(float(x.get('playback_rate') or 1.)*transport_rate)
                        for x in layers),default=0.) if all(x.get('source_out_ms') is not None for x in layers) else None
    for index, layer in enumerate(layers):
        source_ms = max(0, int(layer.get('source_ms', 0)))
        seek_ms = source_ms
        if av_sync_map is not None and not av_sync_map.is_identity and seek_ms >= 250:
            seek_ms = int(av_sync_map.content_to_source_ms(seek_ms))
        use_seek = seek_ms >= 250
        input_path, seek_ms, stream_index = _decode_input(
            layer['source_path'], seek_ms, int(layer.get('stream_index', 0)), layer.get('decode_source'))
        layer = {**layer, 'stream_index': stream_index}
        preroll_ms = _seek_preroll_ms(seek_ms) if use_seek else 0
        command += (["-ss", f"{max(0, seek_ms - preroll_ms)/1000:.6f}"] if use_seek else [])
        command += ["-i", str(input_path)]
        head = f"atrim=start={source_ms/1000:.6f},asetpts=PTS-STARTPTS," if 0 < source_ms < 250 else ""
        if preroll_ms:
            head = f"atrim=start={preroll_ms/1000:.6f},asetpts=PTS-STARTPTS,"
        rate = decoder_speed(float(layer.get('playback_rate') or 1.) * transport_rate)
        if layer.get('source_out_ms') is not None:
            durations.append(max(0, int(layer['source_out_ms'])-int(layer.get('source_ms', 0)))/1000/rate)
        limit = (f"atrim=duration={max(0, int(layer['source_out_ms'])-int(layer.get('source_ms', 0)))/1000:.6f},"
                 if layer.get('source_out_ms') is not None else "")
        lane_rate = 1. if joint_rate is not None else rate
        tail = (f"atrim=duration={max(0, int(layer['source_out_ms'])-int(layer.get('source_ms',0)))/1000/lane_rate:.6f},"
                if limit else "")
        pad = "apad=pad_dur=0.1," if limit and abs(lane_rate-1.) > .000001 else ""
        pad_duration = mix_duration * joint_rate + .1 if joint_rate is not None and mix_duration is not None else mix_duration
        from .audio_envelope import envelope_filter
        clip_rate = max(.01,float(layer.get('playback_rate') or 1.))
        envelope = envelope_filter(layer.get('audio_envelopes',()), origin_ms=layer.get('project_ms',0),
            clock_rate=lane_rate/clip_rate, channels=channels)
        lead = stream_lead_filter(layer.get('stream_start_ms', 0.), source_ms)
        filters.append(f"[{index}:a:{int(layer.get('stream_index',0))}]{head}{limit}asetpts=PTS-STARTPTS,{lead}{pad}{_atempo_chain(lane_rate)},{tail}"
                       f"{envelope}volume={1. if separate else gain_amplitude(layer.get('gain_db', 0.)):.9f},"
                       f"aresample={sample_rate},aformat=sample_fmts=flt:channel_layouts={channels}c,"
                       +(f"apad=whole_dur={pad_duration:.6f}" if (separate or joint_rate is not None) and pad_duration is not None else "apad=pad_dur=0.1")+f"[a{index}]")
    inputs = ''.join(f"[a{i}]" for i in range(len(layers)))
    finish = f",atrim=duration={max(durations):.6f}" if len(durations) == len(layers) else ""
    combine = f"amerge=inputs={len(layers)}" if separate else f"amix=inputs={len(layers)}:duration=longest:dropout_transition=0:normalize=0"
    shared_tempo = ',' + _atempo_chain(joint_rate) if joint_rate is not None else ''
    filters.append(f"{inputs}{combine}{shared_tempo}{finish}[mix]")
    return command + ["-filter_complex_threads", "1", "-filter_complex", ';'.join(filters),
                      "-map", "[mix]", "-vn", "-sn", "-dn", "-f", pcm_format,
                      "-ac", str(channels*len(layers) if separate else channels), "-ar", str(sample_rate), "pipe:1"]


def trim_startup_pcm(
    payload: bytes, *, chunk_source_ms: float, requested_source_ms: float,
    effective_rate: float, bytes_per_second: int, bytes_per_frame: int,
) -> tuple[bytes, float]:
    """Discard decoded startup audio that is already behind the media clock."""
    source_ms_per_byte = decoder_speed(effective_rate) * 1000.0 / max(1, int(bytes_per_second))
    trim_bytes = int(
        max(0.0, float(requested_source_ms) - float(chunk_source_ms)) / source_ms_per_byte
    )
    trim_bytes = min(len(payload), trim_bytes)
    frame_bytes = max(1, int(bytes_per_frame))
    trim_bytes -= trim_bytes % frame_bytes
    retained_source_ms = float(chunk_source_ms) + trim_bytes * source_ms_per_byte
    return payload[trim_bytes:], retained_source_ms


def _mix_lanes(self, payload, first=None):
    """One read of the ring as float frames, with its gains, their ramp, the lanes an edit silenced and its splice.

    ``first`` is the project frame it begins with, where that is known.
    """
    spec = self._mix_spec
    values = np.frombuffer(payload,dtype='<f4').reshape(-1,len(self._mix_ids),spec.channels)
    frames = len(values)
    gains = self._mix_gains
    gates = getattr(self, '_gates', ())
    if gates:
        ahead = [0 if at is None or first is None else at - first for _, _, at in gates]
        cut = min((x for x in ahead if 0 < x < frames), default=0)
        if cut:         # what lies before the cut is still right
            size = len(payload) // frames * cut
            return np.concatenate([_mix_lanes(self, payload[:size], first), _mix_lanes(self, payload[size:], first+cut)])
        gated = frozenset().union(*(keys for (_, keys, _), x in zip(gates, ahead) if x <= 0))
        gains = gains * np.array([key not in gated for key in self._mix_ids], dtype=np.float32)
    ramp = min(frames, max(1, round(spec.sample_rate*.005)))
    mixed = np.einsum('nlc,l->nc',values,gains)
    if not np.array_equal(gains,self._mix_previous):
        delta = np.linspace(1.,0.,ramp,dtype=np.float32)[:,None,None]
        mixed[:ramp] += (values[:ramp]*delta*(self._mix_previous-gains)[None,:,None]).sum(axis=1)
    self._mix_previous = gains.copy()
    fade = getattr(self, '_fade', None)
    if fade is not None:
        # A lane that both plans share comes out exactly as it is.
        count, total = min(len(mixed), len(fade)), round(spec.sample_rate*.005)
        weight = (np.arange(len(fade), len(fade)-count, -1, dtype=np.float32) / (total+1))[:, None]
        mixed[:count] += (fade[:count] - mixed[:count]) * weight
        self._fade = fade[count:] if count < len(fade) else None
    return mixed


def _first_frame(self, payload):
    """The project frame that these bytes, just taken from the ring, begin with."""
    after = getattr(self, 'timeline_frame', None)
    return None if after is None else after - len(payload) // (len(self._mix_ids) * 4 * self._mix_spec.channels)


def _sink_bytes(self, mixed):
    """Finished frames in the sink's own format; the meter sees them before the clip."""
    spec = self._mix_spec
    meter = getattr(self, 'meter', None)
    if meter is not None:
        # Measured before the sink clip so a hot mix still lights the lamp.
        meter.feed(mixed)
        record = meter.take_record()
        callback = self.meter_callback
        if record is not None and callback is not None:
            callback(record)
    mixed = np.clip(mixed,-1.,1.)
    if spec.ffmpeg_format == 's16le': return (mixed*32767).astype('<i2').tobytes()
    if spec.ffmpeg_format == 's32le': return (mixed.astype(np.float64)*2147483647).astype('<i4').tobytes()
    if spec.ffmpeg_format == 'u8': return ((mixed+1.)*127.5).astype('u1').tobytes()
    return mixed.astype('<f4').tobytes()


class _PcmRingDevice(QIODevice):
    data_available = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        sample_format: QAudioFormat.SampleFormat = QAudioFormat.SampleFormat.Int16,
        capacity_bytes: int = BYTES_PER_SECOND,
    ) -> None:
        super().__init__(parent)
        self._condition = threading.Condition()
        self._wake_lock = threading.Lock()
        self._wake_pending = False
        self._chunks: deque[bytes] = deque()
        self._size = 0
        self._generation = 0
        self._sample_format = sample_format
        self._capacity_bytes = max(4096, int(capacity_bytes))
        self.produced_bytes = 0
        self.consumed_bytes = 0
        self.producer_rms = 0.0
        self.consumed_rms = 0.0
        self.append_count = 0
        self.read_calls = 0
        self.read_nonempty_calls = 0
        self.last_read_bytes = 0
        self.wake_emit_count = 0
        self.wake_suppressed_count = 0
        # ``None`` means the current decoder has not produced its first PCM
        # frame yet.  Zero is a valid source timestamp and must not be used as
        # the "not ready" sentinel.
        self.stream_source_start_ms: float | None = None
        self._mix_spec = None
        self._mix_ids = ()
        self._mix_gains = np.ones(1, dtype=np.float32)
        self._mix_previous = self._mix_gains.copy()
        # Lanes an edit has made wrong, silent until the edited plan is here:
        # (serial, lanes, project frame it holds from or None: at once).
        self._gates = []
        self._gate_serial = 0
        self._fade = None               # what the previous plan had at a splice
        # Project sample of the next frame the sink takes; None: unknown.
        self.timeline_frame: int | None = None
        self._raw_ratio = 1
        # At another speed the ring still holds the film's own rate and this
        # filter is the last step before the sink: project_pcm.LiveTempo.
        self._tempo = None
        self.empty_reads = 0
        self.callback_gaps_ms = deque(maxlen=4096)
        self._last_callback = 0.
        self.end_of_stream = False
        self.starvation_episodes = 0
        self._starved = False
        self.mix_cost_ms = deque(maxlen=4096)
        self.publish_enabled = True
        self.last_pcm_write_at = 0.
        self.input_metrics = []
        # 2026-12-06: project-bus meter on the exact float mix handed to the
        # sink (replaces the Studio meter's own FFmpeg process).
        self.meter = None
        self.meter_callback = None
        # QIODevice's own read-ahead buffer has no transport generation.
        # The Python ring must be the ONLY queue, or stopped/preroll PCM can
        # survive a reset and be replayed by the next native sink session.
        self.open(QIODevice.OpenModeFlag.ReadOnly | QIODevice.OpenModeFlag.Unbuffered)

    def configure_mix(self, ids, spec, gains, speed=1.):
        """``speed``: this stream's PCM comes at the film's own rate and is heard at that speed."""
        with self._condition:
            self._mix_spec = spec
            self._mix_ids = tuple(ids)
            self._raw_ratio = len(ids)*4/spec.bytes_per_sample
            self._mix_gains = np.array(gains,dtype=np.float32)
            self._mix_previous = self._mix_gains.copy()
            self._gates = []
            self._tempo = None
            if abs(speed-1.) > 1e-6:
                from .project_pcm import LiveTempo
                self._tempo = LiveTempo(spec.sample_rate, spec.channels, speed)
            self.publish_enabled = False
            meter = self.meter
            if meter is None or meter.sample_rate != spec.sample_rate or meter.channels != spec.channels:
                from .pcm_meter import PcmLoudnessMeter
                self.meter = PcmLoudnessMeter(spec.sample_rate, spec.channels)

    @property
    def speed(self) -> float:
        """Frames of the ring for one frame of the sink."""
        tempo = self._tempo
        return tempo.speed if tempo is not None else 1.

    def frames_for(self, seconds) -> int:
        """Frames of the ring that certainly give the sink so much sound."""
        tempo = self._tempo
        frames = self._mix_spec.sample_rate * seconds
        return round(frames) if tempo is None else round((frames + tempo.lag) * tempo.speed) + tempo.block

    def quiesce_output(self) -> int:
        with self._condition:
            self.publish_enabled = False
            return self.consumed_bytes

    def set_gains(self, gains):
        with self._condition:
            values = [gains.get(key,1.) for key in self._mix_ids] if isinstance(gains, Mapping) else list(gains)
            if len(values) == len(self._mix_ids):
                self._mix_gains = np.array(values,dtype=np.float32)

    def gate_lanes(self, tracks, first=None, *, more=False) -> bool:
        """Silence the lanes of these tracks in everything the sink has not taken yet, or from project frame ``first`` on.

        ``more``: beside the gates of edits whose plan is still on its way; else in their place.
        """
        with self._condition:
            keys = frozenset(tracks) & frozenset(self._mix_ids)
            self._gate_serial += 1
            self._gates = [*(self._gates if more else ()), *([(self._gate_serial, keys, first)] if keys else ())]
            return bool(keys)

    def skip(self, frames, source_ms) -> bool:
        """Leave out the first frames of a stream the sink has taken nothing of yet."""
        with self._condition:
            size = frames * len(self._mix_ids) * 4 * self._mix_spec.channels if self._mix_spec else 0
            if size <= 0 or self.consumed_bytes or self._size <= size:
                return False
            self._size -= size
            self.produced_bytes -= round(size/self._raw_ratio/self.speed)
            while size:
                chunk = self._chunks.popleft()
                if len(chunk) > size:
                    self._chunks.appendleft(chunk[size:])
                size -= min(size, len(chunk))
            if self.timeline_frame is not None:
                self.timeline_frame += frames
            if self.stream_source_start_ms is not None:
                self.stream_source_start_ms += source_ms
            self._condition.notify_all()
            return True

    def timeline_position(self) -> int | None:
        with self._condition:
            return self.timeline_frame if self.publish_enabled else None

    def splice(self, first, chunks, ids, gains, shift, stop_event, gate=None):
        """Exchange all PCM the sink has not taken for ``chunks`` (project frame ``first`` on).

        ``shift`` is how far the edit moved project time. The gate that this edit set
        (``gate``: its serial) is lifted, that of a later one stays. Returns the ring's
        new generation, or None when this stream may not be continued any more.
        """
        with self._condition:
            spec = self._mix_spec
            if stop_event.is_set() or self.timeline_frame is None or not self.publish_enabled or spec is None:
                return None
            if self._tempo is not None and self._tempo.limit is not None:
                return None         # the filter has already had its end
            position = self.timeline_frame + shift
            skip = (position - first) * len(ids) * 4 * spec.channels
            if skip < 0:
                return None
            rest = b''.join(chunks)[skip:]
            old = b''.join(self._chunks)[:round(spec.sample_rate*.005) * len(self._mix_ids) * 4 * spec.channels]
            self._fade = _mix_lanes(self, old, self.timeline_frame) if old else None
            self._generation += 1
            self._chunks.clear()
            if rest:
                self._chunks.append(rest)
            self._size = len(rest)
            self._mix_ids = tuple(ids)
            self._raw_ratio = len(ids)*4/spec.bytes_per_sample
            self._mix_gains = np.array(gains, dtype=np.float32)
            self._mix_previous = self._mix_gains.copy()
            self._gates = [(serial, keys, None if at is None else at + shift) for serial, keys, at in self._gates
                           if gate is not None and serial > gate]
            self.timeline_frame = position
            self.produced_bytes = self.consumed_bytes + round(self._size/self._raw_ratio/self.speed)
            self.end_of_stream = self._starved = False
            self._condition.notify_all()
            return self._generation

    def _mix_output(self, payload):
        spec = self._mix_spec
        if spec is None:
            return payload
        return _sink_bytes(self, _mix_lanes(self, payload, _first_frame(self, payload)))

    def reset_stream(self) -> int:
        with self._condition:
            self._generation += 1
            self._chunks.clear()
            self._size = 0
            self.produced_bytes = 0
            self.consumed_bytes = 0
            self.producer_rms = 0.0
            self.consumed_rms = 0.0
            self.input_metrics = []
            self.append_count = 0
            self.read_calls = 0
            self.read_nonempty_calls = 0
            self.last_read_bytes = 0
            self.last_pcm_write_at = 0.
            self.wake_emit_count = 0
            self.wake_suppressed_count = 0
            self.stream_source_start_ms = None
            self.timeline_frame = self._fade = self._tempo = None
            self._gates = []
            self.end_of_stream = False
            self.starvation_episodes = self.empty_reads = 0
            self._starved = False
            self._last_callback = 0.
            self.callback_gaps_ms.clear()
            self.mix_cost_ms.clear()
            if self.meter is not None:
                self.meter.reset()
            self._condition.notify_all()
            return self._generation

    def source_start_snapshot(self) -> tuple[int, float | None]:
        """Return the source timestamp published by the current ring owner."""
        with self._condition:
            return self._generation, self.stream_source_start_ms

    def has_produced_pcm(self) -> bool:
        """Report PCM production for the currently owned decoder stream."""
        with self._condition:
            return self.produced_bytes > 0

    def append(
        self, payload: bytes, generation: int, stop_event: threading.Event,
        *, source_start_ms: float | None = None,
    ) -> bool:
        if not payload:
            return False
        with self._condition:
            while (
                generation == self._generation
                and self._size >= self._capacity_bytes*self._raw_ratio*max(1., self.speed)
                and not stop_event.is_set()
            ):
                self._condition.wait(0.05)
            if generation != self._generation or stop_event.is_set():
                return False
            if self.produced_bytes == 0 and source_start_ms is not None:
                self.stream_source_start_ms = max(0.0, float(source_start_ms))
            self._chunks.append(bytes(payload))
            self._size += len(payload)
            self.produced_bytes += round(len(payload)/self._raw_ratio/self.speed)
            self.append_count += 1
            if self._mix_spec is None:
                self.producer_rms = _pcm_rms(payload, self._sample_format)
            elif self.append_count == 1 or self.append_count % 12 == 0:
                # These are the real interleaved decoder lanes, before gain
                # and summing. Keep input silence separate from sink silence.
                values=np.frombuffer(payload,dtype='<f4').reshape(-1,len(self._mix_ids),self._mix_spec.channels)
                self.input_metrics=[dict(track_id=key,rms=float(np.sqrt(np.mean(values[:,i,:]**2))),
                    peak=float(np.max(np.abs(values[:,i,:]))),nonzero_samples=int(np.count_nonzero(values[:,i,:])),
                    samples=int(values[:,i,:].size),sample_format='f32le',sample_rate=self._mix_spec.sample_rate,
                    channels=self._mix_spec.channels,monotonic=time.monotonic()) for i,key in enumerate(self._mix_ids)]
                mixed=np.einsum('nlc,l->nc',values,self._mix_gains)
                self.producer_rms=float(np.sqrt(np.mean(mixed**2)))
        # readyRead belongs to the sink's own thread (_audio_data_available).
        # From this decoder thread it reaches Qt's stream as a queued call that
        # still runs after reset()/stop() destroyed the stream, and the whole
        # endpoint process ends with "pure virtual method called".
        # Decoder chunks can arrive much faster than the Qt worker can service
        # them. Keep at most one queued wakeup so control messages (especially
        # shutdown) cannot be starved behind thousands of redundant resumes.
        with self._wake_lock:
            should_wake = not self._wake_pending
            if should_wake:
                self._wake_pending = True
                self.wake_emit_count += 1
            else:
                self.wake_suppressed_count += 1
        if should_wake:
            self.data_available.emit()
        return True

    def readData(self, maxlen: int) -> bytes:
        with self._condition:
            self.read_calls += 1
            if not self.publish_enabled:
                return b''
            now = time.perf_counter()
            if self._last_callback:
                self.callback_gaps_ms.append((now-self._last_callback)*1000)
            self._last_callback = now
            output_frame = self._mix_spec.bytes_per_frame if self._mix_spec else 1
            wanted = int((max(0,int(maxlen))//output_frame)*output_frame*self._raw_ratio)
            mix_started = time.perf_counter()
            if self._tempo is not None:
                self._fill_tempo(max(0,int(maxlen))//output_frame)
            if wanted <= 0 or not (self._chunks if self._tempo is None else self._tempo.ready):
                self.last_read_bytes = 0
                self.empty_reads += 1
                if wanted > 0 and not self.end_of_stream and self.produced_bytes > 0 and not self._starved:
                    self.starvation_episodes += 1
                    self._starved = True
                return b""
            self._starved = False
            if self._tempo is None:
                payload = self._mix_output(self._take(wanted))
            else:
                payload = _sink_bytes(self, self._tempo.take(int(maxlen)//output_frame))
            self.consumed_bytes += len(payload)
            self.last_read_bytes = len(payload)
            if payload:
                self.read_nonempty_calls += 1
            self.consumed_rms = _pcm_rms(payload, self._sample_format)
            self.mix_cost_ms.append((time.perf_counter()-mix_started)*1000)
            return payload

    def _take(self, wanted) -> bytes:
        """The next raw bytes of the ring; whoever takes them has them, no edit changes them any more."""
        result = bytearray()
        while self._chunks and len(result) < wanted:
            chunk = self._chunks.popleft()
            take = min(len(chunk), wanted - len(result))
            result.extend(chunk[:take])
            if take < len(chunk):
                self._chunks.appendleft(chunk[take:])
            self._size -= take
        self._condition.notify_all()
        if self.timeline_frame is not None:
            self.timeline_frame += len(result) // (len(self._mix_ids) * 4 * self._mix_spec.channels)
        return bytes(result)

    def _fill_tempo(self, wanted) -> None:
        """Give the speed filter just as much as ``wanted`` frames need: what it holds is out of an edit's reach."""
        tempo = self._tempo
        size = len(self._mix_ids) * 4 * self._mix_spec.channels
        while tempo.ready < wanted and tempo.limit is None:
            frames = min(tempo.block, self._size//size)
            if frames < tempo.block and not self.end_of_stream:
                break
            if frames:
                payload = self._take(frames*size)
                tempo.push(_mix_lanes(self, payload, _first_frame(self, payload)))
            else:
                tempo.finish()

    def _deliverable(self) -> int:
        """Bytes for the sink that a read gets for certain, none of them in the hope of a later decoder block."""
        tempo = self._tempo
        if tempo is None:
            return round(self._size/self._raw_ratio)
        frames = self._size // (len(self._mix_ids) * 4 * self._mix_spec.channels)
        if not self.end_of_stream:
            frames -= frames % tempo.block
        return tempo.sure(frames, ends=self.end_of_stream) * self._mix_spec.bytes_per_frame

    def writeData(self, _data: bytes) -> int:
        return -1

    def isSequential(self) -> bool:
        return True

    def buffered_bytes(self) -> int:
        """PCM waiting in the ring, also while the native sink may not have it."""
        with self._condition:
            return self._deliverable()

    def bytesAvailable(self) -> int:
        # Qt 6.9 sizes its write from this number and ignores a shorter read:
        # the rest of the native ring then plays what it still holds, the last
        # 80 ms once more. What readData refuses must not be announced.
        with self._condition:
            if not self.publish_enabled:
                return 0
            frame = self._mix_spec.bytes_per_frame if self._mix_spec else 1
            return self._deliverable()//frame*frame + super().bytesAvailable()


def _mix_identity(layers):
    return tuple((item.get("track_id"), item.get("audio_track_id"), _decoder_owner(item), item.get("source_path"),
                  item.get("playback_rate", 1.0), item.get("source_out_ms"), repr(item.get("audio_envelopes",())))
                 for item in layers)


class _AudioEngineWorker(QObject):
    telemetry = Signal(object)
    meter = Signal(object)
    synchronize_complete = Signal()
    shutdown_complete = Signal()
    continuation_ready = Signal(object)

    def __init__(self, ffmpeg_path: Path) -> None:
        super().__init__()
        self.ffmpeg_path = Path(ffmpeg_path)
        self.device: _PcmRingDevice | None = None
        self.sink: QAudioSink | None = None
        self.process: subprocess.Popen[bytes] | None = None
        self._feeder: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._source_path = ""
        self._source_start_ms = 0
        self._av_sync_map = None
        self._decoder_command_start_ms = 0
        self._startup_requested_source_ms = 0
        self._requested_source_ms = 0
        self._effective_rate = 1.0
        self._paused = True
        self._active = False
        self._sink_started = False
        self._output_resident = False
        self._processed_origin_us = 0
        self._retire_until_us = 0
        self._flush_deadline = 0.0
        self._flush_poll_pending = False
        self._requested_volume = 1.0
        self._decode_started_at = 0.0
        self._first_pcm_at = 0.0
        self._underruns = 0
        self._drift_ms = 0.0
        self._previous_drift_ms: float | None = None
        self._output_spec: AudioOutputSpec | None = None
        self._output_device = ""
        self._output_device_id = b''
        self._endpoint_generation = 0
        self._last_device_check = 0.
        self._decode_recoveries = deque(maxlen=3)
        self._audio_streams = {}
        self._requested_audio_path = ""
        self._mix_anchor_rate = None
        self._no_audio_stream = False
        self._rejected_seek_copies: set[str] = set()
        self._clock_sequence = 0
        self._source_generation = 0
        self._ring_generation = 0
        self._session_generation = 0
        self._transport_generation = None
        self._last_state = "IDLE"
        self._output_setup_failure = ''
        self._decoder_command: list[str] = []
        self._decoder_read_count = 0
        self._decoder_first_read_at = 0.0
        self._decoder_first_read_bytes = 0
        self._decoder_trim_attempts = 0
        self._decoder_trimmed_bytes = 0
        self._decoder_last_trim_bytes = 0
        self._decoder_startup_pending = False
        self._decoder_eof = False
        self._decoder_error = ""
        self._decoder_returncode: int | None = None
        self._audio_wakeup_count = 0
        self._audio_gate_trace_count = 0
        self._mix_layers = ()
        self._mix_identity = ()
        self._transport_rate = 1.0
        self._gain_db = 0.
        self._source_out_ms = None
        self._track_id = ''
        self._drain_timer = None
        # 2026-12-06 root cause D: resident in-process (PyAV) decoding. Opened
        # containers live in this LRU, so a same-file seek starts no process.
        self._av_cache = None
        self._av_rejected: set[str] = set()
        self._decoder_backend = ''
        # An edited plan on its way into the running stream (continuous_pcm).
        self._continuation = None
        self._content = None
        self._timeline_epoch = None
        self._timeline_start_ms = None
        self._ring_start_ms = None              # project time the ring was decoded from
        self._behind_ring = False               # the transport's speed is made by the ring's own filter
        self._timeline_origin_ms = None         # project time of the stream's first frame, moved with every edit so far
        self._timeline_applied_ms = 0           # those edits, in ms
        self._timeline_asked_ms = 0             # and what the newest request says of them
        self.continuation_ready.connect(self._continuation_ready, Qt.ConnectionType.QueuedConnection)
        if os.environ.get('TWOBYTEASR_AUDIO_PYAV') != '0':
            # Pay the one-time ``import av`` before the first play, off-thread.
            from .av_audio_decoder import pyav_available
            threading.Thread(target=pyav_available, name='studio-audio-av-import', daemon=True).start()

    def _ensure_sink(self) -> bool:
        if self.sink is not None and self.device is not None:
            return True
        if self._output_setup_failure:
            self._emit(self._output_setup_failure)
            return False
        output = QMediaDevices.defaultAudioOutput()
        if output.isNull():
            self._output_setup_failure = 'NO_OUTPUT_DEVICE'
            self._emit("NO_OUTPUT_DEVICE")
            return False
        audio_format = QAudioFormat()
        audio_format.setSampleRate(SAMPLE_RATE)
        audio_format.setChannelCount(CHANNELS)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not output.isFormatSupported(audio_format):
            audio_format = output.preferredFormat()
        spec = _audio_output_spec(audio_format)
        if spec is None:
            self._output_setup_failure = 'UNSUPPORTED_OUTPUT_FORMAT'
            self._emit("UNSUPPORTED_OUTPUT_FORMAT")
            return False
        self._output_spec = spec
        self._output_device = str(output.description() or "default")
        self._output_device_id = bytes(output.id())
        self._endpoint_generation += 1
        self.device = _PcmRingDevice(
            self,
            sample_format=spec.sample_format,
            capacity_bytes=spec.bytes_per_second,
        )
        # This is the queue -> native sink handoff. Without the connection the
        # decoder and ring are healthy but QAudioSink.start(device) is never
        # called, producing the former logical-PASS / physically-silent state.
        self.device.data_available.connect(
            self._audio_data_available,
            Qt.ConnectionType.QueuedConnection,
        )
        self.device.meter_callback = self._publish_meter
        self.sink = QAudioSink(output, audio_format, self)
        # The endpoint now has its own process/GIL; it does not need to queue
        # hundreds of milliseconds to survive GUI paints or accessibility.
        self.sink.setBufferSize(round(spec.bytes_per_second * SINK_BUFFER_SECONDS))
        # PySide 6.9 on Windows cannot marshal QAudio::State through its Python
        # meta-call layer reliably. Playback does not depend on this advisory
        # signal; queue depth/processed bytes provide the underrun evidence.
        return True

    def _publish_meter(self, record) -> None:
        """Forward a <=20 Hz meter record; runs on the sink callback thread."""
        record['session_generation'] = self._session_generation
        self.meter.emit(record)

    def _quiesce_output(self) -> None:
        if self.device is None or self.sink is None or not self._output_resident:
            return
        submitted = self.device.quiesce_output()
        if self._sink_started:
            self.sink.setVolume(0.0)
            # Rounded down like processedUSecs() itself: a target one microsecond
            # too high is never reached and costs a wait and a new native stream.
            self._retire_until_us = self._processed_origin_us + (
                submitted * 1_000_000 // self._output_spec.bytes_per_second)
            self._flush_deadline = time.monotonic() + 0.16
            self.sink.resume()
        self._sink_started = False

    def _retry_hot_flush(self) -> None:
        self._flush_poll_pending = False
        self._audio_data_available()

    def _publish_stream(self) -> bool:
        if self._output_resident and self.sink.processedUSecs() < self._retire_until_us:
            if time.monotonic() < self._flush_deadline:
                if not self._flush_poll_pending:
                    self._flush_poll_pending = True
                    QTimer.singleShot(4, self, self._retry_hot_flush)
                return False
            self.sink.reset()
            self._output_resident = False
        self._retire_until_us = 0
        self._processed_origin_us = self.sink.processedUSecs() if self._output_resident else 0
        self._start_at_the_picture()
        self.sink.setVolume(self._requested_volume)
        self.device.publish_enabled = True
        if self._output_resident:
            self.device.readyRead.emit()
            self.sink.resume()
        else:
            self.sink.start(self.device)
            self._output_resident = True
        self._sink_started = True
        return True

    def _landing_frames(self) -> int:
        """A jump lands on a picture up to a frame after its target; the last request names that place.

        Sound that still began at the target stayed behind by that much until the next jump.
        """
        start_ms, wanted_ms = self._ring_start_ms, self._timeline_start_ms
        if start_ms is None or wanted_ms is None or not 1. <= wanted_ms-start_ms <= LANDING_MS:
            return 0
        return round((wanted_ms-start_ms) / max(.125, self._transport_rate) * self.device.speed * self._output_spec.sample_rate / 1000)

    def _start_at_the_picture(self) -> None:
        frames = self._landing_frames()
        if not frames:
            return
        start_ms, wanted_ms = self._ring_start_ms, self._timeline_start_ms
        source_ms = frames * 1000 / self._output_spec.sample_rate * self._effective_rate / self.device.speed
        if self.device.skip(frames, source_ms):
            self._source_start_ms = round(self._source_start_ms + source_ms)
            self._ring_start_ms = wanted_ms
            if self._timeline_origin_ms is not None:
                self._timeline_origin_ms += wanted_ms-start_ms

    def _retired_at(self) -> float:
        """When the native buffer has played out what it had before the last fence (monotonic; 0: nobody waits for it)."""
        if self.sink is None or self._sink_started or not self._output_resident or not self._paused:
            return 0.
        left = (self._retire_until_us - self.sink.processedUSecs()) / 1_000_000
        return min(time.monotonic() + left, self._flush_deadline) if left > 0. else 0.

    def _generation_processed_us(self) -> int:
        if self.sink is None or not self._sink_started:
            return 0
        return max(0, self.sink.processedUSecs() - self._processed_origin_us)

    @Slot()
    def _audio_data_available(self) -> None:
        device = self.device
        self._audio_wakeup_count += 1
        if device is not None:
            with device._wake_lock:
                device._wake_pending = False
        ring_generation, source_start_ms = (
            device.source_start_snapshot() if device is not None else (None, None)
        )
        has_pcm = bool(
            device is not None
            and ring_generation == self._ring_generation
            and device.has_produced_pcm()
        )
        wakeup_fields = {
            "wakeup_count": self._audio_wakeup_count,
            "has_pcm": has_pcm,
            "paused": self._paused,
            "active": self._active,
            "sink_started": self._sink_started,
            "ring_available": int(device.buffered_bytes()) if device is not None else 0,
            "ring_produced": int(device.produced_bytes) if device is not None else 0,
            "ring_consumed": int(device.consumed_bytes) if device is not None else 0,
            "ring_size": int(device._size) if device is not None else 0,
            "ring_wake_pending": bool(device._wake_pending) if device is not None else False,
            "ring_append_count": int(device.append_count) if device is not None else 0,
            "ring_wake_emit_count": int(device.wake_emit_count) if device is not None else 0,
            "ring_wake_suppressed_count": int(device.wake_suppressed_count) if device is not None else 0,
            "ring_read_calls": int(device.read_calls) if device is not None else 0,
            "ring_read_nonempty_calls": int(device.read_nonempty_calls) if device is not None else 0,
            "ring_last_read_bytes": int(device.last_read_bytes) if device is not None else 0,
            "ring_generation": ring_generation,
            "source_start_metadata_ms": source_start_ms,
        }
        if self._audio_wakeup_count <= 16:
            self._trace_decoder("AUDIO_SINK_WAKE", **wakeup_fields)
        if has_pcm and not self._first_pcm_at and source_start_ms is not None:
            self._source_start_ms = round(source_start_ms)
        # A queued wakeup from the previous decoder may arrive after the ring
        # has been reset. It must not start the sink or mark this generation
        # ready before its own feeder has produced PCM.
        if has_pcm and self._paused:
            self._emit("BUFFERED")
        if self.sink is None or device is None or not has_pcm or self._paused or not self._active:
            return
        if not self._sink_started:
            spec = self._output_spec
            prebuffer_bytes = round(
                (spec.bytes_per_second if spec is not None else BYTES_PER_SECOND) * PREBUFFER_SECONDS
            )
            if spec is not None:
                prebuffer_bytes += math.ceil(self._landing_frames() / device.speed) * spec.bytes_per_frame
            available = int(device.buffered_bytes())
            if available < prebuffer_bytes and not self._decoder_eof:
                self._audio_gate_trace_count += 1
                if self._audio_gate_trace_count <= 8:
                    self._trace_decoder(
                        "AUDIO_SINK_PREBUFFER_WAIT",
                        available=available,
                        required=prebuffer_bytes,
                        **wakeup_fields,
                    )
                return
            if not self._publish_stream():
                return
            # Drift samples collected while the decoder was waiting for its
            # first PCM/prebuffer belong to startup, not steady state.
            self._previous_drift_ms = None
            self._trace_decoder(
                "AUDIO_SINK_START",
                prebuffer_bytes=prebuffer_bytes,
                ring_available=int(device.buffered_bytes()),
            )
        else:
            device.publish_enabled = True
            self.sink.resume()
            device.readyRead.emit()
            if self._audio_wakeup_count <= 16:
                self._trace_decoder("AUDIO_SINK_RESUME", **wakeup_fields)
        if not self._first_pcm_at:
            self._first_pcm_at = time.perf_counter()
        self._emit("PLAYING")

    def _sink_state_changed(self, state) -> None:
        name = getattr(state, "name", str(state))
        if name == "IdleState" and self._active and not self._paused:
            self._underruns += 1
        self._emit(name)

    def _estimated_source_ms(self) -> float:
        processed = self._generation_processed_us() / 1000.0
        # WASAPI processedUSecs already excludes queued native PCM. In the
        # 320 ms headed probe: 2.414 s submitted, 2.094 s processed, 0.320 s
        # queued. Subtracting the queue again manufactured a rate-scaled lag.
        return float(self._source_start_ms) + max(0.0, processed) * self._effective_rate

    def _adopt_source_start_metadata(self) -> float | None:
        """Publish first-PCM timing before evaluating a sync request.

        The feeder thread writes this snapshot under the ring condition while
        the queued wakeup is delivered later.  Synchronize can therefore run
        first; reading the generation-scoped snapshot closes that ordering
        gap without making the worker wait or polling the queue.
        """
        device = self.device
        if device is None:
            return None
        generation, source_start_ms = device.source_start_snapshot()
        if generation != self._ring_generation or source_start_ms is None:
            return None
        if not self._first_pcm_at:
            self._source_start_ms = round(source_start_ms)
        return source_start_ms

    def _trace_decoder(self, event: str, **fields: object) -> None:
        """Emit bounded decoder evidence only for an explicit audit run."""
        if os.environ.get("TWOBYTEASR_AUDIO_TRACE") != "1":
            return
        GLOBAL_STUDIO_TRACE.emit(
            event,
            {
                "source_generation": self._source_generation,
                "session_generation": self._session_generation,
                "pid": getattr(self.process, 'pid', None),
                "decoder_backend": self._decoder_backend,
                "source_path": self._source_path,
                "decoder_command_start_ms": self._decoder_command_start_ms,
                "startup_requested_source_ms": self._startup_requested_source_ms,
                "requested_source_ms": self._requested_source_ms,
                "read_count": self._decoder_read_count,
                "trim_attempts": self._decoder_trim_attempts,
                "trimmed_bytes": self._decoder_trimmed_bytes,
                "startup_pending": self._decoder_startup_pending,
                "elapsed_ms": round(
                    (time.perf_counter() - self._decode_started_at) * 1000.0,
                    3,
                ) if self._decode_started_at else None,
                **fields,
            },
        )

    def _emit(self, state: str) -> None:
        self._last_state = str(state)
        self._clock_sequence += 1
        process = self.process
        process_returncode = process.poll() if process is not None else None
        device = self.device
        spec = self._output_spec
        sampled_from=time.perf_counter()
        estimated_source_ms=self._estimated_source_ms()
        clock_monotonic_ts=time.monotonic()
        sampled_until=time.perf_counter()
        key = (self._session_generation, self._source_generation, repr(self._transport_generation),
               self._endpoint_generation, self._decoder_eof, self._decoder_returncode)
        if key != getattr(self, '_emit_key', None):
            self._emit_key = key
            self._emit_states = set()
        origin_ms = self._timeline_origin_ms if self._sink_started and not self._paused else None
        speed = device.speed if device is not None else 1.
        payload = {
            "state": str(state),
            "transport_generation": self._transport_generation,
            "timeline": None if origin_ms is None else (
                self._timeline_epoch, round(origin_ms + self._generation_processed_us()/1000.*speed, 3), self._timeline_applied_ms,
                *(() if speed == 1. else (speed,))),
            "source_path": self._source_path,
            "source_start_ms": self._source_start_ms,
            "requested_source_ms": self._requested_source_ms,
            "requested_audio_path": self._requested_audio_path,
            "mix_anchor_rate": self._mix_anchor_rate,
            "no_audio_stream": self._no_audio_stream,
            "source_generation": self._source_generation,
            "ring_generation": self._ring_generation,
            "session_generation": self._session_generation,
            "estimated_source_ms": round(estimated_source_ms, 3),
            "clock_perf_counter_ts": (sampled_from+sampled_until)/2,
            "clock_sample_uncertainty_ms": (sampled_until-sampled_from)*500,
            "effective_rate": round(self._effective_rate, 4),
            "drift_ms": round(self._drift_ms, 3),
            "buffer_bytes": int(device.buffered_bytes()) if device is not None else 0,
            "decoded_bytes": int(device.produced_bytes) if device is not None else 0,
            "sink_consumed_bytes": int(device.consumed_bytes) if device is not None else 0,
            "processed_us": self._generation_processed_us(),
            "device_endpoint_generation": self._endpoint_generation,
            "last_pcm_write_monotonic": device.last_pcm_write_at if device is not None else 0.,
            "sink_error": self.sink.error().name if self.sink is not None else None,
            "underruns": device.starvation_episodes if device is not None else 0,
            "decoder_backend": self._decoder_backend,
            "decoder_pid": process.pid if process is not None else None,
            "decoder_eof": self._decoder_eof,
            "decoder_error": self._decoder_error,
            "decoder_returncode": self._decoder_returncode,
            "paused": self._paused,
            "clock_sequence": self._clock_sequence,
            "clock_monotonic_ts": clock_monotonic_ts,
        }
        retired_at = self._retired_at()
        if retired_at:
            payload["retired_at"] = retired_at      # a time, so that a merged old record cannot hold anything up
        if (state in _HOT_TELEMETRY_STATES and state in self._emit_states
                and clock_monotonic_ts - getattr(self, '_emit_full_at', 0.) < FULL_TELEMETRY_INTERVAL_S):
            payload["telemetry_partial"] = True
            self.telemetry.emit(payload)
            return
        self._emit_states.add(state)
        self._emit_full_at = clock_monotonic_ts
        payload.update({
            "decode_input": "audio_seek_copy" if getattr(self, "_decode_input_path", self._source_path) != self._source_path else "source",
            "decoder_command_start_ms": self._decoder_command_start_ms,
            "startup_requested_source_ms": self._startup_requested_source_ms,
            "startup_trim_ms": max(0, self._source_start_ms - self._decoder_command_start_ms),
            "source_start_metadata_ms": (
                self.device.source_start_snapshot()[1]
                if self.device is not None else None
            ),
            "decoded_rms": round(float(device.producer_rms), 6) if device is not None else 0.0,
            "pre_sink_rms": round(float(device.producer_rms), 6) if device is not None else 0.0,
            "sink_consumed_rms": round(float(device.consumed_rms), 6) if device is not None else 0.0,
            "decoder_inputs": list(device.input_metrics) if device is not None else [],
            "pcm_transport": "decoder stdout -> process-local ring -> QAudioSink callback; IPC carries control and telemetry only",
            "elapsed_us": int(self.sink.elapsedUSecs()) if self.sink is not None and self._sink_started else 0,
            "sink_bytes_free": int(self.sink.bytesFree()) if self.sink is not None else 0,
            "sink_buffer_bytes": int(self.sink.bufferSize()) if self.sink is not None else 0,
            "output_device": self._output_device,
            "output_device_id": self._output_device_id.decode('utf8', errors='replace'),
            "sink_volume": self.sink.volume() if self.sink is not None else None,
            "active_sources": [dict(x) for x in self._mix_layers] or ([dict(getattr(self,'_active_input',{}),source_path=self._source_path,gain_db=self._gain_db)] if self._source_path else []),
            "sink_state": self.sink.state().name if self.sink is not None else None,
            "output_format": {
                "sample_rate": spec.sample_rate,
                "channels": spec.channels,
                "sample_format": getattr(spec.sample_format, "name", str(spec.sample_format)),
                "bytes_per_sample": spec.bytes_per_sample,
                "bytes_per_frame": spec.bytes_per_frame,
                "bytes_per_second": spec.bytes_per_second,
                "ffmpeg_format": spec.ffmpeg_format,
            } if spec is not None else {},
            "underrun_measurement": "non-EOF empty device callback episodes",
            "device_empty_reads": device.empty_reads if device is not None else 0,
            "callback_gaps_ms": list(device.callback_gaps_ms)[-16:] if device is not None else [],
            "callback_max_ms": max(device.callback_gaps_ms, default=0.) if device is not None else 0.,
            "mix_cost_ms": list(device.mix_cost_ms)[-16:] if device is not None else [],
            "decode_lateness_ms": round((self._first_pcm_at - self._decode_started_at) * 1000.0, 3) if self._first_pcm_at else None,
            "ffmpeg_pid": process.pid if process is not None and process_returncode is None else None,
            "ffmpeg_process_alive": bool(process is not None and process_returncode is None),
            "ffmpeg_returncode": process_returncode,
            "decoder_command": list(self._decoder_command),
            "decoder_read_count": self._decoder_read_count,
            "decoder_first_read_ms": round(
                (self._decoder_first_read_at - self._decode_started_at) * 1000.0, 3
            ) if self._decoder_first_read_at and self._decode_started_at else None,
            "decoder_first_read_bytes": self._decoder_first_read_bytes,
            "decoder_trim_attempts": self._decoder_trim_attempts,
            "decoder_trimmed_bytes": self._decoder_trimmed_bytes,
            "decoder_last_trim_bytes": self._decoder_last_trim_bytes,
            "decoder_startup_pending": self._decoder_startup_pending,
            "audio_wakeup_count": self._audio_wakeup_count,
            "audio_gate_trace_count": self._audio_gate_trace_count,
            "ring_size": int(device._size) if device is not None else 0,
            "ring_append_count": int(device.append_count) if device is not None else 0,
            "ring_wake_emit_count": int(device.wake_emit_count) if device is not None else 0,
            "ring_wake_suppressed_count": int(device.wake_suppressed_count) if device is not None else 0,
            "ring_read_calls": int(device.read_calls) if device is not None else 0,
            "ring_read_nonempty_calls": int(device.read_nonempty_calls) if device is not None else 0,
            "ring_last_read_bytes": int(device.last_read_bytes) if device is not None else 0,
            "windows_sink_count": 1 if self.sink is not None else 0,
            # AudioEngine is an external/secondary sink only.  It never owns
            # the Studio presentation clock, so there is deliberately no
            # timer-based clock sampler here.
            "clock_timer_alive": False,
        })
        self.telemetry.emit(payload)

    def _stop_decoder(self) -> None:
        self._stop_event.set()
        if self.device is not None:
            self.device.reset_stream()
        process = self.process
        self.process = None
        if process is not None and process.poll() is None:
            try:
                # What it still has is thrown away. Asked to end (SIGTERM), an FFmpeg that waits at the
                # full pipe took no notice for the whole 350 ms, and the new sound waited with it.
                process.kill()
                process.wait(timeout=0.35)
            except (OSError, subprocess.TimeoutExpired):
                pass
        feeder = self._feeder
        self._feeder = None
        if feeder is not None and feeder is not threading.current_thread():
            feeder.join(timeout=0.4)
        for stream in (
            getattr(process, "stdout", None),
            getattr(process, "stderr", None),
        ) if process is not None else ():
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def _av_lane_specs(self):
        """Lanes for the in-process decoder, or None when FFmpeg must decode.

        Only the plain case qualifies: rate 1.0, no volume automation, no
        late-stream lead, identity AV sync map and an output channel count
        with an unambiguous layout. Speed changes, envelopes, gappy
        recordings and files PyAV already failed on keep the FFmpeg command.
        (A speed that is made behind the ring is none for the decoder.)
        """
        spec = self._output_spec
        if spec is None or os.environ.get('TWOBYTEASR_AUDIO_PYAV') == '0':
            return None
        from .av_audio_decoder import output_layout, pyav_available
        if output_layout(spec.channels) is None or not pyav_available():
            return None
        if self._av_sync_map is not None and not self._av_sync_map.is_identity:
            return None
        from .audio_envelope import envelope_filter
        transport_rate = 1. if self._behind_ring else self._transport_rate
        if len(self._mix_layers) > 1:
            layers = []
            for item in self._mix_layers:
                clip_rate = max(.01, float(item.get('playback_rate') or 1.))
                rate = decoder_speed(clip_rate * transport_rate)
                layers.append((item.get('source_path'), item.get('source_ms', 0), rate, item.get('source_out_ms'),
                               item.get('stream_index', 0), item.get('decode_source'), item.get('stream_start_ms', 0.),
                               envelope_filter(item.get('audio_envelopes', ()), origin_ms=item.get('project_ms', 0),
                                               clock_rate=rate / clip_rate, channels=spec.channels)))
        else:
            layers = [(self._source_path, self._source_start_ms, 1. if self._behind_ring else self._effective_rate, self._source_out_ms,
                       getattr(self, '_stream_index', 0), getattr(self, '_decode_source', None),
                       getattr(self, '_stream_start_ms', 0.),
                       envelope_filter(getattr(self, '_audio_envelopes', ()), origin_ms=getattr(self, '_project_start_ms', 0),
                                       clock_rate=transport_rate, channels=spec.channels))]
        lanes = []
        for source, source_ms, rate, source_out_ms, stream_index, decode_source, stream_start_ms, envelope in layers:
            source_ms = max(0, int(source_ms or 0))
            if (not source or envelope or stream_lead_filter(stream_start_ms, source_ms)
                    or (abs(float(rate)-1.) > .000001 and not getattr(self, '_project_pcm', False))):
                return None
            path, seek_ms, stream_index = _decode_input(source, source_ms, int(stream_index or 0), decode_source)
            if str(path) in self._av_rejected:
                return None
            lanes.append(dict(
                path=str(path), stream_index=int(stream_index), source_ms=source_ms,
                seek_ms=int(seek_ms) if source_ms >= 250 else None,
                duration_ms=None if source_out_ms is None else max(0, int(source_out_ms) - source_ms),
                **({'stream_start_ms': float(stream_start_ms)} if stream_start_ms else {})))
        return lanes

    def _start_av_decoder(self, generation: int, specs) -> bool:
        """Decode ``specs`` in this process; False hands the start to FFmpeg.

        Open, seek and the first block run here so every refusal (unsupported
        container, failed seek, damaged head) is known before a feeder exists
        and the same call can fall back without the caller noticing.
        """
        from .av_audio_decoder import AvDecodeHandle, AvLane, AvSourceCache, FIRST_BLOCK_FRAMES, BLOCK_FRAMES
        if self._av_cache is None:
            self._av_cache = AvSourceCache()
        cache = self._av_cache
        device = self.device
        spec = self._output_spec
        sources, lanes = [], []
        project_pcm = None
        try:
            for item in specs:
                if getattr(self, '_project_pcm', False):
                    from .project_pcm import ProjectPcm, TempoPcm
                    plain = self._behind_ring or abs(self._effective_rate-1.) < 1e-6
                    project_pcm = ProjectPcm(item['path'], cache, spec, item['source_ms'], self._source_out_ms, by_track=plain)
                    lanes.append(project_pcm if plain else TempoPcm(project_pcm, self._effective_rate))
                    if len(project_pcm.tracks) > 1:
                        # An edit can silence the lane it changes, never the independent ones.
                        device.configure_mix(project_pcm.tracks, spec, [1.]*len(project_pcm.tracks), device.speed)
                    continue
                source = cache.acquire(item['path'], item['stream_index'])
                sources.append(source)
                lanes.append(AvLane(source, source_ms=item['source_ms'], seek_ms=item['seek_ms'],
                                    duration_ms=item['duration_ms'], sample_rate=spec.sample_rate, channels=spec.channels,
                                    stream_start_ms=item.get('stream_start_ms', 0.)))
            blocks = [lane.read(FIRST_BLOCK_FRAMES) for lane in lanes]
        except Exception as error:  # av.error.*, OSError, ValueError: this file stays on FFmpeg
            if project_pcm is not None:
                project_pcm.close(broken=True)
            for source in sources:
                cache.release(source, broken=True)
            self._av_rejected.update(item['path'] for item in specs)
            self._trace_decoder('AUDIO_AV_DECODER_REFUSED', error=f'{type(error).__name__}: {error}'[:300])
            return False
        if not any(len(block) for block in blocks) and any(item['duration_ms'] != 0 for item in specs):
            # No sample where some were expected (seek past the end, odd
            # index): let FFmpeg give the authoritative answer for this start.
            for source in sources:
                cache.release(source)
            self._trace_decoder('AUDIO_AV_DECODER_EMPTY')
            return False
        handle = AvDecodeHandle()
        self.process = handle
        self._decoder_backend = 'pyav'
        self._decoder_command = ['pyav', *(item['path'] for item in specs)]
        self._decode_input_path = specs[0]['path'] if len(specs) == 1 else self._source_path
        self._decoder_first_read_at = time.perf_counter()
        self._decoder_first_read_bytes = sum(block.nbytes for block in blocks)
        self._decoder_startup_pending = False
        self._trace_decoder('AUDIO_DECODER_START', command=list(self._decoder_command))
        stop_event = self._stop_event
        start_ms = float(self._source_start_ms)
        channels = spec.channels

        def feed(blocks=blocks) -> None:
            failed = False
            finished = False
            first = True
            try:
                while not stop_event.is_set():
                    frames = max(len(block) for block in blocks)
                    if not frames:
                        finished = True
                        break
                    if len(blocks) == 1:
                        payload = blocks[0].tobytes()
                    else:
                        # (frames, lanes, channels); a lane that ended is silent.
                        stacked = np.zeros((frames, len(blocks), channels), dtype='<f4')
                        for index, block in enumerate(blocks):
                            stacked[:len(block), index] = block
                        payload = stacked.tobytes()
                    self._decoder_read_count += 1
                    appended = device.append(payload, generation, stop_event,
                                             source_start_ms=start_ms if first else None)
                    first = False
                    if not appended:
                        break
                    device.last_pcm_write_at = time.monotonic()
                    blocks = [lane.read(BLOCK_FRAMES) for lane in lanes]
            except Exception as error:  # damaged stream mid-play: FFmpeg takes the next start
                failed = True
                if self.process is handle:
                    self._decoder_error = f'pyav {type(error).__name__}: {error}'[:400]
                self._av_rejected.update(item['path'] for item in specs)
            finally:
                if project_pcm is not None:
                    project_pcm.close(broken=failed)
                for source in sources:
                    cache.release(source, broken=failed)
                handle.returncode = 1 if failed else 0
                with device._condition:
                    if generation == device._generation:
                        device.end_of_stream = True
                if self.process is handle and generation == device._generation and (finished or failed):
                    self._decoder_eof = True
                    self._decoder_returncode = handle.returncode
                    self._trace_decoder('AUDIO_DECODER_EOF' if finished else 'AUDIO_DECODER_ERROR',
                                        error=self._decoder_error)
                    # Short tails can be smaller than the startup buffer.
                    device.data_available.emit()

        self._feeder = threading.Thread(target=feed, name='studio-audio-av-decoder', daemon=True)
        self._feeder.start()
        self._emit('DECODING')
        return True

    def prepare_shutdown(self) -> None:
        """Stop producer-side work before the queued Qt teardown slot runs.

        This method intentionally touches only the thread-safe ring/process
        control plane. Native Qt multimedia objects remain owned and stopped
        by ``shutdown`` on the audio worker thread.
        """
        self._active = False
        self._paused = True
        self._stop_event.set()
        process = self.process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def _speed_behind_ring(self, effective_rate) -> bool:
        """Can this stream keep the film's own rate in the ring and be heard at the transport's speed?

        Then an edit joins it as at 1x. Only for a stream that an edit may continue at all
        (it has a place on the timeline); clips with a speed of their own keep the old way.
        """
        from .av_audio_decoder import output_layout, pyav_available
        clips = self._mix_layers or ({'playback_rate': float(effective_rate) / max(.01, self._transport_rate)},)
        return bool(abs(self._transport_rate-1.) > 1e-6 and .125 <= self._transport_rate <= 8.
                    and self._timeline_epoch is not None and self._timeline_start_ms is not None
                    and all(abs(float(x.get('playback_rate') or 1.)-1.) < 1e-6 for x in clips)
                    and self._av_sync_map is None and os.environ.get('TWOBYTEASR_AUDIO_PYAV') != '0'
                    and output_layout(self._output_spec.channels) is not None and pyav_available())

    def _start_decoder(self, source_path: str, source_ms: int, effective_rate: float) -> None:
        if self._drain_timer is not None:
            self._drain_timer.stop()
        if not self._ensure_sink() or self.device is None:
            return
        self._quiesce_output()
        self._stop_decoder()
        self._stop_event = threading.Event()
        generation = self.device.reset_stream()
        from ..timeline.studio_track_gain import gain_amplitude
        inputs = self._mix_layers or ({'track_id': self._track_id, 'gain_db': self._gain_db},)
        self._behind_ring = self._speed_behind_ring(effective_rate)
        self.device.configure_mix([x.get('audio_track_id') or x.get('track_id','') for x in inputs],
            self._output_spec, [gain_amplitude(x.get('gain_db',0.)) for x in inputs],
            self._transport_rate if self._behind_ring else 1.)
        start_ms = self._timeline_start_ms if self._behind_ring or abs(float(effective_rate)-1.) < 1e-6 else None
        # The start is a place in the project as it is now: the edits of this epoch are in it.
        self._timeline_origin_ms, self._timeline_applied_ms = start_ms, self._timeline_asked_ms
        self._ring_start_ms = self._timeline_start_ms
        if start_ms is not None:
            self.device.timeline_frame = round(float(start_ms)*self._output_spec.sample_rate/1000)
        self._ring_generation = generation
        self._source_path = str(source_path)
        self._source_generation += 1
        self._source_start_ms = max(0, int(source_ms))
        self._decoder_command_start_ms = self._source_start_ms
        self._startup_requested_source_ms = self._source_start_ms
        self._requested_source_ms = self._source_start_ms
        self._effective_rate = decoder_speed(effective_rate)
        self._decode_started_at = time.perf_counter()
        self._first_pcm_at = 0.0
        self._sink_started = False
        self._decoder_command = []
        self._decoder_read_count = 0
        self._decoder_first_read_at = 0.0
        self._decoder_first_read_bytes = 0
        self._decoder_trim_attempts = 0
        self._decoder_trimmed_bytes = 0
        self._decoder_last_trim_bytes = 0
        self._decoder_startup_pending = True
        self._decoder_eof = False
        self._decoder_error = ""
        self._decoder_returncode = None
        self._audio_wakeup_count = 0
        self._audio_gate_trace_count = 0
        self._decoder_backend = 'ffmpeg'
        specs = self._av_lane_specs()
        if specs and self._start_av_decoder(generation, specs):
            return
        if getattr(self, '_project_pcm', False):
            # An EDL is a video demux description, never an FFmpeg input.
            # Have the page resubmit its regular, current audio graph.
            self._emit('PROJECT_PCM_REFUSED')
            return
        self._decoder_backend = 'ffmpeg'
        self._decoder_first_read_at = 0.0
        self._decoder_first_read_bytes = 0
        self._decoder_startup_pending = True
        decode_rate, transport_rate = (1., 1.) if self._behind_ring else (self._effective_rate, self._transport_rate)
        command = build_audio_decode_command(
            self.ffmpeg_path,
            self._source_path,
            source_ms=self._source_start_ms,
            rate=decode_rate,
            sample_rate=self._output_spec.sample_rate if self._output_spec is not None else SAMPLE_RATE,
            channels=self._output_spec.channels if self._output_spec is not None else CHANNELS,
            pcm_format="f32le",
            gain_db=0., source_out_ms=self._source_out_ms,
            av_sync_map=self._av_sync_map,
            audio_envelopes=getattr(self,'_audio_envelopes',()), project_ms=getattr(self,'_project_start_ms',0),
            transport_rate=transport_rate, stream_index=getattr(self,'_stream_index',0),
            stream_start_ms=getattr(self, '_stream_start_ms', 0.),
            decode_source=getattr(self, '_decode_source', None),
        )
        self._decode_input_path = command[command.index('-i') + 1] if '-i' in command else self._source_path
        if len(self._mix_layers) > 1:
            command = build_audio_mix_command(
                self.ffmpeg_path, self._mix_layers, transport_rate=transport_rate,
                sample_rate=self._output_spec.sample_rate, channels=self._output_spec.channels,
                pcm_format="f32le", separate=True,
                av_sync_map=self._av_sync_map,
            )
        self._decoder_command = list(command)
        from ..system.processes import popen_hidden_subprocess
        try:
            self.process = popen_hidden_subprocess(
                command, purpose='Studio audio PCM decoder', stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as error:
            self._decoder_error = str(error)
            self._decoder_eof = True
            self._decoder_returncode = -1
            self._output_setup_failure = 'DECODER_FAILED'
            self._emit(self._output_setup_failure)
            return
        process = self.process
        self._trace_decoder("AUDIO_DECODER_START", command=list(command))
        stop_event = self._stop_event
        device = self.device
        spec = self._output_spec
        raw_ratio = device._raw_ratio
        def errors():
            from .audio_diagnostics import AudioStderr
            collector = AudioStderr()
            collector.drain(process.stderr)
            if self.process is process and not stop_event.is_set():
                self._decoder_error = collector.text()
        stderr_reader = threading.Thread(target=errors, name='studio-audio-errors', daemon=True)
        stderr_reader.start()

        def feed() -> None:
            stream = process.stdout
            if stream is None:
                return
            decoded_source_ms = float(self._decoder_command_start_ms)
            startup_requested_source_ms = float(self._startup_requested_source_ms)
            startup_pending = True
            startup_target_captured = False
            # QAudioFormat may negotiate 6 channels. Decoder input must stay
            # on complete interleaved frames, including short pipe reads.
            raw_frame_bytes = round(spec.bytes_per_frame * raw_ratio)
            read_bytes = max(raw_frame_bytes, (int(4096*raw_ratio)//raw_frame_bytes)*raw_frame_bytes)
            remainder = b''
            try:
                while not stop_event.is_set():
                    read_started = time.perf_counter()
                    incoming = stream.read(read_bytes)
                    payload = remainder + incoming
                    complete_bytes = len(payload)//raw_frame_bytes*raw_frame_bytes
                    payload, remainder = payload[:complete_bytes], payload[complete_bytes:]
                    read_finished = time.perf_counter()
                    if self.process is not process or stop_event.is_set() or generation!=device._generation:return
                    self._decoder_read_count += 1
                    if not self._decoder_first_read_at:
                        self._decoder_first_read_at = read_finished
                        self._decoder_first_read_bytes = len(payload)
                    if not payload and incoming:
                        continue
                    if not payload:
                        with device._condition:
                            if generation == device._generation:
                                device.end_of_stream = True
                        self._decoder_eof = True
                        self._decoder_returncode = process.poll()
                        self._trace_decoder(
                            "AUDIO_DECODER_EOF",
                            read_block_ms=round((read_finished - read_started) * 1000.0, 3),
                        )
                        # Short tails can be smaller than the startup buffer.
                        device.data_available.emit()
                        break
                    chunk_source_ms = decoded_source_ms
                    decoded_source_ms += (
                        len(payload) * decode_rate * 1000.0 /
                        max(1, spec.bytes_per_second*raw_ratio if spec is not None else BYTES_PER_SECOND)
                    )
                    retained_source_ms = None
                    if startup_pending:
                        # Keep the requested first sample. Playback waits for
                        # this generation's prebuffer instead of skipping PCM.
                        # The metadata helper remains frame aligned.
                        if not startup_target_captured:
                            # The transport waits for this buffer before play.
                            # Preserve the requested first sample, including
                            # rate changes; never chase a running video clock
                            # by silently deleting the start of the audio.
                            self._startup_requested_source_ms = round(
                                startup_requested_source_ms
                            )
                            startup_target_captured = True
                        before_trim_bytes = len(payload)
                        self._decoder_trim_attempts += 1
                        payload, retained_source_ms = trim_startup_pcm(
                            payload, chunk_source_ms=chunk_source_ms,
                            requested_source_ms=startup_requested_source_ms,
                            effective_rate=decode_rate,
                            bytes_per_second=round(spec.bytes_per_second*raw_ratio) if spec else BYTES_PER_SECOND,
                            bytes_per_frame=round(spec.bytes_per_frame*raw_ratio) if spec else CHANNELS * BYTES_PER_SAMPLE,
                        )
                        self._decoder_last_trim_bytes = before_trim_bytes - len(payload)
                        self._decoder_trimmed_bytes += self._decoder_last_trim_bytes
                        self._decoder_startup_pending = not bool(payload)
                        if self._decoder_read_count <= 8:
                            self._trace_decoder(
                                "AUDIO_DECODER_READ",
                                bytes_read=before_trim_bytes,
                                bytes_retained=len(payload),
                                chunk_source_ms=round(chunk_source_ms, 3),
                                read_block_ms=round((read_finished - read_started) * 1000.0, 3),
                            )
                        if not payload:
                            continue
                        startup_pending = False
                        self._decoder_startup_pending = False
                    elif self._decoder_read_count <= 8:
                        self._trace_decoder(
                            "AUDIO_DECODER_READ",
                            bytes_read=len(payload),
                            bytes_retained=len(payload),
                            chunk_source_ms=round(chunk_source_ms, 3),
                            read_block_ms=round((read_finished - read_started) * 1000.0, 3),
                        )
                    appended = device.append(
                        payload, generation, stop_event, source_start_ms=retained_source_ms,
                    )
                    if appended:device.last_pcm_write_at=time.monotonic()
                    if os.environ.get("TWOBYTEASR_AUDIO_TRACE") == "1" and (
                        device.append_count <= 12 or not appended
                    ):
                        self._trace_decoder(
                            "AUDIO_RING_APPEND",
                            appended=bool(appended),
                            bytes_appended=len(payload),
                            ring_size=int(device._size),
                            ring_produced=int(device.produced_bytes),
                            ring_wake_pending=bool(device._wake_pending),
                            ring_wake_emit_count=int(device.wake_emit_count),
                            ring_wake_suppressed_count=int(device.wake_suppressed_count),
                        )
                    if not appended:
                        break
            except (OSError, RuntimeError):
                self._decoder_error = "stream_read_or_append"
                self._decoder_returncode = process.poll()
                self._trace_decoder("AUDIO_DECODER_ERROR", error=self._decoder_error)
                pass
            finally:
                with device._condition:
                    if generation == device._generation:
                        device.end_of_stream = True
                if self.process is not process or generation!=device._generation:return
                stderr_reader.join(timeout=.25)
                self._decoder_returncode = process.poll()
                self._trace_decoder(
                    "AUDIO_DECODER_EXIT",
                    returncode=self._decoder_returncode,
                    stop_requested=stop_event.is_set(),
                )

        self._feeder = threading.Thread(target=feed, name="studio-audio-decoder", daemon=True)
        self._feeder.start()
        self._emit("DECODING")

    def _has_audio(self, layer):
        if not layer.get("audio_unprobed"):
            return True
        path = str(layer.get("source_path") or "")
        if path not in self._audio_streams:
            # A successful empty stream list proves silence. Probe failures must
            # still take the regular decoder/error path. Never run on the GUI thread.
            probe = self.ffmpeg_path.with_name("ffprobe" + self.ffmpeg_path.suffix)
            try:
                found = subprocess.run([str(probe), "-v", "error", "-select_streams", "a",
                    "-show_entries", "stream=index", "-of", "csv=p=0", path],
                    capture_output=True, timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                present = bool(found.stdout.strip()) if found.returncode == 0 else None
            except (OSError, subprocess.TimeoutExpired):
                present = None
            self._audio_streams[path] = present
            if present is False:
                GLOBAL_STUDIO_TRACE.emit("AUDIO_SOURCE_WITHOUT_STREAM", {"source_path": path})
        return self._audio_streams[path] is not False

    @Slot(object)
    def gate(self, payload: object) -> None:
        """Lanes that an edit is about to change fall silent before the edit is made."""
        if (self.device is not None and isinstance(payload, Mapping)
                and int(payload.get('session_generation') or 0) == self._session_generation
                and payload.get('timeline_epoch') == self._timeline_epoch):
            with self.device._condition:
                first = payload.get('from_ms')
                if first is not None:
                    # The page counts with every edit so far, the ring with those that have reached it.
                    task = self._continuation
                    applied = task.offset_ms if task is not None and task.generation is not None else self._timeline_applied_ms
                    first = round((float(first) - int(payload.get('offset_ms') or 0) + applied) * self._output_spec.sample_rate / 1000)
                self.device.gate_lanes(payload.get('tracks') or (), first, more=bool(payload.get('more')))

    def _drop_continuation(self) -> None:
        task, self._continuation = self._continuation, None
        if task is not None:
            with self.device._condition:
                task.stop.set()

    def _continue_timeline(self, request, timeline) -> bool:
        """Let the running sound go on and take the edited plan into it. False: fence as ever."""
        from .av_audio_decoder import AvDecodeHandle, AvSourceCache, output_layout, pyav_available
        from .continuous_pcm import Continuation, content_key, run
        task = self._continuation
        if task is not None and task.generation is not None:
            self._continuation_ready(task)
            task = None
        device, spec = self.device, self._output_spec
        offset = int(timeline.get('offset_ms') or 0)
        speed = float(request.get('transport_rate') or 1.)
        if (timeline.get('epoch') != self._timeline_epoch or device is None or not self._sink_started
                or not self._active or self._paused or device.timeline_position() is None
                or not request.get('audible') or not request.get('source_path') or abs(speed-device.speed) > 1e-6
                or abs(float(request.get('clip_rate') or 1.)-1.) > 1e-6 or self._timeline_origin_ms is None
                or self._output_setup_failure or request.get('av_sync_map') or self._av_sync_map is not None
                or os.environ.get('TWOBYTEASR_AUDIO_PYAV') == '0'
                or output_layout(spec.channels) is None or not pyav_available()):
            return False
        if timeline.get('edit'):
            # Asked while an edit is being made: the plan before it, which would lift what the edit has silenced,
            # or the one after it at a place that has not moved yet. The edit's own seek asks for the right one.
            return True
        key = content_key(request)
        if task is not None:
            if task.key == key and task.offset_ms == offset:
                task.request = request
                return True
            self._drop_continuation()
        elif key == self._content and offset == self._timeline_applied_ms:
            device.gate_lanes(())
            self._transport_generation = request.get('transport_generation')
            self._requested_audio_path = str(request.get('source_path') or '')
            return True
        if self._av_cache is None:
            self._av_cache = AvSourceCache()
        task = self._continuation = Continuation(request, offset)
        task.handle, task.gate = AvDecodeHandle(), device._gate_serial
        move = offset - self._timeline_applied_ms
        task.thread = threading.Thread(
            target=run, args=(self, task, round(move * spec.sample_rate / 1000), int(self._timeline_origin_ms) + move),
            name='studio-audio-continuation', daemon=True)
        task.thread.start()
        return True

    def _follow_levels(self, request) -> None:
        """Volume and track gains of a request that goes on in the running stream."""
        from ..timeline.studio_track_gain import gain_amplitude
        self._requested_volume = max(0., min(1., float(request.get('volume') or 0.)))
        self.sink.setVolume(self._requested_volume)
        if self._continuation is None and not request.get('project_pcm') and not (request.get('timeline') or {}).get('edit'):
            layers = [x for x in (request.get('mix_layers') or (request,)) if self._has_audio(x)]
            self.device.set_gains([gain_amplitude(x.get('gain_db', 0.)) for x in layers])

    @Slot(object)
    def _continuation_ready(self, task) -> None:
        """The feeder has made the splice (or refused): the stream now carries the newest request's labels."""
        if self._continuation is not task:
            return
        self._continuation = None
        request = task.request
        if task.generation is None:
            self._trace_decoder('AUDIO_CONTINUATION_REFUSED', error=getattr(task, 'error', ''))
            self._synchronize(dict(request, timeline=dict(request.get('timeline') or {}, continuous=False)))
            return
        self._stop_event.set()
        self._stop_event, self._feeder, self.process = task.stop, task.thread, task.handle
        self._ring_generation = task.generation
        self._content = task.key
        layers = task.layers if request.get('mix_layers') else ()
        first = dict(request, **(layers[0] if layers else {}))
        self._timeline_origin_ms += task.offset_ms - self._timeline_applied_ms
        self._timeline_applied_ms = task.offset_ms
        self._transport_generation = request.get('transport_generation')
        self._requested_audio_path = str(request.get('source_path') or '')
        self._transport_rate = self._effective_rate = self.device.speed
        self._mix_anchor_rate = self._effective_rate if first.get('source_path') != self._requested_audio_path else None
        self._no_audio_stream = False
        self._mix_layers, self._mix_identity = layers, _mix_identity(layers)
        self._project_pcm = bool(request.get('project_pcm'))
        self._audio_envelopes = request.get('audio_envelopes', ())
        self._project_start_ms = self._timeline_start_ms = request.get('project_ms', 0)
        self._stream_index = int(first.get('stream_index', 0) or 0)
        self._stream_start_ms = float(first.get('stream_start_ms', 0.) or 0.)
        self._decode_source = first.get('decode_source') if isinstance(first.get('decode_source'), Mapping) else None
        self._gain_db, self._source_out_ms = float(first.get('gain_db', 0.)), first.get('source_out_ms')
        self._track_id = str(first.get('audio_track_id') or first.get('track_id') or '')
        self._source_path = str(first.get('source_path') or '')
        self._decode_input_path = self._source_path
        self._source_start_ms = round(self._timeline_origin_ms + int(first.get('source_ms') or 0)
                                      - int(first.get('project_ms') or 0))
        self._requested_source_ms = int(first.get('source_ms') or 0)
        self._source_generation += 1
        self._decoder_backend = 'pyav'
        self._decoder_command = ['pyav', *(str(x.get('source_path')) for x in task.layers)]
        self._decoder_startup_pending, self._decoder_error = False, ''
        self._decoder_eof = task.ended
        self._decoder_returncode = task.handle.returncode
        self._previous_drift_ms = None
        self._active_input = {key: first[key] for key in ('track_id', 'audio_track_id', 'clip_id', 'audio_clip_id', 'asset_id', 'source_ms',
                                                          'project_ms') if key in first}
        self._follow_levels(request)
        self._emit('SYNCED')

    @Slot(object)
    def synchronize(self, payload: object) -> None:
        try:
            self._synchronize(payload)
        finally:
            self.synchronize_complete.emit()

    def _synchronize(self, payload: object) -> None:
        handled_at = time.perf_counter()
        try:
            request = dict(payload) if isinstance(payload, Mapping) else {}
            map_payload = request.get("av_sync_map")
            if map_payload:
                from .avsync import AVSyncMap
                try:
                    self._av_sync_map = AVSyncMap.from_dict(map_payload)
                except (ValueError, KeyError, TypeError):
                    self._av_sync_map = None
            else:
                self._av_sync_map = None
            request_generation = int(request.get("session_generation") or 0)
            if request_generation < self._session_generation:
                return
            new_session = request_generation != self._session_generation
            if request.get("drain"):
                self._begin_drain()
                return
            if self._drain_timer is not None:
                self._drain_timer.stop()
            timeline = request.get('timeline') or {}
            if timeline.get('continuous') and not new_session and self._continue_timeline(request, timeline):
                self._follow_levels(request)
                return
            self._drop_continuation()
            if self.device is not None and self.device._gates:
                self.device.gate_lanes(())
            self._timeline_epoch, self._timeline_asked_ms = timeline.get('epoch'), int(timeline.get('offset_ms') or 0)
            self._timeline_start_ms = request.get('project_ms')
            self._session_generation = request_generation
            transport_generation = request.get('transport_generation')
            discontinuity = transport_generation is not None and transport_generation != self._transport_generation
            self._transport_generation = transport_generation
            if new_session:
                self._audio_streams.clear()
            self._requested_audio_path = str(request.get("source_path") or "")
            self._mix_anchor_rate = None
            self._no_audio_stream = False
            mix_layers = tuple(request.get("mix_layers") or ())
            if request.get("audible"):
                if mix_layers:
                    mix_layers = tuple(layer for layer in mix_layers if self._has_audio(layer))
                    if mix_layers and mix_layers[0].get("source_path") != self._requested_audio_path:
                        request.update(mix_layers[0])
                        request["clip_rate"] = mix_layers[0].get("playback_rate", 1.)
                        self._mix_anchor_rate = request["clip_rate"] * float(request.get("transport_rate") or 1.)
                    self._no_audio_stream = not mix_layers
                else:
                    self._no_audio_stream = not self._has_audio(request)
                if self._no_audio_stream:
                    request["audible"] = False
            mix_identity = _mix_identity(mix_layers)
            discontinuity = discontinuity or mix_identity != self._mix_identity
            self._mix_layers, self._mix_identity = mix_layers, mix_identity
            self._transport_rate = float(request.get("transport_rate") or 1.)
            self._project_pcm = bool(request.get('project_pcm'))
            self._audio_envelopes = request.get('audio_envelopes',())
            self._project_start_ms = request.get('project_ms',0)
            self._stream_index = int(request.get('stream_index',0))
            self._stream_start_ms = float(request.get('stream_start_ms', 0.) or 0.)
            # Indexed audio-only copy for fast seeks; it only changes how the
            # next decoder reads the same source, never restarts the current one.
            self._decode_source = request.get('decode_source') if isinstance(request.get('decode_source'), Mapping) else None
            if self._decode_source and str(self._decode_source.get('path') or '') in self._rejected_seek_copies:
                self._decode_source = None
            if self._rejected_seek_copies:
                self._mix_layers = tuple(
                    {k:v for k,v in item.items() if k!='decode_source'}
                    if str((item.get('decode_source') or {}).get('path') or '') in self._rejected_seek_copies else item
                    for item in self._mix_layers)
            self._active_input = {key:request[key] for key in ('track_id','audio_track_id','clip_id','audio_clip_id','asset_id','source_ms','project_ms') if key in request}
            gain_db = float(request.get("gain_db", 0.))
            source_out_ms = request.get("source_out_ms")
            discontinuity = discontinuity or source_out_ms != self._source_out_ms
            self._gain_db, self._source_out_ms = gain_db, source_out_ms
            self._track_id = str(request.get('audio_track_id') or request.get('track_id') or '')
            if self.device is not None and not discontinuity:
                # The old stream keeps its own gains until the fence: its lanes may be others.
                from ..timeline.studio_track_gain import gain_amplitude
                inputs = mix_layers or (request,)
                self.device.set_gains([gain_amplitude(x.get('gain_db',0.)) for x in inputs])
            source_path = str(request.get("source_path") or "")
            audible = bool(request.get("audible", False) and source_path)
            self._paused = bool(request.get("paused", True))
            if self.device is not None:
                self.device.publish_enabled = audible and not discontinuity and not self._paused and self._sink_started
            if not audible:
                self._active = False
                self._paused = True
                self._quiesce_output()
                self._stop_decoder()
                if self._av_cache is not None:
                    # A project switch releases every media handle; a gap or
                    # mute only drops containers nobody used for a while.
                    self._av_cache.close_all() if new_session else self._av_cache.close_expired()
                if new_session:
                    self._av_rejected.clear()
                # The decoder is gone, so the project-owned source identity
                # must not survive in SILENT telemetry: the persistent
                # thread/sink actor stays, but the next emit must not report
                # the closed project as the current source.
                self._source_path = ""
                self._source_start_ms = 0
                self._decoder_command_start_ms = 0
                self._requested_source_ms = 0
                self._effective_rate = 1.0
                self._drift_ms = 0.0
                self._previous_drift_ms = None
                self._decode_started_at = 0.0
                self._first_pcm_at = 0.0
                self._emit("SILENT")
                return
            if self._output_setup_failure:
                self._emit(self._output_setup_failure)
                return
            source_ms = max(0, int(request.get("source_ms") or 0))
            self._requested_source_ms = source_ms
            effective_rate = decoder_speed(
                float(request.get("clip_rate") or 1.0) * float(request.get("transport_rate") or 1.0))
            self._active = True
            now=time.monotonic()
            if self.sink is not None and now-self._last_device_check>.5:
                self._last_device_check=now
                output=QMediaDevices.defaultAudioOutput()
                failed=self.sink.error().name in {'IOError','FatalError','OpenError'}
                changed=bytes(output.id())!=self._output_device_id
                if failed or changed:
                    # Recreate only the failed audio endpoint, never video lanes.
                    self._stop_decoder();self.sink.stop();self.sink.deleteLater()
                    if self.device is not None:self.device.close();self.device.deleteLater()
                    self.sink=self.device=None;self._sink_started=False
                    self._output_resident = False
                    self._retire_until_us = 0
                    discontinuity=True
            self._requested_volume = max(0.0, min(1.0, float(request.get("volume") or 0.0)))
            if self._sink_started and not discontinuity:
                self.sink.setVolume(self._requested_volume)
            source_start_metadata_ms = self._adopt_source_start_metadata()
            self._drift_ms = source_ms - self._estimated_source_ms()
            ring_generation = (
                self.device.source_start_snapshot()[0]
                if self.device is not None else None
            )
            decoder_ready = bool(
                self._sink_started
                and self.device is not None
                and ring_generation == self._ring_generation
                and self.device.has_produced_pcm()
            )
            # A successful FFmpeg exit with zero samples is not a buffered
            # tail. A bad FLV seek copy used to stay silent until another seek.
            empty_eof = (self._decoder_eof and self.device is not None
                         and not self.device.has_produced_pcm() and self._source_path == source_path)
            used_copy = str(getattr(self, '_decode_input_path', '') or '')
            if (empty_eof and len(self._mix_layers)<=1 and used_copy and used_copy!=source_path
                    and used_copy not in self._rejected_seek_copies
                    and (source_out_ms is None or source_ms+1000<int(source_out_ms))):
                self._rejected_seek_copies.add(used_copy)
                self._decode_source = None
                self._mix_layers = tuple({k:v for k,v in item.items() if k!='decode_source'} for item in self._mix_layers)
                discontinuity = True
                self._trace_decoder('AUDIO_SEEK_COPY_EMPTY', fallback='original_source')
            elif (empty_eof and not discontinuity and self._decode_source
                  and str(self._decode_source.get('path') or '')!=used_copy):
                # A validated indexed copy became ready after an empty raw
                # FLV seek. Never restart a generation that has valid PCM.
                discontinuity = True
            restart = discontinuity or decoder_restart_required(
                # Successful decode EOF means buffered PCM is still valid.
                # Restarting here discarded/replayed the tail every UI tick.
                process_alive=self.process is not None and self.process.poll() in (None, 0),
                same_source=self._source_path == source_path,
                same_rate=abs(self._effective_rate - effective_rate) <= 0.001,
                drift_ms=self._drift_ms,
                paused=self._paused,
                previous_drift_ms=self._previous_drift_ms,
                # ``_first_pcm_at`` is a sink-start timestamp and can be set
                # by a stale queued wakeup. Readiness belongs to this ring
                # generation and is true only after its feeder produced PCM.
                decoder_ready=decoder_ready,
                # Every seek/source/rate change already owns a generation.
                # Timer latency or native buffer depth must never replay/drop
                # PCM via periodic drift-triggered decoder replacement.
                allow_drift_restart=False,
            )
            self._trace_decoder(
                "AUDIO_DECODER_SYNC_DECISION",
                process_alive=bool(self.process is not None and self.process.poll() is None),
                same_source=self._source_path == source_path,
                same_rate=abs(self._effective_rate - effective_rate) <= 0.001,
                drift_ms=round(self._drift_ms, 3),
                previous_drift_ms=(
                    round(self._previous_drift_ms, 3)
                    if self._previous_drift_ms is not None else None
                ),
                decoder_ready=decoder_ready,
                ring_generation=ring_generation,
                source_start_metadata_ms=source_start_metadata_ms,
                sink_started=bool(self._sink_started),
                ring_produced_bytes=(
                    int(self.device.produced_bytes) if self.device is not None else 0
                ),
                ring_consumed_bytes=(
                    int(self.device.consumed_bytes) if self.device is not None else 0
                ),
                sink_processed_us=self._generation_processed_us(),
                sink_elapsed_us=(
                    int(self.sink.elapsedUSecs())
                    if self.sink is not None and self._sink_started else 0
                ),
                restart=bool(restart),
            ) if restart else None
            if restart or not decoder_ready:
                self._previous_drift_ms = None
            else:
                self._previous_drift_ms = self._drift_ms
            if restart:
                failed_decoder = self.process is not None and self.process.poll() not in (None,0)
                if failed_decoder and not discontinuity:
                    if len(self._decode_recoveries)==3 and now-self._decode_recoveries[0]<30.:
                        self._emit('DECODER_FAILED');return
                    self._decode_recoveries.append(now)
                from .continuous_pcm import content_key
                self._content = content_key(dict(request, mix_layers=mix_layers))
                self._start_decoder(source_path, source_ms, effective_rate)
                if self._output_setup_failure or self._last_state == 'PROJECT_PCM_REFUSED':
                    return  # the failure was emitted; never overwrite it with PAUSED/SYNCED
            if self.sink is not None and self._sink_started:
                if self.device is not None:
                    self.device.publish_enabled = not self._paused
                self.sink.suspend() if self._paused else self.sink.resume()
            elif not self._paused:
                self._audio_data_available()
            self._emit("PAUSED" if self._paused else "SYNCED")
        finally:
            elapsed_ms = (time.perf_counter() - handled_at) * 1000.0
            if elapsed_ms >= 200.0:
                # Rare by construction: a request that holds the endpoint
                # thread (decoder restart, sink start/stop) long enough to
                # delay pause/seek acknowledgements.
                GLOBAL_STUDIO_TRACE.emit("AUDIO_ENDPOINT_SLOW_SYNC", {
                    "elapsed_ms": round(elapsed_ms, 1), "paused": bool(self._paused),
                    "sink_started": bool(self._sink_started),
                    "transport_generation": self._transport_generation})

    @Slot()
    def _begin_drain(self) -> None:
        if self.sink is None or self.device is None or not self._active:
            return
        self._paused = False
        self._audio_data_available()
        if self._drain_timer is None:
            self._drain_timer = QTimer(self)
            self._drain_timer.setInterval(10)
            self._drain_timer.timeout.connect(self._drain_tick)
        if not self._drain_timer.isActive():
            self._drain_started_at = time.monotonic()
            self._drain_empty_deadline = None
            self._drain_timer.start()
        self._emit("DRAINING")

    def _drain_tick(self) -> None:
        spec = self._output_spec
        now = time.monotonic()
        if self._decoder_eof and self.device.buffered_bytes() == 0 and self._drain_empty_deadline is None:
            submitted_ms = self.device.consumed_bytes * 1000 / spec.bytes_per_second
            remaining_ms = max(0., submitted_ms-self._generation_processed_us()/1000.)
            remaining_ms += self.sink.bufferSize() * 1000 / spec.bytes_per_second + 30
            self._drain_empty_deadline = now + remaining_ms/1000.
        if (self._drain_empty_deadline is not None and now >= self._drain_empty_deadline) or now-self._drain_started_at > 2:
            self._drain_timer.stop()
            self.sink.suspend()
            self._paused = True
            self._active = False
            self._emit("DRAINED")

    @Slot()
    def shutdown(self) -> None:
        if self._drain_timer is not None:
            self._drain_timer.stop()
        self._emit("SHUTDOWN_BEGIN")
        self._drop_continuation()
        self._active = False
        self._paused = True
        if self.sink is not None:
            self._emit("SHUTDOWN_SINK_SUSPEND_BEGIN")
            # QAudioSink.stop() can enter the Windows WASAPI teardown path
            # while its feeder callback is still unwinding. Suspend first and
            # drain deferred deletes on the owning thread before quitting it.
            self.sink.suspend()
            if self._output_resident:
                self.sink.stop()
            self._output_resident = False
            self._sink_started = False
            self._emit("SHUTDOWN_SINK_SUSPENDED")
        self._stop_decoder()
        if self._av_cache is not None:
            self._av_cache.close_all()
        self._emit("SHUTDOWN_DECODER_STOPPED")
        if self.device is not None:
            self._emit("SHUTDOWN_DEVICE_CLOSE_BEGIN")
            self.device.close()
            self._emit("SHUTDOWN_DEVICE_CLOSED")
        owner_thread = QThread.currentThread()
        if self.sink is not None:
            self._emit("SHUTDOWN_SINK_STOP_BEGIN")
            try:
                self.sink.stop()
            except Exception as exc:  # native backend may already be idle
                self._emit(f"SHUTDOWN_SINK_STOP_FAILED:{type(exc).__name__}")
            self._emit("SHUTDOWN_SINK_STOPPED")
        self._emit("SHUTDOWN")
        self.deleteLater()
        owner_thread.quit()
        self.shutdown_complete.emit()


class StudioAudioEngine(QObject):
    """GUI facade; the Project PlaybackClock remains the only time owner."""

    _sync_call = Signal(object)
    _gate_call = Signal(object)
    _shutdown_call = Signal()
    _capture_call = Signal(object)
    _retry_call = Signal()
    telemetry_changed = Signal(object)
    # (peaks, short LUFS, integrated LUFS) of the PCM the endpoint plays,
    # at most 20 Hz and only on change. Replaces the meter's FFmpeg process.
    meter_changed = Signal(object)

    def __init__(self, parent: QObject | None = None, *, ffmpeg_path: Path | None = None, isolated: bool = True) -> None:
        super().__init__(parent)
        self._thread = QThread()
        self._thread.setObjectName("StudioAudioEngine")
        self._thread.setParent(self)
        if isolated:
            from .audio_process import AudioProcessBridge
            self._worker = AudioProcessBridge(ffmpeg_path or studio_ffmpeg_path())
            self._capture_call.connect(self._worker.capture)
            self._retry_call.connect(self._worker.retry)
        else:
            self._worker = _AudioEngineWorker(ffmpeg_path or studio_ffmpeg_path())
        self._worker.moveToThread(self._thread)
        self._sync_call.connect(self._worker.synchronize)
        self._gate_call.connect(self._worker.gate)
        self._shutdown_call.connect(self._worker.shutdown)
        self._worker.telemetry.connect(self._capture_telemetry)
        self._worker.meter.connect(self._capture_meter)
        self._worker.synchronize_complete.connect(self._synchronize_complete)
        # ``shutdown`` takes the sink and the pipe down on the worker thread; the object itself goes in this one.
        delete_after(self._thread, self._worker)
        self._telemetry: dict[str, Any] = {"state": "IDLE", "windows_sink_count": 0}
        self._session_generation = 0
        self._shutdown_requested = False
        self._output_suppressed = False
        self._sync_inflight = False
        self._pending_sync: dict[str, Any] | None = None
        self._last_transition: tuple[bool, tuple] | None = None
        self._last_source_request = None
        self._av_sync_map_payload = None
        # 7c4fb89 只在 set_av_sync_map 里初始化这组状态：synchronize
        # 先到（未设置过映射的工程）就 AttributeError。__init__ 兜底。
        self._draining = False
        self._request_generation = 0
        self._last_payload: dict[str, Any] = {}
        # One epoch per started stream. An edit during playback moves on within
        # it: the offset is how far project time went with the edits so far.
        self._timeline_epoch = 0
        self._timeline_row = None           # (epoch, project ms, applied offset), when, session
        self._timeline_offset_ms = 0
        self._timeline_held = self._timeline_edit = False
        self._timeline_generation = None
        # A caller without an AV-sync map still owns a live audio worker.
        # Starting only in set_av_sync_map left synchronize signals queued
        # forever in standalone playback/recovery paths.
        self._thread.start()

    def set_av_sync_map(self, sync_map) -> None:
        """Carry the AV sync map inside every synchronize payload.

        Kept as a plain dict so the isolated audio endpoint process
        reconstructs it after the pipe crossing without pickle coupling.
        """
        if sync_map is not None and not sync_map.is_identity:
            self._av_sync_map_payload = sync_map.to_dict()
        else:
            self._av_sync_map_payload = None

    @Slot(object)
    def _capture_telemetry(self, payload: object) -> None:
        if isinstance(payload, Mapping):
            if payload.get('endpoint_generation') is not None and not self._endpoint_observation_current(payload):
                return
            generation = int(payload.get("session_generation") or 0)
            if generation == self._session_generation:
                if payload.get('timeline') is not None:
                    # Where the sound is stays true while a newer request is still on its way.
                    self._timeline_row = payload['timeline'], payload.get('clock_monotonic_ts'), generation
                expected=getattr(self,'_last_payload',{}).get('transport_generation')
                actual=payload.get('transport_generation')
                if expected is not None and actual is not None and tuple(expected)!=tuple(actual):return
                payload = self._telemetry = merge_telemetry(self._telemetry, payload)
                signature=(generation,tuple(payload.get('transport_generation') or ()),
                    payload.get('endpoint_generation'),payload.get('state'),
                    payload.get('sink_error'),
                    int(payload.get('buffer_bytes') or 0)>=PREBUFFER_BYTES,
                    int(payload.get('sink_consumed_bytes') or 0)>0)
                if signature != getattr(self, '_last_readiness_signature', None):
                    self._last_readiness_signature=signature
                    self.telemetry_changed.emit(dict(payload))
                now=time.monotonic()
                self._telemetry['received_monotonic']=now
                if now-getattr(self,'_last_diagnostic_at',0.)>=1.:
                    self._last_diagnostic_at=now
                    owner=self.parent()
                    if owner is not None and hasattr(owner,'video'):
                        from ..studio.studio_performance import health_record
                        record=health_record(owner,now)
                        if record is not None:GLOBAL_STUDIO_TRACE.emit('PLAYBACK_HEALTH',record)
                if str(payload.get('state')) in {'ENDPOINT_FAILED','DECODER_FAILED','NO_OUTPUT_DEVICE'}:
                    hint=getattr(self.parent(),'_show_studio_hint',None)
                    if callable(hint) and now-getattr(self,'_last_failure_hint',0.)>3.:
                        self._last_failure_hint=now
                        GLOBAL_STUDIO_TRACE.emit("AUDIO_OUTPUT_FAILURE", {
                            "state": payload.get("state"), "detail": str(payload.get("decoder_error") or "")[:1200]})
                        hint("音频解码失败，请检查素材后重试。" if payload.get("state") == "DECODER_FAILED"
                             else "音频输出设备不可用，请检查设备后暂停/继续")
                if payload.get('system_session_muted') and not payload.get('paused',True):
                    hint=getattr(self.parent(),'_show_studio_hint',None)
                    if callable(hint) and now-getattr(self,'_last_system_mute_hint',0.)>15.:
                        self._last_system_mute_hint=now
                        hint('Windows 音量混音器已将 2ByteASR 音频会话静音，请在系统混音器中取消静音；程序内播放音量正常。')
                if (
                    str(payload.get("state") or "").upper() == "PLAYING"
                    and int(payload.get("sink_consumed_bytes") or 0) > 0
                ):
                    owner = self.parent()
                    marker = getattr(owner, "_studio_mark_startup_milestone", None)
                    if callable(marker):
                        marker(
                            "FIRST_AUDIO_READY",
                            decoded_bytes=int(payload.get("decoded_bytes") or 0),
                            sink_consumed_bytes=int(payload.get("sink_consumed_bytes") or 0),
                            source_path=str(payload.get("source_path") or ""),
                        )

    @Slot(object)
    def _capture_meter(self, payload: object) -> None:
        if isinstance(payload, Mapping) and int(payload.get('session_generation') or 0) == self._session_generation:
            self.meter_changed.emit(dict(payload))

    def cold_output_pending(self):
        return bool(self._last_payload.get('audible') and
                    getattr(self._worker, 'cold_output_pending', False))

    def synchronize_mix(self, layers, *, paused: bool, transport_rate: float, volume: float) -> None:
        audible = [_with_decode_source(dict(layer)) for layer in layers if layer.get("source_path")]
        anchor = dict(audible[0]) if audible else {}
        anchor["mix_layers"] = audible
        self.synchronize(anchor, audible=bool(audible), paused=paused,
                         transport_rate=transport_rate, volume=volume)

    def synchronize(
        self,
        layer: Mapping[str, Any] | None,
        *,
        audible: bool,
        paused: bool,
        transport_rate: float,
        volume: float,
    ) -> None:
        if getattr(self, '_output_suppressed', False):
            audible=False
            layer=None
        payload = _with_decode_source(dict(layer or {}))
        if self._av_sync_map_payload is not None:
            payload["av_sync_map"] = self._av_sync_map_payload
        if self._draining and not audible:
            return
        self._draining = False
        now = time.monotonic()
        target = int(payload.get('source_ms') or 0)
        identity = (str(payload.get('source_path') or ''), str(payload.get('track_id') or ''),
                    str(payload.get('audio_track_id') or ''), _decoder_owner(payload),
                    payload.get('source_out_ms'), repr(payload.get('audio_envelopes',())),
                    tuple((item.get('track_id'), item.get('audio_track_id'), _decoder_owner(item),
                           item.get('source_out_ms'), repr(item.get('audio_envelopes',())))
                          for item in payload.get('mix_layers', ())))
        effective_rate = float(payload.get('playback_rate') or 1.) * float(transport_rate)
        previous = self._last_source_request
        if previous is not None:
            prev_identity, prev_target, prev_at, prev_paused, prev_rate = previous
            expected = prev_target + (0. if prev_paused else (now-prev_at)*1000*prev_rate)
            # Explicit PlaybackClock generations identify seeks. A GUI timer
            # arriving late at 4x is not a seek and must not reset PCM.
            if identity != prev_identity:
                self._request_generation += 1
        self._last_source_request = (identity, target, now, bool(paused), effective_rate)
        owner = self.parent()
        clock = getattr(getattr(owner, 'video', None), '_playback_clock', None)
        # Clip changes and source discontinuities can precede the optimistic
        # clock seek by one UI callback. Carry both epochs, persistently, so
        # coalescing and source remaps cannot keep old queued PCM alive.
        payload['transport_generation'] = (int(clock.generation) if clock is not None else 0, self._request_generation)
        held = getattr(self, '_timeline_held', False)
        if held is not True and held is not False:      # held for a picture that runs on: not for its pause or a seek
            held = not paused and payload['transport_generation'][0] == held[0]
        held = bool(held and audible)
        if not held and payload['transport_generation'] != getattr(self, '_timeline_generation', None):
            self._timeline_epoch = getattr(self, '_timeline_epoch', 0) + 1
            self._timeline_offset_ms = 0
        self._timeline_generation = payload['transport_generation']
        payload['timeline'] = {'epoch': self._timeline_epoch, 'offset_ms': self._timeline_offset_ms, 'continuous': held,
                               'edit': bool(held and getattr(self, '_timeline_edit', False))}
        payload.update({
            "audible": bool(audible),
            "paused": bool(paused),
            "transport_rate": float(transport_rate),
            "clip_rate": float(payload.get("playback_rate") or 1.0),
            "volume": max(0.0, min(1.0, float(volume))),
            "session_generation": self._session_generation,
            "submitted_monotonic": time.monotonic(),
        })
        if self._shutdown_requested:
            return
        self._last_payload = payload
        payload['control_epoch'] = getattr(getattr(self, '_worker', None), '_control_epoch', 0)
        transition = (bool(paused), tuple(payload['transport_generation']))
        if transition != getattr(self, "_last_transition", None):
            # Pause/resume and new transport generations only (low volume):
            # the evidence for seek holds and pause latency.
            self._last_transition = transition
            GLOBAL_STUDIO_TRACE.emit("AUDIO_SYNC_FORWARD", {
                "paused": bool(paused), "transport_generation": payload['transport_generation'],
                "inflight": bool(getattr(self, "_sync_inflight", False)), "source_ms": target})
        self._pending_sync = payload
        self._flush_sync()

    def timeline_position_ms(self) -> float | None:
        """Project time of the sound at the output now, edits included; None when that is not known."""
        if not self._last_payload.get('audible') or not self._endpoint_observation_current(self._telemetry):
            return None
        if self._timeline_row is None:
            return None
        (epoch, at, applied, *_speed), taken, session = self._timeline_row
        if epoch != self._timeline_epoch or session != self._session_generation:
            return None
        age = time.monotonic() - float(taken or 0.)
        if not 0. <= age < 1.5:
            return None
        return at + age*1000.*self.timeline_speed() + self._timeline_offset_ms - applied

    def timeline_speed(self) -> float:
        """How fast that place moves: the speed of the running sound, not the one asked for meanwhile."""
        row = self._timeline_row
        return float(row[0][3]) if row is not None and len(row[0]) > 3 else 1.

    def hold_timeline(self, clock_generation=None) -> None:
        """The next requests change the plan, not the time: the sound that still fits goes on.

        With the clock's generation, only while the picture runs on in it as well.
        """
        self._timeline_held = True if clock_generation is None else (int(clock_generation),)
        # Until ``move_timeline`` says where the edit takes the time, no request is a plan to go on with.
        self._timeline_edit = clock_generation is None

    def playing_layers(self) -> tuple:
        """The lanes that were asked for last, each with its project and source time."""
        payload = self._last_payload
        return tuple(payload.get('mix_layers') or ((payload,) if payload.get('audible') else ()))

    def timeline_taken(self) -> bool:
        """The running sound is the one that was asked for last (or there is none)."""
        return (not self._last_payload.get('audible') or tuple(self._telemetry.get('transport_generation') or ())
                == tuple(self._last_payload.get('transport_generation') or ()))

    def move_timeline(self, delta_ms: int) -> None:
        self._timeline_offset_ms += int(delta_ms)
        self._timeline_edit = False

    def release_timeline(self) -> None:
        self._timeline_held = self._timeline_edit = False

    def silence_tracks(self, tracks, from_ms=None, more=False) -> None:
        """What an edit makes wrong, at once or (what lies before is still right) from a project time on.

        ``more``: this is a new edit, what the one before it silenced stays so.
        """
        self._gate_call.emit({'tracks': list(tracks), 'session_generation': self._session_generation, 'more': more,
                              'timeline_epoch': self._timeline_epoch, 'from_ms': from_ms, 'offset_ms': self._timeline_offset_ms})

    def unload(self) -> int:
        """Fence the old project and asynchronously silence its only sink.

        The QThread and QAudioSink are intentionally reused by the next
        project; generations prevent queued telemetry/PCM ownership from the
        previous project from crossing that boundary.
        """
        if self._shutdown_requested:
            return self._session_generation
        cancel=getattr(self, 'cancel_pending_recovery', None)
        if callable(cancel):cancel()
        self._draining = False
        self._output_suppressed = False
        self._timeline_held = self._timeline_edit = False
        self._last_payload = {}
        self._session_generation += 1
        generation = self._session_generation
        self._telemetry = {
            "state": "SILENT",
            "source_path": "",
            "session_generation": generation,
            "control_epoch": getattr(getattr(self, '_worker', None), '_control_epoch', 0),
            "source_generation": 0,
            "windows_sink_count": int(self._telemetry.get("windows_sink_count") or 0),
            "clock_sequence": 0,
            "clock_timer_alive": False,
            "paused": True,
        }
        self._pending_sync = {
            "source_path": "",
            "audible": False,
            "paused": True,
            "transport_rate": 1.0,
            "clip_rate": 1.0,
            "volume": 0.0,
            "session_generation": generation,
            "control_epoch": getattr(getattr(self, '_worker', None), '_control_epoch', 0),
        }
        self._flush_sync()
        return generation

    def cancel_pending_recovery(self):
        cancel=getattr(self._worker, 'cancel_pending_io', None)
        if callable(cancel):cancel()

    @measured('audio_endpoint_dispatch')
    def _flush_sync(self) -> None:
        if self._sync_inflight or self._pending_sync is None or self._shutdown_requested:
            return
        payload = self._pending_sync
        self._pending_sync = None
        self._sync_inflight = True
        self._sync_sent_at = time.perf_counter()
        self._sync_sent_paused = bool(payload.get("paused", True))
        self._sync_call.emit(payload)

    @Slot()
    def _synchronize_complete(self) -> None:
        self._sync_inflight = False
        sent_at = getattr(self, "_sync_sent_at", 0.0)
        if sent_at:
            latency_ms = (time.perf_counter() - sent_at) * 1000.0
            if latency_ms >= 500.0:
                # A late acknowledgement delays every queued pause/resume.
                GLOBAL_STUDIO_TRACE.emit("AUDIO_SYNC_SLOW_ACK", {
                    "latency_ms": round(latency_ms, 1),
                    "request_paused": bool(getattr(self, "_sync_sent_paused", True)),
                    "queued_after": self._pending_sync is not None})
        self._flush_sync()

    def telemetry_snapshot(self) -> dict[str, Any]:
        snapshot = {
            **dict(self._telemetry),
            "engine_thread_alive": bool(self._thread.isRunning()),
            "engine_thread_count": 1 if self._thread.isRunning() else 0,
            "session_generation": self._session_generation,
        }
        if (snapshot.get('endpoint_generation') is not None
                and not self._endpoint_observation_current(snapshot)):
            snapshot.update(state='ENDPOINT_STARTING',buffer_bytes=0,sink_consumed_bytes=0,
                clock_sequence=0,observation_endpoint_generation=snapshot['endpoint_generation'],
                observation_endpoint_pid=snapshot.get('endpoint_pid'),endpoint_pid=None,
                launcher_pid=getattr(getattr(self._worker,'process',None),'pid',None),
                endpoint_generation=getattr(self._worker,'_endpoint_generation',0))
        return snapshot

    def _endpoint_observation_current(self, payload):
        current=int(getattr(getattr(self,'_worker',None),'_endpoint_generation',0))
        return not current or int(payload.get('endpoint_generation') or 0)==current

    def ready_for_playback(self) -> bool:
        return self.playback_readiness().ready

    def retry_playback_output(self):
        """Explicit user recovery, retaining media/clock/decoder routing."""
        if self._shutdown_requested:return
        self._output_suppressed=False
        self._retry_call.emit()
        self._telemetry={'state':'RETRYING','session_generation':self._session_generation}
        if self._last_payload:
            self._pending_sync=dict(self._last_payload)
            self._pending_sync['control_epoch']=getattr(self._worker, '_control_epoch', 0)
            self._flush_sync()

    def set_output_suppressed(self, selected):
        """Only an explicit silent-preview action may bypass an output failure."""
        self._output_suppressed=bool(selected)

    def playback_readiness(self):
        from .audio_readiness import audio_readiness,AudioReadiness
        if self._last_payload.get('audible') and not self._endpoint_observation_current(self._telemetry):
            return AudioReadiness(False,False,'endpoint_recovering')
        return audio_readiness(self._last_payload, self._telemetry,
            sync_inflight=bool(getattr(self, '_sync_inflight', False)),
            default_bps=BYTES_PER_SECOND, prebuffer_seconds=PREBUFFER_SECONDS)

    def finish_playback(self) -> None:
        if self._draining or self._shutdown_requested:
            return
        request = self._last_payload
        clock = getattr(getattr(self.parent(), 'video', None), '_playback_clock', None)
        epoch = request.get('transport_generation', (None,))[0]
        if request.get('paused', True) or (clock is not None and epoch != clock.generation):
            # A paused/end seek must never play old queued sound. Only natural
            # completion of the current transport generation drains its tail.
            self.synchronize(None, audible=False, paused=True, transport_rate=1., volume=0.)
            return
        self._draining = True
        self._pending_sync = {"drain": True, "session_generation": self._session_generation}
        self._flush_sync()

    def clock_observation(self) -> dict[str, Any]:
        """Return the latest worker-owned sink clock sample.

        The GUI never touches QAudioSink directly; this immutable-ish copy is
        the hand-off used by the ProjectClock for audio-only preview.
        """
        if not self._endpoint_observation_current(self._telemetry):return {}
        return self.telemetry_snapshot()

    def capture_pcm(self, name: str, enabled: bool) -> None:
        """Acceptance-only recording, validated again by the endpoint process."""
        self._capture_call.emit({'name':name,'enabled':bool(enabled)})

    def request_shutdown(self) -> None:
        if not self._shutdown_requested:
            self._shutdown_requested = True
            self._pending_sync = None
            # Quiesce the feeder immediately so the queued worker shutdown is
            # not delayed behind decode wakeups already in the event queue.
            self._worker.prepare_shutdown()
            # The page waits 1.5 s at most; the endpoint process may take longer to go.
            outlives(self._thread, self)
            self._shutdown_call.emit()

    def wait_for_shutdown(self, timeout: float = 2.0) -> bool:
        self.request_shutdown()
        stopped = bool(self._thread.wait(max(0, round(float(timeout) * 1000))))
        return stopped


__all__ = [
    "StudioAudioEngine",
    "build_audio_decode_command",
    "merge_telemetry",
    "studio_ffmpeg_path",
    "trim_startup_pcm",
]
