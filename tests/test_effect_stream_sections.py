from types import SimpleNamespace
from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.exports import effect_stream,video_export


def test_section_feeds_only_its_original_frame_indices_with_local_overlay_gates(monkeypatch):
    called=[]
    def feed(file,section,stop,*,metadata,sharing):
        assert metadata is job.completion_metadata
        assert sharing==3, 'the painters of three exports at once share the computer'
        called.append((file,section,stop()))
    monkeypatch.setattr(video_export,'_STREAMS',{'one':feed})
    job=RenderJob('', '', '', export_context={'_workers':3,'effect_stream':dict(sliceable=True,token='one',spans=[(3,10),(13,20)])})
    with effect_stream.section_stream(job,8,17,lambda:False) as part:
        info=part.export_context['effect_stream']
        assert info['spans']==[(0,2),(5,9)]
        video_export.composed_stream_feeder(part)('out')
        assert called==[('out',(8,17),False)]
    assert list(video_export._STREAMS)==['one']
    with effect_stream.section_stream(job,10,13,lambda:False) as empty:
        assert 'effect_stream' not in empty.export_context


def test_auto_keeps_original_encoder_and_explicit_workers_are_bounded(tmp_path,monkeypatch):
    import psutil
    from twobyteasr.exports.parallel_export_policy import parallel_decision
    from twobyteasr.exports.studio_render import RenderSettings
    monkeypatch.setattr(psutil,'virtual_memory',lambda:SimpleNamespace(available=12*1024**3))
    monkeypatch.setattr('os.cpu_count',lambda:16)
    monkeypatch.setattr('shutil.disk_usage',lambda path:SimpleNamespace(free=80*1024**3))
    info=dict(sliceable=True,width=320,height=180,spans=[(0,1800)])
    job=SimpleNamespace(settings=RenderSettings(encoder='libx264',fps=60,width=320,height=180),
                        duration_seconds=30,direct_video_graph={'width':320,'height':180},edit_segments=None,
                        composition_resolved=False,output_path=str(tmp_path/'result.mp4'),export_context={'effect_stream':info})
    assert parallel_decision(job)['segments']==1
    job.export_context['parallel_segments']=2
    assert parallel_decision(job)['segments']==2

def test_spatial_composers_are_never_dispatched_as_concurrent_sections():
    from twobyteasr.exports.effect_stream import independent_sections
    assert independent_sections({'clips':[{'effects':{}}]},())
    assert not independent_sections({'clips':[{'effects':{'layer3d':{'enabled':True}}}]},())
