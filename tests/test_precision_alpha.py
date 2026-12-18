"""Transparent subtitle parity. Use lossless frames before H.264 quantization."""
from pathlib import Path
import json
import os

import numpy as np
import pytest
from PIL import Image


def composite_errors(preview, export, backgrounds):
    assert preview.shape == export.shape and preview.shape[-1] == 4
    mask = (preview[..., 3] > 0) | (export[..., 3] > 0)
    for name, ground in backgrounds.items():
        if not mask.any():
            yield name, 0, 0, 0
            continue
        a, b = preview[mask].astype('float32'), export[mask].astype('float32')
        bg = ground[mask] if isinstance(ground, np.ndarray) else np.asarray(ground, np.float32)
        delta = np.abs((a[:,:3]-bg)*a[:,3:] - (b[:,:3]-bg)*b[:,3:])/255
        yield name, len(a), float(delta.sum(dtype='float64')), float(delta.max())


def test_glow_visibility_depends_on_alpha_and_background():
    left = np.array([[[120,220,255,128],[50,60,80,0]]], dtype=np.uint8)
    right = np.zeros_like(left)
    grounds = dict(black=(0,0,0), white=(255,255,255), scene=left[:,:,:3])
    metrics = {name:(size,peak) for name,size,_,peak in composite_errors(left,right,grounds)}
    assert metrics['black']==(1,128)
    assert metrics['white'][1] == pytest.approx(135*128/255)
    assert metrics['scene']==(1,0)


@pytest.mark.parametrize('label',['iceF','wozF'])
def test_export_on_three_backgrounds(label):
    root = os.getenv('TWOBYTEASR_PRECISION_PROOF')
    if not root:
        pytest.skip('Set TWOBYTEASR_PRECISION_PROOF to a directory with captured LIVE and MOV pairs')
    import av
    folder = Path(root)/label
    samples = (1, 9, 16, 24, 48, 72, 96, 120, 136, 141)
    totals = {}
    with av.open(str(folder/'overlay.mov')) as clip, av.open(os.environ['TWOBYTEASR_PROOF_FOOTAGE']) as footage:
        scene = iter(footage.decode(video=0))
        behind = next(scene)
        count = 0
        for i, frame in enumerate(clip.decode(video=0)):
            assert abs(float(frame.time) - i/24) < .0001
            if i in (0,143):
                assert not frame.to_ndarray(format='rgba')[:,:,3].any()
            if i not in samples:
                continue
            while behind.time < frame.time:
                behind = next(scene)
            rgb = behind.reformat(width=1920,height=1080,format='rgb24').to_ndarray()
            grounds = dict(light=(241,237,229),dark=(16,20,30),scene=rgb)
            with Image.open(folder/'live'/f'{i:04}.png') as source:
                preview = np.asarray(source.convert('RGBA'))
            for name,size,error,peak in composite_errors(preview,frame.to_ndarray(format='rgba'),grounds):
                assert size > 0
                row = totals.setdefault(name,dict(pixels=0,error=0,peak=0))
                row.update(pixels=row['pixels']+size,error=row['error']+error,peak=max(row['peak'],peak))
            count += 1
    assert i==143 and count==len(samples)
    for row in totals.values():
        row['mae']=row.pop('error')/(3*row['pixels'])
        assert row['mae']<.5
    print(label, json.dumps(totals))
