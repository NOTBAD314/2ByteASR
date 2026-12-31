from pathlib import Path
import time

from PySide6.QtWidgets import QApplication
from twobyteasr.exports.studio_export_ui import _StudioExportRequest
from twobyteasr.exports.studio_render import RenderSettings, run_render_job
from twobyteasr.exports.smart_render import render_studio_job
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.project_range import set_range
from twobyteasr.system.platform_media import ffmpeg_tool
from tests.test_output_workspace import sample


def make_job(path, target, text, quality=19):
    project = load_project(path)
    set_range(project, 0, 6000)
    project.cues[2].text = text
    settings = RenderSettings(encoder='libx264', fps=30, audio_codec='aac', quality=quality, gop=60, incremental=True)
    request = _StudioExportRequest(project, target, settings, 0., 6., 6., 'full', False, True, 1,
                                   str(path), 'libx264')
    job = request.build()
    assert not request.advanced
    return job


def render(job, cancelled=None):
    events = []
    start = time.monotonic()
    render_studio_job(ffmpeg_tool(), job, run_render_job, cancelled=cancelled,
                      trace=lambda name, data: events.append((name, data)))
    print('wall', time.monotonic()-start, 'commands', [name for name, data in events],
          'result', job.completion_metadata.get('delta'), flush=True)
    return [data['segment'] for name, data in events if name == 'parallel_video_command']


def test_edit(tmp_path):
    app = QApplication.instance() or QApplication([])
    path, media = sample(tmp_path)
    cold = render(make_job(path, tmp_path/'cold.mp4', 'A'))
    edit = render(make_job(path, tmp_path/'edit.mp4', 'B'))
    assert cold == [0, 1, 2] and edit == [1]

def decoded(path):
    import av
    from hashlib import sha256
    with av.open(str(path)) as film:
        video = [(frame.pts*frame.time_base, sha256(frame.to_ndarray().tobytes()).hexdigest())
                 for frame in film.decode(video=0)]
        duration = film.duration
    with av.open(str(path)) as film:
        audio = [(frame.pts*frame.time_base, frame.samples, sha256(frame.to_ndarray().tobytes()).hexdigest())
                 for frame in film.decode(audio=0)]
    print(path.name, len(video), 'frames', duration, 'us', sum(row[1] for row in audio), 'samples',
          'decoded hash', sha256(repr((video,audio)).encode()).hexdigest())
    return video, audio, duration


def test_equivalence_and_damage(tmp_path):
    from fractions import Fraction
    import json
    import pytest
    from twobyteasr.projects.studio_project import studio_data_root
    from twobyteasr.exports.delta_export import fingerprint
    app = QApplication.instance() or QApplication([])
    path, media = sample(tmp_path)
    def task(name, text='B', quality=19):
        return make_job(path, tmp_path/(name+'.mp4'), text, quality)

    assert render(task('before', 'A')) == [0, 1, 2]
    assert render(task('after')) == [1]
    assert render(task('remux')) == []
    reference = task('reference')
    reference.export_context['output_collection_id'] = 'independent'
    assert render(reference) == [0, 1, 2]
    before, old_sound, _ = decoded(tmp_path/'before.mp4')
    after, sound, duration = decoded(tmp_path/'after.mp4')
    assert len(after) == 180 and duration == 6000000 and sound == old_sound and sound
    assert [p for p, _ in after] == [Fraction(i, 30) for i in range(180)]
    assert (after,sound,duration) == decoded(tmp_path/'reference.mp4') == decoded(tmp_path/'remux.mp4')
    changes = [i for i,pair in enumerate(zip(before, after)) if pair[0] != pair[1]]
    print('changed frames', changes)
    assert changes and min(changes) >= 60 and max(changes) < 120
    folder = studio_data_root()/'cache/export-segments-v1'/fingerprint([str(path), None])
    index = folder/'index.json'
    body, _ = json.loads(index.read_text('utf8'))
    for key in ('2','audio'):
        (folder/(body['entries'][key]['key']+'.bin')).write_bytes(b'corrupt')
    assert render(task('repair')) == [2]
    assert decoded(tmp_path/'repair.mp4') == (after,sound,duration)
    index.write_text('{')
    assert render(task('reindex')) == [0,1,2]
    assert render(task('quality', quality=17)) == [0,1,2]
    protected = task('protected', 'C', 17)
    protected.overwrite_existing = True
    original = tmp_path/'protected.mp4'
    original.write_bytes(b'original')
    with pytest.raises(InterruptedError):
        stop = []
        render_studio_job(ffmpeg_tool(), protected, run_render_job, cancelled=lambda: bool(stop),
                          trace=lambda k,v: stop.append(k) if k=='parallel_video_command' else None)
    assert original.read_bytes() == b'original'
    assert render(protected) == [1]


def test_queue_retry(tmp_path):
    from twobyteasr.exports.studio_render_queue import StudioRenderQueue, RenderQueueStore
    app = QApplication.instance() or QApplication([])
    path, media = sample(tmp_path)
    store = RenderQueueStore(tmp_path/'queue.json')
    queue = StudioRenderQueue(ffmpeg_tool(), store=store)
    def wait_for(status):
        end = time.monotonic()+50
        while time.monotonic()<end:
            item = queue.jobs()[0]
            if item.status == status:
                return item
            assert item.status != 'Failed', item.error
            time.sleep(.025)
        raise AssertionError(queue.summaries())
    try:
        job = make_job(path, tmp_path/'queued.mp4','A')
        item = queue.enqueue(job)
        wait_for('Rendering')
        assert queue.cancel(item.id)
        wait_for('Cancelled')
        assert not Path(job.output_path).exists()
        assert queue.retry(item.id)
        result = wait_for('Completed')
        print('retry', item.id, result.id, result.progress)
        assert item.id == result.id and result.progress['delta_summary']
    finally:
        queue.stop()
    saved = store.load()[0]
    assert saved.job.settings.incremental and saved.progress['delta_summary']


def test_animated_boundary():
    from fractions import Fraction
    from twobyteasr.exports.delta_export import captions
    event = br'Dialogue: 0,0:00:05.80,0:00:06.25,Test,,0,0,0,,{\fad(200,100)}hello'
    args = ([(0,60),(60,120),(120,180)],Fraction(30),Fraction(4))
    a, old = captions(event, *args)
    b, new = captions(event.replace(b'hello', b'changed'), *args)
    assert a == b and [x!=y for x,y in zip(old,new)] == [True,True,False]

def test_static_pixels(tmp_path):
    from tests.test_export_reliability_real import fixture_project
    from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
    from PySide6.QtGui import QFontDatabase
    app = QApplication.instance() or QApplication([])
    font = Path(__file__).resolve().parents[1]/'assets/fonts/SourceHanSansSC-Medium.otf'
    assert QFontDatabase.addApplicationFont(str(font)) >= 0
    project = fixture_project(tmp_path, count=6, duration=6)
    def export(name, text):
        project.cues[2].text = text
        settings = RenderSettings(encoder='libx264', fps=30, audio_codec='aac', quality=18,
                                  width=320, height=180, incremental=True)
        request = _StudioExportRequest(project, tmp_path/(name+'.mp4'), settings, 0., 6., 6.,
                                       'full', False, True, 1, str(tmp_path/'gradient'), 'libx264')
        job = request.build()
        assert request.advanced and request.static_captions
        if name=='reference':
            job.export_context['output_collection_id']='static_full'
        def advanced(ffmpeg, pending, **kwargs):
            return AdvancedRendererBackend().render(request.project,ffmpeg,pending,**kwargs)
        render_studio_job(ffmpeg_tool(), job, advanced, advanced=True)
        print('stills',name,job.completion_metadata.get('caption_assets'),job.completion_metadata.get('delta'))
        return job.completion_metadata['delta']['encoded']
    assert len(export('old','一')) == 3
    assert export('new','二') == [(60,120)]
    assert len(export('reference','二')) == 3
    assert decoded(tmp_path/'new.mp4') == decoded(tmp_path/'reference.mp4')

def test_mapping_mix_and_source(tmp_path):
    import os
    import pytest
    from twobyteasr.exports.parallel_video_export import SourceChanged
    app = QApplication.instance() or QApplication([])
    path, media = sample(tmp_path)
    def task(name):
        return make_job(path, tmp_path/(name+'.mp4'), 'A')
    original = task('ordinary')
    original.settings.incremental = False
    assert not render(original)
    assert render(task('base')) == [0,1,2]
    full, full_audio, full_time = decoded(tmp_path/'ordinary.mp4')
    frames, sound, total = decoded(tmp_path/'base.mp4')
    print('ordinary comparison', sum(x != y for x,y in zip(full,frames)), 'pixel hash differences',
          len(full_audio), len(sound), 'audio blocks')
    assert [x[0] for x in frames] == [x[0] for x in full] and full_time == total
    mixed = task('mix')
    mixed.video_graph['audio_mix'][0]['gain_db'] = -12
    assert render(mixed) == []
    actual, quiet, _ = decoded(tmp_path/'mix.mp4')
    assert actual == frames and quiet != sound
    shifted = task('shift')
    shifted.start_seconds = 1.
    shifted.duration_seconds = 5.
    assert render(shifted) == [0,1,2]
    assert shifted.completion_metadata['delta']['reason'] == '时间映射变更'
    assert len(decoded(tmp_path/'shift.mp4')[0]) == 150
    def mutate():
        stat = media.stat()
        with media.open('ab') as stream:
            stream.write(bytes.fromhex('0000000866726565'))
        os.utime(media, ns=(stat.st_atime_ns,stat.st_mtime_ns))
    mutate()
    changed = task('changed')
    assert render(changed) == [0,1,2]
    assert changed.completion_metadata['delta']['reason'] == '来源或工具变更'
    protected = task('protected')
    protected.overwrite_existing = True
    output = Path(protected.output_path)
    output.write_bytes(b'keep')
    with pytest.raises(SourceChanged):
        render_studio_job(ffmpeg_tool(), protected, run_render_job,
                          trace=lambda k,v: mutate() if k=='parallel_final_mux_command' else None)
    assert output.read_bytes() == b'keep'

def test_nvenc_and_tail(tmp_path):
    from fractions import Fraction
    app = QApplication.instance() or QApplication([])
    path, media = sample(tmp_path)
    def export(name, text):
        pending = make_job(path, tmp_path/(name+'.mp4'), text)
        pending.settings.encoder = 'h264_nvenc'
        pending.settings.quality_mode = 'cq'
        pending.settings.preset = 'p4'
        pending.duration_seconds = 5.5
        if name == 'full':
            pending.export_context['output_collection_id']='nv-full'
        return render(pending)
    assert export('cold','One') == [0,1,2]
    assert export('edit','Two') == [1]
    assert export('full','Two') == [0,1,2]
    result = decoded(tmp_path/'edit.mp4')
    assert result == decoded(tmp_path/'full.mp4')
    assert [p for p,_ in result[0]] == [Fraction(i,30) for i in range(165)]
    assert result[2]==5500000

def test_transition(tmp_path):
    from twobyteasr.projects.studio_project import VideoClip, save_project
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract
    from twobyteasr.timeline.studio_transitions import set_transition
    app = QApplication.instance() or QApplication([])
    path, media = sample(tmp_path)
    p = load_project(path)
    asset = p.media_pool[0]
    asset.offline = False
    asset.video_metadata = dict(asset.video_metadata or {}, width=320, height=180, has_video=True, fps=30)
    p.video_tracks[0].clips = [VideoClip('a',asset.asset_id,0,3000,0,3000),
                               VideoClip('b',asset.asset_id,3000,6000,3000,6000)]
    p.video_tracks[0].locked = False
    sequence_of(p).video_track_locked = False
    sync_linked_av_contract(p)
    set_transition(p,'video',p.video_tracks[0].id,'a','b',duration_ms=800,look=dict(id='push',direction='left'))
    save_project(p, path)
    def seam(name, text):
        job = make_job(path,tmp_path/(name+'.mp4'),text)
        print('seam', job.video_graph['clip_transitions'])
        job.settings.gop = 45
        return job
    assert render(seam('first','A')) == [0,1,2]
    edited = seam('second','B')
    assert render(edited) == [1]
    assert edited.completion_metadata['delta']['encoded'] == [(45,135)]
    cold = seam('full','B')
    cold.export_context['output_collection_id']='transition-full'
    assert render(cold) == [0,1,2]
    assert decoded(tmp_path/'second.mp4') == decoded(tmp_path/'full.mp4')
