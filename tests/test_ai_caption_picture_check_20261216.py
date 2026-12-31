"""A finished caption is looked at before it is delivered: nothing over the words, and words that stand off (2026-12-16)."""
import base64
import copy
from io import BytesIO

import pytest

np = pytest.importorskip('numpy')
from PIL import Image, ImageDraw  # noqa: E402

from twobyteasr.caption_design import picture_check  # noqa: E402

SIZE, STEP, TOP = 60, 72, 60


def strokes(draw, index, colour, grow=0):
    """A blocky stand-in for one character: a box, a bar and a post, with counters between them."""
    x = 40+index*STEP
    for box in ((0, 0, SIZE, 12), (0, 24, SIZE, 36), (0, 48, SIZE, 60), (24, 0, 36, 60)):
        draw.rectangle((x+box[0]-grow, TOP+box[1]-grow, x+box[2]+grow, TOP+box[3]+grow), fill=colour)


class Line:
    """Three pictures of one line, as the renderer would give them."""

    def __init__(self, text='挖矿史莱姆', face='#f4e7c8', edge='#20140c', hidden=(), over=None, later=None, under=None):
        self.text, self.face, self.edge, self.hidden, self.over = text, face, edge, hidden, over
        self.under = under
        self.later = later

    def png(self, kind):
        image = Image.new('RGBA', (460, 180))
        draw = ImageDraw.Draw(image)
        if kind == 'shown' and self.under:
            self.under(draw)
        for index in range(len(self.text)):
            if kind == 'glyphs':
                strokes(draw, index, 'white')
            elif index not in self.hidden:
                if self.edge:
                    strokes(draw, index, self.edge, 5)
                strokes(draw, index, self.face)
        if kind == 'shown' and self.over:
            self.over(draw)
        stream = BytesIO()
        image.save(stream, 'PNG')
        return stream.getvalue()

    def _live_request(self, message, timeout):
        return dict(png_base64=base64.b64encode(self.png(message['keep'])).decode(),
                    characters=[dict(text=char, rect=[40+index*STEP, TOP, SIZE, SIZE]) for index, char in enumerate(self.text)])

    def read(self):
        def again():
            self.over = self.later
            return self.png('shown')
        return picture_check.read_line(self, self.png('shown'), again=again)


def board(draw):
    draw.rectangle((30, 108, 260, 140), fill='#6b4a2c')


def beam(draw):
    draw.line((30, 130, 430, 50), fill='#dff6ff', width=14)


def faults(line):
    return picture_check.problems([('样例', line.read())])


def test_a_clean_outlined_line_passes_on_every_kind_of_film():
    found = Line().read()
    assert found['covered'] == [] and found['weak'] == [] and found['missing'] == []
    assert picture_check.problems([('样例', found)]) == [] and picture_check.plain_notes([('样例', found)]) == []


def test_a_board_over_the_feet_of_the_words_names_the_characters_and_the_side():
    found = Line(over=board, later=board).read()
    assert [row['text'] for row in found['covered']] == ['挖', '矿', '史']
    assert {row['side'] for row in found['covered']} == {'下边'}
    reason, = picture_check.problems([('样例', found)])
    assert '「挖」「矿」「史」的下边' in reason and 'z-index' in reason


def test_a_light_that_only_passes_is_let_go_and_one_that_stays_is_not():
    assert Line(over=beam).read()['covered'] == []
    assert Line(over=beam, later=beam).read()['covered']


def test_brown_on_brown_goes_back_with_both_colours_and_an_outline_saves_it():
    reason, = faults(Line(face='#845E43', edge='#3F291A'))
    assert '#845E43' in reason and '#3F291A' in reason and '3:1' in reason
    assert faults(Line(face='#845E43', edge='#f6e6c0')) == []


def test_white_words_without_an_edge_are_weak_on_bright_film_only():
    found = Line(face='#ffffff', edge='').read()
    assert 'light' in [row['ground'] for row in found['weak']] and 'dark' not in [row['ground'] for row in found['weak']]
    assert found['missing'] == []


def test_words_nobody_can_see_are_named():
    found = Line(hidden=(1, 4)).read()
    assert found['missing'] == ['矿', '姆']
    assert '「矿」「姆」' in picture_check.lost([('长句', found)])[0]


def test_a_board_far_larger_than_the_words_goes_back_and_a_close_one_does_not():
    def board(left, top, right, bottom):
        return lambda draw: draw.rectangle((left, top, right, bottom), fill='#6b4a2c')
    huge, close = Line(under=board(0, 0, 459, 179)).read(), Line(under=board(20, 40, 410, 140)).read()
    assert huge['covered'] == [] and '太大' in picture_check.problems([('样例', huge)])[0]
    assert picture_check.plain_notes([('样例', huge)]) == ['衬着字的底板偏大，会挡住较多画面']
    assert picture_check.problems([('样例', close)]) == []


def test_a_pattern_that_eats_the_strokes_goes_back():
    def beads(draw):
        for x in range(40, 400, 6):
            draw.line((x, TOP, x, TOP+SIZE), fill='#20140c', width=3)
    found = Line(over=beads, later=beads).read()
    assert found['shredded'] >= picture_check.SHREDDED > Line().read()['shredded']
    assert any('纹理把笔画打碎了' in reason for reason in picture_check.problems([('样例', found)]))
    assert '字面花纹太碎，缩小后可能认不出字' in picture_check.plain_notes([('样例', found)])


def test_the_version_with_fewer_faults_weighs_less():
    clean, over = [('样例', Line().read())], [('样例', Line(over=board, later=board).read())]
    faint = [('样例', Line(face='#845E43', edge='#3F291A').read())]
    gone = [('样例', Line(hidden=(1,)).read())]
    assert picture_check.weight(clean) < picture_check.weight(faint) < picture_check.weight(over) < picture_check.weight(gone)


# ---------------------------------------------------------------- one return, the better one kept
def produced(tmp_path, pictures, *, answers=None, repairs=2):
    """One candidate whose first, second … rendering measures as ``pictures`` says."""
    from types import SimpleNamespace
    from tests.test_authored_generation import Client, fixture
    from twobyteasr.caption_design.authored_generation import generate_staged
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    from twobyteasr.caption_design.theme_draft import DraftValidationError
    rows, directions = fixture()
    directions['candidates'] = directions['candidates'][:1]
    second = copy.deepcopy(rows[0]['generated_source'])
    second['cueCss'] += '\n.second{color:#fff}'
    client = Client([directions, rows[0]['generated_source'], *(answers or [second])])
    drawn = []

    def render(concept, folder, text, *, cancel_check=None, progress=None):
        second_one = '.second' in concept['authored_theme']['cueCss']
        drawn.append('second' if second_one else 'first')
        lines = [('样例', pictures['second' if second_one else 'first'])]
        picture = dict(lines=lines, problems=picture_check.problems(lines), weight=picture_check.weight(lines),
                       notes=picture_check.plain_notes(lines))
        if picture['problems'] and concept.get('return_on_picture'):
            fault = DraftValidationError('；'.join(picture['problems']), category='picture_review')
            fault.render_evidence = dict(picture=picture, errors=[])
            raise fault
        return dict(motion='m.gif', picture='p.png', full_frame='f.png', elapsed_seconds=1., validation=dict(passed=True, picture=picture))
    settings = {'models': dict(ai_design_wait_mode='long30', ai_design_candidate_count=1, ai_design_max_repair_calls=repairs)}
    result = generate_staged(ThemeLedger(tmp_path, '金属机械文字'), client, SimpleNamespace(provider='deepseek', model='m'), 'test', settings,
                             request_id='t', render_candidate=render)
    return client, result.concepts[0], drawn


CLEAN, OVER = Line().read(), Line(over=board, later=board).read()
FAINT = Line(face='#845E43', edge='#3F291A').read()


def test_a_covered_caption_goes_back_once_with_the_reason_and_the_better_one_is_kept(tmp_path):
    client, concept, drawn = produced(tmp_path, dict(first=OVER, second=CLEAN))
    assert len(client.calls) == 3 and drawn == ['first', 'second']
    assert '「挖」「矿」「史」的下边' in client.calls[2][0][0]['content']
    assert concept.get('technical_status') != 'failed' and concept['motion_preview'] and 'picture_notes' not in concept
    assert '.second' in concept['authored_theme']['cueCss']


def test_a_second_version_that_is_no_better_leaves_the_first_with_a_plain_note(tmp_path):
    client, concept, drawn = produced(tmp_path, dict(first=FAINT, second=OVER))
    assert len(client.calls) == 3 and drawn == ['first', 'second', 'first']
    assert concept.get('technical_status') != 'failed' and concept['motion_preview']
    assert '.second' not in concept['authored_theme']['cueCss']
    assert concept['picture_notes'] == ['字的颜色和描边太接近，放在视频上可能看不清']


def test_a_return_the_service_refuses_costs_nothing(tmp_path):
    from twobyteasr.providers.ai_providers import AIProviderError
    refused = [AIProviderError('no', category='authentication')]
    _client, concept, drawn = produced(tmp_path, dict(first=FAINT), answers=refused)
    assert drawn == ['first', 'first'] and concept.get('technical_status') != 'failed' and concept['picture_notes']


def test_nothing_goes_back_when_the_user_turned_repairs_off(tmp_path):
    client, concept, drawn = produced(tmp_path, dict(first=FAINT), repairs=0)
    assert len(client.calls) == 2 and drawn == ['first'] and concept['picture_notes']


def test_a_two_line_subtitle_keeps_its_size():
    from twobyteasr.caption_design.design_recovery import keep_line_breaks
    source = dict(cueCss='.a{color:red}')
    assert keep_line_breaks(source) and source['cueCss'].endswith('[data-caption-text]{white-space:pre-wrap}')
    assert keep_line_breaks(source) == []


# ---------------------------------------------------------------- slips with one exact answer (real answers of 2026-12-16)
LAYERS = ('<div class="rig"><div class="copy" data-semantic-text="true"><i class="tuft"></i>'
          '<div class="layer back" aria-hidden="true">{{words}}</div><div class="layer grass" aria-hidden="true">{{words}}</div>{{words}}</div></div>')


def track(selector, **more):
    return dict(dict(selector=selector, phase='build', start=0., end=1., ease='none', **{'from': {'opacity': 0}, 'to': {'opacity': 1}}), **more)


def test_material_and_movement_written_one_level_short_reach_the_characters():
    from twobyteasr.caption_design.design_recovery import reach_words
    source = dict(cueHtml=LAYERS, cueCss='.copy > .wt-w{color:red}.layer > .wt-w{color:blue}.x > .wt-focus{top:0}',
                  motionSpec=dict(version=2, runtime='gsap', tracks=[track('.back > .wt-w'), track('.copy > .wt-w'), track('.wt-focus > .wt-w')]))
    assert reach_words(source)
    assert source['cueHtml'].count('<span class="own-words">{{words}}</span></div></div>') == 1
    assert source['cueCss'] == ('.copy > .own-words .wt-w{color:red}.layer > [data-caption-text] .wt-w{color:blue}.x > .wt-focus{top:0}')
    assert [row['selector'] for row in source['motionSpec']['tracks']] == ['.back .wt-w', '.copy > .own-words .wt-w', '.wt-focus > .wt-w']
    assert reach_words(source) == []


def test_one_track_a_character_becomes_one_stagger_a_copy():
    from twobyteasr.caption_design.design_recovery import reach_words
    html = '<div class="copy shade">{{words}}</div><div class="copy face" data-semantic-text="true">{{words}}</div>'
    rows = [track(f'.copy .wt-w:nth-child({n})', start=round(.1*n, 2), end=round(.1*n+.2, 2)) for n in range(1, 6)]
    source = dict(cueHtml=html, cueCss='', motionSpec=dict(version=2, runtime='gsap', buildMs=600, tracks=[*rows, track('.copy')]))
    assert reach_words(source)
    made = source['motionSpec']['tracks']
    assert [row['selector'] for row in made] == ['.shade .wt-w', '.face .wt-w', '.copy']
    assert made[0]['stagger'] == made[1]['stagger'] == dict(amountMs=240., groupSize=1, order='forward')
    assert (made[0]['start'], made[0]['end']) == (.1, .7)
    # Named characters that are not a whole list may mean something: those go back to the author.
    lone = dict(cueHtml=html, cueCss='', motionSpec=dict(version=2, runtime='gsap', tracks=[track('.copy .wt-w:nth-child(3)')]))
    assert reach_words(lone) == []


def test_grass_cut_out_the_wrong_way_round_gets_its_green():
    from twobyteasr.caption_design.design_recovery import colour_the_flood
    html = ('<feflood flood-color="#1cd85e" result="green"/><fecomposite in="edge" in2="green" operator="in" result="grass"/>'
            '<feComposite in="a" in2="b" operator="in"/><feComposite in="green" in2="edge" operator="in"/>')
    source = dict(cueHtml=html)
    assert colour_the_flood(source) and '<fecomposite in="green" in2="edge" operator="in" result="grass"/>' in source['cueHtml']
    assert source['cueHtml'].endswith('<feComposite in="a" in2="b" operator="in"/><feComposite in="green" in2="edge" operator="in"/>')
    assert colour_the_flood(source) == []


def test_a_shadow_set_aside_is_not_text_running_out_of_its_box():
    from twobyteasr.caption_design.composed_text_probe import composed_text_probe
    line = Line()
    class Session:
        def _live_request(self, message, timeout):
            return dict(png_base64=base64.b64encode(line.png('text')).decode())
    def facts(height):
        return composed_text_probe(Session(), line.png('shown'), dict(caption_layout=dict(overflow=True, fitted=[dict(height=height, maxHeight=90.1)]),
                                                                    semantic_text_runs=[]))
    assert facts(90)['too_tall'] is False and facts(140)['too_tall'] is True


@pytest.mark.parametrize('missing', ([], ['鱼']))
def test_adopting_a_design_asks_what_making_it_asked(tmp_path, monkeypatch, missing):
    """2026-12-31: a caption whose shadow stands beside its letters was finished, shown as usable, and refused on 采用."""
    from tests.test_authored_generation import fixture
    from twobyteasr.caption_design import composed_text_probe, picture_check, web_theme
    from twobyteasr.caption_design.theme_draft import DraftValidationError, ThemeDraft, validate_draft_frames
    from twobyteasr.rendering import renderer_service

    class Page:
        def __init__(self, service):
            pass

        def _live_request(self, message, timeout):
            return dict(diagnostics=dict(roots=[], semantic_text_runs=[], cue_text=''))
        live_pause = lambda self, **_: Line().png('shown')
        live_set = live_text = lambda self, *_, **__: None
        close = lambda self: None
    monkeypatch.setattr(renderer_service, 'LiveRendererSession', Page)
    monkeypatch.setattr(web_theme, 'theme_archive_html', lambda *args, **kwargs: '<html></html>')
    monkeypatch.setattr(composed_text_probe, 'composed_text_probe', lambda *_: dict(passed=False, layout_overflow=True, too_tall=False))
    monkeypatch.setattr(picture_check, 'read_line', lambda *_, **__: dict(characters=6, missing=missing))
    draft = ThemeDraft('r', 1, 'A', '样例', '', 'subtitle', '', '').with_theme(fixture()[0][0]['generated_source'])
    with pytest.raises(DraftValidationError) as caught:                                       # an empty page has other faults
        validate_draft_frames(draft, tmp_path/'adopted', cancel_check=lambda: False)
    unseen = [e for e in caught.value.render_evidence['errors'] if '合成正文不可见' in e or '没有可见像素贡献' in e]
    assert bool(unseen) == bool(missing)


def test_a_movement_the_page_refuses_goes_back_to_the_author_not_to_the_browser(tmp_path, monkeypatch):
    from tests.test_authored_generation import fixture
    from twobyteasr.caption_design.theme_draft import DraftValidationError, ThemeDraft, validate_draft_frames
    from twobyteasr.caption_design import web_theme
    from twobyteasr.rendering import renderer_service

    class Page:
        def __init__(self, service):
            pass

        def live_set(self, *args, **kwargs):
            raise RuntimeError(Page.said)

        def close(self):
            pass
    monkeypatch.setattr(renderer_service, 'LiveRendererSession', Page)
    monkeypatch.setattr(web_theme, 'theme_archive_html', lambda *args, **kwargs: '<html></html>')      # no GSAP file in a source tree
    theme = fixture()[0][0]['generated_source']
    draft = ThemeDraft('r', 1, 'A', '样例', '', 'subtitle', '', '').with_theme(theme)
    for said, category in (('MotionOwnershipError: MotionSpec preflight: motionSpec.tracks[7].selector: selector匹配0个实际节点\n    at x', 'render_validation'),
                           ('Navigation failed because browser has disconnected', 'render_error')):
        Page.said = said
        with pytest.raises(DraftValidationError) as caught:
            validate_draft_frames(draft, tmp_path/category, cancel_check=lambda: False)
        assert caught.value.category == category
        errors = caught.value.render_evidence['errors']
        assert ('tracks[7]' in errors[0] and 'stagger' in errors[0]) if category == 'render_validation' else errors == []


def test_layers_of_the_same_name_in_two_halves_are_not_mixed_up():
    """The real answer of 2026-12-16: naming a copy by its half alone gave two tracks the same characters."""
    from twobyteasr.caption_design.design_recovery import reach_words
    half = '<div class="{0}" aria-hidden="true"><div class="layer shadow">{{{{words}}}}</div><div class="layer face">{{{{words}}}}</div></div>'
    stagger = dict(amountMs=110, groupSize=5, order='forward')
    html = half.format('halfL')+half.format('halfR')+'<div class="body" data-semantic-text="true">{{words}}</div>'
    written = [track('.halfL .shadow .wt-w', stagger=stagger), track('.halfL .face .wt-w', stagger=stagger), track('.body .wt-w', stagger=stagger)]
    source = dict(cueHtml=html, cueCss='', motionSpec=dict(version=2, runtime='gsap', tracks=copy.deepcopy(written)))
    assert reach_words(source) == [] and source['motionSpec']['tracks'] == written
    source['motionSpec']['tracks'] = [track('.shadow .wt-w', stagger=stagger)]
    assert reach_words(source)
    assert [row['selector'] for row in source['motionSpec']['tracks']] == ['.halfL .shadow .wt-w', '.halfR .shadow .wt-w']


def test_a_layer_left_out_of_the_entrance_falls_in_with_the_others():
    from twobyteasr.caption_design.design_recovery import move_copies_together
    names = ('shadow', 'side', 'edge', 'crack', 'piece')
    html = ''.join(f'<div class="layer {name}" aria-hidden="true">{{{{words}}}}</div>' for name in names)+'<div class="body" data-semantic-text="true">{{words}}</div>'
    fall = {'from': {'y': -44}, 'to': {'y': 0}}
    tracks = [track(f'.{name} .wt-w', **fall) for name in ('shadow', 'side', 'edge', 'body')]
    tracks += [track('.piece', **{'from': {'x': 9}, 'to': {'x': 0}}), track('.crack')]
    source = dict(cueHtml=html, motionSpec=dict(version=2, runtime='gsap', tracks=copy.deepcopy(tracks)))
    assert move_copies_together(source)
    added = [row for row in source['motionSpec']['tracks'] if row not in tracks]
    assert [(row['selector'], row['from'], row['to']) for row in added] == [('.crack .wt-w', {'y': -44}, {'y': 0})]        # .piece moves its own way
    assert move_copies_together(source) == []
    # What the layer already does by itself is not written twice: two tracks on one property are refused by the page.
    fading = [dict(row, **{'from': dict(row['from'], opacity=0), 'to': dict(row['to'], opacity=1)}) for row in tracks[:4]]
    glint = track('.crack', **{'from': {'opacity': 0}, 'to': {'opacity': .6}})
    source = dict(cueHtml=html, motionSpec=dict(version=2, runtime='gsap', tracks=copy.deepcopy(fading+[tracks[4], glint])))
    assert move_copies_together(source)
    assert next(row for row in source['motionSpec']['tracks'] if row['selector'] == '.crack .wt-w')['from'] == {'y': -44}
    # Two halves that come from two sides are a design, not a slip.
    halves = [track(f'.{name} .wt-w', **{'from': {'x': side}, 'to': {'x': 0}}) for side, group in ((-50, ('shadow', 'side', 'edge')), (50, ('crack', 'piece', 'body'))) for name in group]
    assert move_copies_together(dict(cueHtml=html, motionSpec=dict(version=2, runtime='gsap', tracks=halves))) == []


def test_a_wipe_does_not_trim_what_lies_outside_its_box():
    from twobyteasr.caption_design.design_recovery import open_wipes_past_the_edge
    out = {'phase': 'resolve', 'from': {'clipPath': 'inset(0% 0% 0% 0%)'}, 'to': {'clipPath': 'inset(0% 100% 0% 0%)'}}
    source = dict(motionSpec=dict(version=2, tracks=[track('.slab', **out)]))
    assert open_wipes_past_the_edge(source)
    row = source['motionSpec']['tracks'][0]
    assert row['from']['clipPath'] == 'inset(-60% -30% -60% -30%)'
    assert row['to']['clipPath'] == 'inset(-60% 130% -60% -30%)'          # 130 - 30 = 100: still closed
    assert open_wipes_past_the_edge(source) == []
    # A band that only ever shows a part is a window, not a wipe.
    band = dict(motionSpec=dict(version=2, tracks=[track('.gold', **{'from': {'clipPath': 'inset(0% 75% 0% 0%)'}, 'to': {'clipPath': 'inset(0% 50% 0% 25%)'}})]))
    assert open_wipes_past_the_edge(band) == []


def test_filter_units_are_allowed_in_a_caption():
    """A repaired caption was thrown away over this one attribute (2026-12-16)."""
    from twobyteasr.caption_design.web_theme import _ALLOWED_ATTRS
    assert {'filterUnits', 'primitiveUnits'} <= _ALLOWED_ATTRS
