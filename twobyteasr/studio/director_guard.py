"""Recheck all active text editors before adopting a delayed suggestion."""


def editor_idle(page):
    project = getattr(page, "project", None)
    inline = getattr(getattr(page, "timeline", None), "_inline_editor", None)
    translation = getattr(page, "translation_text", None)
    return not (
        project is None or getattr(page, "_close_requested", False)
        or getattr(page, "_caption_draft", None) is not None
        or getattr(page, "_caption_split_session", None) is not None
        or getattr(translation, "dirty", False) or getattr(translation, "composing", False)
        or getattr(getattr(page, "_list_inline_editor", None), "is_open", False)
        or inline is not None and inline.isVisible()
        or getattr(page, "_studio_ime_composing", False)
        or getattr(project, "_caption_preview_active", False)
    )


def generation(page):
    return getattr(getattr(page, "session", None), "generation", None)
