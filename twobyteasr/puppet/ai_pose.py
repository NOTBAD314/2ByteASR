"""Where a drawn character's head and limbs are, and the bones made from that (no Qt, no engine).

``joints(rgba)`` asks DWPose (``MODEL_NAME``, 133 points of body, face and hands), an optional file the user downloads
with a button that says its name, source and size. It runs in the picture-text scan's own Python
(``recognition/visual_ocr_runtime``), which has ONNX Runtime, by ``scripts/puppet_pose_worker.py``; the app never
imports ONNX Runtime. The box around the person is what is drawn in the picture, so no detector is needed.

``template_joints(picture)`` is the stand-in without any download: the head by the patch of skin of the face, or by the
outline's proportions, body and limbs by where a standing figure has them, moved onto the outline. The user corrects
the bones by hand.

Joints are ``{name: [x, y, confidence 0..1]}`` in the picture's pixels. ``_l`` is the side on the left of the picture,
whichever way the character faces. The names: head_top, head (its middle), nose, eye_l, eye_r, mouth, chin, neck,
shoulder_*, elbow_*, wrist_*, hand_*, hip (the middle), hip_*, knee_*, ankle_*, toe_*.

``pose_bones(document, joints, alphas)`` builds root, hip, spine, neck, head, arms and legs from them. A document of one
picture gets a grid mesh with automatic weights and a few parameters (breathing by itself, head and body to turn); in
a layered one each part hangs on the bone its tag names, limbs and body bend across their bones. Agents give joints of
their own the same way.
"""
from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path

import numpy as np

from ..i18n import tr

LABEL = 'DWPose'
MODEL_FOLDER = 'DWPose'
MODEL_NAME = 'dw-ll_ucoco_384.onnx'
MODEL_SIZE = 134_399_116
MODEL_SHA256 = '724f4ff2439ed61afb86fb8a1951ec39c6220682803b4a8bd4f598cd913b1843'
REPOSITORY = 'yzd-v/DWPose'
REVISION = '1a7144101628d69ee7a3768d1ee3a094070dc388'
_FILE = f'/{REPOSITORY}/resolve/{REVISION}/{MODEL_NAME}'
MODEL_URLS = ('https://hf-mirror.com'+_FILE, 'https://huggingface.co'+_FILE)
LICENSE = 'Apache-2.0'
SOURCE = 'Hugging Face '+REPOSITORY
TIMEOUT_S = 180                 # the model read from a cold disk and one picture
SURE = .3                       # a joint less sure than this is not used for a limb

SIDES = ('l', 'r')
LIMBS = {'arm': ('shoulder', 'elbow'), 'forearm': ('elbow', 'wrist'), 'hand': ('wrist', 'hand'),
         'leg': ('hip', 'knee'), 'shin': ('knee', 'ankle'), 'foot': ('ankle', 'toe')}
ABOVE = {'arm': 'spine', 'forearm': 'arm', 'hand': 'forearm', 'leg': 'hip', 'shin': 'leg', 'foot': 'shin'}
HEAD_TAGS = ('head', 'face', 'hair_front', 'hair_side', 'hair_back', 'ear_l', 'ear_r', 'brow_l', 'brow_r', 'eye_l', 'eye_r',
             'eyewhite_l', 'eyewhite_r', 'iris_l', 'iris_r', 'lash_l', 'lash_r', 'nose', 'mouth', 'mouth_open')
_log = logging.getLogger(__name__)
_downloading = threading.Lock()


class PoseUnavailable(RuntimeError):
    """DWPose cannot say where the joints are. Its text is a whole translated sentence for the user."""


# ---------------------------------------------------------------- the model file

def _paths():
    from ..runtime_paths import get_runtime_paths
    return get_runtime_paths()


def model_path() -> Path:
    return Path(_paths().model_root)/MODEL_FOLDER/MODEL_NAME


def worker_script() -> Path:
    return Path(_paths().install_root)/'scripts'/'puppet_pose_worker.py'


def runtime_python() -> str:
    """The picture-text scan's interpreter, '' while the user has not downloaded it."""
    from ..recognition import visual_ocr_runtime
    try:
        return visual_ocr_runtime.runtime_python()
    except Exception:               # a broken runtime folder reads as "not there"
        return ''


def status() -> str:
    """'ready', 'missing' (``install`` fetches what is not there) or 'unsupported' (this system or build)."""
    from ..recognition import visual_ocr_runtime
    try:
        if not worker_script().is_file() or visual_ocr_runtime.status() == 'unsupported':
            return 'unsupported'
        return 'ready' if runtime_python() and model_path().stat().st_size == MODEL_SIZE else 'missing'
    except OSError:
        return 'missing'


def installed() -> bool:
    return status() == 'ready'


def download_size() -> int:
    """Bytes ``install`` would fetch now: the model, and the picture-text scan's runtime when that is not there."""
    from ..recognition import visual_ocr_runtime
    try:
        model = 0 if model_path().stat().st_size == MODEL_SIZE else MODEL_SIZE
    except OSError:
        model = MODEL_SIZE
    return model+(0 if runtime_python() else visual_ocr_runtime.download_bytes())


def install(progress=None, stopped=None) -> None:
    """Fetch what is missing, only ever after the user's click on a button that says what and how much. For a thread.

    ``progress(share 0..1 or None, words)``. A download that is stopped (``InterruptedError``) or fails
    (``PoseUnavailable``) is kept and goes on from there next time."""
    from ..recognition import visual_ocr_runtime
    progress, stopped = progress or (lambda share, words: None), stopped or (lambda: False)
    state = status()
    if state == 'unsupported':
        raise PoseUnavailable(tr('这台电脑或这个版本不能用 DWPose 找关节；可以用不下载的自动绑骨，再自己挪骨骼'))
    if state == 'ready':
        return
    if not _downloading.acquire(blocking=False):
        raise PoseUnavailable(tr('DWPose 正在下载，请等它完成'))
    try:
        if not runtime_python():
            try:
                visual_ocr_runtime.install(lambda words, share: progress(share, tr(words)), stopped)
            except visual_ocr_runtime.InstallCancelled as error:
                raise InterruptedError from error
            except visual_ocr_runtime.InstallFailed as error:
                _log.warning('the runtime for DWPose is not ready: %s', error)
                raise PoseUnavailable(tr('DWPose 要用的运行环境没有准备好，请检查网络后再试')) from error
        fetch_model(model_path(), progress, stopped)
    finally:
        _downloading.release()


def fetch_model(target, progress=lambda share, words: None, stopped=lambda: False) -> Path:
    """Download the model to ``target`` with the app's downloader: mirrors, resumed, size and SHA-256 checked."""
    from ..local_models import optional_components as components
    target = Path(target)
    if _verified(target):
        return target
    staging = target.parent/'.downloads'
    staging.mkdir(parents=True, exist_ok=True)
    item = components.Component(
        id='dwpose', title=LABEL, summary='', version=REVISION[:8], license=LICENSE, entry='', entry_sha256='',
        archive=components.Archive(file=MODEL_NAME, sha256=MODEL_SHA256, size=MODEL_SIZE, sources=MODEL_URLS))

    def told(done, total):
        progress(done/max(1, total), tr('正在下载 DWPose {done} / {total} MB', done=done//1_048_576, total=total//1_048_576))
    try:
        fetched = components._download(item, staging, list(MODEL_URLS), told, stopped)
        os.replace(fetched, target)
    except components.ComponentError as error:
        if error.code == 'cancelled':
            raise InterruptedError from error
        _log.warning('DWPose was not downloaded: %s', error)
        raise PoseUnavailable(tr('DWPose 没有下载完成，请检查网络后再试；已下载的部分会保留')) from error
    except OSError as error:
        _log.warning('DWPose cannot be put in the model folder: %s', error)
        raise PoseUnavailable(tr('读写文件失败，请检查磁盘空间和文件权限')) from error
    _tidied(staging)
    return target


def _verified(path) -> bool:
    import hashlib
    try:
        if path.stat().st_size != MODEL_SIZE:
            return False
        digest = hashlib.sha256()
        with open(path, 'rb') as file:
            for block in iter(lambda: file.read(1 << 20), b''):
                digest.update(block)
        return digest.hexdigest() == MODEL_SHA256
    except OSError:
        return False


def _tidied(folder) -> None:
    import shutil
    shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------- asking the model

def joints(rgba, *, stopped=lambda: False, python=None, model=None) -> dict[str, list[float]]:
    """The joints DWPose sees in the picture. ``PoseUnavailable`` when it is not installed or fails. For a thread."""
    from PIL import Image
    from ..system.processes import external_python_environment, hidden_subprocess_kwargs
    python, model = python or runtime_python(), Path(model or model_path())
    if not python or not model.is_file():
        raise PoseUnavailable(tr('还没有下载 DWPose'))
    box = figure_box(rgba[..., 3] if rgba.shape[2] == 4 else np.full(rgba.shape[:2], 255, np.uint8))
    if box is None:
        raise PoseUnavailable(tr('这张图是空的'))
    with tempfile.TemporaryDirectory(prefix='puppet-pose-') as work:
        work = Path(work)
        picture = Image.fromarray(rgba).convert('RGBA')
        Image.alpha_composite(Image.new('RGBA', picture.size, (128, 128, 128, 255)), picture).convert('RGB').save(
            work/'picture.png', compress_level=1)
        (work/'request.json').write_text(json.dumps(dict(
            model=str(model), picture=str(work/'picture.png'), box=[float(value) for value in box],
            reply=str(work/'reply.json'))), encoding='utf-8')
        with open(work/'errors.txt', 'wb') as errors:
            process = subprocess.Popen([str(python), '-I', '-X', 'utf8', '-B', str(worker_script()), '--request',
                                        str(work/'request.json')], stdin=subprocess.DEVNULL, stdout=errors, stderr=errors,
                                       cwd=str(Path(python).parent), env=external_python_environment(),
                                       **hidden_subprocess_kwargs())
            deadline = time.monotonic()+TIMEOUT_S
            try:
                while process.poll() is None:
                    if stopped():
                        raise InterruptedError
                    if time.monotonic() > deadline:
                        break
                    time.sleep(.05)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
        try:
            points = json.loads((work/'reply.json').read_text(encoding='utf-8'))['points']
        except (OSError, ValueError, KeyError, TypeError) as error:
            tail = (work/'errors.txt').read_bytes().decode('utf-8', 'replace').strip().splitlines()
            _log.warning('DWPose gave no joints (exit %s): %s', process.returncode, tail[-1] if tail else '')
            raise PoseUnavailable(tr('DWPose 这次没有跑成，已改用按轮廓估计的关节')) from error
    return named(points)


BODY = ('nose', 'eye', 'eye', 'ear', 'ear', 'shoulder', 'shoulder', 'elbow', 'elbow', 'wrist', 'wrist', 'hip', 'hip', 'knee',
        'knee', 'ankle', 'ankle')          # 0..16, the character's left one first


def named(points) -> dict[str, list[float]]:
    """The joints by name from the model's 133 points [x, y, score]: 17 of the body, 6 of the feet, 68 of the face, 21
    of each hand, the character's own left before its right (COCO-WholeBody)."""
    points = [[float(value) for value in point] for point in points]
    if len(points) != 133:
        raise ValueError('expected 133 points')
    # Seen from the front its left is on the right of the picture; the surest pair says which way it faces.
    pair = max((5, 11, 1), key=lambda pair: min(points[pair][2], points[pair+1][2]))
    own_left = 'r' if points[pair][0] >= points[pair+1][0] else 'l'
    side_of = {0: own_left, 1: 'l' if own_left == 'r' else 'r'}
    out = {'nose': points[0]}
    for index, name in enumerate(BODY[1:], 1):
        out[f'{name}_{side_of[(index-1) % 2]}'] = points[index]
    for start, side in ((17, side_of[0]), (20, side_of[1])):
        out[f'toe_{side}'] = _mean(points[start:start+2])
    for start, side in ((91, side_of[0]), (112, side_of[1])):
        out[f'hand_{side}'] = points[start+9]                       # where the middle finger begins
    out['chin'], out['mouth'] = points[23+8], _mean(points[23+48:23+68])
    out['neck'] = _mean([out['shoulder_l'], out['shoulder_r']])
    out['hip'] = _mean([out['hip_l'], out['hip_r']])
    eyes = _mean([out['eye_l'], out['eye_r']])
    chin = out['chin'] if out['chin'][2] >= SURE else None
    if chin is None:                                                # a drawn face: from eyes and nose
        chin = [2.6*out['nose'][0]-1.6*eyes[0], 2.6*out['nose'][1]-1.6*eyes[1], min(out['nose'][2], eyes[2])]
        out['chin'] = chin
    out['head'] = eyes[:]
    out['head_top'] = [2.1*eyes[0]-1.1*chin[0], 2.1*eyes[1]-1.1*chin[1], min(eyes[2], chin[2])]
    return {name: [round(x, 2), round(y, 2), round(min(1., max(0., score)), 3)] for name, (x, y, score) in out.items()}


def _mean(points):
    return [sum(point[0] for point in points)/len(points), sum(point[1] for point in points)/len(points),
            min(point[2] for point in points)]


CORE = ('head_top', 'head', 'chin', 'neck', 'hip')     # bones are put on these however unsure they are


def trusted(found, guess) -> tuple[dict[str, list[float]], bool]:
    """(joints, whether DWPose saw a figure): DWPose's where it is sure, the outline's ``guess`` where it is not.

    A chibi, an animal or a picture without a body gives DWPose nothing it knows: every point is a guess under ``SURE``
    and put on it, head and hip land anywhere. Without both shoulders or the head and the nose, ``guess`` alone."""
    def sure(name):
        return found.get(name) is not None and found[name][2] >= SURE
    if not (sure('shoulder_l') and sure('shoulder_r')) and not (sure('head') and sure('nose')):
        return dict(guess), False
    out = {}
    for name in {*found, *guess}:
        if sure(name) or (name not in guess and name not in CORE):
            out[name] = found[name]
        elif name in guess:
            out[name] = guess[name]
    return out, True


def middle(joints, one, other):
    """Halfway between two joints, (x, y); None without both."""
    if joints.get(one) is None or joints.get(other) is None:
        return None
    return (joints[one][0]+joints[other][0])/2, (joints[one][1]+joints[other][1])/2


# ---------------------------------------------------------------- without the model

def figure_box(alpha):
    """(left, top, right, bottom) of what is drawn, crumbs left out; None for an empty picture."""
    import cv2
    count, labels, stats, _centres = cv2.connectedComponentsWithStats((alpha > 40).astype(np.uint8), connectivity=8)
    if count < 2:
        return None
    areas = stats[1:, cv2.CC_STAT_AREA]
    kept = stats[1:][areas >= .01*areas.max()]
    left, top = kept[:, cv2.CC_STAT_LEFT].min(), kept[:, cv2.CC_STAT_TOP].min()
    right = (kept[:, cv2.CC_STAT_LEFT]+kept[:, cv2.CC_STAT_WIDTH]).max()
    bottom = (kept[:, cv2.CC_STAT_TOP]+kept[:, cv2.CC_STAT_HEIGHT]).max()
    return int(left), int(top), int(right), int(bottom)


def skin_mask(rgba) -> np.ndarray:
    """Pixels with the colours drawings give skin: light and a little warm, or a brown of the same hue."""
    red, green, blue = (rgba[..., index].astype(np.int16) for index in range(3))
    light = (red > 195) & (red >= green) & (green >= blue-2) & (red-blue >= 7) & (red-blue <= 120) & (green > 130)
    brown = (red > 110) & (red <= 195) & (red-green >= 18) & (green-blue >= 8) & (red-blue <= 110)
    return (light | brown) & (rgba[..., 3] > 200)


def face_spot(rgba, joints=None):
    """((x, y) inside the skin of the face, the mask of that patch), or (None, None). With joints that are sure of the
    nose, what is under it; otherwise the largest patch in the upper part, weighed by how round it is."""
    import cv2
    box = figure_box(rgba[..., 3])
    if box is None:
        return None, None
    left, top, right, bottom = box
    size = max(right-left, bottom-top)
    skin = cv2.morphologyEx(skin_mask(rgba).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    seen, wide_ = skin > 0, max(3, round(.035*size)) | 1
    # Glasses, strands of hair and eyes cut a face into patches: what is this near belongs together.
    skin = cv2.morphologyEx(skin, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (wide_, wide_)))
    count, labels, stats, centres = cv2.connectedComponentsWithStats(skin, connectivity=4)
    nose = (joints or {}).get('nose')
    best, worth = 0, 0.
    for number in range(1, count):
        area, (x, y) = stats[number, cv2.CC_STAT_AREA], centres[number]
        if area < .0006*size*size:
            continue
        wide, high = stats[number, cv2.CC_STAT_WIDTH], stats[number, cv2.CC_STAT_HEIGHT]
        here = area*min(1., 1.6*min(wide, high)/max(wide, high))
        # The face is in the upper part of a tall figure and near the middle of a figure that is all head.
        here *= math.exp(-((y-top)/(bottom-top)/(.45 if bottom-top > 1.7*(right-left) else .9))**2)
        here *= math.exp(-((x-(left+right)/2)/(.35*(right-left)+1))**2)
        if nose is not None and nose[2] >= SURE:
            here *= math.exp(-math.hypot(x-nose[0], y-nose[1])/(.08*size))
        if here > worth:
            best, worth = number, here
    if not best:
        return None, None
    patch = labels == best
    x, y, across, down = (int(stats[best, field]) for field in range(4))
    for number in range(1, count):          # the forehead on the other side of a fringe, a cheek beside a lock of hair
        u, v = centres[number]
        if (number != best and stats[number, cv2.CC_STAT_AREA] >= .0002*size*size and x-.08*across <= u <= x+1.08*across
                and y-.75*across <= v <= y+down):
            patch |= labels == number
    patch &= seen
    deep = cv2.distanceTransform(np.pad(patch.astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
    row, column = np.unravel_index(int(deep.argmax()), deep.shape)
    return (float(column), float(row)), patch


def template_joints(picture) -> dict[str, list[float]]:
    """Joints of a figure that stands and faces us, by its outline and, with colours, its skin. ``picture``: the alpha
    (h, w), or the picture (h, w, 4). A guess never says more than .5; what the picture does not seem to have (the
    legs of a bust, the body of a head alone) is not there."""
    import cv2
    picture = np.asarray(picture)
    share = min(1., 640/max(picture.shape[:2]))
    if share < 1:
        small = cv2.resize(picture, (max(1, round(picture.shape[1]*share)), max(1, round(picture.shape[0]*share))),
                           interpolation=cv2.INTER_AREA)
        return {name: [round(x/share, 1), round(y/share, 1), sure] for name, (x, y, sure) in template_joints(small).items()}
    alpha = picture if picture.ndim == 2 else picture[..., 3]
    box = figure_box(alpha)
    if box is None:
        return {}
    left, top, right, bottom = box
    wide, high = right-left, bottom-top
    drawn = alpha > 40
    spot, patch = face_spot(picture) if picture.ndim == 3 else (None, None)
    centre = _row_middle(drawn, top, top+.3*high) or (left+right)/2
    if spot is not None:
        rows, columns = np.flatnonzero(patch.any(axis=1)), np.flatnonzero(patch.any(axis=0))
        chin, centre = float(rows[-1]), float((columns[0]+columns[-1])/2)
        # The skin of a drawn face reaches from the fringe to the chin; a neck of the same colour is cut off by width.
        widths = patch.sum(axis=1)
        broad = np.flatnonzero(widths >= .45*widths.max())
        chin = float(broad[-1]) if len(broad) else chin
        face_high = max(chin-float(rows[0]), .55*float(columns[-1]-columns[0]))
        crown = max(float(top), chin-2.1*face_high)
    else:
        share = float(np.interp(high/max(1, wide), (1.1, 1.5, 2.1, 3.2), (1., .55, .3, .16)))
        crown, chin = float(top), top+share*high
        if share < .95:                 # a neck is the narrowest place not far below
            rows = np.arange(int(top+.6*share*high), min(bottom, int(top+1.7*share*high)))
            widths = np.array([np.count_nonzero(drawn[row]) for row in rows])
            if len(rows) and widths.min() < .7*widths.max():
                chin = float(rows[int(widths.argmin())])-.08*share*high
    head = max(8., chin-crown)
    out = {'head_top': [centre, crown, .5], 'head': [centre, (crown+chin)/2, .5], 'chin': [centre, chin, .5]}
    if spot is not None:
        out['nose'] = [centre, spot[1], .4]
    below = bottom-chin
    if below < .45*head:                # nothing but a head
        out['neck'] = [centre, min(float(bottom), chin+.05*head), .2]
        return _whole(out, alpha.shape)
    neck = chin+.12*min(head, below)
    out['neck'] = [centre, neck, .4]
    bust = bottom >= alpha.shape[0]-2 and np.count_nonzero(drawn[bottom-1]) > .3*wide
    body = max(below, 4.2*head) if bust else bottom-neck
    hip = min(neck+.4*body, bottom-.04*high)
    middle_x = _row_middle(drawn, neck, hip) or centre
    out['hip'] = [middle_x, hip, .4]
    shoulder = neck+.1*(hip-neck)
    half = min(_half_width(drawn, middle_x, shoulder+.1*(hip-neck)), .75*head)*.72
    for side, sign in (('l', -1), ('r', 1)):
        out[f'shoulder_{side}'] = [middle_x+sign*half, shoulder, .4]
        reach = _reach(drawn, middle_x, sign, neck, hip+.15*body)
        if reach is not None and reach[0] > 1.35*half:
            away, row = reach
            spread = abs(row-shoulder) < .9*away and away > 1.9*half
            x, y = middle_x+sign*away*.94, row if spread else hip+.02*body
            if not spread:              # it hangs: down the outside of the outline
                x = middle_x+sign*.86*_half_width(drawn, middle_x, y, sign)
            elbow = (middle_x+sign*half+x)/2+(0 if spread else sign*.1*half), (shoulder+y)/2
            out[f'elbow_{side}'], out[f'wrist_{side}'] = [*elbow, .3], [x, y, .3]
        if not bust:
            foot = bottom-.03*high
            spread = _half_width(drawn, middle_x, foot-.04*high)
            out[f'hip_{side}'] = [middle_x+sign*.42*half, hip, .35]
            x = middle_x+sign*max(.3*half, min(.55*spread, 1.1*half))
            out[f'knee_{side}'] = [(out[f'hip_{side}'][0]+x)/2, (hip+foot)/2, .35]
            out[f'ankle_{side}'] = [x, foot, .35]
            out[f'toe_{side}'] = [x+sign*.2*half, float(bottom), .25]
    return _whole(out, alpha.shape)


def _whole(found, shape):
    return {name: [round(min(max(float(x), 0.), shape[1]-1.), 1), round(min(max(float(y), 0.), shape[0]-1.), 1), sure]
            for name, (x, y, sure) in found.items()}


def _row_middle(drawn, top, bottom):
    rows = drawn[max(0, int(top)):max(1, int(bottom)+1)]
    columns = np.nonzero(rows)[1]
    return float(np.median(columns)) if len(columns) else None


def _half_width(drawn, centre, row, sign=0):
    """How far the outline reaches from the middle on this row, without a gap; both sides' mean without a sign."""
    line = drawn[min(max(int(row), 0), drawn.shape[0]-1)]
    at = min(max(int(centre), 0), len(line)-1)
    right = np.flatnonzero(~line[at:])
    left = np.flatnonzero(~line[:at+1][::-1])
    right, left = float(right[0] if len(right) else len(line)-at), float(left[0] if len(left) else at+1)
    return right if sign > 0 else left if sign < 0 else (left+right)/2


def _reach(drawn, centre, sign, top, bottom):
    """(the farthest the outline goes to this side between two rows, the row it does)."""
    rows = np.arange(max(0, int(top)), min(drawn.shape[0], int(bottom)))
    best = None
    for row in rows[::max(1, len(rows)//120)]:
        columns = np.flatnonzero(drawn[row])
        if len(columns):
            away = sign*((columns[-1] if sign > 0 else columns[0])-centre)
            if best is None or away > best[0]:
                best = float(away), float(row)
    return best


def ears_on_top(alpha, joints):
    """[what stands up from the head on the left, on the right] as boxes (left, top, right, bottom): animal ears; None
    where there is none."""
    import cv2
    box = figure_box(alpha)
    if box is None or 'chin' not in joints:
        return [None, None]
    left, top, right, bottom = box
    drawn = (alpha > 40).astype(np.uint8)
    chin, centre = joints['chin'][1], joints['chin'][0]
    head = drawn.copy()
    head[int(min(chin, bottom)):] = 0
    # What is left of the head once everything slim is gone; what it loses near the top are the ears.
    width = np.count_nonzero(head, axis=1).max()
    size = max(5, int(.42*width)) | 1
    round_ = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    pad = size
    core = cv2.morphologyEx(cv2.copyMakeBorder(head, pad, 0, pad, pad, cv2.BORDER_CONSTANT, value=0), cv2.MORPH_OPEN, round_)
    core = core[pad:, pad:-pad]
    if not core.any():
        return [None, None]
    crown = np.flatnonzero(core.any(axis=1))[0]
    count, labels, stats, centres = cv2.connectedComponentsWithStats((head & (1-cv2.dilate(core, np.ones((5, 5), np.uint8)))),
                                                                     connectivity=4)
    found = [None, None]
    areas = [0, 0]
    for number in range(1, count):
        area, high = stats[number, cv2.CC_STAT_AREA], stats[number, cv2.CC_STAT_HEIGHT]
        if area < .012*width*width or stats[number, cv2.CC_STAT_TOP] > crown or high < .15*width:
            continue
        side = int(centres[number][0] >= centre)
        if area > areas[side]:
            x, y, wide = (int(stats[number, field]) for field in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH))
            # It goes on a little over the head, where the core hides its root.
            room, inward = .03*width, .12*width
            found[side] = (x-(room if not side else inward), y-room, x+wide+(inward if not side else room), y+high+inward)
            areas[side] = area
    return found


# ---------------------------------------------------------------- bones

def bones_of(joints, canvas=None) -> list[dict]:
    """root, hip, spine, neck, head and the limbs whose joints are there, each with its tag for id."""
    joints = {name: [float(point[0]), float(point[1]), float(point[2]) if len(point) > 2 else 1.]
              for name, point in joints.items() if point is not None}
    bones = []

    def add(tag, head, tail, parent):
        bones.append({'id': tag, 'name': str(bone_name(tag)), 'parent': parent, 'head': [round(head[0], 2), round(head[1], 2)],
                      'tail': [round(tail[0], 2), round(tail[1], 2)], 'tags': [tag]})

    neck = joints.get('neck') or joints.get('chin') or joints.get('head')
    if neck is None:
        raise PoseUnavailable(tr('没有找到头和脖子，不能自动绑骨；可以自己加骨骼'))
    chin = joints.get('chin') or neck
    crown = joints.get('head_top') or [chin[0], chin[1]-max(20., .2*(canvas or [0, 400])[1]), 0]
    hip = joints.get('hip')
    if hip is None and 'hip_l' in joints and 'hip_r' in joints:
        hip = _mean([joints['hip_l'], joints['hip_r']])
    feet = [joints[name] for name in ('ankle_l', 'ankle_r') if name in joints]
    if hip is None:                                         # a head alone: it turns about its chin
        long = max(10., abs(chin[1]-crown[1]))
        add('root', (chin[0], chin[1]+.1*long), (chin[0], chin[1]), None)
        add('head', chin, crown, 'root')
        return bones
    ground = max(point[1] for point in feet) if feet else hip[1]+.2*abs(hip[1]-neck[1])
    add('root', (hip[0], ground), (hip[0], ground-.1*abs(ground-neck[1])), None)
    add('hip', hip, (hip[0]+.18*(neck[0]-hip[0]), hip[1]+.18*(neck[1]-hip[1])), 'root')
    add('spine', bones[-1]['tail'], neck, 'hip')
    base = (neck[0]+.75*(chin[0]-neck[0]), neck[1]+.75*(chin[1]-neck[1])) if math.dist(neck[:2], chin[:2]) > 4 else neck
    if base is not neck:
        add('neck', neck, base, 'spine')
    add('head', base, crown, bones[-1]['id'])
    for side in SIDES:
        for limb, (start, end) in LIMBS.items():
            one, other = joints.get(f'{start}_{side}'), joints.get(f'{end}_{side}')
            above = ABOVE[limb] if limb in ('arm', 'leg') else f'{ABOVE[limb]}_{side}'
            if one is None or not any(bone['id'] == above for bone in bones):
                continue
            if other is None or min(one[2], other[2]) < (SURE if limb in ('arm', 'forearm') else .2):
                continue
            if math.dist(one[:2], other[:2]) >= 4:
                add(f'{limb}_{side}', one, other, above)
    return bones


def bone_name(tag) -> str:
    stem, _line, side = tag.rpartition('_')
    names = {'root': tr('整体'), 'hip': tr('胯部'), 'spine': tr('躯干'), 'neck': tr('脖子'), 'head': tr('头')}
    if tag in names:
        return names[tag]
    limb = {'arm': tr('手臂'), 'forearm': tr('前臂'), 'hand': tr('手'), 'leg': tr('大腿'), 'shin': tr('小腿'),
            'foot': tr('脚')}[stem]
    return tr('左{limb}', limb=limb) if side == 'l' else tr('右{limb}', limb=limb)


def pose_bones(document: Mapping, joints: Mapping, alphas: Mapping) -> dict:
    """The document with bones made from ``joints`` (see the module's text) and its parts on them. ``alphas``: {part id:
    the alpha of its texture}, as ``layers.alphas`` gives them. Bones, weights and parameters it had are replaced; its
    pins and chains stay where the mesh they are on does."""
    from . import document as documents
    out = {key: value for key, value in document.items() if key not in ('bones', 'ik', 'parameters', 'keyforms', 'expressions')}
    bones = out['bones'] = bones_of(joints, (document['canvas']['width'], document['canvas']['height']))
    known = {bone['id'] for bone in bones}
    out['parts'] = [{key: value for key, value in part.items() if key not in ('bone', 'warp')} for part in document['parts']]
    out['meshes'] = [{key: value for key, value in mesh.items() if key != 'weights'} for mesh in document['meshes']]
    if len(out['parts']) == 1:
        bent = [(out['parts'][0]['id'], [bone['id'] for bone in bones if bone['id'] != 'root'])]
    else:
        bent = []
        for part in out['parts']:
            carriers = _carriers(part, known, bones)
            if len(carriers) > 1:
                bent.append((part['id'], carriers))
            else:
                part['bone'] = carriers[0]
    for part_id, carriers in bent:
        out = _weighted(out, part_id, carriers, alphas[part_id])
    out['parameters'], out['keyforms'] = _dials(bones)
    return documents.validate(out)


def _weighted(document, part_id, carriers, alpha):
    from . import weights
    return weights.auto_weights(document, part_id, carriers, alpha)


def _carriers(part, known, bones) -> list[str]:
    """The bones a layer hangs on: one, or several it bends across."""
    for tag in part.get('tags', ()):
        stem, _line, side = tag.rpartition('_')
        line = {'arm': ('arm', 'forearm', 'hand'), 'forearm': ('forearm', 'hand'), 'leg': ('leg', 'shin', 'foot'),
                'shin': ('shin', 'foot')}.get(stem)
        if line and side in SIDES:
            found = [f'{name}_{side}' for name in line if f'{name}_{side}' in known]
            if found:
                return found
        if tag in HEAD_TAGS and 'head' in known:
            return ['head']
        if tag in ('body', 'skirt') and 'spine' in known:
            return ['hip', 'spine'] if tag == 'body' else ['hip']
        if tag == 'neck':
            return [next(name for name in ('neck', 'spine', 'root') if name in known)]
        if tag in ('body', 'skirt', 'background') or line:      # nothing of the figure but its head was found
            return ['root']
        if tag == 'tail':
            return ['hip' if 'hip' in known else 'root']
        if tag in known:
            return [tag]
    x, y, wide, high = part['rect']
    at = x+wide/2, y+high/2
    return [min((bone for bone in bones if bone['id'] != 'root'), key=lambda bone: _distance(at, bone['head'], bone['tail']))['id']]


def _distance(at, one, other):
    dx, dy = other[0]-one[0], other[1]-one[1]
    share = ((at[0]-one[0])*dx+(at[1]-one[1])*dy)/(dx*dx+dy*dy) if dx or dy else 0
    share = min(max(share, 0.), 1.)
    return math.hypot(at[0]-one[0]-share*dx, at[1]-one[1]-share*dy)


def _dials(bones) -> tuple[list, list]:
    """(parameters, keyforms) with the ids everybody looks for: breathing by itself, the head and the body to turn.
    They are named, and go to the same sides, as ``auto_rig`` has them."""
    from .auto_rig import _PARAMETERS
    by = {bone['id']: bone for bone in bones}
    head = math.dist(by['head']['head'], by['head']['tail'])
    parameters, forms = [], []

    def dial(name, bone, steps, auto=None):
        title, group, low, high, normal = _PARAMETERS[name]
        parameters.append({'id': name, 'name': str(tr(title)), 'min': low, 'max': high, 'default': normal,
                           'group': str(tr(group)), 'auto': auto})
        forms.append({'param': name, 'target': f'bone:{bone}',
                      'at': [{'value': value, **{key: round(number, 4) for key, number in change.items()}}
                             for value, change in steps]})

    def along(right, down):
        """A shift on the canvas along the axes of the head's parent, as a bone's own x and y."""
        parent = by[by['head']['parent']]
        length = math.dist(parent['head'], parent['tail'])
        ux, uy = (((parent['tail'][axis]-parent['head'][axis])/length for axis in (0, 1)) if length else (1., 0.))
        return {'x': (right*ux+down*uy)*head, 'y': (down*ux-right*uy)*head}
    dial('breath', 'spine' if 'spine' in by else 'head', [(0, {}), (1, {'scale_x': 1.014, 'scale_y': 1.006})],
         {'kind': 'breath', 'period_s': 3.6, 'amount': 1, 'seed': 0})
    dial('head_x', 'head', [(-1, {**along(-.05, 0), 'rotation': -2.5}), (0, {}), (1, {**along(.05, 0), 'rotation': 2.5})])
    dial('head_y', 'head', [(-1, {**along(0, -.03), 'scale_x': 1.02}), (0, {}), (1, {**along(0, .045), 'scale_x': .965})])
    dial('head_tilt', 'head', [(-1, {'rotation': -12}), (0, {}), (1, {'rotation': 12})])
    if 'spine' in by:
        dial('body_x', 'spine', [(-1, {'rotation': -6}), (0, {}), (1, {'rotation': 6})])
    return parameters, forms


def hanging_parts(items, unknown, cell):
    """Classify unnamed hanging layers from a common low-resolution alpha silhouette.

    Segmented side locks can be far apart on a single texture. Test the thickness of
    their components, not just the aspect ratio of their joint bounding rectangle.
    """
    import cv2
    from .auto_rig import _long
    figure = [item for item in items if item.visible and item.kind != 'background' and item.mask.any()]
    if len(figure) < 2:
        return
    alpha = np.logical_or.reduce([item.mask for item in figure]).astype(np.uint8)*255
    left, top, wide, high = cv2.boundingRect(alpha)
    joints = template_joints(alpha)
    cx, cy = joints.get('head', (left + wide/2, top + high*.2))[:2]
    shoulder = joints.get('neck', (0, top + high*.4))[1]
    waist = joints.get('hip', (0, top + high*.6))[1]
    heads = [item for item in figure if item.kind in ('head', 'face')]
    if not heads:
        # An isolated compact head above the trunk is a better anchor than long ears.
        heads = [item for item in unknown if not item.kind and item.mask.any()
                 and .57 <= item.size[0]/item.size[1] <= 1.7 and item.size[0]/cell >= wide*.3
                 and item.middle[1]/cell < top + high*.46 and abs(item.middle[0]/cell-cx) < .22*wide]
        if heads:
            heads = [max(heads, key=lambda p: p.mask.sum())]
            heads[0].kind = 'head'
    if heads:
        cx, cy = (value/cell for value in heads[0].middle)
        shoulder = heads[0].box[3]/cell
    else:
        shoulder = min(shoulder, top + .5*high)
    radius = max(2, round(min(wide, high)*.07))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
    for item in unknown:
        # A provisional body assignment by the eye-pair heuristic may still be a flared hem.
        # Explicit tags never enter unknown.
        if item.kind not in ('', 'body') or not item.mask.any():
            continue
        mask = item.mask.astype(np.uint8)
        x, y, w, h = cv2.boundingRect(mask)
        if h < max(8, .12*high):
            continue
        core = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
        rows, cols = np.nonzero(mask)
        side = np.mean(abs(cols-cx) > .18*wide) > .62
        thin = core.sum() < .40*mask.sum() or w < .43*h or (side and _long(mask))
        if thin and y < cy and y+h <= shoulder and heads and y < heads[0].box[1]/cell:
            item.kind = 'ear'
        elif thin and y <= min(shoulder, cy + high*.15) and (side or y+h <= shoulder):
            item.kind = 'hair_side' if side else 'hair_front'
        elif y >= max(shoulder, waist-high*.18) and y <= waist+high*.20 and w > wide*.27:
            # Flared skirt or a separate hem, not the torso or a straight leg.
            upper = np.ptp(cols[rows <= y + .22*h])
            lower = np.ptp(cols[rows >= y + .76*h])
            if lower >= 1.18*max(1, upper) or (thin and w > h):
                item.kind = 'skirt'
    if any(i.kind in ('hair_front', 'hair_side', 'ear', 'skirt') for i in unknown):
        trunks = [i for i in unknown if not i.kind and i.middle[1]/cell > cy and i.size[0]/cell > .25*wide]
        if trunks and not any(i.kind == 'body' for i in figure):
            max(trunks, key=lambda p: p.mask.sum()).kind = 'body'


def with_sway(document, joints, alphas):
    """Find narrow extensions attached to the silhouette. Ignore limbs and leave any existing chains alone."""
    import cv2
    from . import auto_rig, document as documents, rig
    if len(document['parts']) > 1:
        return auto_rig.with_sway(document, alphas)
    if document['chains'] or not document['parts']:
        return document
    part = document['parts'][0]
    alpha = alphas[part['id']]
    box = figure_box(alpha)
    if box is None or min(alpha.shape) < 24:
        return document
    left, top, right, bottom = box
    x, y, w, h = part['rect']
    kx, ky = w/alpha.shape[1], h/alpha.shape[0]
    scale = min(1., 360 / max(alpha.shape))
    size = max(1, round(scale*alpha.shape[1])), max(1, round(scale*alpha.shape[0]))
    mask = (cv2.resize(alpha, size, interpolation=cv2.INTER_AREA) > 64).astype(np.uint8)
    radius = max(3, round(min(right-left, bottom-top)*scale*.075))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
    core = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    if not core.any():
        return document
    distance = cv2.distanceTransform(1-core, cv2.DIST_L2, 3)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask & (1-core))
    order = sorted(range(1, count), key=lambda i: -stats[i, cv2.CC_STAT_AREA])[:14]
    out = document
    for index in order:
        if len(out['chains']) >= 5:
            break
        rows, cols = np.nonzero(labels == index)
        separations = distance[rows, cols]
        if separations.min() > 2 or separations.max() < 1.5*radius:
            continue
        near = separations < 2
        start = cols[near].mean(), rows[near].mean()
        fixed, paths = auto_rig._strands((labels == index).astype(np.uint8)*255, 80, .12, 1, 5, start, 1.)
        if not paths:
            continue
        def point(at):
            return x+at[0]*kx/scale, y+at[1]*ky/scale
        stroke = [point(at) for at in paths[0]]
        if any(math.dist(pos[:2], stroke[-1]) < 1.6*radius*max(kx, ky)/scale
               for key, pos in joints.items() if key.startswith(('wrist', 'elbow', 'ankle', 'knee', 'hand', 'toe'))):
            continue
        share = ((stroke[-1][1]-y)/ky-top)/max(1, bottom-top)
        if share > .84:
            continue
        preset = 'ahoge' if share < .18 else 'long_hair' if share < .55 else 'skirt' if stroke[-1][1] > stroke[0][1] else 'breeze'
        name = tr('摆动链 {n}', n=len(out['chains'])+1)
        try:
            candidate, _ = rig.add_chain(out, stroke, name=name, preset=preset, alpha=alpha)
            for at in (start, *fixed):
                try:
                    out, _ = rig.add_pin(candidate, 'fixed', point(at), name=name, alpha=alpha)
                    break
                except rig.RigError:
                    continue
        except rig.RigError:
            continue
    return documents.validate(out)
