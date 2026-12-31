"""The 遮罩 card (2026-12-11, M4): which layer cuts this one out, and how.

One chip says who the matte is (a click opens the list of layers that are there at the same time, each
with a small picture); 「上面那一层」 takes the layer directly above in one click. With a matte there are
two more rows: what of it counts (how opaque or how bright it is), and 反过来 / 显示遮罩层. Nothing that
cannot apply is shown: a layer that has no matte and nothing to take one from has no card.

Everything the card writes goes through ``timeline.clip_matte`` and is one undo step. A matte on a
locked track can stop being one (its mark then stays behind and means nothing), but not become one.
"""
from __future__ import annotations

from copy import copy
from types import SimpleNamespace

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton

from ..i18n import bind_text, tr
from ..playback import content_kinds, content_layer
from ..timeline import clip_matte, layer3d
from ..timeline.studio_clip_edit import video_track_locked
from .parenting_ui import (MANY, ParentAction, ParentChip, Shown, Summary, add_header, layer_name, layer_picture,
                           layer_title, picture_asset)

PICTURE = QSize(384, 216)       # what a drawn layer is painted at before its picture is cut to what is on it


def drawn_picture(page, clip, _kept={}):
    """A shape, text or paint layer at the playhead, cut to what is painted; None for any other layer."""
    if not content_layer.has_content(clip.effects):
        return None
    from ..timeline.clip_time_mapper import project_to_source
    here = min(max(int(page.timeline.playhead_ms), clip.timeline_in_ms), clip.timeline_out_ms-1)
    source_ms = project_to_source(clip, here)
    key = content_layer.frame_key(clip.effects, source_ms)
    if key is None or key[0] in ('invalid', 'failed'):
        return None
    if key not in _kept:
        empty = QImage(PICTURE, QImage.Format.Format_ARGB32_Premultiplied)
        empty.fill(0)
        image = content_layer.layer_picture(empty, clip.effects, source_ms)
        while len(_kept) >= 48:
            _kept.pop(next(iter(_kept)))
        _kept[key] = None if image is empty else _on_grey(image)
    return _kept[key]


def _on_grey(image):
    """``image`` cut to its painted part with some room round it, on the tile's middle grey."""
    import numpy as np
    from PySide6.QtGui import QColor, QPainter
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    alpha = pixels[:, 3:image.width()*4:4] > 8
    rows, columns = np.flatnonzero(alpha.any(1)), np.flatnonzero(alpha.any(0))
    if not len(rows):
        return None
    box = QRect(QPoint(int(columns[0]), int(rows[0])), QPoint(int(columns[-1]), int(rows[-1])))
    width, height = box.width()*1.25, box.height()*1.25
    width, height = max(width, height*40/24), max(height, width*24/40)
    result = QImage(80, 48, QImage.Format.Format_RGB32)
    result.fill(QColor('#4a4a50'))
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    scale = 80/width
    painter.translate(40, 24)
    painter.scale(scale, scale)
    painter.drawImage(QPoint(round(-box.center().x()), round(-box.center().y())), image)
    painter.end()
    return result


class MatteChip(ParentChip):
    GLYPH, NONE = 'mdi6.vector-intersection', '选一个图层当遮罩'

    def __init__(self, card):
        super().__init__(card)
        self.setObjectName('video_matte')
        bind_text(self, '用另一个图层的形状裁出这个图层：它盖住哪里，这里就显示哪里', property='toolTip')
        bind_text(self, '遮罩', property='accessibleName')
        bind_text(self.clear, '去掉遮罩', property='toolTip')
        bind_text(self.clear, '去掉遮罩', property='accessibleName')


class MatteCard(QObject):
    def __init__(self, page, layout):
        super().__init__(page)
        from ..design.soft_widgets import FoldCard, SegmentedControl
        self.page, self._updating, self._missing = page, False, False
        self._watched_thumbnails = None
        self.summary = Summary()
        self.card = FoldCard('遮罩', expanded=False, trailing=self.summary)
        self.card.setObjectName('videoMatteCard')
        body = self.card.body_layout
        self.chip = MatteChip(self)
        self.above = self._button('上面那一层', '用紧挨在上面的图层当遮罩', self.use_above)
        self.above.setObjectName('video_matte_above')
        first = QHBoxLayout()
        first.setContentsMargins(0, 0, 0, 0)
        first.setSpacing(6)
        first.addWidget(self.chip, 1)
        first.addWidget(self.above)
        body.addLayout(first)
        self.use = QComboBox()
        self.use.setObjectName('video_matte_use')
        self.use.addItem(tr('形状透明度'), clip_matte.ALPHA)
        self.use.addItem(tr('亮暗'), clip_matte.LUMA)
        self.use_segments = SegmentedControl(self.use)
        bind_text(self.use_segments, '形状透明度：遮罩层不透明的地方显示。亮暗：遮罩层越亮的地方越显示，黑的地方不显示', property='toolTip')
        self.use.activated.connect(lambda *_: self.change(use=self.use.currentData()))
        body.addWidget(self.use_segments)
        second = QHBoxLayout()
        second.setContentsMargins(0, 0, 0, 0)
        second.setSpacing(6)
        self.invert = self._button('反过来', '遮罩盖住的地方不显示，其余的显示', lambda on: self.change(invert=on), True)
        self.invert.setObjectName('video_matte_invert')
        self.show_source = self._button('显示遮罩层', '遮罩层自己也照常画出来', self._show_toggled, True)
        self.show_source.setObjectName('video_matte_show')
        second.addWidget(self.invert, 1)
        second.addWidget(self.show_source, 1)
        body.addLayout(second)
        self.note = QLabel()
        self.note.setObjectName('softMeta')
        self.note.setWordWrap(True)
        body.addWidget(self.note)
        self.card.toggled.connect(lambda expanded: self.summary.setVisible(not expanded))
        self._picture_timer = QTimer(self, singleShot=True, interval=250)
        self._picture_timer.timeout.connect(self.refresh)
        layout.addWidget(self.card)
        self.card.hide()
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(self.refresh)

    @staticmethod
    def _button(text, tip, action, checkable=False):
        button = QPushButton()
        button.setObjectName('studioButton')
        button.setProperty('softRole', 'ghost')
        button.setProperty('flexibleWidth', True)
        button.setCheckable(checkable)
        bind_text(button, text)
        bind_text(button, tip, property='toolTip')
        button.clicked.connect((lambda on: action(on)) if checkable else lambda *_: action())
        return button

    # ---- what is selected
    def clip(self):
        page = self.page
        return None if page.project is None else page._selected_video_clip()[1]

    def _locked(self, clip_id):
        project = self.page.project
        return any(video_track_locked(project, track) for track in project.video_tracks
                   if any(clip.id == clip_id for clip in track.clips))

    def _sources(self, use):
        """The clips that give the matte ``use`` names, in the order of the timeline."""
        return [] if use is None else [clip for track in self.page.project.video_tracks for clip in track.clips
                                       if (clip_matte.source_of(clip.effects) or {}).get('id') == use['source']]

    def _picture(self, clip):
        return drawn_picture(self.page, clip) or layer_picture(self.page, clip)

    def _now(self, sources):
        here = int(self.page.timeline.playhead_ms)
        return next((clip for clip in sources if clip.timeline_in_ms <= here < clip.timeline_out_ms), sources[0])

    def refresh(self, *_args):
        clip = self.clip()
        use = clip_matte.use_of(clip.effects) if clip is not None and clip_matte.can_be_cut(clip.effects) else None
        sources = self._sources(use)
        eligible = clip is not None and clip_matte.can_be_cut(clip.effects)
        # A single disjoint lane has no possible matte. Avoid constructing
        # dependency maps or sorting every clip twice for each selection.
        choices = []
        if eligible and not sources:
            tracks = self.page.project.video_tracks
            from ..playback.playback_plan import playback_plan
            disjoint=(len(tracks)==1 and len(tracks[0].clips)>=64 and
                      getattr(playback_plan(self.page.project),'linked_preview',None) is not None)
            if not disjoint and (len(tracks) != 1 or any(c.id != clip.id and c.timeline_in_ms < clip.timeline_out_ms
                                       and c.timeline_out_ms > clip.timeline_in_ms for c in tracks[0].clips)):
                choices = clip_matte.candidates(self.page.project, clip.id)
        possible = eligible and (use is not None or bool(choices))
        self.card.setVisible(possible)
        if not possible:
            return
        above = (clip_matte.above(self.page.project, clip.id, self.page.timeline.playhead_ms,
                                  choices=choices) if choices else None)
        self._watch()
        usable = not self._locked(clip.id)
        self._missing = use is not None and not sources
        if sources:
            family, source = self.page._layer_family(), self._now(sources)
            track = family.tracks[source.id]
            picture = self._picture(source)
            shown = Shown('clip', track.name or track.id, layer_title(family, source.id), layer_name(family, source.id), picture,
                          waiting=picture is None and picture_asset(self.page, source) is not None)
        else:
            shown = Shown('none', full=tr('遮罩图层已删掉') if self._missing else tr('无'))
        self.shown = shown
        self.chip.NONE = '遮罩图层已删掉 · 点这里另选' if self._missing else MatteChip.NONE
        self.chip.set_shown(shown)
        self.summary.set_shown(shown)
        self.summary.setVisible(not self.card.is_expanded())
        self.above.setVisible(not sources and above is not None)
        self._updating = True
        for control in (self.use_segments, self.invert, self.show_source):
            control.setVisible(bool(sources))
        if sources:
            self.use.setCurrentIndex(self.use.findData(use['use']))
            self.invert.setChecked(use['invert'])
            self.show_source.setChecked(any(clip_matte.source_of(item.effects)['show'] for item in sources))
        self._updating = False
        for control in (self.chip, self.above, self.use, self.use_segments, self.invert, self.show_source):
            control.setEnabled(usable)
        note = self._note(clip, use, sources) if sources else ''
        if note:
            bind_text(self.note, note)
        self.note.setVisible(bool(note))

    @staticmethod
    def _note(clip, use, sources):
        """What the picture would otherwise leave unexplained, or nothing."""
        free = clip.timeline_in_ms
        for source in sorted(sources, key=lambda item: item.timeline_in_ms):
            if source.timeline_in_ms > free:
                break
            free = max(free, source.timeline_out_ms)
        if free < clip.timeline_out_ms:
            return '遮罩层没盖到的那段时间，这个图层整个显示' if use['invert'] else '遮罩层没盖到的那段时间，这个图层不显示'
        if any(layer3d.enabled(item.effects) for item in (clip, *sources)):
            return '用了遮罩的 3D 图层不再和别的 3D 图层前后穿插，按轨道上下叠放'
        return ''

    def _watch(self):
        cache = getattr(getattr(self.page, 'timeline', None), '_thumbnails', None)
        if cache is not None and cache is not self._watched_thumbnails and hasattr(cache, 'updated'):
            self._watched_thumbnails = cache
            cache.updated.connect(self._picture_decoded)

    def _picture_decoded(self, *_args):
        if not self.card.isHidden() and self.shown.waiting and not self._picture_timer.isActive():
            self._picture_timer.start()

    # ---- the list
    def open_menu(self):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.chip)
        self.fill(menu)
        menu.setMinimumWidth(max(self.chip.width(), 300))
        self.chip.set_open(True)
        try:
            menu.exec(self.chip.mapToGlobal(QPoint(0, self.chip.height()+4)))
        finally:
            self.chip.set_open(False)

    def fill(self, menu):
        clip = self.clip()
        if clip is None:
            return
        family, use = self.page._layer_family(), clip_matte.use_of(clip.effects)

        def entry(text, caption, action, **looks):
            item = ParentAction(text, caption, parent=menu, **looks)
            item.setEnabled(not self._locked(clip.id))
            item.triggered.connect(lambda *_: action())
            menu.addAction(item)

        if use is not None:
            entry(tr('无'), tr('这个图层照原样显示'), self.release, tile='fa5s.unlink')
            menu.addSeparator()
        rows = clip_matte.candidates(self.page.project, clip.id)
        if rows:
            add_header(menu, tr('图层 · 同一时间在画面上'))
        names = [layer_name(family, source.id) for _track, source in rows]
        for (_track, source), name in list(zip(rows, names))[:MANY]:
            if names.count(name) > 1:
                name = f'{name} · {_clock(source.timeline_in_ms)}'
            given = clip_matte.source_of(source.effects)
            entry(name, f'{_kind(source)} · {_clock(source.timeline_in_ms)}–{_clock(source.timeline_out_ms)}',
                  lambda key=source.id: self.bind(key), picture=self._picture(source),
                  current=bool(use and given and given['id'] == use['source']))
        if len(rows) > MANY:
            menu.addAction(tr('还有 {count} 个图层没列出来', count=len(rows)-MANY)).setEnabled(False)

    def add_menu(self, menu, clip_id):
        """The timeline's right-click menu: only what can be done to this clip."""
        project = self.page.project
        clip = next((clip for track in project.video_tracks for clip in track.clips if clip.id == clip_id), None)
        if clip is None or not clip_matte.can_be_cut(clip.effects) or self._locked(clip_id):
            return
        use = clip_matte.use_of(clip.effects)
        above = clip_matte.above(project, clip_id, self.page.timeline.playhead_ms)
        given = clip_matte.source_of(above.effects) if above is not None else None
        if above is not None and not (use and given and given['id'] == use['source']):
            menu.addAction(tr('用上面的图层当遮罩'), lambda: self.bind(above.id, clip_id))
        if use is not None:
            menu.addAction(tr('去掉遮罩'), lambda: self.release(clip_id))

    # ---- changes
    def use_above(self):
        clip = self.clip()
        above = clip_matte.above(self.page.project, clip.id, self.page.timeline.playhead_ms) if clip is not None else None
        return self.bind(above.id) if above is not None else False

    def bind(self, source_id, clip_id=None):
        return self._write('设为遮罩', lambda working, key: clip_matte.put(working, key, source_id), clip_id)

    def release(self, clip_id=None):
        return self._write('去掉遮罩', clip_matte.remove, clip_id)

    def change(self, **values):
        return False if self._updating else self._write('调整遮罩', lambda working, key: clip_matte.change(working, key, **values))

    def _show_toggled(self, on):
        if not self._updating:
            self._write('显示遮罩层' if on else '隐藏遮罩层', lambda working, key: clip_matte.show_source(working, key, on))

    def _write(self, text, act, clip_id=None):
        """``act(project, clip id)`` as one undo step; only the clips it changes are part of it."""
        from ..timeline.clip_composition_edit import edited_clips
        page = self.page
        project = page.project
        if clip_id is None:
            clip = self.clip()
            clip_id = None if clip is None else clip.id
        if clip_id is None:
            return False
        try:
            changed = _planned(project, clip_id, act)

            def mutate(working):
                for track in working.video_tracks:
                    for clip in track.clips:
                        if clip.id in changed:
                            clip.effects = changed[clip.id]

            command = edited_clips(project, list(changed), tr(text), mutate) if changed else None
        except (KeyError, ValueError) as error:
            bind_text(page.save_state, str(error.args[0]) if isinstance(error, ValueError) else '这个图层已经不在了')
            self.refresh()
            return False
        if command is not None:
            page.undo_stack.push(command)
            page._refresh_video_transform_panel()
            page._sync_video_compositor(int(page.timeline.playhead_ms))
        self.refresh()
        return command is not None


def _planned(project, clip_id, act):
    """{clip id: its effects after ``act``}, of the clips it changes. ``clip_matte`` gives a clip a new dict
    rather than changing the old one, so plain copies of the clips are enough to try it on."""
    tracks, before = [], {}
    for track in project.video_tracks:
        tried = copy(track)
        tried.clips = [copy(clip) for clip in track.clips]
        before.update({clip.id: (clip.effects, track) for clip in track.clips})
        tracks.append(tried)
    act(SimpleNamespace(video_tracks=tracks, media_pool=project.media_pool), clip_id)
    changed = {}
    for track in tracks:
        for clip in track.clips:
            effects, home = before[clip.id]
            if clip.effects is effects:
                continue
            if video_track_locked(project, home) and clip_matte.source_of(clip.effects) is None and clip.id != clip_id:
                continue                # an idle mark on a locked track means nothing
            changed[clip.id] = clip.effects
    return changed


def _clock(ms):
    seconds = max(0, int(ms))//1000
    return f'{seconds//60:02d}:{seconds % 60:02d}'


def _kind(clip):
    kind = content_kinds.kind_of((clip.effects or {}).get('contentLayer') or {})
    return tr(kind.title) if kind is not None else tr('画面')
