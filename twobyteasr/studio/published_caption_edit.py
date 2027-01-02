"""Publish immutable caption geometry to the two Qt views before doing media/QC work."""
from __future__ import annotations

from collections import OrderedDict
from itertools import islice
from PySide6.QtCore import QEvent, QObject, QTimer, QModelIndex, QSignalBlocker

from ..timeline.caption_revision import TimelineRowNumbers, editable


class TableRows:
    """Chronological, root-pinned caption pages. Keep only recently painted pages."""
    PAGE = 24

    def __init__(self, tree):
        self.tree = tree
        self.pages = OrderedDict()

    def __len__(self):
        return len(self.tree)

    def __iter__(self):
        return (editable(row) for row in self.tree.query_range(float('-inf'),float('inf')))

    def __getitem__(self, index):
        if isinstance(index,slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if index < 0:index += len(self)
        if not 0 <= index < len(self):raise IndexError(index)
        page, slot = divmod(index,self.PAGE)
        if page not in self.pages:
            first = self.tree.at_rank(page*self.PAGE)
            key = first.start_ms, first.end_ms, first.id
            stream = (row for row in self.tree.query_range(first.start_ms,float('inf'))
                      if (row.start_ms,row.end_ms,row.id) >= key)
            self.pages[page] = tuple([row,None] for row in islice(stream,self.PAGE))
            if len(self.pages)>8:self.pages.popitem(last=False)
        self.pages.move_to_end(page)
        entry=self.pages[page][slot]
        if entry[1] is None:entry[1]=editable(entry[0])
        return entry[1]


class _LayoutRows:
    """Valid backing rows while Qt changes the tail slot count of a layout."""
    def __init__(self, prefix, tail):
        self.prefix, self.tail = prefix, tail

    def __len__(self):
        return max(len(self.prefix),len(self.tail))

    def __getitem__(self,i):
        return self.prefix[i] if i < len(self.prefix) else self.tail[i]


def _touched(step):
    return set(getattr(step,'split_ids',None) or getattr(step,'splice_ids',None) or step.boundaries)


class FilteredRoot:
    """The same time edits applied to an explicitly requested filter index."""
    def __init__(self,model,root,rows):
        from ..timeline.caption_interval_tree import CaptionTree
        self.root=root
        self.tree=CaptionTree.capture(root.tree.get_by_id(c.id) for c in rows)
        self.history={id(root):(root,self.tree)}
        self.scope=set(model.scope_ids) if model.scope_ids is not None else None

    def matches(self,model,row):
        from .studio_cue_table import _cue_status,_cue_review_level,cached_review_risks
        if self.scope is not None and row.id not in self.scope:return False
        if row.id==model.review_anchor_id:return True
        cue=editable(row)
        if model.filter_status!='all':
            risks=cached_review_risks(model.project,refresh=False)
            if model.filter_status in ('priority','critical'):
                wanted='suggested' if model.filter_status=='priority' else 'high'
                if _cue_review_level(model.project,cue,risks)!=wanted:return False
            elif _cue_status(model.project,cue,risks)!=model.filter_status:return False
        return model.matches_query(cue)

    def reclassify(self,model,root,keys):
        if not keys or root is not self.root:return
        rows=[r for key in keys if (r:=root.tree.get_by_id(key)) is not None and self.matches(model,r)]
        self.tree=self.tree.with_visible_rows(keys,rows)
        self.history={id(root):(root,self.tree)}
        install_table_root(model,root)

    def move(self,model,root):
        known=self.history.get(id(root))
        if known is not None and known[0] is root:
            self.root,self.tree=known
            return self.tree
        steps=[]
        cursor=root
        while cursor is not self.root and cursor.parent is not None:
            steps.append(cursor)
            cursor=cursor.parent
        tree=self.tree
        if cursor is self.root:
            for step in reversed(steps):
                keys=_touched(step)
                if step.end!=step.start:
                    tree,_,_=tree.apply(step.start,step.end,step.locked,lambda row:())
                rows=[row for k in keys if (row:=step.tree.get_by_id(k)) is not None and self.matches(model,row)]
                tree=tree.with_visible_rows(keys,rows)
        else:
            cursor=self.root
            while cursor is not root and cursor.parent is not None:
                step=cursor
                keys=_touched(step)
                tree=tree.with_visible_rows(keys,())
                if step.end!=step.start:
                    tree=tree.open_gap(step.start,step.end-step.start,step.locked)
                    rows=(row for row in step.parent.tree.query_range(step.start,step.end) if row.speaker_id not in step.locked)
                else:
                    rows=(r for k in keys if (r:=step.parent.tree.get_by_id(k)) is not None)
                tree=tree.with_visible_rows((),[r for r in rows if self.matches(model,r)])
                cursor=step.parent
            if cursor is not root:return None
        self.root,self.tree=root,tree
        self.history[id(root)]=(root,tree)
        if len(self.history)>8:del self.history[next(iter(self.history))]
        return tree


def install_table_root(model, root, *, initial=False, ids=None):
    tree=root.tree
    if model.filter_status!='all' or model.scope_ids is not None or model.query.strip():
        filtered=getattr(model,'_filtered_root',None)
        if initial or filtered is None:return False
        tree=filtered.move(model,root)
        if tree is None and ids is not None and root.parent is not None:
            # Another edit of the same caption replaces the last one: both start from one revision.
            base=root
            while vars(base).get('row_owner') is not None and vars(base)['row_owner']==vars(root).get('row_owner'):base=base.parent
            if filtered.move(model,base) is not None:tree=filtered.move(model,root)
        if tree is None:return False
    cache=getattr(model,'_published_pages',None)
    if cache is None:cache=model._published_pages=OrderedDict()
    key=id(tree)
    if key not in cache:
        cache[key]=TableRows(tree)
        if len(cache)>3:cache.popitem(last=False)
    cache.move_to_end(key)
    new=cache[key]
    ranks = TimelineRowNumbers(tree)
    if initial:
        model._view_cues, model._rows, model._cue_row_lookup = new,range(len(new)),ranks
        return True
    old = model._view_cues
    if not isinstance(old,TableRows):return False
    if old.tree is tree:return True
    old_n, new_n = len(old), len(new)
    # Edits that leave the chronological rank unchanged keep every visible
    # and persistent model index. Publish the new row payload in place.
    ownership=getattr(old.tree,'_transport_owner',None)
    old_root=ownership() if ownership else None
    step=(root if getattr(root,'parent',None) is old_root else
          old_root if getattr(old_root,'parent',None) is root else None)
    if ids is None:ids=getattr(step,'splice_ids',())
    if (old_root is not None and old_n==new_n and tree is root.tree and ids and len(ids)<=32
            and all(old.tree.get_by_id(k) is not None and tree.get_by_id(k) is not None
                    and old.tree.row_number(k)==tree.row_number(k) for k in ids)):
        model._view_cues,model._rows,model._cue_row_lookup=new,range(new_n),ranks
        for k in ids:
            i=tree.row_number(k)
            model.dataChanged.emit(model.index(i,0),model.index(i,model.columnCount()-1))
        return True
    if new_n > old_n:
        model.beginInsertRows(QModelIndex(),old_n,new_n-1)
        model._view_cues,model._rows=_LayoutRows(old,new),range(new_n)
        model.endInsertRows()
    model.layoutAboutToBeChanged.emit()
    persistent=model.persistentIndexList()
    ids=[model.cue_at(index.row()).id for index in persistent]
    model._view_cues = _LayoutRows(new,old) if new_n < old_n else new
    model._rows,model._cue_row_lookup=range(max(old_n,new_n)),ranks
    mapped=[]
    for identity,index in zip(ids,persistent):
        row=ranks.get(identity,-1)
        mapped.append(model.index(row,index.column()) if row>=0 else QModelIndex())
    model.changePersistentIndexList(persistent,mapped)
    model.layoutChanged.emit()
    if new_n < old_n:
        model.beginRemoveRows(QModelIndex(),new_n,old_n-1)
        model._view_cues,model._rows=new,range(new_n)
        model.endRemoveRows()
    return True


class AfterCaptionPaint(QObject):
    """Coalesce expensive consumers to the latest committed revision after painting."""
    def __init__(self,page):
        super().__init__(page)
        self.page=page
        self.widgets=(page.timeline,page.cue_table.viewport())
        self.waiting=set()
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.finish)
        self.pending=None
        self.controls={}
        for widget in self.widgets:widget.installEventFilter(self)

    def cancel(self):
        if hasattr(self,'painted'):self.painted.set()
        self.pending=None
        self.controls.clear()
        self.waiting.clear()
        self.timer.stop()
        self.page._published_seek=None

    def schedule(self,project,revision):
        from threading import Event
        prior=getattr(project,'_caption_paint_fence',None)
        if prior:prior[1].set()
        self.painted=Event()
        project._caption_paint_fence=(revision,self.painted)
        self.pending=project,revision
        self.waiting={w for w in self.widgets if w.isVisible()}
        self.timer.start(64 if self.waiting else 0)

    def eventFilter(self,obj,event):
        if self.pending and event.type()==QEvent.Type.Paint and obj in self.waiting:
            self.waiting.discard(obj)
            if not self.waiting:
                QTimer.singleShot(0,self.painted.set)
                self.timer.start(16)
        return False

    def finish(self):
        item,self.pending=self.pending,None
        if not item:return
        project,revision=item
        self.painted.set()
        page=self.page
        controls,self.controls=self.controls,{}
        # Taken before the calls below: one of them may commit an edit that leaves its own.
        seek,page._published_seek=getattr(page,'_published_seek',None),None
        if page.project is not project:return
        # A smaller edit may have come in between (a word, a marker). It does none of this,
        # and everything below reads the project as it is now: the work is still owed.
        window=(page.timeline.visible_start_ms,page.timeline.visible_duration_ms)
        for call in controls.values():call()
        page._refresh_edit_playback_state()
        page._refresh_video_transform_panel()
        if hasattr(page,'media_pool_panel'):page.media_pool_panel.refresh(project)
        if seek and seek[:2]==(id(project),revision) and page.timeline.playhead_ms==seek[2]:
            page._seek(seek[2]/1000.)
            if seek[3]:page.video.set_paused(False)
            elif window!=(page.timeline.visible_start_ms,page.timeline.visible_duration_ms):
                page.timeline.set_visible_window(*window)
        selected=page.session.selected_cue_id
        if selected and page.session.runtime.view_cue(selected) is not None:
            page._schedule_render_refresh(selected)
        if page._qc_full_scan_pending:page._queue_review_publication()


def after_stack(page,key,call):
    owner=getattr(page,'_after_caption_paint',None)
    if owner is not None and owner.pending and page.project is owner.pending[0] and page.session.runtime.revision==owner.pending[1]:
        owner.controls[key]=call
    else:
        call()


def publish_fields(page,delta):
    """Text, translation or look of a few captions; every other row and the media stay as they are."""
    project,runtime,ids=page.project,page.session.runtime,delta.affected_cue_ids
    page._revision_store.consume(delta)
    model=page.cue_model
    if model.project is not project or page.timeline.project is not project:
        page._pending_qc_cue_ids.update(ids)
        page._schedule_autosave()
        return
    if not install_table_root(model,delta.caption_revision,ids=ids):
        model.refresh()
    page.session._cue_lookup=runtime.read_by_id
    published = page.timeline.publish_caption_view(runtime, ids)
    if not published:
        page.timeline.refresh_media_graph(runtime=runtime)
    # A timeline text commit has already scheduled its damage with update().
    # Let Qt combine that paint with the final row/selection refresh instead
    # of flushing the whole window in the middle of the undo command.
    batching = getattr(page.cue_controller, '_timeline_commit', None)
    # A burst of commits can also be reversed in rapid succession. The
    # committed model already invalidated the exact text span. Do not force
    # a second synchronous window flush for each single-row text revision.
    from ..projects.studio_runtime_state import DirtyDomain
    single_text = (published and len(ids) == 1 and delta.dirty & DirtyDomain.CUE_CONTENT
                   and getattr(getattr(page, '_caption_scene', None), 'active', False)
                   and not delta.dirty & (DirtyDomain.CUE_TIMING | DirtyDomain.CUE_STYLE | DirtyDomain.CUE_MODEL))
    if page.timeline.isVisible() and not (single_text or (published and batching and batching in ids)):
        page.timeline.repaint_published_captions()  # the words before the panels
    timer = getattr(page, '_caption_presentation_timer', None)
    pending = timer is not None and timer.isActive() and not timer.interval()
    page.cue_controller.consume_state_delta(delta, timeline_published=published)
    if single_text and not batching and not pending:
        page.cue_controller._coalesce_offscreen_frame(next(iter(ids)))


def publish(page,delta):
    from ..i18n import bind_text
    from ..subtitle_rules.current_issues import invalidate
    from ..timeline.selection_scope import SelectionScope, SelectionMode
    project=page.project
    root=delta.caption_revision
    model=page.cue_model
    runtime=page.session.runtime
    page._revision_store.consume(delta)
    if model.project is not project or page.timeline.project is not project:
        page._qc_full_scan_pending=True
        page._schedule_autosave()
        return
    blocker=QSignalBlocker(page.cue_table.selectionModel())
    if not install_table_root(model,root):
        model.refresh()
    page.session._cue_lookup=runtime.read_by_id
    scope=page.selection_model.scope
    if scope.mode==SelectionMode.ROW_RANGE:
        old=getattr(delta.affected_cue_ids,'before',None)
        if old is not None:
            chosen=(old.at_rank(i).id for i in range(max(0,scope.row_start),min(len(old),scope.row_end+1)))
            scope=SelectionScope.explicit((k for k in chosen if k in runtime.read_by_id),delta.selection_after)
    if scope.mode==SelectionMode.ALL:
        scope=SelectionScope.all(len(root.tree),delta.selection_after)
    elif scope.mode==SelectionMode.EXPLICIT_IDS:
        scope=SelectionScope.explicit((k for k in scope.explicit_ids if k in runtime.read_by_id),delta.selection_after)
    page.selection_model.set_scope(scope)
    was_selected,page.session.selected_cue_id=page.session.selected_cue_id,delta.selection_after
    del blocker
    if not page.timeline.publish_caption_view(runtime):
        page.timeline.refresh_media_graph(runtime=runtime)
    page._media_graph_refreshed=id(project),delta.revision
    page._invalidate_video_composition_state(delta)
    page._qc_full_scan_pending=True
    page._pending_qc_cue_ids.clear()
    invalidate(project)
    page._cue_summary_pending=True
    if page.cue_controller._fields_outdated(delta, was_selected):
        page.cue_controller._queue_edit_hydration(False,True,True)
    bind_text(page.save_state,'未保存')
    page._schedule_autosave()
    owner=getattr(page,'_after_caption_paint',None)
    if owner is None:owner=page._after_caption_paint=AfterCaptionPaint(page)
    owner.schedule(project,delta.revision)
