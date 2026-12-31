"""The edit as an AI sees it (2026-12-22): composited stills, and a short film checked frame by frame.

Both go the way of the export, so adjustment layers, transitions, effects, masks and captions are what the finished
film shows: a still is 「保存当前帧」 (``frame_export``), the film is an ordinary ranged export. Both take a detached
copy of the project (``project_snapshot.document_snapshot``) and belong in a worker.

What is told besides the picture is what an AI tends to get wrong and cannot see in single pictures: black edges
left by a zoom or a move, frames that show the one before again, how loud it is.
"""
from __future__ import annotations

import math
import shutil
import tempfile
from collections import namedtuple
from pathlib import Path

AT_ONCE = 2                     # stills drawn at the same time: each may start FFmpeg or a renderer
BLACK = 8                       # of 255: a decoded film is not exactly black where it is black
WHOLE = .99                     # the share of a row or column that has to be black
EDGE_PERCENT = .5               # a thinner black edge is the rounding of a scaled picture
EDGE_STEP = 4                   # how much brighter the picture beside it is: a dark scene gets dark slowly, a missing side does not
SMALL = 64, 36                  # frames are compared this small: noise of the encoder averages out
SAME_MEAN, SAME_MOST = .3, 5    # neighbours that differ less are one picture (measured on H.264 at quality 20)
MOVING = 1.                     # how much a picture that moves changes from frame to frame
AROUND_S = .5                   # how much film before and after a held picture tells what is usual there
NEAR = 3                        # that many changes on each side tell whether it moves there
CADENCE = .85                   # of the pictures around: held longer than this share of them is not the usual rhythm
CARD_S = .5                     # a picture held this long is told once: a card or a freeze, not a dropped frame

Still = namedtuple('Still', 'time_ms image black black_edges')


def _check(cancelled):
    if cancelled():
        raise InterruptedError('已取消')


# ---------------------------------------------------------------- stills

def stills(project, times_ms, *, width, captions, cancelled) -> list:
    """A ``Still`` for each of ``times_ms``, at most ``width`` pixels wide. ``black`` says that the picture is black
    altogether, ``black_edges`` how many percent of it each side has black ({'left': 10.0}), both without captions."""
    from concurrent.futures import ThreadPoolExecutor
    from PySide6.QtGui import QImage
    from ..system.platform_media import ffmpeg_tool
    from .export_timeline import export_project_snapshot
    from .video_export import capture_video_graph
    graph = capture_video_graph(project)
    shown = export_project_snapshot(project, check_integrity=False)     # its captions are on the timeline
    QImage(QImage())            # shiboken wraps a type on first use, which two threads must not do at once
    with tempfile.TemporaryDirectory(prefix='2byte-look-') as folder, ThreadPoolExecutor(AT_ONCE) as pool:
        def drawn(ms):
            _check(cancelled)
            return _still(shown, graph, ms, folder, width, captions, ffmpeg_tool())
        return list(pool.map(drawn, times_ms))


def _still(project, graph, ms, folder, width, captions, ffmpeg):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from . import frame_export

    def picture(subtitles):
        path = frame_export.save_project_frame(project, graph, ms, folder, 'look', subtitles=subtitles, ffmpeg=ffmpeg)['path']
        image = QImage(path)
        Path(path).unlink(missing_ok=True)
        if image.isNull():
            raise RuntimeError('这一刻的画面没有画出来')
        return image
    image = picture(False)
    black, edges = black_of(_light(image))
    if captions and any(cue.start_ms <= ms < cue.end_ms for cue in project.cues):
        image = picture(True)
    if image.width() > width:
        image = image.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
    return Still(ms, image, black, edges)


def _light(image):
    """The brightest of red, green and blue of every pixel: (h, w) uint8."""
    import numpy as np
    from PySide6.QtGui import QImage
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width()*3].reshape(image.height(), image.width(), 3).max(axis=2)


def black_of(light) -> tuple[bool, dict]:
    """Whether a picture (brightness, h × w) is black altogether, and else its black sides in percent."""
    import numpy as np
    dark = light <= BLACK
    if dark.mean() > .9995:
        return True, {}
    rows, columns = (dark.mean(axis=1) >= WHOLE, light.mean(axis=1)), (dark.mean(axis=0) >= WHOLE, light.mean(axis=0))
    sides, found = dict(left=columns, right=[line[::-1] for line in columns], top=rows, bottom=[line[::-1] for line in rows]), {}
    for side, (lines, bright) in sides.items():
        count = int(np.argmin(lines))
        share = round(100*count/len(lines), 1)
        if share >= EDGE_PERCENT and bright[count+1:count+4].mean() - bright[:count].mean() >= EDGE_STEP:
            found[side] = share
    return False, found


# ---------------------------------------------------------------- the short film

def checked_film(project, start_ms, end_ms, target, *, height, cancelled, progress) -> dict:
    """Export ``start_ms``–``end_ms`` to ``target`` (MP4, ``height`` pixels high) and say what is wrong with it.

    ``progress(percent, message)``. The answer, with times in timeline seconds: ``path``, ``frames``, ``fps``;
    ``repeated``: frames that show the one before again while the picture moves; ``longest_repeat_s``; ``black_edges`` and
    ``black``: stretches [from, to] with a black side, and black altogether; ``loudest_db`` (the loudest 0.1 s,
    K-weighted) and ``peak_db``, None without sound. ``target`` appears only when everything went well."""
    with tempfile.TemporaryDirectory(prefix='2byte-look-') as folder:
        film = _export(project, start_ms, end_ms, Path(folder), height, cancelled,
                       lambda percent: progress(percent*.8, '正在画这一段'))
        found = _pictures(film, start_ms/1000, cancelled, lambda seconds: progress(
            80+15*min(1., seconds*1000/(end_ms-start_ms)), '正在逐帧检查'))
        progress(95, '正在量声音')
        found.update(_sound(film, cancelled))
        _check(cancelled)
        shutil.move(film, target)
    return dict(path=str(target), **found)


def _export(project, start_ms, end_ms, folder, height, cancelled, progress) -> Path:
    from ..rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
    from ..rendering.ass_compiler import compile_ass
    from ..system.platform_media import ffmpeg_tool
    from ..timeline.studio_edit_sequence import sequence_of
    from ..timeline.studio_sequence_mapper import export_source_slices
    from .export_timeline import export_project_snapshot
    from .studio_render import RenderJob, RenderSettings, parse_ffmpeg_out_time_seconds, run_render_job, validate_export_config
    from .video_export import capture_video_graph
    _check(cancelled)
    graph, length = capture_video_graph(project), end_ms-start_ms
    settings = RenderSettings(width=2*round(graph['width']*height/graph['height']/2), height=height, audio_codec='aac')
    settings.validate()
    shown = export_project_snapshot(project, start_ms=start_ms, end_ms=end_ms, width=settings.width, height=height,
                                    check_integrity=False)
    captions = folder/'captions.ass'
    if shown.cues:
        captions.write_text(compile_ass(shown), encoding='utf-8-sig')
    sequence = sequence_of(project)
    job = RenderJob(project.media.path, str(captions) if shown.cues else '', str(folder/'film.mp4'), settings,
                    start_seconds=start_ms/1000, duration_seconds=length/1000,
                    edit_segments=() if sequence.is_linear_source() else tuple(export_source_slices(sequence, start_ms, length)),
                    video_graph=graph, export_project_data=shown.to_dict(), export_context=dict(parallel_segments=1))
    validate_export_config(job)

    def told(payload):
        seconds = parse_ffmpeg_out_time_seconds(payload)
        if seconds is not None:
            progress(max(0., min(100., seconds*100_000/length)))
    if project_requires_advanced(project, start_ms=start_ms, end_ms=end_ms):
        renderer = AdvancedRendererBackend()
        renderer.require_available()
        return Path(renderer.render(shown, Path(ffmpeg_tool()), job, progress=told, cancelled=cancelled))
    return Path(run_render_job(Path(ffmpeg_tool()), job, progress=told, cancelled=cancelled))


def _pictures(film, start_s, cancelled, progress) -> dict:
    """What a look at every frame of ``film`` finds; ``progress(seconds looked at)``."""
    import av
    import numpy as np
    from av.video.reformatter import VideoReformatter
    changes, edged, black, before = [], [], [], None
    whole, little = VideoReformatter(), VideoReformatter()      # each keeps what it needs from frame to frame
    with av.open(str(film)) as container:
        stream = container.streams.video[0]
        stream.thread_type = 'AUTO'
        fps = float(stream.average_rate)
        for frame in container.decode(stream):
            _check(cancelled)
            progress(len(black)/fps)
            dark, edges = black_of(whole.reformat(frame, format='gray').to_ndarray())
            black.append(dark)
            edged.append(bool(edges))
            small = little.reformat(frame, *SMALL, format='gray', interpolation='AREA').to_ndarray().astype(np.int16)
            if before is not None:
                difference = np.abs(small-before)
                mean = float(difference.mean())
                changes.append(0. if mean <= SAME_MEAN and difference.max() <= SAME_MOST else mean)
            before = small

    def at(number):
        return round(start_s+number/fps, 3)
    held = repeats(changes, fps)
    return dict(frames=len(black), fps=round(fps, 3),
                repeated=[at(first+1+number) for first, count in held for number in range(count if count < CARD_S*fps else 1)],
                longest_repeat_s=round(max((count for _first, count in held), default=0)/fps, 3),
                black_edges=[[at(first), at(first+count)] for first, count in _runs(edged)],
                black=[[at(first), at(first+count)] for first, count in _runs(black)])


def _runs(flags) -> list:
    """(first, count) of every stretch of ``flags`` that is true."""
    found, first = [], None
    for number, flag in enumerate([*flags, False]):
        if flag and first is None:
            first = number
        elif not flag and first is not None:
            found.append((first, number-first))
            first = None
    return found


def repeats(changes, fps) -> list:
    """Where a moving picture stands still: (number of the change, how many) for each stretch without one.

    ``changes[n]`` is how much frame n+1 differs from frame n, 0 when it is the same picture. A picture counts when it
    moves on both sides of the stretch and is held longer than the pictures there usually are, so a 30 fps recording
    in a 60 fps film, slow motion and a photo are not told."""
    import numpy as np
    around, found = round(AROUND_S*fps), []
    for first, count in _runs([change == 0 for change in changes]):
        sides = changes[max(0, first-around):first][::-1], changes[first+count:first+count+around]      # outwards
        if all(_moves(side) for side in sides):
            usual = np.quantile([hold for side in sides for hold in _holds(side)] or [1], CADENCE, method='higher')
            if count+1 > usual:
                found.append((first, count))
    return found


def _moves(changes) -> bool:
    """Whether the picture moves at the beginning of ``changes``."""
    nearest = sorted([change for change in changes if change][:NEAR])
    return len(nearest) == NEAR and nearest[NEAR//2] >= MOVING


def _holds(changes) -> list:
    """For how many frames each picture is shown while it moves."""
    at = [number for number, change in enumerate(changes) if change]
    return [later-earlier for earlier, later in zip(at, at[1:]) if min(changes[earlier], changes[later]) >= MOVING]


def _sound(film, cancelled) -> dict:
    """``loudest_db`` and ``peak_db`` of a film, None when nothing is heard."""
    import av
    import numpy as np
    from ..media.sound_levels import loudest
    from ..system.platform_media import ffmpeg_tool
    with av.open(str(film)) as container:
        if not container.streams.audio:
            return dict(loudest_db=None, peak_db=None)
        peak = max((float(np.abs(frame.to_ndarray()).max()) for frame in container.decode(audio=0)), default=0.)
    level, _at = loudest(film, ffmpeg=ffmpeg_tool(), cancelled=cancelled)
    return dict(loudest_db=round(level, 1) if math.isfinite(level) else None,
                peak_db=round(20*math.log10(peak), 1) if peak else None)
