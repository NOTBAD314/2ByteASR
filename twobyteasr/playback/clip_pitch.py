"""Clip-local pitch for the Studio/FFmpeg audio graph. No Qt, I/O or project mutation.

The public filter transforms an unbounded stream. Callers with a finite
selection trim the input first, provide a short flush tail when processing,
then use fit_samples on the project clock. Do not apply monitor speed to
the clip's pitch setting.
"""
from collections.abc import Mapping
import math


KEY = 'playbackPitchV1'


def checked_rate(rate):
    if isinstance(rate, bool):
        raise ValueError('播放速度需介于 0.125 和 8 倍')
    try:
        number = float(rate)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('无效播放速度') from exc
    if not .125 <= number <= 8.:
        raise ValueError('播放速度需介于 0.125 和 8 倍')
    return number


def effective_rate(value, transport_rate):
    """Validate monitor and clip individually, including a product outside the edit range."""
    monitor = checked_rate(transport_rate)
    if isinstance(value, bool):
        raise ValueError('无效的播放速度')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('无效的播放速度') from exc
    checked_rate(number / monitor)
    return number


def pitch_key(effects):
    """Immutable identity for decoder reuse, independent of picture effects."""
    if effects is None:
        return None
    if not isinstance(effects, Mapping):
        raise ValueError('无效的片段效果')
    if KEY not in effects:
        return None
    row = effects[KEY]
    if not isinstance(row, Mapping):
        raise ValueError('无效的 playbackPitchV1')
    mode, cents, formant = row.get('mode'), row.get('cents', 0), row.get('formant', False)
    if mode not in ('preserve', 'natural', 'custom') or type(formant) is not bool:
        raise ValueError('不支持的音高模式或共振峰设置')
    if type(cents) is not int or not -1200 <= cents <= 1200:
        raise ValueError('音高须为 −1200 至 1200 的整数音分')
    if cents and mode != 'custom':
        raise ValueError('非零音分需要 custom 模式')
    if mode == 'preserve' and not formant:
        return None
    return mode, cents, formant


def synchronous_tempo_lanes(layers):
    """Identify coextensive dry components identically in preview and export."""
    from collections import Counter
    stamps = [None if KEY in row or KEY in (row.get('effects') or {}) else (
        row.get('timeline_in_ms'), row.get('timeline_out_ms'), row.get('playback_rate', 1.))
        for row in layers]
    counts = Counter(stamps)
    return tuple(stamp is not None and counts[stamp] > 1 for stamp in stamps)


def _tempo_steps(remaining):
    # A legal 8x clip shifted down an octave requires an internal 16x
    # correction. Only the requested speed is constrained to 1/8..8.
    if abs(remaining - 1.) < 1e-6:
        return ()
    values = []
    while remaining > 2.:
        values.append(2.)
        remaining /= 2.
    while remaining < .5:
        values.append(.5)
        remaining *= 2.
    values.append(remaining)
    return values


def _tempo(remaining):
    return ','.join(f'atempo={v:.6f}' for v in _tempo_steps(remaining)) or 'anull'


def _bounded_tempo(tempo, *, pitch=1., synchronous=False):
    """48 kHz finite windows. Split large ratios before a short attack can fall between hops."""
    # Measured group delay in output samples on the bundled Rubber Band
    # filter. Never move timeline positions, and never borrow neighbouring
    # clip audio for the lookahead. The caller crops on the project clock.
    slow = tempo < 1.
    deep = tempo <= .625
    window = 'standard' if slow and not deep else 'short'
    # On a stereo programme a short silent lead stabilizes deep slowdowns.
    # Feeding that same lead to independent channels can reset opposite
    # polarities to identical phases. Give the discrete lanes their real
    # starting samples and use the mixed-transient window delay instead.
    if synchronous:
        lead = 0
        analysis = 1024 if window == 'standard' else 512
        correction = max(-384., analysis * (1. - 1. / tempo))
    else:
        lead = 6144 if deep else 0
        analysis = (256 if deep else 512) if slow else 320
        correction = min(240., analysis * (1. - 1. / tempo))
    # Undo the delay on the intermediate clock, before the pitch resampler.
    trim = round(lead / tempo + pitch * correction)
    filters = ['aresample=48000']
    if lead:
        filters.append(f'adelay={lead}S:all=1')
    if tempo > 2.:
        filters.append('apad=pad_dur=0.25')
    # A stereo programme is a pair. A set of discrete streams must
    # retain their individual gains, polarity and mute boundaries.
    options = ('transients=mixed:phase=independent:channels=apart' if synchronous
               else 'transients=smooth:channels=together')
    filters.extend(f'rubberband=tempo={ratio:.10g}:window={window}:{options}:pitchq=quality'
                   for ratio in _tempo_steps(tempo))
    if trim > 0:
        filters.append(f'atrim=start_sample={trim}')
    elif trim < 0:
        filters.append(f'adelay={-trim}S:all=1')
    filters.append('asetpts=N/SR/TB')
    return ','.join(filters)


def atempo_chain(rate):
    return _tempo(checked_rate(rate))


def clip_audio_filter(rate, effects, sample_rate=48000) -> str:
    """FFmpeg filter chain for one clip. Custom cents are relative to source pitch."""
    return playback_filter(rate, effects, sample_rate, transport_rate=1.)


def playback_filter(rate, effects, sample_rate, *, transport_rate, aligned=False, synchronous=False):
    """rate includes monitor speed. Natural pitch follows only the edited clip."""
    rate = effective_rate(rate, transport_rate)
    clip_rate = rate / float(transport_rate)
    if type(sample_rate) is not int or not 8000 <= sample_rate <= 192000:
        raise ValueError('不支持的音频采样率')
    mode, cents, formant = pitch_key(effects) or ('preserve', 0, False)
    factor = clip_rate if mode == 'natural' else 2. ** (cents / 1200.)
    aligned = aligned and not formant and sample_rate == 48000
    if factor == 1.:
        if aligned and .5 <= rate <= 8. and abs(rate-1.) >= 1e-6:
            return _bounded_tempo(rate, synchronous=synchronous) + ',alimiter=limit=1:level=0:latency=1'
        return _tempo(rate)
    filters = [f'aresample={sample_rate}']
    if rate / factor < .125:
        # Four consecutive WSOLA slowdowns can exhaust the last 50 ms.
        # Transform pitch and time together instead of stretching silence.
        shape = 'preserved' if formant else 'shifted'
        filters.append(f'rubberband=tempo={rate:.12g}:pitch={factor:.12g}:'
                       f'formant={shape}:window=short:pitchq=speed')
        tempo = 1.
    elif formant:
        filters.append(f'rubberband=pitch={factor:.12g}:formant=preserved:window=long:pitchq=speed')
        tempo = rate
    else:
        # asetrate changes pitch and duration together. Compensate using
        # the integer rate actually passed to FFmpeg, not the ideal ratio.
        shifted = round(sample_rate * factor)
        tempo = rate * sample_rate / shifted
        # Stretch before the shift. The analysis window then remains on
        # the source clock, including when the user chose nonzero cents.
        if aligned and .5 <= tempo <= 8. and abs(tempo - 1.) >= 1e-6:
            filters.append(_bounded_tempo(tempo, pitch=shifted / sample_rate))
            tempo = 1.
        filters.extend((f'asetrate={shifted}', f'aresample={sample_rate}'))
    if abs(tempo - 1.) >= 1e-6:
        filters.append(_tempo(tempo))
    # Compensate the lookahead and disable automatic make-up gain.
    filters.append('alimiter=limit=1:level=0:latency=1')
    return ','.join(filters)


def fit_samples(frames, sample_rate=48000):
    """Bound the filter tail to exactly the caller's integer output window."""
    if type(frames) is not int or frames < 0:
        raise ValueError('无效的音频长度')
    return (f'aresample={sample_rate},apad=whole_len={frames},'
            f'atrim=end_sample={frames},asetpts=N/SR/TB')


def require_filters(chain, available):
    """Pure preflight against names from the selected FFmpeg's -filters output."""
    missing = {part.split('=', 1)[0] for part in chain.split(',')} - set(available)
    if missing:
        raise ValueError('FFmpeg 缺少音频滤镜 ' + ', '.join(sorted(missing)))
