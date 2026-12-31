"""The picture size the whole project is seen in: one canvas, whatever lies at the bottom of it.

2026-12-15 (user): hiding or deleting the main track changed the shape of the picture. The monitor
followed the display size of the file the player happened to hold, and the player holds the lowest
visible clip: a portrait green screen made the canvas portrait, and its own unkeyed picture showed
around the keyed one. Parenting, drops, generators and the export already work in the project's
size (``project.media``); the monitor now does too, and a clip of another shape is fitted into it.

``player_size`` is where the player's report arrives. It is used only while the project itself
does not know a size (a file nothing has measured yet).
"""
from __future__ import annotations


def canvas_size(project):
    """(width, height) the project is seen in, or None while nothing says.

    The captions' design canvas takes the same shape when the project opens (projects/caption_canvas.py)."""
    from ..projects.caption_canvas import picture_size
    return picture_size(project)


def refresh(page) -> None:
    """Bring the monitor to the project's canvas; nothing to do when it already has it."""
    size = canvas_size(page.project)
    if size is not None:
        _show(page, size)


def player_size(page, width, height) -> None:
    """The player measured the file it holds (0, 0: it holds none)."""
    size = int(width or 0), int(height or 0)
    page._player_picture_size = size
    _show(page, canvas_size(page.project) or size)


def player_fills(page) -> bool:
    """Whether the file in the player has the canvas's shape.

    The player writes captions onto its own picture; over a clip of another shape they would be
    squeezed into that clip, so the caption scene draws them on the canvas instead.
    """
    size, canvas = getattr(page, '_player_picture_size', (0, 0)), canvas_size(page.project)
    return canvas is None or min(size) <= 0 or abs(size[0]*canvas[1]/(size[1]*canvas[0]) - 1) < .01


def _show(page, size) -> None:
    overlay = getattr(page, 'position_overlay', None)
    if overlay is not None and (not overlay._video_size_explicit or (overlay.video_width, overlay.video_height) != size):
        overlay.set_video_size(*size)
    fit = getattr(getattr(page, 'video_overlay_host', None), 'set_video_size', None)
    if callable(fit):
        fit(*size)          # keeps its shape for (0, 0) and does nothing when the shape stays

def _layout_state(project):
    from copy import deepcopy
    from ..timeline.video_keyframes import MOTION
    return deepcopy((
        (project.media.width,project.media.height),
        {k:project.render_settings[k] for k in ('play_res_x','play_res_y') if k in project.render_settings},
        {k:project.studio_state[k] for k in ('portrait_canvas','caption_group_transform') if k in project.studio_state},
        {s.id:s.position_x for s in project.styles},
        project.style_recipes,
        {c.id:(c.transform,c.appearance_override) for c in project.cues},
        {(t.id,c.id):(c.transform,c.effects.get(MOTION),{k:c.effects[k] for k in ("dual_view","object_masks") if k in c.effects}) for t in project.video_tracks for c in t.clips}))


def apply_layout(page, ratio, mode='fit', *, pin=None, host=None):
    from copy import deepcopy
    from PySide6.QtGui import QUndoCommand
    from ..projects.caption_canvas import configure_canvas
    from ..projects.studio_runtime_state import state_for, DirtyDomain as D
    from ..timeline.video_keyframes import MOTION
    project = page.project
    if project is None:
        raise ValueError('请先打开工程')
    before = _layout_state(project)
    from ..exports.render_snapshot import render_snapshot
    draft = render_snapshot(project,cues=project.cues)
    if pin is None:
        configure_canvas(draft,ratio,mode,host=host)
    else:
        from ..caption_style.collision_layout import canvas_layout
        canvas = draft.studio_state.get('portrait_canvas')
        if not canvas:
            raise ValueError('请先选择画幅')
        key = page.selected_cue_id or page.active_cue_id
        layout = canvas_layout(draft)
        if key not in layout.offsets:
            raise ValueError('请先选中可见字幕')
        pins = canvas.setdefault('pins',{})
        if pin:
            pins[key] = layout.offsets[key]/draft.render_settings.get('play_res_y',1080)
        else:
            pins.pop(key,None)
        checked = canvas_layout(draft)
        if checked.warnings:
            raise ValueError('；'.join(checked.warnings[:3]))
    after = _layout_state(draft)
    if before == after:
        return False

    class CanvasCommand(QUndoCommand):
        def assign(self, value):
            size,settings,state,styles,recipes,cues,clips = deepcopy(value)
            dirty = (D.PROJECT_METADATA | D.CUE_STYLE | D.TRANSFORM | D.VIDEO_COMPOSITION |
                     D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.AUTOSAVE | D.TIMELINE_PIXELS)
            with state_for(project).transaction(project,action_id='portrait_canvas',dirty=dirty,
                                                affected_cue_ids=tuple(cues)):
                project.media.width,project.media.height = size
                for target,keys,values in ((project.render_settings,('play_res_x','play_res_y'),settings),
                                           (project.studio_state,('portrait_canvas','caption_group_transform'),state)):
                    for k in keys:
                        if k in values:
                            target[k] = values[k]
                        else:
                            target.pop(k,None)
                for style in project.styles:
                    style.position_x = styles[style.id]
                project.style_recipes = recipes
                for cue in project.cues:
                    cue.transform,cue.appearance_override = cues[cue.id]
                for track in project.video_tracks:
                    for clip in track.clips:
                        clip.transform,curves,regions = clips[track.id,clip.id]
                        for key in ('dual_view','object_masks'):
                            if key in regions:
                                clip.effects[key]=regions[key]
                            else:
                                clip.effects.pop(key,None)
                        if curves is None:
                            clip.effects.pop(MOTION,None)
                        else:
                            clip.effects[MOTION] = curves
            if page.project is project:
                refresh(page)
                guides = getattr(page,'canvas_guides',None)
                if guides is not None:
                    guides.bind(project)
                    guides.sync_safe_area()
                page._changed()

        def redo(self):
            self.assign(after)

        def undo(self):
            self.assign(before)

    title = ('锁定当前字幕' if pin else '解除字幕锁定') if pin is not None else '画布构图 '+ratio
    page.undo_stack.push(CanvasCommand(title))
    return True


def install_layout(page, toolbar):
    from PySide6.QtWidgets import QToolButton, QMenu, QToolTip
    from PySide6.QtCore import QPoint
    from ..caption_style.portrait_layout import SIZES
    button = QToolButton(page)
    button.setObjectName('footChipButton')
    button.setFixedHeight(26)
    from PySide6.QtCore import Qt
    button.setFocusPolicy(Qt.NoFocus)
    button.setToolButtonStyle(Qt.ToolButtonTextOnly)
    button.setText('转直屏')
    button.setToolTip('一键转为 9:16，跟随蒙版人物。展开选择其他画幅，可撤销。')
    button.setPopupMode(QToolButton.MenuButtonPopup)
    menu = QMenu(button)
    button.setMenu(menu)

    def choose(ratio,mode,pin=None):
        try:
            if (mode=='split' and ratio=='9:16' and page.project is not None
                    and len([t for t in page.project.video_tracks if t.enabled and t.clips])==1):
                select_host()
                return
            apply_layout(page,ratio,mode,pin=pin)
            if mode=='follow' and not page.project.studio_state.get('portrait_canvas',{}).get('generated'):
                page._show_studio_hint('未取得可安全跟随的蒙版，已保留全景。请展开转直屏菜单框选主播。')
        except (ValueError,RuntimeError) as error:
            message = str(error)
            button.setAccessibleDescription(message)
            QToolTip.showText(button.mapToGlobal(QPoint(0,button.height())),message,button)
            return
        button.setAccessibleDescription(ratio)

    button.clicked.connect(lambda:choose('9:16','follow'))
    for ratio in SIZES:
        sub = menu.addMenu(ratio)
        for label,mode in [('保留全景','fit'),('人物跟随','follow'),('游戏在上，主播在下','split')]:
            action = sub.addAction(label)
            action.triggered.connect(lambda checked=False,r=ratio,m=mode:choose(r,m))
    def select_host(auto=False):
        from .host_selection import begin
        try:
            begin(page,auto)
        except Exception as exc:
            page._show_studio_hint(str(exc))
    page.host_select_action=menu.addAction('框选主播小窗 · 上下分区')
    page.host_select_action.triggered.connect(lambda: select_host())
    page.host_auto_action=menu.addAction('自动定位运动热区并确认')
    page.host_auto_action.triggered.connect(lambda: select_host(True))
    menu.addSeparator()
    for title,pin in [('锁定当前字幕位置',True),('解除当前字幕锁定',False)]:
        action = menu.addAction(title)
        action.triggered.connect(lambda checked=False,t=title,p=pin:choose(t,None,p))
    toolbar.addWidget(button)
    page.canvas_layout_button = button

    def sync_committed_canvas(_index):
        # Unified commands run on a draft. Follow only the accepted document,
        # including a checkout that restores a different canvas on the same object.
        project = page.project
        guides = getattr(page, 'canvas_guides', None)
        if project is None or guides is None or guides.project is not project:
            return
        portrait = bool(project.studio_state.get('portrait_canvas'))
        if guides.safe_canvas != portrait or (portrait and guides.document_size != canvas_size(project)):
            refresh(page)
            guides.sync_safe_area()

    page.undo_stack.indexChanged.connect(sync_committed_canvas)
