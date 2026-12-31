"""Captions carried by a clip, a control layer or a tracked object.

The reference has the shape ``timeline/parenting.py`` describes and lives in the caption's receipt,
``studio_state['caption_timeline']['instances'][cue id]['parentRef']``. Splitting, merging, cutting,
moving and copying a caption already hand the receipt on, so the new captions keep their parent.

The caption's own values never change while it is bound. A ``Carrier`` turns a caption pose
(project pixels, percent, degrees clockwise) into the one a viewer sees; the live scene, the ASS
compiler, the browser renderer and the still route all use it. Both languages share the parent.
"""
from __future__ import annotations

import copy
from hashlib import blake2b

from PySide6.QtGui import QUndoCommand

from ..projects.document_read import read_fields
from ..timeline import parenting
from ..timeline.layer_placement import inverse, point
from ..timeline.studio_caption_timeline import KEY as TIMELINE, locked_caption_speakers
from ..timeline.video_keyframes import MODIFIERS, MOTION

CLOCK = '_caption_clock_ms'     # on an export segment whose captions start at zero: project time of its start
_COMPANION = '#tr'
_POSE = ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation')
_digests = {}                   # id(part of a rig) -> (that part, digest); the parts are reused between frames


def _receipts(project):
    timeline = read_fields(project, 'studio_state').get(TIMELINE) or {}
    instances = timeline.get('instances')
    # A truth test on an IndexedDictionary materializes the entire timeline.
    return instances if instances is not None else {}


def ref_of(project, cue_id):
    """The stored parent of a caption (or of its translation line), or None."""
    receipt = _receipts(project).get(str(cue_id).removesuffix(_COMPANION))
    return parenting.ref_of(receipt.get(parenting.KEY)) if receipt else None


def summary_refs(project, cue_ids):
    """An empty summary means no bindings, otherwise include every unbound row too."""
    receipts = _receipts(project)
    check = getattr(receipts, 'may_have_parents', None)
    if check is not None and not check():
        return
    if type(receipts) is dict and not receipts:
        return
    for key in cue_ids:
        receipt = receipts.get(str(key).removesuffix(_COMPANION))
        yield parenting.ref_of(receipt.get(parenting.KEY)) if receipt else None


def canvas_aspect(project):
    """Shape of the picture the captions lie on: the output's during an export."""
    output = (vars(project).get('_output_canvas') or {}).get('output')
    if output:
        return output[0]/output[1]
    if project.media.width and project.media.height:
        return parenting.canvas_aspect(project)
    return _resolution(project)[0]/_resolution(project)[1]


def _resolution(project):
    settings = project.render_settings
    return max(1, int(settings.get('play_res_x', 1920))), max(1, int(settings.get('play_res_y', 1080)))


def _digest(value):
    held = _digests.get(id(value))
    if held is None or held[0] is not value:
        if len(_digests) >= 256:
            _digests.clear()
        held = _digests[id(value)] = value, blake2b(repr(value).encode(), digest_size=12).hexdigest()
    return held[1]


class Carrier:
    """The parents of one caption. Plain data: safe in worker threads and shared by copies."""
    __slots__ = ('rig', 'aspect', 'width', 'height', 'clock', 'moving', 'key')

    def __init__(self, rig, aspect, width, height, clock=0.):
        self.rig, self.aspect, self.width, self.height, self.clock = rig, aspect, width, height, clock
        self.moving = any(len(points) > 1 for link in rig for points in (link['effects'].get(MOTION) or {}).values()) \
            or any(link['effects'].get(MODIFIERS) or len((link.get('anchor') or {}).get('x') or ()) > 1 for link in rig)
        self.key = (aspect, clock, *((repr([value for name, value in link.items() if name not in ('effects', 'anchor')]),
                                      _digest(link['effects']), _digest(link['anchor']) if link.get('anchor') else '')
                                     for link in rig))

    def __deepcopy__(self, memo):
        return self

    def movement(self, ms):
        return parenting.carry(self.rig, ms+self.clock, self.aspect)

    def _at(self, matrix, x, y):
        x, y = point(matrix, x/self.width*self.aspect, y/self.height)
        return x/self.aspect*self.width, y*self.height

    def pose(self, values, ms, movement=None):
        """The pose on screen of a caption whose own pose is ``values``."""
        movement = self.movement(ms) if movement is None else movement
        x, y = self._at(movement, values['position_x'], values['position_y'])
        rotation, wide, high = parenting.spun(movement, float(values.get('rotation', 0.)))
        return dict(values, position_x=x, position_y=y, rotation=rotation, scale_x=values['scale_x']*wide,
                    scale_y=values['scale_y']*high)

    def own(self, x, y, ms):
        """The caption's own position for a place on the canvas."""
        return self._at(inverse(self.movement(ms)), x, y)


class Carriers:
    """Carriers by caption id. Captions bound together share one.

    ``family`` is a Family or a function that returns one; it is only called when a caption has a parent."""

    def __init__(self, project, family=None):
        self.project, self._made = project, {}
        self._family = family or (lambda: parenting.Family.of(project))

    def of(self, cue_id):
        ref = ref_of(self.project, cue_id)
        if ref is None:
            return None
        key = repr(ref)
        if key not in self._made:
            if callable(self._family):
                self._family = self._family()
            rig = self._family.rig(ref)
            self._made[key] = rig and Carrier(rig, canvas_aspect(self.project), *_resolution(self.project),
                                              vars(self.project).get(CLOCK, 0.))
        return self._made[key]

    def among(self, cues):
        """{id: carrier} of the captions whose place the parents change."""
        return {cue.id: carrier for cue in cues if (carrier := self.of(cue.id))
                and (carrier.moving or not parenting.still(carrier.movement(0)))}


def moves(project, cue):
    """Whether a caption's parents change its pose while it is on screen."""
    carrier = Carriers(project).of(cue.id)
    return carrier is not None and carrier.moving


# ---- changing a project

def bind(project, cue_ids, parent_id, project_ms, *, mask_id='', follow_size=True):
    """Hang captions on a clip or on one of its masks; what is on screen at ``project_ms`` stays there.

    When none of them is on screen then, the moment the first one appears is used."""
    cues = _captions(project, cue_ids)
    stamp = project_ms if any(cue.start_ms <= project_ms < cue.end_ms for cue in cues) else cues[0].start_ms
    family = parenting.Family.of(project)
    ref = family.reference(parent_id, stamp, canvas_aspect(project), mask_id=mask_id, follow_size=follow_size)
    _let_go(project, cues, project_ms, Carriers(project, family))
    _store(project, {cue.id: ref for cue in cues})
    return {cue.id: ref for cue in cues}


def release(project, cue_ids, project_ms):
    """Remove the captions' parent; each stays where it is at ``project_ms``, or where it first appears."""
    cues = _captions(project, cue_ids)
    _let_go(project, cues, project_ms, Carriers(project))
    _store(project, {cue.id: None for cue in cues})


def release_orphans(project, before, project_ms):
    """Free the captions of clips (or masks) that are gone. ``before`` is the Family with them."""
    family, carriers = parenting.Family.of(project), Carriers(project, before)
    freed = [cue for cue in project.cues if (ref := ref_of(project, cue.id)) and family.rig(ref) is None and carriers.of(cue.id)]
    _let_go(project, freed, project_ms, carriers)
    _store(project, {cue.id: None for cue in freed})
    return [cue.id for cue in freed]


def _captions(project, cue_ids):
    wanted = {str(identity).removesuffix(_COMPANION) for identity in cue_ids}
    cues = sorted((cue for cue in project.cues if cue.id in wanted), key=lambda cue: (cue.start_ms, cue.id))
    if not cues:
        raise KeyError('caption')
    locked = locked_caption_speakers(project)
    if any(cue.speaker_id in locked for cue in cues):
        raise ValueError('轨道已锁定，请先解锁')
    return cues


def _store(project, refs):
    timeline = project.studio_state.get(TIMELINE) or {'version': 1}
    instances = dict(timeline.get('instances') or {})
    for cue_id, ref in refs.items():
        receipt = {name: value for name, value in (instances.get(cue_id) or {}).items() if name != parenting.KEY}
        if ref:
            receipt[parenting.KEY] = copy.deepcopy(ref)
        if receipt:
            instances[cue_id] = receipt
        else:
            instances.pop(cue_id, None)
    project.studio_state[TIMELINE] = dict(timeline, instances=instances)


def _let_go(project, cues, project_ms, carriers):
    """Write the parents' movement of that moment into each caption's values and keyframes."""
    for cue in cues:
        carrier = carriers.of(cue.id)
        if carrier is None:
            continue
        movement = carrier.movement(project_ms if cue.start_ms <= project_ms < cue.end_ms else cue.start_ms)
        if not parenting.still(movement):
            cue.transform = _baked(project, cue, carrier, movement)


def _baked(project, cue, carrier, movement):
    from .bilingual_layout import is_companion, project_display_cues
    from .caption_group_transform import inverse_changes
    from .caption_keyframes import sampled
    from .caption_layer_transform import LAYER_KEY, resolved_values
    rows = {row.transform.get('_language_materialized') or ('translation' if is_companion(row.id) else 'original'): row
            for row in project_display_cues(project, [cue])}
    transform = copy.deepcopy(cue.transform or {})
    layers = transform.setdefault(LAYER_KEY, {})
    for language in ('original', 'translation'):
        base = resolved_values(project, cue, language, displayed=rows.get(language))
        if base is None:
            continue
        row = layers.setdefault(language, {})
        curves = row.get('keyframes') or {}
        after = carrier.pose(base, 0, movement)
        row.update(inverse_changes(project, cue, {name: after[name] for name in _POSE
                                                  if name.startswith('position') or abs(after[name]-base[name]) > 1e-9}))
        changed = {}
        for names in (('position_x', 'position_y'), ('scale_x',), ('scale_y',), ('rotation',)):
            # A turn mixes x and y, so both need a key wherever one has one.
            stamps = {key[0]: key[2] for name in reversed(names) for key in curves.get(name) or ()}
            for name in names if stamps else ():
                own = {key[0]: key[2] for key in curves.get(name) or ()}
                changed[name] = [[stamp, carrier.pose(sampled(base, curves, stamp), 0, movement)[name],
                                  own.get(stamp, stamps[stamp])] for stamp in sorted(stamps)]
        if changed:
            row['keyframes'] = {**curves, **changed}
    return transform


class CaptionParentCommand(QUndoCommand):
    """One undo step over the parents of captions and, where a parent is left, their transforms."""

    def __init__(self, project, text, cue_ids, mutate, changed=None):
        super().__init__(text)
        self.project, self.changed = project, changed
        ids = {str(identity).removesuffix(_COMPANION) for identity in cue_ids}
        working = copy.copy(project)
        from ..projects.document_read import caption_list
        working.cues = [copy.deepcopy(cue) if cue.id in ids else cue for cue in caption_list(project)]
        working.studio_state = dict(project.studio_state)
        mutate(working)
        self.before, self.after = self._read(project, ids), self._read(working, ids)

    @staticmethod
    def _read(project, ids):
        from ..projects.document_read import read_selected
        receipts = _receipts(project)
        return {cue.id: (copy.deepcopy((receipts.get(cue.id) or {}).get(parenting.KEY)), copy.deepcopy(cue.transform))
                for cue in read_selected(project, ids)}

    def _apply(self, rows):
        from ..projects.studio_runtime_state import DirtyDomain
        from ..timeline.studio_commands import _commit_mutation

        def mutate():
            for cue in self.project.cues:
                if cue.id in rows and cue.transform != rows[cue.id][1]:
                    cue.transform = copy.deepcopy(rows[cue.id][1])
            _store(self.project, {cue_id: ref for cue_id, (ref, _transform) in rows.items()})

        _commit_mutation(self.project, action_id=self.text(), cue_ids=tuple(rows), mutate=mutate, changed=self.changed,
                         dirty=(DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.TRANSFORM
                                | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.AUTOSAVE | DirtyDomain.PROJECT_METADATA),
                         sync_caption_words=False, studio_state_keys=(TIMELINE,))

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


def bind_command(project, cue_ids, parent_id, project_ms, *, mask_id='', follow_size=True, changed=None, text='绑定父级'):
    return CaptionParentCommand(project, text, cue_ids, changed=changed, mutate=lambda working: bind(
        working, cue_ids, parent_id, project_ms, mask_id=mask_id, follow_size=follow_size))


def release_command(project, cue_ids, project_ms, *, changed=None, text='解除父级'):
    return CaptionParentCommand(project, text, cue_ids, changed=changed,
                                mutate=lambda working: release(working, cue_ids, project_ms))


# ---- edits that take a parent away

def hand_over(project, handover):
    """Give the captions of cut clips the pieces they are on screen with now (``parenting.Handover``)."""
    refs = {key: ref for key, receipt in _receipts(project).items() if (ref := receipt.get(parenting.KEY))}
    if refs:
        _store(project, {cue.id: ref for cue in project.cues if cue.id in refs
                         and (ref := handover.ref(refs[cue.id], cue.start_ms, cue.end_ms)) is not refs[cue.id]})


def handed_over(root, handover):
    """``hand_over`` for a caption revision: the revision after it, ``root`` itself when nothing changes."""
    import marshal
    from types import MappingProxyType
    from ..timeline.caption_revision import editable
    from ..timeline.managed_caption_fields import with_rows
    boundaries, rows = {}, []
    for key, raw in root.parents().items():
        row = root.tree.get_by_id(key)
        if (ref := handover.ref(raw, row.start_ms, row.end_ms)) is not raw:
            receipt, override = root.row_state(key)
            boundaries[key] = marshal.dumps(({**receipt, parenting.KEY: ref}, override), 2)
            rows.append(editable(row))
    if not rows:
        return root
    after = with_rows(root, rows)
    after.boundaries = MappingProxyType(boundaries)
    return after


class KeepChildren(QUndoCommand):
    """An edit that removes parents, and what keeps their layers and captions in place: one undo step."""

    def __init__(self, project, command, project_ms):
        super().__init__(command.text())
        self.project, self.command, self.stamp, self.after = project, command, project_ms, None
        self.before = parenting.Family(copy.deepcopy(project.video_tracks), project.media_pool)

    def _release(self):
        from ..timeline.studio_media_commands import media_graph_command
        yield media_graph_command(self.project, self.text(),
                                  lambda working: parenting.release_orphans(working, self.before, self.stamp))
        family = parenting.Family.of(self.project)
        freed = [cue.id for cue in self.project.cues if (ref := ref_of(self.project, cue.id)) and family.rig(ref) is None]
        if freed:
            yield CaptionParentCommand(self.project, self.text(), freed,
                                       lambda working: release_orphans(working, self.before, self.stamp))

    def redo(self):
        self.command.redo()
        if self.after is None:
            self.after = []
            for command in self._release():
                command.redo()
                self.after.append(command)
            self.before = None
        else:
            for command in self.after:
                command.redo()

    def undo(self):
        for command in reversed(self.after):
            command.undo()
        self.command.undo()


def _stored_parents(project):
    """The parent of every receipt that has one."""
    receipts = _receipts(project)
    # A long caption document knows its bindings. Listing its receipts moves the words of every caption
    # through every cut made so far: Q and W held the window for seconds on 2,000 captions.
    known = getattr(receipts, 'stored_parents', None)
    if known is not None:
        return list(known().values())
    return [receipt[parenting.KEY] for receipt in receipts.values() if receipt.get(parenting.KEY)]


def keep_children(project, command, project_ms):
    """``command``, or a step around it when it takes a parent away.

    A command that can remove layers or masks says what it leaves: ``video_tracks_after()``."""
    leaves = getattr(command, 'video_tracks_after', None)
    if leaves is None:
        return command
    family = parenting.Family.of(project)
    # On an indexed document this is a proof over the base and the edited
    # boundaries. Iterating all receipts would replay every timeline edit.
    captions = _stored_parents(project)
    refs = [clip.effects[parenting.KEY] for clip in family.clips.values() if (clip.effects or {}).get(parenting.KEY)]
    if not refs and not captions:
        return command
    after = parenting.Family(leaves(), project.media_pool)
    if handed := getattr(command, 'handed', None):
        # A cut parent may now be represented by a surviving child.
        captions = [raw for raw in captions if (ref := parenting.ref_of(raw)) is None
                    or handed.isdisjoint(one['clip_id'] for one in parenting.each_of(ref))]
        refs = [clip.effects[parenting.KEY] for clip in after.clips.values() if (clip.effects or {}).get(parenting.KEY)]
    if any(after.rig(ref) is None and family.rig(ref) is not None for ref in (*refs, *captions)):
        return KeepChildren(project, command, project_ms)
    return command
