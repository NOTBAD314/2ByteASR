"""The puppet of the selected clip, as the canvas tools, the card and the timeline rows share it.

``of(page)`` gives the page's one session. It knows the clip and its puppet's document and record, which part is
chosen and the source time under the playhead; it writes a change as one undo step and shows one that is still being
dragged. What a change is, is ``puppet/rig.py``'s business: ``edit`` is given a function of the document and the
record.

A part is whatever ``rig.parts`` lists: a pin, a sway chain, a bone, a parameter. A character drawn in layers also has a
chosen layer (``layer``, a part of the document): which one hangs on a bone and is painted with weights. It is a choice
beside the part's, and Delete never means it.

What she acts out (``puppet/acts.py``: a face or a pose with a beginning and an end) is chosen too: ``acting``, the id of
the act Delete means; choosing one lets go of the part and the other way round. ``place`` is where on her the card and the
picture look at (``puppet/anatomy.py``'s kinds), the same in both. ``face``, ``pose`` and ``show_pose`` are what a
click on a face and a handle do, wherever the face or the handle is.

``changed`` is emitted when the clip, its puppet (undo and redo too), the part chosen, the source time under the
playhead or whether the clip can be edited is no longer what it was, however that came about: the session looks after
every undo step and choice of a clip, and while a puppet is chosen at its ``follow`` timer, because the timeline does
not tell when the playhead moves. Whoever learns of a new choice by another way may call ``refresh``. A preview does
not emit it.

Nothing of ``twobyteasr.puppet`` is imported before a clip with a puppet is chosen.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal

from ..i18n import tr
from ..playback.puppet_layer import KEY, has_puppet
from ..timeline.clip_time_mapper import project_to_source
from ..timeline.studio_clip_edit import video_track_locked
from ..timeline.studio_media_pool import primary_video_track_id

REFUSALS = {        # what rig.RigError's codes mean to a person
    'outside': '那里没有画面，点在看得见的地方',
    'too_close': '离别的图钉太近了，换个远一点的地方',
    'too_short': '这一笔太短了，再画长一点',
    'too_many': '骨骼太多了，先删掉几根',
    'cycle': '不能跟着它，它自己正跟着这个部位走',
    'unfollowable': '只能跟着弯曲钉，或者不在摆动链上的位置钉；固定钉不跟着谁走',
    'baked': '这条摆动链已经变成关键帧了，先恢复成摆动才能拖',
    'missing': '这个部位已经不在了',
    'scattered': '这张图太零碎，放不了图钉'}
LOCKED = '轨道已锁定，请先解锁'
ON_MAIN = '主画面轨道上的木偶不会动，先把它移到上层轨道'
LOST = '这个木偶的文件找不到了，或者坏了，所以改不了。工程旁边的「{folder}」文件夹有备份的话，换回来就好。'
UNSAVED = '木偶没能存到硬盘上：{why}'
DOCUMENTS = 8       # kept by sha, the last ones read: undo and redo go back and forth between a few


def of(page) -> PuppetSession:
    """The page's session, made when it is first asked for."""
    found = getattr(page, '_puppet_session', None)
    if found is None:
        found = page._puppet_session = PuppetSession(page)
    return found


class PuppetSession(QObject):
    changed = Signal()
    picked = Signal()       # a part was chosen; the one that was chosen already, too

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.selected = None                # a part's id; ``select`` sets it
        self.layer = None                   # the id of the chosen layer; ``select_layer`` sets it
        self.acting = None                  # the id of the chosen act; ``select_act`` sets it
        self.place = None                   # the kind of the chosen place on her; ``select_place`` sets it
        self.auto_key = True
        self.hidden_bones = set()           # whose marks are left out on the picture; not the project's business
        self._documents = {}
        self._record = self._parts = None   # (what it was made from, the result)
        self._preview = None                # (clip id, record) shown and not written
        self._state = None
        self.follow = QTimer(self, interval=90)
        self.follow.timeout.connect(self.refresh)
        # The signal panels follow: after the project's lists are in place, on undo and redo too.
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(lambda *_: self.refresh())
        page.timeline.video_clip_selected.connect(lambda *_: self.refresh())
        self.refresh()

    # ---------------------------------------------------------------- what there is
    def _place(self):
        """(track, clip) of the chosen clip when it has a puppet, else (None, None)."""
        track, clip = self.page._selected_video_clip()
        if clip is not None and has_puppet(clip.effects):
            from ..puppet.clip_binding import binding
            if self._record is None or self._record[0] is not clip.effects[KEY]:
                self._record = clip.effects[KEY], binding(clip.effects)
            if self._record[1] is not None:
                return track, clip
        return None, None

    def clip(self):
        """The chosen clip when it has a puppet, else None."""
        return self._place()[1]

    def editable(self) -> bool:
        """Whether ``edit`` may write: there is a puppet, and its track is not locked."""
        track, clip = self._place()
        return clip is not None and not video_track_locked(self.page.project, track)

    def record(self) -> dict | None:
        """The clip's puppet record as it is stored; the same object until it is another. Never change it."""
        return self._record[1] if self.clip() is not None else None

    def document(self) -> dict | None:
        """The puppet's document, not to be changed; None without a puppet, or when its file cannot be read."""
        record = self.record()
        if record is None:
            return None
        from ..puppet import store
        sha = record['doc']
        if sha not in self._documents:
            try:
                self._documents[sha] = store.get_document(sha)
            except (store.PuppetStoreError, ValueError, OSError):
                return None
            while len(self._documents) > DOCUMENTS:
                del self._documents[next(iter(self._documents))]
        return self._documents[sha]

    def parts(self) -> list:
        """``rig.parts`` of the stored puppet, of every kind; empty without one."""
        record, document = self.record(), self.document()
        if document is None:
            return []
        if self._parts is None or self._parts[0] is not document or self._parts[1] is not record:
            from ..puppet import rig
            self._parts = document, record, rig.parts(document, record, rig.GROUPS)
        return list(self._parts[2])

    def layers(self) -> list:
        """The document's own parts, the one in front first."""
        document = self.document()
        return [] if document is None else sorted(document['parts'], key=lambda part: part['order'])[::-1]

    def layer_part(self) -> dict | None:
        """The chosen layer; the only one there is needs no choice."""
        layers = self.layers()
        return layers[0] if len(layers) == 1 else next((part for part in layers if part['id'] == self.layer), None)

    def select_layer(self, layer: str | None) -> None:
        self.layer = layer
        self.refresh()

    def hide_bone(self, bone: str) -> None:
        """Leave a bone's mark out on the picture, or show it again."""
        self.hidden_bones = self.hidden_bones ^ {bone}
        self.refresh()

    def source_ms(self) -> int:
        """The time in the clip's source that belongs to the puppet's frame on the picture (``rig.frame_time`` of the
        playhead), held inside the clip: where keys go and handles are looked at. 0 without a puppet."""
        clip = self.clip()
        if clip is None:
            return 0
        held = min(max(int(self.page.timeline.playhead_ms), int(clip.timeline_in_ms)), int(clip.timeline_out_ms) - 1)
        mapped, first = project_to_source(clip, held), int(clip.source_in_ms)
        from ..puppet import rig
        drawn = rig.frame_time(self.record(), first if mapped is None else mapped)
        return min(max(drawn, first), max(first, int(clip.source_out_ms) - 1))

    def select(self, part_id: str | None) -> None:
        """Choose a part; None, or one the puppet does not have: none."""
        self.refresh()                      # a clip chosen a moment ago takes the old one's choice away first
        self.selected = part_id
        self.acting = None if part_id is not None else self.acting
        self.refresh()
        if self.selected is not None:
            from .timeline_puppet_rows import of as rows_of
            rows_of(self.page.timeline)     # they know when something else is chosen, and so what Delete means
            self.picked.emit()

    def refresh(self) -> None:
        """Look at the page again, and tell when something is not as it was."""
        clip = self.clip()
        state = None if clip is None else (clip.id, self.record(), self.source_ms(), self.editable())
        before = self._state[0] if self._state is not None else None
        if self.selected is not None and (state is None or before is not None and before[0] != state[0]
                                          or all(part.id != self.selected for part in self.parts())):
            self.selected = None
        if before is not None and (state is None or before[0] != state[0]):
            self.hidden_bones = set()
        if self.layer is not None and (state is None or before is not None and before[0] != state[0]
                                       or all(part['id'] != self.layer for part in self.layers())):
            self.layer = None
        if self.acting is not None and (state is None or before is not None and before[0] != state[0]
                                        or all(act['id'] != self.acting for act in self.acts())):
            self.acting = None
        if state is None or before is not None and before[0] != state[0]:
            self.place = None
        if self._preview is not None and (state is None or before is None or before[:2] != state[:2]):
            self.drop_preview()             # another clip, or a step back in the middle of a drag
        if state is None:
            self.follow.stop()
        elif not self.follow.isActive():
            self.follow.start()
        seen = state, self.selected, self.layer, self.hidden_bones, self.acting, self.place, self.auto_key
        if self._state != seen:
            self._state = seen
            self.changed.emit()

    # ---------------------------------------------------------------- what she acts out
    def acts(self) -> list:
        """``acts.listed`` of the stored record."""
        record = self.record()
        if record is None or not record.get('acts'):
            return []
        from ..puppet import acts
        return acts.listed(record)

    def act(self) -> dict | None:
        """The act under the playhead."""
        ms = self.source_ms()
        return next((act for act in self.acts() if act['start_ms'] <= ms < act['end_ms']), None)

    def select_act(self, act_id: str | None) -> None:
        """Choose an act: it is what Delete means then, and no part is chosen."""
        self.refresh()
        self.acting, self.selected = act_id, None if act_id is not None else self.selected
        self.refresh()
        if self.acting is not None:
            from .timeline_puppet_rows import of as rows_of
            rows_of(self.page.timeline)
            self.picked.emit()

    def select_place(self, kind: str | None) -> None:
        self.refresh()
        self.place = kind
        self.refresh()

    def until(self) -> int:
        """The last source ms of the clip: no act goes on after it."""
        clip = self.clip()
        return 0 if clip is None else int(clip.source_out_ms)

    def set_auto_key(self, on):
        self.auto_key = bool(on)
        self.refresh()

    def keyed_expression(self):
        """Only highlight a preset when the playhead carries all its values."""
        act = self.act()
        if act is not None:
            return act.get('expression')
        if not self.auto_key:
            return None
        from ..puppet import parameters
        ms, record = self.source_ms(), self.record()
        if not record:
            return None
        expressions = (self.document() or {}).get('expressions') or ()
        names = {name for item in expressions for name in (item.get('params') or {})}
        keys = parameters.channels(record)
        found = {}
        from bisect import bisect_left
        for name in names:
            points = keys.get('param:' + name)
            if points:
                try:
                    index = bisect_left(points, ms, key=lambda row: row[0])
                    if index < len(points) and points[index][0] == ms:
                        found[name] = points[index][1]
                except (KeyError, IndexError, TypeError):
                    continue
        for expression in expressions:
            values = expression.get('params') or {}
            if values and all(found.get(key) == value for key, value in values.items()):
                return expression['id']
        return None

    def toggle_keys(self, channels, label, *, remove_only=False):
        from ..puppet import parameters
        from .puppet_rig_card import without_key
        ms, record = self.source_ms(), self.record()
        keys = parameters.channels(record)
        here = [key for key in channels if any(row[0] == ms for row in parameters.rows(keys.get(key)))]
        if here or remove_only:
            def change(document, record):
                for key in here:
                    record = without_key(record, key, ms)
                return document, record
            return self.edit(label, change)
        values = {channel: self.own_value(channel) for channel in channels}
        return self.edit(label, lambda doc, rec: (doc, parameters.channels_keyed(rec, ms, values)))

    def face(self, expression: str | None) -> bool:
        """A face was clicked, ``expression`` one of the document's or None for the plain one: an act from the playhead
        on, or another face for the act that is there."""
        from ..puppet import acts
        document, ms, until, made = self.document(), self.source_ms(), self.until(), []
        if document is None:
            return False

        def change(document, record):
            record, act_id = acts.faced(document, record, ms, until, expression)
            made.append(act_id)
            return document, record
        name = tr('平常') if expression is None else acts.title(document, {'expression': expression, 'values': {}})
        if self.auto_key:
            values = acts.values_of(document, {'expression': expression, 'values': {}})
            if expression is None:
                # Neutral resets facial controls, never unrelated keys from a user-defined preset.
                controls = {'eye_open', 'eye_x', 'eye_y', 'brow_y', 'mouth_form', 'mouth_open'}
                values = {f'param:{p["id"]}': acts.rest_of(document, f'param:{p["id"]}')
                          for p in document.get('parameters') or () if p['id'] in controls}
            return bool(values) and self.pose(values, tr('表情「{name}」', name=name))
        done = self.edit(tr('表情「{name}」', name=name), change)
        if done:
            self.select_act(made[0])
        return done

    def own_value(self, channel: str) -> float:
        """``acts.own_value`` at the playhead, of what is shown."""
        from ..puppet import acts
        return acts.own_value(self.document(), self.shown(), channel, self.source_ms())

    def show_pose(self, values: dict, record=None) -> None:
        """Show her with these channels so at the playhead (a handle is being dragged). ``record``: what it was when the
        drag began; the stored one otherwise."""
        from ..puppet import acts
        record = self.record() if record is None else record
        if record is not None and self.document() is not None:
            if self.auto_key:
                from ..puppet import parameters
                self.preview(parameters.channels_keyed(record, self.source_ms(), values))
                return
            self.preview(acts.posed(self.document(), record, self.source_ms(), self.until(), values)[0])

    def pose(self, values: dict, label: str) -> bool:
        """Key these channels, or edit an act when auto key is disabled. One undo step named ``label``."""
        from ..puppet import acts
        ms, until, made = self.source_ms(), self.until(), []
        if self.auto_key:
            from ..puppet import parameters
            if not values:
                return False
            return self.edit(label, lambda doc, rec: (doc, parameters.channels_keyed(rec, ms, values)))

        def change(document, record):
            record, act_id = acts.posed(document, record, ms, until, values)
            made.append(act_id)
            return document, record
        done = self.edit(label, change)
        if done:
            self.select_act(made[0])
        return done

    def remove_act(self, act_id: str) -> bool:
        from ..puppet import acts
        document, act = self.document(), next((act for act in self.acts() if act['id'] == act_id), None)
        if act is None or document is None:
            return False
        return self.edit(tr('删掉「{name}」', name=acts.title(document, act) or tr('姿势')),
                         lambda document, record: (document, acts.removed(record, act_id)))

    # ---------------------------------------------------------------- writing
    def edit(self, label: str, change) -> bool:
        """``change(document, record) -> (document, record)``, both new, become the clip's: one undo step named
        ``label`` (as shown: translated). False, and nothing is written, when nothing changed or it cannot be done;
        why not is said to the user. ``change`` refuses by raising ``rig.RigError``."""
        from ..puppet import rig, store
        from . import puppet_commands
        self.refresh()                      # a clip chosen a moment ago: what is shown on the old one goes
        track, clip = self._place()
        if clip is None:
            return False
        project = self.page.project
        if not self.editable():
            return self._refused(LOCKED)
        if track.id == primary_video_track_id(project) and 'nestedEditor' not in (project.studio_state or {}):
            return self._refused(ON_MAIN)       # as ``set_puppet_command``
        document, record = self.document(), self.record()
        if document is None:
            return self._refused(LOST, folder=store.PROJECT_FOLDER)
        try:
            made, written = change(document, record)
        except rig.RigError as error:
            return self._refused(REFUSALS[error.code])
        if made is not document and made != document:
            try:
                written = dict(written, doc=store.put_document(made))
            except OSError as error:
                return self._refused(UNSAVED, why=error.strerror or error)
        if written == record:
            self.drop_preview()
            return False
        self._preview = None
        self.page._video_effects_preview_overrides.pop(clip.id, None)
        self.page.undo_stack.push(puppet_commands.set_puppet_command(project, track.id, clip.id, written, label))
        self._draw()
        self.refresh()
        return True

    def remove(self, part_id: str | None) -> bool:
        """What Delete does to a part: it goes; a parameter, which is the character's own, only loses its keys."""
        from ..puppet import rig
        from .puppet_canvas_tools import tool_name
        part = next((part for part in self.parts() if part.id == part_id), None)
        if part is None:
            return False
        name, (kind, _colon, own) = part.name or str(tool_name(part.kind)), part.id.partition(':')
        if kind == 'param':
            from ..puppet import parameters
            return self.edit(tr('「{name}」回到原样', name=name),
                             lambda document, record: (document, parameters.param_cleared(record, own)))
        return self.edit(tr('删掉「{name}」', name=name), lambda document, record: rig.remove(document, record, part_id))

    def _refused(self, message, **values) -> bool:
        self.drop_preview()
        self.say(message, **values)
        return False

    def _draw(self):
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    def preview(self, record) -> None:
        """Show the clip with this record without writing it, until ``drop_preview`` or ``edit``."""
        self.refresh()
        clip = self.clip()
        if clip is None or not self.editable():
            return
        self._preview = clip.id, record
        self.page._video_effects_preview_overrides[clip.id] = {KEY: record}
        self._draw()

    def drop_preview(self) -> None:
        """Show what is stored again."""
        if self._preview is not None:
            (clip_id, _record), self._preview = self._preview, None
            self.page._video_effects_preview_overrides.pop(clip_id, None)
            if self.page.project is not None:
                self._draw()

    def shown(self) -> dict | None:
        """The record on the picture: the preview's while there is one, else the stored one."""
        clip = self.clip()
        if clip is not None and self._preview is not None and self._preview[0] == clip.id:
            return self._preview[1]
        return self.record()

    def say(self, message: str, **values) -> None:
        """A short hint on the page: ``message`` (Chinese, translated here) with ``values`` put in."""
        show = getattr(self.page, '_show_studio_hint', None)
        words = tr(message)
        if show is not None:
            show(words.format(**values) if values else words)
