"""Strokes of paint layers on disk and in the kernel (2026-12-11, M3).

A clip names its strokes by hash (``timeline/content_paint``). Here they are written, found again, handed
to the kernel, and copied along with a project.

**Files.** Flat in ``<studio data>/paint-strokes/``, copied to ``<project folder>/paints/`` by a save:

- ``<sha256>.2bpaint``: zlib-packed JSON ``{"format": "2bpaint", "version": 1, "blocks": [sha, ...],
  "presets": [sha, ...], "strokes": [...]}``. The name is the hash of the unpacked text. A drawing is one
  such file; every full sixteen strokes are moved into a block, a file of the same kind, which later
  versions of the drawing share. So one more stroke writes one small file, however many there are.
- ``<sha256>.png``: the picture a clone stamp with a locked source copies from (2026-12-11, M4); a drawing with
  such strokes lists them under ``"stills"``.
- ``<sha256>.myb``: a MyPaint brush a stroke was drawn with, so a project does not depend on which brushes
  the application ships.

**Nothing here deletes.** Which strokes are still wanted cannot be known from one computer's open pages: an
undo history, a backup, a recovery point, a copied clip or a project on another disk may name any of them.
So files only ever get added. Whoever adds a clean-up must keep what any of those names, directly or through
``blocks`` and ``presets``, as ``puppet.store.prune`` and its caller do; the default is to keep everything.

**Finding.** The library first, then the project folders opened in this run. A file that is damaged counts
as not there. What is found next to a project is copied to the library.

Safe on any thread, no Qt. ``describe`` and the live stroke need the kernel (``gpu_engine.module()``).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import threading
import zlib
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path

from ..i18n import tr
from ..storage.atomic_files import write_bytes_atomic
from ..timeline import content_paint as cp

SUFFIX, PRESET_SUFFIX, STILL_SUFFIX = '.2bpaint', '.myb', '.png'
PROJECT_FOLDER = 'paints'
BLOCK = 16                                  # strokes in a block
MAX_FILE = 256 * 1024 * 1024                # unpacked; sixteen strokes of MAX_SAMPLES stay below it
MAX_PRESET = 1024 * 1024
MAX_STILL = 256 * 1024 * 1024               # the PNG file
DRAWINGS = 24                               # drawings kept in memory
_HEX_RUN = re.compile(r'(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])')
_log = logging.getLogger(__name__)

_lock = threading.RLock()
_texts: OrderedDict = OrderedDict()         # id(stroke) -> (stroke, its JSON): strokes are never changed in place
_keys: OrderedDict = OrderedDict()          # id(stroke) -> (stroke, its name in the kernel)
_drawings: OrderedDict = OrderedDict()      # sha -> tuple of strokes
_stored: set = set()                        # library files written, or compared, in this run
_needs: dict = {}                           # drawing sha -> every file name it needs, itself first
_folders: list = []                         # ``paints`` folders of projects opened in this run
_failures: dict = {}                        # project folder -> names the latest save could not copy


class PaintStoreError(RuntimeError):
    """``code`` is 'missing' or 'corrupt'; for clone sources also 'memory'."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def library_root() -> Path:
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'paint-strokes'


def _remember(cache, key, value, most):
    with _lock:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > most:
            cache.popitem(last=False)
    return value


# ---------------------------------------------------------------- files

def _unpacked(name, raw):
    """The checked text of a file called ``name``; ValueError when it is not what the name says."""
    sha, _dot, suffix = name.partition('.')
    if '.' + suffix == SUFFIX:
        unpack = zlib.decompressobj()
        try:
            text = unpack.decompress(raw, MAX_FILE)
        except zlib.error as exc:
            raise ValueError(str(exc)) from exc
        if not unpack.eof:
            raise ValueError('没有完整解开')
    else:
        text = raw
        if len(text) > (MAX_STILL if '.' + suffix == STILL_SUFFIX else MAX_PRESET):
            raise ValueError('太大')
    if hashlib.sha256(text).hexdigest() != sha:
        raise ValueError('内容与文件名里的校验值不符')
    return text


def _read(name) -> bytes:
    """The unpacked text of a file from the library or a project folder."""
    with _lock:
        places = [library_root(), *_folders]
    damaged = None
    for number, folder in enumerate(places):
        try:
            raw = (folder / name).read_bytes()
        except OSError:
            continue
        try:
            text = _unpacked(name, raw)
        except ValueError as exc:
            damaged = f'{folder / name}（{tr(str(exc))}）'
            continue
        if number:
            try:
                write_bytes_atomic(places[0] / name, raw)
            except OSError as exc:
                _log.warning('笔画文件 %s 没能拷进资料库：%s', name, exc)
        return text
    if damaged:
        raise PaintStoreError('corrupt', tr('笔画文件已损坏：{file}', file=damaged))
    raise PaintStoreError('missing', tr('找不到笔画文件 {name}：工程文件夹和本机资料库里都没有', name=name))


def _write(text: bytes, suffix) -> str:
    sha = hashlib.sha256(text).hexdigest()
    path = library_root() / f'{sha}{suffix}'
    if path in _stored and path.is_file():
        return sha                          # packing every block again to compare would cost more than the new stroke
    packed = zlib.compress(text, 6) if suffix == SUFFIX else text
    try:
        same = path.read_bytes() == packed
    except OSError:
        same = False
    if not same:
        # The pen has just been lifted and the next stroke is coming: waiting for the disk took 40 ms and more
        # each time. The file is whole for every reader at once; a save writes its own copy and waits for it.
        write_bytes_atomic(path, packed, flush=False)
        _flusher().submit(_flush, path)
    _stored.add(path)
    return sha


@lru_cache(maxsize=1)
def _flusher():
    from concurrent.futures import ThreadPoolExecutor
    return ThreadPoolExecutor(1, 'paint-strokes-flush')


def _flush(path):
    try:
        with open(path, 'r+b') as handle:
            os.fsync(handle.fileno())
    except OSError as exc:
        _log.warning('笔画文件 %s 没能立刻落到硬盘：%s', path, exc)


def _load(sha) -> dict:
    data = json.loads(_read(f'{sha}{SUFFIX}').decode('utf-8'))
    if not isinstance(data, dict) or data.get('format') != '2bpaint' or data.get('version') != 1:
        raise PaintStoreError('corrupt', tr('笔画文件 {name} 是更新版本的程序存的，或不是笔画文件', name=sha))
    return data


# ---------------------------------------------------------------- drawings

def _text(stroke) -> str:
    with _lock:
        hit = _texts.get(id(stroke))
        if hit is not None and hit[0] is stroke:
            return hit[1]
    return _remember(_texts, id(stroke), (stroke, cp.canonical(stroke)), 4 * cp.MAX_STROKES)[1]


def _file(strokes, blocks) -> bytes:
    presets = sorted({stroke['preset'] for stroke in strokes if stroke.get('preset')})
    stills = sorted({stroke['source']['still'] for stroke in strokes if 'still' in (stroke.get('source') or ())})
    return ('{"blocks":%s,"format":"2bpaint","presets":%s,%s"strokes":[%s],"version":1}' % (
        cp.canonical(blocks), cp.canonical(presets), f'"stills":{cp.canonical(stills)},' if stills else '',
        ','.join(map(_text, strokes)))).encode('utf-8')


def put_strokes(strokes) -> str | None:
    """Stores a drawing's strokes (checked ones, bottom first) and returns the name the clip refers to; None
    for no strokes. The stroke objects must not be changed afterwards."""
    strokes = tuple(strokes)
    if not strokes:
        return None
    if len(strokes) > cp.MAX_STROKES:
        raise ValueError(tr('一张画稿最多 {count} 笔', count=cp.MAX_STROKES))
    full = len(strokes) // BLOCK * BLOCK
    blocks = [_write(_file(strokes[at:at + BLOCK], []), SUFFIX) for at in range(0, full, BLOCK)]
    sha = _write(_file(strokes[full:], blocks), SUFFIX)
    return _remember(_drawings, sha, (sha, strokes), DRAWINGS)[0]


def get_strokes(sha) -> tuple:
    """A drawing's strokes, bottom first; ``PaintStoreError`` when a file is gone or damaged."""
    if sha is None:
        return ()
    if not cp.is_sha(sha):
        raise PaintStoreError('missing', f'笔画文件名无效：{sha!r}')
    with _lock:
        hit = _drawings.get(sha)
        if hit is not None:
            _drawings.move_to_end(sha)
            return hit[1]
    data = _load(sha)
    strokes = [stroke for block in data['blocks'] for stroke in _load(block)['strokes']]
    strokes = tuple(strokes + data['strokes'])
    for stroke in strokes:
        if not isinstance(stroke, dict) or stroke.get('tool') not in cp.TOOLS:
            raise PaintStoreError('corrupt', tr('画稿 {name} 里有这个版本不认识的画笔工具，请用更新的版本打开', name=sha))
    return _remember(_drawings, sha, (sha, strokes), DRAWINGS)[1]


# ---------------------------------------------------------------- pictures of clone stamps

def put_still(width, height, pixels) -> str:
    """Stores a picture (B, G, R, A, straight alpha) a clone stamp copies from; returns its name."""
    import io
    from PIL import Image
    image = Image.frombuffer('RGBA', (width, height), pixels, 'raw', 'BGRA', 0, 1)
    if image.getextrema()[3][0] == 255:
        image = image.convert('RGB')
    data = io.BytesIO()
    image.save(data, 'PNG', compress_level=3)
    return _write(data.getvalue(), STILL_SUFFIX)


def still_pixels(sha) -> tuple:
    """(width, height, B G R A bytes) of a stored picture; ``PaintStoreError`` when it is gone or damaged."""
    import io
    from PIL import Image
    if not cp.is_sha(sha):
        raise PaintStoreError('missing', f'来源画面的文件名无效：{sha!r}')
    raw = _read(f'{sha}{STILL_SUFFIX}')
    try:
        with Image.open(io.BytesIO(raw), formats=['PNG']) as image:
            return (*image.size, image.convert('RGBA').tobytes('raw', 'BGRA'))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise PaintStoreError('corrupt', tr('仿制图章的来源画面打不开：{name}（{reason}）', name=sha, reason=str(exc))) from exc


# ---------------------------------------------------------------- brushes

def _brushes_folder() -> Path:
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[2])) / 'assets' / 'brushes'


def bundled_brushes() -> tuple:
    """The brushes that come with the application, in the order to show them::

        {'id', 'name', 'tool': 'ink' | 'brush', 'preset': sha | None, 'size', 'blend', 'ink': {...} | None,
         'smudge': bool}

    ``preset``, ``tool`` and ``ink`` go into a stroke as they are; the rest is what to start with. ``smudge``: the
    brush takes colour up from the layer; a kernel from before 2026-12-11 (M4) cannot, then those are left out."""
    every = _every_bundled_brush()
    return every if can('smudge') else tuple(entry for entry in every if not entry['smudge'])


@lru_cache(maxsize=1)
def _every_bundled_brush() -> tuple:
    folder, result = _brushes_folder(), []
    for entry in json.loads((folder / 'index.json').read_text(encoding='utf-8'))['brushes']:
        preset = None
        if entry['tool'] == 'brush':
            preset = hashlib.sha256(_preset_text((folder / entry['file']).read_text(encoding='utf-8'))).hexdigest()
        result.append(dict(id=entry['id'], name=entry['name'], tool=entry['tool'], preset=preset, size=entry['size'],
                           blend=entry.get('blend', 'normal'), ink=entry.get('ink'), smudge=bool(entry.get('smudge'))))
    return tuple(result)


def _preset_text(text) -> bytes:
    """A brush file as it is stored and named: canonical, so line endings and key order do not matter."""
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get('settings'), dict):
        raise ValueError('不是 MyPaint 笔刷文件')
    return cp.canonical({key: data[key] for key in ('group', 'settings', 'version') if key in data}).encode('utf-8')


@lru_cache(maxsize=1)
def _bundled_texts() -> dict:
    folder = _brushes_folder()
    texts = [_preset_text(path.read_text(encoding='utf-8')) for path in sorted(folder.glob(f'*{PRESET_SUFFIX}'))]
    return {hashlib.sha256(text).hexdigest(): text for text in texts}


def import_brush(text) -> str:
    """Stores a MyPaint brush (the text of a ``.myb`` file) and returns its name for a stroke's ``preset``.
    Raises ValueError when the kernel cannot paint with it: damaged files, smudge brushes with an old kernel."""
    raw = _preset_text(text)
    sha = hashlib.sha256(raw).hexdigest()
    _kernel().register_brush(sha, raw.decode('utf-8'))
    return _write(raw, PRESET_SUFFIX)


@lru_cache(maxsize=256)
def smudges(sha) -> bool:
    """Whether the brush takes colour up from the layer. Such a stroke cannot be shown by itself over the
    picture while it is drawn: it has to be painted onto the layer (``begin_stroke`` with the layer itself)."""
    text = _bundled_texts().get(sha) or _read(f'{sha}{PRESET_SUFFIX}')
    setting = json.loads(text)['settings'].get('smudge') or {}
    return bool(setting.get('base_value') or any((setting.get('inputs') or {}).values()))


def _keep_brush(sha) -> None:
    """Stores a bundled brush a stroke uses like any other, so it goes along with the project."""
    if not (library_root() / f'{sha}{PRESET_SUFFIX}').is_file():
        raw = _bundled_texts().get(sha)
        if raw is not None:
            _write(raw, PRESET_SUFFIX)


# ---------------------------------------------------------------- the kernel

def _kernel():
    from . import gpu_engine
    loaded = gpu_engine.module()
    if loaded is None or not hasattr(loaded, 'render_paint'):
        raise RuntimeError(tr('缺少动效内核（{call}），{title}画不出来；请重新构建或安装完整版本', call='twobyte_gpu.render_paint', title=tr('画笔图层')))
    return loaded


def available() -> bool:
    """Whether paint layers can be drawn here."""
    from . import gpu_engine
    return hasattr(gpu_engine.module(), 'render_paint')


def can(feature) -> bool:
    """Whether the kernel here has ``'smudge'`` (brushes that smudge) or ``'clone'`` (clone stamps)."""
    from . import gpu_engine
    return feature in getattr(gpu_engine.module(), 'PAINT_FEATURES', ())


def kernel_with(feature):
    """The kernel; RuntimeError in plain words when it is too old for ``feature``."""
    kernel = _kernel()
    if feature not in getattr(kernel, 'PAINT_FEATURES', ()):
        what = {'smudge': '会涂抹的笔刷', 'clone': '仿制图章'}[feature]
        raise RuntimeError(tr('这份动效内核还画不了{what}；请重新构建或安装完整版本', what=tr(what)))
    return kernel


def _register_brush(kernel, sha) -> None:
    if not kernel.brush_registered(sha):
        raw = _bundled_texts().get(sha) or _read(f'{sha}{PRESET_SUFFIX}')
        if not can('smudge') and smudges(sha):
            kernel_with('smudge')
        kernel.register_brush(sha, raw.decode('utf-8'))


def stroke_key(stroke) -> str:
    """The stroke's name in the kernel; registers the stroke when it is not there yet."""
    kernel = _kernel()
    with _lock:
        hit = _keys.get(id(stroke))
    if hit is not None and hit[0] is stroke and kernel.stroke_registered(hit[1]):
        return hit[1]
    key, text = cp.kernel_stroke(stroke)
    if not kernel.stroke_registered(key):
        if stroke['tool'] == 'clone':
            kernel_with('clone')
        if stroke['preset']:
            _register_brush(kernel, stroke['preset'])
        kernel.register_stroke(key, text)
    return _remember(_keys, id(stroke), (stroke, key), 4 * cp.MAX_STROKES)[1]


def strokes_at(layer, source_ms) -> tuple:
    """The strokes of the drawing shown at ``source_ms``."""
    shown = cp.drawing_at(layer, source_ms)
    return () if shown is None else get_strokes(shown['strokes'])


def describe(layer, source_ms) -> str:
    """One moment as the JSON ``render_paint`` takes; the strokes and the pictures it names are registered. On
    the Studio's GUI thread it can hold a stand-in for a frame that is still being read: ``paint_sources``."""
    from . import paint_sources
    paint_sources.begin()
    return json.dumps(cp.frame_at(layer, strokes_at(layer, source_ms), source_ms, stroke_key,
                                  lambda stroke: paint_sources.picture_of(layer, stroke, source_ms)), separators=(',', ':'))


def describe_onion(layer, source_ms, **options) -> str | None:
    """The neighbouring drawings as the JSON ``render_onion`` takes, or None when there is none to show.
    ``options`` are those of ``content_paint.onion``. For the editor only: nothing that draws a layer calls it."""
    skins = []
    for skin in cp.onion(layer, source_ms, **options):
        strokes = get_strokes(cp.drawing_of(layer, skin['drawing'])['strokes'])
        strokes = [stroke for stroke in strokes if stroke['tool'] != 'clone']       # a skin has no time, so no source
        if strokes:
            skins.append(dict(strokes=[stroke_key(stroke) for stroke in strokes], opacity=skin['opacity'], tint=skin['tint']))
    return json.dumps(dict(v=cp.FRAME_VERSION, size=layer['doc']['size'], skins=skins), separators=(',', ':')) if skins else None


def onion_picture(layer, source_ms, width, height, layout='bgra_premul', **options):
    """The onion skin as a kernel picture (a buffer, ``QImage.Format_ARGB32_Premultiplied`` by default), or None."""
    text = describe_onion(layer, source_ms, **options)
    return None if text is None else _kernel().render_onion(text, width, height, layout)


# ---------------------------------------------------------------- drawing and undoing

DEFAULT_RECORD = dict(filter='one_euro', min_cutoff=1.5, beta=.02, catch_up=True, pressure='device')


class LiveStroke:
    """A stroke while the pen is down: ``add`` on every move, ``finish`` when it is lifted.

    ``picture`` is the whole layer with the stroke on it, ``width * height * 4`` bytes at the layer's own size,
    read without a copy: ``QImage(live.picture, live.width, live.height, live.width * 4,
    QImage.Format_ARGB32_Premultiplied)``, made once. Use it from the thread that calls ``add``."""

    def __init__(self, layer, source_ms, brush, record=None, layout='bgra_premul', media=None):
        kernel = _kernel()
        self.record = dict(DEFAULT_RECORD, **(record or {}))
        self._brush = cp.clean_stroke(dict(brush, samples=[[0] * 7]))
        if self._brush['preset']:
            _register_brush(kernel, self._brush['preset'])
        base, more = describe(layer, source_ms), ()
        if self._brush['tool'] == 'clone':
            from . import paint_sources
            kernel_with('clone')
            holder = layer if media is None else dict(layer, doc=dict(layer['doc'], media=media))
            with paint_sources.exact():             # nothing to copy from is said now, not after the stroke
                more = (paint_sources.picture_of(holder, self._brush, source_ms),)
        self.picture = kernel.begin_stroke(cp.canonical(cp.kernel_style(self._brush)), cp.canonical(self.record),
                                           base, layout, *more)
        self.width, self.height = self.picture.width, self.picture.height

    def add(self, samples):
        """Pen events ``(x, y, pressure 0..1, tilt_x, tilt_y, rotation in degrees, time in ms)``, positions in
        layer pixels, times on any clock. Returns the box to repaint, ``(x, y, width, height)``, or None."""
        return self.picture.add(samples)

    def finish(self):
        """(box to repaint or None, the stroke to store, or None when there were no events)."""
        box, samples = self.picture.finish()
        samples = json.loads(samples)
        return box, dict(self._brush, samples=samples, smooth=self.record) if samples else None


def begin_stroke(layer, source_ms, brush, record=None, layout='bgra_premul', media=None) -> LiveStroke:
    """The pen goes down. ``brush`` is a stroke without samples (``content_paint``), ``record`` the smoothing
    (``DEFAULT_RECORD``; for a mouse ``pressure='simulate'``). ``media``: the ``doc['media']`` a clone stamp's
    source is in, when ``layer`` is an empty sheet and not the layer itself."""
    return LiveStroke(layer, source_ms, brush, record, layout, media)


def expanded_layer(layer, size):
    """Translate every distinct drawing once, without changing the old stroke files or timing."""
    old = layer['doc']['size']
    shift = tuple(round((n - o) * 32) for n, o in zip(size, old))

    def move(stroke):
        dx, dy = shift
        made = dict(stroke, samples=[[x+dx, y+dy, *rest] for x, y, *rest in stroke['samples']])
        if stroke['tool'] == 'clone':
            # The clone reads p + offset in the source. Its destination p moved, its source did not.
            made['offset'] = [pos-delta for pos, delta in zip(stroke['offset'], shift)]
            source = stroke['source']
            if 'media' in source and 'fit_size' not in source:
                made['source'] = dict(source, fit_size=list(old))
        return cp.clean_stroke(made)

    mapped, drawings = {None: None}, []
    for drawing in layer['doc']['drawings']:
        sha = drawing['strokes']
        if sha not in mapped:
            mapped[sha] = put_strokes(move(stroke) for stroke in get_strokes(sha))
        drawings.append(dict(drawing, strokes=mapped[sha]))
    return cp.clean(dict(layer, doc=dict(layer['doc'], size=list(size), drawings=drawings)))


def set_strokes(layer, drawing_id, strokes):
    """Stores ``strokes`` as the drawing's and returns the new layer value for ``effects['contentLayer']``."""
    strokes = tuple(strokes)
    for sha in {stroke['preset'] for stroke in strokes if stroke.get('preset')}:
        _keep_brush(sha)
    return cp.with_strokes(layer, drawing_id, put_strokes(strokes), strokes)


def add_stroke(layer, drawing_id, stroke):
    """``set_strokes`` with one more stroke on top."""
    return set_strokes(layer, drawing_id, (*get_strokes(cp.drawing_of(layer, drawing_id)['strokes']), stroke))


def change_strokes(layer, drawing_id, ids, **changes):
    """Changes fields of some strokes (``duration='write_on', t0=...``, ``color=...``)."""
    ids = set(ids)
    strokes = get_strokes(cp.drawing_of(layer, drawing_id)['strokes'])
    return set_strokes(layer, drawing_id, [cp.clean_stroke(dict(stroke, **changes)) if stroke['id'] in ids else stroke
                                           for stroke in strokes])


def set_fps(layer, fps):
    """Changes the layer's frame rate, and with it how long single-frame strokes show."""
    layer = cp.with_fps(layer, fps)
    ends = {item['id']: max((cp.stroke_end(stroke, layer['doc']['fps']) for stroke in get_strokes(item['strokes'])), default=0.)
            for item in layer['doc']['drawings']}
    return cp.with_fps(layer, fps, ends)


# ---------------------------------------------------------------- with a project

def _clip_effects(payload):
    """The effects of every video clip in a project dictionary, nested sequences' included."""
    state = payload.get('studio_state') if isinstance(payload, Mapping) else None
    nests = state.get('nestedSequences') if isinstance(state, Mapping) else None
    holders = [payload, *(nests.values() if isinstance(nests, Mapping) else ())]
    for holder in holders:
        tracks = holder.get('video_tracks') if isinstance(holder, Mapping) else None
        for track in tracks if isinstance(tracks, (list, tuple)) else ():
            clips = track.get('clips') if isinstance(track, Mapping) else None
            for clip in clips if isinstance(clips, (list, tuple)) else ():
                if isinstance(clip, Mapping):
                    yield clip.get('effects')


def referenced(payload) -> set:
    """The drawings the clips of a project dictionary name; its undo history's older ones are not among them."""
    found = set()
    for effects in _clip_effects(payload):
        value = effects.get(cp.KEY) if isinstance(effects, Mapping) else None
        if not isinstance(value, Mapping) or value.get('kind') != cp.KIND:
            continue
        doc = value.get('doc')
        drawings = doc.get('drawings') if isinstance(doc, Mapping) else None
        for item in drawings if isinstance(drawings, (list, tuple)) else ():
            if isinstance(item, Mapping) and cp.is_sha(item.get('strokes')):
                found.add(item['strokes'])
    return found


def files_of(sha) -> tuple:
    """The names of every file the drawing ``sha`` needs, its own last, so a copy that stops halfway never has
    a drawing without its parts."""
    hit = _needs.get(sha)
    if hit is None:
        data = _load(sha)
        def parts(data):
            return ({f'{preset}{PRESET_SUFFIX}' for preset in data['presets']} |
                    {f'{still}{STILL_SUFFIX}' for still in data.get('stills', ())})
        names = parts(data)
        for block in data['blocks']:
            names |= {f'{block}{SUFFIX}'} | parts(_load(block))
        hit = _needs[sha] = (*sorted(names), f'{sha}{SUFFIX}')
    return hit


def _sizes(folder) -> dict:
    try:
        with os.scandir(folder) as entries:
            return {entry.name: entry.stat().st_size for entry in entries}
    except OSError:
        return {}


def _history(journal, folders) -> set:
    """Drawings the undo history ``journal`` names that one of ``folders`` has."""
    if journal is None:
        return set()
    try:
        from ..projects import edit_journal
        texts = edit_journal.texts_mentioning(journal, cp.ENGINE.partition('@')[0])
        named = {sha for text in texts for sha in _HEX_RUN.findall(text)}
        held = set().union(*(_sizes(folder) for folder in folders)) if named else ()
        return {sha for sha in named if f'{sha}{SUFFIX}' in held}
    except Exception:
        _log.exception('撤销历史读不出来，这次只处理片段现在用的笔画')
        return set()


def _copy(shas: Iterable, source, target) -> list:
    """Copies what the drawings need from ``source`` to ``target``. Returns the drawings it could not complete.
    A file of the right size is taken to be there: names say what is inside and files are never rewritten."""
    here, there, failed = _sizes(source), _sizes(target), []
    for sha in shas:
        try:
            for name in files_of(sha):
                size = here.get(name)
                if size is not None and there.get(name) == size:
                    continue
                if size is None and name in there:
                    continue
                raw = (source / name).read_bytes()
                try:
                    _unpacked(name, raw)
                except ValueError:
                    if name in there:
                        _unpacked(name, (target / name).read_bytes())       # the one already there is the good one
                        continue
                    raise
                write_bytes_atomic(target / name, raw)
                there[name] = len(raw)
        except (OSError, ValueError, KeyError, TypeError, PaintStoreError) as exc:
            _log.warning('画稿 %s 没能从 %s 拷到 %s：%s', sha, source, target, exc)
            failed.append(sha)
    return failed


def _folder_key(folder) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(folder)))


def export_for_save(payload, target, journal=None) -> list:
    """Copies the drawings ``payload`` and its undo history ``journal`` name next to the project file
    ``target``. Returns those that could not be copied; they stay in the library, the save goes on, and
    ``export_failures`` says so until a later save succeeds."""
    from ..storage.project_folder import project_folder_for
    folder, library = project_folder_for(target), library_root()
    failed = _copy(sorted(referenced(payload) | _history(journal, [library])), library, folder / PROJECT_FOLDER)
    with _lock:
        if failed:
            _failures[_folder_key(folder)] = tuple(failed)
        else:
            _failures.pop(_folder_key(folder), None)
    if failed:
        _log.warning('工程 %s 有 %d 张画稿没能写进工程文件夹（本机资料库里留着，保存照常完成）', target, len(failed))
    return failed


def export_failures(project_path) -> tuple:
    """The drawings the latest save next to ``project_path`` could not copy in this run."""
    from ..storage.project_folder import project_folder_for
    with _lock:
        return _failures.get(_folder_key(project_folder_for(project_path)), ())


def adopt_for_open(payload, project_path, journal=None) -> None:
    """Copies the drawings ``payload`` and its undo history name from the project's folder to the library, so
    a save elsewhere has them, and looks in that folder too from now on."""
    from ..storage.project_folder import project_folder_for
    from . import paint_sources
    if isinstance(payload, Mapping):
        paint_sources.know(payload.get('media_pool'))       # where the films are that clone stamps follow
    folder = project_folder_for(project_path) / PROJECT_FOLDER
    if not folder.is_dir():
        return
    with _lock:
        if folder not in _folders:
            _folders.append(folder)
    held = _sizes(folder)
    wanted = {sha for sha in referenced(payload) | _history(journal, [folder]) if f'{sha}{SUFFIX}' in held}
    for sha in sorted(wanted):
        try:
            for name in files_of(sha):                      # reading one finds it here and copies it
                if not (library_root() / name).is_file():
                    _read(name)
        except (ValueError, KeyError, TypeError, PaintStoreError) as exc:
            _log.warning('工程里的画稿 %s 没有拷进资料库：%s', sha, exc)


def forget() -> None:
    """Drops everything kept in memory (tests, a rebuilt kernel). Files stay."""
    with _lock:
        for cache in (_texts, _keys, _drawings, _stored, _needs, _failures):
            cache.clear()
        _folders.clear()
    _every_bundled_brush.cache_clear()
    _bundled_texts.cache_clear()
    smudges.cache_clear()
    from . import paint_sources
    paint_sources.forget()
