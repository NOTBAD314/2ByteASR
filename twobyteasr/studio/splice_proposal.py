"""Diff sealed caption revisions before exposing a structural edit in Qt."""
from types import SimpleNamespace

from ..projects.document_read import FieldDirectory,read_fields
from ..projects.edit_journal import changes
from ..projects.save_ownership import SaveOwner
from ..projects.studio_runtime_state import DirtyDomain as D
from ..timeline.caption_revision import current


def prepare(project,cmd):
    from .edit_journal_capture import capture,delta,scope
    from ..timeline.managed_caption_split import CaptionSplitCommand
    from ..timeline.managed_caption_splice import ManagedSplice
    if type(cmd) not in (ManagedSplice,CaptionSplitCommand):
        return None
    before,after=cmd.caption_roots
    if current(project) is not before:
        raise ValueError('字幕已改变，未覆盖最新版本')
    step=after              # captions beside the edit that give way to it are a second revision over the first
    while step is not before:
        step=step.parent
        if step is None:
            return None
    spec=scope(cmd)
    if not spec:
        return None
    # A directory bound to the proposed tree reads just its own receipts.
    # No writable project, history, media graph or speech archive is cloned.
    view=SimpleNamespace(_caption_revision=after)
    for name in ('studio_state','generation_metadata'):
        directory=FieldDirectory(after,name,SaveOwner())
        live=read_fields(project,name)
        for group,key,*_ in spec[1]:
            if group==name and key not in directory.structural:
                if key in live:
                    directory[key]=live[key]
                elif key in directory:
                    del directory[key]
        setattr(view,name,directory)
    if cmd.hand_typed:
        # The caption root describes the new rows, but the typed-text map
        # lives beside it. Apply the same copy-on-write projection as install()
        # on the isolated directory before handing the delta to the writer.
        cmd.hand_typed.apply(view, True)
    old=capture(project,spec)
    rows=delta(old,capture(view,spec,old),changes)
    cmd._prepared_caption_switch=True
    dirty=(D.CUE_MODEL|D.CUE_CONTENT|D.CUE_TIMING|D.TIMELINE_INDEX|D.TIMELINE_PIXELS|
           D.NATIVE_SUBTITLE|D.QC|D.AUTOSAVE)
    return rows,dirty


def install(command):
    # Only the admitted root reaches the runtime. FieldCursor publishes
    # external notifications later, after the history head is visible.
    callback,command.changed=command.changed,None
    try:
        command._apply(True)
    finally:
        command.changed=callback
