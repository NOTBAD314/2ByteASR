"""新手教学「跟着你手上这支片」: the recipes, what is read from a film, and the user's notes (2026-12-21)."""
import json
from types import SimpleNamespace

import pytest

from twobyteasr.app import film_facts as facts, film_notes as notes, film_recipes as recipes
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project


def row(number, text, speaker='S00', start=None, **more):
    start = number * 1500 if start is None else start
    return facts.Row(f'c{number}', start, start + 1400, text, speaker, **more)


def film(rows=(), **more):
    names = more.pop('names', {item.speaker: item.speaker for item in rows})
    return facts.Facts(rows=tuple(rows), names=names, **more)


# ---------------------------------------------------------------- the recipes
def test_every_kind_has_five_steps_with_a_picture_and_a_demonstration():
    from twobyteasr.app.tutorial_chapters import BY_ID
    assert [kind.key for kind in recipes.KINDS] == ['game', 'live', 'talk', 'teach', 'movie', 'song']
    for kind in recipes.KINDS:
        assert len(kind.steps) == 5 and len({step.id for step in kind.steps}) == 5, kind.key
        assert kind.steps[0].id == 'captions'
        assert recipes.picture_path('kind-' + kind.key).is_file()
        for step in kind.steps:
            assert recipes.picture_path(step.picture).is_file(), step.picture
            assert step.chapter in BY_ID and step.how, (kind.key, step.id)


def test_an_unknown_kind_falls_back_to_the_first_one():
    assert recipes.kind_of('').key == 'game' and recipes.kind_of('nope').key == 'game'
    assert recipes.step_of('talk', 'trim').title == '把废话剪掉' and recipes.step_of('talk', 'big') is None


# ---------------------------------------------------------------- wrong names
def test_wrong_names_come_from_the_users_corrections_and_own_library():
    rows = [row(1, '小鱼你看后面'), row(2, '小鱼小鱼'), row(3, '山姑巨象来了'), row(4, '小玉好')]
    found = facts.wrong_names(rows, [('小鱼', '小玉')], [dict(term='山谷巨像', aliases=['山姑巨象', '像'])])
    assert [(item.wrong, item.right, item.count, item.known) for item in found] == [
        ('小鱼', '小玉', 3, False), ('山姑巨象', '山谷巨像', 1, True)]


def test_a_wrong_form_inside_the_right_one_never_asks_forever():
    rows = [row(1, '小玉米')]
    assert facts.wrong_names(rows, [('小玉', '小玉米')]) == ()


# ---------------------------------------------------------------- the steps
def test_a_new_film_starts_at_the_captions():
    done, now = facts.progress(recipes.kind_of('game'), film())
    assert done == [False] * 5 and now == 0 and facts.things(film()) == []


def test_the_step_to_do_now_is_the_first_one_not_done_and_a_tick_counts():
    kind = recipes.kind_of('game')
    two = film([row(n, '你往那边跑', 'S00' if n % 2 else 'S01') for n in range(20)])
    assert facts.progress(kind, two) == ([True, False, False, False, False], 1)
    assert facts.progress(kind, two, ('names',))[1] == 2
    coloured = film([row(n, '你往那边跑', 'S00' if n % 2 else 'S01', look='#fff' if n % 2 else '#0ff') for n in range(20)])
    assert facts.progress(kind, coloured, ('names',))[1] == 3


def test_someone_alone_needs_no_second_colour_and_no_name():
    alone = film([row(n, '今天讲讲这个') for n in range(10)], nameless=('S00',))
    assert facts.is_done('colours', alone) and facts.is_done('people', alone)


def test_an_exported_film_is_only_held_up_by_what_is_really_missing():
    kind = recipes.kind_of('game')
    rows = [row(n, '我们往前走一段') for n in range(10)]
    assert facts.progress(kind, film(rows, exported=True, glossaries=1)) == ([True] * 5, -1)
    wrong = facts.wrong_names([row(1, '小鱼来了')], [('小鱼', '小玉')])
    assert facts.progress(kind, film(rows, exported=True, wrong=wrong))[1] == 1


def test_pauses_are_found_between_captions_and_not_in_a_cut_film():
    rows = [row(1, '第一句', start=0), row(2, '第二句', start=5000), row(3, '第三句', start=6500)]
    assert facts.gaps(film(rows)) == [(1400, 5000)] and facts.gaps(film(rows, cut=True)) == []


def test_loud_lines_are_short_and_stand_apart():
    rows = [row(1, '差一点！', start=0), row(2, '哈哈哈哈', start=3000), row(3, '我们先往左边走然后再看看情况吧！', start=40_000),
            row(4, '救命', start=60_000), row(5, '好的', start=90_000)]
    assert [item.text for item in facts.loud_lines(film(rows))] == ['差一点！', '救命']


def test_the_big_card_tells_about_the_step_to_do_now_and_later_ones_wait():
    kind = recipes.kind_of('game')
    rows = [row(n, '小鱼你往那边跑' if n < 4 else '差一点！', 'S00' if n % 2 else 'S01', start=n * 25_000) for n in range(10)]
    here = film(rows, wrong=facts.wrong_names(rows, [('小鱼', '小玉')]))
    main, rest = facts.arrange(kind, here, 1)
    assert main.key == 'wrong:小鱼' and main.values == dict(right='小玉', wrong='小鱼', count=4)
    assert [item.key for item in rest] == ['library', 'colours'] or [item.key for item in rest] == ['colours', 'library']
    assert facts.arrange(kind, here, 3)[0].key == 'loud'


def test_every_finding_can_be_done_or_shown():
    from twobyteasr.app import film_guide
    steps = {step.id for kind in recipes.KINDS for step in kind.steps}
    assert steps <= set(film_guide.PLACES)
    for key in ('wrong', 'doubtful', 'nameless', 'colours', 'loud', 'gaps', 'music', 'sections', 'untranslated', 'library'):
        assert key in film_guide.DEEDS


# ---------------------------------------------------------------- reading a project
@pytest.fixture
def project(tmp_path):
    media = tmp_path / '录屏.mp4'
    media.write_bytes(b'0')
    cues = [StudioCue(f'c{n}', n * 3000, n * 3000 + 900, text, speaker) for n, (text, speaker) in enumerate((
        ('小鱼你看后面', 'S00'), ('差一点！', 'S01'), ('等等小鱼别走', 'S00'), ('好的我来了', 'S01'),
        ('往左往左', 'S00'), ('我在跑了', 'S01'), ('这边没有路', 'S00'), ('那边也没有', 'S01')))]
    cues[1].appearance_override = {'primary_color': '#00FFFF'}
    made = SubtitleProject(media=StudioMedia(str(media), display_name='录屏.mp4', duration_ms=600_000, width=1920, height=1080),
                           cues=cues, speakers=[StudioSpeaker('S00', '主播'), StudioSpeaker('S01', '说话人 2')])
    made.validate()
    return made


def page_of(project, path):
    store = SimpleNamespace(_load=lambda: {'candidates': [dict(status='pending', original_term='小鱼', corrected_term='小玉',
                                                               occurrence_count=2)]})
    return SimpleNamespace(project=project, project_path=str(path), _learning_store=store)


def test_the_open_project_and_its_file_tell_the_same(project, tmp_path):
    path = tmp_path / 'film.2byteproj'
    save_project(project, path)
    page = page_of(project, path)
    before = json.dumps(project.to_dict(), sort_keys=True, ensure_ascii=False)
    live, saved = facts.read_page(page), facts.read_file(path, store=page._learning_store)
    for name in ('project_id', 'duration_ms', 'names', 'nameless', 'glossaries', 'text_layers', 'cut', 'music', 'ducking',
                 'stems', 'chapters', 'translated'):
        assert getattr(live, name) == getattr(saved, name), name
    assert [(item.id, item.text, item.look) for item in live.rows] == [(item.id, item.text, item.look) for item in saved.rows]
    assert live.rows[1].look == '#00ffff' and live.nameless == ('S01',)
    assert live.wrong[0].count == saved.wrong[0].count == 2
    assert json.dumps(project.to_dict(), sort_keys=True, ensure_ascii=False) == before


def test_the_open_project_keeps_its_light_captions_while_it_is_read(project, tmp_path):
    """Borrowing the caption list for a hint would make every later save of a long film slow again."""
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import load_project
    project.cues.extend(StudioCue(f'd{n}', 60_000 + n * 3000, 60_900 + n * 3000, '再走一段', 'S00') for n in range(80))
    path = tmp_path / 'film.2byteproj'
    save_project(project, path)
    loaded = load_project(path)
    bind_studio_reader(loaded)                      # from 64 captions on, the workbench keeps them frozen
    owner = vars(loaded)['_formal_owner']
    seen = facts.read_page(page_of(loaded, path))
    assert len(seen.rows) == 88 and seen.rows[1].look == '#00ffff'
    assert not owner.legacy and 'cues' not in vars(loaded)


def test_recognition_itself_does_not_count_as_an_export():
    line = dict(stage='export', outcome='completed', counts={'subtitle_files': 2})
    assert facts.was_exported([line]) and not facts.was_exported([dict(line, source='recognition_pipeline')])
    assert not facts.was_exported([dict(line, outcome='failed')]) and not facts.was_exported([])


# ---------------------------------------------------------------- the notes
def test_notes_remember_the_kind_and_the_ticks(tmp_path):
    path = tmp_path / 'notes' / 'film-teaching.json'
    assert notes.last_kind(path) == '' and notes.film('p1', path) == ('', ())
    notes.set_kind('talk', 'p1', path)
    notes.tick('p1', 'names', path=path)
    notes.tick('p1', 'names', path=path)
    assert notes.film('p1', path) == ('talk', ('names',)) and notes.last_kind(path) == 'talk'
    notes.set_kind('movie', path=path)
    notes.tick('p1', 'names', False, path)
    assert notes.film('p1', path) == ('talk', ()) and notes.last_kind(path) == 'movie'
    notes.set_kind('nope', 'p1', path)
    assert notes.film('p1', path)[0] == 'talk'


def test_notes_survive_a_broken_file_and_stay_small(tmp_path, monkeypatch):
    path = tmp_path / 'film-teaching.json'
    path.write_text('{"films": 3', 'utf-8')
    monkeypatch.setattr(notes, 'MOST_FILMS', 3)
    for number in range(5):
        notes.set_kind('song', f'p{number}', path)
    assert list(notes.load(path)['films']) == ['p2', 'p3', 'p4']


# ---------------------------------------------------------------- the page
@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def notes_file(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, '_path', lambda: tmp_path / 'film-teaching.json')
    return tmp_path / 'film-teaching.json'


def wait(app, until, seconds=8.0):
    import time
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    return until()


@pytest.fixture
def window(app):
    from PySide6.QtWidgets import QWidget

    class Window(QWidget):
        opened, home = (), 0

        def built_page(self, _name):
            return None

        def _return_to_settings(self):
            self.home += 1

        def _open_sample_project(self):
            self.opened += ('sample',)

        def open_studio_project(self, path='', on_ready=None):
            self.opened += (path,)

        def _start_home_tour(self, part):
            self.opened += (part,)

        def _enabled_glossary_ids(self):
            return []

    made = Window()
    yield made
    made.deleteLater()


def film_page_in(window, size=(1592, 782)):
    from twobyteasr.app.film_page import FilmPage
    page = FilmPage(window)
    page.resize(*size)
    page.show()
    return page


def test_without_a_film_the_page_asks_what_kind_and_starts_from_there(app, window, notes_file):
    page = film_page_in(window)
    page.show_now()
    assert [card.text() for card in page.kind_cards] == [kind.name for kind in recipes.KINDS] and len(page.cells) == 5
    assert not page.film_button.isVisibleTo(page) and not page.kind_button.isVisibleTo(page)
    page.kind_cards[3].click()
    assert page.kind == 'teach' and page.kind_cards[3].isChecked()
    assert [cell.text() for cell in page.cells] == [step.title for step in recipes.kind_of('teach').steps]
    page.cells[1].click()                                       # only one step: its demonstration
    assert window.opened == (recipes.kind_of('teach').steps[1].chapter,) and window._tutorial_back_to_film
    page._practise()
    assert window.opened[-1] == 'sample' and notes.last_kind() == 'teach'
    page.deleteLater()


def test_the_page_reads_the_last_film_and_opens_it_only_when_asked(app, window, notes_file, project, tmp_path):
    path = tmp_path / 'film.2byteproj'
    save_project(project, path)
    window._studio_recent_entries = [dict(path=str(path), name='第三期')]
    page = film_page_in(window)
    page.show_now()
    assert wait(app, lambda: page.facts is not None)
    assert page.asking and window.opened == ()                  # never asked before: the kind comes first
    page._look_at('game')
    page.use_kind()
    assert notes.film(page.facts.project_id)[0] == 'game' and notes.strip_wanted(page.facts.project_id)
    assert len(page.cards) == 5 and page.cards[0].state == 'done' and page.cards[page.now].state == 'now'
    first = page.now
    page.tick(recipes.kind_of('game').steps[first].id)
    assert page.now != first and page.cards[first].state == 'done'
    assert window.opened == () and json.loads(path.read_text('utf-8-sig'))['project_id'] == page.facts.project_id
    page.show_step('big')
    assert window.opened == (str(path),)                        # 「带我去做」 is what opens it
    page.show_now()
    assert wait(app, lambda: page.facts is not None) and not page.asking       # it knows this film now
    page.deleteLater()


def test_the_field_lists_every_demonstration_and_the_way_back(app, window, notes_file, monkeypatch):
    from twobyteasr.app import onboarding, tutorial_chapters
    from twobyteasr.app.film_parts import AskCard
    monkeypatch.setattr(onboarding, 'load_state', lambda: {'chapters_done': ['cut']})
    page = film_page_in(window)
    page.show_now()
    page._find()
    asked = [card for card in page.findChildren(AskCard) if not card.isHidden()]
    assert len(asked) == len(tutorial_chapters.CATALOG) and [card.seen for card in asked].count(True) == 1
    page.find.setText('红线')
    page._find()
    assert page.found == ['timeline'] and page.close_button.text() == '返回'
    page.close_button.click()
    assert not page.finding and page.kind_cards and window.home == 0 and page.close_button.text() == '关掉'
    page.close_button.click()
    assert window.home == 1
    page.deleteLater()


def test_the_scroll_bar_never_sends_the_page_back_and_forth(app, window, notes_file):
    """2026-12-21: room for the bar made the pictures lower, the bar went, the pictures grew, and so on for ever."""
    page = film_page_in(window)
    page.show_now()
    for height in range(560, 800, 6):
        page.resize(1592, height)
        changes = []
        page.verticalScrollBar().rangeChanged.connect(lambda _low, high: changes.append(high))
        for _ in range(12):
            app.processEvents()
        assert len(changes) < 12, height
        page.verticalScrollBar().rangeChanged.disconnect()
        page.verticalScrollBar().rangeChanged.connect(page._bar_room)
    page.deleteLater()


def test_a_title_breaks_at_its_comma_and_never_before_its_last_character(app):
    from PySide6.QtGui import QFontMetricsF
    from twobyteasr.app.film_parts import balanced, body_font
    font = body_font(17.5, heavy=True)
    room = QFontMetricsF(font).horizontalAdvance('两个人两种颜色') + 1
    assert balanced(font, room, '拖进来，先出字幕') == '拖进来，\n先出字幕' and balanced(font, room, '放大那一句') == '放大那一句'
    for kind in recipes.KINDS:
        for step in kind.steps:
            words = balanced(font, room, step.title)
            assert '\n' in words or QFontMetricsF(font).horizontalAdvance(words) <= room, step.title


def test_the_last_line_is_never_a_character_or_two(app):
    from twobyteasr.app.film_parts import _lines, body_font, text_height, together
    font = body_font(15)
    moved = 0
    for text in ('选好游戏、番剧或课程，下次识别名字会照着写。', '用当前画面套一张模板。', '好笑的地方放大，一分钟一两次就够。'):
        for width in range(90, 330, 7):
            before, after = _lines(font, width, text), together(font, width, text)
            assert after.replace('\n', '') == text and text_height(font, width, after) <= text_height(font, width, text) + 1
            if len(before) > 1 and len(before[-1]) < 3:
                moved += len(after.split('\n')[-1]) > 2
    assert moved > 10
    assert together(font, 900, '一行就够') == '一行就够'


# ---------------------------------------------------------------- the strip in the workbench
class Workbench:
    """As much of the Studio page as the strip needs."""

    def __new__(cls, project):
        from PySide6.QtGui import QUndoStack
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        page = QWidget()
        page.teach_banner = QWidget(page)
        QVBoxLayout(page).addWidget(page.teach_banner)
        page.project, page.undo_stack, page._project_view_state = project, QUndoStack(page), 'open'
        page.video_compositor = SimpleNamespace(_paused=True)
        page.project_path, page._learning_store = '', None
        return page


def test_the_strip_shows_only_for_a_film_done_this_way(app, notes_file, project, monkeypatch):
    from twobyteasr.app import film_guide, newbie_tasks
    monkeypatch.setattr(newbie_tasks, 'watchers', [])
    monkeypatch.setattr(facts, 'library_ids', lambda page: [])
    page = Workbench(project)
    film_guide.project_shown(page)
    assert getattr(page, '_film_guide', None) is None           # nobody asked: nothing is made, nothing is read
    guide = film_guide.guide_of(page)
    guide.start('game')
    assert guide.strip.isVisibleTo(page) and [chip.text() for chip in guide.strip.chips] == [step.title for step in recipes.kind_of('game').steps]
    assert guide.strip.chips[0].state == 'done'
    step = guide.strip.current()
    guide.tick(step)
    assert guide.strip.current() != step and step in notes.film(guide.project_id())[1]
    page._project_view_state = 'hub'
    film_guide.project_shown(page)
    assert not guide.strip.isVisibleTo(page) and not guide.look.isActive()
    page._project_view_state = 'open'
    film_guide.project_shown(page)
    assert guide.strip.isVisibleTo(page) and guide.look.isActive()
    guide.fold()
    film_guide.project_shown(page)
    assert not guide.strip.isVisibleTo(page) and notes.film(guide.project_id())[0] == 'game'       # it stays away
    page.deleteLater()


def test_the_strip_reads_again_after_a_change_and_not_while_the_film_plays(app, notes_file, project, monkeypatch):
    from PySide6.QtGui import QUndoCommand
    from twobyteasr.app import film_guide, newbie_tasks
    monkeypatch.setattr(newbie_tasks, 'watchers', [])
    monkeypatch.setattr(facts, 'library_ids', lambda page: [])
    page = Workbench(project)
    guide = film_guide.guide_of(page)
    guide.start('movie')
    page.show()
    read = []
    monkeypatch.setattr(guide, 'refresh', lambda: read.append(1))
    guide._seen = None
    guide._look()
    guide._look()
    assert len(read) == 1                                       # looked at once; nothing changed since
    page.undo_stack.push(QUndoCommand('改字'))
    assert guide.soon.isActive()
    page.video_compositor._paused = False
    guide._look()
    assert len(read) == 1
    newbie_tasks.watchers[0]('export')
    assert guide.soon.isActive()
    page.deleteLater()


def test_another_colour_only_for_who_looks_like_someone_else():
    from twobyteasr.app.film_places import far_enough, voice_colours
    assert voice_colours(['', '']) == ['#ffffff', '#FFE066']
    assert voice_colours(['#FFE066', '#7FE3FF']) == ['#FFE066', '#7FE3FF']
    split = voice_colours(['', '', '', ''])
    assert all(far_enough(a, b) for at, a in enumerate(split) for b in split[at + 1:])


def test_how_often_she_speaks_up_is_kept(tmp_path):
    from twobyteasr.app.micro_upgrade import MicroUpgradeTracker
    path = tmp_path / 'prefs.json'
    tracker = MicroUpgradeTracker(prefs_path=path)
    assert tracker.level == 'all'
    for level in ('less', 'off', 'all'):
        tracker.set_level(level)
        assert MicroUpgradeTracker(prefs_path=path).level == level


def test_every_word_of_the_page_is_translated():
    from pathlib import Path
    texts = [text for kind in recipes.KINDS for text in (kind.name, kind.title, kind.line, kind.first, *(words for _icon, words in kind.sets))]
    texts += [text for kind in recipes.KINDS for step in kind.steps for text in (step.title, step.line, step.go, *step.how)]
    texts += list(recipes.HEADS.values())
    assert {step.id for kind in recipes.KINDS for step in kind.steps} <= set(recipes.HEADS)
    for lang in ('en', 'ja'):
        table = json.loads((Path('twobyteasr/locales') / f'{lang}.json').read_text('utf-8-sig'))
        assert not [text for text in texts if text not in table], lang


def test_a_line_that_was_deleted_meanwhile_is_no_error(app, project):
    from twobyteasr.app.film_places import go_to_row
    went = []
    page = SimpleNamespace(project=project, _go_to_listed_cue=went.append)
    go_to_row(page, project.cues[2].id)
    go_to_row(page, 'gone')
    assert [cue.id for cue in went] == [project.cues[2].id]


def test_leaving_a_demonstration_early_never_leaves_its_loading_cover_up():
    """2026-12-21: the page came back underneath, the window still showed the empty workbench."""
    from twobyteasr.app.ui import MainWindow
    told = []
    page = SimpleNamespace(show_now=lambda: told.append('read'))
    loading = SimpleNamespace(active=True, state='preparing', return_target='home')
    window = SimpleNamespace(built_page=lambda name: page, _studio_loading_session=loading, _switch_page=told.append,
                             _cancel_studio_construction=lambda: told.append(loading.return_target))
    MainWindow._open_tutorial_menu(window)
    assert told == ['read', 'film', page]
