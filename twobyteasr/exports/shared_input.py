"""One reader for the neighbouring clips of one recording.

Removing the pauses of a long recording leaves hundreds of clips. With one
``-i`` per clip, FFmpeg parsed the file's index and opened a decoder for every
clip before the first frame, and each decoder went through the pictures from
its last keyframe again. Clips that follow each other in the source can be
served by one decoder in passing.

A clip keeps the clock and the window of the input it would have had: the
shared stream is re-stamped with that input's offset, rounded in the stream's
own time base like FFmpeg does, and trimmed like ``-ss``/``-t`` trim it. So
everything behind it (sampling, retiming, redaction, masks) is unchanged.
"""
from collections import namedtuple
from fractions import Fraction
from math import floor

FANOUT = 16                 # each frame is offered to 16 branches per level, not to hundreds
VIDEO_AHEAD = Fraction(1)   # seconds decoded for nothing before another reader is cheaper
AUDIO_AHEAD = Fraction(10)
FRAME = 8192                # samples per step of the mix
GROUP = 64                  # cuts per splitter

# ``seek``/``window``: the input's -ss (0: none) and -t. ``first``/``last``: the source time that is shown.
# ``keyframe``: where a reader of its own would really begin to decode (None: not known).
Request = namedtuple('Request', 'path seek window first last keyframe')


def microseconds(seconds):
    """What FFmpeg makes of an option printed with nine decimals."""
    return int(Fraction(f'{float(seconds):.9f}') * 1000000)


def joins(previous, reached, request, ahead):
    """Would a reader arrive at the clip anyway, or sooner than a new one?

    ``previous``: the last request it serves; ``reached``: the source time up to which it reads.
    """
    if request.first < previous.last or request.seek < previous.seek and request.seek > 0:
        return False                # going back would keep every picture in between in memory
    begins = request.seek if request.keyframe is None else min(request.seek, request.keyframe)
    return begins <= reached + ahead


def video_readers(requests, ahead=VIDEO_AHEAD):
    """[[index of request, ...], ...] in order of first use. ``None`` requests are left out."""
    readers, latest = [], {}
    for index, request in enumerate(requests):
        if request is None:
            continue
        reader, reached = latest.get(request.path, (None, 0))
        if reader is not None and joins(requests[reader[-1]], reached, request, ahead):
            reader.append(index)
        else:
            reader, reached = [index], 0
            readers.append(reader)
        latest[request.path] = reader, max(reached, request.seek + request.window)
    return readers


def follows(previous, first):
    """A clip this close behind is passed anyway: a reader of its own would begin a second before it."""
    return previous.last <= first <= previous.last + VIDEO_AHEAD + 1


def reader_input(requests):
    """``-ss``/``-t`` of the input that covers every request; the seek in microseconds comes first."""
    # Common time bases count tenths of a second exactly: the seek adds no rounding to any clip.
    seek = Fraction(floor(min(request.seek for request in requests)*10), 10)
    # Every clip trims itself. Ending with the last one could round one of its samples away (44.1 kHz).
    window = max(request.seek + request.window for request in requests) - seek + Fraction(1, 10)
    return microseconds(seek), (['-ss', f'{float(seek):.9f}'] if seek > 0 else []) + ['-t', f'{float(window):.9f}']


def samples(microseconds, rate):
    """FFmpeg's rounding of a time option to a sample."""
    return (2*microseconds*rate + 1000000) // 2000000


def fan_out(source, clips, origin, *, rate=None, tag='reader'):
    """Filters that give every clip the stream of its own input.

    ``clips``: (label, seek, window) in seconds; ``origin``: the reader's seek in microseconds; ``rate``: the
    sample rate of a sound. A frame passes a tree of splits; each branch drops what none of its clips needs.
    A sound's row may end with its ``cut`` (see ``AudioClip``): it then gets those samples alone.
    """
    a = 'a' if rate else ''
    filters = []

    def own(pad, label, seek, window, cut=None):
        start = microseconds(seek)
        if cut:
            begins = samples(start, rate) - samples(origin, rate)
            first, count = begins + samples(cut[1], rate), samples(cut[2], rate)
            end = min(first+count, begins + samples(microseconds(window), rate))
            # The end is a time and the length a count: they differ where the recording has a hole or an overlap.
            filters.append(f'{pad}atrim=start_pts={first}:end_pts={end},atrim=end_sample={count}[{label}]')
            return
        if start == origin:
            clock = ''
        elif rate:
            clock = f'asetpts=PTS-{samples(start, rate)-samples(origin, rate)},'
        else:
            # FFmpeg rounds these with whole numbers. In fractions a half falls on either side.
            whole = f'floor(({2*start}*round(1/TB)+1000000)/2000000)-floor(({2*origin}*round(1/TB)+1000000)/2000000)'
            clock = (f"setpts='PTS-if(lt(abs(1/TB-round(1/TB)),1e-6),{whole},"
                     f"round({start}/1000000/TB)-round({origin}/1000000/TB))',")
        filters.append(f'{pad}{clock}{a}trim=start=0:duration={float(window):.9f}[{label}]')

    def branch(pad, clips, name):
        size = 1
        while size * FANOUT < len(clips):
            size *= FANOUT
        groups = [clips[i:i+size] for i in range(0, len(clips), size)]
        filters.append(f'{pad}{a}split={len(groups)}' + ''.join(f'[{name}_{i}]' for i in range(len(groups))))
        for i, group in enumerate(groups):
            if len(group) == 1:
                own(f'[{name}_{i}]', *group[0])
                continue
            first = max(Fraction(0), min(seek for _, seek, *_ in group) - Fraction(origin, 1000000) - 1)
            last = max(seek + window for _, seek, window, *_ in group) - Fraction(origin, 1000000) + 1
            filters.append(f'[{name}_{i}]{a}trim=start={float(first):.6f}:end={float(last):.6f}[{name}_{i}t]')
            branch(f'[{name}_{i}t]', group, f'{name}_{i}')

    if len(clips) == 1:
        own(source, *clips[0])
    else:
        branch(source, clips, tag)
    return filters


def cut_map(cuts, origin, fps):
    """``setpts`` expression: stream time (AVTB) of a picture -> output frame it first shows on.

    ``cuts``: (source time of the first picture plus its guard, rate, number of frames), in order of
    the source and of the output. Per clip it is what ``setpts=(PTS-start)/rate,fps=round=up`` counts.
    A picture behind the last frame of one cut belongs to the next one; before that cut's start it can
    only be the picture on screen when the cut begins, so it waits on the cut's first frame and the
    ``fps`` filter keeps the last that came. The search is a tree: 2000 cuts take eleven comparisons.
    """
    rows, first = [], 0
    for start, rate, count in cuts:
        offset = (start - origin) * 1000000
        rows.append((float(offset), rate, first, float(offset + (count-1)*rate/fps*1000000)))
        first += count

    def leaf(offset, rate, first):
        clock = f'PTS-{offset:.3f}' if rate == 1 else f'(PTS-{offset:.3f})/({rate})'
        return f'{first}+max(0,ceil(trunc({clock})*{fps}/1000000-1e-7))'

    def search(low, high):
        if high - low == 1:
            return leaf(*rows[low][:3])
        middle = (low + high) // 2
        return f'if(lte(PTS,{rows[middle-1][3]:.3f}),{search(low, middle)},{search(middle, high)})'

    return f'({search(0, len(rows))})/({fps}*TB)'


def audio_streams(path):
    """[{'rate', 'channels', 'shared', 'whole'}] of the file's audio streams; [] when it cannot be told.

    ``shared``: one reader can serve several clips. The stamps count samples, or whole milliseconds (Matroska, FLV).
    There the first packet after a seek decides where the samples lie. Every input was off by another part of a
    millisecond; clips of one reader are all off by the same part. A transport stream moves its zero with the seek.
    ``whole``: up to here a count of samples is a time as well. 0 for a recording with a hole in it, or put
    together from pieces that overlap by part of a packet.
    """
    try:
        import av
    except ImportError:
        return []
    rows = []
    try:
        with av.open(str(path), timeout=15) as media:
            coarse = media.format.name in ('matroska,webm', 'flv')
            for stream in media.streams.audio:
                exact, whole = stream.time_base == Fraction(1, stream.rate) and stream.start_time == 0, 0
                if exact and stream.codec_context.name == 'aac':
                    stamps = [packet.timestamp for packet in stream.index_entries]
                    if len(stamps) == stream.frames > 1 and all(b-a == 1024 for a, b in zip(stamps, stamps[1:])):
                        whole = min(stream.duration or 0, stamps[-1]+1024)
                rows.append(dict(rate=stream.rate, channels=stream.channels, whole=whole,
                                 shared=exact or coarse and stream.time_base == Fraction(1, 1000)))
    except (av.FFmpegError, OSError, ValueError, TypeError, AttributeError, ZeroDivisionError):
        return []
    return rows


# ``begin``/``end``: seconds on the mix clock. ``cut``: (seek, start behind the seek, length) in microseconds and
# ``gain`` when nothing but a gain is done to the sound, else None. ``gain``: its filter, '' for none.
AudioClip = namedtuple('AudioClip', 'path stream seek window first last begin end rate track cut gain')


def audio_readers(clips, ahead=AUDIO_AHEAD):
    """[[index of clip, ...], ...] in the order of the mix.

    The mix pulls every sounding clip at the same moment. A clip joins a reader only when that reader is near
    the clip's source time at that moment, else the sound in between would wait in memory.
    """
    readers, of_path = [], {}
    for index in sorted((i for i, clip in enumerate(clips) if clip is not None), key=lambda i: (clips[i].begin, i)):
        clip = clips[index]
        for reader in of_path.setdefault(clip.path, []):
            for ended in [m for m in reader['sounding'] if m.end <= clip.begin + 1e-6]:
                reader['sounding'].remove(ended)
                reader['passed'] = max(reader['passed'], ended.last)
            position = max([reader['passed'], *(min(m.last, m.first + Fraction((clip.begin-m.begin)*m.rate))
                                                for m in reader['sounding'])])
            if (any(m.rate != clip.rate for m in reader['sounding'])
                    or not position - Fraction(1, 2000) <= clip.first <= reader['reached'] + ahead):
                continue
            break
        else:
            reader = dict(members=[], sounding=[], passed=Fraction(0), reached=Fraction(0))
            of_path[clip.path].append(reader)
            readers.append(reader)
        reader['members'].append(index)
        reader['sounding'].append(clip)
        reader['reached'] = max(reader['reached'], clip.last)
    return [reader['members'] for reader in readers]


def sound_position(clip, rate):
    """First sample of the clip in its stream and its length, as its own input and ``atrim`` count them."""
    seek, start, length = clip.cut
    return samples(seek, rate) + samples(start, rate), samples(length, rate)


def audio_blocks(clips, reader_of, streams, rate):
    """[[index, ...], ...]: clips that one pass over one stream can cut out, in mix order.

    They follow each other in the source and on a track of the mix. A clip behind the point up to
    which samples can be counted is left alone. Clips of another sample rate are resampled one by one, which gives
    their length rounded up. Where that is a sample more than their place, neighbours go into two blocks in turns.
    """
    blocks, opened = [], {}
    for index, clip in enumerate(clips):
        row = streams[clip.path][clip.stream] if index in reader_of and clip.cut else None
        if row is None or sum(sound_position(clip, row['rate'])) > row['whole']:
            blocks.append([index])
            continue
        same = opened.setdefault((id(reader_of[index]), clip.stream, clip.track), [])
        for block in same:
            before = clips[block[-1]]
            old, count = sound_position(before, row['rate'])
            if (old + count <= sound_position(clip, row['rate'])[0]
                    and round(before.begin*rate) + -(-count*rate//row['rate']) <= round(clip.begin*rate)):
                block.append(index)
                break
        else:
            blocks.append([index])
            same.append(blocks[-1])
    return blocks


def cut_out(pad, clips, origin, source_rate, rate, tag):
    """Filters that take the clips out of one stream and join them, with the silence between them in the mix.

    ``origin``: the stream's zero in microseconds; ``rate``: that of the mix. The result is ``[tag]``.
    FFmpeg looks at every filter of a graph before each step. So the frames are made long (few steps), a cut gets
    as few filters as it can, and the cuts are taken in groups: a splitter with thousands of outputs is slow by itself.
    """
    spots = []                  # (first sample, end sample, filters behind the piece)
    gains = {clip.gain for clip in clips}
    if len(gains) == 1 and clips[0].gain:
        pad += f'{clips[0].gain},'
    for clip, following in zip(clips, [*clips[1:], None]):
        first, count = sound_position(clip, source_rate)
        first -= origin * source_rate // 1000000
        length = None if following is None else round(following.begin*rate) - round(clip.begin*rate)
        spots.append((first, first+count, ','.join(part for part in (
            clip.gain if len(gains) > 1 else '', f'aresample={rate}' if source_rate != rate else '',
            f'apad=whole_len={length}' if length and (source_rate != rate or length > count) else '') if part)))
    # Cut away. A sink of its own would pull the whole recording into memory. Joined sounds must have one rate;
    # where nothing comes through, the name of it is enough.
    away, filters = 'aselect=0' + (f',asetrate={rate}' if source_rate != rate else ''), []

    def split(pad, spots, name):
        """The clips of one group, one behind the other: ``[name]``."""
        points, parts, end = [], [], None
        for first, last, part in spots:
            if first != end:
                points.append(first)
                parts.append(away)
            points.append(last)
            parts.append(part)
            end = last
        if points[0] <= 0:      # nothing in front of the first clip
            del points[0], parts[0]
        parts.append(away)
        names = [f'[{name}_{i}]' for i in range(len(parts))]
        filters.append(f'{pad}asegment=timestamps=' + '|'.join(f'{point/source_rate:.6f}' for point in points) + ''.join(names))
        joined = [f'{label[:-1]}k]' if part else label for label, part in zip(names, parts)]
        filters.extend(f'{label}{part}{done}' for label, part, done in zip(names, parts, joined) if part)
        filters.append(''.join(joined) + f'concat=n={len(joined)}:v=0:a=1[{name}]')

    pad = f'{pad}asetnsamples=n={FRAME}:p=0'
    if len(spots) <= GROUP:
        split(pad + ',', spots, tag)
        return filters
    groups = [spots[i:i+GROUP] for i in range(0, len(spots), GROUP)]
    names = [f'{tag}_g{i}' for i in range(len(groups))]
    filters.append(f'{pad},asegment=timestamps=' + '|'.join(f'{group[0][0]/source_rate:.6f}' for group in groups[1:])
                   + ''.join(f'[{name}s]' for name in names))
    for number, (name, group) in enumerate(zip(names, groups)):
        # The splitter counts from zero, whatever its first frame says. Only the first group has something in front.
        zero = group[0][0] if number else 0
        split(f'[{name}s]' + (f'asetpts=PTS-{zero},' if zero else ''),
              [(first-zero, last-zero, part) for first, last, part in group], name)
    filters.append(''.join(f'[{name}]' for name in names) + f'concat=n={len(names)}:v=0:a=1[{tag}]')
    return filters


def audio_lanes(blocks, rate):
    """Blocks of one track that can follow each other on one lane, in mix order.

    ``blocks``: (track, first sample, end sample). Every lane is as long as the whole mix. One lane per clip
    made the silence before each clip the larger part of the work: it grew with the clips times the length.
    """
    margin = rate // 20         # a resampler may add a few samples behind the clip
    lanes, track = [], object()
    for index, (owner, start, stop) in enumerate(blocks):
        if owner != track:
            opened, track = len(lanes), owner
        for lane in lanes[opened:]:
            if lane['stop'] + margin <= start:
                break
        else:
            lanes.append(lane := dict(blocks=[], stop=0))
        lane['blocks'].append(index)
        lane['stop'] = stop
    return [lane['blocks'] for lane in lanes]
