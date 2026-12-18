"""Drag one palette result onto a concrete timeline target."""
from dataclasses import asdict

from PySide6.QtCore import QMimeData, Qt
from PySide6.QtWidgets import QFrame

MOTION = 'application/x-2byteasr-caption-motion'
STYLE = 'application/x-2byteasr-caption-style'


def mime_for(ident):
    from .effects_library_ui import MIME
    family, _, key = ident.partition(':')
    kind = {'motion': MOTION, 'preset': STYLE, 'recipe': STYLE,
            'transition': MIME, 'effect': MIME}.get(family)
    if not kind or not key:
        return None
    mime = QMimeData()
    mime.setData(kind, (key if kind == MIME else ident).encode('utf8'))
    return mime


def highlight(timeline, rect=None):
    frame = getattr(timeline, '_effect_drop_frame', None)
    if not rect or rect.isEmpty():
        if frame is not None:
            frame.hide()
        return
    if frame is None:
        frame = timeline._effect_drop_frame = QFrame(timeline)
        frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        frame.setStyleSheet('border: 2px solid #ffcc56; background: rgba(255, 204, 86, 45); border-radius: 4px')
    frame.setGeometry(rect.toAlignedRect())
    frame.show()
    frame.raise_()


def _style_patch(project, family, key):
    from ..caption_style.style_presets import StylePresetStore
    recipe = project.style_recipes.get(key)
    if family == 'recipe':
        return {'recipe': recipe} if recipe else None
    patch = StylePresetStore().load_patch(key)
    if not patch:
        source = next((s for s in project.styles if s.id == key), None)
        if source:
            patch = asdict(source)
            if recipe:
                patch['recipe'] = recipe
    return patch


def apply_caption(page, ident, scope):
    from ..caption_style.motion_application import motion_command
    from ..caption_style.motion_catalog import spec
    from ..caption_style.motion_inspector_ui import CHOICES
    from ..caption_style.scoped_preset import preset_command
    from ..caption_style.style_application import changed_count
    family, _, key = ident.partition(':')
    if family == 'motion':
        stage, _, name = key.partition(':')
        if name == 'none' or name not in dict(CHOICES.get(stage, ())):
            raise ValueError('找不到字幕动效')
        item = spec(stage, name)
        motion = words = None
        if stage == 'words':
            words = {'type': name, 'color': '#4D9FFF'}
        elif item:
            motion = {stage: {'type': name, 'duration': item.duration}}
        else:
            raise ValueError('无效的动效阶段')
        command = motion_command(page.project, scope.cue_ids, motion=motion, words=words,
                                 language=scope.layer, changed=page._changed)
    else:
        patch = _style_patch(page.project, family, key)
        if not patch:
            raise ValueError('找不到字效预设')
        command = preset_command(page.project, scope.cue_ids, patch, layer=scope.layer,
                                 apply_geometry=page.style_apply_geometry.isChecked(), changed=page._changed)
        if not changed_count(command):
            return
    if command:
        page.undo_stack.push(command)
        page.ensure_active_subtitle_renderer(reason='caption_drop')
        page._load_style_inspector()


def caption_drop(timeline, event, *, commit, entering):
    from .presentation_scope import capture_scope
    mime = event.mimeData()
    kind = next((key for key in (MOTION, STYLE) if mime.hasFormat(key)), None)
    if not kind:
        return False
    event.ignore()
    highlight(timeline)
    page = getattr(timeline, '_fx_page', None)
    if not page or not timeline.project:
        return True
    ident = bytes(mime.data(kind)).decode('utf8', 'replace')
    if not ident.startswith(('motion:',) if kind == MOTION else ('preset:', 'recipe:')):
        return True
    if not entering:
        cue, edge = timeline._cue_at(event.position().toPoint())
        if cue is None:
            return True
        layer = 'translation' if edge == 'translation' else 'original'
        # Hover checks just the hit. Resolve the full (possibly thousands of cues)
        # selection once, at drop, against the current project and lock state.
        ids = {cue.id}
        if commit:
            selected = timeline.translation_selected_ids if layer == 'translation' else timeline.selected_ids
            if layer == 'original' and timeline._cue_is_selected(cue) and not selected:
                selected = set(page.selected_cue_ids())
            if cue.id in selected:
                ids = selected
        scope = capture_scope(page, scope='selected', layer=layer, ids=ids)
        if cue.id not in scope.cue_ids:
            page.save_state.setText('目标字幕已锁定或不存在')
            return True
        if kind == MOTION and any(key not in page.session._cue_lookup
                                  or not page.motion_inspector.workflow.supported(page.session._cue_lookup[key])
                                  for key in scope.cue_ids):
            page.save_state.setText('网页主题自带动画，无法叠加字幕动效')
            return True
        if commit:
            try:
                apply_caption(page, ident, scope)
            except (ValueError, KeyError) as exc:
                page.save_state.setText(str(exc))
                return True
        else:
            rect = timeline._active_cue_rect(cue.id)
            if layer == 'translation':
                row = timeline._track_layout()[1]
                rect.setTop(row.top())
                rect.setBottom(row.bottom())
            highlight(timeline, rect)
    event.setDropAction(Qt.DropAction.CopyAction)
    event.accept()
    return True
