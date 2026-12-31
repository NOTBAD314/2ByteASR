"""From a time in the recogniser's sound to a place in the media file.

A recogniser is given samples: the audio stream decoded from its first sample
on, one after the other. The time of a word is a count of those samples. A
media file is addressed by timestamps, and the two are not the same number
when the sound starts later than the picture, when a recorder lost the
connection and the timestamps jump, or when one codec frame is missing. A clip
cut at the word's number would then hold other words.

``AudioClock`` is measured from the packet timestamps of one audio stream (one
read of the file, no decoding), kept in memory and as a small receipt bound to
the state of the file. When the number of seconds the recogniser was given is
known, the first and last packets are enough to show that nothing is missing.
"""
from __future__ import annotations

import bisect
import copy
import json
import os
import subprocess
import threading
from collections import OrderedDict
from concurrent.futures import Future, TimeoutError as FutureTimeout
from dataclasses import dataclass, field

STEP_MS = 15.0         # timestamps this far from the count of samples start a new piece (rounding is 1 ms)
SPLIT_MS = 60.0        # a jump inside a clip longer than this is cut out, so the clip is as long as what was heard
PROOF_MS = 40.0        # start, end and length agree this well: no hole in between
_GROUP = 'listen-audio-clock-v1'


@dataclass
class AudioClock:
    """``pieces``: [content ms, file ms] where the samples from there on follow each other. File time is
    counted from the start of the container, as FFmpeg's ``-ss`` counts it."""
    pieces: list = field(default_factory=lambda: [[0.0, 0.0]])
    first_ms: float = 0.0      # where the file's first audio stream starts (the clock a chosen stream was put on)

    @property
    def lead_ms(self):
        return self.pieces[0][1]

    def to_file(self, content_ms):
        at = max(0, bisect.bisect_right([piece[0] for piece in self.pieces], content_ms) - 1)
        content, place = self.pieces[at]
        return place + (content_ms - content)

    def to_content(self, file_ms):
        at = max(0, bisect.bisect_right([piece[1] for piece in self.pieces], file_ms) - 1)
        content, place = self.pieces[at]
        found = content + (file_ms - place)
        # Inside a hole there is no sample: the next one that exists.
        return min(found, self.pieces[at + 1][0]) if at + 1 < len(self.pieces) else found


_KNOWN: OrderedDict = OrderedDict()    # (path, ordinal, *file_stamp) -> AudioClock
_RUNNING: dict = {}                    # the same key -> Future of the measurement going on now
_LOCK = threading.Lock()


def _key(path, ordinal):
    from .cue_audio_preview import file_stamp
    return (os.path.normcase(os.path.abspath(str(path))), int(ordinal), *file_stamp(path))


def _remember(key, clock):
    with _LOCK:
        _KNOWN[key] = clock
        while len(_KNOWN) > 32:
            _KNOWN.popitem(last=False)
    return clock


def _find(key):
    """From memory, from the receipt, or because the format has no timestamps at all."""
    with _LOCK:
        found = _KNOWN.get(key)
    if found is not None:
        return found
    if key[0].endswith('.wav'):
        return _remember(key, AudioClock())
    from ..system.preparation_cache import read, receipt_path
    kept = read(receipt_path(_GROUP, key[:2]))
    if isinstance(kept, dict) and kept.get('state') == list(key[2:]) and key[-1] is not None and kept.get('pieces'):
        return _remember(key, AudioClock([[float(a), float(b)] for a, b in kept['pieces']],
                                         float(kept.get('first_ms') or 0.0)))
    return None


def known(path, ordinal=0):
    """The clock measured before, or None. Never reads the media."""
    try:
        return _find(_key(path, ordinal))
    except OSError:
        return None


def _number(value):
    try:
        return float(value) * 1000
    except (TypeError, ValueError):
        return None


def _ffprobe(ffmpeg):
    path = str(ffmpeg)
    folder, name = os.path.split(path)
    return os.path.join(folder, name.lower().replace('ffmpeg', 'ffprobe')) if folder else 'ffprobe'


def _packets(probe, path, ordinal, *, interval=''):
    """The timestamp (ms) of every packet of the stream."""
    from ..system.processes import popen_hidden_subprocess
    command = [probe, '-v', 'error', '-select_streams', f'a:{int(ordinal)}', *(('-read_intervals', interval) if interval else ()),
               '-show_entries', 'packet=pts_time,dts_time', '-of', 'csv=print_section=0', str(path)]
    process = popen_hidden_subprocess(command, purpose='listen check audio timestamps',
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for line in process.stdout:
            values = line.decode('ascii', 'ignore').strip().split(',')
            stamp = _number(values[0])
            if stamp is None and len(values) > 1:
                stamp = _number(values[1])
            if stamp is not None:
                yield stamp
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate()


def measure(path, ordinal, ffmpeg, *, heard_s=None):
    """Read the timestamps of one audio stream. Raises RuntimeError when they cannot be read."""
    from ..system.processes import run_hidden_subprocess
    probe = _ffprobe(ffmpeg)
    asked = run_hidden_subprocess([probe, '-v', 'error', '-show_entries',
                                   'format=start_time,duration:stream=index,codec_type,start_time,sample_rate', '-of', 'json', str(path)],
                                  purpose='listen check stream starts', capture_output=True, text=True, encoding='utf-8',
                                  errors='replace', timeout=60)
    try:
        info = json.loads(asked.stdout)
        streams = [row for row in info['streams'] if row.get('codec_type') == 'audio']
        rate = float(streams[int(ordinal)]['sample_rate'])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError('读不到素材的音轨信息') from exc
    origin = _number((info.get('format') or {}).get('start_time')) or 0.0
    begins = [max(0.0, (_number(row.get('start_time')) or 0.0) - origin) for row in streams]
    start = begins[int(ordinal)]
    counted = run_hidden_subprocess([probe, '-v', 'error', '-select_streams', f'a:{int(ordinal)}', '-read_intervals', '%+#6',
                                     '-show_entries', 'frame=nb_samples', '-of', 'csv=print_section=0', str(path)],
                                    purpose='listen check frame length', capture_output=True, text=True, encoding='utf-8',
                                    errors='replace', timeout=60)
    sizes = [int(line.strip(', \r')) for line in counted.stdout.splitlines() if line.strip(', \r').isdigit()]
    clock = AudioClock([[0.0, start]], first_ms=begins[0])
    if len(set(sizes[1:])) != 1:
        # Frames of different lengths: a packet's timestamp does not say how many samples came before it.
        return clock
    frame = sizes[-1] / rate * 1000
    if heard_s:
        whole = _number((info.get('format') or {}).get('duration'))
        if whole:
            last = None
            for last in _packets(probe, path, ordinal, interval=f'{max(0.0, whole / 1000 - 20):.3f}%'):
                pass
            if last is not None and abs((last - origin + frame - start) - float(heard_s) * 1000) <= PROOF_MS:
                return clock
    content = None
    for stamp in _packets(probe, path, ordinal):
        place = stamp - origin
        if content is None:
            if place + frame <= start + .5:
                continue                                   # encoder priming, dropped by the decoder
            content = place - start
        if abs(clock.to_file(content) - place) > STEP_MS and content > 0:
            clock.pieces.append([content, place])
        content += frame
    if content is None:
        raise RuntimeError('读不到素材的声音时间')
    return clock


def clock_of(path, ordinal, ffmpeg, *, heard_s=None, cancelled=None):
    """The clock of one audio stream, measured once per state of the file. Call it off the GUI thread.

    A recording of several GB that is not in the disk cache takes seconds. The measurement runs on its
    own thread and is shared: whoever moves on to the next item (``cancelled``) stops waiting, and does
    not make the next one start from the beginning."""
    key = _key(path, ordinal)
    found = _find(key)
    if found is not None:
        return found
    with _LOCK:
        running = _RUNNING.get(key)
        if running is None:
            running = _RUNNING[key] = Future()
            threading.Thread(target=_measure_once, args=(running, key, path, ordinal, ffmpeg, heard_s),
                             name='listen-clock', daemon=True).start()
    while True:
        try:
            return running.result(timeout=.05)
        except FutureTimeout:
            if running.done():
                raise
            if cancelled is not None and cancelled():
                raise InterruptedError('superseded')


def _measure_once(running, key, path, ordinal, ffmpeg, heard_s):
    from ..system.preparation_cache import receipt_path, save
    try:
        found = measure(path, ordinal, ffmpeg, heard_s=heard_s)
        if _key(path, ordinal) != key:
            raise RuntimeError('素材正在被改写')
        if key[-1] is not None:
            save(receipt_path(_GROUP, key[:2]), dict(state=list(key[2:]), pieces=found.pieces, first_ms=found.first_ms))
        _remember(key, found)
    except BaseException as exc:
        with _LOCK:
            _RUNNING.pop(key, None)
        running.set_exception(exc)
    else:
        with _LOCK:
            _RUNNING.pop(key, None)
        running.set_result(found)


def heard_to_content(clock, heard, position_ms):
    """``heard``: how the recogniser came to this sound.

    ``{'origin_ms': None}``: the stream decoded from its first sample (``chosen``: one of several
    streams, put on the clock of the first one). ``{'origin_ms': x}``: a clip of a timeline whose sound
    was decoded from file time x on, one sample after the other."""
    origin = heard.get('origin_ms')
    if origin is not None:
        return clock.to_content(float(origin)) + (position_ms - float(origin))
    return position_ms - ((clock.lead_ms - clock.first_ms) if heard.get('chosen') else 0.0)


def place_layers(layers, ffmpeg, *, cancelled=None):
    """Layers cut by the recogniser's time -> layers cut by the file's time. Others pass unchanged."""
    result = []
    for layer in layers:
        heard = layer.get('heard_clock')
        if heard is None:
            result.append(layer)
            continue
        clock = clock_of(layer['source_path'], int(layer.get('stream_index', 0)), ffmpeg,
                         heard_s=heard.get('seconds'), cancelled=cancelled)
        original = layer.get('original_source_path')
        if original and original != layer['source_path']:
            # An FLV is played from its prepared copy; whoever asks about the FLV means that copy's clock.
            _remember(_key(original, int(layer.get('stream_index', 0))), clock)
        rate = float(layer.get('playback_rate') or 1.0)
        low = heard_to_content(clock, heard, float(layer['source_in_ms']))
        high = low + (float(layer['source_out_ms']) - float(layer['source_in_ms']))
        cuts = [low]
        for before, after in zip(clock.pieces, clock.pieces[1:]):
            jump = (after[1] - before[1]) - (after[0] - before[0])
            if low < after[0] < high and abs(jump) > SPLIT_MS:
                cuts.append(after[0])
        cuts.append(high)
        begin = float(layer['timeline_in_ms'])
        for start, end in zip(cuts, cuts[1:]):
            part = copy.deepcopy(layer)
            part.pop('heard_clock')
            place = clock.to_file(start)
            part.update(source_in_ms=round(place, 3), source_out_ms=round(place + (end - start), 3),
                        timeline_in_ms=round(begin + (start - low) / rate, 3), timeline_out_ms=round(begin + (end - low) / rate, 3),
                        stream_start_ms=clock.lead_ms)
            result.append(part)
    return result
