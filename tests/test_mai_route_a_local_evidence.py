"""The fast secondary must remain opt-in and must not weaken evidence fences."""
import sys
from pathlib import Path

import pytest


def test_long_turns_cover_late_speech_and_exclude_intersections():
    from twobyteasr.recognition.scoped_voiceprint import sample_windows, MAX_PIECE
    rows = [dict(start=0,end=40,speaker='R001_S00'),dict(start=8,end=10,speaker='R001_S01')]
    samples = sample_windows(rows)
    own = [s for s in samples if s['label']=='R001_S00']
    spans = sorted((s['start'],s['end']) for s in own)
    assert all(0 < b-a <= MAX_PIECE and (b <= 8 or a >= 10) for a,b in spans)
    assert all(a[1] <= b[0] for a,b in zip(spans,spans[1:]))
    assert max(b for a,b in spans)>20
    assert all(sum(s['end']-s['start']-.16 for s in own if s['part']==part)>=10 for part in (0,1))


def test_greedy_matches_unpruned_single_beam_on_cpu():
    torch = pytest.importorskip('torch')
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'third_party/FireRedASR2S'))
    from fireredasr2s.fireredasr2.models.module.transformer_decoder import TransformerDecoder
    torch.manual_seed(24)
    dec=TransformerDecoder(2,3,0,24,2,2,16,residual_dropout=0)
    enc=torch.randn(3,9,16)
    mask=torch.ones(3,1,9,dtype=torch.uint8)
    mask[1,:,6:]=0
    with torch.inference_mode():
        ref=dec.train().batch_beam_search(enc,mask,beam_size=1,decode_max_len=12)
        out=dec.eval().batch_beam_search(enc,mask,beam_size=1,decode_max_len=12)
    for (a,), (b,) in zip(ref,out):
        assert a['decode_stop']==b['decode_stop'] and torch.equal(a['yseq'],b['yseq'])
        assert torch.allclose(a['confidence'],b['confidence'],atol=1e-5,equal_nan=True)


def test_beam_budget_is_opt_in_and_keeps_headroom():
    from twobyteasr.recognition.firered_checkpoints import batch_budget
    g=1024**3
    assert batch_budget(14*g,14*g)==12
    assert batch_budget(14*g,14*g,maximum=16)==16
    assert batch_budget(3*g,14*g,maximum=16)==2
