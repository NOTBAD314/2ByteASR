"""Text a person typed stays theirs when its caption is divided, joined, copied or cut.

``studio_state['manual_caption_text']`` maps a caption's ID to the text typed into it. Recognizing
again leaves those captions alone. An edit that gives the words to captions with other IDs hands
the entry on: every caption that holds words of a typed one counts as typed, with its own text.
"""
from __future__ import annotations

from .studio_edit_sequence import source_cue_id_of

KEY = 'manual_caption_text'


def typed_texts(project):
    """The map as it is now, or None. Asking does not lend out the fields of a long project: once lent,
    the next one to go through them all takes its captions off the quick path."""
    import marshal
    attrs = vars(project)
    owner, root = attrs.get('_formal_owner'), attrs.get('_caption_revision')
    if (owner is not None and root is not None and not owner.legacy and 'studio_state' not in owner.banks
            and 'studio_state' not in attrs and not attrs.get('_caption_view_state')):
        blob = (getattr(root, 'base', None) or root).state_blobs.get(KEY)
        return marshal.loads(blob) if blob is not None else None
    from ..projects.document_read import read_value
    return read_value(project, 'studio_state', KEY)


def is_typed(manual, cue_id) -> bool:
    return bool(manual) and (cue_id in manual or source_cue_id_of(cue_id) in manual)


def hand_on(state, parent, cue) -> None:
    """``cue`` was made out of ``parent`` in a working copy whose ``studio_state`` is ``state``."""
    manual = state.get(KEY)
    if (cue.id != parent.id or cue.text != parent.text) and is_typed(manual, parent.id):
        state[KEY] = dict(manual, **{cue.id: str(cue.text)})


def mark(state, cue, typed) -> None:
    """``cue`` counts as typed, with the text it has now, or does not. ``state`` is a working copy's."""
    manual = state.get(KEY) or {}
    if typed:
        state[KEY] = dict(manual, **{cue.id: str(cue.text)})
    else:
        forget(state, (cue.id,))


def forget(state, cue_ids) -> None:
    """These captions are gone, or their text is not a person's."""
    manual = state.get(KEY) or {}
    if not manual.keys().isdisjoint(cue_ids):
        state[KEY] = {key: text for key, text in manual.items() if key not in cue_ids}
        if not state[KEY]:
            del state[KEY]


def families(removed, inserted):
    """Which captions of a replaced stretch the new ones got their words from: (parents, children) pairs."""
    if len(removed) == len(inserted) == 1 and removed[0].id == inserted[0].id:
        return []                       # one caption with a new text of its own, not a new caption
    if len(removed) == 1 or len(inserted) == 1:
        return [(removed, inserted)]
    return [([old for old in removed if old.start_ms < cue.end_ms and cue.start_ms < old.end_ms], [cue])
            for cue in inserted]


class HandedOn:
    """The entries one undoable edit writes, and what stood there before."""

    def __init__(self, project, pairs, *, typed=False):
        manual = typed_texts(project) or {}
        self.present, self.before, self.after = bool(manual), {}, {}
        for parents, children in pairs:
            texts = {cue.id: cue.text for cue in parents}
            for cue in children:
                if texts.get(cue.id) == cue.text:
                    continue            # the same caption as before
                if typed or any(is_typed(manual, parent.id) for parent in parents):
                    self.after[cue.id] = str(cue.text)
                    self.before[cue.id] = manual.get(cue.id)

    def __bool__(self):
        return bool(self.after)

    @property
    def keys(self):
        """The studio_state entries the edit touches, for its transaction."""
        return (KEY,) if self.after else ()

    def values(self, manual, forward):
        """``manual`` (the whole map) after the edit, or after taking it back."""
        manual = dict(manual or {})
        for key, text in (self.after if forward else self.before).items():
            if text is None:
                manual.pop(key, None)
            else:
                manual[key] = text
        return manual

    def apply(self, project, forward):
        if not self.after:
            return
        manual = self.values(project.studio_state.get(KEY), forward)
        if manual or self.present:
            project.studio_state[KEY] = manual
        else:
            project.studio_state.pop(KEY, None)
