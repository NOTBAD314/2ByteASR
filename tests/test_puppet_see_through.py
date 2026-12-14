"""See-through, the heavy way of 「AI 拆层」 (puppet/see_through.py, scripts/see_through_worker.py).

Nothing is downloaded and no model runs: the models are two small files, the worker is a stand-in that writes what the
real one writes, and the card is whatever the test says it is.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import zipfile
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image

from tests.puppet_fakes import installed, quiet_hooks  # noqa: F401
from tests.test_puppet_ai import figure, page, sam, split_shown, window, SKIN  # noqa: F401
from tests.test_puppet_make import engine, picture_of  # noqa: F401
from tests.test_puppet_timeline_edit import library  # noqa: F401
from tests.test_puppet_entry import _wait
from twobyteasr.local_models import optional_components
from twobyteasr.puppet import see_through, see_through_runtime, store
from twobyteasr.studio import puppet_decompose

FAKE_WORKER = '''
import json, sys
from pathlib import Path
from PIL import Image
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
out = Path(args['--out']); out.mkdir(parents=True, exist_ok=True)
picture = Image.open(args['--picture'])
print('progress 0.300 layers', flush=True)
part = Image.new('RGBA', (40, 40), (10, 200, 10, 255))
part.save(out / 'face.png')
(out / 'result.json').write_text(json.dumps(dict(side=max(picture.size), frame=max(picture.size), pad=[0, 0],
    parts=[dict(tag='face', file=str(out / 'face.png'), box=[10, 10, 50, 50], depth=.5)])))
print('progress 1.000 parts', flush=True)
'''


@pytest.fixture
def small(monkeypatch, tmp_path):
    """See-through as two tiny models, its code a zip of one file, a 16 GB NVIDIA card, a runtime and a worker."""
    monkeypatch.setattr(see_through, 'MODELS', {
        'layerdiff3d': dict(repository='a/b', commit='1'*40, modelscope='a/b', files=(('unet/w.safetensors', 5, 'x'),)),
        'marigold': dict(repository='a/c', commit='2'*40, modelscope='a/c', files=(('config.json', 3, 'y'),))})
    monkeypatch.setattr(see_through, 'folder', lambda: tmp_path/'models'/'SeeThrough')
    worker = tmp_path/'see_through_worker.py'
    worker.write_text(FAKE_WORKER, encoding='utf-8')
    monkeypatch.setattr(see_through, 'worker_script', lambda: worker)
    monkeypatch.setattr(see_through, 'card', lambda: (True, 16.))
    monkeypatch.setenv(see_through.RUNTIME_ENV, sys.executable)
    monkeypatch.setattr(see_through_runtime, 'runtimes_root', lambda: tmp_path/'runtimes')
    return tmp_path


def zipped(entries):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as archive:
        for name, text in entries.items():
            archive.writestr(name, text)
    return data.getvalue()


def test_status_says_what_is_missing_and_install_fetches_only_that(small, monkeypatch):
    assert see_through.status() == 'no-model' and see_through.download_size() == 5+3+see_through.CODE['size']
    monkeypatch.setattr(see_through, 'card', lambda: (False, 6.))
    assert see_through.status() == 'unsupported', 'no card with enough memory: the window does not offer it'
    monkeypatch.setattr(see_through, 'card', lambda: (True, 16.))
    monkeypatch.delenv(see_through.RUNTIME_ENV)
    assert see_through.status() == 'no-model', 'no runtime: the same download installs it first'
    assert see_through.download_size() == 5+3+see_through.CODE['size']+see_through_runtime.download_bytes() > 2.8e9
    monkeypatch.setattr(see_through_runtime, 'available', lambda root=None: False)
    assert see_through.status() == 'no-runtime', 'a build without the installer does not offer it'
    monkeypatch.setenv(see_through.RUNTIME_ENV, sys.executable)
    fetched = []
    code = zipped({'see-through-x/common/utils/inference_utils.py': 'x = 1\n', 'see-through-x/../evil.txt': 'no',
                   'see-through-x/README.md': 'hi'})

    def download(item, staging, urls, progress, cancelled):
        fetched.append((item.archive.file, item.archive.size, item.archive.sha256, urls))
        target = staging/item.archive.file
        target.write_bytes(code if item.archive.file.endswith('.zip') else b'w'*item.archive.size)
        progress(item.archive.size, item.archive.size)
        return target
    monkeypatch.setattr(optional_components, '_download', download)
    told = []
    see_through.install(lambda share, words: told.append((share, str(words))))
    names = [entry[0] for entry in fetched]
    assert names == [see_through.CODE['file'], 'w.safetensors', 'config.json']
    assert fetched[0][2] == see_through.CODE['sha256'] and fetched[0][3] == list(see_through.CODE['urls'])
    assert all('/resolve/1111111111111111111111111111111111111111/unet/w.safetensors' in ' '.join(entry[3])
               for entry in fetched[1:2]), 'the model files come at their pinned commit'
    assert see_through.status() == 'ready' and see_through.download_size() == 0 and told[-1][0] == 1
    assert (see_through.code_folder()/'common'/'utils'/'inference_utils.py').is_file()
    assert not (see_through.folder()/'evil.txt').exists() and not (see_through.code_folder().parent.parent/'evil.txt').exists()
    fetched.clear()
    see_through.install()
    assert fetched == [], 'what is there is not fetched again'


ROOT = Path(__file__).resolve().parents[1]


def test_the_runtime_is_registered_in_the_dependency_lock_and_every_file_is_pinned():
    import hashlib
    entry = json.loads((ROOT/'dependencies.lock.json').read_text(encoding='utf-8'))['environments']['see_through']
    files = ROOT/entry['files']
    assert entry['files'] == see_through_runtime.LOCK and entry['python'] == see_through_runtime.PYTHON
    assert entry['files_sha256'] == hashlib.sha256(files.read_bytes()).hexdigest(), \
        'the lock names the file list it was written for: rerun scripts/build_see_through_runtime_packages.py and update it'
    table = json.loads(files.read_text(encoding='utf-8'))['packages']
    assert entry['download_bytes'] == sum(item['size'] for item in table.values())
    assert entry['torch'] == table['torch']['version'] and entry['torchvision'] == table['torchvision']['version']
    assert all(table[name]['version'] == version for name, version in entry['packages'].items())
    for name, item in table.items():
        assert len(item['sha256']) == 64 and int(item['sha256'], 16) >= 0 and item['size'] > 0, name
        assert item['file'].endswith('.whl') and ('win_amd64' in item['file'] or item['file'].endswith('-any.whl')), name
        if item['source'] == 'pytorch':
            assert item['tag'] == 'cu128' and item['file'] == f"{name}-{item['version']}-cp312-cp312-win_amd64.whl"
        else:
            assert item['source'] == 'pypi' and item['path'].startswith('packages/') and item['path'].endswith(item['file'])


class FakeSetup:
    """``setup_managed_backend.ps1 -Component see-through`` as the lines it prints; finishing installs the runtime."""

    def __init__(self, lines, folder, code=0):
        self.lines, self.folder, self.code, self.done = lines, folder, code, None
        self.stdout = iter([(line + '\n').encode('utf-8') for line in lines])

    def wait(self):
        if self.code == 0:
            see_through_runtime.python_path(self.folder).parent.mkdir(parents=True)
            see_through_runtime.python_path(self.folder).write_bytes(b'')
            (self.folder/see_through_runtime.MARKER).write_text('{}', encoding='utf-8')
        self.done = self.code
        return self.code

    def poll(self):
        return self.done


def test_installing_the_runtime_runs_the_setup_for_the_component_and_counts_only_what_comes_over_the_network(
        monkeypatch, tmp_path):
    monkeypatch.setattr(see_through_runtime, 'runtimes_root', lambda: tmp_path/'runtimes')
    monkeypatch.setattr(see_through_runtime, 'load_lock', lambda root=None: {'packages': {
        'torch': dict(source='pytorch', file='torch-1.whl', size=100, sha256='a'*64),
        'numpy': dict(source='pypi', file='numpy-1.whl', size=30, sha256='b'*64)}})
    cached = tmp_path/'runtimes'/see_through_runtime.WHEELHOUSE/'torch-1.whl'
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b't'*100)
    assert see_through_runtime.download_bytes() == 30, 'a torch already in the shared cache is not fetched again'
    folder = see_through_runtime.runtime_folder()

    def download(phase=None, **payload):
        return '[2BYTEASR_RUNTIME_DOWNLOAD] ' + json.dumps(dict(payload, phase=phase or 'download'))
    lines = ['[2BYTEASR_PHASE] {"phase": "interpreter_preparing"}', '[2BYTEASR_PHASE] {"phase": "see_through_downloading"}',
             download(package='See-through PyTorch', downloaded=100, total=100, phase='done'),
             download(package='See-through PyPI', downloaded=12, total=30), download(package='See-through PyPI', downloaded=30, total=30),
             '[2BYTEASR_PHASE] {"phase": "see_through_installing"}', '[2BYTEASR_PHASE] {"phase": "see_through_checking"}',
             '[运行库] See-through 的运行环境就绪']
    started = []

    def popen(command, **options):
        started.append((command, options))
        return FakeSetup(lines, folder)
    monkeypatch.setattr(see_through_runtime.subprocess, 'Popen', popen)
    told = []
    see_through_runtime.install(lambda step, done=0, total=0: told.append((step, done, total)))
    assert started[0][0][-3].endswith('setup_managed_backend.ps1') and started[0][0][-2:] == ['-Component', 'see-through']
    assert started[0][1]['env'][see_through_runtime.RUNTIME_ROOT_ENV] == str(tmp_path/'runtimes')
    assert [step for step, _done, _total in told if step != 'download'] == ['prepare', 'prepare', 'install', 'check']
    assert [(done, total) for step, done, total in told if step == 'download'] == [(0, 30), (0, 30), (12, 30), (30, 30)]
    assert see_through_runtime.runtime_python() == str(see_through_runtime.python_path(folder))
    assert see_through_runtime.download_bytes() == 0

    import shutil
    shutil.rmtree(folder)
    lines[:] = ['[2BYTEASR_PHASE] {"phase": "see_through_downloading"}', '[错误] torch 用不上这张显卡：请更新显卡驱动后再试']
    monkeypatch.setattr(see_through_runtime.subprocess, 'Popen', lambda command, **options: FakeSetup(lines, folder, 1))
    with pytest.raises(see_through_runtime.InstallFailed, match='更新显卡驱动'):
        see_through_runtime.install()


def test_a_self_test_that_dies_asking_for_the_card_says_the_driver_cannot_start_cuda():
    def load(name):
        spec = importlib.util.spec_from_file_location(name, ROOT/'scripts'/f'{name}.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    installer, worker = load('install_see_through_runtime'), load('see_through_worker')
    # 2026-12-14, this VM after a restart: cuInit faults, the process ends 0xC0000005 with only the worker's last line.
    said = installer.self_test_problem(3221225477, '', worker.CARD_CHECK + '\n')
    assert '0xC0000005' in said and '显卡驱动没能启动 CUDA' in said and '重启电脑' in said
    said = installer.self_test_problem(1, '', 'Traceback (most recent call last):\nImportError: DLL load failed\n')
    assert said.startswith('See-through 运行环境自检没有成功（退出码 0x00000001）') and 'DLL load failed' in said
    assert installer.self_test_problem(3221225477, '', '') == 'See-through 运行环境自检没有成功（退出码 0xC0000005）'


def test_one_download_installs_the_runtime_before_the_code_and_models(small, monkeypatch):
    monkeypatch.delenv(see_through.RUNTIME_ENV)
    monkeypatch.setattr(see_through_runtime, 'download_bytes', lambda root=None: 0 if see_through_runtime.runtime_python() else 1000)
    order = []

    def runtime(told, stopped):
        told('prepare')
        told('download', 400, 1000)
        order.append('runtime')
        folder = see_through_runtime.runtime_folder()
        see_through_runtime.python_path(folder).parent.mkdir(parents=True)
        see_through_runtime.python_path(folder).write_bytes(b'')
        (folder/see_through_runtime.MARKER).write_text('{}', encoding='utf-8')
    monkeypatch.setattr(see_through_runtime, 'install', runtime)

    def download(item, staging, urls, progress, cancelled):
        order.append(item.archive.file)
        target = staging/item.archive.file
        target.write_bytes(zipped({'s/common/utils/inference_utils.py': ''}) if item.archive.file.endswith('.zip')
                           else b'w'*item.archive.size)
        return target
    monkeypatch.setattr(optional_components, '_download', download)
    told = []
    see_through.install(lambda share, words: told.append((share, str(words))))
    assert order == ['runtime', see_through.CODE['file'], 'w.safetensors', 'config.json']
    total = 1000+5+3+see_through.CODE['size']
    assert (400/total, '正在下载 See-through 的运行环境：0 MB / 0 MB') in told
    assert see_through.status() == 'ready'

    def broken(told, stopped):
        raise see_through_runtime.InstallFailed('官方来源与国内镜像都没有成功')
    import shutil
    shutil.rmtree(see_through_runtime.runtime_folder())
    monkeypatch.setattr(see_through_runtime, 'install', broken)
    with pytest.raises(see_through.SeeThroughUnavailable, match='运行环境没有装好：官方来源与国内镜像都没有成功'):
        see_through.install()


def result(tmp_path, parts, side, frame, pad=(0, 0)):
    folder = tmp_path/'out'
    folder.mkdir(exist_ok=True)
    listed = []
    for tag, pixels, box, depth in parts:
        Image.fromarray(pixels).save(folder/f'{tag}.png')
        listed.append(dict(tag=tag, file=str(folder/f'{tag}.png'), box=box, depth=depth))
    (folder/'result.json').write_text(json.dumps(dict(side=side, frame=frame, pad=list(pad), parts=listed)), encoding='utf-8')
    return folder/'result.json'


def test_parts_are_placed_on_the_picture_named_tagged_and_ordered_back_first(tmp_path):
    picture = np.zeros((200, 100, 4), np.uint8)             # tall: made square with 50 px each side, then halved
    picture[40:120, 20:80] = (*SKIN, 255)
    face = np.zeros((80, 80, 4), np.uint8)
    face[..., :] = (200, 100, 100, 255)
    eyes = np.zeros((20, 80, 4), np.uint8)
    eyes[:, 4:24] = (20, 20, 200, 255)
    eyes[:, 56:76] = (20, 20, 200, 255)
    hair = np.full((60, 120, 4), (90, 60, 130, 255), np.uint8)
    hand = np.full((10, 10, 4), (1, 2, 3, 255), np.uint8)
    told = result(tmp_path, [('face', face, [140, 80, 220, 160], .5), ('eyes', eyes, [140, 120, 220, 140], .4),
                             ('back hair', hair, [130, 40, 250, 100], .9), ('handwear-r', hand, [120, 300, 130, 310], .45)],
                  side=200, frame=400, pad=(50, 0))
    made = see_through.layers_from(told, picture)
    assert made.filled_by == 'see-through'
    assert [layer.tag for layer in made] == ['hair_back', 'face', 'hand_l', 'eye_l', 'eye_r'], 'farther back first'
    face_layer = made[1]
    assert (face_layer.x, face_layer.y, face_layer.rgba.shape[:2]) == (20, 40, (40, 40)), 'frame to picture: /2, -50'
    eye_l, eye_r = made[3], made[4]
    assert eye_l.x < eye_r.x and str(eye_l.name).startswith('左') and str(eye_r.name).startswith('右')
    assert tuple(face_layer.rgba[30, 20, :3]) == SKIN, 'where the face is what is seen it keeps the picture'
    assert tuple(face_layer.rgba[1, 1, :3]) == SKIN
    hair_layer = made[0]
    assert tuple(hair_layer.rgba[2, 2, :3]) == (90, 60, 130), 'hidden parts keep what See-through drew'


def test_one_piece_for_both_legs_is_legs_not_the_right_leg():
    """See-through gave the full-body 兔白's legs as one piece (they touch), and it was named 右腿 by where its middle
    fell. One piece across the middle keeps the plain name; one on its own side is still that side's."""
    rgba = np.zeros((100, 60, 4), np.uint8)
    rgba[..., 3] = 255
    parts = [dict(kind='leg', name='腿', rgba=rgba, x=60, y=0), dict(kind='hand', name='手', rgba=rgba, x=130, y=0)]
    see_through._sides(parts, wide=200)
    assert [(part['tag'], part['name']) for part in parts] == [('leg', '腿'), ('hand_r', '右手')]


def test_split_runs_the_worker_and_reports_its_progress(small, monkeypatch):
    monkeypatch.setattr(see_through, 'status', lambda: 'ready')
    picture = np.zeros((80, 80, 4), np.uint8)
    picture[10:50, 10:50] = (*SKIN, 255)
    told = []
    made = see_through.split(picture, lambda share, words: told.append((share, str(words))))
    assert [layer.tag for layer in made] == ['face'] and (made[0].x, made[0].y) == (10, 10)
    assert [share for share, _ in told] == sorted(share for share, _ in told) and .3 in [share for share, _ in told]
    with pytest.raises(InterruptedError):
        see_through.split(picture, stopped=lambda: True)


def test_the_worker_loads_see_throughs_models_as_bfloat16_at_a_size_the_card_holds():
    """See-through loads as float32 and then makes bfloat16: its UNet is 16 GB that way, and on a 16 GB computer that
    killed the worker. The worker has every model load as bfloat16 unless See-through says otherwise, and picks the
    resolution and swapping by the memory free on the card."""
    script = Path(__file__).resolve().parents[1]/'scripts'/'see_through_worker.py'
    spec = importlib.util.spec_from_file_location('see_through_worker', script)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)

    class Model:
        @classmethod
        def from_pretrained(cls, folder, **kwargs):
            return cls, folder, kwargs

    class Unet(Model):
        pass
    worker.loads_as('bfloat16', (Model,))
    assert Unet.from_pretrained('unet') == (Unet, 'unet', {'torch_dtype': 'bfloat16'})
    assert Model.from_pretrained('vae', torch_dtype='float32')[2] == {'torch_dtype': 'float32'}
    # what fits the card: a 16 GB card swaps at 1024 (1280, or 1024 held whole, filled it and took minutes a step)
    assert worker.fitted(14.7) == (1024, True) and worker.fitted(17.) == (1024, False)
    assert worker.fitted(20.) == (1280, False) and worker.fitted(20., offload='yes') == (1024, True)
    # 2026-12-14: with 10.8 GB really free, 1024 swapping took minutes a step from 53 %; short of room it draws at 768
    assert worker.fitted(10.8) == (768, True) and worker.fitted(12.5) == (1024, True)
    assert worker.fitted(10.8, resolution=1024) == (1024, True)
    # "free" is the driver's figure when torch's is larger: the card held 5.5 GB torch did not count
    listing = 'GPU-3A2B-77, 16303, 5574\n'
    assert worker.driver_free(listing, '3a2b-77') == (16303 - 5574) * 2**20
    assert worker.driver_free(listing) == (16303 - 5574) * 2**20             # the only card
    two = listing + 'GPU-9999, 8188, 100\n'
    assert worker.driver_free(two, '9999') == 8088 * 2**20 and worker.driver_free(two, 'ffff') is None
    assert worker.driver_free('NVIDIA-SMI has failed\n') is None and worker.driver_free('') is None


def test_without_a_runtime_the_window_does_not_offer_it_and_with_one_it_splits(page, monkeypatch, sam):  # noqa: F811
    monkeypatch.setattr(see_through, 'status', lambda: 'no-runtime')
    dialog = window(page, monkeypatch)
    split_shown(dialog)
    row, _label, button = dialog.offers['see']
    assert not row.isVisibleTo(dialog)
    monkeypatch.setattr(see_through, 'status', lambda: 'no-model')
    monkeypatch.setattr(see_through, 'download_size', lambda: 16_300_000_000)
    monkeypatch.setattr(see_through, 'runtime_python', lambda: '')
    dialog._offers()
    assert row.isVisibleTo(dialog) and 'GB' in button.text() and 'OpenRAIL' in _label.text()
    assert '运行环境' in _label.text(), 'without a runtime the one download says it brings the runtime too'
    monkeypatch.setattr(see_through, 'runtime_python', lambda: sys.executable)
    monkeypatch.setattr(see_through, 'download_size', lambda: 13_400_000_000)
    dialog._offers()
    assert '运行环境' not in _label.text() and 'OpenRAIL' in _label.text()
    monkeypatch.setattr(see_through, 'status', lambda: 'ready')
    dialog._offers()
    rgba = dialog.rgba
    from twobyteasr.puppet.ai_layers import Layers
    from twobyteasr.puppet.layers import Layer
    seen = rgba[..., 3] > 8
    rows, columns = np.nonzero(seen)
    body = rgba[rows.min():rows.max()+1, columns.min():columns.max()+1].copy()
    hair = np.zeros((40, 60, 4), np.uint8)
    hair[...] = (90, 60, 130, 255)
    made = Layers([Layer(name='后发', rgba=hair, x=int(columns.min()), y=int(rows.min()), tag='hair_back'),
                   Layer(name='身体', rgba=body, x=int(columns.min()), y=int(rows.min()), tag='body')], filled_by='see-through')
    monkeypatch.setattr(see_through, 'split', lambda rgba, progress, stopped: progress(.5, '...') or made)
    dialog.choose(0)
    button.click()
    _wait(lambda: dialog.trying is None and dialog.found['filled_by'] == 'see-through')
    assert [layer['tag'] for layer in dialog.found['layers']] == ['hair_back', 'body'] and 'See-through' in dialog.words.text()
    # the piece chosen on the left has no layer of See-through's: its first layer is shown, not 「…还没拆出来」
    assert dialog.layer == 0 and '还没拆出来' not in dialog.facts.text() and '后发' == dialog.rename.text()
    assert '没点到' not in dialog.facts.text() and dialog.kind.currentData() == 'hair_back'
    dialog.go.click()
    _wait(lambda: page.undo_stack.count() == 1)
    doc = store.get_document(picture_of(page.project).effects['puppet']['doc'])
    assert [part['name'] for part in doc['parts']] == ['后发', '身体']
