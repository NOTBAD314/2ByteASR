"""How large the interface is shown, and a size at that zoom.

The lowest part of ``app/ui_zoom``: the pages of every package paint and lay out with ``px``, so it stands
below them. ``ui_zoom`` changes the zoom, applies it to widgets and keeps these names.
"""
from __future__ import annotations

SETTINGS_KEY = "ui/zoom_percent"
STEPS = (80, 90, 100, 110, 120, 135, 150, 175, 200)
DEFAULT_PERCENT = 100
_state = {"percent": None, "touched": False}
_TYPE_ATTRS: dict[tuple[type, str], bool] = {}


def _attr(widget, name):
    """``getattr(widget, name, None)`` without PySide's slow miss (2026-12-07).

    A missing attribute on a Qt wrapper also searches Qt properties and
    signals: about 5 us each. A zoom pass asked every widget three times and
    ``effective_factor`` asked every parent, 9,938 misses (57 ms) for one step
    on the model workshop page. Hooks assigned to one widget live in its
    ``__dict__``; methods are looked up once per class.
    """
    own = widget.__dict__
    if name in own:
        return own[name]
    return getattr(widget, name, None) if _class_has(widget, name) else None


def _class_has(widget, name) -> bool:
    key = (type(widget), name)
    found = _TYPE_ATTRS.get(key)
    if found is None:
        found = _TYPE_ATTRS[key] = hasattr(type(widget), name)
    return found


def _settings():
    from PySide6.QtCore import QSettings
    return QSettings("2ByteASR", "2ByteASR")


def zoom_percent() -> int:
    if _state["percent"] is None:
        try:
            value = int(float(_settings().value(SETTINGS_KEY, DEFAULT_PERCENT) or DEFAULT_PERCENT))
        except (TypeError, ValueError):
            value = DEFAULT_PERCENT
        _state["percent"] = min(STEPS[-1], max(STEPS[0], value))
    return _state["percent"]


def zoom_factor() -> float:
    return zoom_percent() / 100.0


def _scope_factor(widget, factor):
    hook=_attr(widget,'ui_zoom_factor')
    return max(.5,min(4.,float(hook(factor)))) if callable(hook) else factor


def effective_factor(widget=None) -> float:
    """A page may raise its reading size; independent windows keep user zoom."""
    factor=zoom_factor()
    current=widget
    while current is not None:
        if callable(_attr(current,'ui_zoom_factor')):
            return _scope_factor(current,factor)
        if current.isWindow():break
        current=current.parentWidget()
    return factor


def px(value: float, widget=None) -> int:
    """``value`` logical pixels at the current zoom (never below 1)."""
    return max(1, round(float(value) * effective_factor(widget)))


def logical(value: float, widget=None) -> int:
    """A measured size in 100% pixels. Responsive breakpoints compare this,
    so a zoomed page picks the layout of a correspondingly smaller window
    (as a browser's zoom narrows the page) instead of overflowing."""
    return round(float(value) / effective_factor(widget))
