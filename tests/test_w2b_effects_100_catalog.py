"""All presets must affect real decoded pixels, not just enumerate in a menu."""
import io
from hashlib import sha256
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageOps

from twobyteasr.playback.video_effects_catalog import CATALOG, resolve, sample_parameters, search
from twobyteasr.playback.video_effects_engine import (
    _dct_basis, bounce_height, render_effect, render_stack, render_transition,
)


@pytest.fixture(scope='module')
def pictures():
    path = Path(__file__).resolve().parents[1] / 'website/public/assets/woodland.mp4'
    ffmpeg = shutil.which('ffmpeg')
    assert path.is_file() and ffmpeg, 'Pixel gate requires the tracked video and FFmpeg'
    def decode(seconds):
        proc = subprocess.run([ffmpeg, '-loglevel', 'error', '-ss', str(seconds), '-i', str(path),
            '-vf', 'scale=192:108', '-frames:v', '1', '-f', 'image2pipe', '-c:v', 'png', '-'],
            capture_output=True, check=True, timeout=10)
        return Image.open(io.BytesIO(proc.stdout)).convert('RGBA')
    return decode(3), ImageOps.mirror(decode(12))


def different(left, right):
    return np.count_nonzero(np.any(np.asarray(left.convert('RGB')) != np.asarray(right.convert('RGB')), axis=2))


def test_schema_and_search():
    assert len(search(kind='effect')) >= 60 and len(search(kind='transition')) >= 40
    for preset in CATALOG.values():
        assert preset.category and preset.tags and preset.parameters and resolve(preset.id) == preset
        assert sample_parameters(preset) == preset.defaults()
        assert all(field.interpolation in ('hold', 'linear') for field in preset.parameters)
    for query, kind, expected in [('给当前片段挂上 JPEG Glitch', 'effect', 'jpeg_glitch'),
        ('saomiaosilie', 'effect', 'jlitch'), ('Film Impact Push', 'transition', 'impact_push'),
        ('动漫贴纸', 'effect', 'furikake'), ('重力反弹', 'effect', 'physics_3d')]:
        assert resolve(query, kind).id == expected
    assert sample_parameters(CATALOG['jpeg_glitch'], keyframes={'amount': [[0, 0], [1, 1]],
        'quality': [[0, 12], [1, 88]]}, progress=.35)['amount'] == pytest.approx(.35)


@pytest.mark.parametrize('key', list(CATALOG))
def test_real_frame_changes(key, pictures):
    first, second = pictures
    if CATALOG[key].kind == 'transition':
        result = render_transition(key, first, second, .46)
        assert different(result, second) > 10
        assert render_transition(key, first, second, 0).tobytes() == first.tobytes()
        assert render_transition(key, first, second, 1).tobytes() == second.tobytes()
    elif key == 'portrait_blur':
        portrait = first.crop((60, 0, 123, 108))
        result = render_effect(key, portrait, size=first.size)
        assert result.crop((64, 0, 127, 108)).tobytes() == portrait.tobytes()
        assert np.asarray(result)[:, :50, :3].std() > 1
    else:
        result = render_effect(key, first, .46, previous=second)
    assert result.size == first.size and different(result, first) > 10


def test_special_pixel_signatures(pictures):
    first, second = pictures
    assert np.allclose(_dct_basis() @ _dct_basis().T, np.eye(8), atol=1e-6)
    flat = Image.new('RGB', (99, 51), '#888888')
    blocks = np.asarray(render_effect('jpeg_glitch', flat))[:, :, :3]
    assert np.any(blocks[0] != blocks[8]) and np.array_equal(blocks[0], blocks[7])
    assert different(render_effect('jpeg_glitch', first, params={'quality': 6}),
                     render_effect('jpeg_glitch', first, params={'quality': 90})) > 100
    assert different(render_effect('datamosh', first, previous=first), render_effect('datamosh', first, previous=second)) > 100
    sorted_pixels = np.asarray(render_effect('pixel_sort', first))
    assert np.array_equal(np.sort(sorted_pixels, axis=1), np.sort(np.asarray(first), axis=1))
    for key in ('text_morph','text_grow','kinetic_growth','elastic_pop','jlitch','physics_3d','particular','furikake'):
        assert different(render_effect(key, first, .24), render_effect(key, first, .64)) > 10, key
    assert bounce_height(1, 1, 0, 2, .5) == 0 < bounce_height(1.4, 1, 0, 2, .5)
    for field in ('gravity','bounce','depth','seed'):
        assert different(render_effect('physics_3d', first, .85), render_effect('physics_3d', first,.85,{field:0})) > 5
    filled = render_effect('solid_color', first, params={'color':'#123456'})
    assert filled.getextrema()[:3] == ((18,18),(52,52),(86,86))
    gradient = render_effect('gradient_color', first, params={'angle':0})
    assert gradient.getpixel((0,10)) != gradient.getpixel((190,10)) == gradient.getpixel((190,80))
    entries = [{'id':'mono'}, {'id':'invert', 'keyframes':{'mix':[[0,0],[1,1]]}}]
    assert render_stack(first,entries,0).tobytes() == render_effect('mono',first).tobytes()
    assert different(render_stack(first,entries,1),render_stack(first,entries,0)) > 100


def test_all_presets_have_distinct_outputs(pictures):
    first, second = pictures
    fingerprints = {}
    for name, preset in CATALOG.items():
        frames = (render_transition(name, first, second, phase) if preset.kind == 'transition'
                  else render_effect(name, first, phase, previous=second) for phase in (.29, .61))
        fingerprint = tuple(sha256(frame.tobytes()).digest() for frame in frames)
        assert fingerprint not in fingerprints, (name, fingerprints.get(fingerprint))
        fingerprints[fingerprint] = name
