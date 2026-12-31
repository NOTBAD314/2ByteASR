"""Publish an XML binding and its project-time reference atomically."""
from copy import copy,deepcopy
from types import SimpleNamespace
from PySide6.QtGui import QUndoCommand

from ..media.danmaku_binding import STATE_KEY, apply_discovery, bind_manual, unbind
from ..projects.document_read import read_fields
from ..projects.studio_runtime_state import DirtyDomain as D
from ..timeline.studio_edit_sequence import runtime_of

KEYS = (STATE_KEY,'media_xml_candidates','media_xml_match')


class BindDanmaku(QUndoCommand):
    def __init__(self, project, discovery):
        super().__init__('解除弹幕绑定' if discovery is None else '绑定弹幕')
        self.project=project
        fields=read_fields(project,'studio_state')
        self.before={k:deepcopy(fields[k]) for k in KEYS if k in fields}
        state=deepcopy(self.before)
        if 'highlight_source_path' in fields:
            state['highlight_source_path']=fields['highlight_source_path']
        runtime=copy(runtime_of(project))
        runtime.sequence=copy(runtime.sequence)
        old=runtime.sequence.danmaku_path
        draft=SimpleNamespace(studio_state=state,media=project.media,media_pool=project.media_pool,
                              video_tracks=project.video_tracks,audio_tracks=project.audio_tracks,
                              _edit_sequence_runtime=runtime)
        if discovery is None:
            unbind(draft)
        elif discovery.status in ('manual','legacy_manual'):
            bind_manual(draft,discovery.path,discovery.count,discovery.duration_ms,discovery.error)
        else:
            apply_discovery(draft,discovery)
        self.records=[]
        for k in KEYS:
            before=[self.before[k]] if k in self.before else []
            after=[state[k]] if k in state else []
            if before!=after:
                self.records.append([['studio_state',k],before,after])
        if old!=runtime.sequence.danmaku_path:
            self.records.append([['edit_sequence','danmaku_path'],[old],[runtime.sequence.danmaku_path]])

    def studio_proposal(self,project):
        if project is not self.project:
            raise ValueError('工程已切换')
        return self.records,D.CLIP_STATUS|D.AUTOSAVE|D.PROJECT_METADATA


def submit(page,discovery):
    from ..projects.unified_document import attached
    from ..projects.save_ownership import access
    project=page.project
    if attached(project) is None:
        return False
    # A negative observation is not a project edit. Only cache it while
    # there is no persisted decision or legacy file that must be reconciled.
    with access(project):
        if (discovery is not None and discovery.status in ('none','no_media','invalid','ambiguous')
                and not read_fields(project,'studio_state').get(STATE_KEY)
                and not runtime_of(project).sequence.danmaku_path):
            project._xml_observation=discovery
            return True
        command=BindDanmaku(project,discovery)
    if command.records:
        page.undo_stack.push(command)
    return True
