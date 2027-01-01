"""Shared rules for the find and proofreading replacement controls."""
from ..subtitle_rules.subtitle_translation import clean_translation


def replacement_locks(project, page):
    """Resolve the current track and cue locks once for a batch."""
    if project is None:
        return lambda target: False
    from ..timeline.caption_locks import locked_ids
    ids = locked_ids(project, page)
    from ..timeline.studio_caption_timeline import locked_caption_speakers
    tracks = locked_caption_speakers(project, page)
    translations = 'translation' in tracks

    def blocked(target):
        return target.cue_id in ids or (translations and target.layer == 'translation')

    return blocked


def stored_replacement(target, text):
    """Only translation records are trimmed by the writer. Keep explicit clears."""
    return clean_translation(text) if target.storage == 'translation' else text
