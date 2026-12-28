"""The 「画笔」 card of the 视频 page (2026-12-11, motion workbench M3).

Shows for a clip with a paint layer (``clip.effects['contentLayer']``, ``timeline/content_paint``). Built from the
parts of the 形状 and 文字 cards after the draft ``tmp/motion-m3-drafts/paint-draft.png``, three short pages:

* 笔: the brushes as strokes the kernel drew, colour, size, opacity; folded away: smoothing, pressure, taper,
  blending, build-up, a ``.myb`` file of one's own;
* 出现: the four ways a stroke appears, how fast it is written, how much of it is written (with keyframes), and
  the whole layer written stroke after stroke in one click;
* 逐帧: drawing frame by frame, the frame rate, what follows the last cell, the onion skin.

While 逐帧 is on, the exposure sheet (``paint_sheet``) stands above the pages. The picture side is
``paint_canvas``.

The controls mean the strokes chosen on the picture, or with none chosen the pen (``PenSettings``): what the
next stroke looks like. A line under the tabs says so while strokes are chosen (「选中的 2 笔」). What cannot apply
(taper for a pencil, smoothing for a finished stroke) is not shown. The pen is the person's and is
kept outside the project; a change to chosen strokes is one undo step, shown while a number is dragged through
``content_layer.live`` without writing anything.
"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFileDialog

from ..i18n import tr
from ..playback import content_layer, paint_sources
from ..playback import paint_store as ps
from ..timeline import content_paint as cp
from ..timeline import layer3d
from ..timeline.content_shapes import sample_number
from ..timeline.content_text import remove_key, set_key
from ..timeline.studio_clip_edit import video_track_locked
from . import paint_sheet_model as sheets
from .paint_brushes import PenSettings, import_brush
from .paint_card_build import NUMBERS, PaintCardFace
from .paint_live import Changed

LABELS = {'size': '笔画粗细', 'opacity': '笔画透明度', 'taper_in': '笔锋', 'taper_out': '笔锋', 'start': '笔画出现的时间', 'speed': '书写速度',
          'seconds': '笔画停多久', 'hardness': '仿制图章的边缘'}
LONE, LONE_STEPS = {'speed': (10, 400), 'seconds': (1, 100)}, {'speed': 1, 'seconds': 10}      # the slider beside a lone number


class PaintCard(PaintCardFace):
    """The card; ``editor`` (``PaintCanvasEditor``) is its side on the picture."""

    sources_read = Signal()             # a frame a clone stamp follows was read, on a worker

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.sources_read.connect(self._sources_ready, Qt.ConnectionType.QueuedConnection)
        paint_sources.watch(self._source_read)
        self.pen = PenSettings()
        self.chosen = frozenset()           # ids of the strokes chosen on the picture
        self.total = 2.                     # 整层按顺序写出来: seconds
        self.shown_after = None             # project ms the picture moves to after a stroke was kept (a written one)
        self._updating = False
        self._clip_id = self._parsed = self._followed = None
        self._pending, self._live = {}, None
        self._notice = ''
        self._checked = None
        self.spins, self.fields, self.diamonds, self.number_fields = {}, {}, {}, {}
        self.tiles, self._tiles = {}, []
        self.popover = None
        self.follow = QTimer(self, interval=90)
        self.follow.timeout.connect(self._follow_playhead)
        self.tile_timer = QTimer(self, interval=0, singleShot=True)
        self.tile_timer.timeout.connect(self._draw_tile)
        # A stroke taken back or put back is told as a change of the picture only (``_write``): the rest of the
        # side panel stays as it is, this card does not.
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(lambda *_: self.refresh())

    @property
    def onion(self):
        return self.pen.onion

    def _source_read(self):
        self.sources_read.emit()

    def _sources_ready(self):
        if self.page.project is not None:
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    def say(self, message, **values):
        show = getattr(self.page, '_show_studio_hint', None)
        words = tr(message)
        if show is not None:
            show(words.format(**values) if values else words)

    # ---------------------------------------------------------------- the layer
    def target(self):
        if self.page.project is None:
            return None, None
        return self.page._selected_video_clip()

    def editable(self, track, clip):
        return clip is not None and not video_track_locked(self.page.project, track) and cp.has_paint(clip.effects or {})

    def usable(self):
        track, clip = self.target()
        return self.editable(track, clip) and self.stored_layer() is not None

    def _find(self, clip_id):
        for track in getattr(self.page.project, 'video_tracks', ()) if self.page.project is not None else ():
            for clip in track.clips:
                if clip.id == clip_id:
                    return track, clip
        return None, None

    def _layer_in(self, clip):
        value = (clip.effects or {}).get(cp.KEY) if clip is not None else None
        if value is None:
            return None
        if self._parsed is None or self._parsed[0] is not value:
            self._parsed = value, cp.layer_of(clip.effects)
        return self._parsed[1]

    def stored_layer(self):
        return self._layer_in(self.target()[1])

    def source_ms(self):
        """The playhead in the shown clip's source time, held inside the clip. The film's own clock while it plays."""
        from ..timeline.clip_time_mapper import project_to_source
        _track, clip = self.target()
        if clip is None:
            return 0
        held = min(max(int(self.page.timeline.playhead_ms), int(clip.timeline_in_ms)), int(clip.timeline_out_ms) - 1)
        mapped = project_to_source(clip, held)
        return int(clip.source_in_ms if mapped is None else mapped)

    def _span(self):
        """(first, last) source ms of the shown clip."""
        from ..timeline.clip_time_mapper import project_to_source
        _track, clip = self.target()
        if clip is None:
            return 0, 1
        first, last = project_to_source(clip, int(clip.timeline_in_ms)), project_to_source(clip, int(clip.timeline_out_ms) - 1)
        start = int(clip.source_in_ms if first is None else first)
        return start, max(start, int(start if last is None else last))

    def frame_by_frame(self):
        layer = self.stored_layer()
        return layer is not None and layer['doc']['sheet'] is not None

    def strokes_here(self):
        """The strokes of the drawing shown, bottom first; () when they cannot be read (``trouble`` says so)."""
        layer = self.stored_layer()
        if layer is None:
            return ()
        try:
            return ps.strokes_at(layer, self.source_ms())
        except ps.PaintStoreError:
            return ()

    def chosen_strokes(self):
        return [stroke for stroke in self.strokes_here() if stroke['id'] in self.chosen]

    def choose_strokes(self, ids):
        ids = frozenset(ids)
        if ids != self.chosen:
            self._end_preview()
            self.chosen = ids
            self.refresh()

    # ---------------------------------------------------------------- writing
    def _write(self, track, clip, layer, label):
        """``layer`` becomes the clip's value: one undo step."""
        page = self.page
        self._end_preview()
        page._video_effects_preview_overrides.pop(clip.id, None)
        if video_track_locked(page.project, track):
            return False
        if (clip.effects or {}).get(cp.KEY) == layer:
            self.refresh()
            page._sync_video_compositor(int(page.timeline.playhead_ms))
            return False
        from ..timeline.clip_composition_edit import edited_clips
        from ..timeline.studio_media_pool import set_clip_effect_keys
        command = edited_clips(page.project, [clip.id], tr(label),
                               lambda working: set_clip_effect_keys(working, track.id, clip.id, {cp.KEY: layer}),
                               picture_only=True)       # drawing while the film plays must not stop it
        if command is None:
            return False
        page.undo_stack.push(command)
        self.refresh()
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        return True

    def edited(self, change, label, *, preview=False):
        """``change(layer) -> layer`` on the stored layer; ``preview``: only shown, through the page's overrides."""
        if self._updating or not self.usable():
            return False
        track, clip = self.target()
        try:
            layer = change(self.stored_layer())
        except (ValueError, OSError, ps.PaintStoreError) as error:
            self._notice = self._plain(error)
            self.say(self._notice)
            self.refresh()
            return False
        if preview:
            self.page._video_effects_preview_overrides[clip.id] = dict(clip.effects or {}, **{cp.KEY: layer})
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
            return True
        self._notice = ''
        done = self._write(track, clip, layer, label)
        if not done:
            self.refresh()                          # a switch shows the stored state again
        return done

    def expand_to_frame(self):
        """Extend the drawing in layer pixels. Keep its strokes, other clips and the old generator intact."""
        from ..timeline.media_generators import GeneratorSpec
        from ..timeline.studio_media_commands import media_graph_command
        from .studio_media_pool_ui import generator_size
        if self.editor.busy or not self.usable():
            return
        page = self.page
        _, clip = self.target()
        layer = self.stored_layer()
        canvas = width, height = generator_size(page)
        old_width, old_height = layer['doc']['size']
        # If one side already exceeds the frame, extend the shorter side to the same aspect ratio.
        ratio = max(1., old_width / width, old_height / height)
        width, height = round(width * ratio), round(height * ratio)
        if [width, height] == layer['doc']['size']:
            return
        asset = next((item for item in page.project.media_pool if item.asset_id == clip.asset_id), None)
        if asset is None:
            return
        try:
            from ..timeline import picture_padding
            dx, dy = (width-old_width)/2, (height-old_height)/2
            pad = picture_padding.Padding(old_width, old_height, dx, dy, width-old_width-dx, height-old_height-dy)
            transform, effects = picture_padding.padded(clip.transform, clip.effects, pad, canvas)
            transform.validate()
            expanded = ps.expanded_layer(layer, (width, height))
            backing = GeneratorSpec('paint', width=width, height=height,
                                    duration_ms=max(asset.duration_ms, clip.source_out_ms)).asset()
        except picture_padding.CannotPad:
            self.say('图片已经放大到接近上限，请先把它缩小一些')
            return
        except (OSError, ValueError, ps.PaintStoreError) as error:
            self.say(str(error))
            return

        def apply(project):
            target = next(c for track in project.video_tracks for c in track.clips if c.id == clip.id)
            project.media_pool.append(backing)
            from ..caption_style import caption_parents
            from ..timeline import parenting
            family = parenting.Family.of(project)
            before = target.transform, target.effects
            for child in map(family.clips.get, family.children_of(target.id)):
                child.effects = picture_padding.padded_child(child.effects, target.id, pad, canvas, *before, leads_to=target.id)
            captions = (project.studio_state.get(caption_parents.TIMELINE) or {}).get('instances') or {}
            for cue_id, receipt in captions.items():
                link = family.find(receipt.get(parenting.KEY))
                if link is not None and any(one['clip_id'] == target.id for one in parenting.each_of(link)):
                    captions[cue_id] = picture_padding.padded_child(
                        receipt, target.id, pad, (caption_parents.canvas_aspect(project), 1.), *before, leads_to=target.id)
            target.asset_id = backing.asset_id
            target.transform = transform
            target.effects = {**effects, cp.KEY: expanded}

        self._end_preview()
        page._video_effects_preview_overrides.pop(clip.id, None)
        page.undo_stack.push(media_graph_command(page.project, tr('铺满当前画面'), apply))
        self.refresh()
        page._sync_video_compositor(int(page.timeline.playhead_ms))

    def keep_stroke(self, live, stroke):
        """``stroke`` (just drawn as ``live``) becomes part of the clip it was drawn on: one undo step."""
        self.shown_after = None
        track, clip = self._find(live.clip_id)
        layer = self._layer_in(clip)
        if layer is None or video_track_locked(self.page.project, track):
            self.say('这个画笔图层已经不在了，刚画的一笔没有留下')
            return False
        try:
            drawing = live.drawing
            if drawing is None or cp.drawing_of(layer, drawing) is None:
                layer, drawing = sheets.drawing_for(layer, live.source_ms)
            if cp.follows(stroke) is not None:
                layer, _name = cp.with_media(layer, **live.media[cp.follows(stroke)])
            layer = ps.add_stroke(layer, drawing, stroke)
        except (ValueError, OSError, ps.PaintStoreError) as error:
            self.stroke_failed(error)
            return False
        if not self._write(track, clip, layer, '擦一笔' if stroke['blend'] == 'erase' else '画一笔'):
            return False
        if stroke['duration'] == 'write_on':
            self._go_to_end(clip, [stroke])
        return True

    def finish_stroke(self):
        """The project is about to be left: what is under the pen becomes a step first."""
        return hasattr(self, 'editor') and self.editor.finish_stroke()

    def _go_to_end(self, clip, strokes):
        """Paused: the playhead goes to where ``strokes`` are written to their ends, so they stay in view and the
        next stroke starts where this one stopped."""
        if not getattr(self.page.video_compositor, '_paused', True):
            return
        end = max((stroke['t0'] + cp.recorded_ms(stroke) / stroke['speed'] for stroke in strokes), default=None)
        if end is not None:
            self.shown_after = self._go_source(math.ceil(end) + 1, clip, clamp=True)

    def _go_source(self, source_ms, clip=None, *, clamp=False):
        """The playhead to a source moment of the clip; returns the project ms, or None when it is outside."""
        from ..timeline.clip_time_mapper import source_to_project
        clip = clip or self.target()[1]
        if clip is None:
            return None
        last = int(clip.timeline_out_ms) - 1
        at = source_to_project(clip, int(math.ceil(source_ms - 1e-6)))
        if at is None or at > last:
            if not clamp:
                return None
            at = last
        self.page._seek(at / 1000.)
        return at

    def _plain(self, error):
        if isinstance(error, ps.PaintStoreError):
            return self._trouble_words(error.code)
        if isinstance(error, OSError):
            return tr('笔画没能存到硬盘上：{why}').format(why=error.strerror or error)
        return tr(str(error))

    def stroke_failed(self, error):
        if not isinstance(error, (ValueError, OSError, ps.PaintStoreError)):
            content_layer._warn('stroke', error)
        self._notice = self._plain(error)
        self.say(self._notice)
        self._checked = None
        self.refresh()

    @staticmethod
    def _trouble_words(code):
        if code == 'missing':
            return tr('有几张画的笔画文件找不到了，工程旁边和这台电脑里都没有，所以画不出来。把原来工程旁边的「{folder}」文件夹拷回来就好。').format(
                folder=ps.PROJECT_FOLDER)
        return tr('有几张画的笔画文件坏了，读不出来。工程旁边的「{folder}」文件夹有备份的话，换回来就好。').format(folder=ps.PROJECT_FOLDER)

    def _look_for_trouble(self, layer):
        """What keeps the layer from being drawn, in plain words, or ''."""
        if not ps.available():
            return tr('缺少动效内核，画笔图层画不出来；请安装完整版本')
        if self._checked is not None and self._checked[0] is layer and not self._checked[1]:
            return ''
        found = ''
        for drawing in layer['doc']['drawings']:
            try:
                ps.get_strokes(drawing['strokes'])
            except ps.PaintStoreError as error:
                found = self._trouble_words(error.code)
                break
        self._checked = layer, found
        return found

    def _look_for_sources(self, layer):
        """The film a clone stamp follows is gone: said, or ''."""
        if 'media' not in layer['doc']:
            return ''
        paint_sources.know(self.page.project.media_pool)
        gone = paint_sources.missing(layer)
        return tr('仿制图章用到的素材找不到了：{path}。画面里先不画那几笔，导出会停下来；把文件放回去就好。').format(path=gone[0]) if gone else ''

    # ---------------------------------------------------------------- what the controls show and change
    def _shown(self):
        """The first chosen stroke, or None: the pen."""
        strokes = self.chosen_strokes()
        return strokes[0] if strokes else None

    def colour(self):
        stroke = self._shown()
        return stroke['color'] if stroke is not None else self.pen.colour

    def value(self, name):
        """The number as shown, or None."""
        layer, stroke, pen = self.stored_layer(), self._shown(), self.pen
        scale = NUMBERS[name][5]
        if name == 'size':
            return stroke['size'] if stroke is not None else pen.size(self.editor.hand)
        if name == 'opacity':
            return (stroke['opacity'] if stroke is not None else pen.opacity) * scale
        if name in ('taper_in', 'taper_out'):
            if stroke is not None:
                return stroke['ink'][name] if stroke['tool'] == 'ink' else None
            return pen.taper()[name == 'taper_out'] if pen.entry()['tool'] == 'ink' else None
        if name == 'hardness':
            return (pen.clone['hardness'] if stroke is None else stroke.get('hardness', 1.)) * scale
        if name == 'shift':
            return pen.clone['shift']
        if name == 'start':
            return max(0., (stroke['t0'] - self._span()[0]) * scale) if stroke is not None else None
        if name == 'speed':
            return (stroke['speed'] if stroke is not None else pen.speed) * scale
        if name == 'seconds':
            if stroke is None:
                return pen.seconds
            return (stroke['t1'] - stroke['t0']) / 1000. if stroke['t1'] is not None else pen.seconds
        if name.startswith('trim.'):
            return None if stroke is None else self._trim_now(layer, stroke, name[5:]) * scale
        if name == 'total':
            return self.total
        if name == 'fps':
            return layer['doc']['fps'] if layer is not None else cp.FPS
        if name == 'hold':
            index = self.sheet_box.index()
            return layer['doc']['sheet']['cells'][index]['frames'] if index is not None else None
        return self.onion[name]

    def _trim_now(self, layer, stroke, side):
        trim = layer['doc']['trims'].get(stroke['id'])
        if trim is None:
            return 0. if side == 'start' else 1.
        return sample_number(trim['keys'].get(side), self.source_ms(), trim[side])

    def changed(self, name, value, preview):
        """A box moved (``value`` as shown; None: write what it shows)."""
        if self._updating:
            return
        if value is None:
            value = self._pending.pop(name, None)
            if value is None:
                return                              # left without a change
        else:
            self._pending[name] = value
        stored = value / NUMBERS[name][5]
        if name in ('before', 'after'):
            self._onion(**{name: int(stored)})
        elif name == 'total':
            self.total = stored
        elif name == 'shift':
            self.editor.clone.set_shift(stored)
        elif name == 'fps':
            if not preview:
                self.edited(lambda layer: ps.set_fps(layer, stored), '图层帧率')
        elif name == 'hold':
            index = self.sheet_box.index()
            if index is not None and not preview:
                self.edited(lambda layer: sheets.held(layer, index, stored), '停留几格')
        elif name.startswith('trim.'):
            self.edited(lambda layer: self._with_trim(layer, name[5:], stored), '写出多少', preview=preview)
        elif self.chosen_strokes():
            self._stroke_number(name, stored, preview)
        elif name == 'size':
            self.set_size(stored, self.editor.hand)
        elif name == 'hardness':
            self._pen(clone=dict(self.pen.clone, hardness=stored))
        elif name != 'start':
            self._pen(**{name: stored})

    def _stroke_number(self, name, stored, preview):
        origin = self._span()[0]

        def change(stroke):
            if name in ('taper_in', 'taper_out'):
                return dict(ink=dict(stroke['ink'], **{name: stored})) if stroke['tool'] == 'ink' else {}
            if name == 'start':
                return dict(t0=stored + origin, t1=None if stroke['t1'] is None else stored + origin + stroke['t1'] - stroke['t0'])
            if name == 'seconds':
                return dict(t1=stroke['t0'] + stored * 1000.)
            return {name: stored}
        self.change_chosen(change, LABELS[name], preview)

    def change_chosen(self, change, label, preview=False):
        """``change(stroke) -> changed fields`` for every chosen stroke; a preview writes and stores nothing."""
        layer, shown = self.stored_layer(), None
        if layer is None or not self.usable() or not self.chosen_strokes():
            return False
        shown = cp.drawing_at(layer, self.source_ms())
        try:
            strokes = [cp.clean_stroke(dict(stroke, **change(stroke))) if stroke['id'] in self.chosen else stroke for stroke in self.strokes_here()]
        except ValueError as error:
            self.say(str(error))
            self.refresh()
            return False
        if preview:
            self._live = content_layer.live = Changed(layer, shown['id'], strokes)
            getattr(self.page.video_compositor, '_redraw_now', lambda: None)()
            return True
        return self.edited(lambda layer: ps.set_strokes(layer, shown['id'], strokes), label)

    def _end_preview(self):
        live, self._live = self._live, None
        if live is not None and content_layer.live is live:
            content_layer.live = None
            getattr(self.page.video_compositor, '_redraw_now', lambda: None)()

    def _pen(self, **values):
        self.pen.change(**values)
        self.refresh()
        if getattr(self, 'editor', None) is not None:
            self.editor.show_cursor()

    def _look_changed(self, values, label):
        if self.chosen_strokes():
            self.change_chosen(lambda _stroke: values, label)
        else:
            self._pen(**{{'color': 'colour'}.get(name, name): value for name, value in values.items()})

    def set_size(self, size, eraser=False):
        self.pen.set_size(size, eraser)
        self.refresh()
        self.editor.show_cursor()

    def set_colour(self, colour):
        self._look_changed(dict(color=QColor(colour).name()), '笔画颜色')

    def take_colour(self, colour):
        """The 吸管's find: for the pen; the brush is back in the hand."""
        if colour is None:
            self.say('这里没有颜色可取')
            return
        self._pen(colour=colour)
        if self.editor.tool == 'picker':
            self.editor.start('brush')

    def pick_colour(self):
        from ..caption_style.studio_fill_editors import pick_colour
        chosen = pick_colour(self.page, QColor(self.colour()), tr('画笔颜色'), tr('画笔图层'))
        if chosen is not None:
            self.set_colour(chosen.name())

    def open_colour(self):
        if self.popover is None:
            from .paint_card_widgets import PaintPopover
            self.popover = PaintPopover(self)
        self.popover.open_under(self.swatch)
        return self.popover

    def popover_shown(self, _section, _shown):
        self.swatch.update()

    def _blend_chosen(self, blend):
        self._look_changed(dict(blend=blend), '笔画混合')

    # ---------------------------------------------------------------- brushes
    def choose_brush(self, name):
        entry = self.pen.entry(name)
        if self.chosen_strokes():
            looks = dict(tool=entry['tool'], preset=entry['preset'], ink=dict(entry['ink'] or cp.DEFAULT_INK))
            self.change_chosen(lambda _stroke: looks, '换笔刷')
            return
        self.pen.choose(name)
        if self.usable() and self.editor.tool in ('eraser', 'picker'):
            self.editor.start('brush')
        self.refresh()
        self.editor.show_cursor()

    def import_brush(self):
        path, _filter = QFileDialog.getOpenFileName(self.page, tr('导入 MyPaint 笔刷'), '', tr('MyPaint 笔刷') + ' (*.myb)')
        return self.take_brush_file(path) if path else False

    def take_brush_file(self, path):
        try:
            name = import_brush(self.pen, path)
        except (ValueError, OSError, RuntimeError) as error:
            from PySide6.QtWidgets import QMessageBox

            from ..design.studio_theme import studio_message_box
            studio_message_box(self.page, QMessageBox.Icon.Information, tr('这支笔导入不了'), tr(str(error)))
            return False
        self._lay_brushes()
        self.refresh()
        self.say('已导入「{name}」', name=name)
        return True

    # ---------------------------------------------------------------- how strokes appear
    def set_appear(self, kind):
        if not self.chosen_strokes():
            self._pen(duration=kind)
            return
        now = float(self.source_ms())

        def change(stroke):
            if kind == 'constant':
                return dict(duration=kind, t0=0., t1=None)
            start = stroke['t0'] if stroke['duration'] != 'constant' else now
            long = self.pen.seconds * 1000. if stroke['t1'] is None else stroke['t1'] - stroke['t0']
            return dict(duration=kind, t0=start, t1=start + long if kind == 'custom' else None)
        ids = self.chosen
        if self.change_chosen(change, '笔画怎么出现') and kind == 'write_on':
            self._go_to_end(self.target()[1], [stroke for stroke in self.strokes_here() if stroke['id'] in ids])

    def write_all(self):
        """Every stroke of the drawing shown, written one after another from the playhead."""
        layer, strokes = self.stored_layer(), self.strokes_here()
        if layer is None or not strokes:
            self.say('这里还没有笔画')
            return False
        shown, start = cp.drawing_at(layer, self.source_ms()), self.source_ms()

        def change(layer):
            layer = ps.set_strokes(layer, shown['id'], sheets.written(layer, strokes, start, self.total * 1000.))
            for stroke in strokes:
                if stroke['id'] in layer['doc']['trims']:
                    layer = cp.with_trim(layer, stroke['id'], None)
            return layer
        if not self.edited(change, '整层按顺序写出来'):
            return False
        self.say('排好了，播放就能看到一笔一笔写出来')
        return True

    def _with_trim(self, layer, side, value):
        ms = self.source_ms()
        for stroke in self.chosen_strokes():
            trim = layer['doc']['trims'].get(stroke['id']) or dict(start=0., end=1., keys={})
            trim = dict(trim, keys={name: list(rows) for name, rows in trim['keys'].items()})
            if trim['keys'].get(side):
                set_key(trim['keys'], side, ms, value)
            else:
                trim[side] = value
            plain = not trim['keys'] and (trim['start'], trim['end']) == (0., 1.)
            layer = cp.with_trim(layer, stroke['id'], None if plain else trim)
        return layer

    def _key_toggled(self, name):
        """◇: a key with the value shown here; ◆: that key taken away (the last one leaves its value)."""
        side, ms = name[5:], self.source_ms()

        def change(layer):
            for stroke in self.chosen_strokes():
                now = self._trim_now(layer, stroke, side)
                trim = layer['doc']['trims'].get(stroke['id']) or dict(start=0., end=1., keys={})
                trim = dict(trim, keys={key: list(rows) for key, rows in trim['keys'].items()})
                if any(row[0] == ms for row in trim['keys'].get(side) or ()):
                    remove_key(trim['keys'], side, ms)
                    if side not in trim['keys']:
                        trim[side] = now
                else:
                    set_key(trim['keys'], side, ms, now)
                layer = cp.with_trim(layer, stroke['id'], trim)
            return layer
        if not self.chosen_strokes() or not self.edited(change, '笔画关键帧'):
            self.refresh()

    def delete_strokes(self):
        layer, chosen = self.stored_layer(), self.chosen
        strokes = [stroke for stroke in self.strokes_here() if stroke['id'] not in chosen]
        shown = cp.drawing_at(layer, self.source_ms()) if layer is not None else None
        if shown is None or len(strokes) == len(self.strokes_here()):
            return False

        def change(layer):
            layer = ps.set_strokes(layer, shown['id'], strokes)
            for identity in chosen & set(layer['doc']['trims']):
                layer = cp.with_trim(layer, identity, None)
            return layer
        self.chosen = frozenset()
        return self.edited(change, '删除笔画')

    # ---------------------------------------------------------------- frame by frame
    def set_frame_by_frame(self, on):
        return self.edited(lambda layer: sheets.switched(layer, bool(on), self._span()[0]), '一张一张画' if on else '关掉一张一张画')

    def _onion(self, **values):
        self.pen.change(onion=dict(self.pen.onion, **values))
        self.refresh()
        self.editor.changed()

    def go_cell(self, index):
        """The playhead to the start of a cell (in the round of a loop the playhead is in)."""
        layer = self.stored_layer()
        if layer is None or layer['doc']['sheet'] is None:
            return False
        sheet, start = layer['doc']['sheet'], cp.cell_start(layer, index)
        total = sum(cell['frames'] for cell in sheet['cells']) * 1000. / layer['doc']['fps']
        here = self.source_ms() - sheet['start_ms']
        rounds = int(here // total) if sheet['after'] == 'loop' and here >= total else 0
        if self._go_source(start + rounds * total) is None and (not rounds or self._go_source(start) is None):
            self.say('这一格在片段后面：把片段拉长就能看到')
            return False
        self.refresh()
        return True

    def flip(self, direction):
        """To the previous or next drawing (``,`` and ``.``)."""
        layer = self.stored_layer()
        if layer is None or layer['doc']['sheet'] is None or not getattr(self.page.video_compositor, '_paused', True):
            return False
        index = sheets.neighbour(layer, self.source_ms(), direction)
        if index is None:
            self.say('已经是第一张了' if direction < 0 else '已经是最后一张了')
            return False
        return self.go_cell(index)

    # ---------------------------------------------------------------- a new one
    def created(self, asset_id):
        """The paint layer just placed for ``asset_id``: selected, its card open, the brush in the hand."""
        page = self.page
        found = next(((track, clip) for track in page.project.video_tracks for clip in track.clips
                      if clip.asset_id == asset_id and cp.has_paint(clip.effects or {})), None)
        if found is None:
            return False
        if not getattr(page.video_compositor, '_paused', True):
            page.video.set_paused(True)
        from .tool_panel_pages import show_tool_panel
        page._video_clip_selected(found[0].id, found[1].id)
        show_tool_panel(page, 'video')
        self.card.set_expanded(True)
        self.tabs[0].click()
        QTimer.singleShot(0, self._into_view)
        return self.editor.start('brush')

    def _into_view(self):
        from PySide6.QtWidgets import QScrollArea
        parent = self.card.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None and self.card.isVisible():
            parent.ensureWidgetVisible(self.tabs[0], 0, 160)

    # ---------------------------------------------------------------- showing
    def _follow_playhead(self):
        """The marked cell follows the playhead, also while playing; the rest only when paused over a change."""
        if not self.card.isVisible() or self._updating or self.editor.busy:
            return
        layer = self.stored_layer()
        if layer is None or not cp.is_animated(layer) and layer['doc']['sheet'] is None and not self.chosen \
                and self.editor.tool != 'clone':
            return
        ms = self.source_ms()
        if layer['doc']['sheet'] is not None:
            self.sheet_box.strip.show_current(sheets.current(layer, ms))
        if not getattr(self.page.video_compositor, '_paused', True) or self.page_busy():
            return
        state = id(layer), ms
        if state != self._followed:
            self._followed = state
            self.refresh()

    @staticmethod
    def page_busy():
        from PySide6.QtWidgets import QApplication
        return QApplication.mouseButtons() != Qt.MouseButton.NoButton

    def editing_changed(self):
        """The editor's tool changed."""
        self.refresh()

    def refresh(self):
        if not hasattr(self, 'editor'):
            return
        _track, clip = self.target()
        shown = clip is not None and cp.has_paint(clip.effects or {})
        if self.editor.busy and (not shown or clip.id != self.editor.stroke.clip_id):
            self.editor.finish_stroke()             # another clip was chosen with the pen down
            _track, clip = self.target()
            shown = clip is not None and cp.has_paint(clip.effects or {})
        self.card.setVisible(shown)
        if not shown:
            if self.popover is not None:
                self.popover.hide()
            self._end_preview()
            self._clip_id, self.chosen = None, frozenset()
            self.editor.sync()
            return
        if clip.id != self._clip_id:
            self._clip_id, self.chosen, self._notice = clip.id, frozenset(), ''
            self._pending.clear()
        layer, usable = self.stored_layer(), self.usable()
        self.editor.sync()
        if layer is None:
            self.trouble.setText(tr('这个画笔图层的数据读不懂，可能是更新的版本做的；原样留着，没有改动它'))
            self.trouble.show()
            for part in (self.sheet_box, self.scope, self.pages):
                part.setEnabled(False)
            self.card.set_summary('')
            return
        here = {stroke['id'] for stroke in self.strokes_here()}
        self.chosen = self.chosen & here
        self._updating = True
        try:
            self._show(layer, usable, clip)
        finally:
            self._updating = False

    def _show(self, layer, usable, clip):
        doc, ms = layer['doc'], self.source_ms()
        trouble = self._look_for_trouble(layer) or self._look_for_sources(layer) or self._notice
        if not trouble and layer3d.enabled(clip.effects):
            trouble = tr('这个图层在 3D 空间里：先在「3D 图层」卡片关掉，才能在上面画')
        self.trouble.setText(trouble)
        self.trouble.setVisible(bool(trouble))
        for part in (self.sheet_box, self.scope, self.pages):
            part.setEnabled(usable and ps.available())
        from .studio_media_pool_ui import generator_size
        width, height = generator_size(self.page)
        w, h = doc['size']
        self.expand_canvas.setVisible(w < width or h < height or abs(w * height - h * width) > max(width, height) / 2)
        strokes, sheet = self.strokes_here(), doc['sheet']
        self.sheet_box.setVisible(sheet is not None)
        self.scope.show_scope(len(self.chosen) if self.pages.currentIndex() != 2 else 0)
        if sheet is not None:
            index = sheets.current(layer, ms)
            self.card.set_summary(tr('第 {at} 格 · 共 {count} 格').format(at='–' if index is None else index + 1, count=len(sheet['cells'])))
            self.sheet_box.refresh(layer, usable)
        else:
            self.card.set_summary(tr('{count} 笔').format(count=len(strokes)) if strokes else tr('空'))
        for name, spin in self.spins.items():
            value = self.value(name)
            self.number_fields.get(name, spin).setEnabled(value is not None)
            if name not in self._pending and value is not None:
                self.set_quietly(spin, value)
        (self._show_pen, self._show_appear, self._show_frames)[self.pages.currentIndex()](layer, usable)

    def _show_pen(self, _layer, _usable):
        stroke, pen = self._shown(), self.pen
        entry = pen.entry()
        if stroke is not None:
            entry = next((one for one in pen.brushes() if one['tool'] == stroke['tool'] and (
                one['preset'] == stroke['preset'] if stroke['tool'] == 'brush' else one['ink']['thinning'] == stroke['ink']['thinning'])), None)
        for name, tile in self.tiles.items():
            tile.set_lit(entry is not None and name == entry['id'])
        stamp = stroke['tool'] == 'clone' if stroke is not None else self.editor.tool == 'clone'
        self.clone_box.setVisible(stamp and stroke is None)
        self.brush_box.setVisible(not (stamp and stroke is None))
        for widget in (self.swatch, self.code):         # a stamp has no colour of its own
            widget.setVisible(not stamp)
        self.number_fields['hardness'].setVisible(stamp)
        if stamp and stroke is None:
            self._show_source()
        colour = self.colour()
        self.swatch.set_colour(colour, True)
        self.code.setText(colour)
        if self.popover is not None and self.popover.isVisible():
            self.popover.refresh()
        self.smooth.set_value(pen.smoothing)
        for widget in (self.smooth_row, self.pressure):     # they are in the points of a stroke already drawn
            widget.setVisible(stroke is None)
        if not self.pressure.slider.isSliderDown():
            self.pressure.show_value(round(pen.pressure * 100))
        self.taper_row.setVisible((stroke['tool'] if stroke is not None else pen.entry()['tool']) == 'ink' and not stamp)
        for widget in (self.blend_row, self.ways_row):      # a stamp is laid over, evenly
            widget.setVisible(not stamp)
        self.blend.set_value(stroke['blend'] if stroke is not None else pen.blend)
        self.buildup.setChecked(stroke['buildup'] if stroke is not None else pen.buildup)
        self.tile_timer.start()

    def _show_source(self):
        """The lines about what the clone stamp copies."""
        clone = self.editor.clone
        found, locked = clone.source(), clone.locked()
        name = found[1] if found is not None else tr('播放头这里没有别的画面')
        self.clone_source.setText(name if len(name) <= 40 else name[:39] + '…')
        self.clone_source.setToolTip(name)
        self.clone_source.updateGeometry()
        self.clone_source.setEnabled(found is not None)
        self.clone_time.set_value('locked' if locked else 'follow')
        self.clone_time.buttons['follow'].setEnabled(found is None or clone.can_follow())
        self.number_fields['shift'].setVisible(not locked)
        self.clone_aligned.setChecked(self.pen.clone['aligned'])
        if clone.trouble:
            note = clone.trouble
        elif clone.point is None:
            note = tr('先按住 Alt 在画面上点一下，选从哪里取')
        elif locked and clone.held_ms is not None:
            note = tr('一直用 {seconds} 秒那一格').format(seconds=f'{clone.held_ms / 1000:.2f}')
        else:
            note = ''
        self.clone_note.setText(note)
        self.clone_note.setVisible(bool(note))

    def _source_changed(self):
        if self.editor.tool == 'clone' and self.card.isVisible() and not self.chosen:
            self._show_source()

    def _source_menu(self):
        from PySide6.QtWidgets import QMenu
        clone, menu = self.editor.clone, QMenu(self.clone_source)
        now = clone.source()
        for clip, name in clone.choices():
            action = menu.addAction(name, lambda clip=clip: clone.choose(clip.id))
            action.setCheckable(True)
            action.setChecked(now is not None and clip.id == now[0].id)
        menu.exec(self.clone_source.mapToGlobal(self.clone_source.rect().bottomLeft()))

    def _show_appear(self, layer, _usable):
        stroke, pen = self._shown(), self.pen
        framed = layer['doc']['sheet'] is not None and stroke is None       # its cell says when a new stroke shows
        kind = stroke['duration'] if stroke is not None else 'constant' if framed else pen.duration
        for name, tile in self.appear_tiles.items():
            tile.set_lit(name == kind)
        self.appear_grid.setVisible(not framed)
        self.appear_fields['start'].setVisible(stroke is not None and kind != 'constant')
        self.appear_fields['speed'].setVisible(kind == 'write_on')
        self.appear_fields['seconds'].setVisible(kind == 'custom')
        self.appear_row.setVisible(kind != 'constant')
        name = self._lone_name()
        self.lone.setVisible(name is not None)
        if name is not None and not self.lone.isSliderDown():
            low, high = LONE[name]
            blocked = self.lone.blockSignals(True)
            self.lone.setRange(low, high)
            self.lone.setValue(round(self.spins[name].value() * LONE_STEPS[name]))
            self.lone.blockSignals(blocked)
        seconds = cp.recorded_ms(stroke) / stroke['speed'] / 1000 if stroke is not None else None
        self.number_fields['speed'].setToolTip(tr('100% 是画多快就写多快') if seconds is None else tr('写完用 {seconds} 秒').format(seconds=f'{seconds:.1f}'))
        self.trim_row.setVisible(stroke is not None)
        if stroke is not None:
            trim, ms = layer['doc']['trims'].get(stroke['id']), self.source_ms()
            for side in ('start', 'end'):
                rows = trim['keys'].get(side) if trim is not None else None
                state = 'none' if not rows else 'on' if any(row[0] == ms for row in rows) else 'anim'
                self.diamonds[f'trim.{side}'].set_state(state)
                self.number_fields[f'trim.{side}'].set_state(state)
        self.write_row.setVisible(bool(self.strokes_here()))

    def _lone_name(self):
        """The number of a new stroke that stands alone on its row (a chosen stroke has its start beside it)."""
        if self._shown() is not None:
            return None
        return {'write_on': 'speed', 'custom': 'seconds'}.get(self.pen.duration)

    def _lone_slid(self, value):
        name = self._lone_name()
        if name is not None:
            self.spins[name].setValue(value / LONE_STEPS[name])

    def _show_frames(self, layer, usable):
        sheet, onion = layer['doc']['sheet'], self.onion
        self.sheet_on.setChecked(sheet is not None)
        self.number_fields['fps'].setEnabled(usable)
        for widget in (self.after_row, self.onion_row, self.onion_strength):
            widget.setVisible(sheet is not None)
        if sheet is not None:
            self.after.set_value(sheet['after'])
            self.onion_on.setChecked(onion['on'])
            for widget in (*self.onion_parts, self.onion_strength):
                widget.setEnabled(onion['on'])
            if not self.onion_strength.slider.isSliderDown():
                self.onion_strength.show_value(round(onion['opacity'] * 100))
