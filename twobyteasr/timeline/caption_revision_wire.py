"""Private process handoff for immutable caption roots. Only data enters the packet.

The base consists of sealed bytes prepared at open. Each later cut records
its exact boundary objects/IDs. Reconstructing interval nodes, word receipts
and translation migrations happens in the recipient, away from Qt's GIL.
"""
import marshal
import os
from collections import deque
from itertools import count
from types import MappingProxyType,SimpleNamespace
from weakref import WeakValueDictionary,ref
from .caption_interval_tree import EditCost
from .caption_revision import CaptionRevision
from ..projects.studio_project import StudioCue
from ..projects.studio_revisions import RenderCueDTO


_numbers=count()

# ---- The worker process is asked about one document again and again, each time a few edits
# further. It keeps the last revisions it put together, and the caption state it worked out for
# them: otherwise every request goes through all cuts since the document was opened.
KEPT=2
_kept=None                          # None: this process puts every revision together anew
_known=WeakValueDictionary()        # name -> revision; the kept ones hold all they were made from
_stated=deque()                     # the revisions with a caption state, the last used one last


def keep_restored():
    """For a process that only answers requests."""
    global _kept
    _kept=deque(maxlen=KEPT)


def forget_restored():
    if _kept is not None:_kept.clear()


if os.environ.get('TWOBYTEASR_PROCESS_ROLE')=='resident-worker':
    keep_restored()


def _name(node):
    """A name for this very revision. A process never gives it twice."""
    own=vars(node)
    return own.get('_wire_name') or own.setdefault('_wire_name',f'{os.getpid()}-{next(_numbers)}')


def _nearest(names):
    """The longest known part of a chain of edits, the opened document first."""
    for name in reversed(names if _kept is not None else ()):
        node=_known.get(name)
        if node is not None:
            chain=[]
            while node is not None:
                chain.append(node)
                node=node.parent
            return chain[::-1]
    return []


def _keep(names,roots):
    if _kept is None or not names:return
    if _kept and (getattr(_kept[-1],'base',None) or _kept[-1]) is not roots[0]:
        _kept.clear()               # another document: nobody asks about the last one any more
    if roots[-1] in _kept:_kept.remove(roots[-1])
    _kept.append(roots[-1])
    _known.update(zip(names,roots))


def kept_state(root):
    """The packed caption state worked out for ``root`` before, or None."""
    packed=vars(root).get('_state_kept')
    if packed is not None:
        _stated.append(ref(root))
    return packed


def keep_state(root,state):
    if _kept is None:return
    vars(root)['_state_kept']=marshal.dumps(state,4)
    _stated.append(ref(root))
    recent=[]
    for held in reversed(_stated):
        node=held()
        if node is None or any(node is other for other in recent):continue
        if len(recent)<KEPT:recent.append(node)
        else:vars(node).pop('_state_kept',None)
    _stated.clear()
    _stated.extend(ref(node) for node in reversed(recent))


def tree_of(root):
    return root.tree


def reduce_revision(root):
    chain=[]
    node=root
    while node.parent is not None:
        chain.append(node)
        node=node.parent
    indexes={id(node):0}
    edits=[]
    for index,step in enumerate(reversed(chain),1):
        patch=step.metadata_patch
        ancestry=indexes[id(patch.before)] if patch is not None else None
        split=getattr(step,'split_ids',())
        if hasattr(step, 'splice_operations'):
            split = {'operations':step.splice_operations, 'ids':step.splice_ids}
            if patch is not None:
                split['translations'] = patch.small
        edits.append((step.start,step.end,step.locked,step.dirty_ranges,step.state_keys,
                      dict(step.wire_geometry),dict(step.boundaries),dict(step.statuses),split,
                      ancestry,patch.stamp if patch is not None else None,
                      patch.small if patch is not None and split else None))
        indexes[id(step)]=index
    return restore,(node.wire_cues,node.base_state,node.base_metadata,tuple(node.evidence.data.items()),edits,
                    tuple(map(_name,(node,*reversed(chain)))),node.history is not None)


class HistoryElsewhere:
    """In place of an edit history that was not sent along: no reader takes it for a document without one."""
    def __repr__(self):return '<the edit history stays in the sending process>'


def restore(cues,state,metadata,evidence,edits,names=(),history=False):
    roots=_nearest(names)
    if not roots:
        base=CaptionRevision.capture(SimpleNamespace(
            cues=[StudioCue(**row) for row in marshal.loads(cues)],render_settings={'_cue_domain':'timeline'},
            studio_state=marshal.loads(state),generation_metadata=marshal.loads(metadata),
            asr_evidence={k:marshal.loads(v) for k,v in evidence}))
        if base is None:raise ValueError('invalid caption checkpoint')
        if history:object.__setattr__(base,'history',HistoryElsewhere())
        roots=[base]
    base=roots[0]
    for a,b,locked,dirty,keys,geometry,boundaries,statuses,split,ancestry,stamp,small in edits[len(roots)-1:]:
        parent=roots[-1]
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
            if ancestry is not None:result.bind_translations(roots[ancestry],stamp=stamp)
        roots.append(result.seal())
    _keep(names,roots)
    return roots[-1]
