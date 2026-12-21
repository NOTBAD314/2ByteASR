"""Studio command groups with stable hit areas and ordered narrow rows."""
from __future__ import annotations

import hashlib

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLayout, QSizePolicy, QWidget

# Groups a bar may fold when one row cannot hold them, first to last
# (2026-10-21, user: no second row; the transport under the video). A bar
# folds only the roles its builder names, i.e. those reachable elsewhere
# (the Studio timeline repeats them in 时间轴选项).
# The 当前字幕 pill's commands stay in the timeline 「…」 menu. 「图层」 only gets
# smaller: its last button stays and opens all of it.
# 2026-12-14 (user: 文字、画笔、木偶 gone again): on a 1920 window the 当前字幕
# pill went last and 「图层」 folded first, so its buttons never showed; now the
# pill goes before them.
FOLD_ORDER = ("display", "cue", "layers", "view")
PILL_GROUPS = ("editing", "layers", "cue", "view", "navigation", "display", "output")


class CommandBar(QWidget):
    """Publish the wrapped row minimum to the containing layout/splitter."""

    def refit(self):
        """Fold groups until the row fits with the transport on its target.

        Decided from the bar width, the target and each group's own hint
        (also valid while hidden), never from the current fold, so the
        result cannot oscillate."""
        own = getattr(self, "_refit", None)
        if own is not None:
            own()                       # a bar with its own order of giving way (timeline_bar_jia)
            return
        layout = self.layout()
        groups = getattr(self, "_fold_groups", None)
        if not isinstance(layout, CommandFlowLayout) or not groups:
            return
        folded = fold_plan(layout, self.width(), groups)
        for role, group in groups.items():
            hidden = role in folded
            for widget in getattr(group, "_shrinks", None) or (group,):
                if widget.isHidden() != hidden:
                    widget.setVisible(not hidden)

    def minimumSizeHint(self):
        minimum = super().minimumSizeHint()
        layout = self.layout()
        if layout is not None and self.width() > 0:
            minimum.setHeight(max(minimum.height(), layout.heightForWidth(self.width())))
        return minimum

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refit()
        if event.size().width() != event.oldSize().width():
            # QSplitter caches its child's layout minimum. A width change can
            # add/remove a complete row, so invalidate it through Qt's normal
            # layout request rather than changing a height or scheduling work.
            self.updateGeometry()


class CommandFlowLayout(QLayout):
    """Wrap complete groups; extra space separates editing and transport."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.stretch_after = {0, 1}
        # Item indexes that take their row's spare width (a search bar).
        self.expand = set()
        # Item indexes that hug the right edge when they start a row.
        self.push_right = set()
        # Item index centred on the bar when its row has room (transport).
        self.center_index = None
        # Optional callable -> x (layout coordinates) the centred item aims
        # for, e.g. the video's centre; None centres on the bar.
        self.center_anchor = None
        self.setContentsMargins(12, 6, 10, 6)
        self.setSpacing(16)

    def addItem(self, item):
        self.items.append(item)
        self.invalidate()

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        if 0 <= index < len(self.items):
            item = self.items.pop(index)
            self.invalidate()
            return item
        return None

    def expandingDirections(self):
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self):
        return True

    def invalidate(self):
        self._height_hint = None
        super().invalidate()

    def heightForWidth(self, width):
        cached = getattr(self, "_height_hint", None)
        if cached is None or cached[0] != width:
            cached = self._height_hint = (width, self._arrange(QRect(0, 0, width, 0), False))
        return cached[1]

    def minimumSize(self):
        # Claiming less than one complete group clips playback/timecode.
        size = QSize()
        for item in self.items:
            size = size.expandedTo(item.minimumSize())
        left, top, right, bottom = self.getContentsMargins()
        return size + QSize(left + right, top + bottom)

    def sizeHint(self):
        left, top, right, bottom = self.getContentsMargins()
        sizes = [item.sizeHint() for item in self.items if not item.isEmpty()]
        width = sum(size.width() for size in sizes) + max(0, len(sizes) - 1) * self.spacing()
        return QSize(width + left + right, max((size.height() for size in sizes), default=0) + top + bottom)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _arrange(self, rect, apply):
        left, top, right, bottom = self.getContentsMargins()
        area = rect.adjusted(left, top, -right, -bottom)
        rows, row, used = [], [], 0
        for index, item in enumerate(self.items):
            if item.isEmpty():
                continue
            size = item.sizeHint().expandedTo(item.minimumSize())
            if row and used + self.spacing() + size.width() > area.width():
                rows.append(row)
                row, used = [], 0
            if row:
                used += self.spacing()
            row.append((index, item, size))
            used += size.width()
        if row:
            rows.append(row)
        y = area.y()
        if not apply:
            return top + bottom + sum(max(size.height() for _, _, size in row) for row in rows) + 6 * max(0,len(rows)-1)
        for row_number, row in enumerate(rows):
            height = max(size.height() for _, _, size in row)
            if self._arrange_centered(row, area, y, height, apply):
                y += height
                if row_number < len(rows) - 1:
                    y += 6
                continue
            gaps = [index for index, _, _ in row[:-1] if index in self.stretch_after]
            extra = max(0, area.width() - sum(size.width() for _, _, size in row)
                        - self.spacing() * (len(row) - 1))
            grow = [index for index, _, _ in row if index in self.expand]
            if grow:
                gaps = []
            x = area.x()
            if not grow and not gaps and row[0][0] in self.push_right:
                x += extra  # a group that wrapped alone keeps its place at the right
            for index, item, size in row:
                width = size.width()
                if index in grow:
                    share, remainder = divmod(extra, len(grow))
                    width += share + (1 if grow.index(index) < remainder else 0)
                if apply:
                    item.setGeometry(QRect(x, y + (height - size.height()) // 2,
                                           width, size.height()))
                x += width + self.spacing()
                if index in gaps:
                    share, remainder = divmod(extra, len(gaps))
                    x += share + (1 if gaps.index(index) < remainder else 0)
            y += height
            if row_number < len(rows) - 1:
                y += 6
        return y + bottom - rect.y()


def _place(item, x, y, height, size, apply):
    if apply:
        item.setGeometry(QRect(x, y + (height - size.height()) // 2, size.width(), size.height()))


def _centered_row(layout, row, area, y, height, apply):
    """Left groups packed left, the centre group on the bar's centre line,
    right groups packed right: balanced weight instead of a drifting middle."""
    indices = [index for index, _, _ in row]
    center = layout.center_index
    if center not in indices or indices[0] == center or indices[-1] == center:
        return False
    position = indices.index(center)
    left, (_, middle, middle_size), right = row[:position], row[position], row[position + 1:]
    spacing = layout.spacing()
    left_width = sum(size.width() for _, _, size in left) + spacing * (len(left) - 1)
    right_width = sum(size.width() for _, _, size in right) + spacing * (len(right) - 1)
    x = _target_x(layout, area, middle_size.width())
    x = max(x, area.x() + left_width + spacing)
    x = min(x, area.x() + area.width() - right_width - spacing - middle_size.width())
    if x < area.x() + left_width + spacing:
        return False
    cursor = area.x()
    for _, item, size in left:
        _place(item, cursor, y, height, size, apply)
        cursor += size.width() + spacing
    _place(middle, x, y, height, middle_size, apply)
    cursor = area.x() + area.width() - right_width
    for _, item, size in right:
        _place(item, cursor, y, height, size, apply)
        cursor += size.width() + spacing
    return True


CommandFlowLayout._arrange_centered = lambda self, row, area, y, height, apply: _centered_row(
    self, row, area, y, height, apply)


def _target_x(layout, area, width):
    anchor = layout.center_anchor() if callable(layout.center_anchor) else None
    centre = area.x() + area.width() / 2 if anchor is None else anchor
    return round(centre - width / 2)


def _hint(widget):
    """The width a layout gives ``widget`` when shown, also while it is hidden."""
    return widget.sizeHint().expandedTo(widget.minimumSizeHint()).expandedTo(widget.minimumSize()).boundedTo(
        widget.maximumSize()).width()


def fold_plan(layout, width, groups):
    """Roles to fold so one row fits, preferring the transport on target.

    Tries no fold, then FOLD_ORDER cumulatively: the first plan that keeps
    the transport within 2 px of its target wins, else the first that fits
    one row at all, else the deepest (the flow wraps what is left)."""
    left_margin, _top, right_margin, _bottom = layout.getContentsMargins()
    area = QRect(left_margin, 0, max(0, width - left_margin - right_margin), 1)
    spacing = layout.spacing()
    foldable = set(groups.values())
    order = [item.widget() for item in layout.items if item.widget() is not None]
    order = [widget for widget in order if widget in foldable or not widget.isHidden()]
    centre_widget = layout.items[layout.center_index].widget() if layout.center_index is not None else None
    plans = [()]
    for role in FOLD_ORDER:
        if role in groups:
            plans.append(plans[-1] + (role,))
    # All candidate folds in this pass use the same widget geometry.
    widths_by_widget = {w:w.sizeHint().expandedTo(w.minimumSizeHint()).width() for w in order}
    small = {}                          # the widths of the groups that shrink instead of going
    for widget in order:
        inside = getattr(widget, "_shrinks", None)
        if inside:
            # Added up from the buttons, not the group's hint: right after a
            # refit shows or hides them that hint is stale (2026-12-14).
            inner = widget.layout()
            parts = []
            for index in range(inner.count()):
                item = inner.itemAt(index)
                child = item.widget()
                parts.append(item.sizeHint().width() if child is None else _hint(child))
            margins = inner.contentsMargins()
            whole = margins.left() + margins.right() + sum(parts) + inner.spacing() * max(0, len(parts) - 1)
            room = sum(_hint(w) + inner.spacing() for w in inside)
            widths_by_widget[widget], small[widget] = whole, whole - room
    def shown_widths(plan):
        folded = {groups[role] for role in plan}
        shown = [widget for widget in order if widget not in folded or widget in small]
        return shown, [(small if widget in folded else widths_by_widget)[widget] for widget in shown]

    def rows(plan):
        count, used = 1, None
        for width in shown_widths(plan)[1]:
            if used is not None and used + spacing + width > area.width():
                count, used = count + 1, None
            used = width if used is None else used + spacing + width
        return count

    fitting = None
    for plan in plans:
        if "layers" in plan and fitting is not None:
            return fitting              # 「图层」 folds for room, never only to centre the transport
        shown, widths = shown_widths(plan)
        if centre_widget not in shown:
            if sum(widths) + spacing * max(0, len(widths) - 1) <= area.width():
                return set(plan)
            continue
        position = shown.index(centre_widget)
        left, middle, right = widths[:position], widths[position], widths[position + 1:]
        lowest = area.x() + sum(left) + spacing * len(left)
        highest = area.x() + area.width() - sum(right) - spacing * len(right) - middle
        if lowest > highest:
            continue
        target = _target_x(layout, area, middle)
        if lowest - 2 <= target <= highest + 2:
            return set(plan)
        if fitting is None:
            fitting = set(plan)
    if fitting is not None:
        return fitting
    # Nothing fits one row: the flow wraps anyway. 「图层」 keeps its buttons
    # then, unless they need a row of their own (2026-12-14).
    deepest = plans[-1]
    kept = tuple(role for role in deepest if role != "layers")
    return set(kept) if kept != deepest and rows(kept) <= rows(deepest) else set(deepest)


class _AnchorWatch(QObject):
    """Re-place the bar when the target widget (or an ancestor) moves."""

    def __init__(self, bar, watched):
        super().__init__(bar)
        self._bar = bar
        # An owned timer dies with the bar. QTimer.singleShot(0, bound method)
        # outlived deleted pages and hung test_p25_3b (r5, 2026-10-21); it
        # also added a 0 ms task that test_p62_media_ingest counts.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._apply)
        for widget in watched:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            if not self._timer.isActive():
                self._timer.start()
        return False

    def _apply(self):
        self._bar.refit()
        layout = self._bar.layout()
        if layout is not None:
            layout.invalidate()


def centre_on(page, widget):
    """Aim the transport at ``widget``'s horizontal centre (the video)."""
    bar = getattr(page, "_timeline_command_bar", None)
    flow = getattr(page, "_timeline_command_layout", None)
    if bar is None or not isinstance(flow, CommandFlowLayout) or widget is None:
        return

    def anchor():
        window = bar.window()
        if not widget.isVisible() or widget.window() is not window:
            return None
        left = widget.mapTo(window, widget.rect().topLeft()).x()
        return left + widget.width() / 2 - bar.mapTo(window, bar.rect().topLeft()).x()

    flow.center_anchor = anchor
    watched, current = [], widget
    while current is not None and current is not bar.window():
        watched.append(current)
        current = current.parentWidget()
    page._timeline_anchor_watch = _AnchorWatch(bar, watched)
    bar.refit()


def install_command_groups(page, parent_layout, old_layout, transport_start, view_start,
                           *, diagnostics_start=None, toggles_start=None, refine_start=None, output_start=None,
                           fold=(), navigation_start=None, cue_start=None, layers_start=None, shrink=None, gap=16,
                           boundaries=None):
    """Keep functional groups intact, with the project range in its own row. ``shrink``: {role: the widgets of it
    that go when it folds}; without an entry a folded group goes as a whole. ``gap``: between the groups.
    ``boundaries``: {first widget of a group: its role}, used as given instead of the named starts."""
    named = boundaries
    bar = CommandBar()
    bar.setObjectName("studioTimelineCommandBar")
    policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    policy.setHeightForWidth(True)
    bar.setSizePolicy(policy)
    flow = CommandFlowLayout(bar)
    flow.setSpacing(gap)
    boundaries = {transport_start: "transport", view_start: "view"}
    if diagnostics_start is not None:
        boundaries = {transport_start: "transport", diagnostics_start: "view"}
    if navigation_start is not None:
        boundaries[navigation_start] = "navigation"
    if layers_start is not None:
        boundaries[layers_start] = "layers"
    if cue_start is not None:
        # The 当前字幕 pill between the editing tools and the transport.
        boundaries[cue_start] = "cue"
    if toggles_start is not None:
        boundaries[toggles_start] = "display"
    if refine_start is not None:
        boundaries[refine_start] = "refine"
    if output_start is not None:
        # Save frame / cover / timeline options (2026-10-09, M16).
        boundaries[output_start] = "output"
    if named is not None:
        boundaries = dict(named)
    groups, group_items, names = [], [], []
    current, name = [], "editing"
    while old_layout.count():
        item = old_layout.takeAt(0)
        widget = item.widget()
        if widget in boundaries and current:
            group_items.append(current)
            names.append(name)
            current, name = [], boundaries[widget]
        if widget is not None:
            if not widget.isHidden():
                current.append(item)
        elif item.spacerItem() is not None:
            # Keep fixed label spacing. Original expanding spacers separate
            # groups rather than taking space away from their controls.
            if not item.expandingDirections() & Qt.Orientation.Horizontal:
                current.append(item)
    if current:
        group_items.append(current)
        names.append(name)
    group_widgets = []
    for index, items in enumerate(group_items):
        group = QWidget(bar)
        group.setObjectName("timelineCommandGroup" + str(index))
        group.setProperty("commandGroup", names[index])
        inner = QHBoxLayout(group)
        # Same vertical inset for every group keeps one shared top edge.
        inner.setContentsMargins(0, 3, 0, 3)
        # Text chips need air between them; icon-only switches (2026-10-21) do not.
        icon_only = all(item.widget() is None or item.widget().property("iconOnly") for item in items)
        inner.setSpacing(12 if names[index] == "display" and not icon_only else 6)
        if names[index] == "transport":
            # The transport reads as one centred pill (2026-10-08).
            group.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            # 6 px above and below the 32 px play circle (was 3 around 34):
            # the controls no longer touch the pill's edge (2026-10-14).
            inner.setContentsMargins(12, 6, 12, 6)
            flow.center_index = index
        elif names[index] in PILL_GROUPS:
            # 2026-10-30 (user, draft B): the other groups are pills like the transport.
            group.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            inner.setContentsMargins(4, 3, 4, 3)
            if names[index] != "display" or icon_only:
                inner.setSpacing(2)
        widgets = []
        for item in items:
            widget = item.widget()
            if widget is not None:
                inner.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
                widgets.append(widget)
            else:
                inner.addItem(item)
        groups.append(widgets)
        group._shrinks = [widget for widget in (shrink or {}).get(names[index], ()) if widget in widgets]
        group_widgets.append(group)
        flow.addWidget(group)
    bar._fold_groups = {names[index]: group for index, group in enumerate(group_widgets)
                        if names[index] in FOLD_ORDER and names[index] in fold}
    parent_layout.removeItem(old_layout)
    old_layout.deleteLater()
    parent_layout.insertWidget(0, bar)
    # The timeline host has an older explicit minimum. DefaultConstraint keeps
    # that value even when wrapped commands require another row. Let Qt derive
    # the host minimum from its actual children and propagate it to QSplitter.
    parent_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    page._timeline_command_bar = bar
    page._timeline_command_groups = groups
    page._timeline_group_widgets = group_widgets
    page._timeline_command_layout = flow


def toolbar_geometry_snapshot(page):
    """Read actual geometry and style identity for normal-entry UI audits."""
    bar = page._timeline_command_bar

    def record(widget):
        origin = widget.mapTo(bar, widget.rect().topLeft())
        font = widget.font()
        return dict(name=widget.objectName(), text=widget.text() if hasattr(widget, "text") else "",
                    tooltip=widget.toolTip(), visible=widget.isVisible(),
                    rect=[origin.x(), origin.y(), widget.width(), widget.height()],
                    hint=[widget.sizeHint().width(), widget.sizeHint().height()],
                    minimum=[widget.minimumSizeHint().width(), widget.minimumSizeHint().height()],
                    font=dict(family=font.family(), pixels=font.pixelSize(), points=font.pointSizeF(), weight=font.weight()),
                    local_style_sha256=hashlib.sha256(widget.styleSheet().encode()).hexdigest())

    groups = getattr(page, "_timeline_group_widgets", [])
    result = dict(width=bar.width(), height=bar.height(), dpr=bar.devicePixelRatioF(),
                  page_style_sha256=hashlib.sha256(page.styleSheet().encode()).hexdigest(),
                  groups=[dict(role=group.property("commandGroup"), **record(group),
                               controls=[record(widget) for widget in widgets])
                          for group, widgets in zip(groups, page._timeline_command_groups)])
    range_bar = getattr(page, "project_range_bar", None)
    if range_bar is not None:
        result["range_bar"] = record(range_bar)
        result["range_controls"] = [record(widget) for widget in range_bar.findChildren(QWidget)
                                    if widget.isVisible() and widget.parentWidget() is range_bar]
    return result
