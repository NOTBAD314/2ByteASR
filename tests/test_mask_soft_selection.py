"""Async outline delivery and soft SAM masks."""
from types import SimpleNamespace

import numpy as np


def test_busy_outline_delivers_only_newest_and_invalidates_paint(monkeypatch):
    from twobyteasr.studio.object_mask_ui import MaskController
    import twobyteasr.studio.object_mask_ui as ui
    jobs = []
    monkeypatch.setattr(ui.threading, 'Thread', lambda target, **kw: SimpleNamespace(start=lambda: jobs.append(target)))
    class Editor:
        _request_outlines = MaskController._request_outlines
        _accept_outlines = MaskController._accept_outlines
        _outlines_busy = False
        _contours = None
        _guide_state = 'already painted'
        def defer_paint(self): pass
    c = Editor()
    c.outlines_ready = SimpleNamespace(emit=c._accept_outlines)
    alpha = np.zeros((18, 22), np.uint8)
    alpha[3:14, 2:12] = 255
    ids = [object() for _ in range(3)]
    for i, ident in enumerate(ids):
        c._request_outlines(ident, (i,), alpha, 2, (255, 68, 96))      # feathered: a plain shape is outlined at once
    assert len(jobs) == 1
    jobs.pop()()
    assert len(jobs) == 1 and c._contours is None
    jobs.pop()()
    assert not c._outlines_busy and not jobs and c._guide_state is None
    assert c._contours[0] is ids[-1] and not c._contours[2].isEmpty() and not c._contours[3].isEmpty() and c._contours[4]


def test_guided_fringe_retained_and_floating_text_requires_positive_click():
    from twobyteasr.media.smart_object_mask import clean_model_alpha
    a = np.zeros((100, 200), np.uint8)
    a[20:90, 45:120] = 255
    a[20:90, 44] = 84
    a[12:18, 150:160] = 240
    box = (2, 3, 195, 95)
    clean = clean_model_alpha(a, [], box)
    assert clean[48, 44] == 84 and not clean[14, 155] and clean[48, 80] == 255
    assert clean_model_alpha(a, [(155, 14, True)], box)[14, 155] == 240


def test_tracking_preserves_stored_size_and_soft_alpha():
    from twobyteasr.media.smart_object_mask import _Sam2Track
    from PIL import Image
    a = np.full((4, 1200), 255, np.uint8)
    a[:, :256] = np.arange(256, dtype=np.uint8)
    reference = np.asarray(Image.fromarray(a).resize((1080, 4), Image.Resampling.BILINEAR))
    for step in (1, 3, 5):
        tracker = _Sam2Track(SimpleNamespace(resized_output=True), step)
        result = tracker.alpha((a, True), (1080, 4))
        assert result.shape == (4, 1080) and len(np.unique(result)) > 200
        np.testing.assert_array_equal(result, reference)

def test_cutout_colour_removes_halo_and_edge_styles_round_trip():
    from dataclasses import replace
    from twobyteasr.timeline.object_masks import Shape, ObjectMask, decontaminate_edge
    a = np.zeros((11, 12), np.uint8)
    a[:, 2:6] = 255
    a[:, 6] = 84
    rgb = np.full((*a.shape, 3), 240, np.uint8)
    rgb[:, 2:6] = (140, 10, 10)
    corrected = decontaminate_edge(rgb, a)
    assert corrected[5, 6, 1] < 160
    np.testing.assert_array_equal(corrected[a == 255], rgb[a == 255])
    base = ObjectMask.new(0, Shape.bitmap(a))
    assert 'edge' not in base.to_dict()
    sharp = ObjectMask.from_dict(replace(base, edge=48).to_dict())
    assert sharp.alpha(0, (12, 11))[5, 6] < 84
    assert replace(base, edge=-48).alpha(0, (12, 11))[5, 7] > 0

def test_sam_refinement_never_sends_a_hard_prior(monkeypatch):
    from contextlib import nullcontext
    from twobyteasr.media import sam2_engine, smart_object_mask as masks
    got = []
    def infer(image, points, box):
        got.append((list(points), box))
        raw = np.full(image.shape[:2], 255, np.uint8)
        for x, y, positive in points:
            if not positive:
                raw[y-1:y+2, x-1:x+2] = 0
        return raw
    monkeypatch.setattr(sam2_engine, 'shared', lambda: SimpleNamespace(segment=infer))
    monkeypatch.setattr(sam2_engine, 'lease', lambda **kw: nullcontext())
    rgb = np.zeros((24, 32, 3), np.uint8)
    box = (0, 0, 32, 24)
    clicks = [(8, 12, True), (29, 2, False)]
    for n in (1, 2):
        masks.Segmenter().segment(rgb, clicks[:n], box, prior=np.zeros(rgb.shape[:2], np.uint8))
    assert got == [(clicks[:1], box), (clicks, box)]


def test_prompt_record_round_trip_and_old_keys():
    from dataclasses import replace
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    mask = ObjectMask.new(50, Shape.box('rect', (.1,.1,.8,.9)))
    assert 'prompts' not in mask.to_dict()['keys'][0]
    key = replace(mask.keys[0], prompts=(None, ((.4, .5, 1), (.6, .8, 0))))
    import json
    result = ObjectMask.from_dict(json.loads(json.dumps(replace(mask, keys=(key,)).to_dict())))
    assert result.keys[0].prompts == key.prompts

def test_single_click_multimask_returns_highest_iou(monkeypatch):
    """Run the bundled SAM head and its configured prompt-count decision on CPU."""
    from pathlib import Path
    import pytest
    torch = pytest.importorskip('torch')
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'third_party/sam2'))
    from sam2.build_sam import _MODEL_REGISTRY
    from sam2.modeling.sam2_base import SAM2Base
    cfg = _MODEL_REGISTRY['sam2.1_hiera_b+.yaml']['base_kwargs']
    model = SimpleNamespace(**cfg)
    class Encoder:
        def __call__(self, *, points, boxes, masks):
            assert masks is None
            return None, None
        def get_dense_pe(self): return None
    def decode(**kw):
        assert kw['multimask_output'] is True
        planes = torch.tensor([1., 2., 3.]).view(1, 3, 1, 1)
        return planes, torch.tensor([[.3, .93, .5]]), torch.zeros(1, 3, 1), None
    model.sam_prompt_encoder = Encoder()
    model.sam_mask_decoder = decode
    model.sam_prompt_embed_dim = model.sam_image_embedding_size = 1
    model.image_size, model.pred_obj_scores, model.obj_ptr_proj = 4, False, lambda x:x
    prompt = dict(point_coords=torch.ones(1, 1, 2), point_labels=torch.ones(1, 1))
    multi = SAM2Base._use_multimask(model, True, prompt)
    result = SAM2Base._forward_sam_heads(model, torch.ones(1,1,1,1), prompt, multimask_output=multi)
    assert result[2].argmax() == 1 and torch.all(result[3] == 2)


def test_tracking_drops_new_text_but_keeps_two_seeded_parts():
    from twobyteasr.media.smart_object_mask import _Sam2Track
    seed = np.zeros((140, 240), np.uint8)
    seed[20:110,50:120] = 255
    seed[20:27,180:189] = 245
    frame = seed.copy()
    frame[88:93,180:188] = 240
    tracker = _Sam2Track(SimpleNamespace(resized_output=True))
    tracker.previous = seed
    output = tracker.alpha((frame,True), (240,140))
    assert output[22,185] == 245 and output[90,184] == 0

def test_refinement_that_ignores_a_negative_point_excludes_the_clicked_part():
    from twobyteasr.media.smart_object_mask import _subtract_click
    image = np.zeros((80, 120, 3), np.uint8)
    alpha = np.zeros((80, 120), np.uint8)
    alpha[10:70, 10:100] = 255
    part = np.zeros_like(alpha)
    part[10:25, 15:28] = 255
    engine = SimpleNamespace(segment=lambda *args: part)
    result = _subtract_click(image, alpha, 20, 18, [(60,40)], engine)
    assert result[18,20] == 0 and result[40,60] == 255
    # If the inverse prompt would remove the entire person, only the local
    # connected colour at the pointer is removed.
    engine.segment = lambda *args: alpha
    image[10:25,15:28] = 210
    result = _subtract_click(image, alpha, 20,18,[(60,40)],engine)
    assert result[18,20] == 0 and result[18,12] == result[40,60] == 255

def test_attached_caption_strip_requires_glyphs_and_respects_a_positive_click():
    from twobyteasr.media.smart_object_mask import _trim_text_tails
    a = np.zeros((360,640),np.uint8)
    a[62:290,280:344] = 255
    a[170:179,170:280] = 255
    rgb = np.full((360,640,3),40,np.uint8)
    np.testing.assert_array_equal(_trim_text_tails(a,rgb), a)  # unlettered accessory
    rgb[172:177,171:280:4] = 255
    clipped = _trim_text_tails(a,rgb)
    assert clipped[174,190] == 0 and clipped[174,300] == 255
    np.testing.assert_array_equal(_trim_text_tails(a,rgb,[(190,174,True)]), a)
