"""Private process handoff for immutable caption roots. Only data enters the packet.

The base consists of sealed bytes prepared at open. Each later cut records
its exact boundary objects/IDs. Reconstructing interval nodes, word receipts
and translation migrations happens in the recipient, away from Qt's GIL.
"""
import marshal
from types import MappingProxyType,SimpleNamespace
from .caption_interval_tree import EditCost
from .caption_revision import CaptionRevision
from ..projects.studio_project import StudioCue
from ..projects.studio_revisions import RenderCueDTO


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
    return restore,(node.wire_cues,node.base_state,node.base_metadata,tuple(node.evidence.data.items()),edits)


def restore(cues,state,metadata,evidence,edits):
    base=CaptionRevision.capture(SimpleNamespace(
        cues=[StudioCue(**row) for row in marshal.loads(cues)],render_settings={'_cue_domain':'timeline'},
        studio_state=marshal.loads(state),generation_metadata=marshal.loads(metadata),
        asr_evidence={k:marshal.loads(v) for k,v in evidence}))
    if base is None:raise ValueError('invalid caption checkpoint')
    roots=[base]
    for a,b,locked,dirty,keys,geometry,boundaries,statuses,split,ancestry,stamp,small in edits:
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
    return roots[-1]
