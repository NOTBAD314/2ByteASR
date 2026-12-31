"""What cutting the narration does to everything that is not the narration (2026-12-22).

``ripple_ranges_command`` cuts the picture tracks and what is linked to them. Two things are missing for a cut the AI
makes: a sticker or a sound a person put inside the part would vanish without a word, and sounds on their own tracks
stay behind. ``check`` names the first, and the cut is refused; ``shift_sounds`` moves the second. The ripple's own
``include_independent_audio`` is not used: it razors music that plays across the cut, which is heard. A microphone or a
game's sound recorded beside the film is cut where the picture is (``film_sounds``): in one piece it is out of step.

``cut_out`` does all of it in order, for a cut sheet and for the tools that cut the timeline directly.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from . import cut_compile as cc, cut_sheet as cs, edit_ledger as el
from .studio_transitions import KEY as TRANSITIONS
from .cut_clock import after_cut, chapters_follow

HARM = ('', '会被切掉一截', '会被整个删掉')
SHORT_MS = 5000                 # a sound this long belongs to its moment; a longer one is music and outlives it
NUDGED_MS = 2000                # the recording's sound may lie this far beside its picture, moved there to match it
ALIKE = .1                      # a file this much longer or shorter than the recording was recorded beside it; music hardly is
SPOKEN = re.compile(r'麦克风|麥克風|话筒|話筒|(?<![a-z])mic(?![a-z])|microphone', re.I)    # and one whose track or file says so
STEMS = 'audio_stem_replacements'       # separated voices that stand in for a sound track: their tracks and from when to when
PLACED = {'start', 'end', 'in', 'out', 'split'}


def _harm(start, end, cut_from, cut_to, kind) -> int:
    """What a cut does to a clip, as a place in ``HARM``: nothing beside it, and nothing where the clip reaches past
    it on both sides."""
    if min(end, cut_to) - max(start, cut_from) <= el.SLACK_MS:
        return 0
    if start >= cut_from - el.SLACK_MS and end <= cut_to + el.SLACK_MS:
        return 2
    begins, ends = start < cut_from - el.SLACK_MS, end > cut_to + el.SLACK_MS
    if kind != 'film':              # a still looks the same without its head; music may begin with the film
        begins = begins or start <= (cut_from if kind == 'held' else 0) + el.SLACK_MS
        ends = ends or end >= cut_to - el.SLACK_MS
    return 0 if begins and ends else 1


def recordings(project, ledger) -> set:
    """Ids of the clips that are the recording: the project's own media, and every other file on the main track with a
    moving picture and sound of its own. A photo or a sticker there is something a person placed; what the AI put there
    is not the recording either."""
    from ..projects.studio_project import asset_has_video
    from .held_pictures import held
    from .studio_media_pool import asset_has_audio, primary_video_track_id
    shot = {asset.asset_id for asset in project.media_pool if asset_has_video(asset) and asset_has_audio(asset) and not held(asset)}
    ours, main = cc.ai_clips(project, ledger), primary_video_track_id(project)
    return {clip.id for _kind, _track, clip in cc.recording_pieces(project, ledger)} | {
        clip.id for track in project.video_tracks if track.id == main for clip in track.clips
        if clip.asset_id in shot and clip.id not in ours}


def film_sounds(project, ledger) -> tuple:
    """Ids of the sounds on tracks of their own that must stay in step with the picture: ``(its own, recorded beside it)``.

    Its own: voices separated from it, and its sound where a person took it off the picture and moved it a little. Beside
    it: a file about as long as the recording, or as all of them together, or named as a microphone, that lies there as if
    both had been started together. Such a file may be music all the same; then it is cut too, because speech out of step is worse."""
    ours, films = cc.ai_clips(project, ledger), recordings(project, ledger)
    lanes = {lane for row in project.studio_state.get(STEMS) or () for lane in row['lanes']}
    assets = {asset.asset_id: asset for asset in project.media_pool}
    pieces = [piece for piece in el.film_pieces(project, ours).values() if piece.clip in films]
    lengths, begins = {}, {}

    def length_of(asset_id):
        return int(getattr(assets.get(asset_id), 'duration_ms', 0) or 0)
    for piece in pieces:
        begins.setdefault(piece.asset, sum(lengths.values()))
        lengths[piece.asset] = max(lengths.get(piece.asset, 0), length_of(piece.asset), piece.last)
    whole, own, beside = sum(lengths.values()), set(), set()

    def started_together(track, clip, piece):
        at = max(clip.timeline_in_ms, piece.start)
        shown = piece.first + (at - piece.start) * piece.rate
        late = clip.source_in_ms + (at - clip.timeline_in_ms) * (clip.playback_rate or 1.) - shown
        if clip.asset_id in lengths:
            return clip.asset_id == piece.asset and abs(late) <= NUDGED_MS
        length = length_of(clip.asset_id) or clip.source_out_ms
        named = SPOKEN.search(f'{track.name} {cc.clip_name(clip, assets.get(clip.asset_id))}')
        return any((named or abs(length - film) <= max(NUDGED_MS, film * ALIKE))
                   and abs(late - before) <= max(NUDGED_MS, film * ALIKE)
                   for film, before in ((lengths[piece.asset], 0), (whole, begins[piece.asset])))
    for track in project.audio_tracks:
        for clip in track.clips:
            if track.id in lanes:
                own.add(clip.id)
            elif not clip.linked_video_clip_id and clip.id not in ours and any(
                    started_together(track, clip, piece) for piece in pieces if piece.start < clip.timeline_out_ms
                    and clip.timeline_in_ms < piece.start + (piece.last - piece.first) / piece.rate):
                (own if clip.asset_id in lengths else beside).add(clip.id)
    return own, beside


def recording_ids(project, ledger) -> set:
    """Ids of all that is cut where the picture is."""
    return recordings(project, ledger).union(*film_sounds(project, ledger))


def long_sounds(project, ranges, ledger) -> tuple:
    """Names of a person's long sounds that play across ``ranges``: ``(recorded beside the film, taken for music)``."""
    ours, (own, beside) = cc.ai_clips(project, ledger), film_sounds(project, ledger)
    assets, found = {asset.asset_id: asset for asset in project.media_pool}, ([], [])
    for kind, _track, clip in cc.timeline_clips(project):
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        if (kind == 'audio' and clip.id not in ours and clip.id not in own and (clip.id in beside or end - start > SHORT_MS)
                and any(start < last - el.SLACK_MS and end > first + el.SLACK_MS for first, last in ranges)):
            found[clip.id not in beside].append(f'「{cc.clip_name(clip, assets.get(clip.asset_id))}」')
    return tuple(list(dict.fromkeys(names)) for names in found)


def sound_notes(beside, music) -> list:
    """What a cut did to the long sounds ``long_sounds`` found, for the answer."""
    return ([f"和录像一起录的{'、'.join(beside)}在同样的地方切开，和画面还是对得上"] if beside else []) + ([
        f"{'、'.join(music)}当成配乐，没有切开，结尾提前；它要是和录像同时录的声音，现在就和画面对不上了，请用户按 Ctrl+Z"] if music else [])


def hand_on(working, clip_id, last_id) -> None:
    """A sound was cut in pieces: the fade at its end, and what joins it to the next one, are on the last of them."""
    for record in working.studio_state.get(TRANSITIONS) or ():
        if record.get('media') == 'audio' and record.get('left_clip_id') == clip_id:
            record['left_clip_id'] = last_id


def locked_after(project, start, locked_speakers=()) -> list:
    """One sentence for every locked track, picture, sound or captions, with something after ``start``. The rest of the
    film would move without it."""
    from ..projects.document_read import read_cues
    from .studio_clip_edit import video_track_locked
    assets, lines, told = {asset.asset_id: asset for asset in project.media_pool}, [], set()
    for track in [*project.video_tracks, *project.audio_tracks]:
        late = [clip for clip in track.clips if clip.timeline_out_ms > start + el.SLACK_MS]
        if late and video_track_locked(project, track):
            first = min(late, key=lambda clip: clip.timeline_in_ms)
            lines.append(f'轨道「{track.name or track.id}」锁住了，上面的「{cc.clip_name(first, assets.get(first.asset_id))}」'
                         '会留在原处；请用户先解锁')
    names = {speaker.id: speaker.name for speaker in project.speakers}
    for cue in read_cues(project) if locked_speakers else ():
        if cue.speaker_id in locked_speakers and cue.speaker_id not in told and cue.end_ms > start:
            told.add(cue.speaker_id)
            lines.append(f'「{names.get(cue.speaker_id) or cue.speaker_id}」的字幕锁住了，会留在原处；请用户先解锁')
    return lines


def check(project, ranges, ledger, named=()) -> list:
    """One sentence for every clip a person added, or worked on, that cutting ``ranges`` out would delete or shorten;
    the cut may be made when there is none. ``named``: ids a person asked to lose in so many words."""
    from .held_pictures import held
    ours = cc.ai_clips(project, ledger)
    recording = recording_ids(project, ledger)
    assets, state, lines = {asset.asset_id: asset for asset in project.media_pool}, None, []
    for kind, track, clip in cc.timeline_clips(project):
        if track.locked or clip.id in recording or clip.id in named:
            continue
        asset = assets.get(clip.asset_id)
        sort = 'sound' if kind == 'audio' else 'held' if asset is not None and held(asset) else 'film'
        harm = max((_harm(clip.timeline_in_ms, clip.timeline_out_ms, start, end, sort) for start, end in ranges), default=0)
        key, whose = ours.get(clip.id), '人加的'
        if harm and key:                    # the AI's own may go, except what a person worked on
            state = state or el.capture(project, ledger)
            changed = el.hand(state, ledger['objects'][key])
            whose = '人改过的' if changed & PLACED or harm == 2 and changed else ''     # the rest is laid out again
        if harm and whose:
            lines.append((clip.timeline_in_ms, f'「{cc.clip_name(clip, asset)}」（{track.name}，'
                          f'{cs.format_time(clip.timeline_in_ms)}–{cs.format_time(clip.timeline_out_ms)}）是{whose}，{HARM[harm]}'))
    return [line for _start, line in sorted(lines)]


def _close(clip, start, end, stays) -> bool:
    """Move or shorten one sound for a cut from ``start`` to ``end``; False when it goes with it."""
    length = end - start
    if clip.timeline_in_ms >= end - el.SLACK_MS:
        clip.timeline_in_ms -= length
        clip.timeline_out_ms -= length
    elif clip.timeline_out_ms > start + el.SLACK_MS:
        if clip.timeline_in_ms >= start - el.SLACK_MS:                      # it began in what is gone
            if not stays:
                return False
            left = clip.timeline_out_ms - (end if clip.timeline_out_ms > end else clip.timeline_in_ms)
            clip.timeline_in_ms, clip.timeline_out_ms = start, start + left
        else:
            clip.timeline_out_ms = max(start, clip.timeline_out_ms - length)
        clip.source_out_ms = clip.source_in_ms + round((clip.timeline_out_ms - clip.timeline_in_ms) * (clip.playback_rate or 1.))
    return True


def shift_sounds(working, ranges, ledger) -> list:
    """Sounds on their own tracks follow a cut of ``ranges``; the names of the AI's that went with it.

    Run on the timeline as it is before the cut. Music across it stays one piece and ends earlier. The recording's own
    sound, voices separated from it and what was recorded beside it are cut where the picture is. A sound of the sheet that
    began inside the part waits at the cut, to be laid out again; one another tool put there for that moment has lost it
    and is removed."""
    from .studio_clip_edit import _ripple_independent_audio
    from .studio_media_pool import prune_emptied_tracks
    ours = cc.ai_clips(working, ledger)
    recording = recording_ids(working, ledger)
    gone, emptied = [], set()

    def stays(clip):
        key = ours.get(clip.id)
        return key is None or cs.is_item_key(key) or clip.timeline_out_ms - clip.timeline_in_ms > SHORT_MS
    for start, end in sorted(ranges, reverse=True):         # from the back: the times of what is before stay true
        for track in working.audio_tracks:
            if track.locked or track.stream_ordinal >= 0:
                continue
            spoken = SimpleNamespace(id=track.id, locked=False, stream_ordinal=-1, clips=[c for c in track.clips if c.id in recording])
            _ripple_independent_audio(SimpleNamespace(av_track_groups=[], audio_tracks=[spoken]), start, end)
            for clip in spoken.clips:
                for left in spoken.clips if clip.id not in recording else ():
                    if left.timeline_out_ms == clip.timeline_in_ms:
                        hand_on(working, left.id, clip.id)
            kept = []
            for clip in track.clips:
                if clip.id in recording:
                    continue
                began = clip.timeline_in_ms
                if clip.linked_video_clip_id or _close(clip, start, end, stays(clip)):
                    kept.append(clip)
                else:
                    gone.append(f'{ledger["objects"][ours[clip.id]]["what"]} {cs.format_time(began)}')
            recording |= {clip.id for clip in spoken.clips}
            if track.clips and not kept and not spoken.clips:
                emptied.add(track.id)
            track.clips = sorted(kept + spoken.clips, key=lambda clip: (clip.timeline_in_ms, clip.id))
    if working.studio_state.get(STEMS):
        rows = [dict(row, **{end: after_cut(row[end], ranges) for end in ('start', 'end')}) for row in working.studio_state[STEMS]]
        working.studio_state[STEMS] = [row for row in rows if row['end'] > row['start']]
    prune_emptied_tracks(working, emptied)
    return gone[::-1]


def in_the_way(project, ranges, ledger, named=()) -> list:
    """Why the film may not be cut like that: it would go through something a person put there."""
    return [f'删段会碰到 {line}；请避开它，或请用户先挪开' for line in check(project, ranges, ledger, named)]


def cut_out(project, ranges, writing, *, label, sounds_label, named=(), locked_speakers=()) -> list:
    """Cut ``ranges`` (merged, in order) out of the whole film: pictures, captions and sounds, and what follows closes up.
    The names of the AI's sounds that went with it.

    ``writing``: the ``edit_ledger_commands.Writing`` of the edit this belongs to, with nothing done since its last note;
    the caller notes the cut. Raises ``CutSheetError`` when it would go through something a person put there."""
    from .studio_clip_edit import ripple_ranges_command
    from .studio_media_commands import media_graph_command
    problems, gone = in_the_way(project, ranges, writing.table, named), []
    if problems:
        raise cs.CutSheetError(problems)
    if project.studio_state.get(STEMS) or any(not clip.linked_video_clip_id for track in project.audio_tracks for clip in track.clips):
        writing.push(media_graph_command(project, sounds_label,
                                         lambda working: gone.extend(shift_sounds(working, ranges, writing.table))))
    writing.push(ripple_ranges_command(project, ranges, locked_speakers=locked_speakers, label=label))
    names = {**survivors(project, writing.state), **beheaded(project, writing.state, writing.table)}
    if names:
        writing.push(rename_command(project, names))
    return gone


def _loose(tracks) -> list:
    return [(track.id, clip) for track in tracks for clip in track.clips if not clip.linked_video_clip_id]


def _sounds_after(project, moved):
    """The step that gives the sounds on their own tracks the places they have in ``moved``, a ``shift_sounds`` made ready
    before the cut and not done: its pictures are those from before."""
    from .studio_media_commands import media_graph_command
    from .studio_media_pool import prune_emptied_tracks
    from .studio_transitions import reconcile_transitions
    own = {}
    for lane, clip in _loose(moved.after_audio_tracks):
        own.setdefault(lane, []).append(clip)
    ends = {record['id']: record.get('left_clip_id', '') for record in moved.after_state.get(TRANSITIONS) or ()}

    def lay(working):
        used = {track.id for track in working.audio_tracks if track.clips}
        for track in working.audio_tracks:
            track.clips = sorted([clip for clip in track.clips if clip.linked_video_clip_id] + own.get(track.id, []),
                                 key=lambda clip: (clip.timeline_in_ms, clip.id))
        for record in working.studio_state.get(TRANSITIONS) or ():
            if record.get('media') == 'audio' and record.get('id') in ends:
                record['left_clip_id'] = ends[record['id']]
        if STEMS in moved.after_state:
            working.studio_state[STEMS] = moved.after_state[STEMS]
        prune_emptied_tracks(working, used)
        reconcile_transitions(working)
    return media_graph_command(project, '声音跟着删段前移', lay)


def push_listed(project, stack, command, ranges, why) -> list:
    """Do ``command``, which cuts ``ranges`` (merged, in order) out of the film, as one undo step with a row for each of
    them in the list of the AI's edits. What a person had put there and the cut takes or shortens, one sentence each.
    A command that leaves the sounds on their own tracks where they were gets that as well: the chat's own cuts them
    itself, the pause cuts do not."""
    from ..studio.rehearsal import one_step
    from .edit_ledger_commands import Writing
    from .studio_media_commands import media_graph_command
    table = Writing(project, stack.push).table
    touched, heard = check(project, ranges, table), long_sounds(project, ranges, table)
    moved = media_graph_command(project, '', lambda working: shift_sounds(working, ranges, table))
    with one_step(stack, project, command.text()) as step:
        project = step.project
        writing = Writing(project, step.push)
        step.push(command)
        if _loose(project.audio_tracks) == _loose(moved.before_audio_tracks) != _loose(moved.after_audio_tracks):
            step.push(_sounds_after(project, moved))
            touched += sound_notes(*heard)
        names = {**survivors(project, writing.state), **beheaded(project, writing.state, writing.table)}
        if names:
            rename = rename_command(project, names)
            rename.changed = command.changed
            step.push(rename)
        writing.note_each([dict(what=f'删掉 {cs.short_time(a)}–{cs.short_time(b)}（{(b - a) / 1000:.1f} 秒）', why=why, about='cut',
                                span=(after_cut(a, ranges),) * 2, fixed=True) for a, b in ranges])
        writing.close()
    return touched


def survivors(project, before) -> dict:
    """``{piece: the id of the clip it is what is left of}`` where a cut took a clip's beginning, and with it the id.
    Only pieces the cut made: one that was razored before has an id of its own that is known."""
    from .studio_edit_sequence import sequence_of
    lineage, found = sequence_of(project).segment_lineage, {}
    clips = [clip for track in project.video_tracks for clip in track.clips]
    taken = {clip.id for clip in clips}
    for clip in sorted(clips, key=lambda clip: clip.timeline_in_ms):
        if ('video', clip.id) not in before.rows:
            whole = next((name for name in lineage.get(clip.id, ()) if ('video', name) in before.rows), None)
            if whole is not None and whole not in taken:
                found[clip.id] = whole
                taken.add(whole)
    return found


def beheaded(project, before, ledger) -> dict:
    """``{id of the piece that is left: the clip's own id}`` for the AI's clips of which a cut took the beginning: that
    is the piece the id stayed with. ``before``: the ``edit_ledger.State`` from before the cut."""
    here, found = {clip.id for track in project.video_tracks for clip in track.clips}, {}
    for item in ledger['objects'].values():
        if item['kind'] == 'video' and item['id'] not in here and ('video', item['id']) in before.rows:
            left = el.family(project, item['id'])
            if left:
                found[left[0][1].id] = item['id']
    return found


def rename_command(project, names):
    """``keep_ids`` as a step of its own. The edit sequence names the main track's pieces too, so it is part of it."""
    from .studio_clip_edit import _finalize_edit, _split_preserves_captions, _working_copy
    working = _working_copy(project, independent=False, preserve_captions=_split_preserves_captions(project))
    keep_ids(working, names)
    return _finalize_edit(project, working, 'AI 剪辑：剩下的一段还是原来的片段')


def keep_ids(working, names) -> None:
    """Rename pieces of clips, ``{piece: clip}``. The pieces come from the cut just made, so only what the cut itself
    wrote knows them: links of sound, transitions and what each piece was cut from."""
    from .studio_edit_sequence import sequence_of
    for track in working.video_tracks:
        for clip in track.clips:
            clip.id = names.get(clip.id, clip.id)
    for track in working.audio_tracks:
        for clip in track.clips:
            clip.linked_video_clip_id = names.get(clip.linked_video_clip_id, clip.linked_video_clip_id)
    for record in working.studio_state.get(TRANSITIONS) or ():
        for end in ('left_clip_id', 'right_clip_id'):
            if record.get(end) in names:
                record[end] = names[record[end]]
    sequence = sequence_of(working)
    sequence.segment_lineage = {piece: list(dict.fromkeys(names.get(name, name) for name in clips))
                                for piece, clips in sequence.segment_lineage.items() if piece not in names}
