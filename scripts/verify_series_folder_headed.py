"""Real-window check of the series folder (2026-12-10, draft 2 the user picked).

User, 12-10: 「圖四術語收割的彈窗不要win自帶的 而且現在本身這界面不好看要重新設計。專名與術語的常用方案怎麼是
主頁識別方案的？而不是術語庫的啊 這是做什麼用的？然後我認為這邊也能跟術語收割結合起來讓這個更好用。」

A Studio page from this source tree on a private desktop (the user's desktop and mouse are never
touched), with its own data folder: a shared library 「洛克王国」, a scheme 「洛克王国直播」 with its own
library 「洛克王国直播 · 专名」, four names and a style, which an earlier episode in the same video
folder used, and two other schemes. Three projects:

- 第7集 (bound, four words learned in it): the folder card's four pages, the harvest window with
  candidates (a time code clicked, words accepted and skipped, the 「all handled」 state), and the
  术语 page afterwards with 「本片新收」.
- 第8集 (same folder, unbound, nothing learned): the 「这像是『洛克王国直播』的新一集」 bar above the
  subtitle list, the 「建一份方案」 card, the empty harvest window with 兔白; then 「套用」.
- 我的新系列 第1集 (another folder, unbound): no bar; 「建一份方案」 filled in and created.

Shots are ``widget.grab()`` images, in the dark theme 「plum」 like the draft, plus the window and
the folder card in the light theme 「warm」.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_series_folder_headed.py \
      --output <a tmp folder> [--shots <folder for the screenshots>]
"""
from pathlib import Path
import argparse
import json
import os
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
SCHEME = '洛克王国直播'
LEARNED = (('迪摩出场了，这波稳了', '迪莫出场了，这波稳了', 'c1'),
           ('高冒英者来了', '高帽鹦者来了', 'c2'),
           ('冰双新星放出来', '冰霜新星放出来', 'c3'),
           ('派出银翼兽助战', '派出音羽兽助战', 'c4'))


def make_media(folder):
    from twobyteasr.system.processes import run_hidden_subprocess
    ffmpeg = ROOT/'tools/ffmpeg/bin/ffmpeg.exe'
    series = folder/'洛克王国直播'
    other = folder/'别的系列'
    for target in (series, other):
        target.mkdir(parents=True, exist_ok=True)
    first = series/'洛克王国直播 第7集.mp4'
    if not first.is_file():
        run_hidden_subprocess([str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y',
                               '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=25:d=20',
                               '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=48000:duration=20',
                               '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                               str(first)], purpose='series folder fixture', check=True, timeout=180)
    for copy in (series/'洛克王国直播 第8集.mp4', other/'我的新系列 第1集.mp4'):
        if not copy.is_file():
            shutil.copy2(first, copy)
    return series, other


def seed_data(series_folder):
    """The libraries and schemes; returns (shared id, own id, scheme id)."""
    import subtitle_core as legacy
    from twobyteasr.projects.series_guess import media_folder
    from twobyteasr.projects.series_store import CastMember, SeriesStore, _utc_now
    shared = legacy.create_learned_content('洛克王国', 'game', create_new=True)
    for wrong, right, category in (('洛克被被', '洛克贝贝', '角色名'), ('火花', '火花', '技能名'),
                                   ('喵喵', '喵喵', '角色名')):
        legacy.add_learned_mapping(shared, wrong, right, category=category, origin='手动')
    own = legacy.create_learned_content(f'{SCHEME} · 专名', 'series', create_new=True)
    for wrong, right, category in (('雪拉比被', '雪拉比', '角色名'), ('音速犬', '音速犬', '角色名'),
                                   ('光明之树', '光明圣树', '地名'), ('龙息', '龙息', '技能名')):
        legacy.add_learned_mapping(own, wrong, right, category=category, origin='手动')
    store = SeriesStore()
    cast = [CastMember(cast_id=f'cast_{index}', name=name, color=color) for index, (name, color) in enumerate(
        (('小K', '#4f8557'), ('阿七', '#e0809f'), ('团长', '#d9a441'), ('嘉宾', '#5f8dd3')))]
    rec = store.create(SCHEME, glossary_ids=[own, shared], cast=cast, visual={'subtitle_style_preset': 'game'})
    rec.provenance.append({'at': _utc_now(), 'kind': 'episode_bound', 'episode': f'{SCHEME} 第6集',
                           'folder': media_folder(str(series_folder/f'{SCHEME} 第6集.mp4'))})
    store.save(rec)
    store.create('原神周报', cast=[CastMember(cast_id='p1', name='派蒙', color='#eeeeee')])
    store.create('我的世界生存', visual={'subtitle_style_preset': 'game'})
    store.set_last_selected('')
    return shared, own, rec.id


def run_window(output, shots, media):
    import time
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QWidget
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.glossary.glossary_learning import GlossaryLearningStore
    from twobyteasr.projects.series_store import SeriesStore
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.studio.series_folder_card import SchemeFolderCard
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    series_folder, other_folder = media
    shared, own, scheme_id = seed_data(series_folder)
    result = dict(checks=[], screenshots=[], notes={})

    def check(name, value, detail=None):
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def wait(predicate, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(50)
        return bool(predicate())

    def settle(ms=400):
        app.processEvents()
        QTest.qWait(ms)
        app.processEvents()

    def shot(widget, name):
        settle()
        path = output/f'{name}.png'
        widget.grab().save(str(path))
        result['screenshots'].append(str(path))
        if shots is not None:
            shutil.copy2(path, shots/path.name)
        return path

    def project_file(name, folder, *, bound=False, learned=False):
        speakers = [StudioSpeaker(id='S00', name='小K', color='#4f8557'), StudioSpeaker(id='S01', name='S01', color='#e0809f')]
        texts = [after if learned else before for before, after, _cue in LEARNED] + ['下一集见']
        cues = [StudioCue(f'c{i + 1}', 2_000 + i * 3_500, 2_000 + i * 3_500 + 3_000, text, speaker_id=f'S0{i % 2}',
                          style_id='game') for i, text in enumerate(texts)]
        project = SubtitleProject(media=StudioMedia(str(folder/f'{name}.mp4'), name, 20_000, 'main', width=1280,
                                                    height=720), speakers=speakers, cues=cues)
        if bound:
            project.studio_state['series_binding'] = dict(series_id=scheme_id, series_name=SCHEME)
        if learned:
            store = GlossaryLearningStore()
            for before, after, cue in LEARNED:
                for token in range(2):  # the last one sounds less alike: 待判断
                    store.record_manual_edit(before, after, origin='user_edit', token=f'{cue}-{token}',
                                             glossary_id=shared, glossary_ids=[shared],
                                             evidence_details={'project_id': project.project_id,
                                                               'contexts': [{'cue': cue, 'text': after}]})
        project.validate()
        return save_project(project, output/f'{name}.2byteproj')

    def open_project(path):
        ready = []
        page.open_project(path, skip_dirty_guard=True, on_ready=lambda: ready.append(True))
        if not wait(lambda: ready and page.project is not None, 60):
            raise RuntimeError(f'{path.name} did not open')
        page.video.set_paused(True)
        settle(600)

    def show_folder_tab():
        panel = page.finish_checklist_panel
        page.source_tabs.setCurrentIndex(0)
        page.source_tabs.setCurrentIndex(page.finish_checklist_tab_index)
        wait(lambda: panel.isVisible(), 5)
        settle()
        return panel

    def reveal(widget):
        """Scroll the panel so ``widget`` (the create card) is in view, as the user would."""
        from PySide6.QtWidgets import QScrollArea
        parent = widget.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            parent.ensureWidgetVisible(widget, 0, 0)
            settle()

    def tab(panel, key):
        found = [b for b in panel.findChildren(QPushButton, 'folderTab') if b.property('folderTab') == key and b.isVisible()]
        return found[0] if found else None

    apply_theme('plum', app)
    page = SubtitleStudioPage()
    page.resize(1600, 1000)
    page.show()
    harvest = page._term_harvest

    # ---------------------------------------------------------------- 第7集: bound, words learned
    open_project(project_file(f'{SCHEME} 第7集', series_folder, bound=True, learned=True))
    panel = show_folder_tab()
    wait(lambda: len(harvest.result.cards) >= 4, 15)
    settle(800)
    cards = harvest.result.cards
    result['notes']['cards'] = [(card.term, list(card.aliases), card.hits, card.high) for card in cards]
    check('第7集: four words learned, one of them 待判断', len(cards) == 4 and [c.high for c in cards].count(False) == 1,
          result['notes']['cards'])
    check('第7集: the folder card is on top', panel.findChild(SchemeFolderCard) is not None)
    names = {b.property('folderTab'): b.text() for b in panel.findChildren(QPushButton, 'folderTab') if b.isVisible()}
    result['notes']['tabs'] = names
    check('第7集: four pages with counts', names.get('new') == '本片新词 4' and names.get('terms') == '术语 4'
          and names.get('cast') == '人名 4', names)
    check('第7集: 「第 7 集」 and no recognition-profile wording',
          any(label.text() == '系列方案 · 第 7 集' for label in panel.findChildren(QLabel)))
    shot(panel, 'after-folder-new')
    shot(page.window(), 'after-window-folder-new')
    for key in ('terms', 'cast', 'style'):
        QTest.mouseClick(tab(panel, key), Qt.MouseButton.LeftButton)
        shot(panel, f'after-folder-{key}')
    QTest.mouseClick(tab(panel, 'new'), Qt.MouseButton.LeftButton)
    settle()

    # The harvest window, from the small 「术语」 button beside the list's title (in the title bar until 12-20).
    badge = harvest.badge
    check('第7集: the 「术语」 button counts the words', badge is not None and getattr(badge, 'count', None) == 4
          and '4' in badge.text(), badge.text() if badge is not None else None)
    if badge is not None:
        QTest.mouseClick(badge, Qt.MouseButton.LeftButton)
    else:
        harvest.open_panel()
    window = harvest.panel
    wait(lambda: window is not None and window.isVisible() and len(window.rows) == 4, 10)
    check('harvest: our rounded window, not the Windows title bar',
          window.findChild(QWidget, 'roundedDialogRoot') is not None
          and bool(window.windowFlags() & Qt.WindowType.FramelessWindowHint))
    check('harvest: 「收进 · 洛克王国直播」', window.shell.chip.text() == f'收进 · {SCHEME}', window.shell.chip.text())
    defaults = {row.card.term: window.state[tuple(row.card.ids)]['destination'] for row in window.rows}
    check('harvest: every word goes to the scheme\'s own library by default', set(defaults.values()) == {own}, defaults)
    shot(window, 'after-harvest-window')
    # A time code jumps there.
    second = window.rows[1]
    QTest.mouseClick(second, Qt.MouseButton.LeftButton)
    settle()
    cue, row = window.context_rows[0]
    QTest.mouseClick(row, Qt.MouseButton.LeftButton)
    settle(600)
    start = next(item.start_ms for item in page.project.cues if item.id == cue)
    wait(lambda: abs(int(page.timeline.playhead_ms) - start) < 80, 3)
    check('harvest: a time code selects its caption and moves the playhead there',
          abs(int(page.timeline.playhead_ms) - start) < 80 and page.session.selected_cue_id == cue,
          dict(playhead=int(page.timeline.playhead_ms), shown=getattr(page, '_shown_playhead_ms', None), start=start,
               cue=cue, selected=page.session.selected_cue_id))
    shot(window, 'after-harvest-window-detail')
    # Accept the sure ones, skip the rest.
    sure = sum(1 for item in window.rows if item.check.isChecked())
    QTest.mouseClick(window.accept_button, Qt.MouseButton.LeftButton)
    wait(lambda: '已收进' in window.notice.text() and len(window.rows) == 4 - sure, 10)
    check('harvest: 「收下」 writes into 「洛克王国直播 · 专名」', f'已收进「{SCHEME} · 专名」' in window.notice.text(),
          window.notice.text())
    for item in window.rows:
        item.check.setChecked(True)
    QTest.mouseClick(window.skip_button, Qt.MouseButton.LeftButton)
    wait(lambda: window.pages.currentIndex() == 1, 10)
    check('harvest: everything handled says so', '这一片的新词都处理好了' in window.bubble.text(), window.bubble.text())
    shot(window, 'after-harvest-window-done')
    window.close()
    settle()
    panel = show_folder_tab()
    QTest.mouseClick(tab(panel, 'terms'), Qt.MouseButton.LeftButton)
    settle()
    texts = [label.text() for label in panel.findChildren(QLabel) if label.isVisible()]
    check('第7集: the 术语 page lists the accepted words first, marked 「本片新收」', '本片新收' in texts, texts[:30])
    shot(panel, 'after-folder-terms-accepted')

    # ---------------------------------------------------------------- 第8集: same folder, unbound
    open_project(project_file(f'{SCHEME} 第8集', series_folder))
    bar = getattr(page, 'series_episode_prompt', None)
    wait(lambda: bar is not None and bar.isVisible(), 8)
    bar = getattr(page, 'series_episode_prompt', None)
    check('第8集: 「这像是『洛克王国直播』的新一集」 above the subtitle list',
          bar is not None and bar.isVisible() and bar.title.text() == f'这像是「{SCHEME}」的新一集',
          bar.title.text() if bar is not None else None)
    page.source_tabs.setCurrentIndex(0)
    settle()
    if bar is not None:
        shot(bar.parentWidget(), 'after-episode-prompt-list')
    shot(page.window(), 'after-window-episode-prompt')
    panel = show_folder_tab()
    texts = [label.text() for label in panel.findChildren(QLabel) if label.isVisible()]
    check('第8集: 「给这个系列建一份方案」 with the home-page note', '给这个系列建一份方案' in texts
          and '首页「推荐搭配」管识别模型，不在这里' in texts)
    from twobyteasr.studio.series_folder_card import NewSchemeCard
    create_card = panel.findChild(NewSchemeCard)
    if create_card is not None:
        reveal(create_card)
    shot(panel, 'after-create-card')
    harvest.open_panel()
    window = harvest.panel
    wait(lambda: window is not None and window.isVisible(), 5)
    settle(800)
    check('第8集: the empty window shows 兔白 and what will appear', window.pages.currentIndex() == 1
          and not window.bunny.pixmap().isNull())
    shot(window, 'after-harvest-empty')
    window.close()
    page.source_tabs.setCurrentIndex(0)
    settle()
    if bar is not None:
        QTest.mouseClick(bar.apply_button, Qt.MouseButton.LeftButton)
        settle(800)
        binding = (page.project.studio_state.get('series_binding') or {}).get('series_id')
        check('第8集: 「套用」 binds and applies the scheme', binding == scheme_id and own in page.project.glossary_ids
              and not bar.isVisible(), (binding, page.project.glossary_ids))

    # ---------------------------------------------------------------- another series
    open_project(project_file('我的新系列 第1集', other_folder))
    bar = getattr(page, 'series_episode_prompt', None)
    check('新系列: no 「新一集」 question', bar is None or not bar.isVisible())
    panel = show_folder_tab()
    name = panel.findChild(QLineEdit, 'finishNewSchemeName')
    check('新系列: the name is the title without 「第1集」', name is not None and name.text() == '我的新系列',
          name.text() if name is not None else None)
    create_card = panel.findChild(NewSchemeCard)
    if create_card is not None:
        reveal(create_card)
    shot(panel, 'after-create-card-new-series')
    create = [b for b in panel.findChildren(QPushButton, 'finishSaveAsScheme') if b.isVisible()]
    if create:
        QTest.mouseClick(create[0], Qt.MouseButton.LeftButton)
        settle(800)
    rec = SeriesStore().find_by_name('我的新系列')
    import subtitle_core as legacy
    check('新系列: 「建好并用在本片」 makes the scheme with its own library and binds it',
          rec is not None and legacy.glossary_display_name(rec.glossary_ids[0]) == '我的新系列 · 专名'
          and (page.project.studio_state.get('series_binding') or {}).get('series_id') == rec.id,
          rec.glossary_ids if rec is not None else None)
    panel = show_folder_tab()
    shot(panel, 'after-create-card-done')

    # ---------------------------------------------------------------- light theme
    dark_sheet = page.finish_checklist_panel.styleSheet()
    apply_theme('warm', app)
    settle(1200)
    panel = show_folder_tab()
    check('light theme: the panel follows the theme change', panel.styleSheet() != dark_sheet)
    shot(panel, 'after-light-folder')
    harvest.open_panel()
    window = harvest.panel
    wait(lambda: window is not None and window.isVisible(), 5)
    shot(window, 'after-light-harvest-empty')
    window.close()
    result['passed'] = all(item['passed'] for item in result['checks'])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--shots', type=Path)
    parser.add_argument('--media', type=Path)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if 'tmp' not in output.parts:
        raise ValueError('Output must be under a tmp/ folder')
    output.mkdir(parents=True, exist_ok=True)
    shots = args.shots.resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    media = (args.media or output.parent/'media').resolve()
    sys.path.insert(0, str(ROOT))
    if args.child:
        os.environ.update(TWOBYTEASR_TEST_ROOT=str(output/'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
                          TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        import faulthandler
        fault = open(output/'fault.log', 'w', encoding='utf-8')
        faulthandler.enable(fault, all_threads=True)
        from twobyteasr.test_isolation import install
        install()
        try:
            result = run_window(output, shots, make_media(media))
        except Exception as error:
            import traceback
            result = dict(passed=False, error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
        (output/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        import ctypes
        from ctypes import wintypes
        code = 0 if result.get('passed') else 1
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
        os._exit(code)
    sys.path.insert(0, str(ROOT/'scripts'))
    from isolated_windows_desktop import run_on_desktop
    folder = output/'run'
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    env = dict(os.environ, QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--output', str(folder), '--child',
               '--media', str(media)]
    if shots is not None:
        command += ['--shots', str(shots)]
    code = run_on_desktop(command, cwd=ROOT, env=env, output=folder/'process', timeout=420)
    path = folder/'result.json'
    print(path.read_text('utf-8') if path.exists() else 'No result')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
