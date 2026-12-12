"""Lottie samples on a small project, and pictures of them: ours, and ThorVG's for comparison.

ThorVG (a Lottie player of its own, LGPL wrapper around an MIT engine) is a test tool only. It is neither a
dependency nor part of the app: ``TWOBYTEASR_THORVG`` names a folder holding the ``thorvg_python`` package
(``pip install --target <folder> thorvg-python``); without it the comparison is skipped."""
import os
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.timeline import lottie_export, lottie_import

SIZE = 480, 270
SAMPLES = Path(__file__).resolve().parent / 'fixtures/lottie'


def project(size=SIZE):
    return SubtitleProject(media=StudioMedia('', '', 0, '', width=size[0], height=size[1]), cues=[])


def imported(source, folder, *, size=SIZE, at=0, measure=None):
    """(project, plan, clip ids bottom first) with ``source`` (a path, or a parsed ``Source``) at ``at`` ms."""
    made = project(size)
    source = source if isinstance(source, lottie_import.Source) else lottie_import.load(source)
    plan = lottie_import.convert(source, size, measure)
    placed = lottie_import.place(made, plan, at, folder)
    return made, plan, [clip_id for _track, clip_id in placed]


def returned(made, clips, folder, *, fps=30, suffix='.json', measure=None):
    """The clips exported, saved, read and imported into a project of its own: (project, export, plan, clips)."""
    out = lottie_export.export(made, clips, fps, measure)
    path = lottie_export.save(out, Path(folder) / f'again{suffix}')
    again, plan, ids = imported(path, folder, size=(made.media.width, made.media.height), measure=measure)
    return again, out, plan, ids


def drawn(made, ms, size=SIZE):
    """RGB of one moment as the film export draws it."""
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.frame_export import effect_still
    from twobyteasr.exports.video_export import capture_video_graph
    QApplication.instance() or QApplication([])
    graph = capture_video_graph(made)
    graph['video_tracks'] = [dict(track, clips=[clip for clip in track['clips'] if clip['timeline_in_ms'] <= ms < clip['timeline_out_ms']])
                             for track in graph['video_tracks']]
    image = effect_still(graph, graph, {}, Fraction(ms), *size)[0].convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[
        :, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(np.int16)


def thorvg():
    """The ThorVG wrapper, or None when this machine has none."""
    folder = os.environ.get('TWOBYTEASR_THORVG')
    if folder and folder not in sys.path:
        sys.path.append(folder)
    try:
        import thorvg_python
        return thorvg_python
    except (ImportError, OSError):
        return None


def played(tvg, path, frames, size=SIZE, font=None):
    """RGB on black of some frames of a Lottie file, drawn by ThorVG (``font``: a .ttf named like the file's fName)."""
    from thorvg_python.base import Colorspace
    from thorvg_python.paint.text import Text
    engine = tvg.Engine()
    if font is not None and int(Text(engine).font_load(str(font))):
        raise RuntimeError(f'ThorVG: {font}')
    out = []
    for frame in frames:                        # an animation of its own each: frames do not depend on each other
        canvas = tvg.SwCanvas(engine)
        canvas.set_target(*size, cs=Colorspace.ARGB8888)
        animation = tvg.LottieAnimation(engine)
        picture = animation.get_picture()
        result = picture.load_data(Path(path).read_bytes(), 'lottie+json', None, True)
        if int(result):
            raise RuntimeError(f'ThorVG: {result!r}')
        picture.set_size(*size)
        animation.set_frame(float(frame))
        canvas.add(picture)
        canvas.update()
        canvas.draw(True)
        canvas.sync()
        pixels = np.frombuffer(canvas.buffer_arr, np.uint32).reshape(size[1], size[0]).copy()
        out.append(np.stack([pixels >> shift & 255 for shift in (16, 8, 0)], -1).astype(np.int16))
    return out
