"""One clock-following PCM decoder and one Windows audio sink for Studio."""

from __future__ import annotations

from collections import deque
from functools import lru_cache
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

from .clip_pitch import (atempo_chain as _atempo_chain, checked_rate, effective_rate as _checked_product, fit_samples,
                         pitch_key, playback_filter, synchronous_tempo_lanes)
from ..runtime_paths import get_runtime_paths
from ..system.qt_threads import delete_after, outlives
from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
from ..diagnostics.playback_probe import measured


SAMPLE_RATE = 48_000
CHANNELS = 2
BYTES_PER_SAMPLE = 2
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * BYTES_PER_SAMPLE
# PCM that must be queued before the sink starts and before the transport
# treats audio as ready. 2026-12-06: 80 ms -> 40 ms. The in-process decoder
# fills this within a few milliseconds of a seek; the native sink keeps its
# own device buffer against callback jitter. The decoder ring holds a
# full second. A larger device queue has to retire at every edit.
PREBUFFER_SECONDS = 0.04
SINK_BUFFER_SECONDS = 0.08
PREBUFFER_BYTES = round(BYTES_PER_SECOND * PREBUFFER_SECONDS)

DRIFT_RESTART_THRESHOLD_PAUSED_MS = 80.0
DRIFT_RESTART_THRESHOLD_PLAYING_MS = 280.0


# 2026-12-06: steady playback emits these states dozens of times a second.
# They carry only the scalars the clock and the readiness gate read; the full
# diagnostic record (lists, command line, device description) is sent when a
# generation or state changes and at most every FULL_TELEMETRY_INTERVAL_S.
_HOT_TELEMETRY_STATES = frozenset({'SYNCED', 'PLAYING', 'PAUSED', 'BUFFERED','VIDEO_WAIT'})
FULL_TELEMETRY_INTERVAL_S = 0.5
_DEVICE_CHECK_INTERVAL_S = 0.5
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
    owner = tuple(span) if span else (layer.get('clip_id'), layer.get('audio_clip_id'))
    return (owner, layer.get('source_path'), int(layer.get('stream_index') or 0),
            float(layer.get('stream_start_ms') or 0.), float(layer.get('playback_rate') or 1.),
            pitch_key(layer.get('effects')))


def can_keep_live_pcm(previous, layer):
    """A retained recording may have a new project offset, never a new PCM tail."""
    old = previous.get('decoder_span')
    new = layer.get('decoder_span')
    if (not old or not new or len(old) != 7 or len(new) != 7 or old[3:] != new[3:]
            or not previous.get('audible') or previous.get('paused', True)
            or previous.get('transport_rate') != 1 or previous.get('clip_rate') != 1):
        return False
    source = previous['source_ms']
    if pitch_key(previous.get('effects')) != pitch_key(layer.get('effects')):
        return False
    if not (old[2] <= source < old[3] and new[2] <= source < new[3]):
        return False
    if any(row.get(key) for row in (previous, layer) for key in (
            'av_sync_map', 'audio_envelopes', 'mix_layers', 'project_pcm', 'decode_source')):
        return False
    return all(previous.get(key) == layer.get(key) for key in (
        'source_ms', 'source_path', 'track_id', 'audio_track_id', 'asset_id',
        'stream_index', 'stream_start_ms', 'playback_rate', 'gain_db', 'project_gain_db'))


@lru_cache(maxsize=8)
def _has_bounded_tempo(executable, mtime_ns, size):
    """One capability check per installed FFmpeg image, never from the callback."""
    from ..system.processes import run_hidden_subprocess
    try:
        listing = run_hidden_subprocess(
            [executable, '-hide_banner', '-filters'], purpose='Studio clip audio filters',
            stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return False
    names = {fields[1] for line in listing.stdout.splitlines() if len(fields := line.split()) >= 3}
    return {b'rubberband', b'alimiter', b'aresample', b'adelay', b'atrim', b'apad'} <= names


def bounded_playback_filter(ffmpeg, rate, effects, sample_rate, *, transport_rate=1., bounded=True,
                            synchronous=False):
    """Use the same filter policy for the PCM feeder and the exported audio graph."""
    key = pitch_key(effects)
    mode, cents, formant = key or ('preserve', 0, False)
    wants_tempo = (mode != 'natural' or transport_rate != 1.) and (cents or rate != 1.)
    aligned = False
    if bounded and wants_tempo and not formant and sample_rate == 48000 and .5 <= rate <= 8.:
        # A planning-only command may have just a symbolic name. Do not resolve
        # programs on PATH or run arbitrary input from a project file.
        binary = Path(ffmpeg)
        if binary.is_absolute() and binary.name.lower() in ('ffmpeg', 'ffmpeg.exe'):
            try:
                stat = binary.stat()
            except OSError:
                pass
            else:
                aligned = _has_bounded_tempo(str(binary), stat.st_mtime_ns, stat.st_size)
    return playback_filter(rate, effects, sample_rate, transport_rate=transport_rate, aligned=aligned,
                           synchronous=synchronous)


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
    decode_source=None, stream_start_ms=0., effects=None,
) -> list[str]:
    from ..timeline.studio_track_gain import gain_amplitude
    rate = _checked_product(rate, transport_rate)
    transform = bounded_playback_filter(ffmpeg, rate, effects, sample_rate, transport_rate=transport_rate,
                                        bounded=source_out_ms is not None)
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
    if source_out_ms is not None and transform != 'anull':
        filters.append("apad=pad_dur=0.1")
    filters.append(transform)
    if gain_db:
        filters.append(f"volume={gain_amplitude(gain_db):.9f}")
    if source_out_ms is not None:
        duration = max(0, source_out_ms-source_ms)/1000.0/rate
        filters.append(fit_samples(round(duration*sample_rate), sample_rate)
                       if transform != 'anull' else f"atrim=duration={duration:.6f}")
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


def _preview_mix_origin(layer, retimed_preview, av_sync_map):
    """Restore only the sub-ms remainder of a verified plain retimed lane."""
    reported = int(layer.get('source_ms', 0))
    if (not retimed_preview or type(layer.get('source_ms')) is not int or reported < 0
            or (av_sync_map is not None and not av_sync_map.is_identity)
            or any(layer.get(k) for k in ('av_sync_map', 'decode_source', 'audio_envelopes',
                                          'stream_start_ms', 'project_pcm', 'transition_active',
                                          'hold_tail', 'one_frame'))):
        return reported
    rate = float(layer.get('playback_rate') or 1.)
    if rate == 1. or not .125 <= rate <= 8.:
        return reported
    at, start, end, first, stop = (layer.get(k) for k in (
        'project_ms', 'timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms'))
    if (not all(type(v) is int for v in (at, start, end, first, stop))
            or not start <= at < end or not 0 <= first < stop
            or reported != first + round((at-start)*rate)):
        return reported
    from fractions import Fraction
    from ..timeline.clip_time_mapper import project_to_source_exact
    exact = project_to_source_exact(layer, Fraction(at, 1000))
    if exact is None or not first <= exact*1000 < stop:
        return reported
    return float(exact*1000)


def build_audio_mix_command(ffmpeg, layers, *, transport_rate=1.0,
                            sample_rate=SAMPLE_RATE, channels=CHANNELS, pcm_format="s16le", separate=False,
                            av_sync_map=None):
    """Align each input at the same project instant before a single PCM mix."""
    from ..timeline.studio_track_gain import gain_amplitude
    command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin"]
    filters = []
    durations = []
    retimed_preview = separate
    origins = [_preview_mix_origin(x, retimed_preview, av_sync_map) for x in layers]
    transport_rate = checked_rate(transport_rate)
    rates = [checked_rate(x.get('playback_rate', 1.)) * transport_rate for x in layers]
    pitched = any(pitch_key(x.get('effects')) for x in layers)
    # Keep coextensive signals on one sample clock. Rubber Band's onset
    # detector responds to other channels even with channels=apart. Run
    # it per stereo pair so adding a third stem cannot erase a short sound.
    # WSOLA still needs one pass over the merged sound for phase alignment.
    synchronous = synchronous_tempo_lanes(layers)
    transforms = [bounded_playback_filter(
        ffmpeg, rate, layer.get('effects'), sample_rate, transport_rate=transport_rate,
        bounded=layer.get('source_out_ms') is not None, synchronous=aligned)
        for rate, layer, aligned in zip(rates, layers, synchronous)]
    joint_rate = (rates[0] if not pitched and len(rates) > 1 and max(rates)-min(rates) < 1e-8
                  and all('rubberband=' not in item for item in transforms) else None)
    # amerge ends at its shortest input. Pad each lane to the *longest*
    # bounded clip duration so one short audio stream cannot silence V1+V2.
    mix_duration = None
    if all(x.get('source_out_ms') is not None for x in layers):
        mix_duration = max((max(0, int(x['source_out_ms'])-origin)/1000/rate
                            for x, origin, rate in zip(layers, origins, rates)), default=0.)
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
        # Keep the input -ss unchanged. Correct the remainder in decoded PCM,
        # including across the 250 ms head/preroll threshold.
        origin = origins[index]
        trim = origin if source_ms < 250 else 0
        if preroll_ms:
            trim = preroll_ms + (origin-source_ms)
        head = f"atrim=start={trim/1000:.6f},asetpts=PTS-STARTPTS," if trim > 0 else ""
        rate = rates[index]
        if layer.get('source_out_ms') is not None:
            durations.append(max(0, int(layer['source_out_ms'])-origin)/1000/rate)
        limit = (f"atrim=duration={max(0, int(layer['source_out_ms'])-origin)/1000:.6f},"
                 if layer.get('source_out_ms') is not None else "")
        lane_rate = 1. if joint_rate is not None else rate
        tail = (f"atrim=duration={max(0, int(layer['source_out_ms'])-origin)/1000/lane_rate:.6f},"
                if limit else "")
        transform = 'anull' if joint_rate is not None else transforms[index]
        pad = "apad=pad_dur=0.1," if limit and transform != 'anull' else ""
        if pad:
            tail = fit_samples(round(durations[-1]*sample_rate), sample_rate) + ','
        pad_duration = mix_duration * joint_rate + .1 if joint_rate is not None and mix_duration is not None else mix_duration
        from .audio_envelope import envelope_filter
        clip_rate = max(.01,float(layer.get('playback_rate') or 1.))
        envelope = envelope_filter(layer.get('audio_envelopes',()), origin_ms=layer.get('project_ms',0),
            clock_rate=lane_rate/clip_rate, channels=channels)
        lead = stream_lead_filter(layer.get('stream_start_ms', 0.), source_ms)
        filters.append(f"[{index}:a:{int(layer.get('stream_index',0))}]{head}{limit}asetpts=PTS-STARTPTS,{lead}{pad}{transform},{tail}"
                       f"{envelope}volume={1. if separate else gain_amplitude(layer.get('gain_db', 0.)):.9f},"
                       f"aresample={sample_rate},aformat=sample_fmts=flt:channel_layouts={channels}c,"
                       +(f"apad=whole_dur={pad_duration:.6f}" if (separate or joint_rate is not None) and pad_duration is not None else "apad=pad_dur=0.1")+f"[a{index}]")
    inputs = ''.join(f"[a{i}]" for i in range(len(layers)))
    finish = f",atrim=duration={max(durations):.6f}" if len(durations) == len(layers) else ""
    combine = f"amerge=inputs={len(layers)}" if separate else f"amix=inputs={len(layers)}:duration=longest:dropout_transition=0:normalize=0"
    shared_tempo = ',' + transforms[0] if joint_rate is not None else ''
    if joint_rate is not None and joint_rate != 1. and mix_duration is not None:
        finish = ',' + fit_samples(round(mix_duration*sample_rate), sample_rate)
    filters.append(f"{inputs}{combine}{shared_tempo}{finish}[mix]")
    return command + ["-filter_complex_threads", "1", "-filter_complex", ';'.join(filters),
                      "-map", "[mix]", "-vn", "-sn", "-dn", "-f", pcm_format,
                      "-ac", str(channels*len(layers) if separate else channels), "-ar", str(sample_rate), "pipe:1"]


def _preview_mix_input(ffmpeg, layers, transport_rate, spec, av_sync_map):
    from .transport_tempo import window_for
    origins = [_preview_mix_origin(layer, True, av_sync_map) for layer in layers]
    window = window_for(layers, spec, transport_rate, origins)
    # Counter the clip rate only in the dry decoder. This preserves the
    # authored envelope's project-time scale, including a fractional seek.
    decode_rate = 1. / float(layers[0].get('playback_rate', 1.)) if window else transport_rate
    command = build_audio_mix_command(
        ffmpeg, layers, transport_rate=decode_rate,
        sample_rate=spec.sample_rate, channels=spec.channels, pcm_format="f32le",
        separate=True, av_sync_map=av_sync_map,
    )
    return command, window


def trim_startup_pcm(
    payload: bytes, *, chunk_source_ms: float, requested_source_ms: float,
    effective_rate: float, bytes_per_second: int, bytes_per_frame: int,
) -> tuple[bytes, float]:
    """Discard decoded startup audio that is already behind the media clock."""
    source_ms_per_byte = max(0.125 ** 2, float(effective_rate)) * 1000.0 / max(1, int(bytes_per_second))
    trim_bytes = int(
        max(0.0, float(requested_source_ms) - float(chunk_source_ms)) / source_ms_per_byte
    )
    trim_bytes = min(len(payload), trim_bytes)
    frame_bytes = max(1, int(bytes_per_frame))
    trim_bytes -= trim_bytes % frame_bytes
    retained_source_ms = float(chunk_source_ms) + trim_bytes * source_ms_per_byte
    return payload[trim_bytes:], retained_source_ms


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
        self._dual_slot = None
        self._mix_gains = np.ones(1, dtype=np.float32)
        self._mix_previous = self._mix_gains.copy()
        self._raw_ratio = 1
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

    def configure_mix(self, ids, spec, gains):
        with self._condition:
            self._mix_spec = spec
            self._mix_ids = tuple(ids)
            self._dual_slot = None
            if len(ids) == 2 and os.environ.get('TWOBYTE_DUAL_CUT') == '1':
                from .dual_cut import Slot
                self._dual_slot = Slot.open()
            self._raw_ratio = len(ids)*4/spec.bytes_per_sample
            self._mix_gains = np.array(gains,dtype=np.float32)
            self._mix_previous = self._mix_gains.copy()
            self.publish_enabled = False
            meter = self.meter
            if meter is None or meter.sample_rate != spec.sample_rate or meter.channels != spec.channels:
                from .pcm_meter import PcmLoudnessMeter
                self.meter = PcmLoudnessMeter(spec.sample_rate, spec.channels)

    def quiesce_output(self) -> int:
        with self._condition:
            self.publish_enabled = False
            return self.consumed_bytes

    def set_gains(self, gains):
        with self._condition:
            values = [gains.get(key,1.) for key in self._mix_ids] if isinstance(gains, Mapping) else list(gains)
            if len(values) == len(self._mix_ids):
                self._mix_gains = np.array(values,dtype=np.float32)

    def _mix_output(self, payload, *, monitor=True):
        spec = self._mix_spec
        if spec is None:
            return payload
        values = np.frombuffer(payload,dtype='<f4').reshape(-1,len(self._mix_ids),spec.channels)
        frames = len(values)
        gains = self._mix_gains
        ramp = min(frames, max(1, round(spec.sample_rate*.005)))
        mixed = np.einsum('nlc,l->nc',values,gains)
        if not np.array_equal(gains,self._mix_previous):
            delta = np.linspace(1.,0.,ramp,dtype=np.float32)[:,None,None]
            mixed[:ramp] += (values[:ramp]*delta*(self._mix_previous-gains)[None,:,None]).sum(axis=1)
        if getattr(self, '_dual_slot', None) is not None:
            self._dual_slot.music(self, mixed, values, ramp)
        self._mix_previous = gains.copy()
        meter = getattr(self, 'meter', None)
        if monitor and meter is not None:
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

    def reset_stream(self) -> int:
        with self._condition:
            self._generation += 1
            self._dual_slot = None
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
                and self._size >= self._capacity_bytes*self._raw_ratio
                and not stop_event.is_set()
            ):
                self._condition.wait(0.05)
            if generation != self._generation or stop_event.is_set():
                return False
            if self.produced_bytes == 0 and source_start_ms is not None:
                self.stream_source_start_ms = max(0.0, float(source_start_ms))
            self._chunks.append(bytes(payload))
            self._size += len(payload)
            self.produced_bytes += round(len(payload)/self._raw_ratio)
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
        self.readyRead.emit()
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
            slot = self._dual_slot
            if slot is not None:
                maxlen = slot.limit(self, maxlen)
                if maxlen < output_frame:
                    return b''
            wanted = int((max(0,int(maxlen))//output_frame)*output_frame*self._raw_ratio)
            if wanted <= 0 or not self._chunks:
                self.last_read_bytes = 0
                self.empty_reads += 1
                if wanted > 0 and not self.end_of_stream and self.produced_bytes > 0 and not self._starved:
                    self.starvation_episodes += 1
                    self._starved = True
                return b""
            self._starved = False
            mix_started = time.perf_counter()
            result = bytearray()
            while self._chunks and len(result) < wanted:
                chunk = self._chunks.popleft()
                take = min(len(chunk), wanted - len(result))
                result.extend(chunk[:take])
                if take < len(chunk):
                    self._chunks.appendleft(chunk[take:])
                self._size -= take
            self._condition.notify_all()
            raw = bytes(result)
            if slot is not None:
                before_mix = slot.word.value
                previous = self._mix_previous
            payload = self._mix_output(raw)
            if slot is not None:
                # The other process can publish W during metering or sample
                # conversion. Rebuild once from the original lanes and ramp.
                # A fixed bed keeps its length, so byte trimming alone cannot
                # withdraw the retired source samples.
                if slot.word.value != before_mix:
                    self._mix_previous = previous
                    payload = self._mix_output(raw, monitor=False)
                payload = payload[:slot.limit(self, len(payload))]
            self.consumed_bytes += len(payload)
            self.last_read_bytes = len(payload)
            if payload:
                self.read_nonempty_calls += 1
            self.consumed_rms = _pcm_rms(payload, self._sample_format)
            self.mix_cost_ms.append((time.perf_counter()-mix_started)*1000)
            return payload

    def writeData(self, _data: bytes) -> int:
        return -1

    def isSequential(self) -> bool:
        return True

    def decoded_bytes(self) -> int:
        """The decoder can fill the next generation before the sink can read it."""
        with self._condition:
            return round(self._size/self._raw_ratio)

    def bytesAvailable(self) -> int:
        # Qt may replay its last output block if we announce bytes and readData
        # returns nothing. This device is unbuffered, so the ring owns all PCM.
        with self._condition:
            size = round(self._size/self._raw_ratio) if self.publish_enabled else 0
            return self._dual_slot.limit(self, size) if self._dual_slot is not None else size


def wait_for_video_sample(*,held,limited,drift,previous,rate,ready,paused,restart):
    """Hold the existing buffered samples, never seek backwards to replay audio."""
    if restart or paused or not ready:
        return False
    if held:
        return drift < -20*rate
    return bool(limited and drift < -70*rate and previous is not None and previous < -70*rate)


class _AudioEngineWorker(QObject):
    telemetry = Signal(object)
    meter = Signal(object)
    synchronize_complete = Signal()
    shutdown_complete = Signal()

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
        self._sink_held = self._ran_dry = False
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

    def _hold_sink(self) -> None:
        self.sink.suspend()
        self._sink_held = True

    def _pause_sink(self, momentary) -> None:
        """``momentary``: the film stands only until an edit or a seek is ready.

        Publication has already stopped. Let the native queue finish now:
        suspending WASAPI saves its tail until a later edit wakes the sink.
        A plain pause keeps the ring cursor, so resume reads the very next
        sample. Only a temporary video lead must hold the hardware queue.
        """
        if self._paused:
            if self._sink_held:
                self._run_sink()
            if momentary:
                self._ran_dry = True
        elif not self._sink_held:
            self._hold_sink()

    def _run_sink(self) -> None:
        self.sink.resume()
        self._sink_held = False

    def _quiesce_output(self) -> None:
        if self.device is None or self.sink is None or not self._output_resident:
            return
        submitted = self.device.quiesce_output()
        if self._sink_started:
            self.sink.setVolume(0.0)
            self._retire_until_us = self._processed_origin_us + round(
                submitted * 1_000_000 / self._output_spec.bytes_per_second)
            self._flush_deadline = time.monotonic() + 0.16
            # A held output has to run out: reset() while it is held may never return, and reset() right after it
            # was let go ended the whole process several times a minute (2026-12-26). See _pause_sink.
            self._run_sink()
        self._sink_started = False

    def _retry_hot_flush(self) -> None:
        self._flush_poll_pending = False
        self._audio_data_available()

    def _retiring_output(self) -> bool:
        if self._output_resident and self.sink.processedUSecs() < self._retire_until_us:
            if time.monotonic() < self._flush_deadline:
                if not self._flush_poll_pending:
                    self._flush_poll_pending = True
                    QTimer.singleShot(4, self, self._retry_hot_flush)
                return True
            # Qt can stop counting when the read device goes idle, short
            # of the submitted byte count. Reset/start on a live WASAPI
            # callback can abort the process. Keep the existing stream and
            # wake it via readyRead below. Only a stopped sink needs start.
            if self.sink.state().name == 'StoppedState':
                self._output_resident = False
        self._retire_until_us = 0
        return False

    def _publish_stream(self) -> bool:
        if self._retiring_output():
            return False
        self._processed_origin_us = self.sink.processedUSecs() if self._output_resident else 0
        self.sink.setVolume(self._requested_volume)
        self.device.publish_enabled = True
        if self._output_resident:
            self.device.readyRead.emit()
            self._run_sink()
        else:
            self.sink.start(self.device)
            self._output_resident, self._sink_held = True, False
        self._sink_started = True
        return True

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
            "ring_available": device.decoded_bytes() if device is not None else 0,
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
            # Poll even before Play. A new ring can be full while the native
            # endpoint is still retiring the previous muted generation.
            self._retiring_output()
            self._emit("BUFFERED")
        if (self.sink is None or device is None or not has_pcm or self._paused or not self._active
                or getattr(self,'_waiting_video',False)):
            return
        if not self._sink_started:
            spec = self._output_spec
            prebuffer_bytes = round(
                (spec.bytes_per_second if spec is not None else BYTES_PER_SECOND) * PREBUFFER_SECONDS
            )
            available = device.decoded_bytes()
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
                ring_available=device.decoded_bytes(),
            )
        else:
            device.publish_enabled = True
            self._run_sink()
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
        hold_transition=(getattr(self,'_last_state',None)=='VIDEO_WAIT')!=(state=='VIDEO_WAIT')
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
        payload = {
            "state": str(state),
            "transport_generation": self._transport_generation,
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
            "buffer_bytes": device.decoded_bytes() if device is not None else 0,
            "decoded_bytes": int(device.produced_bytes) if device is not None else 0,
            "sink_consumed_bytes": int(device.consumed_bytes) if device is not None else 0,
            "processed_us": self._generation_processed_us(),
            "retiring_output": bool(self._output_resident and self._retire_until_us),
            "device_endpoint_generation": self._endpoint_generation,
            "last_pcm_write_monotonic": device.last_pcm_write_at if device is not None else 0.,
            "sink_error": self.sink.error().name if self.sink is not None else None,
            "sink_state": self.sink.state().name if self.sink is not None else None,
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
        slot = getattr(device, '_dual_slot', None)
        if slot is not None:
            payload['dual_cut_token'] = slot.token
        if getattr(self, "_edl_pause_id", None) is not None:
            payload["edl_pause_id"] = self._edl_pause_id
            payload["device_checked_at"] = self._last_device_check
        if (not hold_transition and state in _HOT_TELEMETRY_STATES and state in self._emit_states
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
                process.terminate()
                process.wait(timeout=0.35)
            except (OSError, subprocess.TimeoutExpired):
                try:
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

    def _av_lane_specs(self, *, with_tempo=False):
        """Dry lanes may change rate only when the caller installs a stretch reader.

        Leave pitch effects, envelopes, delayed streams, gappy recordings and
        unsupported layouts on their existing FFmpeg paths.
        """
        spec = self._output_spec
        if pitch_key(getattr(self, '_clip_effects', None)) or any(
                pitch_key(item.get('effects')) for item in self._mix_layers):
            return None  # PyAV's dry 1x path would discard a pitch-only edit.
        if spec is None or os.environ.get('TWOBYTEASR_AUDIO_PYAV') == '0':
            return None
        from .av_audio_decoder import output_layout, pyav_available
        if output_layout(spec.channels) is None or not pyav_available():
            return None
        if self._av_sync_map is not None and not self._av_sync_map.is_identity:
            return None
        from .audio_envelope import envelope_filter
        if len(self._mix_layers) > 1:
            layers = []
            for item in self._mix_layers:
                clip_rate = max(.01, float(item.get('playback_rate') or 1.))
                rate = clip_rate * self._transport_rate
                origin = _preview_mix_origin(item, True, self._av_sync_map)
                layers.append((item.get('source_path'), origin, rate, item.get('source_out_ms'),
                               item.get('stream_index', 0), item.get('decode_source'), item.get('stream_start_ms', 0.),
                               envelope_filter(item.get('audio_envelopes', ()), origin_ms=item.get('project_ms', 0),
                                               clock_rate=rate / clip_rate, channels=spec.channels)))
        else:
            origin = getattr(self, '_exact_audio_origin', self._source_start_ms)
            layers = [(self._source_path, origin, self._effective_rate, self._source_out_ms,
                       getattr(self, '_stream_index', 0), getattr(self, '_decode_source', None),
                       getattr(self, '_stream_start_ms', 0.),
                       envelope_filter(getattr(self, '_audio_envelopes', ()), origin_ms=getattr(self, '_project_start_ms', 0),
                                       clock_rate=self._transport_rate, channels=spec.channels))]
        lanes = []
        for source, source_ms, rate, source_out_ms, stream_index, decode_source, stream_start_ms, envelope in layers:
            # The AV lane seeks in whole ms. Start just before the requested
            # position, then consume the remainder in decoded sample frames.
            exact = source_ms
            source_ms = max(0, int(source_ms or 0))
            stretch = abs(float(rate) - 1.) > 1e-6 and not getattr(self, '_project_pcm', False)
            if (not source or envelope or stream_lead_filter(stream_start_ms, source_ms)
                    or (stretch and (not with_tempo or not .1 <= rate <= 8.))):
                return None
            path, seek_ms, stream_index = _decode_input(source, source_ms, int(stream_index or 0), decode_source)
            if str(path) in self._av_rejected:
                return None
            lanes.append(dict(
                path=str(path), stream_index=int(stream_index), source_ms=source_ms,
                seek_ms=int(seek_ms) if source_ms >= 250 else None,
                duration_ms=None if source_out_ms is None else max(0, int(source_out_ms) - source_ms),
                **({'stream_start_ms': float(stream_start_ms)} if stream_start_ms else {}),
                **({'tempo': rate} if stretch else {})))
            if exact != source_ms and source_out_ms is not None:
                lanes[-1]['keep_frames'] = round(max(0, source_out_ms - exact) * spec.sample_rate / 1000.)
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
                    project_pcm = ProjectPcm(item['path'], cache, spec, item['source_ms'], self._source_out_ms)
                    lanes.append(project_pcm if abs(self._effective_rate-1.) < 1e-6
                                 else TempoPcm(project_pcm, self._effective_rate, self._stop_event))
                    continue
                source = cache.acquire(item['path'], item['stream_index'])
                sources.append(source)
                lanes.append(AvLane(source, source_ms=item['source_ms'], seek_ms=item['seek_ms'],
                                    duration_ms=item['duration_ms'], sample_rate=spec.sample_rate, channels=spec.channels,
                                    stream_start_ms=item.get('stream_start_ms', 0.)))
                if 'keep_frames' in item:
                    skip = lanes[-1].remaining - item['keep_frames']
                    if skip > 0 and len(lanes[-1].read(skip)) != skip:
                        raise ValueError('PCM unavailable at fractional edit')
            if any('tempo' in item for item in specs):
                from .project_pcm import TempoPcm
                # A coextensive group uses one batch of FFTs. The channels
                # stay discrete through the feeder for live gains and solos.
                stamps = {(s.get('tempo'), s['duration_ms'], s.get('keep_frames')) for s in specs}
                if len(stamps) == 1 and len(lanes) * spec.channels <= 64:
                    lanes = [TempoPcm(lanes[0], specs[0]['tempo'], self._stop_event,
                                      companions=lanes[1:])]
                else:
                    lanes = [TempoPcm(lane, s['tempo'], self._stop_event) if 'tempo' in s else lane
                             for lane, s in zip(lanes, specs)]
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
                if self.process is handle and generation == device._generation and not stop_event.is_set():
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
        self.device.configure_mix([x.get('audio_track_id') or x.get('track_id','') for x in inputs],
            self._output_spec, [gain_amplitude(x.get('gain_db',0.)) for x in inputs])
        self._ring_generation = generation
        self._source_path = str(source_path)
        self._source_generation += 1
        self._source_start_ms = max(0, int(source_ms))
        self._decoder_command_start_ms = self._source_start_ms
        self._startup_requested_source_ms = self._source_start_ms
        self._requested_source_ms = self._source_start_ms
        self._effective_rate = _checked_product(effective_rate, self._transport_rate)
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
        specs = self._av_lane_specs(with_tempo=True)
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
        from .transport_tempo import window_for
        single = dict(source_ms=self._source_start_ms, source_out_ms=self._source_out_ms,
                      playback_rate=self._effective_rate / self._transport_rate,
                      effects=getattr(self, '_clip_effects', None))
        tempo_window = window_for([single], self._output_spec, self._transport_rate)
        decode_transport = 1. / single['playback_rate'] if tempo_window else self._transport_rate
        command = build_audio_decode_command(
            self.ffmpeg_path,
            self._source_path,
            source_ms=self._source_start_ms,
            rate=1. if tempo_window else self._effective_rate,
            sample_rate=self._output_spec.sample_rate if self._output_spec is not None else SAMPLE_RATE,
            channels=self._output_spec.channels if self._output_spec is not None else CHANNELS,
            pcm_format="f32le",
            gain_db=0., source_out_ms=self._source_out_ms,
            av_sync_map=self._av_sync_map,
            audio_envelopes=getattr(self,'_audio_envelopes',()), project_ms=getattr(self,'_project_start_ms',0),
            transport_rate=decode_transport, stream_index=getattr(self,'_stream_index',0),
            stream_start_ms=getattr(self, '_stream_start_ms', 0.),
            decode_source=getattr(self, '_decode_source', None),
            effects=getattr(self, '_clip_effects', None),
        )
        self._decode_input_path = command[command.index('-i') + 1] if '-i' in command else self._source_path
        sub_ms = getattr(self, '_sub_ms_layer', None)
        from .tempo_pipes import ClockedPipes, grouped
        groups = grouped(self._mix_layers, self._transport_rate, self._output_spec)
        if groups:
            plans = [(rows, *_preview_mix_input(
                self.ffmpeg_path, [self._mix_layers[i] for i in rows], self._transport_rate,
                self._output_spec, self._av_sync_map)) for rows in groups]
            command = plans[0][1]
            tempo_window = None  # each reader owns its own window
        elif len(self._mix_layers) > 1 or sub_ms is not None:
            inputs = self._mix_layers if len(self._mix_layers) > 1 else (sub_ms,)
            command, tempo_window = _preview_mix_input(
                self.ffmpeg_path, inputs, self._transport_rate,
                self._output_spec, self._av_sync_map,
            )
        self._decoder_command = list(command)
        from ..system.processes import popen_hidden_subprocess
        def launch(args):
            return popen_hidden_subprocess(
                args, purpose='Studio audio PCM decoder', stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.process = (ClockedPipes(plans, launch, self._output_spec.channels, self._stop_event)
                            if groups else launch(command))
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
            if groups:
                message = process.diagnostics()
            else:
                from .audio_diagnostics import AudioStderr
                collector = AudioStderr()
                collector.drain(process.stderr)
                message = collector.text()
            if self.process is process and not stop_event.is_set() and message:
                self._decoder_error = message
        stderr_reader = threading.Thread(target=errors, name='studio-audio-errors', daemon=True)
        stderr_reader.start()

        def feed() -> None:
            stream = process.stdout
            if stream is None:
                return
            if tempo_window is not None:
                from .transport_tempo import TransportReader
                stream = TransportReader(stream, tempo_window, stop_event)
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
                        len(payload) * self._effective_rate * 1000.0 /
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
                            effective_rate=self._effective_rate,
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
            except (OSError, RuntimeError, ValueError):
                if self.process is process and generation == device._generation and not stop_event.is_set():
                    self._decoder_error = "stream_read_or_append"
                    self._decoder_returncode = process.poll()
                    self._trace_decoder("AUDIO_DECODER_ERROR", error=self._decoder_error)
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
    def synchronize(self, payload: object) -> None:
        handled_at = time.perf_counter()
        try:
            request = dict(payload) if isinstance(payload, Mapping) else {}
            request_generation = int(request.get("session_generation") or 0)
            if request_generation < self._session_generation:
                return
            map_payload = request.get("av_sync_map")
            if map_payload:
                from .avsync import AVSyncMap
                try:
                    self._av_sync_map = AVSyncMap.from_dict(map_payload)
                except (ValueError, KeyError, TypeError):
                    self._av_sync_map = None
            else:
                self._av_sync_map = None
            new_session = request_generation != self._session_generation
            if request.get("drain"):
                self._begin_drain()
                return
            if self._drain_timer is not None:
                self._drain_timer.stop()
            self._session_generation = request_generation
            self._edl_pause_id = request.get("edl_pause_id")
            transport_generation = request.get('transport_generation')
            discontinuity = new_session or (
                transport_generation is not None and transport_generation != self._transport_generation)
            self._transport_generation = transport_generation
            if new_session:
                # Coalescing may replace the silent unload with the next
                # project's first audible request. Retire both cases here.
                self._quiesce_output()
                self._stop_decoder()
                if self._av_cache is not None:
                    self._av_cache.close_all()
                    self._av_cache = None
                self._av_rejected.clear()
                self._rejected_seek_copies.clear()
                self._decode_recoveries.clear()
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
            mix_identity = tuple((item.get("track_id"), item.get("audio_track_id"), _decoder_owner(item),
                                  item.get("source_out_ms"), repr(item.get("audio_envelopes",())))
                                 for item in mix_layers)
            discontinuity = discontinuity or mix_identity != self._mix_identity
            self._mix_layers, self._mix_identity = mix_layers, mix_identity
            self._transport_rate = float(request.get("transport_rate") or 1.)
            self._project_pcm = bool(request.get('project_pcm'))
            effects = request.get('effects')
            discontinuity = discontinuity or pitch_key(effects) != pitch_key(getattr(self, '_clip_effects', None))
            self._clip_effects = effects
            self._audio_envelopes = request.get('audio_envelopes',())
            self._project_start_ms = request.get('project_ms',0)
            stream = int(request.get('stream_index', 0)), float(request.get('stream_start_ms') or 0.)
            discontinuity = discontinuity or stream != (
                getattr(self, '_stream_index', 0), getattr(self, '_stream_start_ms', 0.))
            self._stream_index, self._stream_start_ms = stream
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
            if self.device is not None:
                from ..timeline.studio_track_gain import gain_amplitude
                inputs = mix_layers or (request,)
                self.device.set_gains([gain_amplitude(x.get('gain_db',0.)) for x in inputs])
            source_path = str(request.get("source_path") or "")
            audible = bool(request.get("audible", False) and source_path)
            was_waiting=getattr(self,'_waiting_video',False)
            self._waiting_video=False
            was_paused = self._paused
            self._paused = bool(request.get("paused", True))
            # The sound went on for a moment after the film stood: it cannot go on from there.
            discontinuity = discontinuity or self._ran_dry and not self._paused
            self._ran_dry = self._ran_dry and not discontinuity
            if self.device is not None:
                self.device.publish_enabled = audible and not discontinuity and not self._paused and self._sink_started
            if not audible:
                self._active = False
                self._paused = True
                if not new_session:
                    self._quiesce_output()
                    self._stop_decoder()
                    if self._av_cache is not None:
                        self._av_cache.close_expired()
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
            effective_rate = checked_rate(request.get('clip_rate', 1.)) * checked_rate(self._transport_rate)
            self._active = True
            now=time.monotonic()
            if self.sink is not None and now-self._last_device_check > _DEVICE_CHECK_INTERVAL_S:
                self._last_device_check=now
                output=QMediaDevices.defaultAudioOutput()
                failed=self.sink.error().name in {'IOError','FatalError','OpenError'}
                changed=bytes(output.id())!=self._output_device_id
                if failed or changed:
                    # Recreate only the failed audio endpoint, never video lanes.
                    self._stop_decoder();self.sink.stop();self.sink.deleteLater()
                    if self.device is not None:self.device.close();self.device.deleteLater()
                    self.sink=self.device=None;self._sink_started=False
                    self._output_resident = self._sink_held = self._ran_dry = False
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
            self._waiting_video=wait_for_video_sample(
                held=was_waiting and request.get('decoder_clock',False),
                limited=request.get('video_limited',False),drift=self._drift_ms,
                previous=self._previous_drift_ms,rate=effective_rate,ready=decoder_ready,
                paused=self._paused,restart=restart)
            if self._waiting_video!=was_waiting:
                self._trace_decoder('AUDIO_DECODER_LEAD_HOLD',held=self._waiting_video,drift_ms=self._drift_ms)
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
                self._exact_audio_origin = source_ms
                self._sub_ms_layer = None
                if len(self._mix_layers) <= 1:
                    exact = _preview_mix_origin(request, True, self._av_sync_map)
                    if 0 < abs(exact - source_ms) <= .5:
                        self._exact_audio_origin = exact
                        self._sub_ms_layer = request
                self._start_decoder(source_path, source_ms, effective_rate)
                if self._output_setup_failure or self._last_state == 'PROJECT_PCM_REFUSED':
                    return  # the failure was emitted; never overwrite it with PAUSED/SYNCED
            if self.sink is not None and self._sink_started:
                if self.device is not None:
                    self.device.publish_enabled = not (self._paused or self._waiting_video)
                if self._paused or self._waiting_video:
                    self._pause_sink(not was_paused and request.get('momentary', False))
                else:
                    self._run_sink()
            elif not self._paused:
                self._audio_data_available()
            self._emit("PAUSED" if self._paused else "VIDEO_WAIT" if self._waiting_video else "SYNCED")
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
            self.synchronize_complete.emit()

    @Slot()
    def _begin_drain(self) -> None:
        if self.sink is None or self.device is None or not self._active:
            return
        self._paused = False
        if getattr(self,'_waiting_video',False):
            self._waiting_video=False
            if self._sink_started:
                self.device.publish_enabled=True
                self._run_sink()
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
        if self._decoder_eof and self.device.decoded_bytes() == 0 and self._drain_empty_deadline is None:
            submitted_ms = self.device.consumed_bytes * 1000 / spec.bytes_per_second
            remaining_ms = max(0., submitted_ms-self._generation_processed_us()/1000.)
            remaining_ms += self.sink.bufferSize() * 1000 / spec.bytes_per_second + 30
            self._drain_empty_deadline = now + remaining_ms/1000.
        if (self._drain_empty_deadline is not None and now >= self._drain_empty_deadline) or now-self._drain_started_at > 2:
            self._drain_timer.stop()
            self._hold_sink()
            self._paused = True
            self._active = False
            self._emit("DRAINED")

    @Slot()
    def shutdown(self) -> None:
        if self._drain_timer is not None:
            self._drain_timer.stop()
        self._emit("SHUTDOWN_BEGIN")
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


def _confirmed_edl_pause(engine, request):
    """An ACK alone may belong to a cancelled command. Match the endpoint's PCM too."""
    if (not request.get("edl_pause_id") or not request.get("audible")
            or engine._sync_inflight or engine._pending_sync is not None or engine._shutdown_requested):
        return False
    worker, state = engine._worker, engine._telemetry
    return (state.get("state") in {"PAUSED", "BUFFERED"} and state.get("paused") is True
            and state.get("edl_pause_id") == request["edl_pause_id"] == engine._edl_pause_id
            and state.get("requested_source_ms") == request.get("source_ms")
            and state.get("endpoint_alive") and not getattr(worker, "_broken", False)
            and not getattr(worker, "_ack_pending", False)
            and request["control_epoch"] == getattr(worker, "_control_epoch", 0)
            and state.get("decoder_returncode") in (None, 0)
            and not state.get("decoder_error") and not state.get("decoder_eof") and not state.get("no_audio_stream")
            and 0 <= time.monotonic() - state.get("device_checked_at", 0.) < _DEVICE_CHECK_INTERVAL_S
            and engine.ready_for_playback())


class StudioAudioEngine(QObject):
    """GUI facade; the Project PlaybackClock remains the only time owner."""

    _released_video_wait = None         # see SubtitleStudioPage: a name Qt does not know is slow to ask for
    _sync_call = Signal(object)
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
        self._dual_cut = None
        self._sync_inflight = False
        self._pending_sync: dict[str, Any] | None = None
        self._last_transition: tuple[bool, tuple] | None = None
        self._last_source_request = None
        self._av_sync_map_payload = None
        # 7c4fb89 只在 set_av_sync_map 里初始化这组状态：synchronize
        # 先到（未设置过映射的工程）就 AttributeError。__init__ 兜底。
        self._draining = False
        self._request_generation = 0
        self._edl_pause_id = 0
        self._last_payload: dict[str, Any] = {}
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
                expected=getattr(self,'_last_payload',{}).get('transport_generation')
                actual=payload.get('transport_generation')
                if expected is not None and actual is not None and tuple(expected)!=tuple(actual):return
                full_cut = (not payload.get('telemetry_partial') and
                            (payload.get('dual_cut_token') or getattr(self, '_dual_cut', None)
                             or getattr(self, '_music_watch', None)))
                payload = self._telemetry = merge_telemetry(self._telemetry, payload)
                if full_cut:
                    from .dual_cut import observe
                    observe(self, payload)
                signature=(generation,tuple(payload.get('transport_generation') or ()),
                    payload.get('endpoint_generation'),payload.get('state'),
                    payload.get('retiring_output'),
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
        if audible:
            transport_rate = checked_rate(transport_rate)
            for item in payload.get('mix_layers') or (payload,):
                checked_rate(item.get('playback_rate', 1.))
        effective_rate = float(payload.get('playback_rate') or 1.) * float(transport_rate)
        previous = self._last_source_request
        if previous is not None:
            prev_identity, prev_target, prev_at, prev_paused, prev_rate = previous
            expected = prev_target + (0. if prev_paused else (now-prev_at)*1000*prev_rate)
            # Explicit PlaybackClock generations identify seeks. A GUI timer
            # arriving late at 4x is not a seek and must not reset PCM.
            if (identity != prev_identity and not (
                    not paused and effective_rate == 1 and self._last_payload
                    and getattr(self, '_retaining_live_pcm', None) is self._last_payload
                    and can_keep_live_pcm(self._last_payload, payload))):
                self._request_generation += 1
        self._last_source_request = (identity, target, now, bool(paused), effective_rate)
        owner = self.parent()
        clock = getattr(getattr(owner, 'video', None), '_playback_clock', None)
        if (not paused and getattr(clock,'_video_ceiling',None) is not None
                and not getattr(owner.video,'_external_clock_active',lambda:False)()):
            payload['decoder_clock']=True
            payload['video_limited']=clock.waiting_for_video
        # Clip changes and source discontinuities can precede the optimistic
        # clock seek by one UI callback. Carry both epochs, persistently, so
        # coalescing and source remaps cannot keep old queued PCM alive.
        payload['transport_generation'] = (int(clock.generation) if clock is not None else 0, self._request_generation)
        # EOF release is a transport state. A normal tick may replace a
        # coalesced pending packet before the audio worker acknowledges it.
        release=getattr(self,'_released_video_wait',None)
        if release is not None:
            if (not paused and audible and not payload.get('mix_layers') and
                    release==(self._session_generation,payload['transport_generation'],
                              str(payload.get('source_path') or ''),round(effective_rate,3))):
                payload.update(decoder_clock=False,video_limited=False)
            else:
                self._released_video_wait=None
        payload.update({
            "audible": bool(audible),
            "paused": bool(paused),
            "momentary": bool(paused and getattr(getattr(owner, 'video', None), 'playback_intended', False) is True),
            "transport_rate": float(transport_rate),
            "clip_rate": float(payload.get("playback_rate") or 1.0),
            "volume": max(0.0, min(1.0, float(volume))),
            "session_generation": self._session_generation,
        })
        if self._shutdown_requested:
            return
        payload['control_epoch'] = getattr(getattr(self, '_worker', None), '_control_epoch', 0)
        # Preparing playback re-submits the paused EDL composition. Reuse an
        # identical acknowledged request only until the next device check.
        # A different edit list owns a new file even for the same source.
        if paused and payload.get("project_pcm") and not payload.get("mix_layers") and not payload.get("av_sync_map"):
            previous_payload = self._last_payload.copy()
            previous_payload.pop("submitted_monotonic", None)
            previous_payload.pop("edl_pause_id", None)
            previous_payload["momentary"] = payload["momentary"]    # the output stands already
            if previous_payload == payload and _confirmed_edl_pause(self, self._last_payload):
                return
        payload["submitted_monotonic"] = time.monotonic()
        self._last_payload = payload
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
        self._last_payload = {}
        if getattr(self, '_music_watch', None):
            from .dual_cut import detach
            detach(self)
        self._dual_cut = None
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

    def release_video_wait(self, *, generation, source, rate):
        """Ask the PCM owner to continue its own buffer. No synthetic clock ACK."""
        from .owned_audio_tail import owned_audio_sample
        request=self._last_payload
        if self._shutdown_requested or not owned_audio_sample(
                self.clock_observation(),request,generation=generation,source=source,rate=rate,
                paused=False,session=self._session_generation,waiting=True):
            return False
        key=(self._session_generation,tuple(request['transport_generation']),
             str(request.get('source_path') or ''),round(rate,3))
        now=time.monotonic()
        if getattr(self,'_released_video_wait',None)==key:
            if now-self._released_video_at>2.:
                raise RuntimeError('音频设备未确认恢复，已暂停以保留片尾')
            return True
        self._released_video_wait=key
        self._released_video_at=now
        self._pending_sync=self._last_payload=dict(request,decoder_clock=False,
                                                    video_limited=False,submitted_monotonic=now)
        self._flush_sync()
        return True

    @measured('audio_endpoint_dispatch')
    def _flush_sync(self) -> None:
        if getattr(self, '_dual_cut', None) is not None:
            from .dual_cut import confirm
            confirm(self)
        if self._sync_inflight or self._pending_sync is None or self._shutdown_requested:
            return
        payload = self._pending_sync
        self._pending_sync = None
        self._sync_inflight = True
        self._sync_sent_at = time.perf_counter()
        self._sync_sent_paused = bool(payload.get("paused", True))
        if self._sync_sent_paused and payload.get("project_pcm"):
            # Assigned at dispatch so a retry or coalesced seek cannot reuse
            # telemetry from an earlier command, even within one clock tick.
            self._edl_pause_id += 1
            payload["edl_pause_id"] = self._edl_pause_id
        self._sync_call.emit(payload)

    @Slot()
    def _synchronize_complete(self) -> None:
        was_inflight = self._sync_inflight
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
        # The endpoint sends its telemetry before the control ACK. That first
        # notification still sees control_pending. Wake the same readiness
        # checks on ACK instead of waiting for the next buffered-play tick.
        if (was_inflight and self._last_payload.get("project_pcm")
                and getattr(getattr(self.parent(), "video", None), "_buffered_play_pending", False)
                and _confirmed_edl_pause(self, self._last_payload)):
            self.telemetry_changed.emit(dict(self._telemetry))
        elif (was_inflight and self._last_payload.get("paused") and not self._sync_inflight
              and getattr(getattr(self.parent(), "video", None), "_seek_hold_active", False)
              and self.ready_for_playback()):
            # PCM telemetry often arrives just before its control ACK. The
            # live seek gate must also see the transition out of control_pending.
            self.telemetry_changed.emit(dict(self._telemetry))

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
            if getattr(self, '_music_watch', None):
                from .dual_cut import detach
                detach(self)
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


if os.environ.get("TWOBYTEASR_NATIVE_PLAYBACK") == "1" or os.environ.get("TWOBYTEASR_MEDIA_RUNTIME") == "1":
    from .native_audio import audio_type
    StudioAudioEngine = audio_type(StudioAudioEngine)
