"""See-through (shitagaki-lab, SIGGRAPH 2026): one character picture into up to 23 layers, hidden parts already drawn.

The heavy, optional way of 「AI 拆层」 (2026-12-13, the user's C): a diffusion model on the graphics card draws every
part whole (hair behind the head, the face under the fringe, both eyes) and a depth model puts them in order. It runs
in its own Python runtime (torch for CUDA, diffusers) through ``scripts/see_through_worker.py``; nothing of it is
imported here. Four things are the user's download, all after one click on a button that says what and how big: that
runtime (registered in ``dependencies.lock.json``, about 2.8 GB, ``see_through_runtime``, 2026-12-14), See-through's
code (Apache-2.0, pinned commit, ``CODE``) and its two models (OpenRAIL++, pinned commits, ``MODELS``, about 13.4 GB).
A developer can point ``TWOBYTEASR_SEE_THROUGH_PYTHON`` at another Python that has the packages.

``split`` gives ``ai_layers.Layers`` (``filled_by`` 'see-through'), so the window shows them and files them the way it
files its own: see ``studio/puppet_split_layers.trial``.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from ..i18n import tr
from ..system.gpu_room import wanted
from . import see_through_runtime

if TYPE_CHECKING:
    from .ai_layers import Layers

FOLDER = 'SeeThrough'
LABEL = 'See-through'
CODE = dict(repository='shitagaki-lab/see-through', commit='fc4440db7c076518e313f378e28b1504e9886a95', license='Apache-2.0',
            file='see-through-fc4440db.zip', size=7_715_160,
            sha256='6dadb3ed02640a861fd97b8f790f719764a55686ae8a5308469220faa605508c')
CODE['urls'] = (f"https://codeload.github.com/{CODE['repository']}/zip/{CODE['commit']}",)
MODELS = {
    'layerdiff3d': dict(
        repository='layerdifforg/seethroughv0.0.2_layerdiff3d', commit='4477e6ce529bc6a141732e1a55a4932176db3b89',
        modelscope='ljsabc/seethroughv0.0.2_layerdiff3d', files=(
            ('LICENSE', 43_567, '57e3460bc137b2490f406933e384f871c42bd553f63c95028f8ced694b2d8985'),
            ('NOTICE', 2_321, '25419f9bb964f83d0dedaa753c018ff14bc26ccfa2908525588385b811eaf84f'),
            ('model_index.json', 668, '694e1737bd7fadbefbd09cc26f30add5d5101ec0f877f3cc546471b130362ecf'),
            ('scheduler/scheduler_config.json', 992, '5e6ec01fb7a66422914d3c082504d0912ba6611aa2b5c6bb1da1038bf58d423e'),
            ('text_encoder/config.json', 561, '1dfd8a8a934ab14483bb5127bc4fe9bd26e3d8aaa6798e6ede950fee54975ebf'),
            ('text_encoder/model.safetensors', 246_144_352, 'e4c36502d1f3fca20e6a8db3af2ab8213bb59178a5ff77aab086f0992cd0237d'),
            ('text_encoder_2/config.json', 571, 'f441ebed4168e0fde5fbac6fee15da75d65ade0f2f497bd1f8c2ab2640dcb2dd'),
            ('text_encoder_2/model.safetensors', 1_389_382_688, 'b361da6fb93514411949c779d3abd7684e19900a6e566eaf64ea5a3697b23a21'),
            ('tokenizer/merges.txt', 524_619, '9fd691f7c8039210e0fced15865466c65820d09b63988b0174bfe25de299051a'),
            ('tokenizer/special_tokens_map.json', 585, 'a46982c1c09487f4ba4118d4d491a01d7e1b3a9e457662aa93f7c7159f11eaf7'),
            ('tokenizer/tokenizer_config.json', 755, 'd650e9eaa38ed46fc61c1d218f8133101c552ebf4d752d8c1707479d361943ed'),
            ('tokenizer/vocab.json', 1_059_962, 'e089ad92ba36837a0d31433e555c8f45fe601ab5c221d4f607ded32d9f7a4349'),
            ('tokenizer_2/merges.txt', 524_619, '9fd691f7c8039210e0fced15865466c65820d09b63988b0174bfe25de299051a'),
            ('tokenizer_2/special_tokens_map.json', 574, 'c2d0fb8b86ad86b1f46134d4a5f93fd1e688c932a78efc8d149087c33a53ad06'),
            ('tokenizer_2/tokenizer_config.json', 906, 'a7cda9f488d12f08f294d50f65472feb1d74b2e31be386a79ec621d0212f86d9'),
            ('tokenizer_2/vocab.json', 1_059_962, 'e089ad92ba36837a0d31433e555c8f45fe601ab5c221d4f607ded32d9f7a4349'),
            ('trans_vae/config.json', 139, '4dcb702898f532ecd92be3f9a6b592dd3da25331fbcc7257e3064feb9ef22b8d'),
            ('trans_vae/diffusion_pytorch_model.safetensors', 210_639_792, '925ffed4df7b2f57dbb549ac1ef374a26a1ead8d247eaf054dab641f82a8e0b7'),
            ('unet/config.json', 1_985, '4eb52473870c393883bf38967b9f3c4cf0883ab86f43458e19e7d0152c6a2e1e'),
            ('unet/diffusion_pytorch_model.safetensors', 8_142_919_672, '05b5cd5ee2cbd7cd9c23008b7f76918cfc8e75aa0c45e7ce4cd1c741629b8f1d'),
            ('vae/config.json', 932, '0084b76f6221d3aa992053b06249fa932bdc55b2fb1b5590560e02bda2f7821c'),
            ('vae/diffusion_pytorch_model.safetensors', 167_335_590, 'ce4b137acad050c9072769cfb02fdc6ecb8dc0957586db5f6fab71d18103ccc1'))),
    'marigold': dict(
        repository='layerdifforg/seethroughv0.0.1_marigold', commit='4f4ffc46050b6feb764b628859968a26e76e6b6a',
        modelscope='ljsabc/seethroughv0.0.1_marigold', files=(
            ('LICENSE', 39_470, '14461cde423cb9dd892e8d448fa9b8a8b106329241d35c691db63278c6c28cea'),
            ('NOTICE', 1_909, 'b6e37754c3561b8920412f393409787ef851ac53b7b8143265e32323c4de72b8'),
            ('model_index.json', 499, '4afb86d401903499497af0d0d9202ecc341b321b23a42e42867e8cc50c1df4cf'),
            ('scheduler/scheduler_config.json', 538, '5cc63ea04344def32977bf0a049a1c4b4f1453f63ce4913afca103c717cc4b5c'),
            ('text_encoder/config.json', 556, '21b605929e6d88dab311763cc2f0c67aedc05889c143b82614ff681af234d239'),
            ('text_encoder/model.safetensors', 680_820_760, '305b018799a2e1dba83e9db17654309814ff4212e40b8096b237ce2e3794a132'),
            ('tokenizer/merges.txt', 524_619, '9fd691f7c8039210e0fced15865466c65820d09b63988b0174bfe25de299051a'),
            ('tokenizer/special_tokens_map.json', 460, 'f118ab3a983206e4f32583448de6bd6aae4ee21869135cef1f5848a753cdaab6'),
            ('tokenizer/tokenizer_config.json', 886, 'cb591546bf1d3135b59adc6da78326e03a3d6b067c26cb81960fef8ef491708f'),
            ('tokenizer/vocab.json', 1_059_962, 'e089ad92ba36837a0d31433e555c8f45fe601ab5c221d4f607ded32d9f7a4349'),
            ('unet/config.json', 1_890, '0c892bfa328adef668e93abc931ba10449429c8d20e0500d28164c3ef648ff29'),
            ('unet/diffusion_pytorch_model.safetensors', 2_426_482_432, 'baf19abcc3b59af0e9a32b19781bf062aa99ced5d6f7d661902b59b0b4e1fb29'),
            ('vae/config.json', 919, 'c96018ba17135cf0d34ddc3b73653f75393a3a0406bdc363234cda5b40ae3296'),
            ('vae/diffusion_pytorch_model.safetensors', 167_335_590, '8d0c34f57abe50f323040f2366c8e22b941068dcdf53c8eb1d6fafb838afecb7')))}
MODEL_LICENSE = 'CreativeML OpenRAIL++-M'
VRAM_GB = 10                    # with its layers swapped in and out of the card (``--offload``); 16 GB without
TIMEOUT_S = 1800                # loading 13 GB from a cold disk and two diffusion runs
RUNTIME_ENV = 'TWOBYTEASR_SEE_THROUGH_PYTHON'
# See-through's parts as ours: (our tag or kind, the name the user sees). A kind with a side gets _l/_r by where it is.
SIDED = {'ear': ('左耳', '右耳'), 'brow': ('左眉', '右眉'), 'eye': ('左眼', '右眼'), 'eyewhite': ('左眼白', '右眼白'),
         'iris': ('左瞳孔', '右瞳孔'), 'lash': ('左睫毛', '右睫毛'), 'hand': ('左手', '右手'), 'leg': ('左腿', '右腿'),
         'foot': ('左脚', '右脚')}
PAIRED = frozenset(SIDED)
PARTS = {'front hair': ('hair_front', '前发'), 'hairf': ('hair_front', '前发'), 'hair': ('hair_front', '头发'),
         'back hair': ('hair_back', '后发'), 'hairb': ('hair_back', '后发'), 'face': ('face', '脸'), 'head': ('head', '头'),
         'eyes': ('eye', '眼睛'), 'eyel': ('eye', '眼睛'), 'eyer': ('eye', '眼睛'), 'irides': ('iris', '瞳孔'),
         'eyewhite': ('eyewhite', '眼白'), 'eyelash': ('lash', '睫毛'), 'eyebrow': ('brow', '眉毛'), 'browl': ('brow', '眉毛'),
         'browr': ('brow', '眉毛'), 'ears': ('ear', '耳朵'), 'nose': ('nose', '鼻子'), 'mouth': ('mouth', '嘴'),
         'neck': ('neck', '脖子'), 'topwear': ('body', '上衣'), 'bottomwear': ('skirt', '下装'), 'handwear': ('hand', '手'),
         'legwear': ('leg', '腿'), 'footwear': ('foot', '鞋'), 'tail': ('tail', '尾巴'), 'headwear': ('accessory', '头饰'),
         'earwear': ('accessory', '耳饰'), 'eyewear': ('accessory', '眼镜'), 'neckwear': ('accessory', '颈饰'),
         'wings': ('accessory', '翅膀'), 'objects': ('accessory', '物品')}
_log = logging.getLogger(__name__)
_downloading = threading.Lock()


class SeeThroughUnavailable(RuntimeError):
    """See-through cannot split this picture now. Its text is a whole translated sentence for the user."""


# ---------------------------------------------------------------- what is there

def _paths():
    from ..runtime_paths import get_runtime_paths
    return get_runtime_paths()


def folder() -> Path:
    return Path(_paths().model_root)/FOLDER


def code_folder() -> Path:
    return folder()/'code'


def model_folder(name) -> Path:
    return folder()/name


def worker_script() -> Path:
    return Path(_paths().install_root)/'scripts'/'see_through_worker.py'


def runtime_python() -> str:
    """The runtime's interpreter, '' when it is not installed (see the module's text)."""
    named = os.environ.get(RUNTIME_ENV, '').strip()
    if named:
        return named if Path(named).is_file() else ''
    return see_through_runtime.runtime_python()


def runtime_bytes() -> int:
    """What installing the runtime still has to fetch (0 once it is there)."""
    if runtime_python():
        return 0
    try:
        return see_through_runtime.download_bytes()
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def card() -> tuple[bool, float]:
    """(an NVIDIA card with enough memory, its memory in GB), read without torch."""
    try:
        from ..system.vram_check import read_gpu_inventory
        found = read_gpu_inventory()
    except Exception:
        return False, 0.
    return found.status == 'nvidia' and found.total_mb >= VRAM_GB*1024 - 512, found.total_mb/1024


def _code_there() -> bool:
    try:
        commit = (code_folder()/'.commit').read_text(encoding='utf-8').strip()
    except OSError:
        return False
    return commit == CODE['commit'] and (code_folder()/'common'/'utils'/'inference_utils.py').is_file()


def missing() -> list[tuple[str, str, int, str]]:
    """The model files not there yet, by size (a full check of 13 GB is the downloader's): (model, file, size, sha256)."""
    out = []
    for model, entry in MODELS.items():
        for name, size, sha256 in entry['files']:
            try:
                if (model_folder(model)/name).stat().st_size == size:
                    continue
            except OSError:
                pass
            out.append((model, name, size, sha256))
    return out


def download_size() -> int:
    return (sum(size for _model, _name, size, _sha in missing()) + (0 if _code_there() else max(CODE['size'], 1))
            + runtime_bytes())


def total_size() -> int:
    return sum(size for entry in MODELS.values() for _name, size, _sha in entry['files']) + CODE['size']


def status() -> str:
    """'ready', 'no-model' (``install`` fetches what is missing: the runtime, the code, the models), 'no-runtime' (no
    runtime and this build cannot install one) or 'unsupported' (no NVIDIA card with ``VRAM_GB`` GB, not Windows, or a
    build without the worker)."""
    if os.name != 'nt' or not worker_script().is_file() or not card()[0]:
        return 'unsupported'
    python = runtime_python()
    if not python and not see_through_runtime.available():
        return 'no-runtime'
    return 'ready' if python and _code_there() and not missing() else 'no-model'


# ---------------------------------------------------------------- the download, only after a click

def install(progress=lambda share, words: None, stopped=lambda: False) -> None:
    """Install the runtime, then fetch See-through's code and models, all with the app's downloader (mirrors, resumed,
    size and SHA-256 checked). For a thread. ``InterruptedError`` when stopped (what came is kept),
    ``SeeThroughUnavailable`` when it fails."""
    if not _downloading.acquire(blocking=False):
        raise SeeThroughUnavailable(tr('See-through 正在下载，请等它完成'))
    try:
        total, done = max(1, download_size()), 0
        if not runtime_python():
            need = runtime_bytes()
            steps = {'prepare': tr('正在准备 See-through 的 Python（只在第一次需要）'),
                     'install': tr('下载完成，正在安装 See-through 的运行环境'),
                     'check': tr('正在检查 See-through 的运行环境能否用上显卡')}

            def told(step, got=0, size=0):
                if step == 'download':
                    progress((done + got)/total, tr('正在下载 See-through 的运行环境：{done} / {total}',
                                                    done=_amount(got), total=_amount(size)))
                else:
                    progress((done + (need if step != 'prepare' else 0))/total, steps[step])
            try:
                see_through_runtime.install(told, stopped)
            except see_through_runtime.InstallFailed as error:
                _log.warning('See-through runtime was not installed: %s', error)
                raise SeeThroughUnavailable(tr('See-through 的运行环境没有装好：{reason}。已下载的部分会保留，可以再试一次',
                                               reason=str(error))) from error
            done += need
        if not _code_there():
            _fetch_code(lambda got, size: progress((done+got)/total, _words(done+got, total)), stopped)
            done += max(CODE['size'], 1)
        for model, name, size, sha256 in missing():
            entry = MODELS[model]
            urls = [f"https://modelscope.cn/api/v1/models/{entry['modelscope']}/repo?Revision=master&FilePath={name}",
                    f"https://hf-mirror.com/{entry['repository']}/resolve/{entry['commit']}/{name}",
                    f"https://huggingface.co/{entry['repository']}/resolve/{entry['commit']}/{name}"]
            base = done
            _fetch(model_folder(model)/name, size, sha256, urls,
                   lambda got, _size: progress((base+got)/total, _words(base+got, total)), stopped)
            done += size
    finally:
        _downloading.release()


def _amount(value):
    return f'{value/2**30:.1f} GB' if value >= 2**30 else f'{value/2**20:.0f} MB'


def _words(done, total):
    return tr('正在下载 See-through：{done} / {total} GB', done=f'{done/2**30:.1f}', total=f'{total/2**30:.1f}')


def _fetch(target: Path, size: int, sha256: str, urls, told, stopped) -> Path:
    from ..local_models import optional_components as components
    staging = folder()/'.downloads'
    staging.mkdir(parents=True, exist_ok=True)
    item = components.Component(
        id='see-through', title=LABEL, summary='', version=CODE['commit'][:8], license=MODEL_LICENSE, entry='',
        entry_sha256='', archive=components.Archive(file=target.name, sha256=sha256, size=size, sources=tuple(urls)))
    try:
        fetched = components._download(item, staging, list(urls), told, stopped)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(fetched, target)
    except components.ComponentError as error:
        if error.code == 'cancelled':
            raise InterruptedError from error
        _log.warning('See-through was not downloaded: %s', error)
        raise SeeThroughUnavailable(tr('See-through 没有下载完成，请检查网络后再试；已下载的部分会保留')) from error
    except OSError as error:
        _log.warning('See-through cannot be put in the model folder: %s', error)
        raise SeeThroughUnavailable(tr('读写文件失败，请检查磁盘空间和文件权限')) from error
    return target


def _fetch_code(told, stopped) -> None:
    import zipfile
    archive = _fetch(folder()/'.downloads'/'code'/CODE['file'], CODE['size'], CODE['sha256'], CODE['urls'], told, stopped)
    target, fresh = code_folder(), folder()/'code.new'
    shutil.rmtree(fresh, ignore_errors=True)
    with zipfile.ZipFile(archive) as opened:
        names = opened.namelist()
        top = names[0].split('/')[0] + '/'
        for name in names:
            if not name.startswith(top) or name.endswith('/'):
                continue
            inside = Path(*Path(name[len(top):]).parts)
            if inside.is_absolute() or '..' in inside.parts:
                continue
            out = fresh/inside
            out.parent.mkdir(parents=True, exist_ok=True)
            with opened.open(name) as source, open(out, 'wb') as written:
                shutil.copyfileobj(source, written)
    (fresh/'.commit').write_text(CODE['commit'], encoding='utf-8')
    shutil.rmtree(target, ignore_errors=True)
    os.replace(fresh, target)
    archive.unlink(missing_ok=True)


# ---------------------------------------------------------------- the split

@wanted('see-through')
def split(rgba, progress=lambda share, words: None, stopped=lambda: False, *, python=None) -> 'Layers':
    """The picture as See-through's layers, back first. For a thread; minutes on the card."""
    from PIL import Image
    from ..system.processes import external_python_environment, hidden_subprocess_kwargs
    python = python or runtime_python()
    if not python or status() != 'ready':
        raise SeeThroughUnavailable(tr('See-through 还没有准备好'))
    stages = {'load': tr('See-through 正在载入模型'), 'layers': tr('See-through 正在画出每一层'),
              'depth-load': tr('See-through 正在载入深度模型'), 'depth': tr('See-through 正在排前后'),
              'parts': tr('See-through 正在整理图层')}
    progress(0., stages['load'])
    with tempfile.TemporaryDirectory(prefix='see-through-') as work:
        work = Path(work)
        Image.fromarray(rgba).convert('RGBA').save(work/'picture.png', compress_level=1)
        command = [str(python), '-X', 'utf8', '-B', str(worker_script()), '--code', str(code_folder()),
                   '--layerdiff', str(model_folder('layerdiff3d')), '--marigold', str(model_folder('marigold')),
                   '--picture', str(work/'picture.png'), '--out', str(work/'out')]
        with open(work/'errors.txt', 'wb') as errors:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                                       cwd=str(work), env=external_python_environment(), **hidden_subprocess_kwargs())
            lines = []
            reader = threading.Thread(target=lambda: lines.extend(process.stdout), daemon=True)
            reader.start()
            deadline, seen = time.monotonic()+TIMEOUT_S, 0

            def heard():
                for line in lines[seen:]:
                    words = line.decode('utf-8', 'replace').split()
                    if len(words) == 3 and words[0] == 'progress':
                        progress(float(words[1]), stages.get(words[2], stages['layers']))
                return len(lines)
            try:
                while process.poll() is None:
                    if stopped():
                        raise InterruptedError
                    if time.monotonic() > deadline:
                        break
                    seen = heard()
                    time.sleep(.1)
                reader.join(timeout=5)
                seen = heard()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
        try:
            return layers_from(work/'out'/'result.json', rgba)
        except (OSError, ValueError, KeyError, TypeError) as error:
            tail = (work/'errors.txt').read_bytes().decode('utf-8', 'replace').strip().splitlines()
            _log.warning('See-through gave no layers (exit %s): %s', process.returncode, '\n'.join(tail[-8:]))
            if any('out of memory' in line.lower() for line in tail):
                raise SeeThroughUnavailable(tr('显卡显存不够 See-through 用：关掉别的占显卡的程序再试')) from error
            raise SeeThroughUnavailable(tr('See-through 这次没有拆成，可以改用左边的点选拆层')) from error


def layers_from(result, rgba) -> 'Layers':
    """The worker's ``result.json`` as our layers on the picture, back first: each part scaled from See-through's frame
    to the picture, named and tagged as ours, and where a part is what is seen it keeps the picture's own colours."""
    import cv2
    from PIL import Image
    from .ai_layers import Layers
    from .layers import Layer
    told = json.loads(Path(result).read_text(encoding='utf-8'))
    high, wide = rgba.shape[:2]
    share = told['side']/told['frame']
    pad_x, pad_y = told['pad']
    parts = []
    for part in sorted(told['parts'], key=lambda part: -part['depth']):
        pixels = np.asarray(Image.open(part['file']).convert('RGBA'))
        x0, y0, x1, y1 = part['box']
        left, top = round(x0*share) - pad_x, round(y0*share) - pad_y
        size = (max(1, round((x1-x0)*share)), max(1, round((y1-y0)*share)))
        pixels = cv2.resize(pixels, size, interpolation=cv2.INTER_AREA if share < 1 else cv2.INTER_LINEAR)
        cut = np.s_[max(0, -top):max(0, min(size[1], high-top)), max(0, -left):max(0, min(size[0], wide-left))]
        pixels = pixels[cut]
        if not pixels.size or not np.any(pixels[..., 3] > 8):
            continue
        tag, name = PARTS.get(part['tag'].rsplit('-', 1)[0], ('', part['tag']))
        parts.append(dict(kind=tag, name=name, rgba=np.ascontiguousarray(pixels), x=max(0, left), y=max(0, top)))
    _sides(parts, wide)
    seen = np.zeros((high, wide), bool)
    for part in reversed(parts):            # front first: a pixel nobody covers is the picture's own
        box = np.s_[part['y']:part['y']+part['rgba'].shape[0], part['x']:part['x']+part['rgba'].shape[1]]
        solid = part['rgba'][..., 3] > 8
        own = solid & ~seen[box] & (rgba[box][..., 3] > 8)
        part['rgba'][own, :3] = rgba[box][own][:, :3]
        seen[box] |= solid
    return Layers([Layer(name=str(part['name']), rgba=part['rgba'], x=part['x'], y=part['y'], tag=part['tag'])
                   for part in parts], filled_by='see-through')


def _sides(parts, wide) -> None:
    """Paired parts get _l / _r by where they are in the picture (left as it is seen); a part of two pieces that came as
    one is two parts, and one piece across the middle (the full-body 兔白's legs touch) keeps the plain name. Names are
    translated here."""
    import cv2
    out = []
    for part in parts:
        if part['kind'] in PAIRED:
            count, labels, stats, _ = cv2.connectedComponentsWithStats((part['rgba'][..., 3] > 8).astype(np.uint8), 8)
            order = sorted(range(1, count), key=lambda label: -stats[label, cv2.CC_STAT_AREA])
            if len(order) >= 2 and stats[order[1], cv2.CC_STAT_AREA] >= .25*stats[order[0], cv2.CC_STAT_AREA]:
                halves = []
                for label in order[:2]:
                    x, y, w, h = (int(value) for value in stats[label, :4])
                    pixels = part['rgba'][y:y+h, x:x+w].copy()
                    pixels[labels[y:y+h, x:x+w] != label] = 0
                    halves.append(dict(part, rgba=pixels, x=part['x']+x, y=part['y']+y))
                out.extend(halves)
                continue
        out.append(part)
    parts[:] = out
    middle = wide/2
    for part in parts:
        centre = part['x'] + part['rgba'].shape[1]/2
        side = 'l' if centre < middle else 'r'
        kind = part['kind']
        left, right = part['x'], part['x'] + part['rgba'].shape[1]
        twins = [other for other in parts if other['kind'] == kind]
        if kind in PAIRED and len(twins) == 1 and min(middle - left, right - middle) > .25*(right - left):
            part['tag'], part['name'] = kind, tr(part['name'])
        elif kind in PAIRED:
            if len(twins) == 2:
                side = 'l' if centre <= min(other['x'] + other['rgba'].shape[1]/2 for other in twins) else 'r'
            part['tag'], part['name'] = f'{kind}_{side}', tr(SIDED[kind][side == 'r'])
        else:
            part['tag'], part['name'] = kind, tr(part['name'])
