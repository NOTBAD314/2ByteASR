"""One sparse RGBA stream; decoder/overlay count is independent of cue count."""
from fractions import Fraction
from collections import OrderedDict
import hashlib
import time
from pathlib import Path

from .cut_frames import frame_count, row_frames


def build_caption_timeline(layers, folder, *, fps, duration, origin=0, cancelled=None, progress=None):
    """Bake only active-set changes, preserving the original layer paint order.

    Pixels stay on disk. The decoded PNG LRU has a 32 MiB budget, and only one
    composite is live. A caption begins and ends on the frames of ``cut_frames``.
    ``origin``: the project time of the first frame, in seconds; layer times count from there.
    """
    from PIL import Image
    folder = Path(folder)
    rate = Fraction(str(fps)).limit_denominator(100100)
    count = frame_count(duration, rate)
    if duration <= 0:
        raise ValueError('Export duration must contain at least one frame')
    bounds = [layer['bounds'] for layer in layers]
    x = min((b[0] for b in bounds), default=0)
    y = min((b[1] for b in bounds), default=0)
    width = max((b[2] for b in bounds), default=1) - x
    height = max((b[3] for b in bounds), default=1) - y
    events = {0: [], count: []}
    for index, layer in enumerate(layers):
        first, last = row_frames(Fraction(str(layer['start']))*1000, Fraction(str(layer['end']))*1000, origin, rate, count)
        first, last = max(0, layer.get('first_frame', first)), min(count, layer.get('last_frame', last))
        if first < last:
            events.setdefault(first, []).append((index, True))
            events.setdefault(last, []).append((index, False))
    active, cache = set(), OrderedDict()
    cache_bytes = peak_cache = 0
    manifests, written, spans, entries = [], set(), [], []
    boundaries = sorted(events)
    last_report = time.perf_counter()
    try:
        for position, first in enumerate(boundaries[:-1]):
            if cancelled and cancelled():
                raise InterruptedError('render cancelled')
            for index, enabled in events[first]:
                if enabled:
                    active.add(index)
                else:
                    active.discard(index)
            ordered = sorted(active)
            identity = tuple((str(layers[i]['path']), layers[i]['bounds']) for i in ordered)
            name = 'scene-' + hashlib.sha256(repr(identity).encode('utf8')).hexdigest()[:24] + '.png'
            path = folder / name
            passthrough = (len(ordered) == 1 and layers[ordered[0]]['bounds'] == (x,y,x+width,y+height)
                           and Path(layers[ordered[0]]['path']).parent == folder)
            if passthrough:
                # An unchanged, correctly sized raster is already the final
                # caption plane. Do not decode and encode that PNG a second time.
                name = Path(layers[ordered[0]]['path']).name
                written.add(name)
            elif name not in written:
                with Image.new('RGBA', (width, height)) as composite:
                    for index in ordered:
                        layer = layers[index]
                        key = layer['path']
                        image = cache.pop(key, None)
                        if image is None:
                            with Image.open(key) as source:
                                image = source.convert('RGBA')
                            cache_bytes += image.width * image.height * 4
                        cache[key] = image
                        bx, by, *_ = layer['bounds']
                        composite.alpha_composite(image, (bx-x, by-y))
                        while cache_bytes > 32 * 1024 * 1024 and cache:
                            _, old = cache.popitem(last=False)
                            cache_bytes -= old.width * old.height * 4
                            old.close()
                        peak_cache = max(peak_cache, cache_bytes)
                    composite.save(path, compress_level=1)
                written.add(name)
            frames = boundaries[position+1] - first
            entries.append((first, first + frames, name))
            if ordered:
                spans.append((first, first + frames, folder / name))
            manifests += [f"file '{name}'", f'option framerate {rate}',
                          f'duration {float(frames/rate):.12f}']
            now=time.perf_counter()
            if progress and (now-last_report>=.25 or position==len(boundaries)-2):
                progress(position+1,len(boundaries)-1)
                last_report=now
        # concat needs a following packet to retain the final entry's duration.
        manifests += [f"file '{name}'", f'option framerate {rate}']
        timeline = folder / 'captions.ffconcat'
        timeline.write_text('ffconcat version 1.0\n' + '\n'.join(manifests) + '\n', encoding='utf8')
        return dict(path=timeline, bounds=(x, y, x+width, y+height), start=0, end=duration,
                    sparse=True, spans=spans, entries=entries, scenes=len(written), intervals=len(boundaries)-1,
                    cache_peak_bytes=peak_cache)
    finally:
        for image in cache.values():
            image.close()


def caption_section(layer, first, count, rate):
    """Clip the manifest, including transparent gaps and any held first picture."""
    lines = ['ffconcat version 1.0']
    total = 0
    for left, right, name in layer['entries']:
        frames = min(first + count, right) - max(first, left)
        if frames > 0:
            total += frames
            last = name
            lines.extend([f"file '{name}'", f'option framerate {rate}',
                          f'duration {float(frames/rate):.12f}'])
    if total != count or count <= 0:
        raise ValueError('incomplete static caption partition')
    lines.extend([f"file '{last}'", f'option framerate {rate}'])
    path = layer['path'].with_name(f'captions-{first}.ffconcat')
    path.write_text('\n'.join(lines) + '\n', encoding='utf8')
    return dict(layer, path=path, end=float(count / rate))


def caption_input(layer):
    if layer.get('sparse'):
        return ['-f', 'concat', '-safe', '0', '-threads', '1', '-i', str(layer['path'])]
    return ['-i', str(layer['path'])]


def caption_filter(layer, label, fps):
    if layer.get('sparse'):
        rate = Fraction(str(fps)).limit_denominator(100100)
        # Entries already lie on the output frame lattice. Framesync holds the
        # last PNG until the next entry. Expanding that sparse stream to video
        # rate repeats format conversion/cropping/upload for unchanged pixels.
        return f'{label}settb=expr=1/({rate}),format=rgba[captionpixels];', '[captionpixels]'
    return '', label
