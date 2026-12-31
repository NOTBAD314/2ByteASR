"""SAM 2.1 object masks for Studio, run by the model runtime's Python (torch + CUDA).

Started by ``twobyteasr.media.sam2_engine``; it is never imported by the app. One process
serves one Studio window: a click or box gives the object's mask on that frame, and a tracking
session follows the object through frames the app decodes and sends one at a time, so a long
clip never has to sit in memory.

Messages both ways are one JSON line followed by ``bytes`` raw bytes:

    {"op": "prepare", "width", "height"} + RGB bytes -> {"ok": true, "cached": bool}
    {"op": "segment", "width", "height", "points": [[x, y, positive]], "box": [l, t, r, b] | null}
        + RGB bytes -> {"ok": true, "cached": bool} + soft alpha bytes (0..255)
      with "candidates": true and one positive point alone, also every answer the multimask head had:
        -> {"ok": true, "cached": bool, "candidates": [predicted IoU, ...]} + one alpha after another
    {"op": "seed", "width", "height"}    + RGB bytes + mask bytes  -> {"ok": true}
    {"op": "next", "width", "height"}    + RGB bytes  -> {"ok": true, "present": bool} + mask bytes
    {"op": "end"} / {"op": "quit"}

The first line out says the selection model is loaded and has run once. The tracking model follows in
quiet moments (or when tracking asks). ``--gentle`` loads below normal priority; ``--small`` keeps one
picture's features and leaves the tracking model until it is used.

The model code is ``third_party/sam2`` (Meta's SAM 2, Apache-2.0, as carried by Sammie-Roto 2);
the weights are a file the user downloads on request, never shipped with the app.
"""
from __future__ import annotations

import time
_ENTRY = time.perf_counter()

import argparse
from collections import OrderedDict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import threading

QUIET_SECONDS = 1.5       # nothing asked for this long: the tracking model may load a piece
KEEP_STILLS = 3           # pictures whose encoded features stay for more boxes and points (about 0.1 GB each)
KEEP_FRAMES = 24          # tracked frames whose memory stays; SAM 2.1 looks back 7 (16 object pointers)
CONFIG = 'configs/sam2.1/sam2.1_hiera_b+.yaml'


def _reply(pipe, header, payload=b''):
    header = dict(header, bytes=len(payload))
    pipe.write(json.dumps(header, ensure_ascii=False).encode('utf-8') + b'\n')
    if payload:
        pipe.write(payload)
    pipe.flush()


def _exactly(pipe, count):
    data = pipe.read(count) if count else b''
    if len(data) != count:
        raise EOFError('the app closed the pipe mid-message')
    return data


def _gentle(on):
    """Below-normal priority while loading behind the user's back; normal once somebody waits for an answer."""
    if os.name != 'nt':
        return
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass.argtypes = ctypes.c_void_p, ctypes.c_uint32
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000 if on else 0x20)
    except Exception:
        pass


@contextmanager
def _without_random_weights(torch):
    """The checkpoint is loaded with every key required, so the random start values are thrown away.
    Filling 80 million of them on the CPU was the longest single step of the start (2026-12-23)."""
    names = [name for name in dir(torch.nn.init) if name.endswith('_') and not name.startswith('_')]
    saved = {name: getattr(torch.nn.init, name) for name in names}
    skip = lambda tensor, *arguments, **keywords: tensor
    for name in names:
        setattr(torch.nn.init, name, skip)
    # Modules that imported a filler by name hold their own reference to it.
    borrowed = []
    for module in [module for key, module in list(sys.modules.items()) if key.startswith('sam2.')]:
        for name in names:
            if getattr(module, name, None) is saved[name]:
                borrowed.append((module, name))
                setattr(module, name, skip)
    try:
        yield
    finally:
        for name, function in saved.items():
            setattr(torch.nn.init, name, function)
        for module, name in borrowed:
            setattr(module, name, saved[name])


class _ReadAhead:
    """The weights are read while torch is being imported; on a slow or a network drive that is most of their time."""

    def __init__(self, path):
        self.path, self.data = str(path), None
        self.thread = threading.Thread(target=self._read, name='weights', daemon=True)
        self.thread.start()

    def _read(self):
        try:
            with open(self.path, 'rb') as file:
                self.data = file.read()
        except OSError:
            pass                            # read again, and reported, by the ordinary way

    def source(self):
        """What torch.load takes: the bytes read ahead (handed over once), or the path."""
        import io
        self.thread.join()
        data, self.data = self.data, None
        return io.BytesIO(data) if data else self.path


class Masks:
    def __init__(self, model_path, config=CONFIG, timings=None, ahead=None):
        timings = timings if timings is not None else {}
        started = time.perf_counter()
        import torch
        timings['torch'] = (time.perf_counter() - started)*1000
        started = time.perf_counter()
        if not torch.cuda.is_available():
            raise RuntimeError('no-gpu')
        torch.cuda.init()
        timings['cuda'] = (time.perf_counter() - started)*1000
        started = time.perf_counter()
        from sam2.build_sam import build_sam2_video_predictor, _load_checkpoint, _lookup
        timings['sam_import'] = (time.perf_counter() - started)*1000
        self.torch = torch
        # The bundled builder uses a Python registry, not YAML. Split its normal
        # CPU construction, strict checkpoint load and transfer for diagnostics.
        started = time.perf_counter()
        _lookup(config)
        timings['registry'] = (time.perf_counter() - started)*1000
        started = time.perf_counter()
        with _without_random_weights(torch):
            self.predictor = build_sam2_video_predictor(config, device='cpu', mode='train')
        timings['instantiate'] = (time.perf_counter() - started)*1000
        started = time.perf_counter()
        _load_checkpoint(self.predictor, ahead.source() if ahead is not None else str(model_path))
        timings['weights'] = (time.perf_counter() - started)*1000
        started = time.perf_counter()
        self.predictor.to('cuda').eval()
        torch.cuda.synchronize()
        timings['upload'] = (time.perf_counter() - started)*1000
        self.full_side = self.side = int(self.predictor.image_size)
        self.mean = torch.tensor((0.485, 0.456, 0.406), device='cuda').view(3, 1, 1)
        self.std = torch.tensor((0.229, 0.224, 0.225), device='cuda').view(3, 1, 1)
        self.state = None
        self.index = 0
        # Transport six frames at once but retain the validated BF16 encoder
        # batch geometry: six-wide kernels produced different soft boundaries.
        self.batch_limit = 8 if self.full_side == 512 else 3
        # (key of the last picture selected on, its encoded features, the picture itself) -- see segment(),
        # and the few before it. The key is the picture's own pixels and size, so whatever changes what is
        # seen (source, time, crop, transform) changes the key: features never serve another frame.
        self.still = None
        self.kept, self.keep_stills = OrderedDict(), KEEP_STILLS
        self.cached = False
        self.crop_output = False
        if self.full_side == 512:
            from mask_cuda_graph import fixed_shape
            ready = lambda: self.index >= 20
            attn = self.predictor.memory_attention
            attn.forward = fixed_shape(attn.forward,ready)
            self.predictor._forward_sam_heads = fixed_shape(self.predictor._forward_sam_heads,ready)
            self.predictor.memory_encoder.to(memory_format=torch.channels_last)
            self.predictor._encode_new_memory = fixed_shape(self.predictor._encode_new_memory,ready)

    def _set_side(self, side):
        # The same weights serve both grids. Tracking sessions are reseeded after a size change.
        grid = side // self.predictor.backbone_stride
        prompt = self.predictor.sam_prompt_encoder
        self.side = self.predictor.image_size = side
        self.predictor.sam_image_embedding_size = grid
        prompt.input_image_size = (side, side)
        prompt.image_embedding_size = (grid, grid)
        prompt.mask_input_size = (4*grid, 4*grid)

    def _image(self, rgb, width, height, *, guided=False):
        torch = self.torch
        pixels = torch.frombuffer(rgb if isinstance(rgb, memoryview) else bytearray(rgb), dtype=torch.uint8).view(height, width, 3)
        raw = pixels.to('cuda')
        image = raw.permute(2, 0, 1).float().div_(255.)
        image = torch.nn.functional.interpolate(image[None], size=(self.side, self.side), mode='bilinear',
                                                align_corners=False, antialias=True)[0]
        normalized = (image - self.mean) / self.std
        return (normalized, raw) if guided else normalized

    def _state(self, image, width, height):
        device = self.predictor.device
        return {'images': {0: image}, 'num_frames': 1, 'offload_video_to_cpu': False,
                'offload_state_to_cpu': False, 'video_height': height, 'video_width': width,
                'device': device, 'storage_device': device, 'point_inputs_per_obj': {},
                'mask_inputs_per_obj': {}, 'cached_features': {}, 'constants': {},
                'obj_id_to_idx': OrderedDict(), 'obj_idx_to_id': OrderedDict(), 'obj_ids': [],
                'output_dict_per_obj': {}, 'temp_output_dict_per_obj': {}, 'frames_tracked_per_obj': {}}

    def _recall(self, key):
        """Whether this very picture is encoded already; it becomes the current one."""
        found = self.kept.get(key)
        if found is None:
            return False
        self.still = found
        self.kept.move_to_end(key)
        return True

    def _remember(self, key, features, guide):
        self.still = self.kept[key] = (key, features, guide)
        self.kept.move_to_end(key)
        while len(self.kept) > self.keep_stills:
            self.kept.popitem(last=False)

    def forget(self):
        self.still = None
        self.kept.clear()

    def _run(self):
        torch = self.torch
        return torch.inference_mode(), torch.autocast('cuda', dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16)

    def _guided_alpha(self, logits, guide):
        from mask_rgb_refine import refine
        return refine(logits, guide)

    @staticmethod
    def _bytes(alpha):
        return (alpha[0, 0] * 255).round().byte().cpu().numpy().tobytes()

    def segment(self, rgb, width, height, points, box, candidates=False):
        """The alpha of the object, or with ``candidates`` for a single positive point (alphas, predicted IoUs) of all
        the multimask head's answers: a puppet's part is often not the one it rates best (a highlight of a hand)."""
        import numpy as np
        caught = {}
        if candidates:
            heads = self.predictor._forward_sam_heads

            def spy(*arguments, **keywords):
                out = heads(*arguments, **keywords)
                if keywords.get('multimask_output'):
                    caught['logits'], caught['ious'] = out[1], out[2]
                return out
            self.predictor._forward_sam_heads = spy
        try:
            chosen = self._segment(rgb, width, height, points, box)
        finally:
            if candidates:
                self.predictor._forward_sam_heads = heads
        if not caught:
            return chosen
        torch = self.torch
        no_grad, cast = self._run()
        guide = self.still[2]
        with no_grad, cast:
            logits = torch.nn.functional.interpolate(caught['logits'].float(), size=(height, width), mode='bilinear',
                                                     align_corners=False)
            alphas = [self._bytes(self._guided_alpha(logits[:, index:index+1], guide)) for index in range(logits.shape[1])]
        return alphas, [float(value) for value in caught['ious'][0].float().cpu()]

    def _segment(self, rgb, width, height, points, box, *, prepare=False):
        import numpy as np
        no_grad, cast = self._run()
        # 2026-12-04: nudging the box or adding a point sends the same picture again. Its image
        # features are kept, so only the small mask decoder runs. Every request still starts from
        # a clean state: the answer depends on the prompts sent, never on the previous answer.
        self._set_side(self.full_side)
        key = (width, height, hashlib.blake2b(rgb, digest_size=16).digest())
        self.cached = self._recall(key)
        with no_grad, cast:
            # The host already waits for alpha bytes. CUDA markers split the cost
            # without synchronizing the stream between encoder and prompt decoder.
            start, normalized, encoded, decoded, done = [self.torch.cuda.Event(enable_timing=True) for _ in range(5)]
            start.record()
            if self.cached:
                features, guide = self.still[1:]
                state = self._state(features[0][0], width, height)
                state['cached_features'] = {0: features}
            else:
                image, guide = self._image(rgb, width, height, guided=True)
                normalized.record()
                state = self._state(image, width, height)
                self.predictor._get_image_feature(state, frame_idx=0, batch_size=1)
            encoded.record()
            self._remember(key, state['cached_features'][0], guide)
            if prepare:
                encoded.synchronize()
                self.selection_ms = dict(preprocess=0. if self.cached else start.elapsed_time(normalized),
                                         encode=0. if self.cached else normalized.elapsed_time(encoded))
                return
            # A fresh single positive point uses the bundled predictor's multimask head.
            # It returns the candidate with the highest predicted IoU. Refinements replay
            # the complete prompt set without a binary mask conditioning the decoder.
            prompt = {}
            if points:
                prompt['points'] = np.array([[x, y] for x, y, _ in points], np.float32)
                prompt['labels'] = np.array([1 if positive else 0 for _, _, positive in points], np.int32)
            if box is not None:
                prompt['box'] = np.array(box, np.float32)
            _, _, logits = self.predictor.add_new_points_or_box(state, frame_idx=0, obj_id=1,
                                                                clear_old_points=True, **prompt)
            decoded.record()
            alpha = self._bytes(self._guided_alpha(logits, guide))
            done.record()
            done.synchronize()
            self.selection_ms = dict(preprocess=0. if self.cached else start.elapsed_time(normalized),
                                     encode=0. if self.cached else normalized.elapsed_time(encoded),
                                     decode=encoded.elapsed_time(decoded), refine=decoded.elapsed_time(done))
            return alpha

    def seed(self, rgb, mask, width, height, side=None):
        self._set_side(side if side in (512, 768) else self.full_side)
        torch = self.torch
        no_grad, cast = self._run()
        with no_grad, cast:
            device_image = torch.is_tensor(rgb)
            key = None if device_image else (width, height, hashlib.blake2b(rgb, digest_size=16).digest())
            if device_image:
                self.state = self._state(self.normalized(rgb[None])[0], width, height)
            elif self.side == self.full_side and self._recall(key):
                features = self.still[1]
                self.state = self._state(features[0][0], width, height)
                self.state['cached_features'] = {0: features}
            else:
                self.state = self._state(self._image(rgb, width, height), width, height)
            self.index = 0
            shape = (mask if torch.is_tensor(mask) else
                     torch.frombuffer(bytearray(mask), dtype=torch.uint8).view(height, width)) > 127
            self.predictor.add_new_mask(self.state, frame_idx=0, obj_id=1, mask=shape)
            for _ in self.predictor.propagate_in_video(self.state, start_frame_idx=0, max_frame_num_to_track=0):
                pass

    def normalized(self, images):
        batch = images.permute(0,3,1,2).float().div_(255.)
        batch = self.torch.nn.functional.interpolate(batch, size=(self.side,self.side), mode='bilinear',
                                                     align_corners=False, antialias=True)
        return (batch-self.mean)/self.std

    def next(self, rgb, width, height, *, image=None, features=None, guide=None, output_size=None, on_device=False):
        state = self.state
        if state is None or (width, height) != (state['video_width'], state['video_height']):
            raise RuntimeError('tracking has not been seeded for this frame size')
        no_grad, cast = self._run()
        with no_grad, cast:
            self.index += 1
            index = self.index
            if image is None:
                image, guide = self._image(rgb, width, height, guided=True)
            state['images'][index] = image
            if features is not None:
                state['cached_features'] = {index: (image.unsqueeze(0), features)}
            state['num_frames'] = index + 1
            # Seed already consolidated frame zero. Each following index is new,
            # single-object, and unprompted; mirror the predictor's recurrent step.
            obj = state['output_dict_per_obj'][0]
            out, prediction = self.predictor._run_single_frame_inference(
                inference_state=state, output_dict=obj, frame_idx=index, batch_size=1,
                is_init_cond_frame=False, point_inputs=None, mask_inputs=None,
                reverse=False, run_mem_encoder=True)
            obj['non_cond_frame_outputs'][index] = out
            state['frames_tracked_per_obj'][0][index] = {'reverse':False}
            _, logits = self.predictor._get_orig_video_res_output(state, prediction)
            outputs = state['output_dict_per_obj'][0]['non_cond_frame_outputs']
            score = outputs[index].get('object_score_logits')
            # Only what the model can still look back at stays in memory.
            state['images'].pop(index - 1, None)
            for old in [key for key in outputs if key < index - KEEP_FRAMES]:
                del outputs[old]
            tracked = state['frames_tracked_per_obj'].get(0, {})
            for old in [key for key in tracked if 0 < key < index - KEEP_FRAMES]:
                del tracked[old]
            alpha = self._guided_alpha(logits, guide)
            # Keep the original presence threshold in source pixels even
            # when only a downsampled mask is returned to the UI.
            reason = (self.torch.count_nonzero(alpha > .5) < 16).byte() * 2
            if score is not None:
                reason += (~(score.reshape(-1)[0] > 0)).byte()
            if output_size and tuple(output_size) != (width, height):
                w, h = output_size
                if not 0 < w <= width or not 0 < h <= height:
                    raise ValueError('invalid output mask dimensions')
                alpha = self.torch.nn.functional.interpolate(alpha.float(), size=(h,w), mode='bilinear',
                    align_corners=False, antialias=True)
            if on_device:
                return (alpha[0,0]*255).round().byte(), reason
            if self.crop_output:
                # Reduce to two short projections before copying any pixels off GPU.
                torch = self.torch
                plane = (alpha[0,0]*255).round().byte()
                h,w = plane.shape
                xs,ys = torch.arange(w,device=plane.device),torch.arange(h,device=plane.device)
                cols,rows = plane.any(0).bool(),plane.any(1).bool()
                l,t,r,b,code = torch.stack((torch.where(cols,xs,w).min(),torch.where(rows,ys,h).min(),
                    torch.where(cols,xs+1,0).max(),torch.where(rows,ys+1,0).max(),reason.long())).tolist()
                if r<=l or b<=t:
                    return b'',code,(0,0,0,0)
                # Keep a one-pixel exterior border for connected-component cleanup.
                l,t,r,b = max(0,l-1),max(0,t-1),min(w,r+1),min(h,b+1)
                return plane[t:b,l:r].contiguous().cpu().numpy().tobytes(),code,(l,t,r,b)
            # Read presence and soft alpha together, with one CUDA synchronization.
            plane = (alpha[0,0]*255).round().byte().reshape(-1)
            packed = self.torch.cat((plane, reason.view(1))).cpu().numpy()
            return packed[:-1].tobytes(), int(packed[-1])

    def batch(self, payload, width, height, count, output_size=None):
        if not 1 <= count <= 16 or len(payload) != width*height*3*count:
            raise ValueError('invalid tracking batch')
        size = width*height*3
        guard, cast = self._run()
        outputs = []
        with guard, cast:
            offset = 0
            while offset < count:
                n = min(self.batch_limit, count-offset)
                # Retry only preparation/encoding. No recurrent state has been
                # advanced when this allocation fails.
                inputs = images = features = None
                try:
                    inputs = [self._image(payload[i*size:(i+1)*size], width, height, guided=True)
                              for i in range(offset, offset+n)]
                    images = self.torch.stack([image for image,_ in inputs])
                    features = self.predictor.forward_image(images)
                except self.torch.cuda.OutOfMemoryError:
                    if n == 1:
                        raise
                    self.batch_limit = max(1, n//2)
                if features is None:
                    del inputs, images
                    self.torch.cuda.empty_cache()
                    continue
                for i, image in enumerate(images):
                    single = {k: [level[i:i+1] for level in features[k]]
                              for k in ('backbone_fpn', 'vision_pos_enc')}
                    outputs.append(self.next(None, width, height, image=image, features=single,
                                             guide=inputs[i][1], output_size=output_size))
                del single, image, inputs, images, features
                offset += n
        return outputs

    def end(self):
        self.state = None
        self.torch.cuda.empty_cache()

    def warm_up(self):
        """Pay the one-off costs before the app is told the model is ready (2026-12-08).

        The first convolution loads cuDNN (about nine seconds on this runtime), the first encoder
        pass picks its kernels and the first refinement compiles its CUDA kernel: sixteen seconds
        that used to land on the user's first box, with nothing on screen to say so. A tracking
        model also runs one short session, so its fixed-shape graphs exist before the first track.
        """
        import numpy as np
        side = 256
        rows, cols = np.mgrid[:side, :side]
        picture = np.stack(((rows*3+cols) % 256, (cols*5) % 256, (rows+cols*2) % 256), 2).astype(np.uint8)
        picture[96:160, 96:160] = (236, 92, 140)
        rgb = picture.tobytes()
        if self.full_side != 512:
            self.segment(rgb, side, side, [], [88, 88, 168, 168])
            self.forget()
            return
        shape = np.zeros((side, side), np.uint8)
        shape[96:160, 96:160] = 255
        self.seed(rgb, shape.tobytes(), side, side, 512)
        crop, self.crop_output = self.crop_output, True
        for _ in range(4):
            self.batch(rgb*8, side, side, 8)
        self.crop_output = crop
        self.end()


class Tracker:
    """The tracking model. It used to be loaded before the worker said it was ready, so the first box
    waited for a model it does not use. It is loaded in pieces while nobody asks for anything, or at once
    when tracking wants it (2026-12-23)."""

    def __init__(self, path, soon=True):
        self.path = self.loaded = path or ''
        self.model = None
        self.steps = [self._load, self._warm] if path and soon else []

    def _load(self):
        self.model = Masks(self.path, 'efficienttam_s_512x512.yaml')
        self.loaded = self.path

    def _warm(self):
        self.model.warm_up()

    def step(self):
        """One piece of the loading. A model that cannot be loaded is reported by the first track."""
        import torch
        action = self.steps.pop(0)
        try:
            action()
        except Exception as error:
            print(f'EfficientTAM unavailable at start: {error}', file=sys.stderr, flush=True)
            self.drop()
            torch.cuda.empty_cache()

    def wanted(self, path=''):
        """The model, whatever is still missing of it loaded now; raises when it cannot be."""
        while self.steps:
            self.step()
        path = path or self.path
        if self.model is None or self.loaded != path:
            self.path = path
            self.model = None
            self._load()
        return self.model

    def drop(self):
        self.model, self.steps = None, []


def _requests(source, inbox):
    """Reads requests off the pipe on a thread of its own, so the loop can use the quiet moments."""
    while True:
        try:
            line = source.readline()
            if not line:
                break
            message = json.loads(line)
            payload = _exactly(source, int(message.get('bytes', 0)))
        except EOFError:
            break
        except Exception as error:
            inbox.put(({'op': '', 'broken': f'{type(error).__name__}: {error}'}, b''))
            continue
        inbox.put((message, payload))
        if message.get('op') == 'quit':
            return                         # nothing may hold the pipe while Python shuts down
    inbox.put(None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True)
    parser.add_argument('--light', default='')
    parser.add_argument('--gentle', action='store_true')
    parser.add_argument('--small', action='store_true')
    arguments = parser.parse_args()
    if arguments.gentle:
        _gentle(True)
    # Replies own the real stdout; anything a library prints goes to stderr instead.
    pipe = os.fdopen(os.dup(sys.stdout.fileno()), 'wb')
    sys.stdout = sys.stderr
    os.environ.setdefault('TQDM_DISABLE', '1')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'third_party' / 'sam2'))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    source = sys.stdin.buffer
    try:
        startup_ms = dict(entry=_ENTRY, imports=(time.perf_counter()-_ENTRY)*1000)
        masks = Masks(arguments.model, timings=startup_ms, ahead=_ReadAhead(arguments.model))
        started = time.perf_counter()
        masks.warm_up()
        startup_ms['warm'] = (time.perf_counter()-started)*1000
    except Exception as error:        # no CUDA, unreadable weights, missing runtime parts
        _reply(pipe, {'ok': False, 'error': str(error) or type(error).__name__})
        return 2
    import torch
    base = active = masks
    if arguments.small:
        masks.keep_stills = 1
    tracker = Tracker(arguments.light, soon=not arguments.small)
    started = time.perf_counter()
    stream = None
    nvdec = False
    try:
        from mask_stream import Stream, warm
        warm()
        nvdec = True
    except Exception as error:
        print(f'NVDEC stream not available: {error}', file=sys.stderr, flush=True)
    startup_ms['nvdec'] = (time.perf_counter()-started)*1000
    _reply(pipe, {'ok': True, 'startup_ms':startup_ms, 'nvdec':nvdec, 'device': torch.cuda.get_device_name(0), 'torch': torch.__version__, 'batch': True, 'batch_size': 6,
                  'shared_input': True, 'resized_output': True, 'warmed': True, 'light': bool(arguments.light)})
    _gentle(False)
    inbox = queue.Queue()
    threading.Thread(target=_requests, args=(source, inbox), name='requests', daemon=True).start()
    shared_input = None
    while True:
        try:
            request = inbox.get(timeout=QUIET_SECONDS if tracker.steps else None)
        except queue.Empty:
            _gentle(True)
            tracker.step()
            _gentle(False)
            continue
        if request is None:
            return 0
        try:
            message, payload = request
            if message.get('broken'):
                raise ValueError(message['broken'])
            if name := message.get('shared_input'):
                from multiprocessing.shared_memory import SharedMemory
                if shared_input is None or shared_input.name != name:
                    if shared_input is not None:
                        shared_input.close()
                    shared_input = SharedMemory(name=name)
                size = int(message['shared_bytes'])
                if not 0 < size <= shared_input.size:
                    raise ValueError('invalid shared input size')
                payload = shared_input.buf[:size]
            operation = message.get('op')
            width, height = int(message.get('width', 0)), int(message.get('height', 0))
            picture = width * height * 3
            if operation == 'quit':
                return 0
            if operation == 'track_open' and nvdec:
                if stream is not None:
                    stream.close()
                model = tracker.wanted() if message['light'] else base
                stream = Stream(model, message, payload)
                _reply(pipe, {'ok':True})
            elif operation == 'track_chunk' and stream is not None:
                header, data = stream.next_chunk()
                _reply(pipe, dict(header,ok=True), data)
            elif operation == 'track_close':
                if stream is not None:
                    stream.close()
                    stream = None
                _reply(pipe, {'ok':True})
            elif operation == 'prepare':
                masks._segment(payload[:picture], width, height, (), None, prepare=True)
                _reply(pipe, {'ok': True, 'cached': masks.cached, 'selection_ms': masks.selection_ms})
            elif operation == 'segment':
                mask = masks.segment(payload[:picture], width, height,
                                     message.get('points') or [], message.get('box'), bool(message.get('candidates')))
                if isinstance(mask, tuple):
                    _reply(pipe, {'ok': True, 'cached': masks.cached, 'selection_ms': masks.selection_ms, 'candidates': mask[1]}, b''.join(mask[0]))
                else:
                    _reply(pipe, {'ok': True, 'cached': masks.cached, 'selection_ms': masks.selection_ms}, mask)
            elif operation == 'seed':
                active = base
                light_path = message.get('light')
                backend = 'SAM 2.1'
                if light_path:
                    try:
                        active = tracker.wanted(light_path)
                        active.seed(payload[:picture], payload[picture:], width, height, 512)
                        backend = 'EfficientTAM-S 512'
                    except (RuntimeError, OSError, ValueError) as error:
                        print(f'EfficientTAM unavailable: {error}', file=sys.stderr, flush=True)
                        active = base
                        tracker.drop()
                        import gc
                        gc.collect()
                        torch.cuda.empty_cache()
                        backend = 'SAM 2.1 · 轻模型回退'
                if active is base:
                    active.seed(payload[:picture], payload[picture:], width, height, base.full_side if light_path else message.get('side'))
                _reply(pipe, {'ok': True, 'backend': backend, 'batch_size':8 if active is not base else 6})
            elif operation == 'batch':
                active.crop_output = bool(message.get('regions'))
                outputs = active.batch(payload, width, height, int(message['count']), message.get('output_size'))
                header = {'ok':True, 'present':[o[1]==0 for o in outputs], 'reasons':[o[1] for o in outputs]}
                if active.crop_output:
                    header['regions'] = [o[2] for o in outputs]
                _reply(pipe,header,b''.join(o[0] for o in outputs))
            elif operation == 'next':
                active.crop_output = False
                mask, reason = active.next(payload[:picture], width, height, output_size=message.get('output_size'))
                _reply(pipe, {'ok': True, 'present': reason == 0, 'reason': reason}, mask)
            elif operation == 'end':
                active.end()
                _reply(pipe, {'ok': True})
            else:
                _reply(pipe, {'ok': False, 'error': f'unknown operation {operation!r}'})
        except EOFError:
            return 0
        except Exception as error:
            import traceback
            traceback.print_exc()
            _reply(pipe, {'ok': False, 'error': f'{type(error).__name__}: {error}'})


if __name__ == '__main__':
    raise SystemExit(main())
