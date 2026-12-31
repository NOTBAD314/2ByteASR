"""Writing the AI's table (``edit_ledger``) as part of an undo step, and taking one of its edits back (2026-12-22).

Every tool that writes for the AI does it inside one undo macro::

    writing = Writing(project, stack.push)
    stack.push(some_command)
    writing.note('推近到 1.3 倍', why, about='camera')
    writing.close()

``note`` compares the timeline with what it was at the last note, so the tools do not have to say what they changed.
``withdraw_command`` is a new step forward, not an undo: Ctrl+Z only goes back from the top, and undoing an older
command would take every later edit of the person with it.

One ``note`` for each action: a clip that was cut and moved in one go cannot be told from a new one.
"""
from __future__ import annotations

import copy
import time

from PySide6.QtGui import QUndoCommand

from ..projects.studio_runtime_state import DirtyDomain, state_for
from . import ai_review, edit_ledger as el
from .studio_transitions import KEY as TRANSITIONS
from .video_keyframes import FX, MOTION

NEWER = '这个工程里的 AI 剪辑记录来自更新版本的兔白字幕，请先更新兔白字幕，再让 AI 改'
TIMING = {'start': 'timeline_in_ms', 'end': 'timeline_out_ms', 'in': 'source_in_ms', 'out': 'source_out_ms',
          'rate': 'playback_rate', 'asset': 'asset_id', 'enabled': 'enabled', 'audio': 'audio_enabled'}
LATER = 'AI 后来又改过这里，请先撤掉后面那一处'
TAKEN = '那里已经放了别的东西，请手动改'
KEPT_LOCKED = '用户锁住了这一处，点名也不能撤，要先由他在「AI 剪辑」窗口里解锁'


def drop_last_macro(stack) -> None:
    """Undo the macro just closed and drop it, so that a failure leaves neither its changes nor a redo entry.

    Undo first: QUndoStack skips the undo of a command already marked obsolete and only drops it."""
    stack.undo()
    command = stack.command(stack.index())
    if command is not None:
        command.setObsolete(True)
        stack.redo()                    # an obsolete command is dropped instead of redone


class LedgerCommand(QUndoCommand):
    """Only the table: the timeline's own commands are beside it in the same macro."""
    KEY, TEXT = el.KEY, 'AI 剪辑记录'

    def __init__(self, project, before, after):
        super().__init__(self.TEXT)
        self.project = project
        self.before, self.after = copy.deepcopy(before), copy.deepcopy(after)

    def _apply(self, value):
        with state_for(self.project).transaction(self.project, action_id=self.KEY, dirty=DirtyDomain.AUTOSAVE,
                                                  snapshot_cues=False, studio_state_keys={self.KEY},
                                                  replace_state_keys={self.KEY}):
            if value is None:
                self.project.studio_state.pop(self.KEY, None)
            else:
                self.project.studio_state[self.KEY] = copy.deepcopy(value)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)

    def journal_delta(self, project, changes):
        result = []
        changes({} if self.before is None else {self.KEY: self.before}, {self.KEY: self.after}, ['studio_state'], result)
        return result


def _let_go(table, gone, state) -> None:
    """Things that are no longer there, ``gone(part)``, leave the edits that stand; one that was about nothing else is
    ``state`` now."""
    for change in table['changes']:
        left = [part for part in change['parts'] if not gone(part)]
        if change['state'] == 'on' and len(left) < len(change['parts']):
            change.update(parts=left, state='on' if left else state)


def _is_on(state, part) -> bool:
    """Something on the timeline still has what an edit gave a clip: a piece razored off before it never had."""
    return (part['kind'], part['id']) in state.rows or part['kind'] == 'video' and any(
        el.carries(part, state.lineage, piece) for piece in state.family(part['id']))


def _reshaped(before, after, part) -> bool:
    """What an edit gave a clip or a transition is no longer so: it is of another length, shows something else, is on
    another track, or what is left of it has another id. Moved with the film it is the same."""
    key = part['kind'], part['id']
    if part['field'] not in (*el.PLACE, 'duration') or key not in before.rows:
        return False
    if key not in after.rows:
        return True
    was, now = el.fields(key[0], before.rows[key]), el.fields(key[0], after.rows[key])
    return any(was.get(name) != now.get(name) for name in ('track', 'in', 'out', 'rate', 'duration')) or (
        key[0] != 'transition' and was['end'] - was['start'] != now['end'] - now['start'])


class Writing:
    """The AI's writes inside one undo macro, noted one by one.

    ``touched``: all that the notes compared, as ``edit_ledger.diff`` gives it and of fixed rows too; not saved. A cut
    through a clip is in none of them.

    What a person locked stays as it was (``ai_review``): ``close`` raises ``Locked`` before it writes, and whoever made
    the macro takes it back as after any other failure."""

    def __init__(self, project, push, who='用户'):
        if el.newer(project):
            raise ValueError(NEWER)
        self.project, self.push = project, push
        self.guard = ai_review.Guard(project, who)
        self.before = el._stored(project)
        self.table = el.read(project)
        self.state = el.capture(project, self.table)
        self.made, self.touched = [], []

    def note(self, what, why='', **row):
        """One row of the list for what changed since the last note; None when nothing did."""
        return self.note_each([dict(row, what=what, why=why)])[0]

    def note_each(self, rows) -> list:
        """Several rows for one change of the timeline, compared once: a cut sheet places a hundred clips together.

        Each row: ``what``, ``why``, ``about``, ``shot`` and
        ``only``: ids it is about; what no row takes waits for the next note, and a row without it takes all the rest;
        ``keys``: ``{id: key in the table}`` for things a cut sheet names, others get a key of their own;
        ``span``: (start, end) in ms when it is not the clip's;
        ``fixed``: only Ctrl+Z can take it back, such as a cut that moves everything after it.
        Returns the rows as listed, None for one that changed nothing."""
        before, after = self.state, el.capture(self.project, self.table)
        parts = el.diff(before, after)
        self.touched += parts
        placed = {item['id'] for item in self.table['objects'].values()}
        if not all(row.get('fixed') for row in rows):       # what a cut leaves is still the recording
            placed |= {part['id'] for part in parts if part['field'] == '' and part['before'] is None}
        after.spans, after.film = el.recording_spans(self.project, placed), el.film_pieces(self.project, placed)
        if any(row.get('fixed') for row in rows):
            self._settle(before, after)
        made = []
        for row in rows:
            only = row.get('only')
            mine = [part for part in parts if only is None or part['id'] in only]
            parts = [part for part in parts if not (only is None or part['id'] in only)]
            made.append(self._row(mine, before, after, row) if mine or row.get('fixed') else None)
        for kind, identity in {(part['kind'], part['id']) for part in parts}:      # still to be compared with how it was
            after.rows.pop((kind, identity), None)
            if (kind, identity) in before.rows:
                after.rows[kind, identity] = before.rows[kind, identity]
        after.__dict__.pop('_families', None)
        self.state = after
        self.made += [change for change in made if change]
        old = [item for item in self.table['changes'] if item['parts']][:-el.MOST_CHANGES]
        for item in (item for item in old if item['id'] not in self.guard.locks):       # a lock needs to know what it holds
            item.update(parts=[], places={}, state='old' if item['state'] == 'on' else item['state'])
        return made

    def _row(self, parts, before, after, row):
        number, fixed = self.table['next'], bool(row.get('fixed'))
        self.table['next'] = number + 1
        start, end = row.get('span') or (self._span(before, after, parts) if parts else (0, 0))
        change = {'id': f'e{number}', 'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'start_ms': start, 'end_ms': end,
                  **el.pinned(after, start), **el.pinned(after, end, 'end_'),
                  'shot': row.get('shot', ''),
                  'about': row.get('about', ''), 'what': row['what'], 'why': row.get('why', ''),
                  'state': 'fixed' if fixed else 'on', 'parts': []}
        if not fixed:
            change['parts'] = self._written(parts, before, after, change, row.get('keys') or {})
        self.table['changes'].append(change)
        return change

    def close(self, *, sheet=None) -> list:
        """Put the table into the project as part of the macro; the rows made."""
        self.guard.check(self.project)
        if sheet is not None:
            self.table['sheet'] = sheet
        if self.made or sheet is not None:
            self.push(LedgerCommand(self.project, self.before, self.table))
        return self.made

    @staticmethod
    def _span(before, after, parts):
        times = []
        for part in parts:
            row = after.rows.get((part['kind'], part['id'])) or before.rows.get((part['kind'], part['id']))
            found = row.get('record') or row.get('clip')
            times.append((found.get('start_ms', found.get('timeline_in_ms', 0)),
                          found.get('end_ms', found.get('timeline_out_ms', 0))))
        return min(start for start, _end in times), max(end for _start, end in times)

    def _written(self, parts, before, after, change, keys) -> list:
        objects, kept = self.table['objects'], []
        by_id = {item['id']: key for key, item in objects.items()}
        placed = {(part['kind'], part['id']) for part in parts if part['kind'] != 'transition' and part['field'] in el.PLACE}
        hands = {identity: el.hand(before, objects[by_id[identity]]) for _kind, identity in placed if identity in by_id}
        for key in placed:
            now = el.fields(key[0], after.rows[key])
            change.setdefault('places', {})[key[1]] = {
                **{name: now[name] for name in el.PLACE}, **el.pinned(after, now['start'])}
        for part in parts:
            kind, identity, name = part['kind'], part['id'], part['field']
            if name == '' and part['before'] is None:
                values = {field: el.sealed(value) for field, value in el.fields(kind, part['after']).items()}
                key = keys.get(identity) or f'tool/{change["id"]}' + (f'-{len(kept)}' if kept else '')
                objects[key] = {'kind': kind, 'id': identity, 'shot': change['shot'], 'about': change['about'],
                                'what': change['what'], 'wrote': values,
                                **el.pinned(after, values.get('start', change['start_ms']))}
                kept.append({'kind': kind, 'id': identity, 'field': '', 'before': None, 'after': {}})
            elif name == '':
                whole = next((clip for clip in (identity, *before.lineage.get(identity, ())) if clip in by_id), None)
                key, left = by_id.get(whole), after.family(whole)
                item = objects.get(key)
                kept.append(dict(part, key=key, item=copy.deepcopy(item), of=list(before.lineage.get(identity, ())),
                                 **({} if kind == 'transition' else
                                    el.pinned(before, part['before']['clip']['timeline_in_ms'], 'before_')),
                                 under=sorted({row['track'] for (sort, _identity), row in before.rows.items()
                                               if sort == kind == 'video' and row['z'] <= part['before']['z']})))
                if not after.family(identity):
                    self.table['touched'].pop(identity, None)
                if left:                                    # the rest of what the AI made and cut is still the AI's
                    headless = identity == whole or bool(item.get('headless'))
                    item.update(pieces=max(item.get('pieces', 1) - 1, 0 if headless else 1), headless=headless)
                else:
                    objects.pop(key, None)
            else:
                item, had = objects.get(by_id.get(identity)), el.written(self.table, after.lineage, identity)
                wrote = self.table['touched'].setdefault(identity, {}) if item is None else item['wrote']
                if identity in hands and name in el.PLACE:
                    own = name not in hands[identity]
                else:
                    own = name in had and el.sealed(part['before']) == had[name]
                if own:                                     # what was there before was the AI's own too
                    part = dict(part, mine=True)
                if name == 'start':
                    part = {**part, **el.pinned(before, part['before'], 'before_')}
                wrote[name] = el.sealed(part['after'])
                if item is not None and name == 'start':
                    item.update(el.pinned(after, part['after']))
                apart = [piece for piece in after.family(identity) if piece != identity] if kind == 'video' else []
                kept.append({**part, **({'apart': apart} if apart else {}),
                             **(el.lane_change(part['before'], part['after']) if name.startswith(el.LANE) else {})})
        return kept

    def _settle(self, before, after):
        """After something only Ctrl+Z takes back: what it moved, shortened or took away was not a person's doing, and what
        it went over in earlier edits cannot be taken back alone any more either."""
        for key, item in list(self.table['objects'].items()):
            row, pieces = after.rows.get((item['kind'], item['id'])), after.family(item['id'])
            changed = el.hand(before, item)
            if pieces and 'split' not in changed:
                item.update(pieces=len(pieces), headless=row is None)
            if row is not None:
                now = el.fields(item['kind'], row)
                item['wrote'] = {**{name: el.sealed(value) for name, value in now.items() if name not in changed},
                                 **{name: value for name, value in item['wrote'].items() if name in changed}}
                if 'start' in now and 'start' not in changed:
                    item.update(el.pinned(after, now['start']))
            elif not pieces and 'gone' not in changed:
                del self.table['objects'][key]
        _let_go(self.table, lambda part: (part['field'] or part['before'] is None) and _is_on(before, part)
                and not _is_on(after, part), 'fixed')
        for change in self.table['changes']:
            if change['state'] == 'on' and any(_reshaped(before, after, part) for part in change['parts']):
                kept = change['parts'] if change['id'] in self.guard.locks else []
                change.update(state='fixed', parts=kept, places={})


# ---------------------------------------------------------------- one edit back

def _clip_of(working, kind, identity):
    tracks = working.video_tracks if kind == 'video' else working.audio_tracks
    return next(((track, clip) for track in tracks for clip in track.clips if clip.id == identity), (None, None))


def _set(working, kind, identity, values) -> None:
    """Give a clip, sound or transition these field values (``edit_ledger.fields`` the other way round)."""
    if kind == 'transition':
        record = next(item for item in working.studio_state[TRANSITIONS] if item.get('id') == identity)
        if 'look' in values:
            record.pop('look', None)
            if values['look'] is not None:
                record['look'] = copy.deepcopy(values['look'])
        if 'duration' in values:
            from .studio_transitions import set_transition
            set_transition(working, record['media'], record['track_id'], record.get('left_clip_id', ''),
                           record.get('right_clip_id', ''), record.get('edge', 'seam'), values['duration'])
        return
    track, clip = _clip_of(working, kind, identity)
    if values.get('track', track.id) != track.id:
        from ..projects.field_flags import flag
        tracks = working.video_tracks if kind == 'video' else working.audio_tracks
        target = next((item for item in tracks if item.id == values['track']), None)
        if target is None or flag(target.locked):
            raise ValueError('它原来的轨道已经没有了，请手动改' if target is None else '它原来的轨道锁着，请先解锁')
        track.clips.remove(clip)
        target.clips.append(clip)
        track = target
    for name, attribute in TIMING.items():
        if name in values and hasattr(clip, attribute):
            setattr(clip, attribute, values[name])
    if kind == 'audio':
        clip.gain_db = float(values.get('gain', clip.gain_db) or 0.)
    else:
        effects = copy.deepcopy(clip.effects)
        for name, value in values.items():
            group, _, rest = name.partition('.')
            value = copy.deepcopy(value)
            if group == 't' and rest:
                setattr(clip.transform, rest, value)
            elif group == 'kf':
                lanes = {lane: points for lane, points in (effects.get(MOTION) or {}).items() if lane != rest}
                lanes.update({rest: value} if value else {})
                effects.pop(MOTION, None)
                effects.update({MOTION: lanes} if lanes else {})
            elif group == 'fx':
                stack = [item for item in effects.get(FX) or ()]
                place = next((n for n, item in enumerate(stack) if (item.get('instance') or f'#{n}') == rest), len(stack))
                stack[place:place + 1] = [value] if value is not None else []
                effects[FX] = stack
            elif group == 'e' and rest:
                effects.pop(rest, None)
                effects.update({rest: value} if value is not None else {})
        clip.effects = effects
        gain = values.get('gain')
        for lane, sound in el.sounds_of(working).get(identity, ()) if gain is not None else ():
            sound.gain_db = float(gain.get(lane.id, sound.gain_db) if isinstance(gain, dict) else gain)
    clip.validate()
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))


def _remove(working, kind, identity, pieces) -> None:
    """Take a thing off the timeline with everything razored from it."""
    if kind == 'transition':
        working.studio_state[TRANSITIONS] = [item for item in working.studio_state.get(TRANSITIONS) or ()
                                             if item.get('id') != identity]
        return
    wanted = set(pieces) or {identity}
    for track in working.video_tracks + working.audio_tracks:
        track.clips = [clip for clip in track.clips if clip.id not in wanted
                       and getattr(clip, 'linked_video_clip_id', '') not in wanted]


def _put_back(working, state, part) -> str:
    """A removed row at its moment of the film, on its track or a new one of the same name; why not, when it cannot be."""
    from ..projects.studio_project import AudioClip, VideoClip
    from .studio_media_pool import (audio_lane_is_free, create_audio_track, create_video_track, insert_video_track,
                                    linked_sound_locked, primary_video_track_id)
    kind, row = part['kind'], part['before']
    if kind == 'transition':
        working.studio_state.setdefault(TRANSITIONS, []).append(copy.deepcopy(row['record']))
        return ''
    values = copy.deepcopy(row['clip'])
    moved = el.drift(state, part, values['timeline_in_ms'])
    if moved is None:
        return '它原来在的那一段后来删掉了，请手动放回'
    values.update({edge: values[edge] + moved for edge in ('timeline_in_ms', 'timeline_out_ms')})
    if all(asset.asset_id != values['asset_id'] for asset in working.media_pool):
        return '素材已经不在素材池里'
    clip = (VideoClip if kind == 'video' else AudioClip)(**values)
    clip.validate()
    start, end = clip.timeline_in_ms, clip.timeline_out_ms
    tracks = working.video_tracks if kind == 'video' else working.audio_tracks

    def free(track):
        if kind == 'audio':
            return audio_lane_is_free(working, track.id, start, end)
        if clip.audio_enabled and linked_sound_locked(working, track.id):
            return False
        return not track.locked and all(other.timeline_out_ms <= start or end <= other.timeline_in_ms
                                        for other in track.clips)
    names = [track for track in tracks if track.id == row['track']] + [
        track for track in tracks if track.name == row['track_name'] and track.id != row['track']]
    track = next((item for item in names if free(item)), None)
    if track is None:
        track = create_video_track(working, row['track_name']) if kind == 'video' else create_audio_track(working)
        track.name = row['track_name']
        if all(lane.id != row['track'] for lane in tracks):     # another removed clip knows it by this
            track.id = row['track']
        if kind == 'video':                         # as high as it was, not over all that lay on it
            lanes = [lane for lane in working.video_tracks if lane is not track]
            insert_video_track(lanes, track, max((at for at, lane in enumerate(lanes, 1) if lane.id in part.get('under', ())),
                                                 default=row['z']), primary_video_track_id(working))
            working.video_tracks[:] = lanes
    track.clips.append(clip)
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    return ''


def _on_locked_track(project, state, change, wanted) -> bool:
    """Something the edit made or changed is on a track the person locked."""
    from ..projects.field_flags import flag
    locked = {track.id for track in [*project.video_tracks, *project.audio_tracks] if flag(track.locked)}
    if not locked:
        return False
    rows = set(wanted) | {(part['kind'], piece) for part in change['parts'] for piece in (
        part['id'], *(state.family(part['id']) if part['kind'] == 'video' else ()))}
    used = {el.fields(kind, state.rows[kind, piece])['track'] for kind, piece in rows if (kind, piece) in state.rows}
    sounds = el.sounds_of(project)
    used |= {track.id for (_kind, piece), values in wanted.items() if values.keys() & {'gain', *el.PLACE}
             for track, _clip in sounds.get(piece, ())}
    return bool(used & locked)


def _name_track(table, identity, was, now) -> None:
    """A clip came back on another track of the same name: that is where the AI had put it."""
    for known in [item['wrote'] for item in table['objects'].values() if item['id'] == identity] + [
            change['places'][identity] for change in table['changes'] if identity in (change.get('places') or {})]:
        if known.get('track') == was:
            known['track'] = now


def _in_the_way(working, kind, identity) -> bool:
    track, clip = _clip_of(working, kind, identity)
    return any(other is not clip and other.timeline_in_ms < clip.timeline_out_ms and clip.timeline_in_ms < other.timeline_out_ms
               for other in track.clips)


def _take_back(working, table, change, force, by) -> str:
    """One row of the list undone on ``working`` and in ``table``, all of it or nothing; why not, or ''."""
    from ..projects.studio_project import sync_linked_av_contract
    from .studio_media_pool import prune_emptied_tracks
    from .studio_transitions import reconcile_transitions
    state = el.capture(working, table)
    keys = {item['id']: key for key, item in table['objects'].items()}
    changed, later, stuck, wanted = el.review(table, state, change)
    if 'gone' in changed and not wanted and all(part['field'] for part in change['parts']):
        return '那个片段已经不在时间轴上'
    changed.discard('gone')                                 # of a piece that was deleted there is nothing to take back
    for part in change['parts']:
        if part['field'] == '' and part['before'] is None:
            row, item = state.rows.get((part['kind'], part['id'])), table['objects'].get(keys.get(part['id']))
            if item:
                changed |= el.hand(state, item) - {'gone'}
            elif row is None:
                (later if el.taken_off(table, change, part['id']) else changed).add('gone')
    if later or stuck:
        return LATER if later else stuck
    if changed and not force:
        return el.told(changed, '用户' if by == 'ai' else '你')
    if by == 'ai' and _on_locked_track(working, state, change, wanted):
        return '轨道已锁定，请先在 Studio 里解锁'
    if any('gain' in values and state.rows[key].get('gain') is None for key, values in wanted.items()):
        return '声音已经和画面分开，又移动过：请直接调那段声音的音量'
    own = {(kind, piece, name) for part in change['parts'] if part.get('mine') for kind, name in [(part['kind'], part['field'])]
           for piece in (state.family(part['id']) if kind == 'video' else [part['id']]) if kind != 'video' or el.carries(
               part, state.lineage, piece)}
    used = {track.id for track in [*working.video_tracks, *working.audio_tracks] if track.clips}
    heard = {identity: [copy.copy(sound) for _lane, sound in el.sounds_of(working).get(identity, ())]
             for (kind, identity), values in wanted.items() if kind == 'video' and 'track' in values}
    gone = set()
    for part in reversed(change['parts']):
        kind, identity = part['kind'], part['id']
        if part['field']:
            continue
        if part['before'] is None:
            _remove(working, kind, identity, state.family(identity) if kind == 'video' else ())
            table['objects'].pop(keys.get(identity), None)
            gone |= {identity, *(piece for piece, wholes in state.lineage.items() if identity in wholes)}
        else:
            reason = _put_back(working, state, part)
            if reason:
                return reason
            item, was = table['objects'].get(part.get('key')), part.get('item')
            if item and was and item['id'] == was['id']:    # a piece of what is still there
                item.update(pieces=item.get('pieces', 1) + 1, headless=identity != item['id'] and bool(item.get('headless')))
            elif by == 'ai' and was:
                table['objects'][part['key']] = copy.deepcopy(was)
                if kind == 'video':
                    table['objects'][part['key']].update(pieces=1, headless=identity != was['id'])
            for later in el.later_parts(table, change):     # what was done meanwhile was not done to this piece
                if later['field'] and later['id'] in state.lineage.get(identity, ()):
                    later['apart'] = [*later.get('apart', ()), identity]
            if kind != 'transition':
                _name_track(table, identity, part['before']['track'], _clip_of(working, kind, identity)[0].id)

    def give_back(kind, identity, values):
        _set(working, kind, identity, values)
        item = table['objects'].get(keys.get(identity))
        now, had = el.fields(kind, state.rows[kind, identity]), el.written(table, state.lineage, identity)
        wrote = table['touched'].setdefault(identity, {}) if item is None else item['wrote']
        for name, value in values.items():
            again = (kind, identity, name) in own
            if item is not None and name == 'start':
                item.update(el.pinned(state, value))
            if name.startswith(el.LANE):                    # what is left of a lane may be other edits of the AI's
                left = el.lane_keys(dict(table, changes=[row for row in table['changes'] if row is not change]),
                                    state.lineage, identity, name[len(el.LANE):])[1]
                again = had.get(name) == el.sealed(now.get(name)) and any(key in left for key in value or ())
            if not again or value is None:                  # a person's value is there again, or none
                wrote.pop(name, None)
                continue
            wrote[name] = el.sealed(value)
    for (kind, identity), values in wanted.items():
        if kind != 'transition':
            give_back(kind, identity, values)
    if any(kind != 'transition' and values.keys() & set(el.PLACE) and _in_the_way(working, kind, identity)
           for (kind, identity), values in wanted.items()):
        return TAKEN
    sync_linked_av_contract(working)
    for identity, sounds in heard.items():                  # on the other track it got a new sound just now
        for _lane, sound in el.sounds_of(working).get(identity, ()):
            for old in sounds:
                if old.stream_index == sound.stream_index:
                    sound.id, sound.gain_db, sound.enabled = old.id, old.gain_db, old.enabled
    for part in change['parts']:                            # the sound of a picture put back is linked again just now
        if part['field'] == '' and part['kind'] == 'video' and part['before'] and part['before'].get('gain') is not None:
            _set(working, 'video', part['id'], {'gain': part['before']['gain']})
    if any(part['field'] in ('', *el.PLACE) for part in change['parts']):
        prune_emptied_tracks(working, used)
        reconcile_transitions(working)
    left = {record.get('id') for record in working.studio_state.get(TRANSITIONS) or ()}
    for (kind, identity), values in wanted.items():         # a fade is only as long as its clip, so that comes first
        if kind == 'transition' and identity in left:
            give_back(kind, identity, values)
    change['state'] = 'withdrawn'
    _let_go(table, lambda part: part['id'] in gone, 'withdrawn')
    return ''


def withdraw_command(project, change_ids, *, force=False, by='user'):
    """``(command or None, {'taken': [ids], 'kept': [(id, why)]})``: the named edits taken back as one undo step.

    An edit whose values a person changed since is left alone and reported, unless ``force``. What a person takes
    back is remembered, so that the AI does not put it there again by itself; what the AI takes back of its own
    (``by='ai'``) is not, and it changes nothing on a locked track nor what the person locked of the edits."""
    from .studio_media_commands import media_graph_command
    from .studio_media_pool import validate_media_graph
    if el.newer(project):
        raise ValueError(NEWER)
    asked = list(dict.fromkeys(str(item) for item in change_ids))
    result = {'taken': [], 'kept': []}
    guard = ai_review.Guard(project) if by == 'ai' else None
    locked = set(guard.locks) if guard else set()

    def mutate(working):
        table = el.read(working)
        found = {change['id']: change for change in table['changes']}
        for identity in sorted(asked, key=lambda item: -int(item[1:]) if item[1:].isdigit() else 0):
            change = found.get(identity)
            if change is None or change['state'] != 'on':
                reason = {None: '没有这一处', 'withdrawn': '已经撤掉了', 'fixed': '切开、删段和换顺序只能用 Ctrl+Z 退回',
                          'old': '太久以前的修改，只能手动改'}[change and change['state']]
                result['kept'].append((identity, reason))
                continue
            if identity in locked:
                result['kept'].append((identity, KEPT_LOCKED))
                continue
            graph = {name: copy.deepcopy(getattr(working, name))
                     for name in ('media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups', 'studio_state')}
            draft = copy.deepcopy(table)
            try:
                reason = _take_back(working, draft, next(row for row in draft['changes'] if row['id'] == identity),
                                    force, by)
                if not reason:
                    validate_media_graph(working)
                    working.studio_state[el.KEY] = draft
                    reason = guard.broken(working) if guard else ''
            except (ValueError, KeyError, StopIteration) as error:
                reason = str(error.args[0]) if error.args else TAKEN
            if reason:
                for name, value in graph.items():
                    setattr(working, name, value)
                result['kept'].append((identity, reason))
                continue
            row = next(row for row in draft['changes'] if row['id'] == identity)
            if by == 'user':
                draft['unwanted'] = (draft['unwanted'] + [
                    {'keys': [part_key for part_key, item in table['objects'].items()
                              if any(part['id'] == item['id'] and part['field'] == '' for part in row['parts'])],
                     'about': row.get('about', ''), 'what': row['what'], 'source_ms': row.get('source_ms'),
                     'moment': row.get('moment'), 'at_ms': row['start_ms']}])[-el.MOST_UNWANTED:]
            table = draft
            found = {change['id']: change for change in table['changes']}
            result['taken'].append(identity)
        working.studio_state[el.KEY] = table

    command = media_graph_command(project, 'AI 剪辑：撤掉一处' if len(asked) == 1 else 'AI 剪辑：撤掉几处', mutate)
    return (command if result['taken'] else None), result
