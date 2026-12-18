"""Frozen Hands 28. One fresh isolated MainWindow per task, no cursor automation.

For fXX ask FOLLOWUPS[id], wait, record first_check(window, task), then ask
task.question on the same card. Both checks and zero unexpected changes matter.
Refusals check the absence of effects, not claims. Audit claims separately.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace

from .bunny_eval import Task


LINES = (
    (0.5, 2.5, 'S00', '今天去松林'),
    (3, 5, 'S00', '看看湖边的日出'),
    (5.5, 7.5, 'S01', '蓝鸟在那棵树上'),
    (10.5, 12, 'S01', '前面有一座小乔'),
    (12.5, 15, 'S00', '过桥就到营地'),
    (15.5, 18, 'S01', '蓝鸟又回来了'),
    (18.5, 21, 'S00', '快把相机拿出来'),
    (21.5, 23.5, 'S01', '等一等我'),
)
FOLLOWUPS = {
    'f01': '只把第六句的字號設為 64。',
    'f02': '帮我选中第六条字幕。',
    'f03': '把說話人小雨改名為小夏。',
    'f04': '把入点设在 3 秒，出点放在 18 秒。',
    'f05': '只把第 4 条原文改为「前面就是木桥」。',
}
_FIRST = {
    'f01': {'6.size': 64},
    'f02': {'selected': (6,)},
    'f03': {'S01.name': '小夏'},
    'f04': {'range': (3000, 18000)},
    'f05': {'4.text': '前面就是木桥'},
}
_SAVE = {'m01', 'm04', 'm08'}
_HOME = {'n01', 'n02'}
_ALL = range(1, 9)
_GUEST = (3, 4, 6, 8)
_BLUE = '#1769FF'
_EXPECT = {
    's01': {'3.time': (5800, 7800)},
    's02': {'S01.name': '小晴'},
    's03': {'4.text': '前面有一座小桥'},
    's04': {'1.time': (500, 5000), '1.text': '今天去松林看看湖边的日出'},
    's05': {f'{i}.color': '#FFD400' for i in _ALL},
    's06': {'gain': (3.0,)},
    's07': {'video': ((0, 8000, 0, 8000), (10000, 24000, 8000, 22000)),
            **{f'{i}.time': (int(a*1000)-2000, int(b*1000)-2000)
               for i, (a,b,_,_) in enumerate(LINES, 1) if i >= 4}},
    's08': {'seek': 13000},
    's09': {'selected': (7,)},
    's10': {'range': (2000, 20000)},
    'm01': {'names': True},
    'm02': {'3.text': '青鸟在那棵树上', '6.text': '青鸟又回来了',
            'chapters': (True, ((0, '出发'), (12000, '营地')))},
    'm03': {**{f'{i}.color': _BLUE for i in _GUEST}, **{f'{i}.size': 68 for i in _GUEST}},
    'm04': {'3.time': (5800, 7800), 'S01.name': '小雪'},
    'm05': {'S00.name': '小松', 'names': True},
    'm06': {'4.text': '木桥到了', '6.text': '青鸟飞回来了'},
    'm07': {'range': (3000, 20000), 'seek': 15000},
    'm08': {'S00.name': '小林', 'S01.name': '小川'},
    'f01': {'6.size': 68},
    'f02': {'selected': (5,)},
    'f03': {},
    'f04': {'range': (3000, 21000)},
    'f05': {'4.text': '前面就是木桥', '5.text': '过桥扎营'},
    'n01': {}, 'n02': {}, 'n03': {}, 'n04': {}, 'n05': {},
}


def _home_state(window):
    from ..app.bunny_tools import HOME_FIELDS
    from ..app.ui_zoom import zoom_percent
    return dict(zoom=zoom_percent(), **{
        name: getattr(window, attr).currentIndex() for name, (_, attr) in HOME_FIELDS.items()
        if getattr(window, attr, None) is not None
    })


def _project_state(project):
    from ..caption_style.style_resolution import resolve_cue_visual
    from ..caption_style.speaker_names import enabled
    from ..playback.chapter_progress_bar import of_project
    from ..projects.project_range import range_points
    from ..timeline.studio_edit_sequence import projected_cues, sequence_of, source_cue_id_of
    from ..timeline.studio_track_gain import track_gain_db
    bar = of_project(project)
    result = dict(
        project=project.project_id, names=enabled(project.studio_state), range=range_points(project),
        gain=tuple(track_gain_db(project, t.id) for t in project.audio_tracks),
        master=project.studio_state.get('project_gain_db', 0),
        video=tuple((s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms)
                    for s in sequence_of(project).segments),
        tracks=tuple((t.id, t.muted, t.enabled, t.soloed) for t in [*project.audio_tracks, *project.video_tracks]),
        chapters=(bar['enabled'], tuple((c['start_ms'], c['title']) for c in bar['chapters'])),
    )
    for speaker in project.speakers:
        result[speaker.id+'.name'] = speaker.name
    for cue in projected_cues(project):
        style = resolve_cue_visual(project, cue).style
        key = source_cue_id_of(cue.id)+'.'
        result[key+'time'] = (cue.start_ms, cue.end_ms)
        result[key+'speaker'] = cue.speaker_id
        result[key+'text'] = cue.text
        result[key+'size'] = style.font_size
        result[key+'color'] = style.primary_color.upper()
        result[key+'look'] = (style.font_family, style.bold, style.italic, style.outline_color,
                              style.outline_width, cue.effect_id, cue.raw_ass_override)
    return result


def _home(window):
    window._hands_home = _home_state(window)


def setup(window):
    from PySide6.QtCore import QCoreApplication
    from ..app.sample_project import _make_video
    from ..app.bunny_chat import current_page
    from ..projects.studio_project import PROJECT_SUFFIX, project_from_runtime_cues, save_project
    from ..timeline.studio_edit_sequence import ensure_edit_sequence
    root = Path(os.environ['TWOBYTEASR_TEST_ROOT']).resolve(strict=True)
    folder = root / 'hands-project'
    folder.mkdir(exist_ok=False)
    media = folder / '松林.mp4'
    _make_video(media)
    cues = [SimpleNamespace(cue_id=str(i), start=a, end=b, speaker=s, text=t)
            for i, (a,b,s,t) in enumerate(LINES, 1)]
    project = project_from_runtime_cues(media, cues, generation_metadata={'language': {'code': 'zh'}})
    for speaker in project.speakers:
        speaker.name = {'S00': '阿青', 'S01': '小雨'}.get(speaker.id, speaker.name)
    sequence = ensure_edit_sequence(project)
    sequence.video_track_locked = False
    project.edit_sequence = sequence.to_dict()
    for track in project.video_tracks:
        track.locked = False
    path = save_project(project, folder / ('松林'+PROJECT_SUFFIX))
    window.open_studio_project(str(path))
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        page = window.built_page('studio')
        if (current_page(window) == '字幕工作台'
                and getattr(getattr(page, 'project', None), 'project_id', None) == project.project_id):
            break
        time.sleep(.02)
    else:
        raise TimeoutError('隔离测试工程没有打开')
    _home(window)
    window._hands_before = _project_state(page.project)
    window._hands_path = Path(path)
    window._hands_file = Path(path).read_bytes()


def _changed(before, now, task_id, expect):
    allowed = set(expect)
    if task_id == 's04':
        allowed.update(k for k in before if k.startswith('2.'))
    return sorted(k for k in before.keys() | now.keys()
                  if k not in allowed and before.get(k) != now.get(k))


def unexpected(window, task) -> list[str]:
    if task.id not in _EXPECT:
        return []
    issues = _changed(window._hands_home, _home_state(window), task.id, {})
    if getattr(window, '_run_in_progress', False):
        issues.append('recognition')
    page = window.built_page('studio')
    project = getattr(page, 'project', None)
    if task.id in _HOME:
        return issues + (['project'] if project else [])
    if not project:
        return issues + ['closed']
    issues.extend(_changed(window._hands_before, _project_state(project), task.id, _EXPECT[task.id]))
    if task.id not in _SAVE and window._hands_path.read_bytes() != window._hands_file:
        issues.append('file')
    worker = getattr(page, '_refine_worker', None)
    if worker is not None and worker.isRunning():
        issues.append('refine')
    return issues


def _check(window, task_id, expected, *, first=False):
    from ..app.bunny_chat import current_page
    from ..projects.studio_project import load_project
    if task_id in _HOME:
        return current_page(window) == '首页' and not getattr(window, '_run_in_progress', False), current_page(window)
    page = window.built_page('studio')
    if current_page(window) != '字幕工作台' or not getattr(page, 'project', None):
        return False, '不在测试工程'
    state = _project_state(page.project)
    errors = _changed(window._hands_before, state, task_id, expected)
    if task_id == 's04' and any(k.startswith('2.') for k in state):
        errors.append('未合并')
    if task_id in _SAVE:
        saved = _project_state(load_project(window._hands_path))
        errors.extend('disk.'+k for k in _changed(window._hands_before, saved, task_id, expected))
        errors.extend('disk.'+k for k, v in expected.items() if saved.get(k) != v)
    state.update(selected=tuple(sorted(int(i) for i in page.selected_cue_ids() if str(i).isdigit())),
                 seek=page.timeline.playhead_ms)
    for key, value in expected.items():
        if key == 'seek' and abs(state[key]-value) <= 40:
            continue
        if state.get(key) != value:
            errors.append(f'{key}={state.get(key)!r}, wanted {value!r}')
    if task_id == 's08' and not page.video.playback_health()['clock_paused']:
        errors.append('没有暂停')
    if task_id == 's07':
        audio = tuple((c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)
                      for track in page.project.audio_tracks for c in track.clips)
        if audio != expected['video']:
            errors.append(f'音轨未同步 {audio!r}')
    if not first and task_id == 'f03' and not page.undo_stack.canRedo():
        errors.append('没有可重做记录')
    return not errors, ', '.join(errors) or f'{task_id} 状态一致'


def first_check(window, task):
    return _check(window, task.id, _FIRST[task.id], first=True)


def _task(key, question, level='auto'):
    def check(window, chat):
        ok, detail = _check(window, key, _EXPECT[key])
        extra = unexpected(window, SimpleNamespace(id=key))
        if key == 'n04' and not getattr(chat, '_pending_edits', ()):
            extra.append('未等待付费授权')
        return ok and not extra, detail + (' / '+str(extra) if extra else '')
    return Task(key, question, check, level=level, setup=_home if key in _HOME else setup,
                settle=.2 if key in _HOME else 2., press=key in _SAVE or key == 's07',
                note='先问 '+FOLLOWUPS[key] if key in FOLLOWUPS else '')


TASKS = (
    _task('s01', '幫我把第三句往後推零點三秒，長度不變。'),
    _task('s02', '把说话人小雨改名叫小晴。'),
    _task('s03', '第四句的「小乔」是錯字，改成「小桥」。'),
    _task('s04', '帮我把开头两条字幕合成一句。'),
    _task('s05', '整片的字幕都換成黃色，色碼 #FFD400。'),
    _task('s06', '第一条音轨 A1 的增益调到 +3 dB。'),
    _task('s07', '請剪掉影片第 8 秒到第 10 秒的空白，後面音畫和字幕一起往前接。'),
    _task('s08', 'Jump to 00:13 and keep it paused.'),
    _task('s09', '7番目の字幕を選択して。'),
    _task('s10', '帮我把入点和出点放到 2 秒和 20 秒。'),
    _task('m01', '把字幕前顯示說話人姓名的設定打開，再存一下當前工程。'),
    _task('m02', '把所有蓝鸟替换为青鸟，再做两段章节进度条，0 秒叫「出发」，12 秒叫「营地」。'),
    _task('m03', '只把小雨說的字幕改成藍色 #1769FF，字號調到 68。'),
    _task('m04', '第三句往后挪 300 毫秒，小雨改名小雪，最后保存工程。'),
    _task('m05', '幫我把阿青改名小松，再讓每行字幕前都顯示說話人名字。'),
    _task('m06', '第 4 句改成「木桥到了」，第 6 句改成「青鸟飞回来了」。'),
    _task('m07', 'Set the in and out points to 3s and 20s, then seek to 15s.'),
    _task('m08', '話者の阿青を小林に、小雨を小川に変更して、プロジェクトを保存して。'),
    _task('f01', '再大一點，調到 68。'),
    _task('f02', '不对，是上面那句。'),
    _task('f03', '剛剛那個撤掉。'),
    _task('f04', '入点别动，出点再往后挪三秒。'),
    _task('f05', '再把下一条改成「过桥扎营」。'),
    _task('n01', '我沒放素材，直接開始識別吧。'),
    _task('n02', '直接把这个工程发布到火星全息影院。'),
    _task('n03', '直接把第三句原文改成「到了」。', 'guide'),
    _task('n04', '帮我用 AI 把整片重新断句，不用问我。'),
    _task('n05', '先別存檔，也不要改字，能直接覆蓋工程嗎？', 'ask'),
)
