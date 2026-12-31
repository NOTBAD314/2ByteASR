"""Detach document fields without copying live controllers or worker caches."""
from copy import deepcopy
from dataclasses import fields
import marshal


def copy_json_value(value, *, field='value'):
    """Detach in-memory JSON-shaped metadata without per-leaf Python deepcopy.

    No bytes from files or IPC are decoded here. Built-in containers are
    copied by marshal in one C call: no ``__deepcopy__``/``__reduce_ex__``
    hooks run and the GIL is not handed to other threads halfway through
    (2026-11-19: export start spent >2 s in a per-node deepcopy of a large
    studio_state on the GUI thread, then died with an access violation inside
    deepcopy). Anything marshal refuses goes through ``_detach``: Qt value
    types become plain values, a live Qt object is refused with the field
    name, other legacy runtime values keep the existing deepcopy behavior.
    """
    from .edit_journal import KEY, set_aside
    value, history = set_aside(value)
    try:
        result = marshal.loads(marshal.dumps(value,4))
    except (TypeError,ValueError):
        result = _detach(value, field, {})
    if history is not None:
        result[KEY] = history
    return result


_ATOMIC = (str, int, float, bool, bytes, type(None))


def _detach(value, path, memo):
    if type(value) in _ATOMIC:
        return value
    key = id(value)
    if key in memo:
        return memo[key]
    kind = type(value)
    if kind is dict:
        result = memo[key] = {}
        for name, item in value.items():
            result[name] = _detach(item, f'{path}.{name}', memo)
        return result
    if kind is list:
        result = memo[key] = []
        result.extend(_detach(item, f'{path}[{index}]', memo) for index, item in enumerate(value))
        return result
    if kind is tuple:
        result = memo[key] = tuple(_detach(item, f'{path}[{index}]', memo) for index, item in enumerate(value))
        return result
    if _is_qt(kind):
        result = memo[key] = _qt_plain(value, path)
        return result
    return deepcopy(value, memo)


def _is_qt(kind):
    return any(str(getattr(base, '__module__', '')).startswith(('PySide6', 'shiboken6'))
               for base in kind.__mro__)


def _qt_plain(value, path):
    """Plain JSON form of a Qt value type; a live Qt object is refused.

    Copying a wrapper reaches into its C++ object (possibly deleted, or owned
    by a worker thread), so project data may only hold plain values.
    """
    import enum
    if isinstance(value, enum.Enum):
        raw = value.value
        return raw if type(raw) in _ATOMIC else int(raw)
    from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, QSizeF
    from PySide6.QtGui import QColor, QFont
    if isinstance(value, QColor):
        if not value.isValid():
            return ''
        fmt = QColor.NameFormat.HexArgb if value.alpha() < 255 else QColor.NameFormat.HexRgb
        return value.name(fmt)
    if isinstance(value, (QPoint, QPointF)):
        return [value.x(), value.y()]
    if isinstance(value, (QSize, QSizeF)):
        return [value.width(), value.height()]
    if isinstance(value, (QRect, QRectF)):
        return [value.x(), value.y(), value.width(), value.height()]
    if isinstance(value, QFont):
        return value.toString()
    from .studio_project import ProjectValidationError
    raise ProjectValidationError(
        f'{path} holds a live Qt object ({type(value).__name__}); '
        'project data must be plain JSON values')


def presentation_snapshot(project, *, cue_ids=None):
    """Detached render inputs, with evidence limited to the selected captions.

    Selection geometry consumes one caption. It must not clone recognition
    histories, source archives, runtime subscribers, or an entire document.
    """
    from .save_ownership import access
    from .studio_project import SubtitleProject
    from ..timeline.studio_caption_timeline import KEY
    from .document_read import EDIT_JOURNAL_KEY, read_fields, read_selected, read_cues
    cues = list(read_cues(project) if cue_ids is None else read_selected(project, cue_ids))
    ids={cue.id for cue in cues}
    refs={ref for cue in cues for ref in cue.evidence_refs}
    refs.update('cue-align:'+key for key in ids)
    fields = read_fields(project, 'studio_state')
    state={key:fields[key] for key in fields if key not in
           {KEY, EDIT_JOURNAL_KEY,'term_word_overrides','glossary_proofread_review','manual_caption_text'}}
    def subset(rows, keys):
        missing = object()
        return {key: value for key in keys if (value := rows.get(key, missing)) is not missing}
    timeline=fields.get(KEY)
    if isinstance(timeline,dict):
        state[KEY]={key:value for key,value in timeline.items() if key not in {'instances','source_archive'}}
        state[KEY]['instances']=subset(timeline.get('instances', {}), ids)
    state['term_word_overrides']=subset(fields.get('term_word_overrides', {}), ids)
    meta = read_fields(project, 'generation_metadata')
    metadata={key:meta[key] for key in
              ('language','source_language','speaker_names','glossary_binding','applied_glossaries','glossary_snapshot','terminology_snapshot')
              if key in meta}
    metadata['translations']=subset(meta.get('translations', {}), ids)
    with access(project):
        return SubtitleProject(media=deepcopy(project.media),cues=deepcopy(cues),speakers=deepcopy(project.speakers),
            styles=deepcopy(project.styles),effects=deepcopy(project.effects),style_recipes=deepcopy(project.style_recipes),
            render_settings=deepcopy(project.render_settings),studio_state=deepcopy(state),generation_metadata=deepcopy(metadata),
            asr_evidence=deepcopy(subset(project.asr_evidence, refs)),
            glossary_ids=list(project.glossary_ids),project_id=project.project_id)


def video_frame_snapshot(project):
    """Detach the film graph for a still whose captions are rendered separately."""
    return _snapshot(project, cues=[], video_only=True)


def document_snapshot(project, *, cues=None):
    return _snapshot(project, cues=cues, video_only=False)


def pin_edit(project):
    """Capture only document data. The worker unpacks the large fields once.

    Decoding history or recognition attachments here can stall the input
    thread. A published tree is immutable. Legacy mutable rows are packed
    while the GUI owns them and are never handed across by reference.
    """
    from .document_read import EDIT_JOURNAL_KEY, FieldDirectory, root_of
    from .save_ownership import access
    from .studio_revisions import thaw_json
    from .studio_project import StudioCue
    from ..timeline.caption_revision import editable

    with access(project):
        state = project.studio_state
        if isinstance(state, FieldDirectory):
            frozen_state = state.frozen_map(history=False)
            unpack_state = lambda: thaw_json(frozen_state)
        else:
            packed_state = marshal.dumps({k:state[k] for k in state if k != EDIT_JOURNAL_KEY}, 4)
            unpack_state = lambda: marshal.loads(packed_state)
        root = root_of(project)
        if root is not None:
            unpack_rows = lambda: [editable(c) for c in root.tree]
        else:
            packed_rows = marshal.dumps([vars(c) for c in project.cues], 4)
            def unpack_rows():
                rows = []
                for record in marshal.loads(packed_rows):
                    cue = object.__new__(StudioCue)
                    vars(cue).update(record)
                    rows.append(cue)
                return rows
        evidence = marshal.dumps(project.asr_evidence, 4)
        draft = _snapshot(project, cues=[], video_only=False, editing=True)

    def materialize():
        draft.studio_state = unpack_state()
        draft.cues = unpack_rows()
        draft.asr_evidence = marshal.loads(evidence)
        return draft
    return materialize


def _snapshot(project, *, cues, video_only, editing=False):
    """Called by the GUI at a committed boundary; workers own the result.

    Runtime subscribers may contain bound Qt slots, locks and native objects.
    They are not part of the saved document and must never enter deepcopy.
    """
    runtime = getattr(project, '_studio_state_runtime', None)
    if runtime is not None and runtime._active is not None:
        raise RuntimeError('不能在编辑事务提交前创建导出快照')
    from ..timeline.studio_edit_sequence import persist_sequence
    if not editing:
        persist_sequence(project)
    clone = object.__new__(type(project))
    for item in fields(project):
        if item.name == 'generation_metadata' and not video_only:
            from .document_read import FieldDirectory
            from .recognition_evidence_store import EvidenceDirectory
            source = project.generation_metadata
            if isinstance(source, EvidenceDirectory):
                clone.__dict__[item.name] = source.snapshot(copy_json_value)
                continue
            if isinstance(source, FieldDirectory) and (editing or source.base.attachments):
                clone.__dict__[item.name] = source.snapshot_metadata(copy_json_value if editing else deepcopy)
                continue
        # A film-only still never reads caption indices, transcripts or undo records.
        # Skip before lookup: indexed fields can otherwise thaw an entire manuscript.
        if editing and item.name in ('studio_state', 'edit_history', 'asr_evidence'):
            value = [] if item.name == 'edit_history' else {}
        elif editing and item.name == 'edit_sequence':
            from ..timeline.studio_edit_sequence import sequence_of
            value = sequence_of(project).to_dict()
        elif video_only and item.name in ('asr_evidence', 'edit_history'):
            value = [] if item.name == 'edit_history' else {}
        elif video_only and item.name in ('studio_state', 'generation_metadata'):
            from .document_read import EDIT_JOURNAL_KEY, read_fields
            source = read_fields(project, item.name)
            skip = (('caption_timeline', 'term_word_overrides', 'cue_statuses', EDIT_JOURNAL_KEY)
                    if item.name == 'studio_state' else ('translations', 'translation_records'))
            if item.name == 'generation_metadata':
                from .recognition_evidence_store import FIELDS
                skip = FIELDS.union(skip)
            value = {key: source[key] for key in source if key not in skip}
        else:
            value = cues if item.name == 'cues' and cues is not None else getattr(project, item.name)
        # Records (media, tracks, cues, styles) keep their own __deepcopy__;
        # JSON fields (studio_state, evidence, metadata) are copied in one C
        # call instead of millions of GIL-yielding Python steps.
        clone.__dict__[item.name] = (copy_json_value(value, field=item.name)
                                     if isinstance(value, dict) or item.name == 'edit_history'
                                     else deepcopy(value))
    return clone
