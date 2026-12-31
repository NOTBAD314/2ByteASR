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

    def _entry(self, index):
        if index < 0:index += len(self)
        if not 0 <= index < len(self):raise IndexError(index)
        page, slot = divmod(index,self.PAGE)
        if page not in self.pages and hasattr(self.tree, 'page_records'):
            self.pages[page] = tuple([row,None] for row in self.tree.page_records(page*self.PAGE,self.PAGE))
            if len(self.pages)>8:self.pages.popitem(last=False)
        if page not in self.pages:
            first = self.tree.at_rank(page*self.PAGE)
            key = first.start_ms, first.end_ms, first.id
            stream = (row for row in self.tree.query_range(first.start_ms,float('inf'))
                      if (row.start_ms,row.end_ms,row.id) >= key)
            self.pages[page] = tuple([row,None] for row in islice(stream,self.PAGE))
            if len(self.pages)>8:self.pages.popitem(last=False)
        self.pages.move_to_end(page)
        return self.pages[page][slot]

    def record(self, index):
        """Identity and scalar display roles don't need an editable copy."""
        return self._entry(index)[0]

    def __getitem__(self, index):
        if isinstance(index,slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        entry=self._entry(index)
        if entry[1] is None:entry[1]=editable(entry[0])
        return entry[1]


class _LayoutRows:
    """Keep the exposed rows and inverse lookup bijective during a layout.

    The longer table's last row can already occur in the shorter table.
    Append only distinct IDs missing from the prefix, using the edit hints
    first. Resolve other rows lazily if Qt actually queries a temporary slot.
    """
    def __init__(self, prefix, longer, keys):
        self.prefix = prefix
        self.longer = longer
        self.ranks = TimelineRowNumbers(prefix.tree)
        self.extra = {}
        self.records = []
        self.pending = self._missing(keys, longer.tree, self.ranks, self.extra)

    @staticmethod
    def _missing(keys, tree, ranks, extra):
        for key in keys:
            row = tree.get_by_id(key)
            if row is not None and key not in extra and ranks.get(key) is None:
                yield row
        for row in tree.query_range(float('-inf'), float('inf')):
            if row.id not in extra and ranks.get(row.id) is None:
                yield row

    def __len__(self):
        return len(self.longer)

    def _extend(self):
        row = next(self.pending)
        self.extra[row.id] = len(self.prefix) + len(self.records)
        self.records.append(row)
        if len(self.prefix) + len(self.records) == len(self):
            self.pending = None

    def get_by_id(self, key):
        try:
            return self.record(self.row_number(key))
        except KeyError:
            return None

    def row_number(self, key):
        index = self.ranks.get(key)
        if index is not None:
            return index
        if self.longer.tree.get_by_id(key) is None:
            raise KeyError(key)
        while key not in self.extra and self.pending is not None:
            self._extend()
        return self.extra[key]

    def record(self, i):
        if i < len(self.prefix):
            return self.prefix.record(i)
        if i >= len(self):
            raise IndexError(i)
        while i - len(self.prefix) >= len(self.records):
            self._extend()
        return self.records[i - len(self.prefix)]

    def __getitem__(self, i):
        return self.prefix[i] if i < len(self.prefix) else editable(self.record(i))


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
        install_table_root(model,root,ids=keys)

    def move(self,model,root):
        known=self.history.get(id(root))
        if known is not None and known[0] is root:
            self.root,self.tree=known
            return self.tree
        if getattr(root, 'native_previous_tree_id', None) == id(self.root.tree):
            # Native receipts do not keep Python parent chains. Apply their
            # boundary IDs and lazy time shift to the already filtered tree.
            # Only changed/inserted captions need a new filter decision.
            removed = root.native_removed | root.native_modified
            inserted = root.native_inserted | root.native_modified
            tree = self.tree.with_visible_rows(removed, ()) if removed else self.tree
            if root.native_translate:
                pivot, offset = root.native_translate
                tree = tree.open_gap(pivot, offset, ())
            visible = [row for key in inserted
                       if (row := root.tree.get_by_id(key)) is not None and self.matches(model, row)]
            if visible:
                tree = tree.with_visible_rows((), visible)
            self.root, self.tree = root, tree
            self.history = {id(root): (root, tree)}
            return tree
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


def _single_change(left, right):
    """``(the longer list, caption ID)`` when the two differ by one caption: a delete, an add, or its undo."""
    if left is None or abs(len(left) - len(right)) != 1:
        return None
    for near, other in ((right.neighbour, left), (left.neighbour, right)):
        if near is not None and near[0] is other:
            return max(left, right, key=len), near[1]
    return None


def _single_splice(before, root):
    """One birth or deletion with possibly edited but unmoved survivors.

    Compare the changed rows in the common subsequence. A shortened caption
    at a tied start can swap ranks even though no other timestamp changed.
    """
    after = root.tree
    if abs(len(before) - len(after)) != 1:
        return None
    if (getattr(root, 'split_ids', None)
            and getattr(root.parent, 'tree', None) is before):
        parent, born = root.split_ids
        inserted, removed, changed = (born,), (), (parent,)
    elif (getattr(root, 'native_previous_tree_id', None) == id(before)
          and not root.native_translate):
        inserted, removed, changed = root.native_inserted, root.native_removed, root.native_modified
    else:
        return None
    if len(inserted) + len(removed) != 1 or len(changed) > 32:
        return None
    large, small = (after, before) if inserted else (before, after)
    key = next(iter(inserted or removed))
    if len(large) != len(small) + 1 or small.get_by_id(key) is not None:
        return None
    try:
        slot = large.row_number(key)
        for identity in changed:
            rank = large.row_number(identity)
            if rank - (rank > slot) != small.row_number(identity):
                return None
    except KeyError:
        return None
    return (large, key), changed


def _native_ripple_row(before, root, filtered_source=None, filtered_after=None):
    """First row of one ordered deletion/insertion followed by a uniform shift.

    A native receipt is directional, including on undo. It certifies that the
    surviving rows stay in the same order. Never infer this just from lengths:
    a skipped track or a crossing caption can reorder the whole suffix.
    """
    shift = getattr(root, 'native_translate', None)
    source = before if filtered_source is None else filtered_source
    if (not shift or getattr(root, 'native_previous_tree_id', None) != id(source)
            or root.native_modified):
        return None
    pivot, offset = shift
    after = root.tree
    removed, inserted = root.native_removed, root.native_inserted
    if filtered_after is not None:
        after = filtered_after
        removed = {k for k in removed if before.get_by_id(k) is not None}
        inserted = {k for k in inserted if after.get_by_id(k) is not None}
    if (not offset or (removed and inserted) or len(before) - len(removed) + len(inserted) != len(after)
            or (removed and offset > 0) or (inserted and offset < 0)):
        return None
    first = before.starts_before(pivot) - len(removed)
    if first < 0 or after.starts_before(pivot + offset) != first + len(inserted):
        return None
    # Sparse structural changes must really be adjacent to the shifted
    # suffix. A different splice elsewhere needs the full persistent remap.
    tree, keys = (before, removed) if removed else (after, inserted)
    if keys:
        if len(keys) > 64:
            return None
        for i in range(first, first + len(keys)):
            if tree.at_rank(i).id not in keys:
                return None
    return first


def _covers_fields(previous, root, keys, previous_tree=None):
    """Can a local update account for every ID that might move or change?"""
    if previous is root:
        return True
    source = previous.tree if previous is not None else previous_tree
    if source is not None and getattr(root, "native_previous_tree_id", None) == id(source):
        return (not root.native_translate and not root.native_removed and not root.native_inserted
                and root.native_modified.issubset(keys))
    if previous is None:
        return False
    # Typing replaces the previous edit of this cue. Both versions may
    # therefore descend from the same parent instead of one another.
    def covered(step):
        changed = getattr(step, "splice_ids", None)
        metadata = getattr(step, "metadata_patch", None)
        translated = () if metadata is None else getattr(metadata, "changed_ids", None)
        return (changed is not None and len(changed) <= len(keys)
                and all(k in keys for k in changed)
                and translated is not None and all(k in keys for k in translated))
    parent = getattr(root, "parent", None)
    before = getattr(previous, "parent", None)
    if parent is previous:
        return covered(root)
    if before is root:
        return covered(previous)
    return parent is not None and parent is before and covered(previous) and covered(root)


def _notify_field_rows(model, ranks, ids):
    """A layout change does not substitute for a changed translation payload."""
    changed = sorted(i for key in ids if (i := ranks.get(key, -1)) >= 0)
    if len(changed) > 32:
        model.dataChanged.emit(model.index(changed[0], 0), model.index(changed[-1], model.columnCount() - 1))
    else:
        for i in changed:
            model.dataChanged.emit(model.index(i, 0), model.index(i, model.columnCount() - 1))


def install_table_root(model, root, *, initial=False, ids=None):
    from ..projects.document_read import root_of
    active = root_of(model.project)
    if model.project is None or (active is None and "cues" in getattr(model.project, "__dict__", {})):
        # After a loan the live list is authoritative. A late page cannot
        # turn a closed or borrowed project back into its previous view.
        return False
    if active is not None and active is not root:
        # A forward native change can be delivered to the current view
        # before the project pointer advances. A late field reply cannot.
        shown = getattr(model._view_cues, "tree", None)
        if (initial or ids is not None or shown is None
                or getattr(root, "native_previous_tree_id", None) != id(shown)):
            return False
    tree=root.tree
    filtered_source = filtered_after = None
    if ids and (getattr(model, "text_layer", "") in ("translation", "bilingual")
                or model.query.lstrip().startswith(("~", "譯:", "译:"))):
        from .caption_list_provider import translated_rows
        previous = getattr(getattr(model, "_filtered_root", None), "root", None)
        if previous is None:
            tree_owner = getattr(getattr(model._view_cues, "tree", None), "_transport_owner", None)
            previous = tree_owner() if tree_owner is not None else None
        ids = translated_rows(previous, root, ids)
    if model.filter_status!='all' or model.scope_ids is not None or model.query.strip():
        filtered=getattr(model,'_filtered_root',None)
        if initial or filtered is None:return False
        if getattr(model._view_cues, 'tree', None) is filtered.tree:
            filtered_source = filtered.root.tree
        if ids and hasattr(filtered, "move_fields"):
            if filtered.covers_fields(root, ids):
                tree = filtered.move_fields(model, root, ids)
            else:
                # A full query establishes new matches, not row continuity.
                # Remap persistent indexes by ID even if every bit is equal.
                ids = filtered_source = None
                tree = filtered.rescan(model, root)
        else:
            tree=filtered.move(model,root)
        if tree is None and hasattr(filtered, "move_fields"):
            return False  # rejected or superseded query, never restore its old binding
        if tree is None and ids is not None and root.parent is not None:
            # Another edit of the same caption replaces the last one: both start from one revision.
            base=root
            while vars(base).get('row_owner') is not None and vars(base)['row_owner']==vars(root).get('row_owner'):base=base.parent
            if filtered.move(model,base) is not None:tree=filtered.move(model,root)
        if tree is None:return False
        filtered_after = tree
    if filtered_after is not None:
        # Only the current view owns filtered pages. The page reuse cache
        # must not keep a retired mask and its source revision after clear.
        new = TableRows(tree)
    else:
        cache = getattr(model, "_published_pages", None)
        if cache is None:
            cache = model._published_pages = OrderedDict()
        key = id(tree)
        if key not in cache:
            cache[key] = TableRows(tree)
            if len(cache) > 3:
                cache.popitem(last=False)
        cache.move_to_end(key)
        new = cache[key]
    ranks = TimelineRowNumbers(tree)
    if initial:
        model._view_cues, model._rows, model._cue_row_lookup = new,range(len(new)),ranks
        return True
    old = model._view_cues
    if not isinstance(old,TableRows):return False
    if old.tree is tree:return True
    old_n, new_n = len(old), len(new)
    first = (_native_ripple_row(old.tree, root, filtered_source, filtered_after)
             if tree is root.tree or filtered_source is not None and filtered_after is not None else None)
    if first is not None:
        if new_n < old_n:
            model.beginRemoveRows(QModelIndex(), first, first + old_n - new_n - 1)
        elif new_n > old_n:
            model.beginInsertRows(QModelIndex(), first, first + new_n - old_n - 1)
        model._view_cues, model._rows, model._cue_row_lookup = new, range(new_n), ranks
        if new_n < old_n:
            model.endRemoveRows()
        elif new_n > old_n:
            model.endInsertRows()
        shifted = first + max(0, new_n - old_n)
        if shifted < new_n:
            # One range for row numbers, timestamps and reading cards. Qt
            # requests data only for exposed rows, even on a long translation.
            model.dataChanged.emit(model.index(shifted, 0), model.index(new_n - 1, 3))
        return True
    single = _single_change(old.tree, tree) if tree is root.tree else None
    changed = ()
    if single is None and tree is root.tree:
        splice = _single_splice(old.tree, root)
        if splice is not None:
            single, changed = splice
    if single is not None:
        # With adjacent trees Qt already knows how to shift persistent
        # indexes. Report the actual removed row, including on undo.
        removing = new_n < old_n
        # Qt rows use time order, which may differ from document order.
        row = single[0].row_number(single[1])
        if removing:
            model.beginRemoveRows(QModelIndex(), row, row)
        else:
            model.beginInsertRows(QModelIndex(), row, row)
        model._view_cues, model._rows, model._cue_row_lookup = new, range(new_n), ranks
        if removing:
            model.endRemoveRows()
        else:
            model.endInsertRows()
        for key in changed:
            i = ranks[key]
            model.dataChanged.emit(model.index(i, 0), model.index(i, model.columnCount()-1))
        return True
    # Edits that leave the chronological rank unchanged keep every visible
    # and persistent model index. Publish the new row payload in place.
    ownership=getattr(old.tree,'_transport_owner',None)
    old_root=ownership() if ownership else None
    step = None
    if old_root is not None:
        step = (root if getattr(root, 'parent', None) is old_root else
                old_root if getattr(old_root, 'parent', None) is root else None)
    # Explicit IDs come from a local field edit. A filtered row that stays
    # in (or out of) the query doesn't require a table-wide layout event.
    local = ids is not None
    if not local:
        ids=getattr(step,'splice_ids',())
        if (getattr(root,'native_previous_tree_id',None)==id(old.tree) and not root.native_translate
                and not root.native_removed and not root.native_inserted):
            ids=root.native_modified
    if (local and old_n == new_n and tree is root.tree and len(ids) >= 128 and len(ids) * 8 >= new_n
            and _covers_fields(old_root, root, ids, old.tree)):
        # For a large text batch, prove order once before reusing all Qt
        # indexes. Filtered and out-of-file-order trees retain their own path.
        from ..timeline.caption_interval_tree import CaptionTree
        if (isinstance(old.tree, CaptionTree) and isinstance(tree, CaptionTree)
                and old.tree.original_order is None and tree.original_order is None
                and getattr(model._cue_row_lookup, 'tree', None) is old.tree):
            wanted = set(ids)
            first, last = new_n, -1
            for rank, (a, b) in enumerate(zip(old.tree, tree)):
                if a.id != b.id:
                    break
                if b.id in wanted:
                    first, last = min(first, rank), rank
            else:
                model._view_cues, model._rows, model._cue_row_lookup = new, range(new_n), ranks
                if last >= 0:
                    model.dataChanged.emit(model.index(first, 0), model.index(last, model.columnCount() - 1))
                return True
    if ((local or tree is root.tree) and old_n==new_n and ids and (local or len(ids)<=32)
            # After clearing a filter the full table needs the same proof.
            # Equal lengths and one unchanged rank can hide a replacement.
            and (not local or tree is not root.tree or _covers_fields(old_root, root, ids, old.tree))
            and (not hasattr(tree, 'unchanged_membership') or tree.unchanged_membership(old.tree, ids))
            and all(model._cue_row_lookup.get(k, -1) == ranks.get(k, -1) for k in ids)):
        model._view_cues,model._rows,model._cue_row_lookup=new,range(new_n),ranks
        _notify_field_rows(model, ranks, ids)
        return True
    hints = (ids or getattr(root, 'split_ids', ()) or getattr(root, 'splice_ids', ())
             or (getattr(root, 'native_inserted', ()) if new_n > old_n
                 else getattr(root, 'native_removed', ())))
    # A first translation can publish an intervening legacy-bank migration.
    # Keep the conservative ID remap, then notify the actual affected rows.
    fields = ids if local and tree is root.tree and old_n == new_n else ()
    if new_n > old_n:
        staged = _LayoutRows(old, new, hints)
        model.beginInsertRows(QModelIndex(),old_n,new_n-1)
        model._view_cues, model._rows = staged, range(new_n)
        model._cue_row_lookup = TimelineRowNumbers(staged)
        model.endInsertRows()
    model.layoutAboutToBeChanged.emit()
    persistent=model.persistentIndexList()
    ids=[model.record_at(index.row()).id for index in persistent]
    model._view_cues = _LayoutRows(new,old,hints) if new_n < old_n else new
    model._rows=range(max(old_n,new_n))
    model._cue_row_lookup = TimelineRowNumbers(model._view_cues) if new_n < old_n else ranks
    mapped=[]
    for identity,index in zip(ids,persistent):
        row=model._cue_row_lookup.get(identity,-1)
        mapped.append(model.index(row,index.column()) if row>=0 else QModelIndex())
    model.changePersistentIndexList(persistent,mapped)
    model.layoutChanged.emit()
    if fields and model._view_cues is new:
        _notify_field_rows(model, ranks, fields)
    if new_n < old_n:
        model.beginRemoveRows(QModelIndex(),new_n,old_n-1)
        model._view_cues,model._rows,model._cue_row_lookup=new,range(new_n),ranks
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
        self._draining=None
        self._seek_serial=0
        self.controls={}
        for widget in self.widgets:widget.installEventFilter(self)
        # A ruler gesture may land back at the exact clock of the edit.
        # Its transport intent still supersedes the pending resume.
        page.timeline.seek_requested.connect(self._cancel_seek)

    def _cancel_seek(self):
        self._seek_serial += 1
        seek = getattr(self.page, '_published_seek', None)
        if seek and self.pending and seek[:2] == (id(self.pending[0]), self.pending[1]):
            self.page._published_seek = None

    def cancel(self):
        self._cancel_seek()
        if hasattr(self,'painted'):self.painted.set()
        self.pending=None
        self.controls.clear()
        self.waiting.clear()
        self.timer.stop()

    def advance(self, project, revision):
        """A selection or word edit must not discard a just-published media refresh."""
        if self.pending and self.pending[0] is project and self.pending[1] + 1 == revision:
            seek = getattr(self.page, '_published_seek', None)
            if seek and seek[:2] == (id(project), self.pending[1]):
                self.page._published_seek = ((id(project), revision, *seek[2:])
                                             if self.page.timeline.playhead_ms == seek[2] else None)
            self.pending = project, revision

    def schedule(self,project,revision,*,media=True,captions=True,pool=True,ripple=False):
        from threading import Event
        # If a media change is still awaiting paint, a later text operation
        # must carry the outstanding work through, even when both coalesce.
        generation = getattr(getattr(self.page, 'session', None), 'generation', None)
        carry = (self.pending and self.pending[0] is project
                 and self._generation == generation)
        if not carry:
            self.controls.clear()
        self._generation = generation
        self._draining = None
        self._cancel_seek()
        self.media = media or bool(carry and self.media)
        self.pool = (media and pool) or bool(carry and self.pool)
        prior=getattr(project,'_caption_paint_fence',None)
        if prior:prior[1].set()
        self.painted=Event()
        project._caption_paint_fence=(revision,self.painted)
        self.pending=project,revision
        # A pure media partition never updates the table. Do not wait for
        # its 64 ms timeout, but retain earlier unpainted caption changes.
        self.waiting={w for w in self.widgets if w.isVisible()
                      and (captions or w is self.widgets[0] or carry and w in self.waiting)}
        self._ripple_paint = ripple and captions and len(self.waiting) == len(self.widgets)
        self.timer.start(64 if self.waiting else 0)

    def _after_ripple_paint(self, ticket):
        # A paint event filter runs before the widget itself paints. Only
        # settle on the next turn, and keep the 16 ms fallback for nested
        # paints, transport and an outstanding frame request.
        if (self.painted is not ticket or not self.pending or self.waiting
                or self._draining is not None):
            return
        page = self.page
        video = getattr(page, 'video', None)
        if (not getattr(video, '_paused', False) or getattr(video, 'playback_intended', False)
                or getattr(page, '_published_seek', None)
                or getattr(getattr(page, '_caption_seek_preparation', None), 'pending', None) is not None):
            return
        from PySide6.QtCore import Qt
        if any(not w.isVisible() or w.testAttribute(Qt.WA_WState_InPaintEvent) for w in self.widgets):
            return
        self.finish()

    def eventFilter(self,obj,event):
        # A child viewport can receive its final event while Qt is already
        # dismantling this page-owned filter.
        if getattr(self, 'pending', None) and event.type()==QEvent.Type.Paint and obj in self.waiting:
            self.waiting.discard(obj)
            if not self.waiting:
                QTimer.singleShot(0,self.painted.set)
                self.timer.start(16)
                if self._ripple_paint:
                    ticket = self.painted
                    QTimer.singleShot(0, self, lambda: self._after_ripple_paint(ticket))
        return False

    def finish(self):
        if not self.pending or self._draining is self.painted:
            return
        # Keep unfinished work available to a reentrant edit. Each schedule
        # creates a fresh fence, even if undo returns to the same revision.
        ticket = self._draining = self.painted
        ticket.set()
        self.timer.stop()
        self.waiting.clear()
        try:
            self._finish_panels(ticket)
        finally:
            if self.painted is ticket:
                self._draining = None
                self.pending = None
                self.controls.clear()

    def _finish_panels(self, ticket):
        page = self.page
        project = self.pending[0]

        def live():
            return (self.painted is ticket and self.pending is not None
                    and page.project is project and not getattr(page, '_close_requested', False)
                    and getattr(page.session, 'generation', None) == self._generation
                    and page.session.runtime.revision == self.pending[1])

        if not live():
            return
        window = (page.timeline.visible_start_ms, page.timeline.visible_duration_ms)
        for key in tuple(self.controls):
            self.controls.pop(key)()
            if not live():
                return
        if self.media:
            page._refresh_edit_playback_state()
            if not live():
                return
            page._refresh_video_transform_panel()
            if not live():
                return
            if self.pool and hasattr(page, 'media_pool_panel'):
                panel = page.media_pool_panel
                getattr(panel, 'refresh_edit', panel.refresh)(project)
                if not live():
                    return
            self.media = self.pool = False

        seek = getattr(page, '_published_seek', None)
        if seek and seek[:2] == (id(project), self.pending[1]):
            page._published_seek = None
            if page.timeline.playhead_ms == seek[2]:
                intent = self._seek_serial
                page._seek(seek[2] / 1000.)
                if (live() and self._seek_serial == intent and self.pending[1] == seek[1]
                        and page.timeline.playhead_ms == seek[2]):
                    if seek[3]:
                        page.video.set_paused(False)
                    elif window != (page.timeline.visible_start_ms, page.timeline.visible_duration_ms):
                        page.timeline.set_visible_window(*window)
        if not live():
            return
        selected = page.session.selected_cue_id
        if selected and page.session.runtime.view_cue(selected) is not None:
            page._schedule_render_refresh(selected)
        if live() and page._qc_full_scan_pending:
            page._queue_review_publication()


def after_stack(page,key,call):
    owner=getattr(page,'_after_caption_paint',None)
    if (owner is not None and owner.pending and page.project is owner.pending[0]
            and page.session.runtime.revision == owner.pending[1]
            and getattr(owner, '_draining', None) is None):
        owner.controls[key]=call
    else:
        call()


def _before_caption_paint(page):
    # Undo/redo, keyboard commits and queued edits may have no preceding
    # pointer event. Defer only unrelated collection and thumbnail refinement.
    from time import perf_counter
    from ..playback.playback_gc_budget import note_caption_publication
    note_caption_publication()
    timeline = page.timeline
    timeline._caption_input_until = max(
        getattr(timeline, "_caption_input_until", 0.), perf_counter() + .10)


def publish_fields(page,delta):
    """Text, translation or look of a few captions; every other row and the media stay as they are."""
    _before_caption_paint(page)
    project,runtime,ids=page.project,page.session.runtime,delta.affected_cue_ids
    pending = getattr(page, '_after_caption_paint', None)
    if pending is not None:
        pending.advance(project, delta.revision)
    before = page._revision_store.render
    page._revision_store.consume(delta)
    panel = getattr(page, 'caption_transform_panel', None)
    if panel is not None:
        panel.note_caption_edit(delta, before, page._revision_store.render)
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
    _before_caption_paint(page)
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
    single = _single_change(getattr(model._view_cues, 'tree', None), root.tree)
    if not install_table_root(model,root):
        model.refresh()
    page.session._cue_lookup=runtime.read_by_id
    scope=page.selection_model.scope
    # Qt chooses the previous row on removal. Mirror the command's own
    # successor instead, including the original row when undo restores it.
    mirror = (single is not None and scope.mode == SelectionMode.EXPLICIT_IDS
              and len(scope.explicit_ids) == 1
              and (single[1] in scope.explicit_ids or single[1] == delta.selection_after))
    if mirror:
        scope = SelectionScope.explicit((delta.selection_after,), delta.selection_after)
        row = model.row_for_cue_id(delta.selection_after)
        if row >= 0:
            page.cue_table.selectRow(row)
            page.cue_table.scrollTo(model.index(row, 3))
    if scope.mode==SelectionMode.ROW_RANGE:
        old=getattr(delta.affected_cue_ids,'before',None)
        if old is not None:
            chosen=(old.at_rank(i).id for i in range(max(0,scope.row_start),min(len(old),scope.row_end+1)))
            scope=SelectionScope.explicit((k for k in chosen if k in runtime.read_by_id),delta.selection_after)
    if scope.mode==SelectionMode.ALL:
        scope=SelectionScope.all(len(root.tree),delta.selection_after)
    elif scope.mode==SelectionMode.EXPLICIT_IDS:
        scope=SelectionScope.explicit((k for k in scope.explicit_ids if k in runtime.read_by_id),delta.selection_after)
    active=delta.selection_after
    if active and active not in runtime.read_by_id:         # Q, W or a ripple cut took the chosen caption away
        active,scope=page.cue_controller.survivors(scope,runtime.read_by_id,root.tree.at_rank(0).id if len(root.tree) else '')
    page.selection_model.set_scope(scope)
    page.cue_controller.follow_edit(active)
    from ..projects.studio_runtime_state import DirtyDomain
    if active and delta.dirty & DirtyDomain.CUE_STYLE and not getattr(page, '_style_publication_owned', False):
        page.cue_controller._request_style_selection()
    del blocker
    if not page.timeline.publish_caption_view(runtime):
        page.timeline.refresh_media_graph(runtime=runtime)
    if active!=delta.selection_after or any(k not in runtime.read_by_id for k in page.timeline.selected_ids):
        page.timeline.set_selection_scope(scope)
    elif mirror:
        page.timeline.set_selected(active)
    page._media_graph_refreshed=id(project),delta.revision
    media = not getattr(delta,"preserves_media",False)
    if media:
        page.timeline.drop_gone_clips(project)
        page._invalidate_video_composition_state(delta)
    page._qc_full_scan_pending=True
    page._pending_qc_cue_ids.clear()
    invalidate(project)
    page._cue_summary_pending=True
    bind_text(page.save_state,'未保存')
    page._schedule_autosave()
    owner=getattr(page,'_after_caption_paint',None)
    if owner is None:owner=page._after_caption_paint=AfterCaptionPaint(page)
    owner.schedule(project, delta.revision, media=media,
                   ripple=(media and delta.action_id == 'native_ripple'
                           and getattr(page, '_ripple_start_owner', None) == (id(project), delta.revision)),
                   captions=delta.previous_tree_id != id(root.tree),
                   pool=delta.action_id not in ('native_split', 'native_move', 'native_timing',
                                                'native_trim_start', 'native_trim_end'))
