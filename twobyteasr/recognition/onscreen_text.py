"""On-screen text (花字) from the picture-text scan: items with where and when, and a subtitle track.

2026-12-09 (user): 画面文字识别升级——框选 ROI、跳过底部主字幕带、从播放头试跑 1 分钟，
自动生成带坐标的独立花字轨与「背景中位色底板遮盖」. The scan (``visual_context.scan_region``
with a region and a skipped band) gives frames whose lines carry boxes; ``collect`` joins the same
text at about the same place over consecutive frames into one item, ``plan_track`` turns the items
into an import plan for a new subtitle track (``ImportSubtitlesCommand``: one undo step, no new
project fields). Each cue sits on its box: ``transform`` position and centre alignment, locked the
way imported ASS placement is, and a font size from the box height. With a plate the cue records
the median colour of the picture just around the words (``transform['onscreen_text']``) and the
ASS compiler draws a rectangle of the original box's size in that colour under the cue
(``ass_compiler.onscreen_plate_text``): the caption background box would only cover the cue's own
text, so a shorter translation would leave the original words showing.

No Qt here; the Studio dialog is ``studio/onscreen_text_ui.py``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re
import uuid

from PIL import Image, ImageDraw, ImageStat

from .visual_ocr import normalized

DEFAULT_SKIP = .2
TRACK_ROLE = 'onscreen_text'
PLATE_MODES = ('median', 'none')
MIN_CONFIDENCE = .5
TRIAL_MS = 60_000
TRIAL_STEP_MS = 1000


@dataclass
class OnscreenItem:
    text: str
    start_ms: int
    end_ms: int
    box: tuple[float, float, float, float]
    frame_ms: int
    thumbnail: str = ''
    confidence: float | None = None
    source_path: str = ''
    source_ms: int = 0
    seen: int = 1
    boxes: list = field(default_factory=list)

    def at(self, ms):
        return self.start_ms <= ms < self.end_ms


def subtitle_band(project):
    """How much of the bottom of the picture the main subtitles use, as a fraction (0.1 – 0.4).

    From the default style when it sits in the bottom row: its bottom margin plus two lines and a
    half of its font size; otherwise ``DEFAULT_SKIP``.
    """
    try:
        style = next((item for item in project.styles if item.id == 'default'), None) or project.styles[0]
        height = float(project.render_settings.get('play_res_y', 1080) or 1080)
        if int(style.alignment) not in (1, 2, 3):
            return DEFAULT_SKIP
        bottom = float(style.margin_v)
        if style.position_y is not None:
            bottom = height - float(style.position_y)
        band = (bottom + float(style.font_size)*2.5) / height
        return round(max(.1, min(.4, band)), 3)
    except (AttributeError, IndexError, TypeError, ValueError, ZeroDivisionError):
        return DEFAULT_SKIP


def overlap(a, b):
    """Intersection over union of two (x, y, w, h) boxes."""
    left, top = max(a[0], b[0]), max(a[1], b[1])
    right, bottom = min(a[0]+a[2], b[0]+b[2]), min(a[1]+a[3], b[1]+b[3])
    if right <= left or bottom <= top:
        return 0.
    shared = (right-left)*(bottom-top)
    return shared / (a[2]*a[3] + b[2]*b[3] - shared)


def _same_text(a, b):
    """Equal after normalising, or nearly: OCR misreads a letter now and then (「第一关」/「第一闗」)."""
    a, b = normalized(a), normalized(b)
    if a == b:
        return True
    if min(len(a), len(b)) < 3:
        return False
    if len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= max(1, len(a)//5):
        return True
    return SequenceMatcher(None, a, b).ratio() >= .8


_CJK = '぀-ヿ㐀-鿿＀-￯'      # kana, CJK ideographs, full-width forms
_CJK_GAP = re.compile(rf'(?<=[{_CJK}])\s+(?=[{_CJK}])')


def tidy(text):
    """Windows OCR's Chinese and Japanese engines put a space between every character: 「第 一 关」."""
    return _CJK_GAP.sub('', ' '.join(str(text).split()))


def _covered(small, large):
    """How much of ``small``'s area lies inside ``large``."""
    left, top = max(small[0], large[0]), max(small[1], large[1])
    right, bottom = min(small[0]+small[2], large[0]+large[2]), min(small[1]+small[3], large[1]+large[3])
    if right <= left or bottom <= top or small[2]*small[3] <= 0:
        return 0.
    return (right-left)*(bottom-top) / (small[2]*small[3])


def frame_lines(lines, min_confidence=MIN_CONFIDENCE):
    """A frame's usable lines, one per place: with several engines (Windows OCR reads with one per
    language) the same words come twice, 「LEVEL ONE」 and 「LEVEL ONE 第一关」; the longer read wins."""
    usable = []
    for line in lines:
        box = getattr(line, 'box', None)
        text = tidy(line.text)
        if box is None or not normalized(text):
            continue
        if line.confidence is not None and line.confidence < min_confidence:
            continue
        usable.append((text, line.confidence, tuple(box)))
    usable.sort(key=lambda row: -len(normalized(row[0])))
    kept = []
    for text, confidence, box in usable:
        key = normalized(text)
        if any(key in normalized(other) and _covered(box, other_box) >= .6 for other, _c, other_box in kept):
            continue
        kept.append((text, confidence, box))
    return kept


def collect(frames, step_ms, *, min_confidence=MIN_CONFIDENCE):
    """Items from frames (``time_ms``, ``last_ms``, ``thumbnail``, ``lines`` with boxes), in order of start.

    A line joins an item still on screen (seen within 1.6 steps) when the text is the same or
    nearly so (OCR reads a letter differently now and then) and the boxes overlap by a third; the
    item then ends a step after the last frame it was seen in. Lines without a box, empty after
    normalising, or below ``min_confidence`` are left out.
    """
    items, open_items = [], []
    for frame in sorted(frames, key=lambda row: row.time_ms):
        span = getattr(frame, 'span', None)
        still = [item for item in open_items if frame.time_ms - item.end_ms <= step_ms*.6]
        for text, confidence, box in frame_lines(frame.lines, min_confidence):
            match = next((item for item in still if _same_text(item.text, text) and overlap(item.box, box) >= .33), None)
            end = frame.last_ms + step_ms
            if match is not None:
                match.end_ms = max(match.end_ms, end)
                match.seen += 1
                match.boxes.append(box)
                if confidence is not None and (match.confidence is None or confidence > match.confidence):
                    match.text, match.confidence = text, confidence
                continue
            item = OnscreenItem(text, frame.time_ms, end, tuple(box), frame.time_ms, frame.thumbnail,
                                confidence, getattr(span, 'path', ''),
                                span.source_time(frame.time_ms) if span is not None else frame.time_ms, 1, [box])
            items.append(item)
            still.append(item)
        open_items = still
    for item in items:
        # The box an item is drawn at is the median of where it was seen: one odd read does not move it.
        if len(item.boxes) > 2:
            item.box = tuple(sorted(values)[len(values)//2] for values in zip(*item.boxes))
    return sorted(items, key=lambda item: (item.start_ms, item.box[1], item.box[0]))


def active(items, ms):
    return [item for item in items if item.at(ms)]


def _hex(rgb):
    return '#%02X%02X%02X' % tuple(max(0, min(255, round(value))) for value in rgb[:3])


def plate_color(picture, box):
    """The median colour of the picture in a ring just outside ``box`` (fractions), as '#RRGGBB'.

    The ring is a quarter of the box height wide (at least 3 pixels); the text itself is left out,
    so the colour is the background the words sit on. Inside the box is used only when the ring
    falls off the picture.
    """
    with Image.open(picture) as image:
        image = image.convert('RGB')
    width, height = image.size
    left, top = box[0]*width, box[1]*height
    right, bottom = left + box[2]*width, top + box[3]*height
    pad = max(3., (bottom-top)*.25)
    outer = (max(0, round(left-pad)), max(0, round(top-pad)), min(width, round(right+pad)), min(height, round(bottom+pad)))
    inner = (round(left), round(top), round(right), round(bottom))
    mask = Image.new('L', image.size, 0)
    draw = ImageDraw.Draw(mask)
    draw.rectangle((outer[0], outer[1], outer[2]-1, outer[3]-1), fill=255)
    draw.rectangle((inner[0], inner[1], inner[2]-1, inner[3]-1), fill=0)
    if mask.getbbox() is None:
        mask = Image.new('L', image.size, 0)
        ImageDraw.Draw(mask).rectangle((inner[0], inner[1], max(inner[0], inner[2]-1), max(inner[1], inner[3]-1)), fill=255)
    return _hex(ImageStat.Stat(image, mask).median)


def ink_for(color):
    """White or near-black text, whichever reads on ``color``."""
    red, green, blue = (int(color[i:i+2], 16) for i in (1, 3, 5))
    return '#111111' if .2126*red + .7152*green + .0722*blue > 150 else '#FFFFFF'


def cue_fields(item, play_res_x, play_res_y, plate='median', plate_rgb=''):
    """(transform, appearance_override) that put a cue on the item's box."""
    x, y, w, h = item.box
    size = max(12., round(h*play_res_y*.8, 1))
    transform = dict(position_x=round((x + w/2)*play_res_x, 1), position_y=round((y + h/2)*play_res_y, 1),
                     alignment=5, position_locked=True, _canvas_transform=True,
                     onscreen_text=dict(box=[round(v, 5) for v in item.box], frame_ms=item.frame_ms,
                                        plate=plate if plate_rgb or plate == 'none' else 'none'))
    appearance = dict(font_size=size, shadow=0)
    if plate == 'median' and plate_rgb:
        # The plate itself is drawn by the ASS compiler from the box; the words go on it plainly.
        transform['onscreen_text']['plate_color'] = plate_rgb
        appearance.update(outline_width=0, primary_color=ink_for(plate_rgb))
    return transform, appearance


def plan_track(project, items, *, plate='median', name='画面文字（花字）'):
    """A ``SubtitleImportPlan`` with one new track holding a positioned cue per item."""
    from ..projects.studio_project import StudioCue, StudioSpeaker
    from ..projects.subtitle_import import SubtitleImportPlan
    if plate not in PLATE_MODES:
        raise ValueError('未知底板方式')
    if not items:
        raise ValueError('没有识别到画面文字')
    play_res_x = int(project.render_settings.get('play_res_x', 1920) or 1920)
    play_res_y = int(project.render_settings.get('play_res_y', 1080) or 1080)
    names = {speaker.name.casefold() for speaker in project.speakers}
    title, counter = name, 2
    while title.casefold() in names:
        title = f'{name}（{counter}）'
        counter += 1
    plan = SubtitleImportPlan()
    track_id = 'subtitle-onscreen-' + uuid.uuid4().hex
    instance = uuid.uuid4().hex
    plan.speakers.append(StudioSpeaker(track_id, title))
    plan.tracks[track_id] = dict(instance_id=instance, speaker='', language='', source_track='', role=TRACK_ROLE)
    plan.instances[instance] = dict(path='', filename='画面文字识别', sha256='', export_id='')
    for number, item in enumerate(items, 1):
        colour = ''
        if plate == 'median' and item.thumbnail:
            try:
                colour = plate_color(item.thumbnail, item.box)
            except OSError:
                plan.warnings.append(f'第 {number} 条：读不到画面，没有加底板')
        transform, appearance = cue_fields(item, play_res_x, play_res_y, plate, colour)
        cue = StudioCue('subtitle-cue-' + uuid.uuid4().hex, item.start_ms, max(item.end_ms, item.start_ms+200),
                        item.text, speaker_id=track_id, original_text=item.text,
                        appearance_override=appearance, transform=transform)
        cue.validate()
        plan.cues.append(cue)
        plan.cue_sources[cue.id] = dict(instance_id=instance, file_number=number, source_cue='', export_id='',
                                        role=TRACK_ROLE, association={})
    return plan
