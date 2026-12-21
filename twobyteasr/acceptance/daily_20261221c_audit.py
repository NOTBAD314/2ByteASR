"""Real-window check of the 12-21 evening daily: 新手教学, 问问兔白 beside the window, the one-box term library.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261221c`` (isolated data, offline, from
``scripts/verify_daily_20261221c_headed.py``; source or frozen). The user's pointer and keyboard are never used.

* imports: every module changed since the 12-21 afternoon daily (b5c84afe3) imports.
* A: the pictures of the start animation and of 新手教学 ship and load.
* H: Home and the term library write the same number of words for each library.
* T: 「翻译字幕」 with a model that merges two lines and moves the rest up: every translation stands on its own line;
  with a model that never answers the line it was asked for, those lines are failures and say why.
* G: the term library: two words written in the box are remembered, their cards are there, a card opens.
* F: 新手教学 over an open project of two people: six kinds, five steps, 「两个人两种颜色」 is done for the user and
  taken back in one step; the strip stands in the workbench and folds away.
* B: 问问兔白 at the side of the window: an answer with a drawing. The drawing is made by the browser in the package.
* N: a whole track made into a nest stays on its layer.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = (
    'app.bunny_actions', 'app.bunny_chat', 'app.bunny_draw_ai', 'app.bunny_draw_data', 'app.bunny_drawing',
    'app.bunny_errands', 'app.bunny_howto', 'app.bunny_manual', 'app.bunny_memory', 'app.bunny_nest',
    'app.bunny_page_errands', 'app.bunny_persona', 'app.bunny_pointing', 'app.bunny_puck', 'app.bunny_scenes',
    'app.bunny_side', 'app.bunny_side_chat', 'app.bunny_side_parts', 'app.bunny_sketch', 'app.bunny_start',
    'app.bunny_touch', 'app.bunny_troubleshoot', 'app.feature_search', 'app.film_facts', 'app.film_guide',
    'app.film_notes', 'app.film_page', 'app.film_parts', 'app.film_places', 'app.film_recipes',
    'app.home_content', 'app.home_language_panel', 'app.home_page', 'app.home_paint', 'app.home_pairing', 'app.home_rhythm',
    'app.home_showcase', 'app.home_studio_entry', 'app.idle_prepare', 'app.launch_art', 'app.launch_motion',
    'app.launch_picture', 'app.launch_screen', 'app.micro_upgrade', 'app.newbie_tasks', 'app.pairing_desk',
    'app.pairing_sets', 'app.recent_project_checks', 'app.recognition_entry',
    'app.tutorial_centre', 'app.tutorial_chapters', 'app.ui',
    'app.ui_recognition', 'app.ui_zoom', 'design.bunny_mascot', 'design.chat_colours', 'design.glossary_page_qss',
    'design.interface_zoom', 'design.main_ui_theme', 'design.motion_tokens', 'design.page_paint',
    'design.plate_paint', 'design.semantic_qss', 'design.transitions', 'design.ui_motion',
    'glossary.catalog_metadata', 'glossary.glossary_ask_page', 'glossary.glossary_hub', 'glossary.glossary_hub_ui',
    'glossary.glossary_library_row', 'glossary.glossary_library_sheet', 'glossary.glossary_menu',
    'glossary.glossary_new_page', 'glossary.glossary_nod_flow', 'glossary.glossary_page_build',
    'glossary.glossary_page_flow', 'glossary.glossary_page_parts', 'glossary.glossary_plates',
    'glossary.glossary_term_cards', 'glossary.glossary_word_box', 'glossary.glossary_word_chips',
    'glossary.glossary_words', 'glossary.learning_review_ui', 'glossary.library_words', 'glossary.main_ui_glossary',
    'glossary.multilingual_terms_ui', 'glossary.query_index', 'glossary.term_library_ui', 'i18n_widgets',
    'local_models.model_loading_surface', 'local_models.model_picker_cards', 'local_models.model_workshop',
    'rendering.page_browser', 'studio.library_arrival', 'studio.library_entrance', 'studio.studio_finish_flow',
    'studio.studio_hub', 'studio.studio_loading', 'studio.studio_translation_dialog',
    'subtitle_rules.subtitle_translation', 'subtitle_rules.translation_alignment',
    'timeline.nested_sequences', 'timeline.studio_media_pool',
)
# The first captions of the checked project, one thing each, and what they are in English.
THINGS = tuple(pair.split('=') for pair in (
    '苹果=apple 橘子=orange 葡萄=grape 西瓜=melon 桃子=peach 香蕉=banana 栗子=chestnut 柠檬=lemon 樱桃=cherry 椰子=coconut '
    '小狗=puppy 猫咪=kitten 兔子=rabbit 狐狸=fox 猴子=monkey 老虎=tiger 绵羊=sheep 骆驼=camel 大象=elephant 松鼠=squirrel '
    '桌子=table 椅子=chair 窗户=window 镜子=mirror 时钟=clock 铅笔=pencil 剪刀=scissors 雨伞=umbrella 枕头=pillow 毛巾=towel '
    '汽车=car 火车=train 轮船=ship 飞机=plane 单车=bicycle 卡车=truck 气球=balloon 风筝=kite 帐篷=tent 灯笼=lantern '
    '钢琴=piano 吉他=guitar 喇叭=trumpet 小鼓=drum').split())
DRAWING = ('<div style="height:180px;border-radius:16px;background:var(--theme);position:relative">'
           '<div style="position:absolute;left:24px;top:60px;width:200px;height:60px;background:#fff"></div></div>')


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def shot(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def pictures():
        from PySide6.QtGui import QPixmap
        from ..app import film_recipes
        from ..runtime_paths import detect_install_root
        names = sorted({step.picture for kind in film_recipes.KINDS for step in kind.steps}
                       | {'kind-' + kind.key for kind in film_recipes.KINDS} | set(film_recipes.THING_PICTURES.values()))
        lost = [name for name in names if QPixmap(str(film_recipes.picture_path(name))).isNull()]
        check(f'A: 新手教学的 {len(names)} 张步骤图都在', len(names) > 30 and not lost, lost)
        launch = detect_install_root() / 'assets' / 'mascot' / 'bunny' / 'launch.png'
        check('A: 启动动画的兔白图在', launch.is_file() and not QPixmap(str(launch)).isNull(), str(launch))

    def home_words():
        from PySide6.QtCore import Qt
        from ..i18n import tr

        def home():
            return {tile.entry.identity: tile.note for tile in window.home_content.tiles.tiles if tile.entry is not None}

        def library():
            rows = map(page.game_list.item, range(page.game_list.count()))
            return {str(row.data(Qt.ItemDataRole.UserRole + 1)): page.game_list.itemWidget(row).count_label.text() for row in rows}
        counted = wait(8000, lambda: home() and all(note.strip() for note in home().values()))
        before = home()
        window._manage_terms()
        page = window.term_library_page._ensure_library()
        ready = wait(15000, lambda: all(text.isdigit() for text in library().values()))
        there = library()
        shot('library-words')
        expected = {name: str(tr('词库 {count} 条', count=int(there[name])) if there[name] != '0' else tr('词库是空的'))
                    for name in before} if ready else {}
        check('H: 首页每张卡的词数和术语库页左边的数字一样', counted and ready and before == expected, dict(home=before, library=there))
        window._return_to_settings()
        wait(1500)
        shot('home-words')
        check('H: 看过术语库再回首页，数字没有变', home() == before, home())

    def glossary():
        window._manage_terms()
        page = window.term_library_page._ensure_library()
        wait(1500)
        key = window.legacy.create_learned_content('验收词库', create_new=True)
        page.add_game_item('验收词库', select=True, library_id=key)
        wait(900)
        page.word_box.take_text('矩阵（取证）\n小春（小纯）')
        found = wait(4000, lambda: len(page.word_box.found.words) == 2)
        words = [(word.target, tuple(word.heard)) for word in page.word_box.found.words]
        shot('glossary-box')
        check('G: 框里写两行，认出两个词和各自听错的写法', found and set(words) == {('矩阵', ('取证',)), ('小春', ('小纯',))}, words)
        page.word_box.remember_button.click()
        model = page._term_model
        kept = wait(8000, lambda: model.rowCount() == 2)
        saved = {(row.get('source'), row.get('target')) for row in map(model.data_for_row, range(model.rowCount()))}
        check('G: 按「记住」后两张卡片都在，框清空', kept and not page.word_box.has_text(), sorted(map(str, saved)))
        page._on_card_clicked(model.index(0, 0))
        wait(1200)
        shot('glossary-card')
        opened = [b for b in page.findChildren(object) if type(b).__name__ == 'QPushButton' and b.isVisible() and '添加语言' in b.text()]
        check('G: 点卡片打开编辑，可以添加语言', bool(opened))
        window._return_to_settings()
        wait(700)

    def teaching():
        from ..app import film_facts, film_recipes
        path = os.environ['TWOBYTEASR_STARTUP_PROJECT']
        window.open_studio_project(path)

        def ready():
            page, session = window.built_page('studio'), getattr(window, '_studio_loading_session', None)
            return (page is not None and page.project is not None and page.isVisible()
                    and not bool(session is not None and getattr(session, 'active', False))
                    and getattr(page.__dict__.get('_readiness'), 'ready', True))

        opened = wait(45000, ready)
        if not opened:
            page, session = window.built_page('studio'), getattr(window, '_studio_loading_session', None)
            shot('not-open')
            check('F: 两个人的工程在工作台里打开', False, dict(page=page is not None, project=getattr(page, 'project', None) is not None,
                  visible=page is not None and page.isVisible(), session=getattr(session, 'state', None), active=getattr(session, 'active', None),
                  ready=getattr(getattr(page, '__dict__', {}).get('_readiness'), 'ready', None), current=type(window.pages.currentWidget()).__name__))
            return
        check('F: 两个人的工程在工作台里打开', True)
        studio = window.built_page('studio')
        studio.volume_slider.setValue(0)
        wait(1500)
        began = time.monotonic()
        window._open_tutorial_menu()
        page = window.built_page('film')
        read = wait(15000, lambda: page is not None and page.facts is not None and window.pages.currentWidget() is page)
        result['metrics']['teaching_s'] = round(time.monotonic() - began, 2)
        wait(900)
        shot('teaching-kinds')
        if not check('F: 「新手教学」是一整页，问平常做哪种片，六种都有图', read and len(page.kind_cards) == 6, len(page.kind_cards)):
            return
        page._look_at('game')
        page.use_kind()
        wait(900)
        shot('teaching-film')
        things = {thing.key: thing for thing in film_facts.things(page.facts)}
        check('F: 五步都在，看得出两个人的字是同一种颜色', len(page.cards) == 5 and 'colours' in things,
              dict(steps=len(page.cards), things=sorted(things)))
        if 'colours' not in things:
            return
        speakers = [person for person in ('S00', 'S01', 'S02') if any(cue.speaker_id == person for cue in studio.project.cues)]
        before = studio.undo_stack.index()
        page.do_thing(things['colours'])
        done = wait(20000, lambda: studio.isVisible() and studio.undo_stack.index() > before)
        wait(1500)
        looks = lambda: [film_facts.read_page(studio).look(person) for person in speakers[:2]]
        split = looks()
        guide = getattr(studio, '_film_guide', None)
        shot('teaching-strip')
        check('F: 替用户把两个人分开颜色，工作台上面有那一条', done and len(set(split)) == 2 and guide is not None
              and guide.strip.isVisible(), dict(looks=split, speakers=speakers))
        studio.undo_stack.undo()
        wait(900)
        check('F: 一次撤销就回去', studio.undo_stack.index() == before and len(set(looks())) == 1, looks())
        guide.show_step('translate')
        wait(1000)
        check('F: 圈出要按的按钮', guide.ring.isVisible())
        guide.fold()
        wait(500)
        check('F: 按「收起」后那一条不见', not guide.strip.isVisible())

    def translating():
        from ..local_models import local_translation
        from ..providers import llm_config
        from ..studio import studio_translation_dialog as dialogs
        from ..subtitle_rules.subtitle_translation import cue_status, records_of
        studio = window.built_page('studio')
        english = {f'{thing}掉在地上了': f'The {word} fell on the floor' for thing, word in THINGS}
        own = {cue.id: english[cue.text] for cue in studio.project.cues[:len(THINGS)]}

        class Fake:                                           # no request leaves this computer
            provider_id, model = 'check', 'check'

            def __init__(self, take):
                self.take, self.asked = take, []

            def structured_complete(self, messages, _schema, **_options):
                body = json.loads(messages[-1]['content'])
                ids, lines = body['output_ids'], [(row['id'], row['text']) for row in body['lines']]
                self.asked.append(len(ids))
                return {'items': [{'id': cue_id, 'source_head': text[:6], 'translation': english.get(text, 'Something fell')}
                                  for cue_id, text in zip(ids, self.take(ids, lines))]}

        def merges(ids, lines):
            said = [text for cue_id, text in lines if cue_id in ids]
            return said[:9] + said[10:] if len(ids) > 30 else said

        def next_line(ids, lines):
            at = [cue_id for cue_id, _text in lines]
            return [lines[(at.index(cue_id) + 1) % len(lines)][1] for cue_id in ids]

        def translate(ids, model):
            llm_config.text_ai_key_missing = lambda *_args, **_options: False
            local_translation.translation_provider = lambda *_args, **_options: model
            dialogs.load_cache, dialogs.save_cache = dict, lambda _cache: None
            studio._open_translation_dialog(scope='selected', cue_ids=ids, target='en')
            dialog = studio._translation_dialog
            wait(900)
            dialog._start()
            finished = wait(30000, lambda: dialog._thread is None and dialog._result is not None)
            wait(900)
            return dialog, finished

        ids = list(own)
        model = Fake(merges)
        dialog, finished = translate(ids[:40], model)
        shot('translation-in-place', dialog)
        kept = {cue_id: (records_of(studio.project).get(cue_id) or {}).get('text') for cue_id in ids[:40]}
        check('T: 模型把两句并成一句，40 条译文还是各在各的字幕上', finished and kept == {cue_id: own[cue_id] for cue_id in ids[:40]}
              and len(model.asked) == 3, dict(asked=model.asked, wrong=[c for c in kept if kept[c] != own[c]]))
        dialog.close()
        wait(700)
        shot('translation-workbench')
        dialog, finished = translate(ids[40:44], Fake(next_line))
        shot('translation-out-of-step', dialog)
        states = {cue_status(studio.project, cue_id, target='en') for cue_id in ids[40:44]}
        check('T: 模型一直答成下一条时算失败，写明「译文对到了别的字幕上」', finished and states == {'failed'}
              and dialog.failed_box.isVisible() and '译文对到了别的字幕上' in dialog.failed_note.text(),
              dict(states=sorted(states), note=dialog.failed_note.text()))
        dialog.close()
        wait(700)

    def bunny():
        from ..app import bunny_chat, bunny_draw_ai, bunny_sketch
        bunny_chat.ai_readiness = lambda _settings: (True, 'check')          # no request leaves this computer
        answer = json.dumps(dict(lines=['这一期有两个地方要看。'], detail=['**第一处**', '十分钟左右。'], mood='happy',
                                 draw='一块颜色'), ensure_ascii=False)
        bunny_chat.BunnyChatWorker.run = lambda worker: worker.answered.emit(answer)
        bunny_draw_ai.DrawWorker.run = lambda worker: worker.drawn.emit(DRAWING)
        window._open_bunny_chat()
        chat = getattr(window, '_bunny_chat', None)
        opened = wait(8000, lambda: getattr(window, '_bunny_chat', None) is not None and window._bunny_chat.isVisible())
        chat = window._bunny_chat
        wait(3500)
        if chat.collapsed:
            window._open_bunny_chat()
            wait(2500)
        check('B: 问问兔白靠在窗口右边', opened and not chat.collapsed and chat.height() > window.height() * .6,
              dict(chat=chat.geometry().getRect(), window=window.size().toTuple()))
        chat.ready, chat.service = True, 'check'             # she was made at the start of the program
        chat.input.setText('哪里要看？')
        chat.send()
        if not result['frozen']:                              # the browser is in the package, not in the source tree
            check('B: 她的回答写在栏里', wait(15000, lambda: len(chat.thread.body.findChildren(bunny_sketch.Sketch)) > 0))
            chat.collapse('user')
            wait(800)
            return
        sketches = lambda: [s for s in chat.thread.body.findChildren(bunny_sketch.Sketch) if s.isVisibleTo(chat.thread)]
        began = time.monotonic()
        drawn = wait(150000, lambda: any(s.view is not None and s.view.state != 'new' and not s.view.image.isNull() for s in sketches()))
        result['metrics']['drawing_s'] = round(time.monotonic() - began, 2)
        wait(1500)
        shot('bunny', chat)
        colours = set()
        for sketch in sketches():
            if sketch.view is not None and not sketch.view.image.isNull():
                image = sketch.view.image
                colours |= {image.pixelColor(x, y).name() for x in range(5, image.width() - 5, 40) for y in range(5, image.height() - 5, 20)}
        check('B: 她的回答里有画出来的图（用安装里自带的浏览器）', drawn and '#ffffff' in colours and len(colours) > 1, sorted(colours)[:8])
        chat.collapse('user')
        wait(800)

    def nest():
        from ..projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
        from ..timeline import nested_sequences as nests
        project = SubtitleProject(media=StudioMedia('film.mkv', 'film.mkv', 4000, 'film', width=64, height=36))
        project.validate()
        project.media_pool.append(MediaAsset('still', 'still.png', 'still', 'still', 4000,
                                             {'has_video': True, 'width': 64, 'height': 36, 'fps': 25.}, {'has_audio': False}))
        for number, name in enumerate('abc', 2):
            project.video_tracks.append(VideoTrack(f'V{number}', f'V{number}', [
                VideoClip(name, 'still', 0, 1000, 0, 1000, audio_enabled=False)], z_index=number - 1))
        project.validate()
        command, _info = nests.nest_command(project, ['a', 'b'], playhead_ms=0, render=lambda _project, _record: dict(
            path='nest.mkv', digest='nest', width=64, height=36, fps=25.))
        command.redo()
        layers = [(track.id, ['nest' if nests.nest_id(clip.effects) else clip.id for clip in track.clips])
                  for track in project.video_tracks[1:]]
        check('N: 两条整轨做成嵌套，留在原来的层', layers == [('V2', ['nest']), ('V4', ['c'])], layers)

    def run_all():
        app.setProperty('reduceMotion', False)          # this computer may have its own animations switched off
        window.showNormal()
        window.resize(1640, 980)
        window.activateWindow()
        wait(2000)
        shot('home')
        for step in (imports, pictures, home_words, glossary, teaching, translating, bunny, nest):
            began = time.monotonic()
            try:
                step()
            except Exception:  # noqa: BLE001
                result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
            result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
            save_result()
        page = window.built_page('studio')
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
