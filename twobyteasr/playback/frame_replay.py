"""Bounded RAM replay of complete worker rasters. Owned by the raster thread."""
from collections import OrderedDict
from hashlib import sha256
import json
import os
from PySide6.QtGui import QImage


class FrameReplay:
    def __init__(self):
        self.frames = OrderedDict()
        self.sources = {}
        self.records = {}
        self.bytes = self.hits = self.misses = 0

    def _mask_digest(self, records):
        """The digest of a list of mask records, worked out once per list: an edit replaces the list.

        A tracked mask holds megabytes of contours. Writing them out for the key of every picture took longer
        than the picture and kept the window waiting for Python meanwhile (2026-12-23).
        """
        held = self.records.get(id(records))
        if held is None or held[0] is not records:
            if len(self.records) >= 16:
                self.records.clear()
            text = json.dumps(records, sort_keys=True, separators=(',',':'), allow_nan=False)
            held = self.records[id(records)] = records, sha256(text.encode()).hexdigest()
        return held[1]

    def _brief(self, value):
        """``value`` with the lists of mask records in it replaced by their digests."""
        if not isinstance(value, dict):
            return value
        return {key: self._mask_digest(part) if key == 'object_masks' and isinstance(part, (list, tuple)) and part
                else self._brief(part) if isinstance(part, dict) else part for key, part in value.items()}

    def key(self,state,current,stamp):
        if len(current) != len(state['layers']) or not current:
            return None
        if state.get('chapter_bar') or (state.get('background') or {}).get('image'):
            return None
        try:
            inputs = []
            epoch = state.get('replay_epoch')
            fast = epoch is not None and not epoch.is_set() and state.get('still_clock') and all(
                layer.get('one_frame') and not layer.get('transition_fx') and not layer.get('shields')
                and not layer.get('puppet_ms') and not layer.get('effects',{}).get('puppet')
                for layer,_ in current)
            for layer,frame in current:
                effects = layer['effects']
                fx = layer.get('transition_fx') or {}
                stage = fx.get('catalog') or (fx.get('prior') or {}).get('catalog') or {}
                if (layer.get('shields') or effects.get('contentLayer') or layer.get('puppet_ms') is not None or 'history' in stage
                        or effects.get('colorShadersV1') or effects.get('colorOfxFiltersV1')
                        or (effects.get('colorGradeV1') or {}).get('lut')):
                    return None
                # The decoder can deliver different source pixels at the same requested PTS (damaged media,
                # relinks or proxy selection). Hash the actual bytes, once per immutable decoded object.
                identity = layer['clip_id']
                held = self.sources.get(identity)
                if held is None or held[0] is not frame:
                    if len(self.sources) >= 32:
                        self.sources.clear()
                    held = self.sources[identity] = frame, sha256(frame.pixels).digest()
                if fast:
                    inputs.append((identity,frame.width,frame.height,held[1]))
                    continue
                transform = layer.get('transform') or {}
                if camera := transform.get('camera'):
                    # camera3d.in_use resolves the parent at the outer camera time. Its
                    # inner follow stamp is only the GUI visit which assembled the link.
                    from ..timeline import parenting
                    links = [dict(link,transform=parenting.at(link['transform'],camera[1])) for link in camera[0]]
                    transform = dict(transform,camera=(links,camera[1]))
                inputs.append((identity,frame.pts_ms,frame.width,frame.height,held[1].hex(),
                               layer.get('source_w'),layer.get('source_h'),transform,self._brief(effects),self._brief(fx),
                               layer.get('mask_moments'),
                               layer.get('redaction_places')))
            if fast:
                return (epoch,round(stamp*state['still_clock'][2]/1000),state['base'],tuple(state['size']),tuple(state['display_rect']),tuple(inputs))
            return sha256(json.dumps([state['base'],state['size'],state['display_rect'],state.get('background'),inputs],
                                     sort_keys=True, separators=(',',':'),allow_nan=False).encode()).digest()
        except (ValueError,TypeError,AttributeError,BufferError):
            return None

    def get(self,key):
        value = self.frames.get(key)
        if value is not None:
            self.frames.move_to_end(key)
            self.hits += 1
        elif key:
            self.misses += 1
        return value

    def limit(self,limit):
        while self.frames and self.bytes>limit:
            _,(image,_) = self.frames.popitem(last=False)
            self.bytes -= image.sizeInBytes()
        if not limit:
            self.sources.clear()
            self.records.clear()

    def put(self,key,image,rect,limit):
        if key is None or image.sizeInBytes()>limit:
            return
        old = self.frames.pop(key,None)
        if old:
            self.bytes -= old[0].sizeInBytes()
        self.frames[key] = QImage(image),rect
        self.bytes += image.sizeInBytes()
        self.limit(limit)

    @staticmethod
    def diagnostic(image):
        if os.environ.get('TWOBYTEASR_RENDER_CACHE')!='tint':
            return image
        from PySide6.QtGui import QPainter,QColor
        result = image.copy()
        with QPainter(result) as paint:
            paint.fillRect(result.rect(),QColor(35,190,125,55))
        return result
