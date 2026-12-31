"""新手教学: where each step is done in the workbench, and the few things 兔白 does by herself (2026-12-21).

``PLACES`` brings the place of a step on screen and names the control to ring; it changes nothing in the project.
``DEEDS`` are the buttons of a finding (``film_facts.Thing``): each change is one step of the undo list, and each
one acts on the project open in the workbench, never on a file.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QTimer

from ..i18n import tr

# Colours for a second, third and fourth voice: bright, and far apart from each other on any picture.
VOICE_COLOURS = ('#FFE066', '#7FE3FF', '#FFA8D0', '#B6F09C')


def _shown(widget) -> bool:
    try:
        return widget is not None and widget.isVisible()
    except RuntimeError:                       # the workbench was rebuilt
        return False


# ---------------------------------------------------------------- the control to ring
def _button(*names) -> Callable:
    """The first of these buttons of the workbench that is on screen; in a narrow window 「更多」 holds them."""
    def find(page):
        for name in (*names, 'workspace_more_button'):
            widget = getattr(page, name, None)
            if _shown(widget):
                return widget, None
        return None
    return find


def _tab(index: Callable) -> Callable:
    def find(page):
        bar = page.source_tabs.tabBar()
        return (bar, bar.tabRect(index(page))) if _shown(bar) else None
    return find


def _clip_tab(name: str) -> Callable:
    def find(page):
        widget = getattr(getattr(page, 'highlight_panel', None), name, None)
        return (widget, None) if _shown(widget) else None
    return find


# ---------------------------------------------------------------- bringing a place on screen
def _captions(page) -> None:
    page._set_major_panel_visible('cue_list', True)
    page.source_tabs.setCurrentIndex(0)


def _names(page) -> None:
    page._set_major_panel_visible('cue_list', True)
    page.source_tabs.setCurrentIndex(page.finish_checklist_tab_index)


def _clips(tool: str) -> Callable:
    def show(page):
        page._open_clip_assistant()
        page.highlight_panel.set_tool(tool)
    return show


def _look(page) -> None:
    """The style page with a caption of the second voice chosen: 「应用到」 then means that person."""
    from ..studio.tool_panel_pages import show_tool_panel
    from .film_facts import read_page
    facts = read_page(page, terms=[])
    speakers = facts.speakers if facts is not None else []
    if len(speakers) > 1 and not any(row.id == page.selected_cue_id and row.speaker == speakers[1] for row in facts.rows):
        go_to_row(page, next(row.id for row in facts.rows if row.speaker == speakers[1]))
    show_tool_panel(page, 'style')


def _motion(page) -> None:
    from ..studio.tool_panel_pages import show_tool_panel
    show_tool_panel(page, 'motion')
    page.motion_page.show_segment(0)


def _sections(page) -> None:
    from ..studio.palette_places import _video_card
    _video_card(page, lambda page: getattr(page, 'chapter_bar_card', None))


@dataclass(frozen=True)
class Spot:
    target: Callable                 # page -> (widget, rect or None) or None
    show: Callable | None = None


def _last_tab(page) -> int:
    return page.finish_checklist_tab_index


PLACES: dict[str, Spot] = {
    'captions': Spot(_button('cue_ai_button'), _captions),
    'names': Spot(_tab(_last_tab), _names),
    'terms': Spot(_tab(_last_tab), _names),
    'pairs': Spot(_tab(_last_tab), _names),
    'colours': Spot(_button('style_scope'), _look),
    'big': Spot(_button('new_text_button', 'new_layer_button')),
    'people': Spot(_button('speaker_manager_button')),
    'highlights': Spot(_clip_tab('clips_tab_button'), _clips('clips')),
    'trim': Spot(_clip_tab('rough_tab_button'), _clips('rough')),
    'pauses': Spot(_clip_tab('rough_tab_button'), _clips('pauses')),
    'hop': Spot(_button('motion_scope'), _motion),
    'karaoke': Spot(_button('motion_scope'), _motion),
    'duck': Spot(_button('audio_process_button')),
    'stems': Spot(_button('audio_process_button')),
    'sections': Spot(_button('chapter_bar_edit_button'), _sections),
    'translate': Spot(_button('cue_ai_button'), _captions),
    'lyrics': Spot(_button('cue_ai_button'), _captions),
    'redo': Spot(_tab(lambda _page: 0), _captions),
    'cover': Spot(_button('capture_menu_button', 'picture_fold_button', 'picture_more_button', 'cue_more_button')),
    'tall': Spot(_button('studio_render_button')),
    'export': Spot(_button('studio_render_button')),
}


def show_place(page, step: str) -> None:
    spot = PLACES.get(step)
    if spot is not None and spot.show is not None:
        spot.show(page)


def target_of(page, step: str):
    """(widget, rect inside it or None) to ring now, or None."""
    spot = PLACES.get(step)
    try:
        return spot.target(page) if spot is not None else None
    except (AttributeError, RuntimeError):
        return None


# ---------------------------------------------------------------- what the buttons do
def go_to_row(page, cue_id: str) -> None:
    """This caption is chosen and the picture stands at its start."""
    from ..projects.document_read import read_cue_by_id
    try:
        cue = read_cue_by_id(page.project, str(cue_id))
    except (AttributeError, KeyError, StopIteration, ValueError):       # deleted since the film was read
        return
    page._go_to_listed_cue(cue)


def _fix_name(page, thing) -> None:
    from ..studio.studio_finish_flow import locked_note, refresh_finish_checklist, replace_all_and_add_term
    wrong, right = thing.swap
    count = replace_all_and_add_term(page, wrong, right)
    refresh_finish_checklist(page)
    kept = locked_note(page, wrong)
    if count or not kept:
        kept = ' · '.join(filter(None, (tr('改好 {count} 处「{right}」了，不对的话按 Ctrl+Z', count=count, right=right), kept)))
    page._show_studio_hint(kept)


def _review(page, _thing) -> None:
    _captions(page)
    page._set_review_mode(True)


def far_enough(one: str, other: str) -> bool:
    """Two caption colours nobody mixes up at a glance."""
    def parts(colour):
        text = str(colour or '#ffffff').lstrip('#')[:6].ljust(6, 'f')
        return [int(text[at:at + 2], 16) for at in (0, 2, 4)]
    try:
        return sum(abs(a - b) for a, b in zip(parts(one), parts(other))) >= 120
    except ValueError:
        return True


def voice_colours(looks) -> list[str]:
    """A colour per voice, the busiest first: who already stands apart keeps the colour they have."""
    taken: list[str] = []
    for look in looks:
        colour = look or '#ffffff'
        if any(not far_enough(colour, other) for other in taken):
            colour = next((item for item in VOICE_COLOURS if all(far_enough(item, other) for other in taken)), colour)
        taken.append(colour)
    return taken


def _split_colours(page, _thing) -> None:
    from ..caption_style.style_field_patch import style_fields_command
    from .film_facts import read_page
    facts = read_page(page, terms=[])
    if facts is None:
        return
    speakers = facts.speakers[:4]
    looks = [facts.look(key) for key in speakers]
    changes = [(key, colour) for key, look, colour in zip(speakers, looks, voice_colours(looks)) if colour != (look or '#ffffff')]
    if not changes:
        return
    from ..studio.rehearsal import one_step
    with one_step(page.undo_stack, page.project, str(tr('按说话人分开颜色'))) as step:
        for speaker, colour in changes:
            ids = {row.id for row in facts.rows if row.speaker == speaker}
            command = style_fields_command(step.project, ids, {'primary_color': colour}, changed=page._changed)
            if command is not None:
                step.push(command)
    names = '、'.join(facts.names.get(key, key) for key, _colour in changes)
    page._show_studio_hint(tr('{names}的字换了颜色，不喜欢就按 Ctrl+Z', names=names))


def _big_words(page, thing) -> None:
    """A text layer over the loudest line, its words already in it: only the place is left to choose."""
    from ..studio.timeline_new_layer import make
    row = thing.rows[0]
    go_to_row(page, row.id)

    def place():
        make(page, 'text')
        card = getattr(page, 'text_card', None)
        if card is not None and getattr(card.editor, 'active', False):
            card.type_text(row.text)
            page._show_studio_hint(tr('大字放好了，拖到喜欢的地方；右边能换字体和颜色'))
    QTimer.singleShot(0, page, place)              # the playhead stands on the line first


def _later(name: str, **how) -> Callable:
    """A window that keeps the call until it is closed opens from the event loop."""
    return lambda page, _thing: QTimer.singleShot(0, page, lambda: getattr(page, name)(**how))


def _place(key: str) -> Callable:
    def run(page, _thing):
        from ..studio.palette_places import PLACES as OPEN
        place = next(item for item in OPEN if item.id == key)
        QTimer.singleShot(0, page, lambda: place.open(page))
    return run


def _chapters(page, _thing) -> None:
    from ..studio.chapter_wizard import open_chapter_wizard
    QTimer.singleShot(0, page, lambda: open_chapter_wizard(page))


DEEDS: dict[str, Callable] = {
    'wrong': _fix_name,
    'doubtful': _review,
    'nameless': _later('_open_speaker_manager'),
    'colours': _split_colours,
    'loud': _big_words,
    'gaps': lambda page, _thing: _clips('pauses')(page),
    'music': _place('ducking'),
    'sections': _chapters,
    'untranslated': _later('_open_translation_dialog', scope='pending'),
    'library': lambda page, _thing: _names(page),
}


def do_thing(page, thing) -> None:
    DEEDS[thing.key.partition(':')[0]](page, thing)


__all__ = ['DEEDS', 'PLACES', 'Spot', 'do_thing', 'far_enough', 'go_to_row', 'show_place', 'target_of', 'voice_colours']
