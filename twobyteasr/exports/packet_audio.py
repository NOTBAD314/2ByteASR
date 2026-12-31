"""Native continuous AAC for adjacent edits, without a silent prefix per input."""
from pathlib import Path


def consecutive_audio(ffmpeg, job, graph, cancelled):
    """Only a one-to-one sequence of 48 kHz lanes qualifies.

    Each trim uses source PTS with a short seek preroll. Keep a discontinuity
    as silence, then bound each section by an integer number of samples.
    Other layouts still use Studio's envelope, offset and mixing engine.
    """
    from math import isclose
    from ..timeline.studio_track_gain import gain_amplitude
    from .precise_export import probe_streams
    from .export_validation import _check_cancelled
    from ..playback.audio_engine import SEEK_PREROLL_MS
    rows = sorted(graph['audio_mix'], key=lambda r: r['timeline_in_ms'])
    if not 1 <= len(rows) <= 24 or job.settings.audio_sample_rate not in (0, 48000):
        return None
    start = round((job.start_seconds or 0) * 1000)
    end = start + round(job.duration_seconds * 1000)
    cursor = start
    layout = None
    inputs, filters, labels, metadata = [], [], [], {}
    for i, row in enumerate(rows, 1):
        _check_cancelled(cancelled)
        a, b = max(start, row['timeline_in_ms']), min(end, row['timeline_out_ms'])
        path = Path(row['source_path'])
        if (cursor != a or b <= a or row.get('audio_envelopes') or row['playback_rate'] != 1
                or 'playbackPitchV1' in row or row.get('stream_start_ms')
                or path.suffix.lower() != '.mp4'):
            return None
        if path not in metadata:
            streams, _, _ = probe_streams(ffmpeg, path, cancelled)
            metadata[path] = [s for s in streams if s['codec_type'] == 'audio']
        index = int(row.get('stream_index', 0))
        if not 0 <= index < len(metadata[path]):
            return None
        stream = metadata[path][index]
        layout = layout or stream.get('channel_layout')
        first = row['source_in_ms'] + a - row['timeline_in_ms']
        if (stream['codec_name'] != 'aac' or layout not in ('stereo', 'mono')
                or stream.get('channel_layout') != layout
                or stream.get('sample_rate') != '48000' or float(stream['start_time'])
                or first < 0 or first+b-a > float(stream.get('duration') or 0)*1000 + 32):
            return None
        pre = min(first, SEEK_PREROLL_MS)
        if first > pre:
            inputs.extend(['-ss', f'{(first-pre)/1000:.3f}'])
        inputs.extend(['-vn', '-sn', '-dn', '-t', f'{(pre+b-a)/1000:.3f}', '-i', str(path)])
        size = (b-a)*48
        # End the source trim at b. Silence belongs to the timeline, not
        # to the next source, including gaps smaller than a video frame.
        following = rows[i]['timeline_in_ms'] if i < len(rows) else b
        if not b <= following <= min(end, b+100):
            return None
        padded = (following-a)*48
        gain = gain_amplitude(row['gain_db'])*gain_amplitude(row.get('project_gain_db', 0))
        volume = '' if isclose(gain, 1., rel_tol=1.e-14) else f'volume={gain:.12f},'
        label = f'[section{i}]'
        filters.append(f'[{i}:a:{index}]aresample=48000:async=1:first_pts=0:min_hard_comp=0.001,'
                       f'atrim=start_sample={pre*48}:end_sample={pre*48+size},asetpts=N/SR/TB,'
                       f'{volume}apad=whole_len={padded}{label}')
        labels.append(label)
        cursor = following
    if cursor != end:
        return None
    if len(labels) == 1:
        return inputs, filters, labels[0]
    filters.append(''.join(labels)+f'concat=n={len(labels)}:v=0:a=1,asetpts=N/SR/TB[audio]')
    return inputs, filters, '[audio]'
