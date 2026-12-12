"""Looks the studio makes for itself: a chosen look with the pinned tools of the current one kept, and the current
look with a tool as adding it gives it (its preview on the large picture).

Plain ``looksV1`` values in and out (see ``looks_engine.look_spec``); nothing here draws or touches a project.
"""
from __future__ import annotations

from copy import deepcopy

from .looks_engine import look_spec


def _spec(raw):
    return look_spec(deepcopy(raw)) if raw else look_spec(None)


def _switched_on(values):
    return {key: value for key, value in values.items() if key != 'on'}


def pinned_into(chosen, current, pinned):
    """``chosen`` (a look or None) with the ``pinned`` tools of ``current`` kept as they are; None for no look at all."""
    kept = {}
    if current and pinned:
        own = _spec(current)['tools']
        kept = {tool: deepcopy(own[tool]) for tool in pinned if tool in own}
    if not chosen and not kept:
        return None
    base = _spec(chosen)
    return look_spec(dict(base, tools={**base['tools'], **kept}))


def with_tool(spec, tool):
    """``spec`` with ``tool`` as adding it gives it (its defaults), or switched on when it is there already."""
    changed = _spec(spec)
    changed['tools'][tool] = _switched_on(changed['tools'].get(tool, {}))
    return look_spec(changed)
