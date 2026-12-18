"""AI chapter-bar designs draw for themselves (2026-12-15): the checker for what a model drew, the
pictures in the bar, and the request that asks for them."""
import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import chapter_progress_bar as bar
from twobyteasr.playback.chapter_bar_looks import LOOKS
from twobyteasr.studio import chapter_bar_ai as ai
from twobyteasr.studio import chapter_bar_art as art

app = QApplication.instance() or QApplication([])

TILE = "<svg viewBox='0 0 40 40'><rect width='40' height='40' fill='{0}'/><rect x='12' y='12' width='16' height='16' fill='{1}'/></svg>"
SQUARE = lambda _wide, _tall: (120, 120)
TRACK, PLAYED = TILE.format('#224466', '#335577'), TILE.format('#ff8800', '#ffee00')
HEAD = "<svg viewBox='0 0 40 40'><circle cx='20' cy='20' r='18' fill='#ffffff'/></svg>"


def a_look(**changes):
    return dict(dict(height=40, image_fit='tile', plate='none', title_mode='above', track_svg=TRACK, played_svg=PLAYED,
                     playhead_svg=HEAD, playhead_size=60), **changes)


def answer(*looks):
    return json.dumps(dict(candidates=[dict(name=f'第{index}套', note='说明', look=look)
                                       for index, look in enumerate(looks, 1)]), ensure_ascii=False)


def project(values, chapters=3):
    rows = [dict(id=str(index), start_ms=index * 10_000, end_ms=(index + 1) * 10_000, title=f'第{index}章')
            for index in range(chapters)]
    return bar.normalized(dict(values, enabled=True, chapters=rows))


def painted(setting, at=15_000):
    image = QImage(1920, 1080, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor('#808080'))
    bar.paint_on(image, setting, at)
    return image


# ---------------------------------------------------------------- what a model may draw

@pytest.mark.parametrize('inside', [
    "<script>alert(1)</script>", "<image href='http://example.com/a.png' width='9' height='9'/>",
    "<image href='file:///C:/x.png' width='9' height='9'/>", "<foreignObject><b/></foreignObject>",
    "<style>@import url(http://example.com/a.css);</style>", "<text x='1' y='9'>hi</text>"])
def test_only_shapes_survive_the_check(inside):
    document, _w, _h = art.checked(f"<svg viewBox='0 0 40 40'><rect width='40' height='40' fill='#123456' onclick='x()'/>{inside}</svg>")
    for word in ('script', 'http', 'file:', 'foreignObject', 'import', 'onclick', '<text', '<image'):
        assert word not in document.replace('http://www.w3.org/', '')
    assert QColor(art.draw(document, 40, 40).pixelColor(20, 20)).name() == '#123456'


@pytest.mark.parametrize('source', [
    '', 'not a picture', "<svg viewBox='0 0 40 40'></svg>", "<svg><rect width='9' height='9'/></svg>",
    "<svg viewBox='0 0 1e30 40'><rect width='9' height='9' fill='#fff'/></svg>",
    "<svg viewBox='0 0 40 40'><rect width='9' height='9'></svg>",
    "<svg viewBox='0 0 40 40'><g id='a'><use href='#a'/></g><use href='#a'/></svg>",
    "<svg viewBox='0 0 40 40'>" + "<rect width='9' height='9' fill='#fff'/>" * 800 + '</svg>',
    "<svg viewBox='0 0 40 40'><path d='" + 'M0 0 L9 9 ' * 2000 + "' fill='#fff'/></svg>"])
def test_unusable_drawings_are_refused(source, tmp_path):
    with pytest.raises(art.ArtError):
        art.keep(source, tmp_path, SQUARE)
    assert not list(tmp_path.glob('*.png'))


def test_repeats_cannot_multiply_into_a_hang():
    layers = "<g id='a0'><rect width='1' height='1' fill='#fff'/></g>" + ''.join(
        f"<g id='a{n}'>" + f"<use href='#a{n - 1}'/>" * 20 + '</g>' for n in range(1, 4))
    with pytest.raises(art.ArtError):
        art.checked(f"<svg viewBox='0 0 40 40'><defs>{layers}</defs><use href='#a3'/></svg>")


@pytest.mark.parametrize('colour, shown', [
    ('rgba(255, 0, 0, 1)', '#ff0000'), ('#00ff00ff', '#00ff00'), ('hsl(240, 100%, 50%)', '#0000ff'), ('gold', '#ffd700')])
def test_colours_qt_misreads_are_rewritten(colour, shown):
    document, _w, _h = art.checked(f"<svg viewBox='0 0 40 40'><rect width='40' height='40' fill='{colour}'/></svg>")
    assert art.draw(document, 40, 40).pixelColor(20, 20).name() == shown


def test_transparent_paint_leaves_a_hole():
    document, _w, _h = art.checked("<svg viewBox='0 0 40 40'><rect width='20' height='40' fill='#ffffff'/>"
                                   "<rect x='20' width='20' height='40' fill='transparent'/></svg>")
    picture = art.draw(document, 40, 40)
    assert picture.pixelColor(10, 20).alpha() == 255 and picture.pixelColor(30, 20).alpha() == 0


def test_a_kept_drawing_is_a_picture_with_its_source_beside_it(tmp_path):
    path = art.keep(TRACK, tmp_path, SQUARE)
    assert art.keep(TRACK, tmp_path, SQUARE) == path and art.is_art(path) and not art.is_art('C:/a/cat.png')
    assert QImage(path).width() == 120 and 'rect' in art.source_of(path)


# ---------------------------------------------------------------- in the bar

def test_the_drawings_show_in_the_bar_and_the_played_part_is_the_played_drawing(tmp_path):
    (_name, _note, values), = ai.parse_designs(answer(a_look()), folder=tmp_path, length=1792)
    assert all(art.is_art(values[key]) for key in ('track_image', 'played_image', 'playhead_image'))
    setting = project(values)
    assert all(setting[key] == values[key] for key in bar.IMAGE_KEYS)            # plain picture paths in the project
    image = painted(setting)
    colours = {QColor(image.pixelColor(x, y)).name() for x in range(64, 500, 3) for y in range(940, 1060, 3)}
    later = {QColor(image.pixelColor(x, y)).name() for x in range(1300, 1800, 3) for y in range(940, 1060, 3)}
    assert '#ff8800' in colours and '#224466' not in colours
    assert '#224466' in later and '#ff8800' not in later


def test_a_drawn_plate_keeps_its_ends_and_the_bar_its_place(tmp_path):
    plate = ("<svg viewBox='0 0 600 100'><rect width='600' height='100' fill='#101010'/>"
             "<rect width='20' height='100' fill='#ff00ff'/><rect x='580' width='20' height='100' fill='#ff00ff'/></svg>")
    (_n, _t, values), = ai.parse_designs(answer(a_look(plate_svg=plate)), folder=tmp_path, length=1792)
    image = painted(project(values))
    row = [x for x in range(1920) if image.pixelColor(x, 1030).name() == '#ff00ff']
    left, right = [x for x in row if x < 960], [x for x in row if x > 960]
    assert left and right and len(left) < 60 and abs(len(left) - len(right)) <= 2


def test_a_lost_drawing_falls_back_to_the_colours(tmp_path):
    values = dict(dict(LOOKS[0][2]), track_image=str(tmp_path / 'art-gone.png'), played='#ff0000', fill='solid')
    painted(project(values))                                             # draws; the missing picture is no error


def test_projects_and_looks_without_the_new_settings_are_untouched():
    for _key, _name, values in LOOKS:
        setting = project(values)
        assert setting['plate_image'] == '' and setting['title_outline'] == ''


def test_whole_tiles_per_chapter_only_for_drawings(tmp_path):
    path = art.keep(TRACK, tmp_path, SQUARE)
    mine = tmp_path / 'mine.png'
    QImage(path).save(str(mine))
    base = dict(LOOKS[0][2], height=40, image_fit='tile', gap=10, plate='none', playhead='none')
    drawn, own = (painted(project(dict(base, track_image=str(one), played_image=str(one))), 1) for one in (path, mine))
    assert drawn != own


# ---------------------------------------------------------------- the request

class Model:
    """Answers in turn; an exception in the list is raised."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def complete(self, messages, **options):
        self.calls.append(dict(options, payload=json.loads(messages[1]['content']), system=messages[0]['content']))
        found = self.answers.pop(0)
        if isinstance(found, tuple):
            options['on_stream_event']('delta', found[0])
            raise found[1]
        if isinstance(found, Exception):
            raise found
        options['on_stream_event']('public_reasoning', 'hm')
        options['on_stream_event']('delta', found)
        return found


class Refused(Exception):
    def __init__(self, category):
        super().__init__(category)
        self.category = category


def design(model, tmp_path, words='泰拉瑞亚风格', current=None, **options):
    return ai.design_looks(words, current, provider=model, folder=tmp_path, **options)


def test_the_chosen_effort_is_sent_with_room_to_think(tmp_path):
    model, heard = Model(answer(a_look(), a_look(height=30))), []
    found = design(model, tmp_path, effort='max', notes='像素方块', progress=lambda *step: heard.append(step))
    call = model.calls[0]
    assert len(found) == 2 and call['enable_thinking'] == 'max' and call['reasoning_user_override'] is True
    assert call['max_tokens'] >= 40_000 and call['timeout'][1] >= 600
    assert call['payload']['主题资料'] == '像素方块' and heard[0] == ('thinking', 0) and heard[-1][0] == 'drawing'


def test_the_effort_is_high_when_nothing_was_chosen(tmp_path, monkeypatch):
    from twobyteasr.caption_design import design_effort
    monkeypatch.setattr(design_effort, 'current', lambda scope: {'chapter': 'high'}[scope])
    model = Model(answer(a_look()))
    design(model, tmp_path)
    assert model.calls[0]['enable_thinking'] == 'high'


def test_a_long_description_arrives_whole(tmp_path):
    model = Model(answer(a_look()))
    design(model, tmp_path, words='草地' * 400, effort='high')
    assert len(model.calls[0]['payload']['description']) == 800


def test_the_ready_made_looks_are_neither_shown_to_the_model_nor_returned(tmp_path):
    model = Model(answer(a_look()))
    design(model, tmp_path, current=dict(LOOKS[3][2]), effort='high')
    assert '现在的样子' not in model.calls[0]['payload']
    assert not [name for _key, name, _values in LOOKS if f'：{name}' in model.calls[0]['system']]
    own = Model(answer(a_look()))
    design(own, tmp_path, current=dict(LOOKS[3][2], played='#123123', height=33), effort='high')
    assert '现在的样子' in own.calls[0]['payload']
    # an answer that only turns the ready-made knobs is no design: told why, asked once more, then an error
    plain = dict(LOOKS[2][2])
    twice = Model(answer(plain), answer(a_look()))
    assert len(design(twice, tmp_path, effort='high')) == 1 and twice.calls[1]['payload']['上一次的回答不能用']
    never = Model(answer(plain), answer(plain))
    with pytest.raises(ai.LookDesignError, match='没有画出'):
        design(never, tmp_path, effort='high')
    assert len(never.calls) == 2


def test_an_endpoint_with_less_output_is_asked_for_less(tmp_path):
    model = Model(Refused('output_budget_unsupported'), answer(a_look()))
    assert design(model, tmp_path, effort='high')
    assert [call['max_tokens'] for call in model.calls] == list(ai.OUTPUT_TOKENS[:2])
    refused = Model(Refused('authentication'))
    with pytest.raises(Refused):
        design(refused, tmp_path, effort='high')
    assert len(refused.calls) == 1


def test_the_apps_own_budget_lets_the_first_request_out(tmp_path):
    """96 000 was refused here before it was ever sent, and the step down was the size that had run out."""
    from twobyteasr.providers.provider_input_budget import prepare_input

    class Checked(Model):
        def complete(self, messages, **options):
            prepare_input(messages, schema=options['json_schema'], max_tokens=options['max_tokens'],
                          operation=options['operation_kind'], scope=options['input_scope'])
            return super().complete(messages, **options)
    model = Checked(answer(a_look()))
    design(model, tmp_path, words='水墨山水古风' * 300, effort='high', notes='远山' * 2000, titles=['很长的章节标题'] * 30)
    assert [call['max_tokens'] for call in model.calls] == [96_000]


def test_finished_looks_survive_a_cut_answer(tmp_path):
    whole = answer(a_look(), a_look(height=30))
    cut = whole[:whole.rindex('"playhead_svg"')]
    found = design(Model((cut, Refused('structured_output_truncated'))), tmp_path, effort='high')
    assert [name for name, _note, _values in found] == ['第1套']
    nothing = Model((whole[:300], Refused('structured_output_truncated')))
    with pytest.raises(ai.LookDesignError, match='长度上限'):
        design(nothing, tmp_path, effort='high')
