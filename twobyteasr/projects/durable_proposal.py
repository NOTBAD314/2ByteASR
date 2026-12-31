"""Commit externally reported results through Studio's revision and disk fences."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtGui import QUndoCommand
from .document_read import read_fields
from .edit_journal import changes
from .project_disk import writing
from .save_ownership import access
from .unified_document import attached,check_destination


class DurableProposal(QUndoCommand):
    def __init__(self,project,path,label,records,writes=None,*,staging=False):
        super().__init__(label)
        self.project,self.path,self.records,self.writes=project,Path(path),records,writes
        self.expected=attached(project).head
        self.staging=staging

    def caption_writes(self):
        from ..timeline.caption_locks import CaptionWrites
        return self.writes or CaptionWrites()

    def prepare(self,project):
        if self.project is not project or attached(project).head!=self.expected:
            raise ValueError('工程已切换或有新修改')
        return self.records,None

    def redo(self):
        raise RuntimeError('重试结果必须通过 Rust 版本检查')

    def _durable_checkpoint(self,page,graph):
        from ..studio.history_drawer_ui import _save
        from .unified_background import capture_background
        from .unified_storage import save
        project=self.project
        _save(project,graph)
        frozen=capture_background(page,project,getattr(page,'_autosave_generation',0),storage=True)
        revision=frozen.resolve()
        with writing(self.path,getattr(project,'_studio_disk_version',None),exclusive=self.staging) as pub:
            save(frozen,SimpleNamespace(kind='formal',revision=revision,path=self.path),pub)
            project._studio_disk_version=pub.receipt()

    def submit(self,stack):
        from .project_disk import path_key,check_version
        check_destination(self.path)
        base=getattr(self.project,'_studio_disk_version',None)
        if self.staging:
            if self.path.exists():
                raise FileExistsError(self.path)
        else:
            if not base or base[0]!=path_key(self.path):
                raise ValueError('保存路径与已打开的工程不一致，未写入')
            check_version(self.path,base)
        if not self.records:
            return
        if stack is None:
            stack=vars(self.project).get('_studio_history_ref',lambda:None)()
        if (stack is None or stack.page.project is not self.project or stack.macro_depth
                or stack.recording or getattr(stack,'_rust_listen',None)
                or getattr(getattr(stack.page,'_persistence_queue',None),'busy',False)):
            raise RuntimeError('工程正在保存或编辑，请稍后重试')
        from .project_dirty_guard import ProjectDirtyGuard
        if not stack.isClean() or ProjectDirtyGuard(stack.page).is_dirty():
            raise RuntimeError('有尚未保存的编辑，请先保存再重试')
        stack.push(self)
        if attached(self.project).head==self.expected:
            raise RuntimeError('操作未提交，请检查轨道锁定状态')
        # The receipt above persisted this exact head. Undoing it must
        # immediately put the window back in the dirty state.
        stack.setClean()


def save_progress(project,report,updates,path,stack=None):
    from ..recognition.processing_recovery import KEY,input_matches
    from ..recognition.task_journal import record_optional_result
    with access(project):
        meta=read_fields(project,'generation_metadata')
        ledger=deepcopy(meta.get(KEY) or {'version':1,'units':{}})
        for unit in updates:
            if unit.get('project_id')!=str(project.project_id):
                raise ValueError('重试工程已改变')
            if unit.get('input') and not input_matches(project,unit['input']):
                raise ValueError('重试范围已被编辑；结果未覆盖新修改')
            ledger.setdefault('units',{})[unit['key']]=deepcopy(unit)
        rows=[]
        changes({KEY:meta[KEY]} if KEY in meta else {},{KEY:ledger},['generation_metadata'],rows)
    DurableProposal(project,path,'保存阶段重试状态',rows).submit(stack)
    with access(project):
        for unit in updates:
            record_optional_result(project,report,unit,path)
    return ledger


def commit_retry(studio,project,path,unit,report,apply):
    from ..recognition.task_journal import record_optional_result
    from ..studio.history_drawer_ui import _plain
    from ..timeline.caption_locks import CaptionWrites
    from .studio_project import SubtitleProject
    with access(project):
        candidate=SubtitleProject.from_dict(deepcopy(project.to_dict()))
        result,replacements,translation=apply(candidate,unit)
        rows=[]
        for name in ('cues','generation_metadata','studio_state'):
            changes(_plain(project,name),_plain(candidate,name),[name],rows)
        original=set(replacements or ())
        translated=unit.get('cue_ids',()) if translation is not None else ()
        writes=CaptionWrites(original=original,translations=translated,
            destinations={c.speaker_id for c in candidate.cues if c.id in original})
    DurableProposal(project,path,'应用已验证的阶段重试结果',rows,writes).submit(studio.session.undo_stack)
    record_optional_result(candidate,report,result,path)
    return result


def adopt_result(studio,path,candidate,source_graph):
    from ..studio.history_drawer_ui import _plain
    from ..timeline.caption_locks import CaptionWrites
    from .project_read_cache import identity
    project=studio.project
    core=attached(project)
    if (not core or project.project_id!=candidate.project_id or core.head!=source_graph.get('head','root')
            or getattr(project,'_studio_disk_version',None)!=identity(path)
            or not studio.undo_stack.isClean()):
        raise ValueError('原工程已改变，独立识别结果已保留')
    rows=[]
    with access(project):
        for name in ('cues','speakers','studio_state','generation_metadata','asr_evidence',
                     'report_path','original_outputs','render_settings'):
            changes(_plain(project,name),_plain(candidate,name),[name],rows)
        writes=CaptionWrites(original=tuple(c.id for c in project.cues),
                             destinations={c.speaker_id for c in candidate.cues})
    DurableProposal(project,path,'采用完整识别结果',rows,writes).submit(studio.undo_stack)


def rename(project,path,name):
    from PySide6.QtCore import QObject
    from ..studio.history_drawer_ui import HistoryStack
    from .unified_document import bind,release
    from .save_ownership import bind_studio_reader,own_loaded_project
    if not vars(project).get('_formal_owner'):
        own_loaded_project(project)
    bind_studio_reader(project)
    owner=QObject()
    owner.project=project
    stack=HistoryStack(owner)
    owner.undo_stack=stack
    bind(project)
    try:
        state=read_fields(project,'studio_state')
        keys=('project_name','project_name_origin','project_name_automatic')
        rows=[]
        changes({k:state[k] for k in keys if k in state},{'project_name':name},['studio_state'],rows)
        DurableProposal(project,path,'重命名工程',rows).submit(stack)
    finally:
        release(project)
        owner.deleteLater()


def checkpoint_source(path,candidate=None):
    import os
    from .unified_storage import MAGIC
    path=Path(path)
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO')!='1' or not path.is_file():
        return False
    with path.open('rb') as f:
        if f.read(len(MAGIC))==MAGIC:
            return True
    if candidate is not None:
        from .studio_revisions import EDIT_JOURNAL_KEY
        return 'rust_anchor_v1' in (read_fields(candidate,'studio_state').get(EDIT_JOURNAL_KEY) or {})
    return False


def save_detached(candidate,source,target):
    """Standalone proofread/repair can propose changes, never replace an open writer."""
    from PySide6.QtCore import QObject
    from ..studio.history_drawer_ui import HistoryStack,_plain,journal
    from ..timeline.caption_locks import CaptionWrites
    from .project_disk import in_use,expected_version,check_version
    from .studio_project import load_project,require_private_output
    from .save_ownership import bind_studio_reader,own_loaded_project
    from .unified_document import bind,release
    source=require_private_output(Path(source))
    target=require_private_output(Path(target))
    if in_use(source):
        raise RuntimeError('工程正在编辑，请在工作台内提交')
    if target!=source and target.exists():
        raise FileExistsError(target)
    baseline=getattr(candidate,'_studio_disk_version',None)
    expected=expected_version(source)
    if baseline and expected and baseline!=expected:
        raise ValueError('校对稿来自另一个文件或版本')
    expected=baseline or expected
    if source==target and expected is None:
        raise ValueError('无法验证源工程版本')
    if expected:
        check_version(source,expected)
    project=load_project(source)
    if expected:
        if getattr(project,'_studio_disk_version',None)!=expected:
            raise ValueError('加载期间工程发生变化，未覆盖其他编辑')
        check_version(source,expected)
    if project.project_id!=candidate.project_id:
        raise ValueError('工程已切换')
    if not vars(project).get('_formal_owner'):
        own_loaded_project(project)
    bind_studio_reader(project)
    owner=QObject()
    owner.project=project
    stack=HistoryStack(owner)
    owner.undo_stack=stack
    core=bind(project)
    try:
        if not core:
            raise RuntimeError('未绑定工程')
        rows=[]
        with access(project):
            for name in ('media','media_pool','video_tracks','audio_tracks','av_track_groups','edit_sequence'):
                if _plain(project,name)!=_plain(candidate,name):
                    raise ValueError('校对期间媒体时间轴已变化')
            for name in ('cues','speakers','studio_state','generation_metadata','asr_evidence',
                         'report_path','original_outputs','render_settings','styles','effects',
                         'style_recipes','glossary_ids','edit_history'):
                changes(_plain(project,name),_plain(candidate,name),[name],rows)
            old={c.id:c for c in project.cues}
            new={c.id:c for c in candidate.cues}
            touched={k for k in old.keys()|new.keys() if old.get(k)!=new.get(k)}
            writes=CaptionWrites(original=touched,destinations={new[k].speaker_id for k in touched if k in new})
        if rows:
            DurableProposal(project,target,'应用独立校对结果',rows,writes,staging=source!=target).submit(stack)
        elif target!=source:
            from .unified_storage import _new_copy
            _new_copy(target,source.read_bytes())
        if target==source:
            candidate._studio_disk_version=project._studio_disk_version
        return target
    finally:
        release(project)
        owner.deleteLater()
