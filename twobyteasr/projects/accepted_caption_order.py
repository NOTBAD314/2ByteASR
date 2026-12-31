"""A one-edge loan of an immutable document order, never a document snapshot.

The worker may omit the *file-order* array on a direct reverse ripple when
the caller has the accepted parent. This does not change time order, row
payloads, journal records, the worker's decision, or an unhinted response.
"""
from __future__ import annotations

import os
import weakref
from dataclasses import dataclass
from types import MappingProxyType

from .document_read import published_root


@dataclass(frozen=True, eq=False)
class AcceptedOrder:
    project: weakref.ReferenceType
    parent: str
    child: str
    epoch: int
    child_revision: int
    ids: tuple
    ranks: MappingProxyType
    identities: tuple | None
    finish_preset: str | None = None

    def matches(self, project, client, parent, child, child_revision):
        return (self.project() is project and self.epoch == client.query_epoch
                and self.parent == parent and self.child == child
                and self.child_revision == child_revision)

    def restore(self, tree, touched):
        if len(self.ids) != len(tree) or any(
            (key in self.ranks) != (tree.get_by_id(key) is not None) for key in touched
        ):
            raise ValueError('Caption order no longer matches this edit')
        from dataclasses import replace
        return replace(tree, original_order=self.ids, original_ranks=self.ranks)


def _same_original_preset(a, b):
    # A manual word can change marks or per-language formatting. Compare
    # only the original preset reference used by the cached aggregate, but
    # require both fallback fields to match too. Unknown shapes are cold.
    from .studio_revisions import FrozenMap

    if a is None or b is None or a.style_id != b.style_id or a.base_preset_id != b.base_preset_id:
        return False
    if a.appearance_override is b.appearance_override:
        return True

    def reference(override):
        if isinstance(override, FrozenMap):
            layer = dict(override.items).get('original')
            if layer is None:
                return None
            if isinstance(layer, FrozenMap):
                preset = dict(layer.items).get('preset_id')
                if preset is None or type(preset) is str:
                    return preset
        # Different sentinels ensure unrecognised values never match.
        return object()

    return reference(a.appearance_override) == reference(b.appearance_override)


def _known_preset(root):
    """A previously read scalar, only if all the preset inputs still agree.

    CaptionRevision.known alone would be unsafe: an appearance edit can
    preserve IDs, speakers and file order but change the winning preset.
    Never materialize all rows or retain a past tree to answer this question.
    """
    remaining = 64
    while "_finish_preset" not in vars(root):
        keys = getattr(root, "splice_ids", None)
        if not root.same_captions or not keys or len(keys) > remaining:
            return None
        previous = root.parent
        for key in keys:
            a, b = previous.tree.get_by_id(key), root.tree.get_by_id(key)
            if not _same_original_preset(a, b):
                return None
        remaining -= len(keys)
        root = previous
    value = vars(root)["_finish_preset"]
    return value if type(value) is str else None


def prepare(session, op, data):
    """Candidate for forward ripple or redo, and hint for one matching undo."""
    if os.environ.get('TWOBYTE_QUERY_PIN') == '0':
        return None, None
    if op == 'studio_native':
        if data['command'].get('op') != 'ripple':
            return None, None
    elif op != 'studio_checkout' or 'route' in data or 'discard_unpublished' in data:
        return None, None
    client = session.client
    project = session._project_ref()
    if (project is None or session.head != data.get('parent') or session._suspect
            or not hasattr(client, 'query_epoch')):
        return None, None
    root = published_root(project)
    if root is None:
        return None, None
    target = data['target']
    known = getattr(client, '_accepted_order', None)
    if op == 'studio_checkout' and known is not None and known.matches(
            project, client, target, session.head, client.revision):
        return None, target
    # ReplacementOrder may point back to old trees. Never pin those chains.
    tree = root.tree
    if (type(tree.original_order) is not tuple or type(tree.original_ranks) is not MappingProxyType
            or len(tree.original_order) != len(tree) or len(tree.original_ranks) != len(tree)):
        return None, None
    names = root.known('_identities')
    return AcceptedOrder(
        weakref.ref(project), session.head, target, client.query_epoch, client.revision + 1,
        tree.original_order, tree.original_ranks, names if type(names) is tuple else None,
        _known_preset(root),
    ), None


def received(session, project, result, patch):
    """Resolve at publication. An invalid echo follows the normal rollback path."""
    client = session.client
    held = getattr(client, '_accepted_order', None)
    if (held is None or held.project() is not project or session._project_ref() is not project
            or held.epoch != client.query_epoch or not patch.get('reverse')
            or result.get('head') != session.head or patch['order_from'] != session.head
            or held.parent != session.head or result.get('revision') != client.revision
            or client.revision != held.child_revision + 1 or 'order' in patch):
        raise ValueError('Stale caption order acknowledgement')
    return held
