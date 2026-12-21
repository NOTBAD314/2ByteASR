"""Standard NVIDIA tracker. Keep decoded frames and model state in the same CUDA context."""
from concurrent.futures import ThreadPoolExecutor
import io
import zlib
from time import perf_counter

import numpy as np
from PIL import Image
import torch

from mask_motion_cuda import kernels, propagate
from mask_nvdec import VideoReader


def warm():
    import av
    from av.codec.hwaccel import HWAccel
    HWAccel('cuda', is_hw_owned=True)
    kernels()


def _anchor_indices(stamps, thumbs, manual, first_ms):
    """Select calibration frames, retaining the final sample and every manual key."""
    previous, last = thumbs[0], first_ms
    for i, stamp in enumerate(stamps):
        # 4 frames between flow samples at 60 Hz, typically 16 between neural
        # anchors. Reduce that span for occlusion, large motion or hard cuts.
        delta = np.abs(thumbs[i+1] - previous)
        fraction = np.count_nonzero(delta > 24) / delta.size
        interval = 100 if fraction > .4 else 185 if fraction > .18 else 260
        if stamp in manual or abs(stamp-last) >= interval or i == len(stamps)-1:
            yield i
            last, previous = stamp, thumbs[i+1]


def _region(plane):
    image = Image.fromarray(plane)
    box = image.getbbox()
    if not box:
        return (0,0,0,0), b''
    return box, zlib.compress(image.crop(box).tobytes(), 1)


def _preview(rgb):
    image = Image.fromarray(rgb[::2,::2].contiguous().cpu().numpy())
    output = io.BytesIO()
    image.save(output, format='JPEG', quality=86)
    return output.getvalue()


class Stream:
    def __init__(self, model, options, payload):
        self.model = model
        self.w, self.h = options['size']
        self.manual = {}
        offset = 0
        for stamp, count in zip(options['manual'], options['lengths'], strict=True):
            self.manual[stamp] = bytes(payload[offset:offset+count])
            offset += count
        self.anchor = options['anchor']
        self.reader = VideoReader(options)
        self.last = self.mask = self.reference = None
        self.inferred = self.held = self.flow = self.resets = 0
        self.last_preview = 0.
        self.missing = False
        self.started = perf_counter()
        self.options = options
        self.encoder = ThreadPoolExecutor(3, thread_name_prefix='alpha')

    def close(self):
        try:
            self.reader.close()
        finally:
            self.encoder.shutdown(wait=True,cancel_futures=True)
            self.model.state = None

    def _manual(self, stamp):
        raw = zlib.decompress(self.manual[stamp])
        return torch.frombuffer(bytearray(raw),dtype=torch.uint8).reshape(self.h,self.w).cuda()

    def _seed(self, item, mask):
        self.model.seed(item[2], mask, self.w, self.h, 512)
        self.reference = item[2]
        self.mask = mask
        self.missing = False

    def _anchors(self, items, indices):
        if len(indices) > self.model.batch_limit:
            for start in range(0,len(indices),self.model.batch_limit):
                yield from self._anchors(items, indices[start:start+self.model.batch_limit])
            return
        images = self.model.normalized(torch.stack([items[i][2] for i in indices]))
        features = self.model.predictor.forward_image(images)
        for n, idx in enumerate(indices):
            single = {k: [level[n:n+1] for level in features[k]] for k in ('backbone_fpn', 'vision_pos_enc')}
            yield idx, images[n], single

    def _infer(self, item, image, features):
        # Compare inside the reliable silhouette. Motion elsewhere in the
        # scene cannot make an unchanged subject grow a new arm.
        rgb = item[2]
        old = self.mask[::4,::4] > 127
        border = torch.nn.functional.max_pool2d(old.float()[None,None],5,1,2)[0,0] > .5
        d = (rgb[::4,::4].short() - self.reference[::4,::4]).abs().amax(2)
        moved = ((d > 15) & border).sum() / border.sum().clamp_min(1)
        if not self.missing and float(moved) < .005:
            self.held += 1
            return self.mask
        new, reason = self.model.next(None, self.w, self.h, image=image, features=features,
                                      guide=rgb, on_device=True)
        self.inferred += 1
        solid = new[::4,::4] > 127
        denom = old.sum().clamp_min(1)
        area = solid.sum()/denom
        overlap = (solid & old).sum() / (solid | old).sum().clamp_min(1)
        code, ratio, iou, movement = torch.stack((reason, area, overlap, moved)).tolist()
        if not self.missing and movement < .095 and (code or not .76 <= ratio <= 1.28 or iou < .68):
            # Discard the rejected recurrent memory before the next inference.
            self._seed((None,None,self.reference), self.mask)
            self.resets += 1
            return self.mask
        if code or not .14 <= ratio <= 6.:
            if not self.missing:
                self._seed((None,None,self.reference), self.mask)
                self.resets += 1
            self.missing = True
            return torch.zeros_like(new)
        if self.missing or (movement > .87 and iou < .2):
            # A cut or reappearance needs support from the last known colours.
            def distribution(frame, region):
                r,g,b = (frame[::4,::4][region].long() >> 6).unbind(1)
                bins = torch.bincount(r*16+g*4+b,minlength=64)
                return bins.float()/bins.sum().clamp_min(1)
            similarity = torch.minimum(distribution(rgb, solid),distribution(self.reference,old)).sum()
            if float(similarity)<.72:
                if not self.missing:
                    self._seed((None,None,self.reference), self.mask)
                    self.resets += 1
                self.missing = True
                return torch.zeros_like(new)
        self.reference = rgb
        self.mask = new
        self.missing = False
        return new

    @torch.inference_mode()
    def next_chunk(self):
        with torch.autocast('cuda', dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16):
            return self._advance()

    def _advance(self):
        items = self.reader.read()
        if items is None:
            return dict(done=True, decoded_s=self.reader.seconds, anchors=self.inferred, holds=self.held,
                        flows=self.flow, resets=self.resets, wall_s=perf_counter()-self.started), b''
        if self.last is None:
            self.last = items.pop(0)
            if self.last[0] != self.anchor:
                raise ValueError('decoder did not return the requested seed PTS')
            self._seed(self.last, self._manual(self.anchor))
            self.last_plane = self.mask
        if not items:
            return dict(done=False, rows=[]), b''
        thumbs = torch.stack([it[2][::12,::12] for it in [self.last,*items]]).short().cpu().numpy()
        indices = list(_anchor_indices([it[0] for it in items], thumbs, self.manual, self.last[0]))
        planes = []
        left = 0
        stable = (not self.missing and not any(item[0] in self.manual for item in items)
                  and np.max(np.abs(thumbs[1:]-thumbs[:1])) <= 3
                  and torch.max((self.reference[::3,::3].short() - items[-1][2][::3,::3]).abs()).item() <= 5)
        if stable:
            self.held += len(items)
            planes.extend([self.last_plane]*len(items))
            self.last = items[-1]
        for idx, image, features in (() if stable else self._anchors(items, indices)):
            it = items[idx]
            if it[0] in self.manual:
                self._seed(it,self._manual(it[0]))
                plane = self.mask
            else:
                plane = self._infer(it, image, features)
            for mid in items[left:idx]:
                if plane is self.last_plane:
                    planes.append(plane)
                else:
                    fraction = (mid[0]-self.last[0])/(it[0]-self.last[0])
                    planes.append(propagate(mid[2], self.last[2], it[2], self.last_plane, plane, fraction))
                    self.flow += 1
            planes.append(plane)
            left = idx+1
            self.last, self.last_plane = it, plane
        # One transfer per chunk; no source frames go through the control pipe.
        unique = {id(plane):plane for plane in planes}
        raw = torch.stack(list(unique.values())).cpu().numpy()
        jobs = {key:self.encoder.submit(_region, alpha) for key,alpha in zip(unique,raw)}
        rows, packets = [], []
        for (stamp, duration, _), tensor in zip(items,planes,strict=True):
            crop, packed = jobs[id(tensor)].result()
            rows.append((stamp,duration,crop,len(packed)))
            packets.append(packed)
        terminal = (self.last[0] + self.last[1] >= self.options['high'] if self.options['sign']>0 else
                    self.last[0] <= self.options['low'] + self.last[1])
        if terminal or len(items)<19 or perf_counter() - self.last_preview > .175:
            packets.append(_preview(self.last[2]))
            self.last_preview = perf_counter()
        return dict(done=False,rows=rows), b''.join(packets)
