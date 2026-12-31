"""Prepare caption clocks without running a command against the live project.

Rust accepts one studio_edit covering the rows, recognition receipts and
term overrides. Checkout replays those exact records, including absent keys.
"""
from __future__ import annotations

from copy import deepcopy
import marshal
from types import MappingProxyType

from ..projects.edit_journal import changes
from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from ..timeline.caption_locks import command_blocked
from ..timeline.caption_revision import editable
from ..timeline.managed_caption_fields import managed_root, reviewed_inputs, with_rows
from ..timeline.studio_caption_timeline import CLOCK, KEY, sync_caption_interval_words


_DIRTY = (D.CUE_TIMING | D.TIMELINE_INDEX | D.TIMELINE_PIXELS | D.NATIVE_SUBTITLE
          | D.ADVANCED_PREVIEW | D.QC | D.AUTOSAVE)
_CLOCKS = {'word_base_interval', 'word_base_words', 'word_base_alignment', 'word_clock_offset_ms',
           'words', 'word_alignment', 'display_interval', CLOCK}
_TERMS = 'term_word_overrides'
_GEOMETRY = {'start_ms', 'end_ms', 'speaker_id'}


def _rank(tree, key):
    return tree.original_ranks[key] if tree.original_ranks is not None else tree.row_number(key)


def _revision(root, rows, clocks):
    after = with_rows(root, rows)
    after.boundaries = MappingProxyType({key: marshal.dumps(pair, 2) for key, pair in clocks.items()})
    return after.seal()


def prepare(project, cmd):
    """Return (records, dirty) or leave a compound/legacy edit to its owner."""
    from ..timeline.managed_caption_splice import ManagedIntervals
    from ..timeline.studio_commands import BatchTimingCommand, EditCueIntervalsCommand

    kind = type(cmd)
    if kind not in (BatchTimingCommand, EditCueIntervalsCommand, ManagedIntervals) or cmd.project is not project:
        return None
    root = managed_root(project)
    if root is None:
        return None
    if command_blocked(project, cmd):
        raise ValueError('字幕轨道已锁定，未修改。')
    if kind is ManagedIntervals:
        # This planner has already checked neighbours and frozen word clocks.
        # A different parent can have the same times with different evidence.
        if cmd.caption_roots[0] is not root:
            raise ValueError('字幕已变化，请重新选择')
        records = cmd.journal_delta(project, changes)
        if records and not any(r[0][0] == 'cues' for r in records):
            return None
        return records, _DIRTY
    if reviewed_inputs(project) or not cmd.after:
        return None
    if cmd.before.keys() != cmd.after.keys():
        raise ValueError('字幕范围已变化')
    records, rows, previous, clocks = [], [], [], {}
    for key, values in cmd.after.items():
        row = root.tree.get_by_id(key)
        if row is None:
            raise ValueError('字幕已删除，请重新选择')
        old = (row.start_ms, row.end_ms)
        if kind is EditCueIntervalsCommand:
            old += (row.speaker_id,)
        if old != cmd.before[key]:
            raise ValueError('字幕已变化，请重新选择')
        if old == values:
            continue
        cue = editable(row)
        cue.start_ms, cue.end_ms = values[:2]
        if kind is EditCueIntervalsCommand:
            cue.speaker_id = values[2]
        cue.validate()
        rows.append(cue)
        previous.append(row)
        if old[:2] == values[:2]:
            continue
        receipt, override = root.row_state(key)
        if not receipt:
            continue
        # The ordinary command derives base clocks lazily. A trim changes
        # display bounds alone, while a rigid move also moves measured words.
        moved = deepcopy(receipt), deepcopy(override)
        mini = root._mini(key, *moved)
        sync_caption_interval_words(mini, cue, old[:2])
        clocks[key] = moved
        changes(receipt, moved[0], ['studio_state', KEY, 'instances', key], records)
        changes(override, moved[1], ['studio_state', _TERMS, key], records)
    if not rows:
        return [], _DIRTY
    # Neighbours at both ends of a move may give way to it or get their own end back. The rule
    # runs after the word clocks were moved and writes nothing but an end and its mark.
    from ..timeline.managed_handoffs import changes_near
    candidate = _revision(root, rows, clocks)
    handoffs = changes_near(project, candidate, cmd.after, previous=previous, before=root)
    edited = {cue.id: cue for cue in rows}
    for key, (end, transform) in handoffs.items():
        cue = edited.get(key)
        if cue is None:
            cue = edited[key] = editable(root.tree.get_by_id(key))
        cue.end_ms, cue.transform = end, transform
        cue.validate()
    captions = []
    for key, cue in edited.items():
        changes(root.tree.get_by_id(key).to_dict(), vars(cue), ['cues', _rank(root.tree, key)], captions)
    return captions + records, _DIRTY | (D.TRANSFORM if handoffs else D.NONE)


def project_timing(project, patches, dirty=None):
    """Try the sparse path only for a pure timing checkout on a managed root."""
    from .field_projection import _updates
    from .history_drawer_ui import _replay

    ranks, instances, overrides = set(), set(), set()
    for record, _ in _updates(patches):
        path = record[0]
        if len(path) == 3 and path[0] == 'cues' and path[2] in _GEOMETRY:
            if len(record) != 3 or len(record[1]) != 1 or len(record[2]) != 1:
                return False
            if type(path[1]) is not int or path[1] < 0:
                raise ValueError('无效的字幕时间位置')
            ranks.add(path[1])
        elif len(path) >= 5 and path[:3] == ['studio_state', KEY, 'instances'] and path[4] in _CLOCKS:
            instances.add(path[3])
        elif len(path) >= 4 and path[:2] == ['studio_state', _TERMS] and path[3] == 'words':
            overrides.add(path[2])
        else:
            return False
    if not ranks:
        return False
    root = managed_root(project)
    if root is None:
        return False
    if max(ranks) >= len(root.tree):
        raise ValueError('字幕已删除，请重新选择')
    cues = {rank: root.tree[rank].to_dict() for rank in sorted(ranks)}
    if not (instances | overrides).issubset({row['id'] for row in cues.values()}):
        return False
    # row_state returns fresh objects. Both entries must be retained even
    # when only the receipt changed (e.g. trimming with an existing override).
    clocks = {key: root.row_state(key) for key in instances | overrides}
    if any(clocks[k][0] is None for k in instances) or any(clocks[k][1] is None for k in overrides):
        return False
    data = {'cues': cues, 'studio_state': {
        KEY: {'instances': {k: clocks[k][0] for k in instances}},
        _TERMS: {k: clocks[k][1] for k in overrides},
    }}
    for record, reverse in _updates(patches):
        _replay(data, record, reverse)
    # sync_caption_interval_words uses () for missing words. The writer
    # stores JSON arrays and returns [] on inverse checkout.
    for key in instances:
        receipt = clocks[key][0]
        for field in ('word_base_words', 'words'):
            if receipt.get(field) == ():
                receipt[field] = []
    from ..projects.studio_project import StudioCue
    rows = [StudioCue(**value) for value in cues.values()]
    for cue in rows:
        cue.validate()
    after = _revision(root, rows, clocks)
    # Keep managed timing semantics. A timing change can move list ranks,
    # alter the active speaker and extend playback beyond the previous end.
    with state_for(project).transaction(
            project, action_id='history_checkout', dirty=(dirty or D.NONE) | _DIRTY,
            affected_cue_ids=after.splice_ids, affected_ranges=after.dirty_ranges,
            studio_state_keys=(), generation_metadata_keys=(), replace_cues=True,
            caption_switch=(root, after)):
        after.install(project, previous=root)
    return True
