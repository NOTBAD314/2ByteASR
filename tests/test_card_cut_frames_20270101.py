"""2027-01-01: the graphics card shows every cut and every caption on the same frame as the processor.

``cut_frames`` had the rule since 2026-12-26, but only the processor followed it. The card routes rounded each in their own
way, so that a film changed by a picture here and there when another route took it. Numbered pictures, cuts one millisecond
before, on and behind the edge of a frame. The planners are compared without a card; the real exports need one.
"""
from fractions import Fraction
from itertools import product
import math
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.exports import cut_frames
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess

W, H, BITS, PICTURES = 320, 180, 10, 600
CELL = W//(BITS+1)
RATES = {'29.97': Fraction(30000, 1001), '30': Fraction(30), '60': Fraction(60)}
BESIDE = list(product((-1, 0, 1), repeat=2))
SCREEN = dict(blendMode='screen')       # only the painter can draw this clip
LATE = Fraction(1, 5)


@pytest.fixture(scope='module')
def ffmpeg():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    if not ffmpeg_tool().is_file():
        pytest.skip('bundled ffmpeg required')
    yield Path(ffmpeg_tool())
    del app


@pytest.fixture(scope='module')
def card(ffmpeg):
    source = 'color=c=gray:s=320x180:r=30,format=yuv420p'
    found = run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-f', 'lavfi', '-i', source, '-frames:v', '2', '-c:v', 'h264_nvenc', '-f', 'null', '-'],
                                  purpose='look for an NVIDIA encoder', capture_output=True, timeout=30)
    if found.returncode:
        pytest.skip('no NVIDIA encoder')


@pytest.fixture(scope='module')
def film(ffmpeg, tmp_path_factory):
    """Pictures that carry their number in a row of dark and light fields. ``late``: the sound begins first."""
    folder, made = tmp_path_factory.mktemp('films'), {}

    def make(fps, late=False):
        if (fps, late) in made:
            return made[fps, late]
        if late:
            path, plain = folder/f'late-{len(made)}.mp4', make(fps)
            command = ['-itsoffset', str(float(LATE)), '-i', str(plain), '-f', 'lavfi', '-i', f'sine=sample_rate=48000:duration={float(PICTURES/fps+LATE):.3f}',
                       '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-video_track_timescale', '90000']
            data = None
        else:
            pictures = np.full((PICTURES, H, W), 90, np.uint8)
            for number, bit in product(range(PICTURES), range(BITS)):
                pictures[number, 8:56, bit*CELL:(bit+1)*CELL] = 210 if number >> bit & 1 else 40
            path, data = folder/f'plain-{len(made)}.mp4', pictures.tobytes()
            command = ['-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-', '-c:v', 'libx264', '-preset', 'ultrafast',
                       '-qp', '4', '-bf', '2', '-g', '30', '-pix_fmt', 'yuv420p', '-video_track_timescale', '90000',
                       '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709:range=tv']
        run_hidden_subprocess([str(ffmpeg), '-v', 'error', *command, str(path)], input=data, purpose='numbered film', check=True, timeout=60)
        made[fps, late] = path
        return path
    return make


def clip(name, begin, end, source, **more):
    return dict(id=name, asset_id='film', timeline_in_ms=begin, timeline_out_ms=end, source_in_ms=source, source_out_ms=source+end-begin,
                playback_rate=1, enabled=True, **more)


def cuts(fps, painted=None):
    """A clip for each way a cut can lie beside a frame: in the project and in the recording."""
    ways, edges = BESIDE + BESIDE[::-1], [0]
    for number, (moved, _) in enumerate(ways):
        edges.append(edges[-1] + 7 + number % 5)
    stored = [0] + [round(edge*1000/fps)+moved for edge, (moved, _) in zip(edges[1:], ways)]
    return [clip(f'c{number}', begin, end, round((40 + number*37 % 480)*1000/fps) + (ways[number][1] if number else 0),
                 effects=dict(SCREEN) if number == painted else {}) for number, (begin, end) in enumerate(zip(stored, stored[1:]))]


def cues(fps, frames):
    """Captions whose first and last frame are stored beside, on and behind the edge."""
    return [(round(first*1000/fps)+number % 3-1, round((first+4)*1000/fps)+number//3 % 3-1) for number, first in enumerate(range(6, frames-6, 8))]


def job_of(folder, path, fps, clips, *, encoder='h264_nvenc', start=0, milliseconds=None, late=False, captions='', context=None):
    end = clips[-1]['timeline_out_ms']
    graph = dict(width=W, height=H, fps=float(fps), duration_ms=end, audio_mix=[], clip_transitions=[],
                 media_pool=[dict(asset_id='film', canonical_source=str(path), video_metadata=dict(has_video=True, width=W, height=H, fps=float(fps)))],
                 video_tracks=[dict(id='V1', enabled=True, z_index=0, clips=clips)])
    settings = RenderSettings(encoder=encoder, preset='p4' if 'nvenc' in encoder else 'ultrafast', quality_mode='cq', quality=10, width=W, height=H,
                              fps=float(fps), audio_codec='none', container='mp4')
    return RenderJob(str(path), captions, str(folder/f'{len(list(folder.iterdir()))}.mp4'), settings, start_seconds=start/1000,
                     duration_seconds=(milliseconds or end-start)/1000, video_graph=graph, export_context=dict(dict(delivery_mode='full'), **context or {}))


def pictures_of(ffmpeg, path):
    """(numbers, which pictures have the red caption)"""
    raw = run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-i', str(path), '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                                purpose='read exported pictures', capture_output=True, check=True, timeout=60).stdout
    shown = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3).astype(int)
    fields = np.stack([shown[:, 20:44, bit*CELL+6:(bit+1)*CELL-6].mean((1, 2, 3)) for bit in range(BITS)], 1)
    red = (shown[:, 100:, :, 0]-shown[:, 100:, :, 1] > 60).sum((1, 2)) > 20
    return ((fields > 125) << np.arange(BITS)).sum(1).tolist(), red.tolist()


@pytest.fixture
def export(ffmpeg, tmp_path):
    def run(path, fps, clips, captions=(), **more):
        if not captions:
            job = job_of(tmp_path, path, fps, clips, **more)
            run_render_job(ffmpeg, job)
        else:
            from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
            from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
            from twobyteasr.rendering.ass_compiler import compile_ass
            red = dict(type='linear-gradient', angle=0, stops=[dict(position=0, color='#FFFF0000'), dict(position=1, color='#FFFF0000')])
            project = SubtitleProject(media=StudioMedia(str(path), duration_ms=10000, width=W, height=H), styles=[SubtitleStyle('drawn', 'D', font_size=300, font_weight=700)],
                                      cues=[StudioCue(f'q{number}', begin, end, 'III', style_id='drawn') for number, (begin, end) in enumerate(captions)])
            project.style_recipes['drawn'] = dict(name='D', engine='remotion', motion=dict(mode='none'), colors=dict(fill=red))
            project.validate()
            text = tmp_path/'captions.ass'
            text.write_text(compile_ass(project), 'utf-8-sig')
            job = job_of(tmp_path, path, fps, clips, captions=str(text), **more)
            AdvancedRendererBackend().render(project, ffmpeg, job)
        return (*pictures_of(ffmpeg, job.output_path), job)
    return run


def rule(clips, fps, *, delay=0, start=0, count=None):
    """What the output shows, said once more without the code of a route."""
    metadata = dict(canonical_source='film.mp4', video_metadata=dict(fps=float(fps)))
    start = cut_frames.on_grid(Fraction(start, 1000), fps)
    shown = []
    for index in range(count or cut_frames.frame_count(Fraction(clips[-1]['timeline_out_ms'], 1000)-start, fps)):
        row, = [row for row in clips if row['timeline_in_ms'] <= (start+index/fps)*1000+Fraction(1, 2) < row['timeline_out_ms']]
        at, ahead = cut_frames.snapped_source(row, metadata, start+index/fps, fps, 1)
        shown.append(max(0, math.floor((at+ahead-delay)*fps)))
    return shown


# The planners. Each returns the number of the picture for every output frame.

def by_static_captions(ffmpeg, job):
    from twobyteasr.exports.static_caption_clock import windows
    fps = Fraction(str(job.settings.fps)).limit_denominator(100100)
    job.direct_video_graph = job.video_graph
    return [min(cut.source+max(0, index-cut.first-cut.lead), len(cut.grid.ticks)-1) for cut in windows(job, ffmpeg, fps) for index in range(cut.first, cut.last)]


def by_cuts(ffmpeg, job):
    from twobyteasr.exports.native_frame_windows import candidate
    fps = Fraction(str(job.settings.fps)).limit_denominator(100100)
    job.direct_video_graph = job.video_graph
    shown, start = [], Fraction(str(job.start_seconds))
    for (first, last), (kind, _, spec) in candidate(job, job.video_graph, ffmpeg)['windows'].items():
        assert kind == 'native' and first == len(shown)
        opens = math.floor((start+first/fps+spec['offset']+spec['ahead']-spec['video_delay'])*fps)
        shown += range(opens, opens+last-first)
    return shown


def by_painted_mix(ffmpeg, job):
    from twobyteasr.exports.static_caption_raster import _indexed_windows
    from twobyteasr.exports.video_export import _composition_plan
    plan = _composition_plan(ffmpeg, job)
    return [cut.media.pts.index((cut.stamp(index)+cut.media.origin)/cut.media.time_base)
            for cut in _indexed_windows(plan, job.video_graph, (W, H), Fraction(str(plan['fps']))) for index in range(cut.first, cut.last)]


@pytest.fixture
def no_device(monkeypatch):
    """The planners do not depend on this computer's graphics devices."""
    monkeypatch.setattr('twobyteasr.exports.gpu_vulkan_device.vulkan_index', lambda ffmpeg: 0)


@pytest.mark.parametrize('planner', [by_static_captions, by_cuts, by_painted_mix])
@pytest.mark.parametrize('name', RATES)
def test_the_card_plans_the_pictures_the_processor_shows(ffmpeg, film, export, tmp_path, no_device, name, planner):
    fps = RATES[name]
    clips = cuts(fps)
    shown, _, _ = export(film(fps), fps, clips, encoder='libx264')
    assert shown == rule(clips, fps)
    assert planner(ffmpeg, job_of(tmp_path, film(fps), fps, clips)) == shown


@pytest.mark.parametrize('name,frame', [('30', 46), ('60', 47), ('29.97', 47)])
def test_a_range_that_starts_on_a_frame_stored_a_little_early_starts_with_it(ffmpeg, film, export, tmp_path, no_device, name, frame):
    fps = RATES[name]
    whole = [clip('c', 0, 10000, 0, effects={})]
    start = round(frame*1000/fps)
    assert start < frame*1000/fps       # rounded down: frame 46 at 30 fps starts at 1533.333 ms
    shown, _, _ = export(film(fps), fps, whole, encoder='libx264', start=start, milliseconds=500)
    assert shown == list(range(frame, frame+len(shown))) and len(shown) == cut_frames.frame_count(.5, fps)
    assert by_static_captions(ffmpeg, job_of(tmp_path, film(fps), fps, whole, start=start, milliseconds=500)) == shown


def slices():
    """One take at 60 fps, whose source starts a third of a millisecond early and whose place a third late, in five slices."""
    opening, take, edges = clip('a', 0, 67, 0, effects={}), 6017-67, [67, 100, 150, 217, 283, 500]
    return [opening, *(clip(f's{number}', begin, end, begin+take, effects={}) for number, (begin, end) in enumerate(zip(edges, edges[1:])))]


@pytest.mark.parametrize('planner', [by_static_captions, by_cuts, by_painted_mix])
def test_a_razor_cut_that_takes_nothing_away_shows_no_picture_twice(ffmpeg, film, export, tmp_path, no_device, planner):
    clips = slices()
    shown, _, _ = export(film(Fraction(60)), Fraction(60), clips, encoder='libx264')
    assert shown == [*range(4), *range(361, 361+26)]
    assert planner(ffmpeg, job_of(tmp_path, film(Fraction(60)), Fraction(60), clips)) == shown


def test_only_slices_of_one_take_share_a_clock():
    rows = [clip('a', 0, 100, 500), clip('b', 100, 200, 600), clip('c', 200, 300, 700), clip('d', 300, 400, 801), clip('e', 401, 500, 902),
            dict(clip('f', 500, 600, 1001), asset_id='other'), dict(clip('g', 600, 700, 1101), playback_rate=2)]
    assert [row.get('take') for row in cut_frames.in_slices(rows)] == [None, [0, 500], [0, 500], None, None, None, None]
    assert cut_frames.in_slices(cut_frames.in_slices(rows)[1:])[0]['take'] == [0, 500]      # the beginning may be outside the range


@pytest.mark.parametrize('name', RATES)
def test_captions_are_counted_like_cuts(name):
    from twobyteasr.exports.static_caption_stream import frame_spans
    fps = RATES[name]
    for first, before, after, start in product((6, 31, 100), (-1, 0, 1), (-1, 0, 1), (0, round(46*1000/fps))):
        begin, end = round(first*1000/fps)+before, round((first+5)*1000/fps)+after
        wanted = [index for index in range(200) if begin <= (cut_frames.on_grid(Fraction(start, 1000), fps)+index/fps)*1000+Fraction(1, 2) < end]
        spans = list(frame_spans([dict(startMs=begin-start, endMs=end-start)], fps, Fraction(200)/fps, origin=Fraction(start, 1000)))
        assert [index for a, b, _ in spans for index in range(a, b)] == wanted


def test_a_mask_starts_and_ends_with_its_cut():
    from dataclasses import replace
    from twobyteasr.exports.export_filtergraph import _DEFAULTS
    from twobyteasr.exports.gpu_effect_shader import clean_runs
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    # Frames 302 and 605 at 30 fps start at 10066.667 and 20166.667 ms and are stored a third of a millisecond later.
    mask = replace(ObjectMask.new(10067, Shape.box('ellipse', (.2, .2, .7, .8)), 20167), use='grade')
    spec = dict(masks=[mask.to_dict()], effects={}, transform=dict(_DEFAULTS), width=W, height=H)
    assert clean_runs(spec, Fraction(0), Fraction(30), 900) == [(0, 302, False), (302, 605, True), (605, 900, False)]


@pytest.mark.parametrize('route', ['cuts', 'late', 'captions', 'late captions', 'painted mix', 'three lanes'])
@pytest.mark.parametrize('name', RATES)
def test_the_card_exports_what_the_processor_exports(card, film, export, name, route):
    fps = RATES[name]
    late, painted = 'late' in route, 4 if route in ('painted mix', 'three lanes') else None
    clips = cuts(fps, painted)
    path = film(fps, late)
    wanted = rule(clips, fps, delay=LATE if late else 0)
    captions = cues(fps, len(wanted)) if route not in ('cuts', 'late') else ()
    captions = captions if painted else captions[:12]
    processor = export(path, fps, clips, captions, encoder='libx264')
    shown = export(path, fps, clips, captions, context=dict(parallel_segments=3) if route == 'three lanes' else None)
    assert shown[0] == processor[0] == wanted
    assert shown[1] == processor[1] == [any(a <= index/fps*1000+Fraction(1, 2) < b for a, b in captions) for index in range(len(wanted))]
    if captions:
        assert shown[2].completion_metadata['caption_route']['route'] == 'card'
    if route == 'three lanes':
        assert shown[2].completion_metadata['parallel_segments'] == 3


def test_the_card_holds_the_last_picture_of_a_recording_that_ends_a_frame_too_early(card, film, export):
    fps = RATES['30']
    # The gap of 30 ms is shorter than a frame: the second clip starts early and needs one picture more than the film has.
    clips = [clip('a', 0, 800, 1000, effects={}), clip('b', 830, 1530, 19300, effects={})]
    processor, shown = (export(film(fps), fps, clips, encoder=encoder)[0] for encoder in ('libx264', 'h264_nvenc'))
    assert shown == processor == [*range(30, 54), *range(579, 600), 599]


def masked(name, moved, beside):
    """(clip, where it begins, where a range inside it begins): keyframes and masks have a card route of their own, for one clip.

    The lower half turns red from picture 33 to picture 41 of the recording. ``moved``: how far the cut is stored from the edge
    of its frame; ``beside``: the same for the first and the last frame of the mask."""
    from dataclasses import replace
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    fps = RATES[name]
    opens, closes = (round(number*1000/fps)+by for number, by in zip((33, 41), beside))
    mask = replace(ObjectMask.new(opens, Shape.box('ellipse', (.2, .6, .8, .98)), closes), use='replace', replacement_color='#ff0000')
    begin, source = round(10*1000/fps)+moved, round(16*1000/fps) + {-1: 1, 0: -1, 1: 0}[moved]
    return clip('only', begin, begin+2500, source, effects=dict(object_masks=[mask.to_dict()])), begin, round(23*1000/fps)


@pytest.mark.parametrize('moved', [-1, 0, 1])
@pytest.mark.parametrize('name', RATES)
def test_a_masked_clip_is_planned_like_a_cut(ffmpeg, film, tmp_path, name, moved):
    from twobyteasr.exports import cuda_effect_route as route
    fps, path = RATES[name], film(RATES[name])
    for beside, inside, short in product(BESIDE, (False, True), (False, True)):
        whole, begin, within = masked(name, moved, beside)
        begin, length = within if inside else begin, round(20*1000/fps)+moved if short else 1000
        job = job_of(tmp_path, path, fps, [whole], start=begin, milliseconds=length)
        spec = route.eligible(job, job.video_graph, ffmpeg)
        count = cut_frames.frame_count(Fraction(length, 1000), fps)
        assert spec['count'] == count
        assert [math.floor(route.picture_at(spec, index)*fps) for index in range(count)] == rule([whole], fps, start=begin, count=count)
        shown, _ = cut_frames.snapped_source(whole, job.video_graph['media_pool'][0], cut_frames.on_grid(Fraction(begin, 1000), fps), fps, 1)
        mask = whole['effects']['object_masks'][0]
        assert [mask['start_ms'] <= route.frame_pose(spec, index)[2]*1000 < mask['end_ms'] for index in range(count)] == [
            mask['start_ms'] <= (shown+index/fps)*1000+Fraction(1, 2) < mask['end_ms'] for index in range(count)]


def test_a_range_whose_last_frame_lies_behind_the_clip_is_left_to_the_processor(ffmpeg, film, tmp_path):
    from twobyteasr.exports import cuda_effect_route as route
    # Frame 46 at 30 fps is stored a third of a millisecond early: 334 ms from there are counted as eleven frames, but the clip ends with the tenth.
    whole = dict(masked('30', 0, (0, 0))[0], timeline_in_ms=0, timeline_out_ms=1533+334, source_in_ms=0, source_out_ms=1867)
    job = job_of(tmp_path, film(RATES['30']), RATES['30'], [whole], start=1533, milliseconds=334)
    with pytest.raises(route.Unsupported, match='range'):
        route.eligible(job, job.video_graph, ffmpeg)


@pytest.mark.parametrize('moved', [-1, 0, 1])
@pytest.mark.parametrize('name', RATES)
def test_a_masked_clip_shows_the_same_pictures_and_mask_on_the_card(card, film, export, monkeypatch, name, moved):
    fps, path = RATES[name], film(RATES[name])
    for beside, inside, short in (((-1, 1), False, False), ((0, 0), True, False), ((1, -1), True, True), ((1, -1), False, True)):
        whole, begin, within = masked(name, moved, beside)
        begin, length, shown = within if inside else begin, round(20*1000/fps)+moved if short else 1000, []
        for switch in ('0', '1'):
            monkeypatch.setenv('TWOBYTEASR_CUDA_EFFECTS', switch)
            shown.append(export(path, fps, [whole], start=begin, milliseconds=length))
        processor, drawn = shown
        # A film that begins with a whole frame of its recording may take the card's other route instead.
        assert drawn[2].completion_metadata.get('effects_route') == dict(route='cuda') or (moved, inside) == (1, False)
        assert 'effects_route' not in processor[2].completion_metadata and any(processor[1])
        assert drawn[:2] == processor[:2], (beside, begin, length)
