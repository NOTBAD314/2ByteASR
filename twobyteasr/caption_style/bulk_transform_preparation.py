"""Publish a large layer transform as one undo command, without a progress window.

A move or a scale of many captions is planned from remembered geometry
(``layer_geometry``) on the GUI thread: arithmetic. Only when a caption's
layout has not been measured yet is the plan prepared off the GUI thread
(``queue_command``); the editor stays usable and nothing is shown meanwhile.
"""
from contextlib import contextmanager
from dataclasses import replace
import threading
from time import perf_counter
import weakref

from PySide6.QtGui import QUndoCommand

from ..projects.studio_revisions import FrozenMap, freeze_json, thaw_json

BULK_THRESHOLD = 128


def _geometry_revision(revision):
    """Keep recognition blobs and word plans out of the IPC/geometry payload."""
    metadata = revision.generation_metadata
    if isinstance(metadata, FrozenMap):
        metadata = FrozenMap(tuple(item for item in metadata.items if item[0]=='translations'))
    state = revision.studio_state
    if isinstance(state, FrozenMap):
        state = FrozenMap(tuple(item for item in state.items
                         if item[0] in {'bilingual', 'bilingual_mode', 'caption_group_transform'}))
    return replace(revision, generation_metadata=metadata, studio_state=state, word_animations=None, word_sources=())


def _geometry_packet(revision):
    """Detach in the worker thread before IPC. A tree pickles its entire edit ancestry."""
    from ..projects.studio_revisions import CaptionField
    revision = _geometry_revision(revision)
    metadata = revision.generation_metadata
    if isinstance(metadata, CaptionField):
        metadata = freeze_json({"translations": thaw_json(metadata).get("translations", {})})
    elif isinstance(metadata, FrozenMap):
        metadata = FrozenMap(tuple((k, freeze_json(thaw_json(v)) if isinstance(v, CaptionField) else v)
                                   for k, v in metadata.items))
    return replace(revision, cues=tuple(revision.cues), timeline_cues=None, generation_metadata=metadata)


def _geometry_project(revision):
    from ..rendering.caption_playback_cache import _caption_source_project
    from ..projects.studio_project import StudioCue

    narrow = _geometry_revision(revision)
    project = _caption_source_project(narrow)
    project.cues = [StudioCue(**cue.to_dict()) for cue in revision.cues]
    return project


def prepare_plan(revision, cue_ids, language, changes, *, mode='absolute', reference_id=None, reset=False,
                 project=None, cache=None):
    """The synchronous planner on detached immutable presentation inputs."""
    from .scoped_transform import transform_plan

    project = project or _geometry_project(revision)
    return transform_plan(project, cue_ids, language, changes, mode=mode, reference_id=reference_id, reset=reset,
                          cache=cache)


def summarize_geometry(project, cues, language):
    from .caption_layer_transform import GEOMETRY, GeometryBatch

    batch = GeometryBatch(project)
    first = None
    mixed = set()
    for cue in cues:
        value = batch.values(cue, 'original' if language == 'linked' else language)
        if value is None:
            continue
        if first is None:
            first = value
            continue
        mixed.update(key for key in GEOMETRY - mixed if abs(value[key] - first[key]) > .001)
        if mixed == GEOMETRY:
            break
    return first, mixed


def prepare_summary_job(payload):
    revision, cue_ids, language = payload
    project = _geometry_project(revision)
    lookup = {cue.id: cue for cue in project.cues}
    return summarize_geometry(project, (lookup[key] for key in cue_ids if key in lookup), language)


def prepare_geometry_job(payload):
    """Both layers' measured geometry of the given captions (layer_geometry.measure)."""
    from .layer_geometry import measure

    revision, cue_ids = payload
    project = _geometry_project(revision)
    lookup = {cue.id: cue for cue in project.cues}
    return measure(project, [lookup[key] for key in cue_ids if key in lookup])


def _queue_measurement(panel, job, payload, completed, name):
    from PySide6.QtCore import QTimer
    from shiboken6 import isValid

    cancelled = threading.Event()
    finished = threading.Event()
    answer = None

    def is_cancelled():
        return cancelled.is_set() or not isValid(panel)

    def prepare():
        nonlocal answer
        try:
            from ..system.resident_worker import shared_worker

            if is_cancelled():
                return
            packet = (_geometry_packet(payload[0]), *payload[1:])
            worker = shared_worker()
            if worker is not None and not is_cancelled():
                answer = worker.call(
                    "twobyteasr.caption_style.bulk_transform_preparation:" + job.__name__,
                    packet, discard_if=is_cancelled,
                )
            if answer is None and not is_cancelled():
                answer = job(packet)
        except Exception:
            answer = None
        finally:
            finished.set()

    timer = QTimer(panel)
    timer.setInterval(16)

    def collect():
        if not finished.is_set() and not cancelled.is_set():
            return
        timer.stop()
        timer.deleteLater()
        if not cancelled.is_set() and isValid(panel):
            completed(answer)

    timer.timeout.connect(collect)
    timer.start()
    threading.Thread(target=prepare, name=name, daemon=True).start()
    return cancelled.set


def queue_geometry_summary(panel, revision, cue_ids, language, completed):
    """Measure a large inspector selection without owning the GUI thread."""
    return _queue_measurement(panel, prepare_summary_job, (_geometry_revision(revision), cue_ids, language),
                              completed, "caption-transform-summary")


def queue_geometry_measurement(panel, revision, cue_ids, completed):
    """Measure both layers of many captions off the GUI thread; ``completed(snapshot or None)``."""
    return _queue_measurement(panel, prepare_geometry_job, (_geometry_revision(revision), tuple(cue_ids)),
                              completed, "caption-transform-geometry")


def prepare_plan_job(payload):
    revision, ids, language, changes, options = payload
    options = dict(options)
    inspect_geometry = options.pop('inspect_geometry', False)
    remember = options.pop('remember', False)
    source = batch = None
    if remember:
        from .caption_layer_transform import GeometryBatch

        source = _geometry_project(revision)
        batch = GeometryBatch(source)
    transformed = prepare_plan(revision, ids, language, changes, project=source, cache=batch, **options) or {}
    result = {
        'entries': {cue.id: (cue.transform, after)
                    for cue in revision.cues if cue.id in transformed
                    if (after := freeze_json(transformed[cue.id])) != cue.transform}
    }
    if remember and result['entries']:
        # What was measured for the plan is the geometry before the edit:
        # the editor keeps it, so the next edit is arithmetic.
        from .layer_geometry import measure

        result['geometry'] = measure(source, [cue for cue in source.cues if cue.id in transformed], batch)
    if inspect_geometry and result['entries']:
        project = _geometry_project(revision)
        lookup = {cue.id: cue for cue in project.cues}
        for cue_id, value in transformed.items():
            lookup[cue_id].transform = value
        result['inspector'] = summarize_geometry(project, (lookup[key] for key in ids if key in lookup), language)
    return result


def _page_of(owner, project):
    """The window behind a weak reference while it still shows ``project``."""
    from shiboken6 import isValid
    page = owner() if owner is not None else None
    return page if page is not None and isValid(page) and page.project is project else None


class BulkTransformCommand(QUndoCommand):
    """Apply the detached geometry delta without rebuilding shared presets."""

    def __init__(self, project, entries, changed, *, page=None, known=None):
        super().__init__('调整字幕变换')
        self.project = project
        self.entries = entries
        self.changed = changed
        self._page = weakref.ref(page) if page is not None else None
        self._initial_publication = True
        # (before, after): what is known of each caption's layer geometry on
        # either side, so undo and redo keep the next edit arithmetic too.
        self.known = known
        self.inspector_summary = None
        self._state_added = {}       # studio_state keys the first publication added

    def _apply(self, side):
        from ..projects.studio_runtime_state import DirtyDomain
        from ..timeline.studio_commands import _commit_mutation

        geometry = {key: thaw_json(pair[side]) or {} for key, pair in self.entries.items()}

        page = _page_of(self._page, self.project)
        if page is not None:
            from .layer_geometry import geometry_of

            geometry_of(page).relink(self.project, geometry, self.known[side] if self.known else {})
        state_before = set(self.project.studio_state) if self._initial_publication else None
        with self.showing():
            _commit_mutation(self.project, action_id="bulk_caption_transform", cue_ids=self.entries,
                             dirty=(DirtyDomain.CUE_STYLE | DirtyDomain.TIMELINE_PIXELS |
                                    DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW |
                                    DirtyDomain.TRANSFORM | DirtyDomain.AUTOSAVE),
                             prepared_geometry=geometry, changed=self.changed, snapshot_cues=False, sync_caption_words=False)
        if state_before is not None:
            from copy import deepcopy

            self._state_added = {key: deepcopy(value) for key, value in self.project.studio_state.items()
                                 if key not in state_before}
        # The first publisher supplies its prepared summary. Later undo/redo
        # refresh the transform card for the current selection.
        if page is not None and not self._initial_publication:
            page.caption_transform_panel.refresh()
        self._initial_publication = False

    @contextmanager
    def showing(self):
        """The caller of the command refreshes the panels itself, from the summary it prepared."""
        page = _page_of(self._page, self.project)
        prior = getattr(page, '_style_publication_owned', False)
        if page is not None:
            page._style_publication_owned = True
        try:
            yield
        finally:
            if page is not None:
                page._style_publication_owned = prior

    def on_screen(self):
        owner, project, known = self._page, self.project, self.known
        rows = {key: tuple(thaw_json(side) or {} for side in pair) for key, pair in self.entries.items()}
        initial = [True]

        def show(undone):
            page = _page_of(owner, project)
            if page is None:
                return
            from .layer_geometry import geometry_of
            geometry_of(page).relink(project, {key: pair[not undone] for key, pair in rows.items()},
                                     known[not undone] if known else {})
            if not initial:
                page.caption_transform_panel.refresh()
            initial.clear()
        return show if owner is not None else None

    def redo(self):
        self._apply(1)

    def undo(self):
        self._apply(0)

    def journal_delta(self, project, changes):
        """What the first publication changed, as edit-journal records.

        The undo stack calls this right after pushing the command, instead of
        deep-copying the whole project before and after and comparing the two.
        The records must be exactly what that comparison gives
        (``tests/test_bulk_transform_journal.py`` holds the two together):
        each caption's ``appearance_generation`` step and the changed leaves of
        its ``transform``, in caption order, then any ``studio_state`` key the
        commit added. ``changes`` is the journal's own comparison function.
        """
        from ..projects.document_read import read_cues

        records = []
        for index, cue in enumerate(read_cues(project)):
            pair = self.entries.get(cue.id)
            if pair is None:
                continue
            generation = int(cue.appearance_generation)
            records.append([['cues', index, 'appearance_generation'], [generation - 1], [generation]])
            changes(thaw_json(pair[0]), thaw_json(pair[1]) or {}, ['cues', index, 'transform'], records)
        for key in sorted(self._state_added):
            records.append([['studio_state', key], [], [self._state_added[key]]])
        return records


def locked_entries(page, project, language, entries):
    """Whether a lock (track, caption or speaker) forbids publishing ``entries``."""
    locked = (page.timeline.locked_speakers or project.studio_state.get('locked_speakers')
              or project.studio_state.get('locked_cue_ids')
              or any(getattr(cue, 'locked', False) for cue in project.cues if cue.id in entries))
    if not (locked and entries):
        return False
    from ..studio.presentation_scope import capture_scope

    return bool(capture_scope(page, layer=language, ids=entries).locked_ids)


def command_from_plan(page, transforms):
    """One undo command for ``{cue id: transform}`` planned on the live project, or None."""
    from .layer_geometry import carried, geometry_of

    project = page.project
    cache = geometry_of(page)
    entries, before, after = {}, {}, {}
    for cue in project.cues:
        planned = transforms.get(cue.id)
        if planned is None or planned == cue.transform:
            continue
        entries[cue.id] = (freeze_json(cue.transform), freeze_json(planned))
        known = cache.known(cue)
        if known:
            before[cue.id] = known
            after[cue.id] = carried(known, cue.transform, planned)
    if not entries:
        return None
    return BulkTransformCommand(project, entries, page._changed, page=page, known=(before, after))


class Preparation:
    """A plan being prepared off the GUI thread; ``cancel`` retires it without publishing."""

    def __init__(self, cancel):
        self.cancel = cancel


def queue_command(page, cue_ids, language, changes, *, completed, discarded=None,
                  mode='absolute', reference_id=None, reset=False, inspect_geometry=False, remember=False):
    """Plan against an immutable revision off the GUI thread and publish through the event loop.

    Nothing is shown while it runs. ``completed(command or None)`` is called on
    the GUI thread, ``discarded()`` when the project changed meanwhile or the
    returned ``Preparation`` was cancelled. Returns False when another plan is
    still being prepared.
    """
    from PySide6.QtCore import QTimer
    from shiboken6 import isValid
    from ..i18n import tr

    if getattr(page, '_bulk_transform_busy', False):
        page._show_studio_hint(tr('正在准备上一项字幕变换'))
        return False
    if discarded is None:
        discarded = lambda: completed(None)
    project = page.project
    path = page.session.project_path
    submitted = perf_counter()
    revision = _geometry_revision(page._revision_store.authoring_render())
    ids = tuple(cue_ids)
    payload = (revision, ids, language, dict(changes),
               dict(mode=mode, reference_id=reference_id, reset=reset, inspect_geometry=inspect_geometry,
                    remember=remember))
    page._bulk_transform_busy = True
    finished = threading.Event()
    cancelled = threading.Event()
    result = {}
    from .layer_geometry import geometry_of

    serial = geometry_of(page).serial

    def prepare():
        try:
            from ..system.resident_worker import shared_worker
            resident = shared_worker() if len(ids) >= BULK_THRESHOLD else None
            if cancelled.is_set():
                return
            packet = (_geometry_packet(revision), *payload[1:])
            answer = resident.call('twobyteasr.caption_style.bulk_transform_preparation:prepare_plan_job',
                                   packet, cancel_check=cancelled.is_set) if resident else None
            if not cancelled.is_set():
                if not isinstance(answer, dict) or "entries" not in answer:
                    answer = prepare_plan_job(packet)
                result.update(answer)
        except Exception as error:
            result['error'] = error
        finally:
            finished.set()

    timer = QTimer(page)
    timer.setInterval(16)

    def collect():
        if not finished.is_set():
            return
        timer.stop()
        timer.deleteLater()
        if not isValid(page):
            return
        page._bulk_transform_busy = False
        current = page._revision_store.render if page._revision_store is not None else None
        if cancelled.is_set():
            discarded()
        elif (page.project is not project or page.session.project_path != path or current is None
              or current.visual_revision != revision.visual_revision
              or current.mapping_revision != revision.mapping_revision):
            page._show_studio_hint(tr('工程已变化，这次批量修改未提交，请重新操作'))
            discarded()
        elif result.get('error'):
            page._show_studio_hint(tr('批量更新字幕失败'))
            discarded()
        else:
            entries = result.get('entries') or {}
            if locked_entries(page, project, language, entries):
                page._show_studio_hint(tr('字幕已锁定，这次批量修改未提交'))
                discarded()
                return
            published = perf_counter()
            known = None
            cache = geometry_of(page)
            if result.get('geometry') and cache.serial == serial:
                from .layer_geometry import carried

                # The project is the revision that was measured: keep the
                # measurement, and what of it survives this edit.
                cache.store(project, result['geometry'])
                before = {cue.id: cache.known(cue) for cue in project.cues if cue.id in entries}
                known = (before, {key: carried(before[key], thaw_json(pair[0]), thaw_json(pair[1]))
                                  for key, pair in entries.items() if before.get(key)})
            command = BulkTransformCommand(project, entries, page._changed, page=page, known=known) if entries else None
            if command is not None:
                command.inspector_summary = result.get('inspector')
            completed(command)
            page._last_bulk_transform_metrics = dict(
                requested=len(ids), applied=len(entries),
                prepare_ms=(published - submitted) * 1000,
                publish_ms=(perf_counter() - published) * 1000)

    timer.timeout.connect(collect)
    timer.start()
    threading.Thread(target=prepare, name='caption-bulk-transform', daemon=True).start()
    return Preparation(cancelled.set)
