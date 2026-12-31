"""Put a cut sheet on a timeline that already has the last one (2026-12-22).

Before this, everything the last sheet had made was taken off and placed again, so ids, effects and whatever a person
had changed were lost with every round. Now each item of the sheet is one clip or sound, found again by its key
(``shot/role/id``) in the AI's table, and every value the sheet owns is looked at three ways: what the last sheet gives
on the captions as they are now, what the new one gives, and what is on the timeline.

- The same in both sheets: left alone, whoever changed it since.
- Already so on the timeline: left alone.
- A person changed it: kept and reported, unless they named the item (``asked``).
- Else written into the clip that is there. Its id, effects and keyframes stay.

What a person deleted is not put back. What the new sheet no longer has is removed, unless a person worked on it.

``update`` works on a private copy of the media graph; ``cut_compile`` makes one undo step of it and writes the rows of
the list. ``adopt`` fills the table for a project the released versions cut, where only the sheet's file says which clip
is what.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from ..projects.studio_project import VideoClip, borrowed_record, sync_linked_av_contract
from . import cut_board as cb, cut_compile as cc, cut_sheet as cs, edit_ledger as el
from .studio_transitions import KEY as TRANSITIONS
from .video_keyframes import FX, MOTION

LEAST_MS = 200                  # what is left of a picture that has to give way; shorter is a flash, not a shot
TIMES = ('start', 'end', 'in', 'out', 'rate')
CONTENT = 'e.contentLayer'
# Effects that name moments of the footage: with other footage under them they mean something else.
TIMED = (FX, MOTION, 'pip_keyframes', 'object_masks', 'redactions', 'layer3d', 'camera3d')
WORDS = {'picture': '画面', 'title': '字卡', 'image': '图片', 'placeholder': '占位', 'box': '方框', 'sound': '音效',
         'music': '配乐'}
PICTURE, IMAGES, TITLES = (cc.VIDEO_TRACKS[role] for role in ('picture', 'image', 'title'))


@dataclass
class Outcome:
    """What putting a sheet on the timeline did. The lists are for people and the AI, one sentence each."""
    clips: dict = field(default_factory=dict)       # {clip id: what it is}, as the sheet's file keeps it
    kept: list = field(default_factory=list)        # changes of the sheet not made, because a person changed that
    removed: list = field(default_factory=list)     # what the sheet no longer has
    review: list = field(default_factory=list)      # made, and worth a look
    rows: list = field(default_factory=list)        # for ``Writing.note_each``


@dataclass
class _Write:
    """One clip this update made or changed."""
    spot: cs.Placement
    clip: object
    home: object = None                             # the track it was on; None for a new one
    names: set | None = None                        # the fields written; None for a new one
    over: set = field(default_factory=set)          # those a person had changed
    ids: set = field(default_factory=set)
    times: tuple | None = None                      # (start, end, source in, rate) to put it at, once all are off
    was: tuple | None = None                        # the same, before
    note: str = ''


# ---------------------------------------------------------------- what the sheet says, as fields of the table

def _kind(spot) -> str:
    return spot.item['kind'] if spot.role == 'layer' else spot.role


def _made(spot) -> str:
    """The kind of generated layer an item is, '' when it shows a file."""
    return {'title': 'text', 'placeholder': 'text', 'box': 'shape'}.get(_kind(spot), 'text' if 'placeholder' in spot.item else '')


def _card(spot, size) -> tuple:
    """All that decides how a generated layer looks."""
    item = spot.item
    if _kind(spot) == 'box':
        return ('box', *size, *item['rect'], item['color'], item['width'])
    if spot.role == 'picture':
        return ('missing', *size, item['placeholder'])
    return (item['kind'], *size, item['text'], item.get('size') or 0, item['scale'], *item['pos'], item.get('color') or '',
            item.get('style') or '', item.get('anim') or '')


def _spec(spot, sheet, files) -> dict:
    """The values the sheet gives an item. A file is named by its path and a generated layer by its kind, because the
    pool's ids are not in the sheet."""
    item, kind, made = spot.item, _kind(spot), _made(spot)
    spec = {'start': spot.start_ms, 'end': spot.end_ms, 'in': spot.source_in_ms, 'out': spot.source_out_ms,
            'rate': float(spot.speed), 'asset': made or files.get(spot.media, '')}
    if made:
        spec.update({'in': 0, 'out': spot.end_ms - spot.start_ms, 'rate': 1., CONTENT: _card(spot, sheet['size'])})
    if kind in ('sound', 'music'):
        return dict(spec, gain=float(item.get('gain') or 0.))
    if kind == 'picture':
        sound = item.get('audio', 'off')
        gain = item.get('gain')
        spec.update({'audio': sound != 'off', 't.opacity': item.get('opacity', 1.),
                     't.fit_mode': 'contain' if made else item.get('fit') or 'cover',
                     'gain': None if sound == 'off' else float(gain if gain is not None else cs.DUCK_DB if sound == 'duck' else 0.)})
        return spec
    x, y = item['pos'] if kind == 'image' else (.5, .5)
    scale = item['scale'] if kind == 'image' else 1.
    spec.update({'t.position_x': x, 't.position_y': y, 't.scale_x': scale, 't.scale_y': scale,
                 't.opacity': 1. if kind == 'box' else item['opacity'], 't.fit_mode': 'contain'})
    return spec


def _specs(lay) -> dict:
    """``{key: spec}`` of a layout; empty when there is none."""
    if lay is None:
        return {}
    files = {key: cc.same_file(entry['path']) for key, entry in lay.sheet['media'].items()}
    return {spot.key: _spec(spot, lay.sheet, files) for spot in lay.placements}


def _timed(effects) -> list:
    return [name for name in TIMED if (effects or {}).get(name)]


def timed_effects(state, ledger) -> list:
    """Keys of the sheet's items whose clips have effects, keyframes or masks on them."""
    rows = {key: state.rows.get((item['kind'], item['id'])) for key, item in ledger['objects'].items() if cs.is_item_key(key)}
    return [key for key, row in rows.items() if row and _timed(row['clip'].get('effects'))]


# ---------------------------------------------------------------- the generated layers

def _text_layer(size, text, *, font_px, color, stroke=True, plate=None, pos=(.5, .5)):
    from .content_text import clean, new_layer
    layer = new_layer(*size, text)
    doc = layer['doc']
    doc['style']['size'] = float(font_px)
    doc['frame'].update(x=size[0] * pos[0], y=size[1] * pos[1])
    doc['paint']['fill'].update(on=True, color=color)
    if stroke:
        doc['paint']['strokes'] = [dict(on=True, color='#000000', opacity=1., gradient=None, width=max(4., font_px / 12),
                                        join='round')]
    else:
        doc['paint']['strokes'] = []
    if plate:
        doc['paint']['plate'].update(on=True, **plate)
    return clean(layer)


def _title_preset(layer, item, length):
    """A title's ``style`` (a one-click look of the text card) and ``anim`` (a one-click entrance), as the
    text card makes them, so they stay editable there; ``color`` still wins over the look's fill."""
    from . import text_presets as tp
    look, anim = cs.title_look(item.get('style')), cs.title_anim(item.get('anim'))
    if look:
        layer = tp.apply_look(layer, look)
        if item.get('color'):
            layer['doc']['paint']['fill'].update(color=item['color'], gradient=None)
    if anim:
        start, end = tp.default_span(layer, anim, 0, 0, length)
        layer = tp.apply_anim(layer, anim, start, end)
    return layer


def _box_layer(size, rect, color, width):
    from .content_shapes import clean, new_item
    w, h = size
    x, y, bw, bh = rect
    item = new_item(dict(type='rect', cx=(x + bw / 2) * w, cy=(y + bh / 2) * h, w=bw * w, h=bh * h, r=8.), name='方框')
    item['fill']['on'] = False
    item['stroke'].update(on=True, color=color, width=float(width))
    return clean(dict(kind='shape', doc=dict(version=1, size=[float(w), float(h)], items=[item])))


def _content(spot, size, length) -> dict:
    """The text or shape layer an item is."""
    item, kind = spot.item, _kind(spot)
    if kind == 'picture':
        return _text_layer(size, item['placeholder'], font_px=72, color='#ffd60a', stroke=False,
                           plate=dict(color='#1c1c1e', opacity=.9, pad_x=48., pad_y=28., r=16.))
    if kind == 'placeholder':
        return _text_layer(size, item['text'], font_px=(item.get('size') or 44) * item['scale'], color='#ffd60a',
                           stroke=False, pos=item['pos'],
                           plate=dict(color='#1c1c1e', opacity=.88, pad_x=30., pad_y=18., r=14.))
    if kind == 'title':
        return _title_preset(_text_layer(size, item['text'], font_px=(item.get('size') or 96) * item['scale'],
                                         color=item.get('color') or '#ffffff', pos=item['pos']), item, length)
    return _box_layer(size, item['rect'], item['color'], item['width'])


def _plain(value):
    """A layer without the ids its parts get anew each time it is made."""
    if isinstance(value, dict):
        return {name: _plain(entry) for name, entry in value.items() if name != 'id'}
    return [_plain(entry) for entry in value] if isinstance(value, (list, tuple)) else value


def _text_of(clip) -> str:
    doc = (((getattr(clip, 'effects', None) or {}).get('contentLayer') or {}).get('doc') or {})
    return str(doc.get('text') or '')


# ---------------------------------------------------------------- words

def _line(text) -> str:
    first = str(text).strip().splitlines()[0] if str(text).strip() else ''
    return first[:20] + ('…' if len(first) > 20 else '')


def _shows(spot, media, times=None) -> str:
    """What an item shows: a title's words, or the footage with the part of it."""
    made = _made(spot)
    if made:
        return _line(spot.item.get('text') or spot.item.get('placeholder') or '')
    name = cb.short_name(spot.media, media.get(spot.media))
    start, end, inside, rate = times or (spot.start_ms, spot.end_ms, spot.source_in_ms, spot.speed)
    if spot.role != 'picture' or cc.is_still(media[spot.media]['path']):
        return name
    return f'{name} {cs.short_time(inside)}–{cs.short_time(inside + round((end - start) * rate))}'


# ---------------------------------------------------------------- the update

def _files_of(pool):
    """The files of the media pool, to find a sheet's among them. Generated layers are left out: looking up a path costs
    a disk access, and a hundred titles would be half a second."""
    from .studio_media_pool import MediaAssetLookup
    lookup = MediaAssetLookup([])
    lookup.pool = pool
    for asset in pool:
        if not cc._generator_of(asset):
            lookup.add(asset)
    return lookup


class _Update:
    def __init__(self, working, sheet, identities, ledger, asked, generated_dir, loose, placements=(), who='你'):
        self.working, self.sheet, self.identities, self.table = working, sheet, identities, ledger
        self.placements, self.who = placements, who
        self.asked, self.generated_dir, self.loose = set(asked), generated_dir, max(loose, el.SLACK_MS)
        self.state = el.capture(working, ledger)
        self.objects = {key: item for key, item in ledger['objects'].items() if cs.is_item_key(key)}
        self.assets = {asset.asset_id: asset for asset in working.media_pool}
        self.lookup, self.files = _files_of(working.media_pool), {}
        self.numbers = {shot['id']: f'第 {number} 镜' for number, shot in enumerate(sheet['shots'], 1)}
        self.frame = 1000 / sheet['fps']
        self.gains, self.emptied, self.writes, self.out = {}, set(), [], Outcome()

    # ---- finding and saying
    def tracks(self):
        return [*self.working.video_tracks, *self.working.audio_tracks]

    def find(self, clip_id):
        return next(((track, clip) for track in self.tracks() for clip in track.clips if clip.id == clip_id), (None, None))

    def family(self, item) -> list:
        """The ids of an item's pieces that are on the timeline, itself first."""
        if item['kind'] == 'video':
            return sorted(self.state.family(item['id']), key=lambda identity: identity != item['id'])
        return [item['id']] if (item['kind'], item['id']) in self.state.rows else []

    def is_asked(self, key) -> bool:
        return key in self.asked or key.partition('/')[0] in self.asked

    def label(self, key, about) -> str:
        shot = key.partition('/')[0]
        where = '' if shot == cs.MUSIC else self.numbers.get(shot, f'镜头 {shot}') + ' '
        return where + WORDS.get(about, '片段')

    def tell(self, listed, spot, words):
        """One sentence about an item that stays on the timeline; the key is what ``asked`` takes."""
        shown = _shows(spot, self.sheet['media']) if _made(spot) else ''
        listed.append(f'{spot.key} {self.label(spot.key, _kind(spot))}{f"「{shown}」" if shown else ""}：{words}')

    # ---- comparing
    def differs(self, name, first, second) -> bool:
        if name in TIMES[:4]:
            return abs(first - second) > (el.SLACK_MS if name == 'in' else self.loose)
        return not el.same(first, second)

    def is_made(self, row) -> str:
        """The kind of generated layer a row shows now, '' for a file."""
        asset = self.assets.get(row['clip']['asset_id'])
        return cc._generator_of(asset).get('kind', '')

    def has_sound(self, asset_id) -> bool:
        asset = self.assets.get(asset_id)
        return asset is not None and bool(asset.audio_metadata.get('has_audio'))

    def already(self, name, spot, spec, row, now) -> bool:
        """Whether the timeline already has a value of the sheet."""
        if name == 'asset':
            asset = self.assets.get(row['clip']['asset_id'])
            return self.is_made(row) == _made(spot) and bool(
                _made(spot) or asset is not None and cc.same_file(asset.canonical_source) == spec['asset'])
        if name == CONTENT:
            return _plain(_content(spot, self.sheet['size'], spec['end'] - spec['start'])) == _plain(now.get(CONTENT))
        if name == 'gain' and spec[name] is None:
            return True                     # no sound: nothing to set
        if name in ('audio', 'gain') and spot.role == 'picture' and not self.has_sound(row['clip']['asset_id']):
            return True
        return now.get(name) is not None and not self.differs(name, spec[name], now[name])

    def existing(self, spot, spec, said):
        """One item that has been on the timeline: write what the AI changed and no person did."""
        item, asked = self.objects.get(spot.key), self.is_asked(spot.key)
        hand = el.hand(self.state, item) if item else {'gone'}
        family = self.family(item) if item else []
        mine = set() if asked else hand                         # what is a person's and stays
        if not family:
            if asked:
                for row in self.table['unwanted']:
                    row['keys'] = [key for key in row.get('keys') or () if key != spot.key]
                self.place(spot, spec, note='（你删掉过，按你说的放回来）')
            elif self.changed(spec, said):
                self.tell(self.out.kept, spot, el.told({'gone'}, self.who) + '，没有放回来')
            return
        track, clip = self.find(family[0])
        row = self.state.rows[item['kind'], clip.id]
        now = el.fields(item['kind'], row)
        if len(family) > 1:                 # cut by a drop of the sheet's own, or by a person and named
            now['end'] = max(self.state.rows[item['kind'], identity]['clip']['timeline_out_ms'] for identity in family)
        # The file a card stood for may be there now: then all of the item is news, though the sheet says the same.
        turned_up = not _made(spot) and self.is_made(row) and 'asset' not in hand
        wanted = set(spec) if asked or turned_up or not said else self.changed(spec, said)
        wanted = {name for name in wanted if not self.already(name, spot, spec, row, now)}
        if len(family) > 1 and asked:
            wanted.update(TIMES)
        if not wanted:
            return
        if track.locked or wanted & {*TIMES, 'asset', 'audio', 'gain'} and self.sound_locked(track, '' if 'audio' in wanted else clip.id):
            return self.tell(self.out.kept, spot, f'「{track.name}」轨道锁着，没有动')
        if 'split' in hand and not asked:
            return self.tell(self.out.kept, spot, el.told(hand, self.who) + '，没有动')
        blocked = wanted & mine
        if 'asset' in blocked:
            blocked |= wanted & {'in', 'out', 'rate'}           # the times of other footage
        elif 'asset' in wanted:
            wanted |= {'in', 'rate'} | ({'audio', 'gain', CONTENT} & set(spec)) - mine
            blocked -= {'in', 'rate'}
        if blocked - {'out'}:
            self.tell(self.out.kept, spot, el.told(blocked - {'out'}, self.who) + '，没有动')
        names = wanted - blocked
        times = self.times(spec, now, names, mine)
        write = _Write(spot, clip, track, names - set(TIMES), over=(wanted | {'split'}) & hand if asked else set(),
                       ids=set(family))
        was = (now['start'], now['end'], now['in'], now['rate'])
        apart = any(not sound.linked_video_clip_id for _track, sound in el.sounds_of(self.working).get(clip.id, ()))
        if self.moved(was, times) or len(family) > 1 and names & set(TIMES):
            write.times, write.was = times, was
            if abs(times[2] - now['in']) > el.SLACK_MS or not el.same(times[3], now['rate']):
                write.names.add('in')
            self.lift(write, family, item)
        if write.names or write.times:
            if write.names & {'in', 'asset'} and apart:
                self.tell(self.out.review, spot, f'原声{self.who}分离出来过，画面换了一段，那段声音还是原来的')
            self.dress(write, spec, write.names)
            self.writes.append(write)

    def sound_locked(self, track, clip_id='') -> bool:
        """The sound of this picture is on a track the person locked by itself."""
        from .studio_media_pool import linked_sound_locked
        return linked_sound_locked(self.working, track.id, clip_id)

    def changed(self, spec, said) -> set:
        """The values that are in none of the sheets the AI may have started from."""
        return {name for name in spec if said and all(name not in old or self.differs(name, spec[name], old[name])
                                                      for old in said)}

    @staticmethod
    def moved(was, now) -> bool:
        return any(abs(a - b) > el.SLACK_MS for a, b in zip(was[:3], now[:3])) or not el.same(was[3], now[3])

    def times(self, spec, now, names, hand) -> tuple:
        """``(start, end, source in, rate)`` for a clip: the sheet's where it changed them, else what is there."""
        start, end, inside, rate = now['start'], now['end'], now['in'], now['rate']
        if names & {'in', 'out', 'rate', 'asset'}:
            fresh = 'asset' in names
            inside = spec['in'] if fresh or 'in' not in hand else inside
            rate = spec['rate'] if fresh or 'rate' not in hand else rate
        if 'start' in hand:                         # a person put it there: their moment and their length
            return start, end, inside, rate
        length = end - start
        start = spec['start'] if 'start' in names else start
        if 'end' in names:
            end = spec['end']
        elif 'end' in hand and 'start' in names:
            end = start + length
        return start, max(end, start + LEAST_MS), inside, rate

    # ---- changing
    def lift(self, write, family, item):
        """Take a clip off its track until every other is off too, and join what a cut had split."""
        for identity in family:
            track, clip = self.find(identity)
            track.clips.remove(clip)
            self.emptied.add(track.id)
            if clip is not write.clip:
                self.silence(identity)
        item.pop('pieces', None)

    def silence(self, clip_id):
        """Drop the sound linked to a picture that is gone or shows something else."""
        for track in self.working.audio_tracks:
            left = [clip for clip in track.clips if clip.linked_video_clip_id != clip_id]
            if len(left) != len(track.clips):
                track.clips = left
                self.emptied.add(track.id)

    def file(self, key):
        """The pool's entry of a media key, added when it is new."""
        if key not in self.files:
            from .studio_media_pool import add_media_asset
            path, identity = self.sheet['media'][key]['path'], self.identities[key]
            duration, video, audio = cc._metadata(path, identity)
            self.files[key] = asset = add_media_asset(
                self.working, path, fingerprint=str(identity.get('fingerprint') or ''), duration_ms=duration,
                video_metadata=video, audio_metadata=audio, materialize_audio=False, lookup=self.lookup)
            self.assets[asset.asset_id] = asset
        return self.files[key]

    def generated(self, spot, length):
        from .media_generators import GeneratorSpec
        made, size = _made(spot), self.sheet['size']
        asset = GeneratorSpec(made, width=size[0], height=size[1], duration_ms=max(1000, length),
                              shape='rect' if made == 'shape' else '').asset(self.generated_dir)
        asset.display_name = self.card_name(spot)
        self.working.media_pool.append(asset)
        self.assets[asset.asset_id] = asset
        return asset

    @staticmethod
    def card_name(spot) -> str:
        """What the media pool calls a generated layer."""
        text = spot.item.get('text') or spot.item.get('placeholder') or ''
        return {'title': f'字卡：{text}', 'box': '方框'}.get(_kind(spot), text)[:120]

    def dress(self, write, spec, names):
        """Give a clip the named values of the sheet, all but its times."""
        spot, clip = write.spot, write.clip
        start, end = write.times[:2] if write.times else (clip.timeline_in_ms, clip.timeline_out_ms)
        if 'asset' in names:
            clip.asset_id = (self.generated(spot, end - start) if _made(spot) else self.file(spot.media)).asset_id
            self.silence(clip.id)
            if CONTENT not in spec and spot.role in ('picture', 'layer'):
                clip.effects.pop('contentLayer', None)
        for name in names:
            group, _, rest = name.partition('.')
            if group == 't' and rest:
                setattr(clip.transform, rest, spec[name])
        if CONTENT in names:
            clip.effects = dict(clip.effects, contentLayer=_content(spot, self.sheet['size'], end - start))
            asset = self.assets[clip.asset_id]
            if not any(other.asset_id == asset.asset_id and other is not clip
                       for track in self.working.video_tracks for other in track.clips):        # a person's copy shares it
                asset.display_name = self.card_name(spot)
        if spot.role in ('sound', cs.MUSIC):
            clip.gain_db = spec['gain'] if 'gain' in names else clip.gain_db
            return
        if 'audio' in names:
            clip.audio_enabled = spec['audio'] and self.has_sound(clip.asset_id)
        if names & {'audio', 'gain'} and spec.get('gain') is not None:
            self.gains[clip.id] = spec['gain']

    def place(self, spot, spec, note=''):
        """An item that is not on the timeline yet."""
        import uuid
        times = (spec['start'], spec['end'], spec['in'], spec['rate'])
        if spot.role in ('sound', cs.MUSIC):
            from ..projects.studio_project import AudioClip, _primary_stream_of
            asset = self.file(spot.media)
            clip = AudioClip('audio-' + uuid.uuid4().hex[:12], asset.asset_id, stream_index=_primary_stream_of(asset))
        else:
            clip = VideoClip('clip-' + uuid.uuid4().hex[:12], '', audio_enabled=False)
        write = _Write(spot, clip, names=None, ids={clip.id}, times=times, note=note)
        self.dress(write, spec, set(spec) - {'asset'} if clip.asset_id else set(spec))
        self.writes.append(write)

    def drop_missing(self, new, old):
        """Take off what the sheet no longer has; what a person worked on stays, and that is said once."""
        written = set(cs.item_keys(self.sheet))
        for key, item in self.objects.items():
            # Still there; or it was not laid out last time either: its file is away today, or it was kept then.
            if key in new or key not in old and (key in written or old and not self.is_asked(key)):
                continue
            hand, pieces = el.hand(self.state, item), [self.find(identity) for identity in self.family(item)]
            if not pieces:
                continue
            about, clip = item.get('about', ''), pieces[0][1]
            words, shown = self.label(key, about), _line(cc.clip_name(clip, self.assets.get(clip.asset_id)))
            if any(track.locked or self.sound_locked(track, clip.id) for track, clip in pieces):
                self.out.kept.append(f'{key} {words}「{shown}」：轨道锁着，没有拿掉')
            elif hand and not self.is_asked(key):
                self.out.kept.append(f'{key} {words}「{shown}」：{el.told(hand, self.who)}，留着没有拿掉')
            else:
                for track, clip in pieces:
                    track.clips.remove(clip)
                    self.emptied.add(track.id)
                    self.silence(clip.id)
                self.out.removed.append(f'{key} {words}「{shown}」')
                self.out.rows.append(dict(what=f'{words}：拿掉「{shown}」', shot=item.get('shot', ''), about=about,
                                          only={clip.id for _track, clip in pieces}))

    # ---- room on the tracks
    def track(self, name):
        """The picture track of this name; a new one goes where pictures < images < titles < the AI's effects holds."""
        found = next((track for track in self.working.video_tracks if track.name == name), None)
        if found is not None:
            return found
        from .studio_media_pool import create_video_track, insert_video_track, primary_video_track_id
        track = create_video_track(self.working, name, synchronize=False)
        order = [PICTURE, IMAGES, TITLES]
        above = order[order.index(name) + 1:] if name in order else []
        lanes = [lane for lane in self.working.video_tracks if lane is not track]
        # Under the effects on top (production_effects.EFFECT_TRACK), but not under a person's track above them.
        top = next((at for at in range(len(lanes), 0, -1) if lanes[at - 1].name != 'AI 效果'), 0)
        place = next((at for at, lane in enumerate(lanes) if lane.name in above), top)
        insert_video_track(lanes, track, place, primary_video_track_id(self.working))
        self.working.video_tracks[:] = lanes
        self.emptied.add(track.id)                  # goes again if nothing comes to be on it
        return track

    @staticmethod
    def is_free(track, start, end) -> bool:
        return not track.locked and all(clip.timeline_out_ms <= start or end <= clip.timeline_in_ms for clip in track.clips)

    def room(self, track, start, end):
        """The part of start–end a picture gets on a track: up to what stays there, and without a gap of less than a
        frame beside it. None when something stands in the middle, or too little is left."""
        if track.locked:
            return None
        busy, least = [], min(LEAST_MS, end - start)
        for clip in sorted(track.clips, key=lambda clip: clip.timeline_in_ms):
            if busy and clip.timeline_in_ms <= busy[-1][1] + self.frame:
                busy[-1][1] = max(busy[-1][1], clip.timeline_out_ms)
            else:
                busy.append([clip.timeline_in_ms, clip.timeline_out_ms])
        for busy_from, busy_to in busy:
            if busy_from <= start < busy_to + self.frame and busy_to < end:
                start = busy_to
            elif start < busy_from < end + self.frame and busy_to >= end:
                end = busy_from
            elif busy_from < end and start < busy_to:
                return None
        return (start, end) if end - start >= least else None

    def below(self, start, end):
        """A track directly under 「画面」 that is free there, so that a person's clip on 「画面」 is seen."""
        number = 2
        while True:
            name = f'{PICTURE} {number}'
            track = next((lane for lane in self.working.video_tracks if lane.name == name), None)
            if track is None:
                from .studio_media_pool import create_video_track, insert_video_track, primary_video_track_id
                main = self.track(PICTURE)
                track = create_video_track(self.working, name, synchronize=False)
                lanes = [lane for lane in self.working.video_tracks if lane is not track]
                insert_video_track(lanes, track, lanes.index(main), primary_video_track_id(self.working))
                self.working.video_tracks[:] = lanes
                return track
            if self.is_free(track, start, end):
                return track
            number += 1

    def lane(self, name, start, end):
        """The first track called ``name`` (then ``name 2``, …) free from start to end."""
        number = 1
        while True:
            track = self.track(name if number == 1 else f'{name} {number}')
            if self.is_free(track, start, end):
                return track
            number += 1

    def settle(self, write):
        """Put one clip on a track at its times."""
        spot, clip, home = write.spot, write.clip, write.home
        start, end, inside, rate = write.times
        asset = self.assets[clip.asset_id]
        from .held_pictures import held
        limit = 0 if held(asset) else asset.duration_ms or 0
        if spot.role == 'picture':
            track = home or self.track(PICTURE)
            room = None if clip.audio_enabled and self.sound_locked(track) else self.room(track, start, end)
            if room is None:
                track = self.below(start, end)
                write.note += f'（那里已经有别的片段，放在下面的「{track.name}」轨道）'
            elif room != (start, end):
                if limit:
                    inside = max(0, inside + round((room[0] - start) * rate))
                if max(room[0] - start, end - room[1]) > self.frame:
                    write.note += f'（和别的片段重叠，收短到 {cs.short_time(room[0])}–{cs.short_time(room[1])}）'
                start, end = room
        elif spot.role == 'layer':
            track = home if home is not None and self.is_free(home, start, end) else self.lane(
                {'image': IMAGES, 'placeholder': IMAGES}.get(_kind(spot), TITLES), start, end)
        else:
            from .studio_media_pool import audio_lane_is_free
            track = home if home is not None and audio_lane_is_free(self.working, home.id, start, end) else cc._audio_track(
                self.working, cc.AUDIO_TRACKS['music' if spot.role == cs.MUSIC else 'sound'], start, end)
        need = round((end - start) * rate)
        if limit and inside + need > limit:
            inside = max(0, limit - need)
            need = min(need, limit)
            end = start + round(need / rate)
        clip.timeline_in_ms, clip.timeline_out_ms = int(start), int(end)
        clip.source_in_ms, clip.source_out_ms, clip.playback_rate = int(inside), int(inside + need), float(rate)
        clip.validate()
        track.clips.append(clip)
        track.clips.sort(key=lambda other: (other.timeline_in_ms, other.id))
        write.times = (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.playback_rate)

    # ---- finishing
    def finish(self):
        """Links, empty tracks and transitions, once every clip is where it belongs."""
        from .studio_media_pool import prune_emptied_tracks, validate_media_graph
        from .studio_transitions import reconcile_transitions
        before = {record['id']: record for record in copy.deepcopy(self.working.studio_state.get(TRANSITIONS) or [])}
        levels = {write.clip.id: self.state.rows['video', write.clip.id]['gain'] for write in self.writes
                  if write.home is not None and ('video', write.clip.id) in self.state.rows}
        self.gains = {**{name: gain for name, gain in levels.items() if gain is not None}, **self.gains}
        sync_linked_av_contract(self.working)
        for track in self.working.audio_tracks:
            for clip in track.clips:
                if clip.linked_video_clip_id in self.gains:
                    clip.gain_db = float(self.gains[clip.linked_video_clip_id])
        prune_emptied_tracks(self.working, self.emptied)
        reconcile_transitions(self.working)
        self.joins(before)
        validate_media_graph(self.working)

    def joins(self, before):
        """Transitions that changed with a clip belong to its row; one that no longer fits is worth a look."""
        after = {record['id']: record for record in self.working.studio_state.get(TRANSITIONS) or []}
        ours = {item['id'] for item in self.table['objects'].values() if item['kind'] == 'transition'}
        rows = [(write.ids, write) for write in self.writes] + [(row['only'], row) for row in self.out.rows]
        for identity, record in before.items():
            if after.get(identity) == record:
                continue
            ends = {record.get('left_clip_id'), record.get('right_clip_id')}
            owner = next((found for ids, found in rows if ids & ends), None)
            if owner is not None:
                (owner.ids if isinstance(owner, _Write) else owner['only']).add(identity)
            if identity not in after:
                whose = 'AI 加的' if identity in ours else '人加的'
                self.out.review.append(f'{cs.short_time(record.get("start_ms", 0))} {whose}转场两边的片段变了，接不上，已经去掉')

    def report(self):
        """One row and, where it is worth a look, one sentence for each clip that was made or changed."""
        order = {spot.key: place for place, spot in enumerate(self.placements)}
        rows = []
        for write in sorted(self.writes, key=lambda write: order[write.spot.key]):
            spot, key, about = write.spot, write.spot.key, _kind(write.spot)
            if write.was and not write.names and len(write.ids) == 1 and not self.moved(write.was, write.times):
                continue                            # it had to give way to exactly where it was
            says = self.what(write)
            shot = next((shot for shot in self.sheet['shots'] if shot['id'] == spot.shot), {})
            rows.append(dict(what=self.label(key, about) + (f'：{says}' if says else '') + write.note,
                             why=str(spot.item.get('reason') or shot.get('reason') or ''), shot=spot.shot if shot else '',
                             about=about, only=write.ids, keys={write.clip.id: key}))
            if write.note:
                self.tell(self.out.review, spot, write.note.strip('（）').replace('你', self.who))
            if write.names and write.names & {'asset', 'in', 'rate'} and _timed(getattr(write.clip, 'effects', None)):
                self.tell(self.out.review, spot, '换了素材或入点，片段上的效果、动画和蒙版还是原来的时间，要再看一遍')
        self.out.rows = rows + self.out.rows

    def what(self, write) -> str:
        spot, names, media = write.spot, write.names, self.sheet['media']
        if names is None:
            return _shows(spot, media, write.times)
        said = []
        if names & {'asset', 'in', 'rate'} and not _made(spot):
            said.append('换成 ' + _shows(spot, media, write.times or (write.clip.timeline_in_ms, write.clip.timeline_out_ms,
                                                                     write.clip.source_in_ms, write.clip.playback_rate)))
        elif write.times and write.was and not self.moved(write.was, write.times):
            said.append('删段以后接成一段')
        elif write.times:
            said.append(f'时间改成 {cs.short_time(write.times[0])}–{cs.short_time(write.times[1])}')
        if CONTENT in names:
            row = self.state.rows.get(('video', write.clip.id))
            was = ((((row or {}).get('clip') or {}).get('effects') or {}).get('contentLayer') or {}).get('doc') or {}
            text = _text_of(write.clip)
            said.append(f'改成“{_line(text)}”' if text and text != was.get('text') else '改了样子')
        rest = names - {'asset', 'in', 'rate', CONTENT} - ({'audio', 'gain', 't.fit_mode'} if 'asset' in names else set())
        if rest:
            said.append(f'改了{el.words(rest)}')
        over = write.over - {'split', 'out'}
        if over:
            said.append(f'换掉了你改的{el.words(over)}')
        if 'split' in write.over:
            said.append('把你切开的又接成一段')
        return '，'.join(said)

    def record(self):
        """``{clip id: what it is}`` for the sheet's file, as the released versions read it."""
        made = {write.spot.key: write.clip.id for write in self.writes}
        here = {clip.id for track in self.tracks() for clip in track.clips}
        for spot in self.placements:
            item = self.objects.get(spot.key)
            ids = [made[spot.key]] if spot.key in made else self.family(item) if item else []
            row = {'shot': spot.shot, 'role': spot.role, 'index': spot.index, 'id': spot.item.get('id', ''),
                   'start': spot.start_ms, 'end': spot.end_ms}
            if spot.role == 'layer' or _made(spot):
                row['kind'] = 'placeholder' if spot.role == 'picture' else spot.item['kind']
            if not _made(spot):
                row['media'] = spot.media
            if spot.role == 'picture' and not _made(spot):
                row.update(source_in=spot.source_in_ms, source_out=spot.source_out_ms)
            self.out.clips.update({identity: dict(row) for identity in ids if identity in here})


def _name_narration(working, ledger):
    """The recording's track is 「旁白」 as long as nobody named it."""
    pieces = {clip.id for kind, _track, clip in cc.recording_pieces(working, ledger) if kind == 'video'}
    for track in working.video_tracks:
        if track.clips and track.name == track.id and all(clip.id in pieces for clip in track.clips):
            track.name = cc.NARRATION_NAME


def update(working, sheet, lay, before, identities, ledger, *, asked=(), generated_dir=None, shown=None, loose=0,
           who='你') -> Outcome:
    """Bring ``working`` (a private copy of the media graph) from the last sheet to ``sheet``, laid out as ``lay``.

    ``before``: the last sheet laid out on the captions as they are now, None when it no longer can be. ``shown``: that
    sheet with a person's changes read back into it, which is what the AI was given; sending it again changes nothing.
    ``identities``: the media service's probe of each file of the sheet. ``ledger``: the AI's table, whose items are
    also told here how many pieces they are. ``asked``: items and shots the person named. ``loose``: how many
    milliseconds two layouts may differ in one place by rounding to frames (one frame, after a cut). ``who``: the person,
    in the sentences for whoever sent the sheet; the rows of the list are read in the window and always say 你."""
    run = _Update(working, sheet, identities, ledger, asked, generated_dir, loose, lay.placements, who)
    new, old, back = _specs(lay), _specs(before), _specs(shown)
    _name_narration(working, ledger)
    for spot in lay.placements:
        if not _made(spot):
            run.file(spot.media)                    # first: a new file in the pool renews the links of clips on a track
    refused = {key for row in ledger['unwanted'] for key in row.get('keys') or ()}
    run.drop_missing(new, old)
    for spot in lay.placements:
        if spot.key in run.objects or spot.key in refused:
            run.existing(spot, new[spot.key], [found[spot.key] for found in (old, back) if spot.key in found])
        else:
            run.place(spot, new[spot.key])
    for write in sorted((write for write in run.writes if write.times), key=lambda write: write.times[0]):
        run.settle(write)
    run.finish()
    run.report()
    run.record()
    return run.out


# ---------------------------------------------------------------- a project of the released versions

def _places(raw, sheet) -> dict:
    """``{(shot id, role, index): key}``: the released versions counted a person's entries too."""
    found = {}

    def count(owner, numbered, name, shot_id, role):
        ids = iter(item['id'] for item in numbered.get(name) or ())
        found.update({(shot_id, role, index): f'{shot_id}/{role}/{next(ids)}'
                      for index, item in enumerate(owner.get(name) or ()) if not cs.by_a_person(item)})
    for shot, numbered in zip(raw.get('shots') or (), sheet['shots']):
        for role, (name, _letter, _word) in cs.ROLES.items():
            count(shot, numbered, name, numbered['id'], role)
    count(raw, sheet, 'music', cs.MUSIC, cs.MUSIC)
    return found


def _wrote(run, spot, record, spec, row, kind) -> dict:
    """The values the released version gave a clip, as far as the sheet and its file still tell. What a person changed
    since shows as a difference; a move with the captions does not."""
    now = el.fields(kind, row)
    if spec is None:                                # the sheet can no longer be laid out: take it as it is
        return {name: el.sealed(value) for name, value in now.items()}
    wrote = dict(now)
    if kind == 'video':
        fresh = borrowed_record(VideoClip('new', 'new', audio_enabled=False))
        blank = el.fields(kind, {'track': row['track'], 'clip': fresh, 'gain': None})
        wrote = {**blank, **{name: now[name] for name in ('track', *TIMES, 'asset', 'gain')}}
    for name in set(spec) - set(TIMES):
        ok = run.already(name, spot, spec, row, now)
        wrote[name] = now.get(name) if ok else '' if name in ('asset', CONTENT) else spec[name]
    placed = {'start': record['start'], 'end': record['end'], 'in': record.get('source_in', spec['in']),
              'out': record.get('source_out', spec['out'])}
    for name, value in placed.items():
        near = abs(now[name] - value) <= el.SLACK_MS or abs(now[name] - spec[name]) <= run.frame
        wrote[name] = now[name] if near else value
    return {name: el.sealed(value) for name, value in wrote.items()}


def adopt(project, ledger, sidecar, *, base_dir=None) -> None:
    """Take the clips a released version made into the table, by the shot, role and place its file has for them.

    Only when some of them are on the timeline and unknown to the table; those that are not there were deleted by a
    person. Entries of the table the file does not have were made before it, and are gone."""
    clips = (sidecar.get('compiled') or {}).get('clips') or {}
    known, here = cc.ai_clips(project, ledger), {clip.id for _kind, _track, clip in cc.timeline_clips(project)}
    if not any(identity in here and identity not in known for identity in clips):
        return
    for key in [key for key, item in ledger['objects'].items() if cs.is_item_key(key) and item['id'] not in clips]:
        del ledger['objects'][key]
    sheet = cs.with_ids({name: value for name, value in sidecar.items() if name != 'compiled'})[0]
    ledger['sheet'], keys = sheet, _places(sidecar, sheet)
    lay = cc.laid_out(project, sheet, ledger, base_dir=base_dir)
    spots = {spot.key: spot for spot in lay.placements} if lay else {}
    specs = _specs(lay)
    run = _Update(project, lay.sheet if lay else {'shots': [], 'fps': 30}, {}, ledger, (), None, 0)
    for identity, record in clips.items():
        key = keys.get((record['shot'], record['role'], record['index']))
        if key is None or identity in known:
            continue
        spot, kind = spots.get(key), 'video' if record['role'] in ('picture', 'layer') else 'audio'
        row = run.state.rows.get((kind, identity))
        about = _kind(spot) if spot else record.get('kind') if record['role'] == 'layer' else record['role']
        shown = _shows(spot, lay.sheet['media']) if spot else ''
        wrote = _wrote(run, spot, record, specs.get(key), row, kind) if row else {
            'start': record['start'], 'end': record['end']}
        ledger['objects'][key] = {
            'kind': kind, 'id': identity, 'shot': record['shot'], 'about': about,
            'what': run.label(key, about) + (f'：{shown}' if shown else ''), 'wrote': wrote,
            'source_ms': el.to_source(run.state.spans, wrote['start'])}
