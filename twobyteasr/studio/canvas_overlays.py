"""Pictures drawn over the video: compositor, web-live and caption slots, and who may clear them.

Part of ``MpvCanvas`` (see ``studio_video_canvas.py``).
"""

from __future__ import annotations

import hashlib
import os
import queue
import threading
import time
import traceback
from collections.abc import Mapping
from time import perf_counter

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap, QRegion

from ..playback.studio_mpv import VIDEO_OVERLAY_ID
# 二十七轮：web-live 发布线程的重活半成品（解码+ARGB32+bbox）。放
# live_web_preview 是因为帧格式契约在那里定义；无循环依赖。
from ..rendering.caption_pixel_cache import device_rect, placed_rect
from ..rendering.live_web_preview import _decode_frame


def prepared_key(overlay_id):
    """Only the newest waiting picture of one slot goes to mpv."""
    return f'overlay:{overlay_id}' if int(overlay_id) == 4 else f'caption-prepared:{overlay_id}'


class _RasterMailbox:
    """Keep one pending frame per overlay slot; a handle cannot evict a picture."""
    def __init__(self):
        self.items = {}
        self.latest = {}      # the last picture each slot was given (re-placed at once on resize)
        self.ready = threading.Condition()
        self.closed = False

    def put(self, item):
        with self.ready:
            if item is None:
                self.closed = True
                self.items.clear()
                self.latest.clear()
            elif not self.closed:
                self.items[item[1]] = item
                self.latest[item[1]] = item
            self.ready.notify()

    put_nowait = put

    def get(self):
        with self.ready:
            self.ready.wait_for(lambda: self.items or self.closed)
            if self.closed:
                return None
            return self.items.pop(next(iter(self.items)))

    def qsize(self):
        with self.ready:
            return len(self.items)


class CanvasOverlaysMixin:
    _native_visible_debounce = None  # read with getattr(..., None) per frame

    def _trace_compositor_event(
        self, action: str, overlay_id: int,
        context: Mapping[str, object] | None = None,
    ) -> None:
        page = self._studio_page()
        trace = getattr(page, "_studio_trace", None)
        if not callable(trace):
            return
        fields = {**dict(context or {}), **{
            "action": str(action),
            "operation": "PUBLISH" if action in {"CREATE", "UPDATE"} else action,
            "overlay_id": int(overlay_id), "time_monotonic": time.monotonic(),
            "paused": bool(self._paused), "playing": not bool(self._paused),
        }}
        trace("COMPOSITOR_OVERLAY_LIFECYCLE", **fields)

    def _ensure_web_overlay_publisher(self) -> None:
        if self._web_overlay_thread is not None and self._web_overlay_thread.is_alive():
            return
        self._web_overlay_thread = threading.Thread(
            target=self._web_overlay_loop,
            daemon=True,
            name="web-live-overlay-publisher",
        )
        self._web_overlay_thread.start()

    def _web_overlay_loop(self) -> None:
        """web-live 帧发布线程：解码 → bbox → 裁剪 → 双缓冲写盘 → mpv 投递。

        二十七轮终版：worker 只发原始 PNG 字节，解码（~15ms）也下沉到这里
        ——在 worker 发射路径上同步解码曾把周期拖到 47ms≈22fps。
        """
        last_frames = {}
        while True:
            item = self._web_fast_queue.get()
            if item is None:
                for buffer in self._web_pixel_buffers.values():
                    buffer.close()
                self._web_pixel_buffers.clear()
                return
            epoch, overlay_id, payload, full_rect, context = item
            if epoch != self._web_live_epoch:
                continue  # overlay 已被移除/重建：在途帧作废
            controller = self.controller
            if controller is None or not controller.running:
                continue
            try:
                started=perf_counter()
                frame_identity = (epoch, self._sync_overlay_generation.get(overlay_id, 0), (getattr(payload, 'pixel_digest', None) or hashlib.blake2s(payload, digest_size=16).digest()), full_rect.getRect(),
                    tuple(context.get(k) for k in ('cue_id','web_worker_id','web_content_key','web_generation','web_clock_generation')))
                if last_frames.get(overlay_id) == frame_identity:
                    continue
                decoded = _decode_frame(payload)
                if decoded is None:
                    continue
                image, bounds = decoded
                decoded_at=perf_counter()
                if epoch != self._web_live_epoch:continue
                self._web_last_decoded=(epoch,image)
                if bounds is None:
                    # A transparent entrance/exit frame replaces the old bitmap.
                    # Keep the page lease active while clearing its pixels.
                    bounds=QRect(0,0,1,1)
                if full_rect is None or full_rect.isEmpty():
                    continue
                cropped = image if bounds == image.rect() else image.copy(bounds)
                if cropped.isNull():
                    continue
                if cropped.format() != QImage.Format.Format_ARGB32_Premultiplied:
                    cropped = cropped.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                # 全帧显示矩形按裁剪比例映射到子矩形（纯 QRect 数学，无线程
                # 依赖）。
                scale_x = full_rect.width() / max(1, image.width())
                scale_y = full_rect.height() / max(1, image.height())
                display_rect = QRect(
                    round(full_rect.x() + bounds.x() * scale_x),
                    round(full_rect.y() + bounds.y() * scale_y),
                    max(1, round(bounds.width() * scale_x)),
                    max(1, round(bounds.height() * scale_y)),
                )
                if display_rect.isEmpty():
                    continue
                cropped_at=perf_counter()
                acknowledged=threading.Event()
                applied_state={}
                def applied(ok,state=applied_state,done=acknowledged):
                    state['ok']=ok
                    state['at']=perf_counter()
                    done.set()
                with self._overlay_file_lock:
                    if epoch != self._web_live_epoch:continue
                    locked_at=perf_counter()
                    slot = 1 - self._compositor_overlay_slots.get(overlay_id, 1)
                    from ..rendering.overlay_buffer import OverlayBuffer
                    path = self._compositor_overlay_dir / f"web-overlay-{overlay_id}-{slot}.rgba"
                    pixels = cropped.constBits()
                    buffer = self._web_pixel_buffers.get((overlay_id, slot))
                    if buffer is None or buffer.capacity < len(pixels):
                        self._compositor_overlay_dir.mkdir(parents=True, exist_ok=True)
                        if buffer is not None:
                            buffer.close()
                        buffer = self._web_pixel_buffers[(overlay_id, slot)] = OverlayBuffer(path, len(pixels))
                    allocated_at=perf_counter()
                    buffer.write(pixels)
                    written_at=perf_counter()
                    posted = controller.post_raw_overlay(
                        overlay_id, path,
                        cue_id=context.get('cue_id',''),
                        valid_when=lambda epoch=epoch:epoch==self._web_live_epoch,
                        on_applied=applied,
                        coalesce_key=f"web-overlay:{overlay_id}",
                        x=display_rect.x(), y=display_rect.y(),
                        width=cropped.width(), height=cropped.height(),
                        stride=cropped.bytesPerLine(),
                        display_width=display_rect.width(),
                        display_height=display_rect.height(),
                    )
                    if posted:
                        self._compositor_overlay_slots[overlay_id] = slot
                        self._active_compositor_overlays.add(overlay_id)
                        self._compositor_overlay_contexts[overlay_id] = context
                # The publisher, never Qt, waits for mpv's acknowledgement.
                # Reusing a ring file before mpv reads it can show mixed frames.
                while posted and not acknowledged.wait(.005) and controller.running:
                    pass  # invalid epochs still retain their pixels until ACK
                if applied_state.get('ok') and epoch == self._web_live_epoch:
                    last_frames[overlay_id] = frame_identity
                self.web_publication_metrics.append({**context,'wall':perf_counter(),'epoch':epoch,
                    'applied_at':applied_state.get('at'),
                    'queue_ms':(started-float(context.get('received_perf',started)))*1000,
                    'decode_ms':(decoded_at-started)*1000,'crop_copy_ms':(cropped_at-decoded_at)*1000,
                    'write_ms':(written_at-cropped_at)*1000,
                    'lock_wait_ms':(locked_at-cropped_at)*1000,
                    'allocate_ms':(allocated_at-locked_at)*1000,
                    'mmap_write_ms':(written_at-allocated_at)*1000,
                    'upload_ack_ms':(applied_state.get('at',perf_counter())-written_at)*1000,
                    'applied':applied_state.get('ok',False),'pixels':[cropped.width(),cropped.height()]})
            except (OSError, RuntimeError, ValueError):
                continue

    def _ensure_video_overlay_publisher(self) -> None:
        if self._video_overlay_thread is not None and self._video_overlay_thread.is_alive():
            return
        self._video_overlay_thread = threading.Thread(
            target=self._video_overlay_publisher_run,
            daemon=True,
            name="studio-video-overlay-publisher",
        )
        self._video_overlay_thread.start()

    def _slot_epoch(self, slot):
        return self._handle_overlay_epoch if slot == self.VIDEO_TRANSFORM_OVERLAY_ID else self._video_overlay_epoch

    def queue_video_raster(self, image, display_rect, context):
        """Thread-safe input; geometry and publisher are prepared by the GUI.

        A canvas on its own clock (``_clock_only``: V1 hidden, a gap, a GIF or picture at the
        bottom) holds no file but still shows the layers, as ``publish_compositor_overlay`` does
        when paused. Refusing it froze playback on the last paused picture (2026-12-10)."""
        if not (self._media_attached or self._clock_only) or self.controller is None:return False
        epoch=context.get('publication_epoch')
        if epoch is None or epoch!=self._video_overlay_epoch:return False
        slot = context.get('mask_overlay_slot', VIDEO_OVERLAY_ID)
        context['slot_generation'] = self._sync_overlay_generation.get(slot, 0)
        self._video_fast_queue.put((int(epoch),slot,image,
                                    display_rect,context))
        return True

    def _video_overlay_publisher_run(self) -> None:
        """Write one overlay raster + post it per job, newest frame wins.

        Slot rotation stays inside this single consumer, so a queued frame can
        never overwrite the file mpv is still reading.
        """
        self._compositor_overlay_dir.mkdir(parents=True, exist_ok=True)
        from ..rendering.overlay_buffer import OverlayBuffer
        buffers = {}
        last_frames = {}
        while True:
            item = self._video_fast_queue.get()
            if item is None:
                for buffer in buffers.values():
                    buffer.close()
                return
            epoch, overlay_id, image, display_rect, context = item
            slot_generation = context.get('slot_generation', self._sync_overlay_generation.get(overlay_id, 0))
            def valid(epoch=epoch, slot=overlay_id, generation=slot_generation):
                return epoch == self._slot_epoch(slot) and generation == self._sync_overlay_generation.get(slot, 0)
            if not valid():
                continue  # overlay 已被移除/隐藏：在途帧作废
            controller = self.controller
            if controller is None or not controller.running or image.isNull():
                continue
            try:
                started = perf_counter()
                # A player started anew has none of the pictures its predecessor was given.
                frame_identity = (epoch, self._sync_overlay_generation.get(overlay_id, 0), image.cacheKey(), display_rect.getRect(),
                                  getattr(controller, 'instance_id', None) or id(controller))
                if last_frames.get(overlay_id) == frame_identity:
                    continue
                acknowledged = threading.Event()
                outcome = {}
                def applied(ok, state=outcome, done=acknowledged):
                    state.update(ok=bool(ok), at=perf_counter())
                    done.set()
                with self._video_file_lock:
                    slot = 1 - self._compositor_overlay_slots.get(overlay_id, 1)
                    path = self._compositor_overlay_dir / f"overlay-{overlay_id}-{slot}.rgba"
                    pixels = image.constBits()
                    buffer = buffers.get((overlay_id, slot))
                    if buffer is None or buffer.capacity < len(pixels):
                        if buffer is not None:
                            buffer.close()
                        buffer = buffers[(overlay_id, slot)] = OverlayBuffer(path, len(pixels))
                    buffer.write(pixels)
                    written = perf_counter()
                    posted = controller.post_raw_overlay(
                        overlay_id, path,
                        valid_when=valid,
                        on_applied=applied,
                        on_started=lambda state=outcome:state.update(command_started=perf_counter()),
                        on_metrics=lambda receipt, state=outcome: state.update(ipc_poll=receipt),
                        x=display_rect.x(), y=display_rect.y(),
                        width=image.width(), height=image.height(),
                        stride=image.bytesPerLine(),
                        display_width=display_rect.width(),
                        display_height=display_rect.height(),
                    )
                # Do not rotate back onto a file still being read by mpv.
                # Waiting belongs to this publisher, never the GUI. The input
                # queue remains bounded/latest-wins while an actor is busy.
                while posted and not acknowledged.wait(.005) and controller.running:
                    pass
                self._video_upload_samples.append(dict(**context, overlay_id=overlay_id,
                    epoch=epoch, started=started, write_ms=(written-started)*1000,
                    raster_queue_ms=(started-context['submitted_at'])*1000 if 'submitted_at' in context else None,
                    applied_at=outcome.get('at'), accepted=outcome.get('ok',False),
                    actor_queue_ms=(outcome['command_started']-written)*1000 if 'command_started' in outcome else None,
                    ipc_ack_ms=(outcome['at']-outcome['command_started'])*1000 if 'command_started' in outcome and 'at' in outcome else None,
                    ipc_poll=outcome.get('ipc_poll'),
                    total_ms=(perf_counter()-started)*1000, queue_frames=self._video_fast_queue.qsize()))
                if posted and outcome.get('ok') and valid():
                    last_frames[overlay_id] = frame_identity
                    self._compositor_overlay_slots[overlay_id] = slot
                    self._active_compositor_overlays.add(overlay_id)
                    self._compositor_overlay_contexts[overlay_id] = context
            except (OSError, RuntimeError, ValueError):
                continue

    def begin_web_live_overlays(self) -> None:
        """开启一个 web-live overlay 会话：作废上一会话在途帧。"""
        self._web_live_epoch += 1
        self._web_last_decoded = None
        self._web_live_overlay_active = True

    def stop_web_live_overlays(self) -> None:
        """结束 web-live overlay 会话：清队列并拒绝后续快速发布。"""
        self._web_live_epoch += 1
        self._web_live_overlay_active = False
        try:
            while True:
                self._web_fast_queue.get_nowait()
        except queue.Empty:
            pass

    def publish_web_live_overlay(
        self,
        overlay_id: int,
        payload: bytes,
        full_rect: QRect,
        *,
        context: Mapping[str, object] | None = None,
    ) -> bool:
        """二十七轮：web-live 30fps 发布通道。

        旧路径每帧在 GUI 线程做 ~6 次全画布拷贝 + 3.7MB 同步写盘
        （≈30-60ms/帧，用户实测视频层 ~10fps 一卡一卡）。本通道 GUI 线程
        只算全帧几何；解码/裁剪/写盘/投递全部在发布线程；队列最新帧获胜。
        """
        if not payload:
            return False
        if full_rect is None or full_rect.isEmpty():
            return False
        if not self._web_live_overlay_active:
            return False  # 会话已关（清场/停泵后的迟到帧）——不得复活 overlay
        controller = self.controller
        if not controller or not controller.running:
            return False
        self._ensure_web_overlay_publisher()
        item = (
            int(self._web_live_epoch), int(overlay_id), payload if isinstance(payload, bytes) else bytes(payload),
            QRect(full_rect), {**dict(context or {}),'received_perf':perf_counter()},
        )
        # 最新帧获胜：丢掉尚未处理的旧帧（视频层只要最新状态）。
        try:
            while True:
                self._web_fast_queue.get_nowait()
        except queue.Empty:
            pass
        self._web_fast_queue.put(item)
        return True

    def clear_caption_boundaries(self):
        controller=self.controller
        boundary=getattr(controller,'_caption_boundary_publisher',None)
        if boundary is not None:boundary.close();controller._caption_boundary_publisher=None

    def register_caption_boundary(self,token,snapshot,pixels,target_rect,frame_rate=None):
        controller=self.controller
        if not controller or not controller.running or not self._media_attached:return
        from ..rendering.caption_boundary_publisher import CaptionBoundaryPublisher,BoundaryPixels
        boundary=getattr(controller,'_caption_boundary_publisher',None)
        if boundary is None:
            boundary=controller._caption_boundary_publisher=CaptionBoundaryPublisher(controller,self.ADVANCED_OVERLAY_ID,frame_rate)
            if not hasattr(self,'_caption_boundary_metrics'):self._caption_boundary_metrics=[]
            boundary.metrics=self._caption_boundary_metrics
        raw=pixels.raw_geometry;bx,by,bw,bh=raw['bounds'];dpr=max(1.,float(self.devicePixelRatioF()))
        x,y,w,h=[round(value*dpr) for value in target_rect.getRect()]
        geometry=dict(x=round(x+bx*w/raw['source_width']),y=round(y+by*h/raw['source_height']),
            width=raw['width'],height=raw['height'],stride=raw['stride'],
            display_width=max(1,round(bw*w/raw['source_width'])),display_height=max(1,round(bh*h/raw['source_height'])))
        boundary.register(token,BoundaryPixels(snapshot.cue_id,snapshot.start_ms,snapshot.end_ms,pixels,geometry))

    def install_object_masks(self, page, layout):
        from .object_mask_ui import MaskController
        from .video_keyframe_editor import bind_video_clock
        bind_video_clock(page)
        self.object_masks = MaskController(page, layout)

    def begin_caption_frames(self, context):
        """GUI thread: the caption layer now gets its pictures from ``post_caption_frame``."""
        if self._subtitle_raster_publisher is not None:
            self._subtitle_raster_publisher.revoke(int(self.ADVANCED_OVERLAY_ID))
        self._active_compositor_overlays.add(int(self.ADVANCED_OVERLAY_ID))
        self._compositor_overlay_contexts[int(self.ADVANCED_OVERLAY_ID)] = dict(context)

    def post_caption_frame(self, path, pixels, target, *, cue_id, valid_when, on_applied):
        """Any thread: one moving caption's pixels, already in a file, go to mpv without the GUI thread.

        ``pixels``: raw_geometry of caption_pixel_cache; ``target``: the whole picture in device pixels.
        """
        controller = self.controller
        if not controller or not controller.running or not (self._media_attached or self._clock_only):
            return False
        x, y, width, height = placed_rect(pixels, target)
        overlay = int(self.ADVANCED_OVERLAY_ID)
        return controller.post_raw_overlay(
            overlay, path, cue_id=cue_id, x=x, y=y, width=pixels['width'], height=pixels['height'], stride=pixels['stride'],
            display_width=width, display_height=height, on_applied=on_applied, valid_when=valid_when,
            coalesce_key=prepared_key(overlay))

    def publish_compositor_overlay(
        self,
        overlay_id: int,
        source: QPixmap | QImage,
        target_rect: QRect,
        *,
        opacity: float = 1.0,
        source_bounds: QRect | None = None,
        phase: str = "",
        context: Mapping[str, object] | None = None,
        prepared_pixels=None,
    ) -> bool:
        """Mirror a Qt-owned visual into mpv without creating another HWND."""
        scene = getattr(self._studio_page(), '_caption_scene', None)
        if (getattr(scene, 'active', False) and int(overlay_id) == self.ADVANCED_OVERLAY_ID
                and (context or {}).get('caller') != 'CaptionScene'):
            return False
        if not self.controller or not self.controller.running or target_rect.isEmpty():
            return False
        boundary=getattr(self.controller,'_caption_boundary_publisher',None)
        cue_id=(context or {}).get('cue_id','')
        if int(overlay_id)==int(self.ADVANCED_OVERLAY_ID) and boundary is not None and cue_id and not boundary.allows(cue_id):
            return False
        # 四十三轮：媒体已卸载（换工程/回主页）后到达的迟到帧一律拒收——
        # 否则旧工程的字幕/特效 overlay 会被重新 add 回 mpv，钉死在新工程
        # 的视频层上（用户实录"上一个工程的字幕一直卡在上面"）。新工程
        # attach 媒体后 _media_attached 回 True，正常发布不受影响。
        if not (self._media_attached or self._clock_only):
            page = self._studio_page()
            trace = getattr(page, "_studio_trace", None)
            if callable(trace):
                trace(
                    "COMPOSITOR_PUBLISH_REJECTED_MEDIA_DETACHED",
                    overlay_id=int(overlay_id),
                    caller=str((context or {}).get("caller", "")),
                )
            return False
        image = source.toImage() if isinstance(source, QPixmap) else QImage(source)
        if image.isNull():
            self.remove_compositor_overlay(overlay_id, context=context)
            return False
        if prepared_pixels is not None and prepared_pixels.raw_path is not None and callable(getattr(self.controller,'post_raw_overlay',None)):
            # The cropped premultiplied bytes are already on disk. Do not put
            # a ready boundary through another raster/crop/write worker.
            if self._subtitle_raster_publisher is not None:self._subtitle_raster_publisher.revoke(int(overlay_id))
            geometry=prepared_pixels.raw_geometry
            display=QRect(*placed_rect(geometry,device_rect(target_rect,self.devicePixelRatioF())))
            epoch=self._web_live_epoch;posted_at=perf_counter();cue_id=(context or {}).get('cue_id','')
            metrics=getattr(self,'_prepared_caption_publications',None)
            if metrics is None:metrics=self._prepared_caption_publications=[]
            def applied(ok,keep=prepared_pixels):
                metrics.append(dict(cue_id=cue_id,prepared_at=keep.finished,posted_at=posted_at,applied_at=perf_counter(),
                    applied=bool(ok),alpha_nonzero=keep.raw_geometry['alpha_nonzero'],
                    scene_token=(context or {}).get('scene_token'),sample_ms=(context or {}).get('sample_ms')))
                del metrics[:-128]
            posted=self.controller.post_raw_overlay(int(overlay_id),prepared_pixels.raw_path,
                cue_id=cue_id,
                x=display.x(),y=display.y(),width=geometry['width'],height=geometry['height'],stride=geometry['stride'],
                display_width=display.width(),display_height=display.height(),on_applied=applied,
                valid_when=lambda epoch=epoch:epoch==self._web_live_epoch and (self._media_attached or self._clock_only)
                    and ((context or {}).get('caller')!='CaptionScene' or scene.still_current((context or {}).get('scene_token'))),
                coalesce_key=prepared_key(overlay_id))
            if posted:
                action='UPDATE' if int(overlay_id) in self._active_compositor_overlays else 'CREATE'
                self._active_compositor_overlays.add(int(overlay_id))
                self._compositor_overlay_contexts[int(overlay_id)]=dict(context or {})
                self._trace_compositor_event(action,int(overlay_id),context)
                return True
        async_native = (int(overlay_id)==int(self.ADVANCED_OVERLAY_ID) and not self._paused
                and (context or {}).get('web_worker_id') is None
                and str((context or {}).get('caller','')).startswith('AdvancedLiveCanvas.'))
        async_handles = (int(overlay_id)==int(self.TRANSFORM_OVERLAY_ID)
                and (context or {}).get('caller')=='SubtitlePositionOverlay._publish_to_mpv')
        async_mask = (context or {}).get('caller') == 'ObjectMasks'
        if ((async_native or async_handles or async_mask) and float(opacity)>.001
                and callable(getattr(self.controller,'post_raw_overlay',None))):
            # Native cue changes used to hold the video's file lock for a
            # synchronous 10–70ms disk write. The same revocable channel owns
            # resize/selection handles: never reopen files on the GUI thread
            # for every splitter step. remove_compositor_overlay revokes both.
            if self._subtitle_raster_publisher is None:
                from ..rendering.subtitle_raster_publisher import SubtitleRasterPublisher
                self._subtitle_raster_publisher=SubtitleRasterPublisher(self._compositor_overlay_dir)
            dpr=max(1.,float(self.devicePixelRatioF()))
            rect=QRect(round(target_rect.x()*dpr),round(target_rect.y()*dpr),round(target_rect.width()*dpr),round(target_rect.height()*dpr))
            posted=self._subtitle_raster_publisher.submit(int(overlay_id),image,rect,max(0,min(1,float(opacity))),self.controller,cue_id=(context or {}).get('cue_id',''))
            if posted:
                self._active_compositor_overlays.add(int(overlay_id))
                self._compositor_overlay_contexts[int(overlay_id)]=dict(context or {})
            return posted
        if (int(overlay_id)==int(self.ADVANCED_OVERLAY_ID) or (context or {}).get('caller') == 'ObjectMasks') and self._subtitle_raster_publisher is not None:
            self._subtitle_raster_publisher.revoke(int(overlay_id))
        # mpv requires premultiplied BGRA (also Qt's native raster format).
        image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        clamped_opacity = max(0.0, min(1.0, float(opacity)))
        if clamped_opacity <= 0.001:
            if str(phase or "").upper() == "AFTER_CUE":
                self.remove_compositor_overlay(overlay_id, context={
                    **dict(context or {}), "cue_active": False, "reason": "AFTER_CUE"})
                return False
            page = self._studio_page()
            trace = getattr(page, "_studio_trace", None)
            if callable(trace):
                trace(
                    "COMPOSITOR_TRANSPARENT_FRAME",
                    overlay_id=int(overlay_id),
                    retained=bool(int(overlay_id) in self._active_compositor_overlays),
                    opacity=clamped_opacity,
                    phase=str(phase or ""),
                )
            return False
        if clamped_opacity < 0.999:
            faded = QImage(image.size(), QImage.Format.Format_ARGB32)
            faded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(faded)
            painter.setOpacity(clamped_opacity)
            painter.drawImage(0, 0, image)
            painter.end()
            image = faded

        # Crop transparent margins in C++ before writing the raw bridge file.
        # Advanced frames are normally 1280x720 but only the subtitle/card is
        # opaque, so this keeps drag and motion updates small.
        # A caller that names its bounds (the video compositor, every frame) needs no pixmap:
        # converting a whole frame only to read its mask cost 0.3 ms a slot (2026-12-10).
        if source_bounds is not None and not source_bounds.isEmpty():
            bounds = QRect(source_bounds).intersected(image.rect())
        else:
            pixmap = QPixmap.fromImage(image)
            bounds = (image.rect() if not pixmap.hasAlphaChannel()
                      else QRegion(pixmap.mask()).boundingRect().intersected(image.rect()))
        if bounds.isEmpty():
            if str(phase or "").upper() == "AFTER_CUE":
                self.remove_compositor_overlay(overlay_id, context={
                    **dict(context or {}), "cue_active": False, "reason": "AFTER_CUE"})
                return False
            # A transparent animation frame is a legal intermediate state.
            # Retain the last acknowledged mpv overlay until the owner hides
            # the canvas at AFTER_CUE; deleting it here turns one empty frame
            # into a permanent subtitle disappearance.
            page = self._studio_page()
            trace = getattr(page, "_studio_trace", None)
            if callable(trace):
                trace(
                    "COMPOSITOR_TRANSPARENT_FRAME",
                    overlay_id=int(overlay_id),
                    retained=bool(int(overlay_id) in self._active_compositor_overlays),
                )
            return False
        # Full video rasters are already premultiplied and exactly bounded.
        # Keep their implicit buffer instead of cloning it twice per frame.
        cropped = (image if bounds == image.rect() else image.copy(bounds)).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        scale_x = target_rect.width() / max(1, image.width())
        scale_y = target_rect.height() / max(1, image.height())
        display_rect = QRect(
            round(target_rect.x() + bounds.x() * scale_x),
            round(target_rect.y() + bounds.y() * scale_y),
            max(1, round(bounds.width() * scale_x)),
            max(1, round(bounds.height() * scale_y)),
        )
        # QWidget geometry is device-independent; mpv overlay-add addresses
        # the physical D3D output plane. This conversion is essential at
        # 125/150/175/200% Windows scaling.
        dpr = max(1.0, float(self.devicePixelRatioF()))
        display_rect = QRect(
            round(display_rect.x() * dpr),
            round(display_rect.y() * dpr),
            max(1, round(display_rect.width() * dpr)),
            max(1, round(display_rect.height() * dpr)),
        )
        if (
            str((context or {}).get("caller", "")) == "video_compositor"
            and os.environ.get("TWOBYTEASR_SYNC_OVERLAY_PUBLISH") != "1"
            and self.controller is not None
            and self.controller.running
            and callable(getattr(self.controller, "post_raw_overlay", None))
        ):
            # 双轨轮：大位图视频层的写盘+投递全部下沉到专用线程；GUI 只做
            # 上面的几何计算与门控。队列深度封顶 2（丢旧帧），mpv 端由 actor
            # 的 overlay:{id} 合并键保序。字幕/特效 overlay 与测试宿主保持同步。
            self._ensure_video_overlay_publisher()
            self._video_fast_queue.put((
                int(self._slot_epoch(overlay_id)), int(overlay_id), cropped,
                QRect(display_rect), dict(context or {}, slot_generation=self._sync_overlay_generation.get(overlay_id, 0)),
            ))
            return True
        if not getattr(self, "_compositor_directory_ready", False):
            self._compositor_overlay_dir.mkdir(parents=True, exist_ok=True)
            self._compositor_directory_ready = True
        slot_lock = self._video_file_lock if overlay_id in (self.VIDEO_OVERLAY_ID, self.VIDEO_TRANSFORM_OVERLAY_ID) else self._overlay_file_lock
        with slot_lock:
            geometry = {
                "x": display_rect.x(), "y": display_rect.y(),
                "width": cropped.width(), "height": cropped.height(),
                "stride": cropped.bytesPerLine(),
                "display_width": display_rect.width(), "display_height": display_rect.height(),
            }
            generation = self._sync_overlay_generation.get(int(overlay_id), 0)
            # Offline cards are private immutable Qt images. cacheKey
            # changes on detach and avoids hashing 8 MiB on every gap tick.
            gap = (context or {}).get('caller') == 'offline_placeholder'
            content = ('gap', cropped.cacheKey()) if gap else hashlib.sha256(cropped.constBits()).digest()
            identity = (generation, content, tuple(geometry.values()),
                        (context or {}).get('cue_id'), self._web_live_epoch, self._video_overlay_epoch)
            if self._sync_overlay_identity.get(int(overlay_id)) == identity:
                return True
            slots = [slot for slot in (0, 1) if (int(overlay_id), slot) not in self._sync_overlay_busy]
            # The card is the same 8 MB at every gap of the film: it is written once and stays. Writing it anew at
            # each one held the window for seconds on a busy disk (45-minute run, 2026-12-26).
            write = not gap or self._gap_written != content
            if not slots or gap and write and len(slots) < 2:
                # Two immutable submissions are already waiting for reads.
                # Do not overwrite either; the next visual tick retries.
                return False
            slot = slots[0]
            # The video publisher retains mmap-backed overlay-N-S files.
            # A gap/offline synchronous frame must not truncate those files:
            # Windows rejects it with EINVAL while the mapping is alive.
            path = self._compositor_overlay_dir / f"overlay-{int(overlay_id)}-{'gap' if gap else f'sync-{slot}'}.rgba"
            if write:
                if gap:
                    self._gap_written = None        # a full disk can leave half a card
                path.write_bytes(cropped.constBits())
            if gap:
                self._gap_written = content
            from ..rendering.overlay_session import lease_overlay_deferred
            lease = lease_overlay_deferred(path, 'mpv_sync_overlay')
            self._sync_overlay_busy.add((int(overlay_id), slot))
            released = threading.Event()
            def consumed(ok, oid=int(overlay_id), buffer_slot=slot, target=path, held=lease, frame_identity=identity, gen=generation):
                with slot_lock:
                    if released.is_set():
                        return
                    released.set()
                    try:
                        if not gap:
                            target.unlink(missing_ok=True)
                        elif not ok:
                            self._gap_written = None        # the file may be gone: write it again
                    except OSError:
                        pass
                    self._sync_overlay_busy.discard((oid, buffer_slot))
                    if ok and gen == self._sync_overlay_generation.get(oid, 0):
                        self._sync_overlay_identity[oid] = frame_identity
                try:
                    held.__exit__(None, None, None)
                except Exception:
                    pass
            try:
                post = getattr(self.controller, "post_raw_overlay", None)
                web_context = dict(context or {}) if (context or {}).get('web_worker_id') is not None else None
                extra = {'on_applied': consumed}
                if (context or {}).get('cue_id'):extra['cue_id']=context['cue_id']
                if web_context is not None:
                    epoch = self._web_live_epoch
                    def web_applied(ok, immutable_context=web_context, web_epoch=epoch):
                        consumed(ok)
                        self.web_initial_publication_metrics.append({**immutable_context,
                            'epoch':web_epoch,'applied':bool(ok),'applied_at':perf_counter(),
                            'channel':'initial_native_overlay'})
                    extra.update(on_applied=web_applied,valid_when=lambda epoch=epoch:epoch==self._web_live_epoch)
                if not callable(post) or not post(int(overlay_id), path, **geometry, **extra):
                    # An asynchronous rejection has already completed its
                    # callback and released the file; never send it again.
                    if callable(post):
                        consumed(False)
                        return False
                    self.controller.set_raw_overlay(int(overlay_id), path, **geometry)
                    if web_context is not None:
                        web_applied(True)
                    else:
                        consumed(True)
            except (OSError, RuntimeError):
                consumed(False)
                return False
        overlay_id = int(overlay_id)
        action = "UPDATE" if overlay_id in self._active_compositor_overlays else "CREATE"
        self._compositor_overlay_slots[overlay_id] = slot
        self._active_compositor_overlays.add(overlay_id)
        self._compositor_overlay_contexts[overlay_id] = dict(context or {})
        self._trace_compositor_event(action, overlay_id, context)
        return True

    def remove_compositor_overlay(
        self, overlay_id: int, *, context: Mapping[str, object] | None = None,
        force: bool = False,
    ) -> bool:
        overlay_id = int(overlay_id)
        scene = getattr(self._studio_page(), '_caption_scene', None)
        if (getattr(scene, 'active', False) and overlay_id == self.ADVANCED_OVERLAY_ID
                and (context or {}).get('caller') != 'CaptionScene' and not force):
            return False
        details = dict(self._compositor_overlay_contexts.get(overlay_id, {}))
        details.update(dict(context or {}))
        illegal = bool(details.get("cue_active") and details.get("scene_alive")
                       and float(details.get("opacity") or 0.0) > 0.0)
        if illegal and not force:
            details["call_stack"] = "".join(traceback.format_stack(limit=12))
            self._trace_compositor_event("REMOVE_REJECTED", overlay_id, details)
            return False
        boundary=getattr(self.controller,'_caption_boundary_publisher',None)
        retired_by_boundary=bool(not force and boundary is not None and details.get('cue_id')
                                 and not boundary.allows(details['cue_id']))
        if (retired_by_boundary and self._compositor_overlay_contexts.get(overlay_id,{}).get('cue_id')
                != details.get('cue_id')):
            # A late hide for the old cue cannot retire a newer overlay owner.
            return False
        self._sync_overlay_identity.pop(overlay_id, None)
        self._sync_overlay_generation[overlay_id] = self._sync_overlay_generation.get(overlay_id, 0) + 1
        if self._subtitle_raster_publisher is not None:
            self._subtitle_raster_publisher.revoke(overlay_id)
        if overlay_id not in self._active_compositor_overlays and not force:
            return False
        # 二十七轮：作废 web-live 快速通道的在途帧（否则发布线程可能在 remove
        # 之后把旧帧重新 add 回 mpv——用户看到"已消失的特效字又闪回来"）。
        # The boundary thread already owns removal of an expired cue's native
        # pixels. Still retire its matching GUI bookkeeping, or the native
        # subtitle debounce believes the old layer exists forever.
        if overlay_id == int(self.ADVANCED_OVERLAY_ID):
            self._web_live_epoch += 1
            # 二十八轮：会话门——清场即关会话；迟到帧在 publish 入口被拒，
            # 直到下一次首帧 begin 重开。
            self._web_live_overlay_active = False
        if overlay_id == int(self.VIDEO_OVERLAY_ID):
            # 双轨轮：作废视频异步通道的在途帧（同 web-live 语义）。
            self._video_overlay_epoch += 1
        if (force and overlay_id not in self._active_compositor_overlays
                and overlay_id not in self._compositor_overlay_contexts
                and not self._overlay_slot_may_show(overlay_id)):
            # 2026-12-06: the compositor's forced clears sent 2,140 IPC removes
            # (and as many log lines) for slot 0 with no overlay at all. The
            # in-flight frames are already revoked above; the slot is empty.
            return True
        if self.controller and self.controller.running and not retired_by_boundary:
            try:
                post = getattr(self.controller, "post_remove_overlay", None)
                extra={'cue_id':details.get('cue_id')} if boundary is not None else {}
                if callable(post):
                    if not post(overlay_id, **extra):
                        return False
                else:
                    self.controller.remove_overlay(overlay_id)
            except RuntimeError:
                pass
        self._active_compositor_overlays.discard(overlay_id)
        self._compositor_overlay_contexts.pop(overlay_id, None)
        self._trace_compositor_event("REMOVE", overlay_id, details)
        return True

    def _overlay_slot_may_show(self, overlay_id: int) -> bool:
        """Whether the slot holds, or is about to receive, any picture.

        Mask, compositor and caption-boundary workers post to the player
        without registering here, so the player's own count decides.
        """
        may_show = getattr(self.controller, 'overlay_may_show', None)
        # Unknown player: keep the unconditional remove.
        return not callable(may_show) or bool(may_show(overlay_id))

    def active_compositor_overlay_ids(self) -> list[int]:
        return sorted(self._active_compositor_overlays)

    def set_native_subtitle_visible(self, visible: bool) -> None:
        """Apply owner-driven libass visibility without GUI-thread IPC."""
        page = self._studio_page()
        if (getattr(getattr(page, '_caption_scene', None), 'active', False)
                or getattr(page, '_subtitle_visibility_ass_pending', None) == id(getattr(page, 'project', None))):
            visible = False
        visible = bool(visible)
        controller = self.controller
        if (
            visible == self._native_subtitle_visible
            and controller is self._native_subtitle_visibility_controller
        ):
            return
        if visible and self.ADVANCED_OVERLAY_ID in self._active_compositor_overlays:
            # 十九轮（消抖）：字幕真身 overlay 仍在显示时，"恢复原生 ASS" 的
            # 请求极可能是 seek/路由双路径评估的瞬时抖动（mpv.log 实证每次
            # 切换 sub-visibility true→10-30ms→false，原生 ASS 闪一下又消失）。
            # 延迟重查：真恢复路径会先经 hideEvent 摘掉 overlay；抖动请求在
            # 窗口内被压制，用户看不到闪烁。
            self._native_subtitle_visible = visible
            timer = getattr(self, "_native_visible_debounce", None)
            if timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(150)
                timer.timeout.connect(self._apply_deferred_native_visible)
                self._native_visible_debounce = timer
            timer.start()
            return
        timer = getattr(self, "_native_visible_debounce", None)
        if timer is not None and timer.isActive():
            timer.stop()
        self._native_subtitle_visible = visible
        if controller is None or not controller.running:
            self._native_subtitle_visibility_controller = None
            return
        pending = getattr(self, '_deferred_scene_ass', None)
        if visible and pending is not None:
            # Native handoff after scene retirement: queue the replacement
            # on the foreground lane before the visibility command. A
            # project change, media switch or newer file retires the old path.
            if pending == (id(getattr(page, 'project', None)), id(controller),
                           getattr(controller, '_subtitle_binding_epoch', None), self._ass_path):
                if not os.path.isfile(self._ass_path) or not controller.post_subtitle_file(
                        self._ass_path, before_visibility=True):
                    self._native_subtitle_visibility_controller = None
                    return
            self._deferred_scene_ass = None
        post = getattr(controller, "post_set_subtitle_visible", None)
        if callable(post) and post(visible):
            self._native_subtitle_visibility_controller = controller
            return
        setter = getattr(controller, "set_subtitle_visible", None)
        if callable(setter):
            setter(visible)
            self._native_subtitle_visibility_controller = controller

    def _apply_deferred_native_visible(self) -> None:
        if not self._native_subtitle_visible:
            return
        if self.ADVANCED_OVERLAY_ID in self._active_compositor_overlays:
            # 真身 overlay 仍在——继续保持压制（后续真正恢复时会重走本入口）。
            self._native_visible_debounce.start()
            return
        self._native_subtitle_visible = False  # 让下方统一路径重新执行
        self.set_native_subtitle_visible(True)
