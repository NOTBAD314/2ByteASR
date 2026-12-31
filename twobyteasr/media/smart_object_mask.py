"""Point/box segmentation and stoppable source-PTS propagation.

SAM 2.1 does both when the user has downloaded it (``sam2_engine``); otherwise the ONNX models
found on disk and the local colour method do, as before. Nothing is downloaded from here.
"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from itertools import chain, islice
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from ..timeline.object_masks import Key, Shape
from .mask_alpha_region import AlphaRegion


def _rgb(image):
    image = np.asarray(image)
    if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3 or not image.size:
        raise ValueError('expected RGB uint8 frame')
    return image


def _bounds(box, size):
    width, height = size
    left, right = sorted((box[0], box[2]))
    top, bottom = sorted((box[1], box[3]))
    return (max(0, min(width-1, int(np.floor(left)))), max(0, min(height-1, int(np.floor(top)))),
            max(1, min(width, int(np.ceil(right)))), max(1, min(height, int(np.ceil(bottom)))))


def _resized(array, size, method=Image.Resampling.BILINEAR):
    if array.shape[1::-1] == tuple(size):
        return array
    return np.asarray(Image.fromarray(array).resize(tuple(map(int, size)), method))


def _centres(pixels, count=5):
    samples = pixels.reshape(-1,3)[::max(1,len(pixels.reshape(-1,3))//1200)].astype(np.float32)
    centres = [np.median(samples, axis=0)]
    for _ in range(count-1):
        distance = np.min([np.sum((samples-centre)**2, axis=1) for centre in centres], axis=0)
        order = np.argsort(distance)
        selected = order[int(.98*(len(order)-1))]
        if distance[selected] < 36:
            break
        centres.append(samples[selected])
    centres = np.asarray(centres)
    for _ in range(4):
        labels = np.argmin([np.sum((samples-centre)**2, axis=1) for centre in centres], axis=0)
        centres = np.asarray([samples[labels==index].mean(0) if np.any(labels==index) else centre
                              for index,centre in enumerate(centres)])
    return centres


def _distance(pixels, centres):
    result = np.full(pixels.shape[:-1], np.inf, np.float32)
    for centre in centres:
        result = np.minimum(result, np.sum((pixels-centre)**2, axis=-1))
    return np.sqrt(result)


def _islands(binary):
    """8-connected islands as scanline runs: [(row, left, right, island)], right exclusive."""
    runs = []
    parents = []
    previous = []

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for row, line in enumerate(binary):
        edges = np.flatnonzero(np.diff(line, prepend=False, append=False))
        current = []
        cursor = 0
        for left, right in edges.reshape(-1,2):
            label = len(parents)
            parents.append(label)
            while cursor < len(previous) and previous[cursor][1] < left:
                cursor += 1
            match = cursor
            while match < len(previous) and previous[match][0] <= right:
                parents[root(previous[match][2])] = root(label)
                match += 1
            current.append((left,right,label))
            runs.append((row,left,right,label))
        previous = current
    return [(row,int(left),int(right),root(label)) for row,left,right,label in runs]


def _component(binary, points, centre):
    """Connected scanline runs; choose seeded islands, or one central substantial island."""
    runs = _islands(binary)
    output = np.zeros(binary.shape, bool)
    if not runs:
        return output
    stats, selected, vetoed = {}, set(), set()
    for row,left,right,label in runs:
        area, nearest = stats.get(label,(0,np.inf))
        delta = max(left-centre[0], centre[0]-(right-1), 0)
        stats[label] = (area+right-left, min(nearest, delta**2+(row-centre[1])**2))
        for col, at_row, positive in points:
            if row == at_row and left <= col < right:
                (selected if positive else vetoed).add(label)
    if not selected and not any(point[2] for point in points):
        available = stats.keys()-vetoed
        if available:
            scale = max(4,min(binary.shape)*.25)**2
            selected.add(max(available,key=lambda label: stats[label][0]/(1+stats[label][1]/scale)))
    for row,left,right,label in runs:
        if label in selected:
            output[row,left:right] = True
    return output


def clean_alpha(alpha, points=(), box=None):
    """Close pinholes before selecting prompt-connected silhouettes; antialias only their boundary."""
    binary = np.asarray(alpha) >= 128
    height, width = binary.shape
    centre = ((box[0]+box[2])/2, (box[1]+box[3])/2) if box else (width/2, height/2)
    kernel = 5 if min(width, height) >= 360 else 3
    plane = Image.fromarray(binary.astype(np.uint8)*255)
    plane = plane.filter(ImageFilter.MaxFilter(kernel)).filter(ImageFilter.MinFilter(kernel))
    chosen = _component(np.asarray(plane) >= 128, points, centre)
    rounded = Image.fromarray(chosen.astype(np.uint8)*255).filter(ImageFilter.GaussianBlur(kernel*.32))
    return np.asarray(rounded.point(lambda value: 255 if value >= 128 else 0).filter(ImageFilter.GaussianBlur(.8)))


def _labels(binary):
    """8-connected labels, 1 to n without gaps.

    With OpenCV, which the packaged program has. It has no scipy (``packaging/2byteasr_main.spec``), and
    counting row by row in Python and Pillow's filters took 171 ms where this takes 75 (830,000 pixels, 2026-12-23)."""
    try:
        import cv2
    except ImportError:
        labels, numbers = np.zeros(binary.shape, np.int32), {}
        for row, left, right, label in _islands(binary):
            labels[row, left:right] = numbers.setdefault(label, len(numbers) + 1)
        return labels
    return cv2.connectedComponents(binary.astype(np.uint8), connectivity=8, ltype=cv2.CV_32S)[1]


def _spread(mask, size):
    """``mask`` and everything within a square of ``size`` pixels around it."""
    try:
        import cv2
    except ImportError:
        return np.asarray(Image.fromarray(mask.astype(np.uint8)).filter(ImageFilter.MaxFilter(size))) != 0
    return cv2.dilate(mask.astype(np.uint8), np.ones((size, size), np.uint8)) != 0


def clean_model_alpha(alpha, points=(), box=None, *, previous=None):
    """Choose the prompted silhouette and credible nearby parts; preserve soft coverage."""
    alpha = np.asarray(alpha, dtype=np.uint8)
    bounds = Image.fromarray(alpha).getbbox()
    if not bounds:
        return np.zeros_like(alpha)
    l,t,r,b = bounds
    h,w = alpha.shape
    l,t,r,b = max(0,l-1),max(0,t-1),min(w,r+1),min(h,b+1)
    if (r-l)*(b-t) < .8*w*h:
        output = np.zeros_like(alpha)
        ref = previous[t:b,l:r] if previous is not None and previous.shape == alpha.shape else None
        crop_box = (box[0]-l,box[1]-t,box[2]-l,box[3]-t) if box is not None else None
        output[t:b,l:r] = _clean_model_region(alpha[t:b,l:r], [(x-l,y-t,p) for x,y,p in points], crop_box, ref)
        return output
    return _clean_model_region(alpha, points, box, previous)


def _clean_model_region(alpha, points, box, previous):
    labels = _labels(alpha >= 128)
    areas = np.bincount(labels.ravel())
    if len(areas) == 1:
        return np.zeros_like(alpha)
    h, w = alpha.shape
    x,y,r,b = box if box is not None else (0,0,w,h)
    x,r = max(0,min(x,r)), max(0,min(w,max(x,r)))
    y,b = max(0,min(y,b)), max(0,min(h,max(y,b)))
    overlap = np.bincount(labels[y:b, x:r].ravel(), minlength=len(areas))
    overlap[0] = 0
    keep = np.zeros(len(areas), bool)
    plus, minus = set(), set()
    for px, py, positive in points:
        if 0 <= px < w and 0 <= py < h:
            label = int(labels[py, px])
            if label:
                (plus if positive else minus).add(label)
    if (len(areas) > 2 or box is not None or points) and previous is not None and previous.shape == alpha.shape:
        # Each island of the previous accepted frame votes for its best overlapping
        # successor. A word newly detached from the torso cannot inherit its vote.
        old = _labels(previous >= 128)
        common = (labels > 0) & (old > 0)
        pairs, counts = np.unique(old[common].astype(np.int64)*len(areas) + labels[common], return_counts=True)
        winners = {}
        for pair, count in zip(pairs, counts):
            before, now = divmod(int(pair), len(areas))
            if count >= .12 * areas[now] and count > winners.get(before, (0,0))[0]:
                winners[before] = count, now
        plus.update(now for _, now in winners.values())
    # The box still describes the original subject when another island is explicitly added.
    if box is not None or not plus:
        main = int(overlap.argmax())
    else:
        main = max(plus, key=areas.__getitem__)
    if len(areas) == 2 and not points and box is None:
        # One island has no competitors. Preserve its entire connected soft fringe
        # and use the same hole fill rule as the multi-component path.
        if _labels(alpha > 0).max() == 1:
            holes = _labels(labels == 0)
            count = holes.max()
            if count <= 1 and (not count or holes[0].any() or holes[-1].any()
                               or holes[:, 0].any() or holes[:, -1].any()):
                return alpha.copy()
            fill = np.bincount(holes.ravel()) <= max(16, min(128, .01 * areas[1]))
            fill[0] = False
            for border in (holes[0], holes[-1], holes[:, 0], holes[:, -1]):
                fill[border] = False
            return np.where(fill[holes], np.uint8(255), alpha)
    if main:
        keep[main] = True
        # Only the bounds are wanted: listing or sorting every pixel took most of a click on a large selection.
        body = labels == main
        ys, xs = np.flatnonzero(body.any(axis=1)), np.flatnonzero(body.any(axis=0))
        pad = max(3, round(.30 * max(np.ptp(xs), np.ptp(ys))))
        near = labels[max(0, ys.min()-pad):ys.max()+pad+1, max(0, xs.min()-pad):xs.max()+pad+1]
        strong = np.bincount(labels[alpha >= 205], minlength=len(areas))
        candidates = np.flatnonzero(np.bincount(near.ravel()))
        keep[candidates] |= ((areas[candidates] >= max(32, areas[main]*.08)) &
                             (strong[candidates] >= areas[candidates]*.65) & (overlap[candidates] > 0))
        if previous is not None and previous.shape == alpha.shape and len(areas)>2:
            # A hand can separate from the previous torso. Temporal support is
            # independent for each compact island, rather than one winner per torso.
            options = candidates[(candidates>0) & ~keep[candidates] &
                (areas[candidates]>=max(6,areas[main]*.001)) & (strong[candidates]>=.75*areas[candidates])]
            if options.size:
                radius = min(6,max(2,round(.04*max(np.ptp(xs),np.ptp(ys)))))
                nearby = _spread(previous >= 128, 2*radius+1)
                votes = np.bincount(labels[nearby],minlength=len(areas))
                for label in options[votes[options]>=.55*areas[options]]:
                    yy,xx = np.nonzero(labels==label)
                    if np.ptp(xx)+1 < 3.3*(np.ptp(yy)+1):
                        keep[label] = True
    for label in plus:
        keep[label] = True
    for label in minus - plus - {main}:
        keep[label] = False
    keep[0] = False
    solid = keep[labels]
    if not solid.any():
        return np.zeros_like(alpha)
    # Keep the whole continuous fringe of each accepted island. A fixed-width
    # halo would amputate broad translucent edges and fine hair.
    support = _labels(alpha > 0)
    accepted = np.bincount(support[solid], minlength=int(support.max()) + 1) > 0
    rejected = np.flatnonzero(np.bincount(support[(labels != 0) & ~solid]))
    mixed = rejected[accepted[rejected]]
    if mixed.size:
        # Where a weak bridge joins rejected text to the subject, keep only
        # the near-subject fringe in that ambiguous part.
        accepted[mixed] = False
        rim = _spread(solid, 9)
        valid = solid | accepted[support] | (rim & (labels == 0) & np.isin(support, mixed))
    else:
        valid = accepted[support]
    output = np.where(valid, alpha, 0).astype(np.uint8)
    holes = _labels(~solid)
    fill = np.bincount(holes.ravel()) <= max(16, min(128, .01 * np.count_nonzero(solid)))
    fill[0] = False
    for border in (holes[0], holes[-1], holes[:, 0], holes[:, -1]):
        fill[border] = False
    for px, py, positive in points:
        if not positive and 0 <= px < w and 0 <= py < h:
            fill[holes[py, px]] = False
    output[fill[holes]] = 255
    return output


def local_segment(image, points=(), box=None, *, limit=500):
    """Iterative foreground/background colour models with prompt-constrained components."""
    image = _rgb(image)
    height, width = image.shape[:2]
    bounds = _bounds(box, (width,height)) if box is not None else (0,0,width,height)
    left, top, right, bottom = bounds
    output = np.zeros((height,width),np.uint8)
    if right <= left or bottom <= top or (box is None and not any(p[2] for p in points)):
        return output
    margin = max(3,round(.12*max(right-left,bottom-top)))
    x0,y0,x1,y1 = _bounds((left-margin,top-margin,right+margin,bottom+margin),(width,height))
    scale = min(1.,limit/max(x1-x0,y1-y0))
    size = (max(1,round((x1-x0)*scale)),max(1,round((y1-y0)*scale)))
    sx, sy = size[0]/(x1-x0), size[1]/(y1-y0)
    pixels = _resized(image[y0:y1,x0:x1],size).astype(np.float32)
    rows, cols = np.ogrid[:size[1],:size[0]]
    inside = ((cols+.5 >= (left-x0)*sx) & (cols+.5 < (right-x0)*sx) &
              (rows+.5 >= (top-y0)*sy) & (rows+.5 < (bottom-y0)*sy))
    border = (~inside | (cols==0) | (rows==0) | (cols==size[0]-1) | (rows==size[1]-1))
    positive_samples, negative_seeds, local_points = [], [], []
    for col,row,positive in points:
        if not (x0<=col<x1 and y0<=row<y1):
            continue
        px, py = min(size[0]-1,int((col-x0)*sx)), min(size[1]-1,int((row-y0)*sy))
        sample = pixels[max(0,py-1):py+2,max(0,px-1):px+2].reshape(-1,3)
        if positive:
            positive_samples.append(sample)
        else:
            negative_seeds.append((px,py,np.median(sample,axis=0)))
        local_points.append((px,py,bool(positive)))
    negative_colours = _centres(pixels[border])
    bg = _distance(pixels,negative_colours)
    threshold = max(10.,float(np.percentile(bg[border],88))*1.4)
    for px,py,colour in negative_seeds:
        distance = _distance(pixels,[colour]) + ((cols-px)**2+(rows-py)**2)/max(4,min(size)*.11)**2*9
        bg = np.minimum(bg,distance)
    centre = (((left+right)/2-x0)*sx, ((top+bottom)/2-y0)*sy)
    core = (inside & (abs(cols-centre[0])<max(1,(right-left)*sx*.40)) &
            (abs(rows-centre[1])<max(1,(bottom-top)*sy*.40)))
    if not positive_samples and not np.any(core & (bg>threshold)):
        return output
    fg_samples = np.concatenate(positive_samples) if positive_samples else pixels[core & (bg>threshold)]
    fg_centres = _centres(fg_samples)
    for iteration in range(2):
        fg = _distance(pixels, fg_centres)
        binary = inside & (bg>threshold*.65) & (fg < bg*1.40)
        for px,py,positive in local_points:
            if positive:
                binary[py,px] = True
            else:
                binary[max(0,py-1):py+2,max(0,px-1):px+2] = False
        binary = _component(binary,local_points,centre)
        if not np.any(binary):
            return output
        if iteration == 0:
            fg_centres = _centres(pixels[binary])
    alpha = clean_alpha(binary.astype(np.uint8)*255, local_points)
    output[y0:y1,x0:x1] = _resized(alpha,(x1-x0,y1-y0))
    return output


@dataclass(frozen=True)
class Model:
    family: str
    files: tuple[Path,...]


def discover_models(roots=None):
    if roots is None:
        from ..runtime_paths import get_runtime_paths
        roots = (get_runtime_paths().model_root,)
    results = []
    for root in dict.fromkeys(map(Path,roots)):
        if not root.is_dir():
            continue
        paths = sorted({path for pattern in ('*.onnx','*/*.onnx','*/*/*.onnx','*/*/*/*.onnx')
                        for path in root.glob(pattern)})
        for path in paths:
            name = path.stem.lower()
            family = '/'.join((root.name,*path.relative_to(root).parts)).lower().replace('_','').replace('-','')
            if 'fastsam' in family:
                results.append(Model('FastSAM',(path,)))
            elif 'encoder' in name and 'sam' in family:
                stem = name.replace('image_encoder','decoder').replace('encoder','decoder')
                pair = next((candidate for candidate in paths if candidate.parent==path.parent and
                             candidate.stem.lower().replace('mask_decoder','decoder').replace('prompt_decoder','decoder')==stem),None)
                if pair is None and name in ('encoder','image_encoder'):
                    decoders = [candidate for candidate in paths if candidate.parent == path.parent and 'decoder' in candidate.stem.lower()]
                    if len(decoders) == 1:
                        pair = decoders[0]
                if pair:
                    results.append(Model('MobileSAM' if 'mobile' in family or 'vitt' in family else 'SAM',(path,pair)))
    return sorted(dict.fromkeys(results),key=lambda model: ('MobileSAM','SAM','FastSAM').index(model.family))


def _net_size(meta, default):
    shape = meta.shape
    return (shape[-1] if isinstance(shape[-1],int) else default,
            shape[-2] if isinstance(shape[-2],int) else default)


def _sam(encoder, decoder, image, points, box):
    meta = encoder.get_inputs()[0]
    width, height = image.shape[1::-1]
    net_w,net_h = _net_size(meta,1024)
    scale = min(net_w/width,net_h/height)
    used = (max(1,round(width*scale)),max(1,round(height*scale)))
    pixels = _resized(image,used).astype(np.float32)
    tensor = np.zeros((net_h,net_w,3),np.float32)
    tensor[:used[1],:used[0]] = (pixels-[123.675,116.28,103.53])/[58.395,57.12,57.375]
    embeddings = encoder.run(None,{meta.name:tensor.transpose(2,0,1)[None]})
    coords = [[p[0],p[1]] for p in points]
    labels = [int(p[2]) for p in points]
    if box is not None:
        coords += [box[:2],box[2:]]
        labels += [2,3]
    else:
        coords.append([0,0]); labels.append(-1)
    values = dict(image_embeddings=embeddings[0], point_coords=(np.asarray(coords,np.float32)*
                  np.array([used[0]/width,used[1]/height],np.float32))[None],
                  point_labels=np.asarray([labels],np.float32),mask_input=np.zeros((1,1,256,256),np.float32),
                  has_mask_input=np.zeros(1,np.float32),orig_im_size=np.array([height,width],np.float32))
    inputs = {}
    for item in decoder.get_inputs():
        value = values[item.name]
        if item.name=='mask_input':
            value = np.zeros(tuple(dim if isinstance(dim,int) and dim>0 else fallback for dim,fallback in
                                   zip(item.shape,(1,1,256,256))),np.float32)
        inputs[item.name] = value.astype(np.int64) if item.type=='tensor(int64)' else value
    outputs = dict(zip([item.name for item in decoder.get_outputs()],decoder.run(None,inputs)))
    planes = next((arr for name,arr in outputs.items() if name=='masks'), None)
    if planes is None:
        planes = next(arr for arr in outputs.values() if arr.ndim==4)
    scores = next((arr for arr in outputs.values() if arr.ndim==2 and arr.size==planes.shape[1]),None)
    logits = planes[0,int(np.argmax(scores)) if scores is not None else 0]
    if logits.shape != (height,width):
        logits = _resized(logits.astype(np.float32),(net_w,net_h))[:used[1],:used[0]]
        logits = _resized(logits,(width,height))
    return (logits>0).astype(np.uint8)*255


def _fastsam(session, image, points, box):
    meta = session.get_inputs()[0]
    net_w,net_h = _net_size(meta,640)
    width,height = image.shape[1::-1]
    scale = min(net_w/width,net_h/height)
    used = (max(1,round(width*scale)),max(1,round(height*scale)))
    dx,dy = (net_w-used[0])//2,(net_h-used[1])//2
    grid = np.full((net_h,net_w,3),114,np.uint8)
    grid[dy:dy+used[1],dx:dx+used[0]] = _resized(image,used)
    outputs = session.run(None,{meta.name:grid.transpose(2,0,1)[None].astype(np.float32)/255})
    proto = next(arr[0] for arr in outputs if arr.ndim==4)
    rows = next(arr[0] for arr in outputs if arr.ndim==3)
    channels = proto.shape[0]
    if rows.shape[0]==channels+5:
        rows = rows.T
    if rows.shape[1]!=channels+5:
        raise ValueError('expected raw single-class YOLOv8-seg export')
    best, winner = -np.inf, None
    for row in rows[np.argsort(rows[:,4])[::-1][:100]]:
        if row[4]<.25:
            break
        cx,cy,bw,bh = row[:4]
        bounds = _bounds(((cx-bw/2-dx)/scale,(cy-bh/2-dy)/scale,(cx+bw/2-dx)/scale,
                          (cy+bh/2-dy)/scale),(width,height))
        if any(pos and not(bounds[0]<=px<bounds[2] and bounds[1]<=py<bounds[3]) for px,py,pos in points):
            continue
        logits = row[5:] @ proto.reshape(channels,-1)
        plane = _resized(logits.reshape(proto.shape[1:]),(net_w,net_h))[dy:dy+used[1],dx:dx+used[0]]
        plane = _resized(plane,(width,height))>0
        left,top,right,bottom = bounds
        plane[:top] = False; plane[bottom:] = False; plane[:,:left] = False; plane[:,right:] = False
        area = int(plane.sum())
        if not area or any(bool(plane[int(py),int(px)])!=bool(pos) for px,py,pos in points):
            continue
        score = .1*float(row[4])
        if box is not None:
            left,top,right,bottom = box
            overlap = int(plane[top:bottom,left:right].sum())
            if not overlap:
                continue
            score += overlap/(area+(right-left)*(bottom-top)-overlap)
        else:
            score += .01*(1-area/(width*height))
        if score>best:
            best,winner = score,plane
    if winner is None:
        raise ValueError('no instance satisfies prompts')
    return winner.astype(np.uint8)*255


@dataclass(frozen=True)
class Segment:
    alpha: np.ndarray
    backend: str
    diagnostic: str = ''


def _clean_large_tracking_tile(alpha, previous):
    # Classify islands on a half-size ROI. Apply only exclusions to the native
    # plane, with a two-pixel guard around valid support for hair and antialiasing.
    w,h = alpha.shape[1::-1]
    size = (max(1,w//2),max(1,h//2))
    proxy = _resized(alpha,size,Image.Resampling.BOX)
    ref = _resized(previous,size,Image.Resampling.BOX) if previous is not None else None
    accepted = clean_model_alpha(proxy,previous=ref)
    rejected = (proxy>=128) & (accepted<128)
    if not rejected.any():
        return alpha
    keep = Image.fromarray((accepted>0).astype(np.uint8)*255).filter(ImageFilter.MaxFilter(3))
    invalid = Image.fromarray((rejected & (np.asarray(keep)==0)).astype(np.uint8)).resize((w,h),Image.Resampling.NEAREST)
    return np.where(np.asarray(invalid),0,alpha).astype(np.uint8)


def _may_have_text_tail(alpha, rgb, frame_width, frame_height=None):
    if alpha.shape[1] < max(32,.035*frame_width):
        return False
    # First find plausible short, wide protrusions on a small binary ROI. Bright
    # hair, a face or dark clothes inside a tall body need no text classifier.
    try:
        import cv2
    except ImportError:
        boxes = [(slice(None),slice(None))]
    else:
        stride = 3 if alpha.size>=80000 else 1
        core = alpha[::stride,::stride]>=128
        n = max(3,round(max(9,.035*(frame_height or alpha.shape[0]))/stride)) | 1
        column = np.ones((n,1),np.uint8)
        body = cv2.dilate(cv2.erode(core.astype(np.uint8),column,borderType=cv2.BORDER_CONSTANT,borderValue=0),column) != 0
        tails = core & ~_spread(body,max(1,round(5/stride))|1)
        boxes = []
        for x,y,w,h,_area in cv2.connectedComponentsWithStats(tails.astype(np.uint8),connectivity=8)[2][1:].tolist():
            if w*stride < .035*frame_width-2*stride or w < 2.5*h or h>n+3:
                continue
            boxes.append((slice(max(0,(y-1)*stride),(y+h+1)*stride),
                          slice(max(0,(x-1)*stride),(x+w+1)*stride)))
    for roi in boxes:
        R,G,B = rgb[roi].transpose(2,0,1)
        lo,hi = np.minimum(np.minimum(R,G),B),np.maximum(np.maximum(R,G),B)
        bright = (lo>100) & (hi-lo<70) & (alpha[roi]>=128)
        if np.any(np.count_nonzero(bright[:,1:] != bright[:,:-1],axis=1)>=7) and np.any(lo<90):
            return True
    return False


def _trim_text_tails(alpha, rgb, points=(), previous=None, frame_size=None):
    """Trim an attached caption strip only outside the substantial body silhouette."""
    from PIL import ImageChops
    h,w = alpha.shape
    bounds = Image.fromarray(alpha).getbbox()
    if not bounds or rgb is None:
        return alpha
    if rgb.shape[:2] != (h,w):
        rgb = _resized(rgb, (w,h))
    l,t,r,b = bounds
    core = alpha[t:b,l:r] >= 128
    if frame_size:
        w,h = frame_size
    n = max(9, round(.035*h)) | 1
    if core.shape[0] < n:
        return alpha
    # Vertical runs at least n pixels tall are protected. Work only inside the ROI.
    rows = np.arange(core.shape[0], dtype=np.int32)[:,None]
    last = np.maximum.accumulate(np.where(core, -1, rows), axis=0)
    after = np.minimum.accumulate(np.where(core, len(rows), rows)[::-1], axis=0)[::-1]
    body = core & (after-last-1 >= n)
    if not body.any():
        return alpha
    near = _spread(body, 5)
    tails = _labels(core & ~near)
    areas = np.bincount(tails.ravel())
    result = None
    for label in np.flatnonzero(areas >= max(32, .035*w)):
        if not label:
            continue
        part = Image.fromarray((tails == label).astype(np.uint8)*255)
        x,y,u,v = part.getbbox()
        sw,sh = u-x,v-y
        if sw < max(.035*w, 3.3*sh) or sh > n+2:
            continue
        # Require contact with the core: independent user-added objects stay.
        if not near[max(0,y-1):v+1,max(0,x-1):u+1].any():
            continue
        tile = rgb[t+y:t+v,l+x:l+u].astype(np.int16)
        support = tails[y:v,x:u] == label
        bright = (tile.mean(2) > 145) & (np.ptp(tile,axis=2) < 70) & support
        dark = (tile.mean(2) < 90) & support
        if (bright.sum() < .07*support.sum() or dark.sum() < .15*support.sum()
                or np.mean(np.count_nonzero(np.diff(bright,axis=1),axis=1)) < 7):
            continue
        if any(pos and l+x-2 <= px < l+u+2 and t+y-2 <= py < t+v+2 for px,py,pos in points):
            continue
        if previous is not None and previous.shape == alpha.shape:
            if (previous[t+y:t+v,l+x:l+u][support] >= 128).mean() > .80:
                continue
        if result is None:
            result = alpha.copy()
        # Remove the glyph fringe too, without cutting into tall body runs.
        spread = part.filter(ImageFilter.MaxFilter(7))
        protected = Image.fromarray((~body).astype(np.uint8)*255)
        remove = np.asarray(ImageChops.darker(spread,protected).filter(ImageFilter.GaussianBlur(.5)))
        region = result[t:b,l:r]
        np.minimum(region, 255-remove, out=region)
    return result if result is not None else alpha


def _subtract_click(image, alpha, x, y, keep_points, engine):
    """Resolve an ignored negative click using the clicked part and protected foreground."""
    inverse = [(x, y, True), *((px, py, False) for px, py in keep_points)]
    part = clean_model_alpha(engine.segment(image, inverse, None), inverse)
    selected = alpha >= 128
    removed = (part >= 128) & selected
    if (part[y, x] >= 192 and not any(part[py, px] >= 128 for px, py in keep_points)
            and np.count_nonzero(removed) < .85 * np.count_nonzero(selected)):
        return np.minimum(alpha, 255-part)
    # If SAM proposes deleting the whole person, limit the correction to similar,
    # connected colours near the negative click. Soften its boundary, preserving
    # thin glyphs and avoiding a hard circular hole across nearby lines.
    h, w = alpha.shape
    radius = max(3, round(min(h, w)*.028))
    l,t,r,b = max(0,x-radius),max(0,y-radius),min(w,x+radius+1),min(h,y+radius+1)
    tile = image[t:b, l:r].astype(np.float32)
    yy, xx = np.ogrid[t:b, l:r]
    distance = np.hypot(xx-x, yy-y)
    similar = (np.abs(tile-image[y,x]).max(axis=2) <= 36) & (distance <= radius)
    for px, py in keep_points:
        similar &= (xx-px)**2 + (yy-py)**2 > 4
    labels = _labels(similar)
    seed = labels[y-t, x-l]
    if not seed:
        return alpha
    strength = (labels == seed) * np.clip((radius+1-distance)/max(1,radius*.3),0,1)
    cut = Image.fromarray(np.uint8(255*strength)).filter(ImageFilter.GaussianBlur(.55))
    result = alpha.copy()
    result[t:b,l:r] = np.minimum(result[t:b,l:r], 255-np.asarray(cut))
    result[y,x] = 0
    return result


def _sam2_segment(image, points, box, prior=None):
    """(alpha, '') from SAM 2.1, or (None, why) when it is not there or failed."""
    from . import sam2_engine
    engine = sam2_engine.shared()
    if engine is None:
        return None, ''
    try:
        # A load that is under way holds the video memory reservation: on a small card the box waits
        # for it rather than giving up on SAM 2.1 after fifteen seconds.
        sam2_engine.hurry()
        with sam2_engine.lease(timeout=15 if getattr(engine, 'ready', True) else 120):
            raw = engine.segment(image, points, box)
            alpha = clean_model_alpha(raw, points, box)
            # A box can dominate a distant positive. Ask the cached single-click head
            # for that explicit addition if the joint prediction missed the click.
            for x, y, positive in points:
                if positive and alpha[y, x] < 128 and (box is not None or len(points) > 1):
                    local_points = [(x, y, True), *(p for p in points if not p[2])]
                    part = clean_model_alpha(engine.segment(image, local_points, None), local_points)
                    if part[y, x] >= 128:
                        alpha = np.maximum(alpha, part)
            keep_points = [(x, y) for x, y, positive in points if positive]
            for x, y, positive in points:
                if not positive and alpha[y, x] >= 96 and (x,y) not in keep_points:
                    alpha = _subtract_click(image, alpha, x, y, keep_points, engine)
            alpha = _trim_text_tails(alpha, image, points)
        if not np.any(alpha):
            raise ValueError('empty model mask')
        return alpha, ''
    except Exception as error:
        if str(error) == 'no-gpu':
            sam2_engine.refuse('no-gpu')
            return None, f'{sam2_engine.LABEL}: {error}'
        raise RuntimeError(f'SAM 2.1 未完成选取，原选区已保留：{error}') from error


class Segmenter:
    def __init__(self, roots=None, runtime=None, scheduler=None):
        self._roots = roots
        self._models = None
        self._cpu_sessions = {}
        self.runtime, self.scheduler = runtime,scheduler
        self.sam2 = roots is None and runtime is None     # the app's own call, not a test's stand-ins

    @property
    def models(self):
        # Only walk the ONNX directories if the primary SAM worker cannot serve the request.
        if self._models is None:
            self._models = discover_models(self._roots)
        return self._models

    def segment(self, image, points=(), box=None, *, prior=None):
        image = _rgb(image)
        width,height = image.shape[1::-1]
        points = [(min(width-1,max(0,int(px))),min(height-1,max(0,int(py))),bool(pos)) for px,py,pos in points]
        box = _bounds(box,(width,height)) if box is not None else None
        issues = []
        if self.sam2:
            alpha, issue = _sam2_segment(image, points, box, prior)
            if alpha is not None:
                from .sam2_engine import LABEL
                return Segment(alpha, LABEL)
            if issue:
                issues.append(issue)
        for model in self.models:
            try:
                if self.runtime is None:
                    import onnxruntime as runtime
                else:
                    runtime = self.runtime
                available = runtime.get_available_providers()
                providers = [name for name in ('CUDAExecutionProvider','DmlExecutionProvider','CPUExecutionProvider') if name in available]
                if not providers:
                    raise RuntimeError('no ORT provider')
                from ..system.vram_scheduler import shared_scheduler
                lease = (self.scheduler or shared_scheduler()).lease('object-mask:'+model.family,
                        {'SAM':4096,'MobileSAM':768,'FastSAM':1024}[model.family],timeout=.25) if providers[0]!='CPUExecutionProvider' else nullcontext()
                with lease:
                    sessions = []
                    try:
                        for file in model.files:
                            if providers[0] == 'CPUExecutionProvider':
                                stat = file.stat()
                                key = (file, stat.st_size, stat.st_mtime_ns)
                                session = self._cpu_sessions.get(key)
                                if session is None:
                                    session = runtime.InferenceSession(str(file), providers=providers)
                                    self._cpu_sessions = {k:v for k,v in self._cpu_sessions.items() if k[0] != file}
                                    self._cpu_sessions[key] = session
                            else:
                                # A CUDA/DML session belongs to the active VRAM lease.
                                session = runtime.InferenceSession(str(file), providers=providers)
                            sessions.append(session)
                        alpha = (_fastsam if model.family=='FastSAM' else _sam)(*sessions,image,points,box)
                    finally:
                        sessions.clear()
                alpha = clean_alpha(alpha, points, box)
                if not np.any(alpha):
                    raise ValueError('empty model mask')
                return Segment(alpha,model.family)
            except Exception as error:
                issues.append(f'{model.family}: {error}')
        alpha = local_segment(image, points, box)
        if prior is not None and points:
            # A local correction affects only the requested side of the saved boundary.
            alpha = np.maximum(prior, alpha) if points[-1][2] else np.minimum(prior, alpha)
        return Segment(alpha, 'local', '; '.join(issues))


@dataclass(frozen=True)
class Frame:
    ms: int
    rgb: np.ndarray
    duration_ms: int = 1
    alpha: np.ndarray | None = None     # how opaque each pixel is, when some are not: for the canvas, nothing else reads it
    proxy: bool = False   # A transient UI thumbnail cannot become an editing frame.


class _DeferredFrame:
    alpha = None  # Tracking asks for RGB only. The progress overlay also accepts ordinary Frame.

    def __init__(self, ms, duration_ms, convert):
        self.ms, self.duration_ms, self._convert = ms, duration_ms, convert

    @property
    def rgb(self):
        if self._convert is not None:
            self._rgb = self._convert()
            self._convert = None
        return self._rgb


REVERSE_BUFFER_BYTES = 384 << 20


class VideoFrames:
    """Thread-local decoder handles. Reverse traversal buffers only a short GOP window."""
    def __init__(self, path, max_side=800):
        self.path, self.max_side = str(path), max_side

    def _decode(self, start, stop, *, preceding=False, cancel=lambda:False, container=None, seek_ms=None, lazy=False, clip_floor=False,
                alpha=False):
        import av
        with (av.open(self.path, timeout=(4., 4.)) if container is None else nullcontext(container)) as container:
            stream = container.streams.video[0]
            from ..playback.video_decode_worker import source_pts_ms
            if not stream.codec_context.is_open:
                stream.thread_type = 'AUTO'
                stream.thread_count = 4
            origin = container.start_time or 0
            tick = float(stream.time_base)*1000
            # Container seeks are hints. Some FLV indexes land after the requested
            # presentation timestamp (or at EOF); retry earlier keyframes before
            # accepting a gap. Remove the container origin exactly once.
            target = max(0, start if seek_ms is None else seek_ms)
            probe, backoff = target, 1000
            while not cancel():
                try:
                    container.seek(int((probe + origin/1000)/tick), stream=stream, backward=True)
                    frames = container.decode(stream)
                    first = next((v for v in frames if v.pts is not None), None)
                except av.error.FFmpegError:
                    if probe == 0:
                        raise
                    first = None
                if first is not None and (source_pts_ms(first, origin) <= target or probe == 0):
                    break
                if probe == 0:
                    return
                probe, backoff = max(0, target-backoff), backoff*2
            else:
                return
            previous = None

            sar = float(stream.sample_aspect_ratio or 1)
            nominal = 1000/float(stream.average_rate) if stream.average_rate else 1
            def rgb_of(video):
                # NVDEC transfers NV12 without the stream's matrix/range on some
                # FFmpeg builds. Do not quietly convert Rec.709 as unspecified/601.
                if getattr(stream.codec_context, 'is_hwaccel', False):
                    if video.colorspace == 2 and stream.codec_context.colorspace != 2:
                        video.colorspace = stream.codec_context.colorspace
                    if video.color_range == 0 and stream.codec_context.color_range:
                        video.color_range = stream.codec_context.color_range
                from ..playback.video_decode_worker import display_bgra, display_matrix
                if sar != 1 or display_matrix(video) is not None:
                    w, h, bgra = display_bgra(video, sar, (self.max_side, self.max_side))
                    rgb = np.frombuffer(bgra, np.uint8).reshape(h, w, 4)[:, :, 2::-1].copy()
                else:
                    scale = min(1., self.max_side/max(video.width, video.height))
                    rgb = video.reformat(width=max(1, round(video.width*scale)),
                                         height=max(1, round(video.height*scale)), format='rgb24').to_ndarray()
                return rgb

            def alpha_of(video, size):
                if not (video.format.name == 'pal8' or any(part.is_alpha for part in video.format.components)):
                    return None
                from ..playback.video_decode_worker import display_bgra, display_matrix
                if sar != 1 or display_matrix(video) is not None:
                    w, h, bgra = display_bgra(video, sar, (self.max_side, self.max_side))
                    plane = np.frombuffer(bgra, np.uint8).reshape(h, w, 4)[:, :, 3]
                else:
                    plane = video.reformat(width=size[0], height=size[1], format='rgba').to_ndarray()[:, :, 3]
                return plane.copy() if plane.min() < 255 else None

            def convert(stamp, video, following=None):
                duration = (getattr(video, 'duration', 0) or 0)*tick
                length = max(1, following-stamp if following is not None else round(duration or nominal))
                if lazy:
                    return _DeferredFrame(stamp, length, lambda: rgb_of(video))
                rgb = rgb_of(video)
                return Frame(stamp, rgb, length, alpha_of(video, rgb.shape[1::-1]) if alpha else None)

            for video in chain((first,), frames):
                if cancel():
                    return
                if video.pts is None:
                    continue
                ms = source_pts_ms(video, origin)
                if previous is not None:
                    pts, earlier = previous
                    if ms <= pts:
                        continue
                    if pts < stop and (pts >= start or preceding and ms > start):
                        yield convert(pts, earlier, ms)
                    elif clip_floor and pts < start < ms and start < stop:
                        # First displayed frame straddles In. Author its key at
                        # the visible slice, never before the clip/range.
                        yield convert(start, earlier, ms)
                elif preceding and ms >= stop:
                    # A delayed first video frame does not cover this request.
                    return
                if ms >= stop:
                    return
                previous = (ms, video)
            if previous and (previous[0] >= start or preceding):
                yield convert(*previous)

    def at(self, ms):
        ms = max(0, ms)
        with_iterator = self._decode(ms,ms+1,preceding=True)
        try:
            return next(with_iterator)
        except StopIteration as exc:
            raise ValueError('此时间没有可解码的视频帧') from exc
        finally:
            with_iterator.close()

    def preview_window(self, ms, max_frames=6, *, cancel=lambda: False, container=None):
        """Decode the displayed frame plus a bounded lookahead in one seek."""
        start = max(0, ms)
        iterator = self._decode(start, start+240, preceding=True, cancel=cancel, container=container, alpha=True)
        try:
            frames = tuple(islice(iterator, max(1, max_frames)))
            if not frames:
                raise ValueError('此时间没有可解码的视频帧')
            return frames
        finally:
            iterator.close()

    def walk(self, anchor, direction, low, high, cancel, *, lazy=False, clip_floor=False):
        # PyAV negotiates NVDEC for supported codecs. Retry software at the last
        # delivered PTS on a driver/decoder failure; never replay a recurrent step.
        import av
        options = dict(lazy=lazy,clip_floor=clip_floor)
        last = anchor
        if getattr(self, 'hardware', False):
            try:
                from av.codec.hwaccel import HWAccel
                with av.open(self.path, timeout=(4.,4.), hwaccel=HWAccel('cuda',allow_software_fallback=True)) as reader:
                    for frame in self._walk(anchor,direction,low,high,cancel,reader=reader,**options):
                        last = frame.ms
                        yield frame
                return
            except (ImportError, OSError, ValueError, RuntimeError, av.error.FFmpegError):
                if cancel():
                    return
        yield from self._walk(last,direction,low,high,cancel,**options)

    def _walk(self, anchor, direction, low, high, cancel, *, lazy=False, clip_floor=False, reader=None):
        if high <= low:
            return
        if direction == 1:
            yield from self._decode(max(low, anchor+1), high, cancel=cancel, lazy=lazy, container=reader)
            return
        import av
        from tempfile import TemporaryFile
        with (av.open(self.path, timeout=(4.,4.)) if reader is None else nullcontext(reader)) as container:
            stop = min(anchor, high)
            stream = container.streams.video[0]
            # Seek once per group of pictures (or a group of short GOPs). The
            # next window ends at the first actual PTS retained, even with B frames.
            fmt = stream.codec_context.format
            bits = fmt.padded_bits_per_pixel if fmt is not None else 32
            # Deferred frames retain the native YUV buffers, rather than RGB32.
            # A typical 2 s / 60 fps 1080p GOP fits without disk conversions.
            frame_bytes = max(1, stream.width * stream.height * (bits if lazy else 24) // 8)
            capacity = max(1, REVERSE_BUFFER_BYTES // frame_bytes)
            fps = float(stream.average_rate or 30)
            window = max(1, min(800, int(capacity*500/fps)))
            while stop > low and not cancel():
                rows = []
                first_ms = None
                # On very long GOPs keep bounded RAM. Spill lossless RGB only
                # for frames beyond the budget. The scratch closes on cancel.
                with TemporaryFile() as spill:
                    for frame in self._decode(low, stop, seek_ms=max(low, stop-window),
                                              container=container, cancel=cancel, lazy=lazy, clip_floor=clip_floor):
                        if first_ms is None:
                            first_ms = frame.ms
                        if len(rows) < capacity:
                            rows.append(frame)
                        else:
                            rgb = np.ascontiguousarray(frame.rgb)
                            rows.append((frame.ms, frame.duration_ms, spill.tell(), rgb.shape))
                            spill.write(memoryview(rgb).cast('B'))
                    if first_ms is None:
                        return
                    while rows:
                        row = rows.pop()
                        if cancel():
                            return
                        if isinstance(row, tuple):
                            ms, length, offset, shape = row
                            spill.seek(offset)
                            row = Frame(ms, np.frombuffer(spill.read(int(np.prod(shape))), np.uint8).reshape(shape), length)
                        yield row
                    stop = first_ms


def hardware_decode_pays(path):
    """Whether tracking should ask for NVDEC. Not for H.264 up to 1080p (2026-12-08): on the
    RTX 5070 Ti machine its frames come back through system memory at 129 fps against 310 fps
    from four software threads, and decoding had become the slowest part of a tracking run."""
    import av
    try:
        with av.open(str(path), timeout=(4., 4.)) as container:
            context = container.streams.video[0].codec_context
            return not (context.name == 'h264' and context.width*context.height <= 1920*1088)
    except (OSError, ValueError, IndexError, av.error.FFmpegError):
        return True


class PreviewDecoder:
    """Accessed only by the panel's serial frame reader; seeks share one demuxer."""
    def __init__(self):
        self.identity = self.container = None

    def window(self, source, identity, ms, count, cancel):
        import av
        if self.identity != identity:
            self.close()
            self.container = av.open(source.path, timeout=3)
            self.identity = identity
        try:
            return source.preview_window(ms,count,cancel=cancel,container=self.container)
        except Exception:
            self.close()
            raise

    def close(self):
        if self.container is not None:
            self.container.close()
        self.container = self.identity = None


def _box_of(alpha):
    return Image.fromarray(np.asarray(alpha>127,np.uint8)).getbbox()


def _expanded(bounds, margin, size):
    left,top,right,bottom = bounds
    return _bounds((left-margin,top-margin,right+margin,bottom+margin),size)


def _iou(first, second):
    return np.count_nonzero(first & second)/max(1,np.count_nonzero(first | second))


def _ncc(search, template):
    """Valid normalized cross correlation with a summed-area local variance."""
    height,width = template.shape
    centred = template-template.mean()
    norm = float(np.linalg.norm(centred))
    if norm<1 or search.shape[0]<height or search.shape[1]<width:
        return -1.,(0,0)
    extent = tuple(a+b-1 for a,b in zip(search.shape,template.shape))
    product = np.fft.rfft2(search,s=extent,axes=(0,1))*np.fft.rfft2(centred[::-1,::-1],s=extent,axes=(0,1))
    numer = np.fft.irfft2(product,s=extent,axes=(0,1))[height-1:search.shape[0],width-1:search.shape[1]]

    def window_sum(array):
        integral = np.pad(array,((1,0),(1,0))).cumsum(0,dtype=np.float64).cumsum(1)
        return integral[height:,width:]-integral[:-height,width:]-integral[height:,:-width]+integral[:-height,:-width]

    variance = window_sum(search**2)-window_sum(search)**2/template.size
    scores = np.where(variance>1,numer/(norm*np.sqrt(np.maximum(variance,1))),-1.)
    py,px = np.unravel_index(np.argmax(scores),scores.shape)
    def peak(values, index):
        # Interpolate the correlation peak before quantising the next bitmap.
        if index == 0 or index == len(values)-1:
            return float(index)
        a, b, c = map(float, values[index-1:index+2])
        curvature = 2*b-a-c
        return index + (c-a)/(2*curvature) if curvature > 1e-6 else float(index)

    return float(scores[py,px]), (peak(scores[py],px), peak(scores[:,px],py))


def _feature_flow(previous, current, alpha, guess):
    """Forward/backward checked sparse block flow on distributed high-gradient features."""
    dx,dy = np.gradient(previous)
    energy = (dx**2+dy**2)*(np.asarray(Image.fromarray(alpha).filter(ImageFilter.MaxFilter(5)))>64)
    height,width = previous.shape
    energy[:4] = energy[-4:] = 0; energy[:,:4] = energy[:,-4:] = 0
    starts,ends = [],[]

    def match(source,target,px,py,hint):
        left,top = max(2,px+round(hint[0])-4),max(2,py+round(hint[1])-4)
        right,bottom = min(width-3,px+round(hint[0])+4),min(height-3,py+round(hint[1])+4)
        if left>right or top>bottom:
            return None
        ref = source[py-2:py+3,px-2:px+3]
        blocks = np.lib.stride_tricks.sliding_window_view(target[top-2:bottom+3,left-2:right+3],(5,5))
        losses = np.mean((blocks-ref)**2,axis=(-2,-1))
        rows,cols = np.ogrid[top:bottom+1,left:right+1]
        losses += .25*((cols-px-hint[0])**2+(rows-py-hint[1])**2)
        idx = np.unravel_index(np.argmin(losses),losses.shape)
        return None if losses[idx]>1200 else (left+int(idx[1]),top+int(idx[0]))

    for _ in range(28):
        py,px = np.unravel_index(np.argmax(energy),energy.shape)
        if energy[py,px]<9:
            break
        energy[max(0,py-4):py+5,max(0,px-4):px+5] = 0
        end = match(previous,current,px,py,guess)
        if end is not None:
            reverse = match(current,previous,*end,(-guess[0],-guess[1]))
            if reverse is not None and np.linalg.norm(np.subtract(reverse,(px,py)))<=1.5:
                starts.append((px,py)); ends.append(end)
    if len(starts)<3:
        return np.asarray(guess),np.ones(2)
    starts,ends = np.asarray(starts),np.asarray(ends)
    movement = np.median(ends-starts,axis=0)
    scales = []
    for axis in (0,1):
        diff = starts[:,None,axis]-starts[None,:,axis]
        valid = abs(diff)>=8
        ratios = (ends[:,None,axis]-ends[None,:,axis])[valid]/diff[valid]
        scales.append(float(np.clip(np.median(ratios),.82,1.22)) if ratios.size else 1.)
    return movement,np.asarray(scales)


def _small(image, limit):
    height,width = image.shape[:2]
    scale = min(1.,limit/max(width,height))
    return _resized(image,(max(1,round(scale*width)),max(1,round(scale*height)))) if scale<1 else image


def _translation_fits_better(previous, current, alpha, bounds, movement, scales):
    """Check apparent zoom against a translation using the same foreground pixels."""
    left, top, right, bottom = bounds
    w, h = right-left, bottom-top
    reference = previous[top:bottom, left:right]
    support = alpha[top:bottom, left:right] > 127
    image = Image.fromarray(current)

    def error(sx, sy):
        x = left + movement[0] + (1-sx)*w/2
        y = top + movement[1] + (1-sy)*h/2
        sample = image.transform((w,h), Image.Transform.AFFINE, (sx,0,x,0,sy,y),
                                 resample=Image.Resampling.BILINEAR)
        return np.abs(np.asarray(sample) - reference)[support].mean()

    return error(1., 1.) <= error(*scales)


def _next_mask(previous, current, alpha, reference, remainder):
    if previous.shape!=current.shape or min(current.shape[:2])<8:
        return None
    height,width = alpha.shape
    bounds = _box_of(alpha)
    if bounds is None:
        return None
    left,top,right,bottom = bounds
    size = (width,height)
    pad = max(3,round(min(right-left,bottom-top)*.20))
    x0,y0,x1,y1 = _expanded(bounds,pad,size)
    reach = max(10,min(52,round(.65*max(right-left,bottom-top))))
    xa,ya,xb,yb = _expanded((x0,y0,x1,y1),reach,size)
    # An edge-touching template cannot move farther toward that edge even when
    # the subject can. Trim only padding, leaving the original segmentation ROI.
    tx0, ty0 = min(left,max(x0,pad)), min(top,max(y0,pad))
    tx1, ty1 = max(right,min(x1,width-pad)), max(bottom,min(y1,height-pad))
    ref = previous[ty0:ty1,tx0:tx1]
    channel = int(np.argmax(ref.std(axis=(0,1))))
    prev,now = previous[:,:,channel].astype(np.float32),current[:,:,channel].astype(np.float32)
    confidence,(px,py) = _ncc(now[ya:yb,xa:xb],prev[ty0:ty1,tx0:tx1])
    if confidence<.46:
        return None
    shift = np.array([px+xa-tx0, py+ya-ty0])
    guess = np.rint(shift).astype(int)
    movement,scales = _feature_flow(prev,now,alpha,guess)
    # At preview resolution a steady pan often advances by half pixels. Keep the
    # rounding remainder only on axes where the peak and local features agree.
    refine = (confidence >= .85) & (np.abs(shift-movement) <= .8) & (np.abs(shift-guess) >= .1)
    movement = np.where(refine, shift, movement)
    # Integer feature matches on opposite edges may round a half-pixel pan in
    # opposite directions. Do not compound a zoom that worsens the actual fit.
    if confidence >= .85 and np.any(scales != 1.) and _translation_fits_better(
            prev, now, alpha, bounds, movement, scales):
        scales = np.ones(2)
    movement = movement + np.where(refine, remainder, 0.)
    centre = (np.array([left+right,top+bottom])*.5 + movement)
    half = np.array([right-left,bottom-top])*scales*.5
    dest = tuple(np.rint(np.r_[centre-half,centre+half]).astype(int))
    if min(dest[2]-dest[0],dest[3]-dest[1])<2:
        return None
    warped = Image.new('L',size)
    warped.paste(Image.fromarray(alpha[top:bottom,left:right]).resize((dest[2]-dest[0],dest[3]-dest[1]),Image.Resampling.BILINEAR),dest[:2])
    warped = np.asarray(warped)
    support = warped>127
    if not np.any(support):
        return None
    colours = current[support][::max(1,np.count_nonzero(support)//400)].astype(np.float32)
    if np.median(_distance(colours,reference))>62:
        return None
    proposal = local_segment(current,box=_expanded(dest,pad,size))
    if _iou(proposal>127,support)>.76:
        prior_fit = local_segment(previous,box=(x0,y0,x1,y1))
        if _iou(prior_fit>127,alpha>127)>.87:
            remainder.fill(0)
            return proposal
    placed = (np.array(dest[:2])+dest[2:])*.5
    remainder[:] = np.where(refine, centre-placed, 0.)
    return warped


# 2026-12-08 (user): tracking stopped for good after three missed frames, 50 ms at 60 fps, which is
# every camera cut in a cutscene. Now the mask is hidden where the object went and the run keeps
# looking; it gives up only after this much footage without it.
ABSENT_LIMIT_MS = 20_000
ABSENT_BEAT_MS = 500        # a hidden key this often while looking, so the window shows where the run is
ABSENT_FRAMES = 3           # shorter gaps are bridged by the keys on both sides
HIGH_RATE_FRAME_MS = 21     # 48 fps and up: 标准 infers every second frame


@dataclass(frozen=True)
class Tracking:
    keys: tuple[Key,...]
    lost: tuple[int,...]
    cancelled: bool
    backend: str = 'local'
    stops: tuple[str,...] = ()
    final_ms: int | None = None       # where the run ended; the object's last frame when it never came back
    absences: tuple[tuple[int,int],...] = ()   # stretches (first, last ms) the object was out of the picture
    step: int = 1                     # frames between two written keys


def absent_shape(size):
    """The key written where the object is out of the picture: a bitmap with nothing in it."""
    return Shape('bitmap', size=tuple(size), crop=(0, 0, 0, 0))


class _Sam2Track:
    """SAM 2.1 following one object; frames go in at full decode size, masks come back small."""
    def __init__(self, engine, step=1, light=None):
        self.engine, self.light = engine, light
        self.fell_back = False
        self.side = 768 if step >= 5 else 1024
        self.previous = None
        self.missed = 0

    def start(self, rgb, alpha):
        self.previous = alpha
        self.missed = 0
        full = _resized(np.where(np.asarray(alpha) > 127, 255, 0).astype(np.uint8), rgb.shape[1::-1], Image.Resampling.NEAREST)
        if hasattr(self.engine, 'next_batch'):
            self.engine.seed(rgb, full, side=self.side, **({"light": self.light} if self.light else {}))
        else:
            self.engine.seed(rgb, full)

    def step(self, rgb, size):
        args = {'output_size': size} if getattr(self.engine, 'resized_output', False) else {}
        return self.alpha(self.engine.next(rgb, **args), size, rgb)

    def alpha(self, result, size, rgb=None):
        if self.light and getattr(self.engine,'tracking_label','') != 'EfficientTAM-S 512':
            self.fell_back = True
        if isinstance(result, Exception):
            raise result
        alpha, present = result[:2]
        if not present or (not getattr(self.engine, 'resized_output', False) and np.count_nonzero(alpha) < 16):
            reasons = {1:'模型目标存在分数未大于零', 2:'有效前景不足 16 像素',
                       3:'模型目标存在分数未大于零且有效前景不足 16 像素',
                       4:'切镜头后的大小或颜色与目标不符'}
            self.miss_reason = reasons.get(result[2] if len(result)>2 else None, '模型未检出目标')
            self.missed += 1
            return None
        if self.missed >= ABSENT_FRAMES:
            # Back after a real gap: where it was before says nothing about where it is now.
            self.previous = None
        self.missed = 0
        if isinstance(alpha, AlphaRegion):
            x,y,r,b = alpha.box
            if not alpha.pixels.size:
                self.miss_reason = '轮廓清理后为空'
                return None
            previous = (self.previous.at(alpha.box) if isinstance(self.previous, AlphaRegion)
                        else self.previous[y:b,x:r] if self.previous is not None else None)
            # Native-resolution ROI keeps narrow hair and small disconnected limbs.
            cleaned = (_clean_large_tracking_tile(alpha.pixels, previous)
                       if self.light and not self.fell_back and alpha.pixels.size > 160000 else
                       clean_model_alpha(alpha.pixels, previous=previous))
            tile = rgb[y:b,x:r] if rgb is not None else None
            if tile is not None and _may_have_text_tail(cleaned,tile,*size):
                cleaned = _trim_text_tails(cleaned,tile,previous=previous,frame_size=size)
            if not np.any(cleaned>=128):
                self.miss_reason = '轮廓清理后为空'
                return None
            self.previous = AlphaRegion(size,alpha.box,cleaned)
            return self.previous
        reduced = alpha if alpha.shape[1::-1] == size else _resized(alpha, size)
        cleaned = clean_model_alpha(reduced, previous=self.previous)
        candidate = _trim_text_tails(cleaned, rgb, previous=self.previous)
        if not np.any(candidate >= 128):
            self.miss_reason = '轮廓清理后为空'
            return None
        self.previous = candidate
        return candidate


def _prefetch_walk(source, anchor, sign, low, high, cancel, *, mark=None):
    """Overlap one bounded group of decoded frames with recurrent GPU inference."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    stop = Event()
    options = {'lazy':True, 'clip_floor':True} if type(source) is VideoFrames else {}
    frames = source.walk(anchor, sign, low, high, lambda: stop.is_set() or cancel(), **options)
    rows = mark(frames) if mark is not None else frames
    # 2026-12-08: the YUV to RGB scaling of the keyed frames (about 5 ms each at 1080p) runs on
    # its own threads; on one thread it, not the model, set the pace once 标准 inferred every
    # second frame. swscale releases the interpreter lock.
    with ThreadPoolExecutor(1, thread_name_prefix='mask-decode') as pool,             ThreadPoolExecutor(3, thread_name_prefix='mask-rgb') as scalers:
        def read():
            group = list(islice(rows, 8))
            if mark is not None:
                # Convert on the producers while the GPU handles the preceding group.
                jobs = [scalers.submit(getattr, frame, 'rgb') for frame, keyed in group
                        if keyed and isinstance(frame, _DeferredFrame)]
                for job in jobs:
                    job.result()
            return group
        future = pool.submit(read)
        try:
            while not cancel() and (batch := future.result()):
                future = pool.submit(read)
                for frame in batch:
                    if cancel():
                        return
                    yield frame
        finally:
            stop.set()
            future.cancel()


def _predictions(marked, tracker_now, manual, cancel):
    """Batch independent encodings. Memory propagation and manual seeds remain ordered."""
    from concurrent.futures import ThreadPoolExecutor
    batch = []
    pending = None
    def infer(engine, frames):
        images = [frame.rgb for frame in frames]
        h, w = images[0].shape[:2]
        scale = min(1., 1080/max(w,h))
        opts = {'output_size':(max(1,round(w*scale)),max(1,round(h*scale)))} if getattr(engine,'resized_output',False) else {}
        if getattr(engine, 'presence_reasons', False):
            opts['with_reasons'] = True
        try:
            return engine.next_batch(images, **opts)
        except Exception as error:
            return [error] * len(images)

    def collect(job):
        if job is not None:
            frames, future = job
            for frame, prediction in zip(frames, future.result(), strict=True):
                if cancel():
                    return
                yield frame, True, prediction

    # Keep one ordered request ahead of CPU cleanup/bitmap encoding. A manual
    # key is a barrier: its new seed must reach the worker before the next job.
    with ThreadPoolExecutor(1, thread_name_prefix='mask-infer') as pool:
        for frame, keyed in marked:
            if cancel():
                return
            tracker = tracker_now()
            barrier = tracker is None or not getattr(tracker.engine, 'batch_supported', False) or frame.ms in manual
            if barrier or keyed:
                if not barrier:
                    engine = tracker.engine
                    batch.append(frame)
                if batch and (barrier or len(batch) >= getattr(tracker.engine, 'batch_size', 3)):
                    prior = pending
                    pending = (batch, pool.submit(infer, engine, batch))
                    batch = []
                    yield from collect(prior)
                if barrier:
                    yield from collect(pending)
                    pending = None
                    yield frame, keyed, None
        if batch and not cancel():
            prior = pending
            pending = (batch, pool.submit(infer, engine, batch))
            yield from collect(prior)
        yield from collect(pending)


def _marked(frames, step, manual):
    """(frame, keyed) for a walk: every ``step``-th frame, hand-made keys and the last frame reached."""
    held, count = None, 0
    for frame in frames:
        if held is not None:
            yield held, count % step == 0 or held.ms in manual
        held, count = frame, count+1
    if held is not None:
        yield held, True


def _adaptive_keys(frames, manual):
    """In fast mode allow ten quiet frames, but re-anchor quickly after a cut or motion."""
    previous = None
    held = None
    gap = 0
    for frame in frames:
        if held is not None:
            thumb = np.asarray(Image.fromarray(held.rgb).resize((96,54), Image.Resampling.BOX), dtype=np.int16)
            gap += 1
            delta = np.abs(thumb-previous).max(axis=2) if previous is not None else None
            changed = np.mean(delta > 32) if delta is not None else 0.
            interval = 2 if changed > .25 else 5 if changed > .025 else 10
            keyed = held.ms in manual or previous is None or gap >= interval
            if keyed:
                previous, gap = thumb, 0
            yield held, keyed
        held = frame
    if held is not None:
        yield held, True


def stride(step, profile, frame_ms, use_sam2=True):
    """Frames between inferred keys. 标准 on a 48 fps or faster source infers every second frame
    (2026-12-08, user: at least twice real time); the one between is the contour-distance blend
    of its neighbours, 17 ms apart."""
    step = max(1, int(step))
    # A frame of 1 ms is one whose length is not known (stills, tests): never taken for a fast source.
    return 2 if use_sam2 and profile == 'standard' and step == 1 and 4 <= frame_ms <= HIGH_RATE_FRAME_MS else step


def propagate(source, ms, mask, direction, low, high, *, cancel=lambda:False,
              progress=lambda count,stamp:None, on_frame=None, use_sam2=True, step=1, on_reuse=None, profile='standard'):
    """Propagate each branch from the same unstyled seed. Human-authored keys reset the reference.

    ``step`` (2026-12-04): a key is written every ``step`` frames, plus the last frame reached and
    every hand-made key; the frames between are the mask's ordinary interpolation. SAM 2.1 is only
    shown the keyed frames, which is where the time goes; the local method still follows every
    frame, since it can only bridge small movements.
    """
    step = max(1, int(step))
    directions = {'forward':(1,), 'backward':(-1,), 'both':(-1,1)}[direction]
    from . import mask_track_cache, sam2_engine
    light = sam2_engine.tracking_weights(profile) if use_sam2 else None
    expected = sam2_engine.EFFICIENT_LABEL if light else sam2_engine.LABEL
    if type(source) is VideoFrames and use_sam2:
        # A separate reader owns this job; shared preview/selection readers keep their path.
        source = VideoFrames(source.path, source.max_side)
        source.hardware = hardware_decode_pays(source.path)
    cache = None
    # Keep the requested stride in the identity even after adapting it to source FPS.
    requested_step = step
    if (use_sam2 and isinstance(source, VideoFrames) and (on_frame is None or on_reuse is not None)
            and sam2_engine.status() == 'ready'):
        from ..runtime_paths import get_runtime_paths
        folder = get_runtime_paths().cache_root / 'object-mask'
        def identity():
            return mask_track_cache.run_id(source,ms,mask,direction,low,high,requested_step,
                                           light or sam2_engine.model_path(),sam2_engine.worker_script(), profile=profile)
        try:
            cache = identity()
        except OSError:
            pass
        if cache and (cached := mask_track_cache.read(folder, cache, cancel)) and not cancel():
            keys, span = cached
            if on_reuse:
                on_reuse(*span)
            progress(len(keys), span[2])
            return Tracking(keys, (), bool(cancel()), expected+' · 缓存')
    if cancel():
        return Tracking((), (), True)
    anchor = source.at(ms)
    first = anchor.rgb
    step = stride(step, profile, anchor.duration_ms, use_sam2)
    height, width = first.shape[:2]
    scale = min(1., (1080 if use_sam2 else 480)/max(width,height))
    seed_size = max(1, round(width*scale)), max(1, round(height*scale))
    seed = mask.alpha(anchor.ms,seed_size,styled=False,ignore_range=True)
    manual = {key.ms:key for key in mask.keys if key.manual}
    additions,lost = [],[]
    if not np.any(seed>127):
        return Tracking((),(anchor.ms,),False, stops=(f"这一帧没有轮廓（素材 {anchor.ms} ms，目标不在画面）。到目标出现的那一帧框选后再追",))
    from contextlib import ExitStack
    held = ExitStack()
    tracker = None
    engine = sam2_engine.shared() if use_sam2 else None
    backend = 'local'
    if engine is not None:
        try:
            held.enter_context(sam2_engine.lease(timeout=8))
        except (TimeoutError, ValueError) as error:
            return Tracking((), (), bool(cancel()), sam2_engine.LABEL,
                            (f"SAM 显存不可用（素材 {anchor.ms} ms，{error}）",))
        tracker = _Sam2Track(engine, step, light)
        held.callback(engine.end)
        backend = sam2_engine.LABEL

    def restart(rgb, shape):
        nonlocal backend
        if tracker is not None:
            try:
                tracker.start(rgb, shape)
                backend = getattr(engine, "tracking_label", sam2_engine.LABEL)
            except Exception as error:
                if str(error) == 'no-gpu':
                    sam2_engine.refuse('no-gpu')
                raise RuntimeError(f"SAM 初始化追踪失败：{error}") from error

    try:
        span = [anchor.ms, anchor.ms, anchor.ms, anchor.ms+anchor.duration_ms]
        interrupted = False
        def observed(frame, key):
            nonlocal interrupted
            span[0] = min(span[0], frame.ms)
            span[1] = max(span[1], frame.ms)
            span[2] = frame.ms
            span[3] = max(span[3], frame.ms+frame.duration_ms)
            interrupted = on_frame is not None and on_frame(frame,key) is False
            return not interrupted
        result = None
        if (profile == 'standard' and requested_step == 1 and tracker is not None and type(source) is VideoFrames
                and source.max_side == 1080 and (on_frame is None or on_reuse is not None)):
            from .mask_stream_host import accelerated
            import logging
            engine.stream_metrics = []
            try:
                engine.start()
                if getattr(engine, 'stream_supported', False):
                    engine.tracking_label = expected
                    result = accelerated(engine, source, anchor, seed, manual, mask, directions, low, high,
                                         cancel, progress, observed, additions, step, expected)
            except (RuntimeError, OSError, ValueError, AttributeError) as exc:
                logging.getLogger(__name__).warning('NVDEC tracking unavailable: %s', exc)
                engine.stream_metrics.append(dict(error=str(exc)))
                if additions:
                    return Tracking(tuple(sorted(additions, key=lambda k:k.ms)),(),bool(cancel()),expected,
                                    (f'显卡追踪中断，已保留可用轮廓：{exc}',),span[2])
        if result is None:
            if profile == 'standard' and type(source) is VideoFrames:
                cache = None  # a compatibility fallback is not a successful NVDEC session
            result = _propagate(source, anchor, first, seed, manual, mask, directions, low, high, cancel, progress,
                                observed, additions, lost, restart, lambda: tracker, lambda: backend, step)
            from dataclasses import replace
            result = replace(result, step=step)
        if tracker is not None and tracker.fell_back:
            from dataclasses import replace
            result = replace(result,backend=sam2_engine.LABEL+' · 轻模型回退')
        if cache and result.backend == expected and anchor.ms == ms and result.keys and not result.stops and not result.lost and not result.cancelled and not interrupted and tracker is not None:
            try:
                if identity() == cache:
                    mask_track_cache.write(folder,cache,result.keys,span,cancel)
            except OSError:
                pass
        return result
    finally:
        held.close()


def _compressed_keys(predictions, cancel):
    """Compress one immutable alpha plane while the next frame is inferred."""
    from concurrent.futures import ThreadPoolExecutor
    from collections import deque
    def encode(alpha):
        if isinstance(alpha, Shape):
            return alpha
        return alpha.bitmap() if isinstance(alpha, AlphaRegion) else Shape.bitmap(alpha)
    with ThreadPoolExecutor(2, thread_name_prefix='mask-bitmap') as encoder:
        pending = deque()
        def deliver():
            frame,key,future = pending.popleft()
            return frame,key or Key(frame.ms,future.result(),False)
        try:
            for frame, authored, alpha in predictions:
                if cancel():
                    return
                pending.append((frame, authored, None if authored else encoder.submit(encode, alpha)))
                if len(pending)>=3:
                    yield deliver()
            while pending and not cancel():
                yield deliver()
        finally:
            for _,_,future in pending:
                if future is not None:
                    future.cancel()


def _propagate(source, anchor, first, seed, manual, mask, directions, low, high, cancel, progress, on_frame,
               additions, lost, restart, tracker_now, backend_now, step=1):
    stops, gaps, final = [], [], None
    for sign in directions:
        label = "往结尾" if sign == 1 else "往开头"
        previous,alpha = first,seed
        reference = None
        if cancel():
            break
        if (sign < 0 and anchor.ms <= low) or (sign > 0 and anchor.ms+anchor.duration_ms >= high):
            continue
        try:
            restart(anchor.rgb, seed)
        except RuntimeError as error:
            stops.append(f"{label}：{error}（素材 {anchor.ms} ms）")
            break
        if tracker_now() is None:
            previous = _small(previous,480)
            alpha = _resized(alpha, previous.shape[1::-1])
            reference = _centres(previous[alpha>127])
        def mark(frames):
            return (_adaptive_keys(frames, manual) if step >= 5 and tracker_now() is not None
                    else _marked(frames, step, manual))
        if tracker_now() is not None and isinstance(source, VideoFrames):
            marked = _prefetch_walk(source,anchor.ms,sign,low,high,cancel,mark=mark)
        else:
            opts = {'clip_floor':True} if type(source) is VideoFrames else {}
            marked = mark(source.walk(anchor.ms,sign,low,high,cancel,**opts))
        reached = anchor
        mark_start = len(additions)
        trailing = None
        def predict():
            nonlocal previous, alpha, reference, reached, trailing
            remainder = np.zeros(2)  # independent for each direction
            misses = []         # (frame, reason) since the object was last seen
            beat = None         #素材 ms of the newest hidden key written in this gap
            def close_gap():
                """The object is back (or a hand-made key takes over): end the hidden stretch."""
                if len(misses) >= ABSENT_FRAMES:
                    gaps.append((misses[0][0].ms, misses[-1][0].ms))
                    if misses[-1][0].ms != beat:
                        yield misses[-1][0], None, absent_shape(size)
                misses.clear()
            for frame, keyed, prediction in _predictions(marked, tracker_now, manual, cancel):
                if cancel():
                    break
                if not keyed and tracker_now() is not None:
                    continue
                reached = frame
                current = None if tracker_now() is not None else _small(frame.rgb,480)
                h, w = frame.rgb.shape[:2]
                scale = min(1., (1080 if tracker_now() else 480)/max(w,h))
                size = (max(1,round(w*scale)),max(1,round(h*scale)))
                if frame.ms in manual:
                    remainder.fill(0)
                    yield from close_gap()
                    alpha = mask.alpha(frame.ms,size,styled=False,ignore_range=True)
                    if not np.any(alpha>127):
                        lost.append(frame.ms)
                        stops.append(f"{label}：手动轮廓为空（素材 {frame.ms} ms）")
                        return
                    try:
                        restart(frame.rgb, alpha)
                    except RuntimeError as error:
                        stops.append(f"{label}：{error}（素材 {frame.ms} ms）")
                        return
                    if tracker_now() is None:
                        current = _small(frame.rgb,480)
                        alpha = _resized(alpha, current.shape[1::-1])
                        reference = _centres(current[alpha>127])
                else:
                    tracker = tracker_now()
                    if tracker is not None:
                        try:
                            candidate = tracker.alpha(prediction, size, frame.rgb) if prediction is not None else tracker.step(frame.rgb, size)
                        except Exception as error:
                            stops.append(f"{label}：SAM 推理失败（素材 {frame.ms} ms，{error}）")
                            return
                        if candidate is None:
                            # Out of the picture. The mask is hidden from the first missed frame
                            # and the run keeps looking: SAM's memory finds the object again
                            # after a cut back or an occlusion.
                            misses.append((frame, tracker.miss_reason))
                            if abs(frame.ms-misses[0][0].ms) > ABSENT_LIMIT_MS:
                                break
                            if len(misses) == ABSENT_FRAMES:
                                beat = misses[0][0].ms
                                yield misses[0][0], None, absent_shape(size)
                            elif len(misses) > ABSENT_FRAMES and abs(frame.ms-beat) >= ABSENT_BEAT_MS:
                                beat = frame.ms
                                yield frame, None, absent_shape(size)
                            continue
                        yield from close_gap()
                        alpha = candidate
                    else:
                        candidate = _next_mask(previous,current,alpha,reference,remainder)
                        if candidate is None:
                            remainder.fill(0)
                            misses.append((frame, '基础追踪无法匹配'))
                            if len(misses) < 3:
                                continue
                            break
                        alpha = candidate
                        misses.clear()
                previous = frame.rgb if current is None else current
                if not keyed:
                    continue
                yield frame, manual.get(frame.ms), alpha
            if cancel():
                return
            first_ms = misses[0][0].ms if misses else None
            last_ms = misses[-1][0].ms if misses else None
            if misses and tracker_now() is None:
                lost.append(first_ms)
                stops.append(f"{label}：{misses[0][1]}，素材 {first_ms} ms 起，至 {last_ms} ms 未恢复")
            elif len(misses) >= ABSENT_FRAMES:
                # It never came back: one hidden key stays where it left, the rest of the search goes.
                trailing = first_ms
                gaps.append((first_ms, last_ms))
                if abs(last_ms-first_ms) > ABSENT_LIMIT_MS:
                    lost.append(first_ms)
                    stops.append(f"{label}：目标从素材 {first_ms} ms 起 {ABSENT_LIMIT_MS//1000} 秒没有再出现，已停止寻找。"
                                 f"到它重新出现的那一帧框选，可以从那里继续追")
                else:
                    stops.append(f"{label}：目标在素材 {first_ms} ms 离开画面，到范围尽头没有再出现")
            elif type(source) is VideoFrames and sign < 0 and reached.ms > low:
                stops.append(f"{label}：解码在素材 {reached.ms} ms 结束，请求起点 {low} ms")
            elif isinstance(source, VideoFrames) and sign == 1 and reached.ms + reached.duration_ms < high-1:
                stops.append(f"{label}：解码在素材 {reached.ms} ms 提前结束，请求终点 {high} ms")

        def checked_predictions():
            import av
            try:
                yield from predict()
            except (OSError, av.error.FFmpegError) as error:
                stops.append(f"{label}：解码或读取失败，上次素材位置 {reached.ms} ms（{error}）")

        for frame, key in _compressed_keys(checked_predictions(), cancel):
            if on_frame is not None and on_frame(frame, key) is False:
                break
            if not key.manual:
                additions.append(key)
            final = frame.ms
            progress(len(additions),frame.ms)
        if trailing is not None:
            additions[mark_start:] = [key for key in additions[mark_start:] if sign*(key.ms-trailing) <= 0]
            final = trailing
    return Tracking(tuple(sorted(additions,key=lambda key:key.ms)),tuple(lost),bool(cancel()),backend_now(),tuple(stops),
                    final, tuple(sorted(gaps)))
