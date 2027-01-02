"""Panels let go of a project when the page moves to another one.

Several panels remember which project they last showed or have a refresh waiting for,
and look at it again only when they are used next. Until then the closed project stayed
in memory, with all its captions: opening a second long project kept two of them, and
every full garbage collection went through both.
"""

# What a panel "last showed" once that project is gone. Not None: a panel compares it
# with the current project, and None would read as "already shown" while no project is open.
CLOSED = type('ClosedProject', (), {'__slots__': (), '__repr__': lambda self: 'a closed project'})()

# Marks that name the project by its address, which a later project can get once this one is gone.
_BY_ADDRESS = ('_media_graph_refreshed', '_last_autosave_view', '_pending_selection_overlay',
               '_inserted_selection_target', '_subtitle_visibility_ass_pending')

_LAST_SHOWN = ('_canvas_background_project', '_chapter_bar_project', '_transition_defaults_project')


def let_go(page, project):
    """``project`` is no longer the page's project: nothing here may keep it, or act on it later."""
    kept = vars(page)
    for name in _LAST_SHOWN:
        if kept.get(name) is project:
            kept[name] = CLOSED
    for name in ('_presentation_scopes', *_BY_ADDRESS):
        kept.pop(name, None)
    panel = kept.get('caption_transform_panel')
    if panel is not None:
        panel.let_go()
    geometry = kept.get('_caption_layer_geometry')
    if geometry is not None:
        geometry.bind(None)
    if kept.get('_review_publish_project') is project:
        page._review_publish_timer.stop()
        page._review_publish_project = None
    request = getattr(getattr(page, 'undo_stack', None), 'drop_panel_request', None)
    if request is not None:
        request()
