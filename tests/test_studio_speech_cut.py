import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from twobyteasr.studio_speech_cut import pause_candidates, make_seam_preview
import numpy as np
import wave


def test_speech_pauses_preserve_edges_and_pad_once():
    result,stats=pause_candidates([(1000,2000),(4000,5000),(5400,6000)],[(0,10000)],10000)
    assert [(c['start_ms'],c['end_ms']) for c in result]==[(2200,3800)]
    assert stats['short_pauses']==1


def test_no_voice_does_not_recommend_deleting_whole_video():
    result,stats=pause_candidates([],[(0,900000)],900000)
    assert not result and stats['speech_regions']==0


def test_deliberate_video_gaps_and_overlapping_speech_protected():
    result,_=pause_candidates([(0,1000),(900,2000),(7000,8000)],[(0,3000),(6000,9000)],9000)
    assert [(c['start_ms'],c['end_ms']) for c in result]==[(2200,2800),(6200,6800)]


def test_short_overlap_protection_skipped():
    result,stats=pause_candidates([(0,1000),(2100,3000)],[(0,3000)],3000,1000,500)
    assert not result and stats['protected_pauses']==1


def test_audition_join_uses_exact_samples(tmp_path):
    p=tmp_path/'timeline.wav'
    samples=np.arange(16000*6,dtype=np.int32).astype('<i2')
    with wave.open(str(p),'wb') as f:
        f.setparams((1,2,16000,0,'NONE','not compressed'));f.writeframes(samples.tobytes())
    result=make_seam_preview(p,2000,4000)
    with wave.open(str(result),'rb') as f:
        data=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2')
    assert np.array_equal(data[-38400:],np.concatenate((samples[12800:32000],samples[64000:83200])))
