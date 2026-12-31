"""An adjustment region through the real Studio page: its monitor (half the film's size) beside the export."""
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtGui import QImage

from .layer_parity import SIZE, _frame, rgb_of
from .studio_layers import add_adjustment, studio
from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
from twobyteasr.timeline.studio_media_commands import media_graph_command

HALF = SIZE[0]//2, SIZE[1]//2


def monitor(page, ms, size):
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    layers = page._multitrack_preview_layers(ms)
    for layer in layers:
        ((layer.get('transition_fx') or {}).get('catalog') or {}).pop('live', None)
    scene = VideoCompositionScene()
    scene.resize(*size)
    scene._layers, scene._composes_base = layers, True
    scene._players = {}
    for layer in layers:
        image, pts = _frame(layer)
        scene._players[layer['clip_id']] = SimpleNamespace(image=image, pts_ms=pts, generation=layer.get('generation', 1), frame_age_ms=0)
    scene._render_composition()
    picture = rgb_of(scene._rendered_frames[0]).copy()
    scene._players = {}
    scene.close()
    return picture


def film(page, ms, folder):
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.video_export import capture_video_graph
    saved = save_project_frame(page.project, capture_video_graph(page.project), ms, folder, 'look', subtitles=False)
    return rgb_of(QImage(saved['path'])).copy()


def softness(picture, plain):
    """How wide the edge is, as a part of the height, on the middle line."""
    middle = picture.shape[0]//2
    left = 1-picture[middle, :, 0]/np.maximum(1, plain[middle, :, 0])
    return ((left > .1) & (left < .9)).sum()/picture.shape[0]


@pytest.mark.parametrize('kind', ['effect', 'grade', 'old grade'])
def test_the_edge_is_as_soft_on_the_monitor_as_in_the_film(tmp_path, monkeypatch, kind):
    with studio(tmp_path, monkeypatch) as page:
        plain, small = film(page, 400, tmp_path), monitor(page, 400, HALF)
        _track, layer = add_adjustment(page)
        mask = ObjectMask('m', (Key(0, Shape.box('rect', (0, 0, .5, 1))),), use='adjust', feather=20).to_dict()
        effects = {'object_masks': [mask], **({'fxStack': [dict(id='solid_color', instance='one', enabled=True, params=dict(color='#000000', mix=1.))]}
                                              if kind == 'effect' else {'colorGradeV1': dict(version=1, exposure=-6.)})}

        def change(working):
            clip = next(c for t in working.video_tracks for c in t.clips if c.id == layer.id)
            if kind == 'old grade':
                clip.effects.pop('fxLayer'), clip.effects.update(colorAdjustmentV1=True)
            clip.effects.update(effects)
        page.undo_stack.push(media_graph_command(page.project, 'x', change))
        shown, made = softness(monitor(page, 400, HALF), small), softness(film(page, 400, tmp_path), plain)
        same = softness(monitor(page, 400, SIZE), plain)
        assert same == pytest.approx(made, abs=.01) and shown == pytest.approx(made, abs=.02)
