"""Complete window-owned Qt sheets, with native cascade and local overrides.

Never split or rewrite QSS selectors. Comments, parent surfaces, pseudo
states, local declarations and late children retain Qt's native semantics.
The small shell is only the construction placeholder used by existing pages.
"""
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QWidget


class _ScopeStyleChanges(QObject):
    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.StyleChange and not widget.__dict__.get('_theme_scope_busy'):
            widget.__dict__.pop('_theme_component_key',None)
        return False

SHELL_QSS = '''QWidget { color: palette(window-text); }
QFrame#contextPanel, QFrame#cueListPanel, QFrame#studioToolbar,
QFrame#studioFooter, QFrame#appHeader {background: palette(button);}
QStackedWidget, QSplitter {background: transparent;}
'''


_MANAGED_NAMES = frozenset({'subtitleStudio', 'applicationSettings'})
_TYPE_HAS_BUILT_PAGE: dict = {}


def managed_window(root):
    # Called for every ancestor of every shown widget (a page switch shows
    # hundreds). A missing attribute on a Qt instance costs ~4 us, so look at
    # the class once per type and at the instance dict, never hasattr first.
    if root.objectName() in _MANAGED_NAMES:
        return True
    kind = type(root)
    has_page = _TYPE_HAS_BUILT_PAGE.get(kind)
    if has_page is None:
        has_page = _TYPE_HAS_BUILT_PAGE[kind] = hasattr(kind, 'built_page')
    if not has_page and 'built_page' not in getattr(root, '__dict__', ()):
        return False
    return hasattr(root, 'built_page') and hasattr(root, 'pages')


def prepare(root):
    """The complete sheet belongs to the window/page, never its descendants."""
    if not root.__dict__.get('_scope_style_watcher'):
        root._scope_style_watcher = _ScopeStyleChanges(root)
        root.installEventFilter(root._scope_style_watcher)
    root._theme_scope_owner = True
    root._theme_component_scope = True
    root.setAutoFillBackground(True)
    return [root]


def apply_scope(widget):
    from shiboken6 import isValid
    if not isValid(widget) or widget.__dict__.get('_theme_scope_busy', False):
        return
    if _covered_by_studio(widget):
        widget._theme_full_sheet_pending = True
        return
    from .theme_manager import theme_decorated, theme_definition, theme_key
    from ..app import ui_zoom
    app = QApplication.instance()
    key = (getattr(app, '_applied_theme_key', None), theme_decorated(), ui_zoom.zoom_percent())
    if (widget.__dict__.get('_theme_component_key') == key
            and (widget.__dict__.get('_scope_style_watcher') or widget.styleSheet() == widget.__dict__.get('_theme_component_sheet'))):
        return
    widget._theme_scope_busy = True
    try:
        if '_native_style' in app.__dict__:
            # Only the bootstrap placeholder belongs to the application.
            if widget.styleSheet() == SHELL_QSS:
                widget.setStyleSheet('')
            app._native_style.bind_scope(widget)
        elif widget.objectName() == 'subtitleStudio':
            from .studio_theme import build_studio_qss
            # Studio already owns a complete unscaled sheet. Do not apply it
            # and then prepend the same window rules for a second native
            # polish when Home is zoomed. One owner, one native style pass.
            sheet = getattr(app, '_theme_window_qss', '') + build_studio_qss(theme_definition(theme_key()))
            if widget.styleSheet() != sheet:
                widget.setStyleSheet(sheet)
            widget.setProperty('_uiZoomStudioBase', sheet)
            widget.setProperty('_uiZoomStudioLast', sheet)
        else:
            ui_zoom.set_sheet(widget, getattr(app, '_theme_window_qss', ''))
        widget._theme_component_sheet = widget.styleSheet()
        widget._theme_component_key = key
    finally:
        widget._theme_scope_busy = False


def _covered_by_studio(root):
    # Studio owns a complete sheet itself. While it fills the main stack,
    # updating the hidden Home owner's sheet would style Studio twice. Keep
    # Home's update pending until its subtree is shown again.
    if hasattr(root, 'built_page') and hasattr(root, 'pages'):
        studio = root.built_page('studio')
        if studio is not None and root.pages.currentWidget() is studio and studio.isVisible():
            return True
    return False


def refresh(root):
    from .theme_updates import dispatch
    if _covered_by_studio(root):
        root._theme_full_sheet_pending = True
        return
    root._theme_full_sheet_pending = False
    prepare(root)
    dispatch(lambda: apply_scope(root))


def prepare_steps(root, *, branch=None, all_branches=False, language=None, deferred_layout=None):
    """Polish, localize and warm each mounted branch once, in leaf-first order."""
    from itertools import chain
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtGui import QAction
    from shiboken6 import isValid
    from .gui_slices import GuiSlice
    from .theme_manager import theme_key
    from ..i18n import current_language
    budget = GuiSlice()
    prepare(root)
    apply_scope(root)
    yield from budget.checkpoint()
    target = branch if branch is not None else root
    epoch = (root.font().key(), root.logicalDpiX(), root.devicePixelRatioF(), theme_key(),
             language or current_language(), root.width(), root.__dict__.get("_theme_component_key"))
    watcher = root.__dict__.get("_layout_warm_owner")
    if watcher is None:
        changes = {QEvent.Type.LayoutRequest, QEvent.Type.FontChange, QEvent.Type.StyleChange,
                   QEvent.Type.LanguageChange, QEvent.Type.ChildAdded, QEvent.Type.ChildRemoved}
        class LayoutChanges(QObject):
            def eventFilter(self, obj, event):
                if event.type() in changes:
                    obj.__dict__.pop("_layout_measure_epoch", None)
                return False
        watcher = root._layout_warm_owner = LayoutChanges(root)

    def nodes():
        children = target.findChildren(QWidget)
        for widget in chain(reversed(children), (target,)):
            # Every turn of this loop can follow a yield to the event loop: the
            # branch, a child or the deferred page may have been deleted meanwhile.
            if not isValid(root) or not isValid(target):
                return
            if not isValid(widget):
                continue
            deferred = deferred_layout if deferred_layout is not None and isValid(deferred_layout) else None
            warm = deferred is None or not (widget is deferred or deferred.isAncestorOf(widget))
            if warm and not widget.testAttribute(Qt.WidgetAttribute.WA_WState_Polished):
                widget.ensurePolished()
            # Localization runs at the yield, before the owning layout is measured.
            yield widget
            if not warm or not isValid(widget) or widget.layout() is None:
                continue
            key = (epoch, widget.width(), widget.font().key())
            if widget.__dict__.get("_layout_measure_epoch") == key:
                continue
            if widget.__dict__.get("_layout_measure_watcher") is not watcher:
                widget.installEventFilter(watcher)
                widget._layout_measure_watcher = watcher
            widget.sizeHint()
            widget.minimumSizeHint()
            widget._layout_measure_epoch = key

    if language:
        from ..i18n_widgets import apply_steps
        yield from apply_steps(target, language, nodes=chain(nodes(),target.findChildren(QAction)))
    else:
        for widget in nodes():
            yield from budget.checkpoint()


def shown(widget):
    deferred=widget.__dict__.pop('_deferred_page_zoom',None)
    if deferred is not None:
        from ..app.ui_zoom import apply_to
        apply_to(widget,deferred,defer_pages=True)
    if managed_window(widget):
        refresh(widget)
        return
    node = widget.parentWidget()
    while node is not None:
        if managed_window(node):
            if node.__dict__.get('_theme_full_sheet_pending', False):
                refresh(node)
            return
        node = node.parentWidget()
    # Qt styles inserted and newly shown children without replacing local QSS.
