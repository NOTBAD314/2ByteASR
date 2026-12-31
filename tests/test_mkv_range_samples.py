"""A cropped Matroska cut should hold the sample already on the screen."""
from bisect import bisect_right
from fractions import Fraction
import shutil

import av
import pytest

from tests.test_precise_clock import frame_ids, make
from tests.test_precise_delivery import job_for
from twobyteasr.exports.studio_render import run_render_job


@pytest.mark.parametrize('variable', [False, True])
def test_mkv_range_uses_display_pts_at_every_speed_boundary(tmp_path, variable):
    src = tmp_path/'numbered.mkv'
    rate = Fraction(25)
    options = ('-vf', r'select=not(eq(mod(n\,5)\,2)),setsar=1,format=yuv420p',
               '-fps_mode', 'passthrough') if variable else ()
    make(src, rate, options=options)
    with av.open(str(src)) as media:
        stamps = [f.pts*f.time_base for f in media.decode(video=0)]
    numbers = frame_ids(src)
    job = job_for(src, tmp_path/'short.mp4',
                  [(src, 0, 2000), (src, 2000, 4000), (src, 4000, 6000)])
    job.settings.audio_codec = 'none'
    job.video_graph.update(duration_ms=5000, fps=25, audio_mix=[])
    _, middle, last = job.video_graph['video_tracks'][0]['clips']
    middle.update(playback_rate=2., timeline_out_ms=3000)
    last.update(timeline_in_ms=3000, timeline_out_ms=5000)
    job.start_seconds, job.duration_seconds = 1.781, 1.6
    expected = []
    for i in range(40):
        t = 1781 + 40*i
        source = t if t < 2000 else 2000 + 2*(t-2000) if t < 3000 else t+1000
        expected.append(numbers[bisect_right(stamps, Fraction(source, 1000))-1])
    result = run_render_job(shutil.which('ffmpeg'), job)
    assert frame_ids(result) == expected
