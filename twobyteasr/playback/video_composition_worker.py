"""Latest decoded layers -> off-GUI QImage raster -> native upload mailbox."""
from collections import deque
from . import adjustment_transform, color_grading_engine, layer_crop, space_composer
from . import puppet_layer
from . import content_layer, layer_shutter, unified_render
from . import matte_paint
from .live_effects import LiveEffects, staged
from .video_effects_engine import later
from ..media import redaction
from ..timeline import clip_matte, layer3d, parenting
from ..timeline.studio_transitions import transition_effect
from ..timeline.video_keyframes import sampled_effects, sampled_transform
import threading
import time
import numpy as np
from PySide6.QtCore import QRect,QRectF,Qt
from PySide6.QtGui import QImage,QPainter,QTransform


def faded(layer, ahead):
    """``layer`` with its fades and simple transition looks ``ahead`` ms after the last sync."""
    envelopes, opacity, at = layer['fades']
    moved = transition_effect(envelopes, at+ahead)
    opacity *= moved['opacity']
    layer = dict(layer, transform=dict(layer['transform'], opacity=opacity))
    if layer.get('keyframe_source') is not None:
        base, effects = layer['keyframe_source']
        layer['keyframe_source'] = dict(base, opacity=opacity), effects
    fx = layer.get('transition_fx') or {}
    if 'opacity' in fx:
        layer['transition_fx'] = dict(fx, **moved)
    elif 'opacity' in (fx.get('prior') or {}):
        layer['transition_fx'] = dict(fx, prior=dict(fx['prior'], **moved))
    return layer


def stage_cuts(layer):
    """Masks make parts of the picture transparent before its effects."""
    return bool(layer.get('picture_masks') or layer['effects'].get('object_masks'))


REPLAY_FROM_MS = 8.     # half of what a 60 fps film has for one picture
PLACED_BYTES = 96*1024*1024


def still_key(layer, frame):
    """What a sampled layer's picture depends on while nothing in it moves with the film, else None.

    Equal keys mean equal pixels: the decoded frame itself, every value the painter reads, and for masks,
    redaction boxes and content layers the moment they stand at. Values that move (keys, parents, cameras)
    are already worked out in ``layer`` and make another key; effects, transitions, puppets and fades are
    never taken for still, nor is a subject in front of the captions (its raster has its own owner).
    """
    transform = layer.get('transform') or {}
    effects = layer['effects']
    if (not layer.get('one_frame') or layer.get('transition_fx') or layer.get('fades') or layer.get('shields')
            or 'puppet_ms' in layer or puppet_layer.has_puppet(effects) or clip_matte.any_in(effects)
            or layer.get('render_cache_key') or transform.get(parenting.FOLLOW) or transform.get(layer3d.CAMERA)):
        return None
    content = None
    if 'content_ms' in layer:
        content = content_layer.frame_key(effects, layer['content_ms'], frame_ms=layer_shutter.frame_of(layer))
        if content is not None and content[0] == 'failed':
            return None
    return _Same(frame), transform, effects, layer.get('picture_masks'), layer.get('mask_moments'), \
        layer.get('redaction_places'), content, layer.get('source_w'), layer.get('source_h'), layer.get('crop_applied')


class _Same:
    """One object, equal only to itself and alive as long as a key names it (its pixels are never compared)."""
    __slots__ = ('it',)

    def __init__(self, it):
        self.it = it

    def __eq__(self, other):
        return isinstance(other, _Same) and self.it is other.it

    __hash__ = None


class PlacedStills:
    """Still layers above a running film, drawn once where they stand, without their clear border.

    One picture per clip: a value that changes makes another key, which replaces it, and a clip that is not
    in the picture any more loses its. A layer has to stand still for two pictures before it is kept, so one
    that moves is never drawn twice. Together they stay within ``PLACED_BYTES``.
    """

    def __init__(self, limit=None):
        self.limit = PLACED_BYTES if limit is None else limit
        self.entries = {}       # clip id -> [key and canvas, picture or None, its place]
        self.drawn = 0
        self.asked = None

    @property
    def bytes(self):
        return sum(entry[1].sizeInBytes() for entry in self.entries.values() if entry[1] is not None)

    def keep(self, keys):
        for clip_id in [clip_id for clip_id in self.entries if keys.get(clip_id) is None]:
            del self.entries[clip_id]

    def get(self, clip_id, key, canvas):
        self.asked = None
        if key is None:
            return None
        key = key, canvas
        entry = self.entries.get(clip_id)
        if entry is None or entry[0] != key:
            self.entries[clip_id] = [key, None, None]
            return None
        if entry[1] is None:
            self.asked = clip_id
            return None
        return entry[1], entry[2]

    def wanted(self, clip_id):
        return self.asked is not None and self.asked == clip_id

    def draw(self, clip_id, pixels, local, matrix, canvas):
        from PySide6.QtCore import QPoint
        self.asked = None
        area = matrix.mapRect(local).toAlignedRect().adjusted(-1, -1, 1, 1).intersected(QRect(0, 0, *canvas))
        if area.isEmpty():
            self.entries[clip_id][1:] = QImage(), QPoint()
            return
        if self.bytes+area.width()*area.height()*4 > self.limit:
            return
        picture = QImage(area.size(), QImage.Format_ARGB32_Premultiplied)
        picture.fill(Qt.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setTransform(matrix*QTransform.fromTranslate(-area.x(), -area.y()))
        painter.drawImage(local, pixels)
        painter.end()
        alpha = np.frombuffer(picture.constBits(), np.uint8).reshape(picture.height(), picture.bytesPerLine())[:, 3::4]
        rows, columns = np.flatnonzero(alpha.any(axis=1)), np.flatnonzero(alpha.any(axis=0))
        self.drawn += 1
        if not len(rows):
            self.entries[clip_id][1:] = QImage(), QPoint()
            return
        seen = QRect(int(columns[0]), int(rows[0]), int(columns[-1]-columns[0])+1, int(rows[-1]-rows[0])+1)
        self.entries[clip_id][1:] = picture if seen == picture.rect() else picture.copy(seen), area.topLeft()+seen.topLeft()


class VideoCompositionWorker:
    def __init__(self,publish):
        self.publish=publish;self.condition=threading.Condition();self.state=None;self.frames={}
        self.shown={}                   # clip id -> (the frame before, the frame drawn last)
        from .frame_replay import FrameReplay
        self.replay = FrameReplay()
        self.live=LiveEffects(playing=True)
        # Frames with 3D layers. Playback never waits for the graphics adapter: until it is open they are drawn flat.
        self.space=space_composer.Composer('playback',wait=False,ready=self._redraw)
        self.mattes=matte_paint.Mattes('playback',wait=False,ready=self._redraw)       # 轨道遮罩
        self.matte_frame=None           # those of the frame being drawn (``foreground`` wants them)
        self.pace=space_composer.Pace() # such frames are drawn smaller while they take too long
        self.still=None                 # (what the last picture was made of, it, its place), while nothing in it moves
        self.still_count=0              # pictures of a moment that needed no drawing
        self.placed=PlacedStills()
        self.flat_ms=0.                 # what a flat picture took to draw lately
        self.dirty=False;self.closed=False;self.version=0;self.signature=None
        self.projected = {}
        self.samples=deque(maxlen=1200)
        self.submitted_count = 0
        self.pair_waits = self.pair_timeouts = 0
        self.rendered_count = 0
        self.invalidated_count = 0
        self.thread=threading.Thread(target=self._run,daemon=True,name='video-raster-compositor');self.thread.start()

    def configure(self,state):
        layers = state['layers'] if state else ()
        streams = {x['clip_id']: (x['path'], x['generation'], x.get('decode_epoch')) for x in layers}
        signature = (state['size'], state['display_rect'], state['base'], state.get('publication_epoch'),
                     state.get('model_epoch'),state.get('replay_epoch'),tuple(streams.items()),
                     state.get('caption_track'),state.get('unified_stack')) if state else None
        with self.condition:
            if signature != self.signature:
                self._announced_track = None
                self.version += 1
                self.signature = signature
                self.frames = {key: frame for key, frame in self.frames.items()
                               if streams.get(key) == (frame.path, frame.generation, frame.epoch)}
                self.dirty = True
            if (state is not None and self.state is not None and layers and state['project_ms'] != self.state['project_ms']
                    and all(layer.get('one_frame') for layer in layers)
                    and any(state.get('caption_track') or layer.get('keyframe_source') or (layer.get('transform') or {}).get(parenting.FOLLOW)
                            or layer.get('transition_fx') or puppet_layer.has_puppet(layer.get('effects'))
                            or content_layer.moves(layer.get('effects'))
                            or redaction.places(layer.get('effects'), layer['source_ms']) != redaction.places(before.get('effects'), before['source_ms'])
                            for layer, before in zip(layers, self.state['layers']))):
                self.dirty = True       # no decoded frame will wake an animated or carried colour matte
            self.state = state
            if state is None:           # paused or gone: nothing to keep pictures for
                self.still,self.placed=None,PlacedStills()
            if state is not None and self.dirty:
                self.condition.notify()

    def latest_frame(self, clip_id):
        with self.condition:
            return self.frames.get(clip_id)

    @staticmethod
    def _clock(state, current):
        """Project time of the pictures about to be drawn: the lowest layer with a running film tells it."""
        for layer, frame in current:
            if not layer.get('one_frame') and 'source_ms' in layer:
                if (getattr(frame, 'render_info', None) or {}).get('first'):
                    return state['project_ms']
                return state['project_ms'] + (frame.pts_ms-layer['source_ms'])/float(layer.get('playback_rate') or 1.)
        return state['project_ms']

    @staticmethod
    def _sample(layer, frame, ahead=0.):
        """``layer`` at its frame's time. A one-frame layer has no such time: it is ``ahead`` ms after the last sync.
        Parents are always taken ``ahead`` ms after the sync, so all children of one parent agree."""
        if layer.get('fades') and ahead:
            layer = faded(layer, ahead)
        stamp = (layer['source_ms'] + ahead*float(layer.get('playback_rate') or 1.) if layer.get('one_frame')
                 else frame.pts_ms)
        if ahead:
            layer = staged(layer, lambda stage: later(stage, ahead, stamp))
        if (layer.get('transition_fx') or {}).get('color_pass'):
            layer = dict(layer, transition_fx=color_grading_engine.later(layer['transition_fx'], ahead, stamp))
        masks = layer.get('one_frame') and (*layer.get('picture_masks', ()), *layer.get('shields', ()))
        if masks:       # its frame says nothing of the time its masks are at
            layer = dict(layer, mask_ms=stamp, mask_moments=tuple(mask.moment(stamp) for mask in masks))
        if layer.get('one_frame') and layer['effects'].get('redactions'):
            layer = dict(layer, redaction_ms=stamp, redaction_places=redaction.places(layer['effects'], stamp))
        if layer['effects'].get('dual_view'):
            layer = dict(layer, dual_ms=stamp)
        if content_layer.KEY in layer['effects']:
            layer = dict(layer, content_ms=stamp)
        if puppet_layer.KEY in layer['effects']:
            # ``puppet_scale`` may make its picture smaller: it stands where the decoded picture would.
            layer = dict(layer, puppet_ms=stamp, picture_size=puppet_layer.sheet_size(layer['effects'], frame.width, frame.height))
        source = layer.get('keyframe_source')
        if (layer.get('transform') or {}).get(parenting.FOLLOW) or (layer.get('transform') or {}).get(layer3d.CAMERA):
            layer = dict(layer, transform=parenting.later(layer['transform'], ahead))
            if source is not None:
                source = parenting.later(source[0], ahead), source[1]
            elif (layer.get('transition_fx') or {}).get('catalog'):
                fx = layer['transition_fx']
                layer['transition_fx'] = dict(fx, catalog=dict(fx['catalog'], transform=layer['transform']))
        if source is None:
            return layer
        base, effects = source
        sampled = sampled_effects(effects, stamp)
        transform = sampled_transform(base, effects, stamp)
        fx = layer.get('transition_fx') or {}
        if effects.get('video_keyframes', {}).get('opacity'):
            transform = dict(transform, opacity=transform['opacity'] * fx.get('opacity', 1.))
        if layer.get('frame_ms'):
            fx = layer_shutter.with_motion(fx, adjustment_transform.layer_motion(layer, base, effects, stamp), effects)
        return staged(dict(layer, effects=sampled, transform=transform, transition_fx=fx),
                      lambda stage: dict(stage, stack=sampled.get('fxStack', []), transform=transform))

    def _shown_live(self, layer, frame):
        """``layer`` drawn by ``live_effects``, with the film's previous picture for effects that look back."""
        key = layer['clip_id']
        before, last = self.shown.get(key, (None, None))
        if last is not frame:
            same = last is not None and (last.path, last.generation, last.epoch) == (frame.path, frame.generation, frame.epoch)
            before = last if same else None
            self.shown[key] = before, frame

        effects = layer['effects']
        opaque = (getattr(frame, 'opaque', False) and not stage_cuts(layer) and layer_crop.of(effects) is None
                  and not (effects.get('chromaKey') or {}).get('enabled') and effects.get('fxLayer') != 'adjustment'
                  and 'puppet_ms' not in layer and 'content_ms' not in layer)

        def change(stage):
            stage = dict(stage, live=self.live, opaque=opaque)
            if 'history' in stage:      # never read the file while playing
                stage['before'] = None if before is None else VideoCompositionWorker._pixels(layer, before)
            return stage
        return staged(layer, change)

    @staticmethod
    def _pixels(layer, frame):
        fmt = QImage.Format_ARGB32_Premultiplied if getattr(frame,'opaque',False) else QImage.Format_ARGB32
        image = QImage(frame.pixels, frame.width, frame.height, frame.width*4, fmt)
        if 'content_ms' in layer:
            image = content_layer.layer_picture(image, layer['effects'], layer['content_ms'], frame_ms=layer_shutter.frame_of(layer), view=layer.get('vector_view'))
        if 'puppet_ms' in layer:
            return puppet_layer.layer_picture(image, layer['effects'], layer['puppet_ms'],
                                              scale=layer.get('puppet_scale', 1.), source_size=(layer.get('source_w'), layer.get('source_h')))
        return image

    def receive(self,clip_id,frame):
        with self.condition:
            if not self.state or self.closed:return
            expected=next((layer for layer in self.state['layers'] if layer['clip_id']==clip_id),None)
            if expected is None or frame.generation!=expected['generation'] or frame.path!=expected['path']:return
            if expected.get('decode_epoch') is not None and frame.epoch!=expected['decode_epoch']:return
            old=self.frames.get(clip_id)
            if old and old.generation==frame.generation and old.epoch==frame.epoch and old.pts_ms>=frame.pts_ms:return
            self.frames[clip_id]=frame;self.dirty=True;self.condition.notify()

    def _redraw(self):
        with self.condition:
            self.dirty=True;self.condition.notify()

    def close(self):
        with self.condition:self.closed=True;self.state=None;self.frames={};self.condition.notify()

    def _submit(self, image, rect, context):
        context['full_picture'] = bool(self.state and tuple(self.state['display_rect']) == rect.getRect())
        context['raster'] = dict(width=image.width(), height=image.height(),
            stride=image.bytesPerLine(), bytes=image.sizeInBytes(), display_rect=rect.getRect())
        context['submitted_at'] = time.perf_counter()
        if self.publish(image, rect, context) is not False:
            track = self.state.get('caption_track') if self.state else None
            if track is not None and track is not getattr(self, '_announced_track', None) and self.state.get('caption_submitted'):
                self._announced_track = track
                self.state['caption_submitted'](track)
            self.submitted_count += 1
            self.samples.append(context)
            return True
        return False

    @staticmethod
    def _display_rect(state, area):
        """Map a canvas-space area to the device-pixel rectangle mpv draws."""
        x,y,w,h=state['display_rect'];width,height=state['size']
        sx,sy=w/max(1,width),h/max(1,height)
        left,top=round(x+area.left()*sx),round(y+area.top()*sy)
        return QRect(left,top,max(1,round(x+area.right()*sx)-left),max(1,round(y+area.bottom()*sy)-top))

    @staticmethod
    def _frame_context(layer, frame):
        result = dict(clip_id=layer['clip_id'],pts_ms=frame.pts_ms,generation=frame.generation,
            requested_ms=frame.requested_ms,
            decode_epoch=frame.epoch,codec_decoded_at=frame.codec_decoded_at,
            decoded_at=frame.decoded_at,received_at=frame.received_at,
            published_at=frame.published_at,write_started_at=frame.write_started_at)
        if frame.costs:
            result['pixel_costs'] = frame.costs
        return result

    def foreground(self, state, current):
        return None

    def _still_picture(self, state, current, version):
        """What the whole picture depends on when nothing in it moves with the film, else None.

        A cutout, a title or a photo above the film is the same picture for all of its clip. It used to be
        drawn, copied and sent to the player again for each frame of the film (2026-12-23).
        """
        if (len(current) != len(state['layers']) or state.get('chapter_bar') or state.get('verify_block')
                or (state.get('background') or {}).get('image') or matte_paint.marked(state['layers'])
                or space_composer.wants(layer for layer,_ in current)):
            return None
        keys = [still_key(layer, frame) for layer,frame in current]
        if None in keys:
            return None
        return (version, state['size'], state['display_rect'], state['base'], state.get('publication_epoch'),
                state.get('background'), *keys)

    def _run(self):
        from .video_compositor import layer_geometry,apply_chroma_key,redacted_frame,_BLEND_COMPOSITION_MODES
        from . import blend_modes
        import math
        buffers = deque(maxlen=3);began=None
        previous_still = None
        waiting_version = None
        waiting_until = 0.
        timer = None
        timer_available = True
        while True:
            with self.condition:
                driving = (self.state or {}).get('still_clock')
                delay = None
                if driving:
                    clock,epoch,fps,boundary = driving
                    now_ms = clock.precise_presentation_ms()
                    delay = min(.05,max(.001,((math.floor(now_ms*fps/1000)+1)*1000/fps-now_ms)/
                                            (1000*max(.01,clock._playback_rate))))
                if driving and not self.dirty and not self.closed and timer_available:
                    if timer is None:
                        from .windows_poll_timer import HighResolutionPollTimer
                        try:
                            timer=HighResolutionPollTimer()
                        except OSError:
                            timer_available=False
                    if timer is not None:
                        self.condition.release()
                        try:
                            timer.wait(delay)
                        finally:
                            self.condition.acquire()
                else:
                    self.condition.wait_for(lambda:self.closed or (self.state is not None and self.dirty),delay)
                if self.closed:
                    if timer is not None:timer.close()
                    return
                if not self.state:continue
                state=self.state;frames=dict(self.frames);version=self.version;self.dirty=False
            model_epoch=state.get('model_epoch')
            if model_epoch is not None and model_epoch.is_set():
                continue
            width,height=state['size'];start=time.perf_counter()
            since,began=(start-began)*1000 if began is not None else 1e9,start
            current=[(layer,frames.get(layer['clip_id'])) for layer in state['layers']]
            current=[(layer,frame) for layer,frame in current if frame is not None and frame.generation==layer['generation']
                     and frame.path==layer['path'] and (layer.get('decode_epoch') is None or frame.epoch==layer['decode_epoch'])]
            moment=self._clock(state,current)
            if driving := state.get('still_clock'):
                clock,epoch,fps,boundary = driving
                if clock.generation!=epoch or clock._paused or clock._presentation_held:
                    continue
                index=math.floor(clock.precise_presentation_ms()*fps/1000)
                moment=index*1000/fps
                # Advance only within the plan's current clip/transition interval.
                if (moment<state['project_ms']-1000/fps or moment>=boundary
                        or any(not l['timeline_in_ms']<=moment<l['timeline_out_ms'] for l,_ in current)):
                    continue
                serial=(version,epoch,index,tuple(id(f) for _,f in current))
                if previous_still==serial:
                    continue
                previous_still=serial
            else:
                previous_still=None
            ahead=moment-state['project_ms']
            if unified_render.enabled():
                image = unified_render.playing(self, state, current, moment)
                if image is unified_render.WAIT_FOR_LAYERS:
                    # Followers arrive independently. Never mix N+1 on one
                    # track with N on the other merely because it arrived
                    # first. Wake on delivery or revocation, with a bounded
                    # grace period for a stalled decoder before fallback.
                    if waiting_version != version:
                        waiting_version = version
                        waiting_until = start + min(.1, max(.04, 2.5/(state.get('render_fps') or 30.)))
                    remaining = waiting_until-time.perf_counter()
                    if remaining > 0:
                        self.pair_waits += 1
                        with self.condition:
                            self.condition.wait_for(
                                lambda: self.closed or self.dirty or self.state is not state, timeout=remaining)
                            if not self.closed and self.state is not None:
                                self.dirty = True
                        continue
                    self.pair_timeouts += 1
                    unified_render._route(self, 'play', 'legacy: timed out waiting for matching layer PTS')
                    image = None
                else:
                    waiting_version = None
                if image is not None:
                    self.still = None
                    rendered = time.perf_counter()
                    context = dict(caller='video_compositor_worker', project_ms=round(moment),
                                   publication_epoch=state.get('publication_epoch'), unified_wgpu=True,
                                   layers=[self._frame_context(layer, frame) for layer, frame in current],
                                   compose_start=start, compose_end=rendered, composition_ms=(rendered-start)*1000)
                    with self.condition:
                        self.rendered_count += 1
                        if version != self.version:
                            self.invalidated_count += 1
                        elif not self.closed and self.state is not None and not (model_epoch and model_epoch.is_set()):
                            self._submit(image, QRect(*state['display_rect']), context)
                    continue
            current=[(self._sample(layer,frame,ahead),frame) for layer,frame in current]
            samples_for_key = current
            still=self._still_picture(state,current,version) if current and not state.get('caption_track') else None
            held,self.still=self.still,None
            if still is not None and held is not None and held[0]==still:
                # The very same picture object: the player's thread sees that it has it already.
                self.still=held
                _,image,rect,kept=held
                with self.condition:
                    if version==self.version and not self.closed and self.state is not None and not (model_epoch and model_epoch.is_set()):
                        self.still_count += 1
                        self._submit(image,rect,dict(kept,project_ms=round(moment),compose_start=start,
                            compose_end=time.perf_counter(),composition_ms=(time.perf_counter()-start)*1000,still=True))
                continue
            current=[(self._shown_live(layer,frame),frame) for layer,frame in current]
            self.shown={key:value for key,value in self.shown.items() if key in frames}
            if not current or (state['base'] and current[0][0]['clip_id'] != state['layers'][0]['clip_id']):
                continue  # a missing base must never publish the black clear colour
            if matte_paint.marked(state['layers']) and matte_paint.waiting(state['layers'],{layer['clip_id'] for layer,_ in current}):
                continue  # a layer without its matte yet would flash up whole: keep the last picture
            # A single opaque, unrotated follower inside the canvas already is
            # the final raster at any scale/position (picture-in-picture too).
            # Let mpv's GPU scale and place it instead of resampling it through
            # QPainter into a full-canvas transparent image every frame.
            direct=None;drawn=state
            in_space=space_composer.wants(layer for layer,_ in current)
            from .render_cache_settings import options
            import os
            enabled, mib, _ = options()
            limit = mib*1024**2 if enabled else 0
            self.replay.limit(limit)
            quality = self.live.quality_losses,color_grading_engine.paint_failures()
            # Knowing a picture again costs a digest of the film's pixels and room to keep it. A flat one that
            # is drawn in less than half a frame is drawn: kept, it took longer and filled the memory (2026-12-23).
            key = self.replay.key(state,samples_for_key,state['project_ms']+ahead) if (
                enabled and not state.get('caption_track') and state.get('full_preview',True) and still is None
                and (in_space or len(current)>1 and self.flat_ms>REPLAY_FROM_MS)) else None
            hit = self.replay.get(key)
            verify = bool(hit and os.environ.get('TWOBYTEASR_RENDER_CACHE')=='verify' and self.replay.hits%30==0)
            if hit and not verify:
                cached, rect = hit
                with self.condition:
                    if version==self.version and not self.closed and self.state is not None and not (model_epoch and model_epoch.is_set()):
                        self.rendered_count += 1
                        self._submit(self.replay.diagnostic(cached),rect,dict(caller='video_compositor_worker',
                            project_ms=round(moment),publication_epoch=state.get('publication_epoch'),
                            layers=[self._frame_context(l,f) for l,f in current], compose_start=start,
                            compose_end=time.perf_counter(),composition_ms=(time.perf_counter()-start)*1000,
                            frame_replay=True))
                continue
            composed_from=time.perf_counter()
            if in_space and not state.get('full_preview', True) and self.pace.scale<1. and not verify:
                # As if the monitor were that much smaller: the player stretches the picture back.
                width,height=max(2,round(width*self.pace.scale)),max(2,round(height*self.pace.scale))
                drawn=dict(state,size=(width,height))
            canvas=QRectF(0,0,width,height)
            space=self.space.frame(width,height,opaque=bool(state['base'])) if in_space else None
            if len(state['layers'])==1 and len(current)==1 and not state['base'] and space is None:
                layer,frame=current[0]
                transform=layer['transform']
                if (not content_layer.vector(layer['effects']) and float(transform.get('rotation',0.))%360==0 and float(transform.get('opacity',1.))>=1.
                        and layer['effects'].get('blendMode','normal')=='normal'
                        and not (layer['effects'].get('chromaKey') or {}).get('enabled')
                        and not layer['effects'].get('redactions')
                        and not layer['effects'].get('dual_view') and layer_crop.of(layer['effects']) is None and not transform.get(parenting.FOLLOW)
                        and not layer.get('transition_fx') and not clip_matte.any_in(layer['effects'])):
                    local,matrix=layer_geometry(width,height,layer,*layer.get('picture_size', (frame.width,frame.height)))
                    placed=matrix.mapRect(local)
                    if canvas.adjusted(-.5,-.5,.5,.5).contains(placed) and placed.width()>=1 and placed.height()>=1:
                        direct=(layer,frame,placed)
            if direct:
                layer,frame,placed=direct
                image=self._pixels(layer,frame)
                if image.format()==QImage.Format_ARGB32:     # mpv wants premultiplied: soft edges came out solid and bright (2026-12-11)
                    image=image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
                context=dict(caller='video_compositor_worker',project_ms=state['project_ms'],publication_epoch=state.get('publication_epoch'),
                    compose_start=start,compose_end=time.perf_counter(),composition_ms=(time.perf_counter()-start)*1000,
                    direct_gpu_scale=True,layers=[self._frame_context(layer,frame)])
                with self.condition:
                    self.rendered_count += 1
                    if layer.get('render_cache_key'):
                        image = self.replay.diagnostic(image)
                        context['render_chunk'] = layer['render_cache_key']
                        context['project_ms'] = round(state['project_ms']+ahead)
                    if version != self.version:
                        self.invalidated_count += 1
                    elif not self.closed and self.state is not None and not (model_epoch and model_epoch.is_set()):
                        rect=self._display_rect(state,placed)
                        if self._submit(image,rect,context) and still is not None and not layer.get('render_cache_key'):
                            self.still=still,image,rect,context
                continue
            # Paint only the area the layers can touch. A transparent canvas
            # outside that box carried no pixels but still cost a full-size
            # fill, a full-size mmap write and a full-size mpv texture upload.
            region=QRect(0,0,width,height)
            if not state['base'] and space is None and not any(layer.get('transition_fx') or content_layer.vector(layer['effects']) for layer,_ in current):
                # A layer in space can reach anywhere on the canvas; so can
                # transition looks (push, zoom, ...), which move pixels beyond the
                # layer's resting geometry; they keep the full canvas.
                touched=QRectF()
                for layer,frame in current:
                    local,matrix=layer_geometry(width,height,layer,*layer.get('picture_size', (frame.width,frame.height)))
                    touched=touched.united(matrix.mapRect(local))
                region=touched.intersected(canvas).toAlignedRect().intersected(region)
                if region.isEmpty():region=QRect(0,0,1,1)
            image = buffers.popleft() if len(buffers) == buffers.maxlen else QImage()
            if image.size() != region.size():
                image = QImage(region.size(), QImage.Format_ARGB32_Premultiplied)
            buffers.append(image)
            image.fill(Qt.black if state['base'] else Qt.transparent)
            painter=QPainter(image);painter.setRenderHint(QPainter.SmoothPixmapTransform)
            offset=QTransform.fromTranslate(-region.x(),-region.y())
            presented=[];backdrop=state.get('background') if state['base'] else None
            # The layers that cut others come first, on their own (``matte_paint``); without any this is ``current``.
            self.matte_frame=mattes=self.mattes.frame([layer for layer,_ in current],(width,height),(region.width(),region.height()),
                                                      moment,region.getRect())
            stack=[(layer,frame,False) for layer,frame in current]
            if mattes is not None:
                pictures={layer['clip_id']:frame for layer,frame in current}
                stack=[(layer,pictures[layer['clip_id']],as_matte) for layer,as_matte in mattes.passes([layer for layer,_ in current])]
            stills=({} if still is not None or mattes is not None or space is not None else
                    {layer['clip_id']:still_key(layer,frame) for layer,frame in samples_for_key})
            placed_stills=self.placed
            placed_stills.keep(stills)
            for layer,frame,as_matte in stack:
                shown=placed_stills.get(layer['clip_id'],stills.get(layer['clip_id']),(width,height)) if backdrop is None else None
                if shown is not None:
                    picture,at=shown
                    if not picture.isNull():
                        painter.save();painter.setOpacity(max(0,min(1,float(layer['transform'].get('opacity',1)))))
                        painter.drawImage(at-region.topLeft(),picture);painter.restore()
                    presented.append(self._frame_context(layer,frame))
                    continue
                local,matrix=layer_geometry(width,height,layer,*layer.get('picture_size', (frame.width,frame.height)))
                view=content_layer.viewport(layer['effects'],local,matrix,width,height)
                if view is not None:
                    layer=dict(layer,vector_view=view)
                pixels=self._pixels(layer,frame)
                effects=layer['effects'];chroma=effects.get('chromaKey')
                if effects.get('redactions'):
                    pixels=redacted_frame(pixels,effects,layer.get('redaction_ms',frame.pts_ms),layer.get('source_w') or 0,layer.get('source_h') or 0)
                if backdrop is not None and not as_matte:
                    # 画布背景 (the base is composed, so the region is the whole canvas): same painter as export.
                    from .canvas_background import paint as paint_backdrop
                    paint_backdrop(painter,width,height,backdrop,puppet_layer.backdrop_picture(pixels,effects));backdrop=None
                    if space is not None:space.backdrop_painted()
                if isinstance(chroma,dict) and chroma.get('enabled') and not puppet_layer.video_texture(effects):
                    pixels=apply_chroma_key(pixels,chroma)
                pixels=layer_crop.picture(pixels,layer,layer.get('dual_ms'))
                local=content_layer.drawing_box(local,view)
                mode=_BLEND_COMPOSITION_MODES.get(effects.get('blendMode','normal'),QPainter.CompositionMode_SourceOver)
                if placed_stills.wanted(layer['clip_id']) and mode==QPainter.CompositionMode_SourceOver:
                    placed_stills.draw(layer['clip_id'],pixels,local,matrix,(width,height))
                matrix=matrix*offset
                if mattes is not None and mattes.paint(painter,layer,as_matte,pixels,local,matrix,mode=mode,fx=layer.get('transition_fx') or None,
                                                       opacity=float(layer['transform'].get('opacity',1)),
                                                       stamp=(frame.pts_ms,frame.generation),space=space):
                    if as_matte and not clip_matte.hidden(effects):continue
                elif space is not None:
                    space.add(layer,pixels,local,matrix,opacity=float(layer['transform'].get('opacity',1)),mode=mode,
                              fx=layer.get('transition_fx') or None,stamp=(frame.pts_ms,frame.generation))
                elif layer.get('transition_fx'):
                    from .transition_looks import paint_with_effects
                    paint_with_effects(painter,(width,height),pixels,local,matrix,layer['transition_fx'],
                                       opacity=float(layer['transform'].get('opacity',1)),mode=mode)
                else:
                    painter.save();painter.setOpacity(max(0,min(1,float(layer['transform'].get('opacity',1)))))
                    painter.setTransform(matrix);blend_modes.draw(painter,local,pixels,mode);painter.restore()
                presented.append(self._frame_context(layer,frame))
            if mattes is not None:presented=[self._frame_context(layer,frame) for layer,frame in current]     # a matte nothing uses now too
            painter.end()
            if space is not None:
                space.finish(image)
                if self.space.last.get('engine'):
                    import math
                    sizes={}
                    for identity,quad in space.outlines.items():
                        if len(quad)!=4:continue
                        edges=[math.hypot(quad[i].x()-quad[(i+1)%4].x(),quad[i].y()-quad[(i+1)%4].y()) for i in range(4)]
                        sizes[identity]=(model_epoch, moment,max(edges[0],edges[2])/width,max(edges[1],edges[3])/height)
                    self.projected=sizes
                if self.space.last.get('engine') and not state.get('full_preview', True):self.pace.took((time.perf_counter()-start)*1000,since)
                else:self.pace.reset()  # drawn flat: exactly what a film without 3D layers gets
            if state.get('chapter_bar') is not None and state['base']:
                # 章节进度条 at this picture's own time, over the clips and under the captions.
                from .chapter_progress_bar import paint_on
                paint_on(image, state['chapter_bar'], float(state['project_ms'] + ahead),
                         origin=(region.x(), region.y()), size=(width, height))
            if state.get('caption_track'):
                state['caption_track'].paint(image, moment)
            foreground = self.foreground(state, current)
            if state.get('verify_block') and len(current)==len(state['layers']):
                from .render_cache_verify import verify as verify_block
                verify_block(self,state,moment,image)
            rendered=time.perf_counter()
            if space is None and len(current)>1:
                self.flat_ms=(rendered-composed_from)*1000*.3+self.flat_ms*.7
            with self.condition:
                if presented:
                    self.rendered_count += 1
                    self.invalidated_count += int(version != self.version)
                if not self.closed and self.state is not None and version==self.version and presented and not (model_epoch and model_epoch.is_set()):
                    context=dict(caller='video_compositor_worker',project_ms=state['project_ms'],
                        publication_epoch=state.get('publication_epoch'),
                        compose_start=start,compose_end=rendered,layers=presented,composition_ms=(rendered-start)*1000)
                    if len(current)==1 and current[0][0].get('render_cache_key'):
                        context['render_chunk'] = current[0][0]['render_cache_key']
                        context['project_ms'] = round(state['project_ms']+ahead)
                        image = self.replay.diagnostic(image)
                    if in_space:context['space_scale']=width/max(1,state['size'][0])
                    # The queue put is nonblocking. Serialize it with revoke so
                    # an old raster cannot acquire the next visibility epoch.
                    rect = self._display_rect(drawn,QRectF(region))
                    if (key and quality==(self.live.quality_losses,color_grading_engine.paint_failures())
                            and foreground is None and (width,height)==state['size'] and (not in_space or
                            self.space.last.get('engine') and not self.space.last.get('reason') and not self.space.last.get('missing'))):
                        if verify and (hit[0] != image or hit[1] != rect):
                            import logging
                            logging.getLogger(__name__).warning('Cached preview differs from the live raster; evicting')
                            self.replay.limit(0)
                        else:
                            self.replay.put(key,image,rect,limit)
                    picture = QImage(image)
                    submitted = self._submit(picture,rect,context)
                    if submitted and still is not None and foreground is None and not context.get('render_chunk'):
                        self.still = still,picture,rect,context
                    if submitted and foreground is not None:
                        sink, raster = foreground
                        if sink is self.foreground_sink:
                            sink(raster)
