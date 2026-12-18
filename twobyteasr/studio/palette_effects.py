"""Effects in 万能秒搜 and in the 动效 page's text view: what is selected, what fits it, putting it on (2026-12-16).

Nothing here has an edit path of its own: caption motions go through the 动效 page's inspector (its 应用到 and 语言
settings count), picture effects and transitions through ``effects_library_ui``. Every ``put`` is one undo step;
``apply`` (the search's) then opens the 动效 page on what was put on.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from uuid import uuid4

from PySide6.QtCore import QPoint, QRect

from ..caption_style.motion_catalog import CATEGORIES
from ..caption_style.motion_inspector_ui import CATEGORY, CHOICES, HINTS, STAGE_TITLES, STAGES
from ..i18n import tr
from ..playback.video_effects_catalog import CATALOG
from .palette_aliases import aliases
from .palette_match import Hit

MOTION, EFFECT, TRANSITION = KINDS = ('字幕动效', '画面效果', '过渡')
FITS = {'caption': MOTION, 'clip': EFFECT, 'cut': TRANSITION}
RECENT_FILE, RECENT_KEPT = 'palette-recent.json', 30
# Shown before anything is typed, after the recent and the starred ones.
USUAL = {'caption': ('motion:entry:soft_fade', 'motion:entry:char_pop', 'motion:entry:typewriter', 'motion:words:karaoke_wipe',
                     'motion:loop:loop_breathe', 'motion:exit:soft_fade'),
         'clip': ('effect:gaussian_blur', 'effect:glow_pro', 'effect:impact_shake', 'effect:slow_zoom', 'effect:vignette',
                  'effect:vhs'),
         'cut': ('transition:impact_dissolve', 'transition:dip_black', 'transition:impact_flash', 'transition:impact_push',
                 'transition:impact_zoom', 'transition:impact_glitch')}


# ------------------------------------------------------------------ what is selected

@dataclass(frozen=True)
class Picked:
    """``what``: 'caption', 'clip', 'cut' or '' (nothing the user chose); ``rect``: where it is, on the screen."""
    what: str = ''
    count: int = 0
    rect: QRect | None = None


def _clips(page):
    """(track, clip) of every selected video clip."""
    timeline = page.timeline
    chosen = set(timeline.selected_segment_ids) | {timeline.selected_video_clip_id} - {''}
    return [(track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id in chosen]


def _cut(page):
    """The cut point the user clicked: a transition already there, or the edge two clips share."""
    from .effects_library_ui import Target
    timeline, project = page.timeline, page.project
    if timeline.selected_transition_id:
        from ..timeline.studio_transitions import KEY
        row = next((row for row in project.studio_state.get(KEY, []) if row['id'] == timeline.selected_transition_id
                    and row.get('media') == 'video' and row.get('edge') == 'seam'), None)
        if row:
            return Target(row['track_id'], row['left_clip_id'], row['right_clip_id'])
    edge = timeline.selected_clip_edge
    if edge and edge[0] == 'video':
        _media, track_id, clip_id, end = edge
        clips = sorted(next((track.clips for track in project.video_tracks if track.id == track_id), ()),
                       key=lambda clip: clip.timeline_in_ms)
        for left, right in zip(clips, clips[1:]):
            if left.timeline_out_ms == right.timeline_in_ms and clip_id == (left.id if end == 'out' else right.id):
                return Target(track_id, left.id, right.id)
    return None


def _captions(page):
    """Captions the user chose. The one the playhead passes is selected too, but nobody asked for it."""
    return list(page.selected_cue_ids()) if getattr(page, '_manual_selection_hold', False) and page.selected_cue_id else []


def picked(page) -> Picked:
    if getattr(page, 'project', None) is None:
        return Picked()
    timeline = page.timeline
    cut = _cut(page)
    if cut is not None:
        left = next((clip for track in page.project.video_tracks if track.id == cut.track
                     for clip in track.clips if clip.id == cut.clip), None)
        row = timeline._media_clip_rect('video', cut.track, cut.clip) if left is not None else None
        if row is not None:
            x = timeline._time_to_x(left.timeline_out_ms)
            row.setLeft(x - 8)
            row.setRight(x + 8)
        return Picked('cut', 1, _on_screen(timeline, row))
    clips = _clips(page)
    if clips:
        main = next((pair for pair in clips if pair[1].id == timeline.selected_video_clip_id), clips[0])
        return Picked('clip', len(clips), _on_screen(timeline, timeline._media_clip_rect('video', main[0].id, main[1].id)))
    captions = _captions(page)
    if captions:
        return Picked('caption', len(captions), _on_screen(timeline, timeline._active_cue_rect(page.selected_cue_id)))
    return Picked()


def _on_screen(timeline, rect):
    """``rect`` of the timeline as it is seen, in screen coordinates; None when it cannot be seen."""
    if rect is None or not timeline.isVisible():
        return None
    seen = rect.toAlignedRect().intersected(timeline.rect())
    if seen.width() < 1 or seen.height() < 1:
        return None
    return seen.translated(timeline.mapToGlobal(QPoint(0, 0)))


def anchor(page, pick, width=0) -> tuple[QRect, int]:
    # Only the timeline can anchor an edit. The transport overlay is a
    # child widget and can obscure QWidget.visibleRegion() on Windows.
    timeline = getattr(page, 'timeline', None)
    if timeline is not None and timeline.isVisible():
        visible = timeline.rect().intersected(timeline.visibleRegion().boundingRect())
        if visible.isEmpty():
            visible = timeline.rect()
        visible.setLeft(max(visible.left(), timeline.TRACK_HEADER_WIDTH))
        visible.setTop(max(visible.top(), timeline.RULER_HEIGHT))
        tracks = visible.translated(timeline.mapToGlobal(QPoint()))
        if not tracks.isEmpty():
            rect = pick.rect
            # Audio-only selections anchor the general command list, without
            # pretending that the selected sound accepts picture effects.
            if not pick.what and timeline.selected_audio_clip_ids and timeline.project:
                rect = next((_on_screen(timeline, timeline._media_clip_rect('audio', t.id, c.id))
                             for t in timeline.project.audio_tracks for c in t.clips
                             if c.id in timeline.selected_audio_clip_ids), None)
            if rect is not None and tracks.width() >= width and tracks.intersects(rect):
                item = rect.intersected(tracks)
                center = item.center().x()
                if tracks.left() <= center - width // 2 and center + width // 2 <= tracks.right():
                    return item, center
            return tracks, tracks.center().x()
    shown = page.window().frameGeometry()
    return QRect(shown.center(), shown.center()), shown.center().x()


def label(pick) -> str:
    """The word on the small box that says what Enter acts on."""
    if pick.what == 'caption':
        return str(tr('{count} 条字幕', count=pick.count))
    if pick.what == 'clip':
        return str(tr('{count} 个片段', count=pick.count))
    return str(tr('剪接点')) if pick.what == 'cut' else ''


# ------------------------------------------------------------------ the hits

def _names(title, target, *more):
    """Shown title and everything else it is found by: the Chinese name under another language, aliases."""
    shown = str(tr(title))
    return shown, tuple(dict.fromkeys(text for text in (title, *more, *aliases(target)) if text and text != shown))


def hits(page) -> list[Hit]:
    from ..caption_style.motion_card_prefs import card_key, prefs
    own = prefs()
    found = []

    def add(kind, target, title, key, *, loose=(), where='', detail=''):
        shown, others = _names(title, target, own.alias(key))
        found.append(Hit(kind, shown, detail or where, lambda: apply(page, target), others, ident=target, note=where,
                         loose=tuple(loose), check=lambda: refusal(page, target)))

    for stage in STAGES:
        families = dict(CATEGORIES[stage])
        for key, title in CHOICES[stage]:
            if key == 'none':
                continue
            hint = str(tr(HINTS.get((stage, key), '')))
            family = families.get(CATEGORY.get((stage, key)), '')
            add(MOTION, f'motion:{stage}:{key}', title, card_key('caption', stage, key), loose=(family, STAGE_TITLES[stage]),
                where=f'{tr(STAGE_TITLES[stage])} · {hint}' if hint else str(tr(STAGE_TITLES[stage])), detail=hint)
    for preset in CATALOG.values():
        add(EFFECT if preset.kind == 'effect' else TRANSITION, f'{preset.kind}:{preset.id}', preset.title,
            card_key(preset.kind, preset.id), loose=(*preset.tags, preset.category), where=str(tr(preset.category)))
    return found


# ------------------------------------------------------------------ putting one on

def refusal(page, target, cut=None) -> str:
    """Why ``target`` cannot be put on what is selected now, as what to select instead; '' when it can.

    ``cut``: the cut point a transition goes on, when the caller already works on one.
    """
    if page.project is None:
        return str(tr('请先打开字幕工程。'))
    family = target.partition(':')[0]
    if family == 'motion':
        captions = page.motion_inspector.workflow.targets()
        if not captions:
            return str(tr('字幕动效加在字幕上：先选中一条或几条字幕'))
        if not any(page.motion_inspector.workflow.supported(cue) for cue in captions):
            return str(tr('这条字幕用的是网页主题，动画由主题自带；换一个普通样式再加动效'))
        return ''
    if family == 'effect':
        clips = _clips(page)
        if not clips:
            return str(tr('画面效果加在画面上：先在时间轴上选中视频片段、图片或调整图层'))
        if any(track.locked or not track.enabled or not clip.enabled for track, clip in clips):
            return str(tr('选中的片段已锁定或停用，请先解锁或启用'))
        return ''
    cut = cut or _cut_target(page)
    if cut is None:
        return str(tr('过渡加在两段画面相接的地方：先点一下剪接点，或把播放头放到剪接点上'))
    track = next(track for track in page.project.video_tracks if track.id == cut.track)
    if track.locked or not track.enabled:
        return str(tr('选中的片段已锁定或停用，请先解锁或启用'))
    return ''


def _cut_target(page):
    from .effects_library_ui import selected_target
    cut = _cut(page)
    if cut is None:
        try:
            cut = selected_target(page, 'transition')
        except ValueError:
            return None
    return cut


def apply(page, target) -> str:
    """Put ``target`` on the selection and open it on the 动效 page; the reason when it cannot be done."""
    return put(page, target, then=lambda *where: _open(page, target, *where))


def put(page, target, values=None, *, cut=None, then=None) -> str:
    """Put ``target`` on the selection, with ``values`` of its own; the reason when it cannot be done.

    ``values``: a motion's 'strength', 'duration' (ms), 'direction', 'color'; an effect's parameters; a transition's
    parameters and 'duration'. ``then`` gets where a picture effect or transition went: its target and its id.
    """
    reason = refusal(page, target, cut)
    if not reason:
        family, _, key = target.partition(':')
        try:
            where = (_put_motion(page, key, values or {}) if family == 'motion' else
                     _put_look(page, CATALOG[key], dict(values or {}), cut))
        except ValueError as error:
            reason = str(tr(str(error)))
    if reason:
        page._show_studio_hint(reason)
        return reason
    remember(target)
    if then is not None:
        then(*where)
    if family != 'motion':                      # a motion's own hint says how many captions took it
        page._show_studio_hint(str(tr('已应用「{name}」，可撤销', name=tr(CATALOG[key].title))))
    return ''


def _open(page, target, *where):
    from .tool_panel_pages import show_effects_library, show_tool_panel
    family, _, key = target.partition(':')
    if page.motion_page.listing:
        show_tool_panel(page, 'motion')
        page.motion_page.text_view.reveal(target)
    elif family == 'motion':
        show_tool_panel(page, 'motion')
        page.motion_page.show_segment(0)
        page.motion_inspector.tabs.setCurrentIndex(STAGES.index(key.partition(':')[0]))
    else:
        show_effects_library(page, family).focus(*where)


def _put_motion(page, key, values):
    from ..caption_style.studio_style_controller import motion_refresh
    stage, _, name = key.partition(':')
    inspector, workflow = page.motion_inspector, page.motion_inspector.workflow
    # The edit is made of the controls: with the page out of sight they still hold an earlier caption's motion.
    motion_refresh(page).settle()
    if values:
        workflow.begin_gesture()
    try:
        inspector.choose(stage, name)
        for field, value in values.items():
            change_motion(page, stage, field, value)
    finally:
        if values:
            workflow.end_gesture()
    return ()


def change_motion(page, stage, field, value):
    """One value of the motion a stage already has, the same edit as on the card view's controls; 'type' 'none' ends it."""
    from ..caption_style.studio_style_controller import motion_refresh
    motion_refresh(page).settle()
    inspector = page.motion_inspector
    if field == 'type':
        inspector.choose(stage, value)
    elif field == 'strength':
        inspector.set_strength(value)
    elif field == 'duration':
        inspector.duration_control(stage).setValue(round(value))
    elif field == 'color':
        page._set_combo_data(page.motion_word_color, value)
    elif inspector.direction(stage) != value:
        inspector.directions[stage] = value
        inspector.workflow.motion_changed()


def chosen_clips(page):
    """(every selected clip, the one the panel follows) as targets; ([], None) without one."""
    from .effects_library_ui import Target
    clips = [Target(track.id, clip.id) for track, clip in _clips(page)]
    return clips, next((clip for clip in clips if clip.clip == page.timeline.selected_video_clip_id), clips[0] if clips else None)


def _put_look(page, preset, values, cut):
    from .effects_library_ui import apply_preset
    length = values.pop('duration', None) if preset.kind == 'transition' else None
    if preset.kind == 'transition':
        where = cut or _cut_target(page)
        return where, apply_preset(page, preset, where, values, length)
    clips, where = chosen_clips(page)
    return where, (apply_preset(page, preset, where, values) if len(clips) == 1 else
                   _apply_to_clips(page, preset, clips, where, values))


def _apply_to_clips(page, preset, targets, main, own):
    """The same effect on several clips as one undo step; answers its id on ``main``."""
    from .effects_library_ui import editable
    values = {field.key: field.clean(own.get(field.key, field.default)) for field in preset.parameters}
    made = {target.clip: uuid4().hex for target in targets}

    def mutate(working):
        for target in targets:
            _track, clip = editable(working, target)
            clip.effects = dict(clip.effects, fxStack=[*clip.effects.get('fxStack', []),
                                dict(id=preset.id, params=dict(values), keyframes={}, instance=made[clip.id])])
    _push_to_clips(page, list(made), '应用 ' + preset.title, mutate)
    return made[main.clip]


def _push_to_clips(page, ids, text, mutate):
    from ..timeline.clip_composition_edit import edited_clips
    page.undo_stack.push(edited_clips(page.project, ids, text, mutate))
    page._sync_multitrack_preview_at(page.timeline.playhead_ms)
    page.timeline.update()


def remove_from_clips(page, key, targets):
    """Take the effect ``key`` off every one of ``targets`` that has it, as one undo step."""
    from .effects_library_ui import editable, entries
    having = [target for target in targets if any(row.get('id') == key for row in entries(page.project, target))]

    def mutate(working):
        for target in having:
            _track, clip = editable(working, target)
            clip.effects = dict(clip.effects, fxStack=[row for row in clip.effects['fxStack'] if row.get('id') != key])
    _push_to_clips(page, [target.clip for target in having], '移除效果', mutate)


# ------------------------------------------------------------------ recently used

def _recent_path():
    from .local_asset_vault import tools_dir
    return tools_dir() / RECENT_FILE


def recent() -> list[str]:
    try:
        rows = json.loads(_recent_path().read_text('utf-8'))
    except (OSError, ValueError):
        return []
    return [str(row) for row in rows if isinstance(row, str)] if isinstance(rows, list) else []


def remember(target) -> None:
    path = _recent_path()
    rows = [target, *(row for row in recent() if row != target)][:RECENT_KEPT]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + '.partial')
        partial.write_text(json.dumps(rows, ensure_ascii=False), 'utf-8')
        os.replace(partial, path)
    except OSError:
        pass                         # a read-only folder: this one is not remembered


def starters(what, by_ident, recents=5, others=4):
    """Groups for an empty box beside a selected item: used lately, then starred or usual ones that fit."""
    from ..caption_style.motion_card_prefs import prefs
    kind = FITS.get(what)
    fits = [ident for ident in recent() if ident in by_ident and by_ident[ident].kind == kind]
    used = fits[:recents]
    starred = []
    for key in sorted(prefs().favourites):
        ident = ('motion:' + key[len('caption/'):].replace('/', ':') if key.startswith('caption/') else key.replace('/', ':'))
        if ident in by_ident and by_ident[ident].kind == kind:
            starred.append(ident)
    more = [ident for ident in dict.fromkeys((*starred, *USUAL.get(what, ()))) if ident in by_ident and ident not in used]
    return [(title, [by_ident[ident] for ident in idents])
            for title, idents in (('最近用过', used), ('常用的', more[:others + recents - len(used)])) if idents]
