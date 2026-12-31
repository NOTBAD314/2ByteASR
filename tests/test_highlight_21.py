"""Regression tests for invalidated source cache and incidental dialogue transients."""
from types import SimpleNamespace
import pytest
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights
from twobyteasr.projects.studio_project import SubtitleProject, StudioCue, StudioMedia


def project(path, neutral=False):
    lines = (['大家先把材料放在桌上。','我去开一下灯。','继续往下看。'] if neutral else
             ['我以為這裡是出口。','結果門後是售票口。','還得再買一張票。'])
    p = SubtitleProject(media=StudioMedia(path=str(path), duration_ms=15000), cues=[
        StudioCue(str(i), 3000+i*2300, 5000+i*2300, text) for i,text in enumerate(lines)])
    p.validate()
    return p


@pytest.mark.parametrize('case', ['same-name','unlinked','truncated','no-data','corrupt','wrong-stream'])
def test_bad_cache_does_not_abort_or_pollute_candidate(tmp_path, case):
    path = tmp_path/'source.mp4'
    path.write_bytes(b'fixture')
    meta = SimpleNamespace(source_path=str(path), source_size=7, source_mtime_ns=path.stat().st_mtime_ns,
                           audio_stream=int(case=='wrong-stream'), incomplete=False)
    if case=='same-name':
        path.write_bytes(b'changed contents')
    if case=='unlinked':
        meta.source_path=str(tmp_path/'other.mp4')
    calls = []
    def read(*args):
        import numpy as np
        calls.append(args)
        if case=='corrupt':
            raise OSError('simulated damaged cache')
        if case=='truncated':
            return SimpleNamespace(milliseconds_per_frame=100.), np.array([[float('nan'), .9]])
        return SimpleNamespace(milliseconds_per_frame=100.), np.empty((0,2))
    cache = SimpleNamespace(metadata=meta, read_window=read, window_first_ms=lambda *args:0)
    result = analyze_highlights(project(path), mode='subtitles', runtime_settings={}, waveform=cache)
    print(case, result['signal_summary'])
    assert result['signals']['audio_bins']==0 and result['signals']['audio_note']
    assert [c.clip_range for c in result['candidates']]==[(3000,9600)]
    if case in ('same-name','unlinked','wrong-stream'):
        assert not calls


@pytest.mark.parametrize('neutral', [True, False])
def test_procedural_speech_does_not_make_audio_event_a_joke(tmp_path, neutral):
    path = tmp_path/'x.mp4'
    result = analyze_highlights(project(path,neutral), mode='subtitles', runtime_settings={},
        audio_peaks=[(i*250, .9 if 23<=i<=24 else .03) for i in range(60)])
    print('neutral', neutral, [(c.title,c.clip_range,c.clip_reason) for c in result['candidates']])
    assert result['signals']['audio_events']==1
    if neutral:
        assert not any(c.clip_range for c in result['candidates'])
    else:
        item, = result['candidates']
        assert item.clip_range==(3000,9600) and '音量突升' in item.clip_reason
        assert item.key_moment_ms==5300


def test_explicit_xml_never_uses_cached_audio(tmp_path):
    xml = tmp_path/'same.xml'
    xml.write_text('<i>'+''.join(f'<d p="{5+i*.01},1">重复留言！！</d>' for i in range(120))+'</i>','utf8')
    r = analyze_highlights(project(tmp_path/'x.mp4'), mode='xml', danmaku_path=str(xml),
                           waveform=object(), runtime_settings={})
    assert r['signals']['spam']==116 and not r['candidates']
    assert r['signals']['audio_bins']==r['signals']['subtitles']==0
