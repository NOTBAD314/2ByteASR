from fractions import Fraction

import pytest

from twobyteasr.exports import native_frame_windows as native
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


@pytest.fixture
def timeline(tmp_path, monkeypatch):
    src = tmp_path/'a.mp4'
    src.touch()
    second = tmp_path/'b.mp4'
    second.touch()
    assets = [dict(asset_id=p.stem, canonical_source=str(p),duration_ms=3000) for p in (src,second)]
    clips = [dict(id=p.stem, asset_id=p.stem,timeline_in_ms=start,timeline_out_ms=start+729,
                  source_in_ms=23,source_out_ms=752,effects={},transform={},playback_rate=1.)
             for p,start in zip((src,second),(0,830))]
    graph = dict(video_tracks=[dict(id='V1',clips=clips)],fps=30,width=384,height=216,
                 media_pool=assets,clip_transitions=[],audio_mix=[])
    job = RenderJob(str(src),'',str(tmp_path/'out.mp4'),
                    RenderSettings(encoder='h264_nvenc',width=384,height=216,fps=30),duration_seconds=1.6)
    shapes = {str(p):(384,216,Fraction(3),1,Fraction(30),True,(1,1,1,1)) for p in (src,second)}
    monkeypatch.setattr(native,'_stream_shape',lambda path,*args: shapes[path])
    monkeypatch.setattr(native,'_chroma_location',lambda *args:'left')
    # These tests do not depend on this computer's graphics devices.
    monkeypatch.setattr('twobyteasr.exports.gpu_vulkan_device.vulkan_index',lambda ffmpeg:0)
    return job,graph,clips,shapes,src


def test_half_open_fractional_cuts_include_gap_and_tail(timeline):
    job, graph, clips, _, ff = timeline
    windows = native.candidate(job,graph,ff)['windows']
    assert [(key,entry[0]) for key,entry in windows.items()] == [
        ((0,22),'native'),((22,25),'gap'),((25,47),'native'),((47,48),'gap')]
    assert windows[25,47][2]['offset'] == Fraction(23-830,1000)


@pytest.mark.parametrize('unsupported',['speed','overlap','second_track','size','rate','color','blend'])
def test_mixed_graph_falls_back_before_preparation(timeline,unsupported):
    job,graph,clips,shapes,ff = timeline
    second = clips[1]
    path = graph['media_pool'][1]['canonical_source']
    if unsupported == 'speed':
        second['playback_rate'] = 2
    elif unsupported == 'overlap':
        second.update(timeline_in_ms=700,timeline_out_ms=1429)
    elif unsupported == 'second_track':
        graph['video_tracks'].append(dict(id='V2',clips=[clips.pop()]))
    elif unsupported in ('size','rate','color'):
        i,value = {'size':(0,1920),'rate':(4,Fraction(24)),'color':(6,(1,5,1,1))}[unsupported]
        shape = list(shapes[path])
        shape[i] = value
        shapes[path] = tuple(shape)
    elif unsupported == 'blend':
        second['effects']['blendMode'] = 'multiply'
    assert native.candidate(job,graph,ff) is None


def test_subtitles_only_skip_proven_empty_windows(tmp_path):
    from twobyteasr.exports.foreground_ass import dialogue_intervals
    path = tmp_path/'events.ass'
    contents = ('[Script Info]\nTimer: 100.0\n[Events]\nFormat: Start, End, Text\n'
                'Dialogue: 0:00:01.50,0:00:02.75,first, then second\n')
    path.write_text(contents,encoding='utf8')
    assert dialogue_intervals(path) == [(150,275)]
    path.write_text(contents.replace('100.0','50.0'),encoding='utf8')
    assert dialogue_intervals(path) is None
    path.write_text(contents.replace('0:00:02.75','bad'),encoding='utf8')
    assert dialogue_intervals(path) is None

def test_batch_limit_and_frame_lattice_with_long_clips_and_gaps():
    from twobyteasr.exports.roughcut_windows import encoding_batches, MAX_BATCH_INPUTS
    local = {'geometry':False,'mask':None}
    windows = {(i*90,(i+1)*90):('native',None,local) for i in range(40)}
    batches = encoding_batches(windows,4)
    assert list(batches) == [(0,900),(900,1800),(1800,2700),(2700,3600)]
    assert [len(parts) for _,parts,_ in batches.values()] == [10]*4
    # An unequal input schedule may require extra batches to bound decoder surfaces.
    windows = {(i,i+1):('native',None,local) for i in range(39)}
    windows[39,78] = ('gap',None,None)
    windows[78,400] = ('native',None,local)
    batches = encoding_batches(windows,4)
    assert all(len(parts)<=MAX_BATCH_INPUTS for _,parts,_ in batches.values())
    assert [frame for _,parts,_ in batches.values() for a,b,_ in parts for frame in range(a,b)]==list(range(400))


def test_raster_seams_are_local_and_single_clip_bypasses_planner(timeline,monkeypatch):
    from twobyteasr.exports import roughcut_windows
    job,graph,clips,_,ff = timeline
    def unexpected(*args):
        pytest.fail('single clip entered rough-cut planning')
    monkeypatch.setattr(roughcut_windows,'plan',unexpected)
    clips.pop()
    job.duration_seconds=.7
    assert native.candidate(job,graph,ff)
    local={'geometry':False,'mask':None}
    windows={(0,25):('native',None,local),(25,27):('raster',None,None),
             (27,30):('raster',None,None),(30,60):('native',None,local)}
    batches=roughcut_windows.encoding_batches(windows,2)
    assert list(batches)==[(0,25),(25,30),(30,60)]
    assert batches[25,30][0]=='raster'


def test_inline_raster_batch_keeps_one_pipe_and_every_frame():
    from twobyteasr.exports.roughcut_windows import encoding_batches
    local = {'geometry':False,'mask':None}
    clip = ('native',None,local)
    raster = ('raster',None,None)
    windows={(0,11):clip,(11,14):raster,(14,16):raster,(16,19):clip,
             (19,22):raster,(22,70):clip}
    batches=encoding_batches(windows,2,inline_raster=True)
    spans=[(a,b,spec) for kind,entries,_ in batches.values() for a,b,spec in entries]
    assert [i for a,b,_ in spans for i in range(a,b)]==list(range(70))
    assert [i for a,b,s in spans if s=='raster' for i in range(a,b)]==[*range(11,16),*range(19,22)]
    assert all(sum(s=='raster' for _,_,s in entries)<=1 for _,entries,_ in batches.values())

def test_rotated_clip_in_mixed_graph_uses_source_affine_gpu(timeline):
    job, graph, clips, shapes, ff = timeline
    clips[1]['transform'] = dict(anchor_x=.2,rotation=17)
    spec=native.candidate(job,graph,ff)
    assert any(local and local.get('shader_gpu') and local['transform']['rotation']==17
               for _,_,local in spec['windows'].values())


def test_synchronized_extracted_track_reuses_the_same_gpu_surface(timeline):
    from dataclasses import replace
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    job,graph,clips,_,ff=timeline
    base=dict(clips[0],id='base',effects={},transform={})
    mask=replace(ObjectMask.new(0,Shape.box('ellipse',(.2,.3,.7,.8)),800),use='cutout',above_text=True)
    top=dict(base,id='foreground',effects={'object_masks':[mask.to_dict()]},transform={'rotation':12})
    graph=dict(graph,video_tracks=[dict(id='v0',z_index=0,clips=[base]),dict(id='v1',z_index=1,clips=[top])])
    job=replace(job,start_seconds=0,duration_seconds=.5)
    spec=native.candidate(job,graph,ff)
    assert spec['underlay'] and spec['shader_gpu']
    top['source_in_ms']+=20
    assert native.candidate(job,graph,ff) is None
