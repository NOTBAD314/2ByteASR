"""An animated layer should land on the nearest available 4:2:0 coordinate at either rate."""
import shutil
import subprocess
from dataclasses import replace

import av
import numpy as np
import pytest

from tests.test_w2e_object_mask_and_tracking import movie
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, build_render_command
from twobyteasr.exports.timeline_media import TIME_CONTRACT
from twobyteasr.timeline.object_masks import ObjectMask, Shape


@pytest.mark.parametrize('speed', [1, 2])
def test_keyed_mask_centre_tracks_authored_coordinates(movie, tmp_path, speed):
    # The input contains no green surfaces. Its 72 by 44 pixel patch has exact even edges.
    layer = replace(ObjectMask.new(0, Shape.box('rect', (.25,.25,.75,.75)), 800),
                    use='replace', replacement_color='#00ff00')
    keys = {name: [[0, .5 + 1.8 / extent, 'linear'], [800, .5 + 9.8 / extent, 'linear']]
            for name, extent in (('position_x', 144), ('position_y', 88))}
    duration = 800 // speed
    clip = dict(id='first', asset_id='a', source_in_ms=0, timeline_in_ms=0, source_out_ms=800,
                timeline_out_ms=duration, effects={'object_masks':[layer.to_dict()], 'video_keyframes':keys},
                transform={}, enabled=True, playback_rate=speed)
    graph = dict(media_time_contract=TIME_CONTRACT, width=144, height=88, duration_ms=duration, fps=10, audio_mix=[],
                 media_pool=[dict(asset_id='a', canonical_source=str(movie), video_metadata=dict(width=144,height=88))],
                 video_tracks=[dict(id='v',clips=[clip])])
    settings = RenderSettings(encoder='libx264', preset='ultrafast', pixel_format='yuv420p',
                              quality=0, fps=10, audio_codec='none')
    job = RenderJob(str(movie), '', str(tmp_path/'motion.mp4'), settings,
                    direct_video_graph=graph, start_seconds=0., duration_seconds=duration/1000)
    ffmpeg = shutil.which('ffmpeg')
    assert ffmpeg
    subprocess.run(build_render_command(ffmpeg, job), check=True, capture_output=True, timeout=15,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    with av.open(job.output_path) as container:
        rgb = [v.to_ndarray(format='rgb24') for v in container.decode(video=0)]
    assert len(rgb) == 8 // speed
    for index, frame in enumerate(rgb):
        y, x = np.nonzero((frame[:, :, 1] > 198) & (frame[:, :, 0] < 42))
        assert len(y) > 2750
        target = 1.8 + index*speed
        assert abs(x.mean() + .5 - 72 - target) <= 1.05
        assert abs(y.mean() + .5 - 44 - target) <= 1.05
