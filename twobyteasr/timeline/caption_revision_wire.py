"""Private process handoff for immutable caption roots. Only data enters the packet.

The base consists of sealed bytes prepared at open. Each later cut records
its exact boundary objects/IDs. Reconstructing interval nodes, word receipts
and translation migrations happens in the recipient, away from Qt's GIL.

2026-12-23: every save sent the whole opened document again for one changed
caption, and the recipient rebuilt it each time (0.2-0.4 s, twice per save). A
resident recipient keeps the roots it was sent, by name; the next packet holds
only the steps since the nearest one it has.
"""
import marshal
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType,SimpleNamespace
from uuid import uuid4
from .caption_interval_tree import EditCost
from .caption_revision import CaptionRevision
from ..projects.studio_project import StudioCue
from ..projects.studio_revisions import EDIT_JOURNAL_KEY, RenderCueDTO


_qc_only = ContextVar('qc_caption_packet', default=False)
_receiver = ContextVar('caption_packet_receiver', default=None)
# Opened documents a recipient keeps. Both ends count the same packets, so they agree on which.
DOCUMENTS = 2
_kept = OrderedDict()       # this process received: document name -> {root name: root}


class MissingRoot(LookupError):
    """The packet builds on a root this process does not have."""


@contextmanager
def keeping(names):
    """``names``: what the process that reads this packet has kept so far (updated by sending)."""
    token = _receiver.set(names)
    try:
        yield
    finally:
        _receiver.reset(token)


def _first(documents, name):
    """The kept roots of one document; the oldest document leaves when a new one comes."""
    if name not in documents:
        while len(documents) >= DOCUMENTS:
            documents.popitem(last=False)
        documents[name] = {}
    return documents[name]


def _name(root, create=True):
    held = vars(root)
    return held.setdefault('_wire_name', uuid4().hex) if create else held.get('_wire_name')


@contextmanager
def qc_transport():
    """Constrain only the QC IPC writer. Concurrent saves keep the full root."""
    token = _qc_only.set(True)
    try:
        yield
    finally:
        _qc_only.reset(token)


def tree_of(root):
    return root.tree


def reduce_revision(root):
    qc = _qc_only.get()
    names = _receiver.get()
    first = getattr(root, 'base', None) or root
    document = _name(first) + (':qc' if qc else '') if names is not None else None
    known = names.get(document, {}) if names is not None else {}
    chain=[]
    node=root
    while node.parent is not None and _name(node, False) not in known:
        chain.append(node)
        node=node.parent
    edits=[]
    for step in reversed(chain):
        patch=step.metadata_patch
        ancestry=None
        if patch is not None:
            ancestry, earlier = 0, step.parent
            while earlier is not patch.before:
                ancestry, earlier = ancestry+1, earlier.parent
        split=getattr(step,'split_ids',())
        if hasattr(step, 'splice_operations'):
            split = {'operations':step.splice_operations, 'ids':step.splice_ids}
            if patch is not None:
                split['translations'] = patch.small
        state_keys = step.state_keys - {EDIT_JOURNAL_KEY} if qc else step.state_keys
        edits.append((step.start,step.end,step.locked,step.dirty_ranges,state_keys,
                      dict(step.wire_geometry),dict(step.boundaries),dict(step.statuses),split,
                      ancestry,patch.stamp if patch is not None else None,
                      patch.small if patch is not None and split else None,
                      _name(step) if names is not None else None))
    if hasattr(node, 'bands'):
        # A view of the writer's document sends what differs from the opened one, whose own packet the
        # recipient may have kept. The next edit makes another view: nothing here is worth keeping.
        return restore, (node, [(*edit[:-1], None) for edit in edits])
    if names is not None:
        fresh = document not in names
        sent = _first(names, document)
        sent.update((_name(step), None) for step in chain)
        sent[_name(node)] = None
        if not fresh:
            return restore, (None, edits, document, _name(node))
    attachments = dict(node.attachments)
    if qc:
        attachments.pop('independent_asr_runs', None)
    return restore,((node.wire_cues,node.base_state,node.base_metadata,tuple(node.evidence.data.items()),
                     None if qc else node.state_blobs.get(EDIT_JOURNAL_KEY), attachments), edits, document,
                    _name(node) if names is not None else None)


def _opened(cues,state,metadata,evidence,journal_blob,attachments):
    from ..projects.recognition_evidence_store import with_attachments
    base=CaptionRevision.capture(SimpleNamespace(
        cues=[StudioCue(**row) for row in marshal.loads(cues)],render_settings={'_cue_domain':'timeline'},
        studio_state=marshal.loads(state),generation_metadata=with_attachments(marshal.loads(metadata), attachments),
        asr_evidence={k:marshal.loads(v) for k,v in evidence}), journal_blob=journal_blob)
    if base is None:raise ValueError('invalid caption checkpoint')
    return base


def restore(checkpoint,edits,document=None,start=None):
    """The sent root. ``checkpoint`` None: the steps follow a root this process kept."""
    if isinstance(checkpoint, CaptionRevision):
        parent=checkpoint
    elif checkpoint is not None:
        parent=_opened(*checkpoint)
        if document is not None:
            _kept.pop(document, None)
            _first(_kept, document)[start]=parent
    else:
        parent=_kept.get(document, {}).get(start)
        if parent is None:
            raise MissingRoot('the caption root of this packet is not here')
    base=getattr(parent,'base',None) or parent
    for a,b,locked,dirty,keys,geometry,boundaries,statuses,split,ancestry,stamp,small,name in edits:
        result=CaptionRevision()
        result.parent,result.base=parent,base
        result.light,result.evidence=parent.light,parent.evidence
        result.start,result.end,result.locked=a,b,locked
        result.dirty_ranges,result.state_keys=dirty,keys
        result.wire_geometry=MappingProxyType(geometry)
        result.boundaries=MappingProxyType(boundaries)
        result.statuses=MappingProxyType(statuses)
        result.cost=EditCost()
        def inserted(identity):
            return [RenderCueDTO.capture(StudioCue(**v)) for v in marshal.loads(geometry[identity])]
        if isinstance(split, dict):
            from .managed_caption_splice import replace_rows
            result.splice_ids = split['ids']
            result.splice_operations = split['operations']
            ops = [(key, tuple(RenderCueDTO.capture(StudioCue(**row)) for row in rows))
                   for key, rows in marshal.loads(result.splice_operations)]
            result.tree = replace_rows(parent.tree, ops, result.cost)
            if 'translations' in split:
                from .managed_caption_fields import RowTranslations
                result.metadata_patch = RowTranslations(parent, result.tree, split['translations'], stamp)
        elif split:
            from .managed_caption_split import SplitTranslations
            left,right=inserted(split[0])
            result.tree=parent.tree.replace_row(split[0],(left,right),result.cost)
            result.split_ids=split
            result.metadata_patch=SplitTranslations(parent,result.tree,parent.tree.get_by_id(split[0]),left,right,small,stamp)
        else:
            result.tree,_,_=parent.tree.apply(a,b,locked,lambda cue:inserted(cue.id),result.cost)
            if ancestry is not None:
                before=parent
                for _ in range(ancestry):before=before.parent
                result.bind_translations(before,stamp=stamp)
        parent=result.seal()
        if document is not None:
            vars(parent)['_kept']=True
            _kept[document][name]=parent
    return parent
