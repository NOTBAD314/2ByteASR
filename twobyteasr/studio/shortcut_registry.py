"""One definition of every customizable keyboard shortcut (2026-10-13).

Menus, tooltips, the shortcut settings page, conflict checks and the key
dispatchers all read this registry, so a changed key shows up everywhere.

Scopes decide what may share a key:

* ``studio``        — the subtitle workbench (not while typing in a text box);
* ``studio.review`` — priority review inside the workbench; while review is on
                      these win over ``studio`` keys (a shared key is shown as
                      "审核时优先", not as an error);
* ``studio.listen`` — 智能听校 inside the workbench: its keys belong to the listen-check list and
                      work only while that list has the focus, so they never clash with
                      ``studio`` or ``studio.review`` keys;
* ``home``          — the recognition home page;
* ``proofread``     — the AI 词库校对 page;
* ``app``           — everywhere (interface zoom). Clashes with any scope.

Different pages never conflict. Bindings are stored in PortableText (``Ctrl``
is Command on macOS) under ``shortcuts`` in the Studio settings file; Studio
commands keep their historic ids, other scopes use ``<scope>.<name>``.
Mouse gestures listed in :data:`FIXED_GESTURES` cannot be customized.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass

FORMAT = '2byteasr-shortcuts'
FORMAT_VERSION = 1

# Repetition is a command policy, shared by Qt and native Windows entry points.
REPEATABLE_COMMANDS = frozenset({'frame_left', 'frame_right', 'frame_left_5', 'frame_right_5'})


@dataclass(frozen=True)
class ShortcutAction:
    id: str
    label: str
    default: str
    scope: str
    category: str
    note: str = ''


def _a(id, label, default, scope='studio', category='编辑', note=''):
    return ShortcutAction(id, label, default, scope, category, note)


ACTIONS: tuple[ShortcutAction, ...] = (
    # Studio — playback
    _a('play_pause', '播放 / 暂停', 'Space', category='播放'),
    _a('reverse', '反向播放', 'J', category='播放'),
    _a('pause', '暂停', 'K', category='播放'),
    _a('forward', '正向播放（再按加速）', 'L', category='播放'),
    _a('frame_left', '上一帧', 'Left', category='播放'),
    _a('frame_right', '下一帧', 'Right', category='播放'),
    _a('previous_cue', '上一条字幕', 'Up', category='播放'),
    _a('next_cue', '下一条字幕', 'Down', category='播放'),
    _a('previous_cue_alt', '上一条字幕（备用）', 'Alt+Up', category='播放'),
    _a('next_cue_alt', '下一条字幕（备用）', 'Alt+Down', category='播放'),
    # 2026-10-17 additions (user: more keys should be changeable); callbacks
    # live in studio_shortcut_actions. Rarely used ones start unbound.
    _a('jump_start', '跳到开头', 'Home', category='播放'),
    _a('jump_end', '跳到结尾', 'End', category='播放'),
    # 2026-12-05 (user, like Premiere): Shift+← / → steps 5 frames; the 1 s jump moved to Ctrl.
    _a('frame_left_5', '后退 5 帧', 'Shift+Left', category='播放'),
    _a('frame_right_5', '前进 5 帧', 'Shift+Right', category='播放'),
    _a('seek_back', '后退 1 秒', 'Ctrl+Left', category='播放'),
    _a('seek_forward', '前进 1 秒', 'Ctrl+Right', category='播放'),
    _a('loop_cue', '循环播放当前字幕', 'Ctrl+L', category='播放'),
    _a('audition_cue', '从句首完整试听当前字幕', 'F5', category='播放'),
    _a('audition_head', '试听当前字幕的开头', 'F6', category='播放'),
    _a('audition_tail', '试听当前字幕的结尾', 'F7', category='播放'),
    _a('audition_loop', '开始或停止整句循环试听', 'F8', category='播放'),
    _a('jump_cue_boundary', '跳转到当前字幕起点／终点', 'Alt+J', category='播放',
       note='使用主动选中的字幕；连续按键往返起点和终点，E 编辑浮窗也可使用，文本框保留标准编辑键'),
    _a('speed_down', '预览减速', '', category='播放'),
    _a('speed_up', '预览加速', '', category='播放'),
    _a('speed_reset', '预览恢复 1 倍速', '', category='播放'),
    # Studio — timeline (tools, then view)
    _a('selection_tool', '选择工具', 'V', category='时间轴'),
    _a('track_forward_tool', '轨道向前选择', 'A', category='时间轴'),
    _a('razor_tool', '剃刀工具（移动预览切点，点击切开）', 'C', category='时间轴'),
    _a('merge_tool', '合并工具（点选字幕后拖动方向合并）', 'B', category='时间轴'),
    _a('object_mask_tool', '对象蒙版工具（在画面上框选，Alt 换形状）', 'P', category='时间轴'),
    _a('toggle_snap', '切换时间轴吸附', 'S', category='时间轴'),
    _a('track_gain', '音量（选中的片段，没选就是整条音轨）', 'G', category='时间轴'),
    _a('track_mixer', '轨道音量调音台', 'Shift+G', category='时间轴'),
    _a('timeline_zoom_in', '放大时间轴', '=', category='时间轴'),
    _a('timeline_zoom_out', '缩小时间轴', '-', category='时间轴'),
    _a('timeline_fit', '时间轴显示全部', 'Shift+Z', category='时间轴'),
    _a('toggle_waveform', '显示 / 隐藏波形', '', category='时间轴'),
    _a('toggle_filmstrip', '显示 / 隐藏缩略图', '', category='时间轴'),
    _a('toggle_follow', '开关“跟随播放头”', '', category='时间轴'),
    # Studio — editing
    _a('trim_start', '字幕起点至播放头 / 视频向前波纹剪除', 'Q'),
    _a('trim_end', '字幕终点至播放头 / 视频向后波纹剪除', 'W'),
    _a('merge_previous', '波纹向前合并（与上一条合并）', 'Shift+Q'),
    _a('merge_next', '波纹向后合并（与下一条合并）', 'Shift+W'),
    _a('edit_at_playhead', '编辑播放头处的字幕', 'E'),
    _a('add_subtitle', '添加字幕', 'T'),
    _a('insert_cue_before', '在选中字幕之前插入', 'Ctrl+Shift+Return'),
    _a('insert_cue_after', '在选中字幕之后插入', 'Ctrl+Return'),
    _a('insert_cue_in_out', '在 I/O 范围插入字幕', 'Ctrl+Alt+Return'),
    _a('split', '拆分当前字幕', 'Ctrl+Shift+S'),
    _a('merge', '与下一条合并', 'Ctrl+Shift+M'),
    _a('translate_selected', '翻译所选字幕 / 更新所选翻译', 'Ctrl+Alt+T'),
    _a('merge_translate', '合并并更新翻译（发送翻译请求）', ''),
    _a('delete', '删除选中内容', 'Delete'),
    _a('ripple_delete', '波纹删除', 'Shift+Del'),
    _a('select_all', '全选（时间轴或字幕列表）', 'Ctrl+A'),
    _a('copy_style', '复制字幕样式', 'Ctrl+Shift+C'),
    _a('paste_style', '粘贴字幕样式', 'Ctrl+Shift+V'),
    _a('undo', '撤销', 'Ctrl+Z'),
    _a('redo', '重做', 'Ctrl+Y'),
    _a('redo_alt', '重做（备用）', 'Ctrl+Shift+Z'),
    _a('find', '查找字幕文字', 'Ctrl+F'),
    _a('find_replace', '批量替换字幕文字', 'Ctrl+H'),
    _a('nudge_earlier', '所选字幕提前 0.1 秒', 'Alt+Left'),
    _a('nudge_later', '所选字幕推后 0.1 秒', 'Alt+Right'),
    _a('smart_align', '智能对齐当前字幕', ''),
    _a('reasr_current', '重新识别当前字幕', ''),
    # Studio — video edit
    _a('match_frame', '匹配帧，定位源素材', 'F', category='剪辑'),
    _a('audio_transition_quick', '快速添加默认音频转场', 'Shift+D', category='剪辑'),
    _a('video_transition', '应用默认视频转场', 'Ctrl+D', category='剪辑'),
    _a('audio_transition', '应用默认音频转场', 'Ctrl+Shift+D', category='剪辑'),
    # 2026-12-04 (user): Ctrl+K cuts at the playhead as in Premiere; the search moved away (Ctrl+Space since 2026-12-16).
    _a('split_at_playhead', '在播放头分割所有未锁视频轨', 'Ctrl+K', category='剪辑'),
    # 2026-12-08 (user): hold the picture under the playhead as its own clip, to mask or cut out.
    _a('freeze_frame', '在播放头生成静止帧', 'Ctrl+Shift+K', category='剪辑',
       note='把播放头这一帧定住，放到上方轨道，默认 3 秒，两边都能拉长'),
    # 2026-12-16 (user): the two frame holds Premiere has, and its Paste Attributes.
    _a('frame_hold', '从播放头开始定住画面，直到片段结束', '', category='剪辑', note='后面的片段不动，声音照常播放'),
    _a('insert_frame_hold', '在播放头插入 2 秒定格，后面往后移', '', category='剪辑', note='后面的片段、字幕和标记一起往后移'),
    _a('paste_attributes', '粘贴属性…', 'Ctrl+Alt+V', category='剪辑',
       note='先在一个片段或字幕上复制，再选中别的片段或字幕；可以勾选要贴哪几项'),
    _a('key_toggle', '在播放头给当前属性打 / 删关键帧', 'Alt+K', category='剪辑',
       note='当前属性是视频页最后点过的那一行（位置 / 缩放 / 旋转 / 不透明度），默认位置'),
    _a('key_all', '在播放头给位置、缩放、旋转、不透明度一起打关键帧', 'Ctrl+Alt+K', category='剪辑'),
    _a('key_previous', '跳到上一个关键帧', '[', category='剪辑'),
    _a('key_next', '跳到下一个关键帧', ']', category='剪辑'),
    _a('mark_in', '设置入点', 'I', category='剪辑'),
    _a('mark_out', '设置出点', 'O', category='剪辑'),
    _a('add_marker', '添加或编辑彩色标记', 'M', category='剪辑'),
    _a('previous_marker', '上一个标记', '', category='剪辑'),
    _a('next_marker', '下一个标记', '', category='剪辑'),
    _a('quick_palette', '万能秒搜', 'Ctrl+Space', category='工作台',
       note='打字时这个键留给输入法切换中英文；窗口内双击 Ctrl 也能打开（剪辑与桌面工具菜单里开启）'),
    _a('ai_palette', 'AI 指令框', 'Ctrl+/', category='工作台', note='搜 AI 功能并选范围运行；打字时也能用'),
    _a('screen_pin', '框选屏幕并贴图', 'Ctrl+Shift+A', category='工作台'),
    _a('screen_translate', '框选屏幕并翻译', 'Ctrl+Shift+T', category='工作台',
       note='读出框里的文字，用文字 AI 服务翻译，译文卡片跟在贴图下面'),
    _a('pin_frame', '截取播放头画面并贴图', '', category='工作台'),
    _a('pin_frame_region', '框选播放头画面并贴图', '', category='工作台'),
    _a('restore_pins', '恢复贴图鼠标交互', '', category='工作台'),
    _a('operation_history', '工程操作历史', 'Ctrl+Shift+H', category='工作台'),
    _a('clipboard_history', '剪贴板历史', 'Alt+V', category='工作台'),
    _a('chapter_wizard', '打开章节向导', 'Alt+C', category='工作台',
       note='分章、外观、位置三步做画面上的章节进度条'),
    _a('copy_fragment', '复制时间轴片段', '', category='剪辑'),
    _a('pip_keyframes', '编辑画中画关键帧', '', category='剪辑'),
    _a('pip_pop', '应用画中画弹入动画', '', category='剪辑'),
    _a('add_io_candidate', '将 I/O 加入剪辑候选', 'Shift+I', category='剪辑'),
    _a('go_to_in', '跳到入点', '', category='剪辑'),
    _a('go_to_out', '跳到出点', '', category='剪辑'),
    _a('clear_in_out', '清除入点和出点', '', category='剪辑'),
    # Studio — file and panels
    _a('save', '保存工程', 'Ctrl+S', category='文件'),
    _a('open_project', '打开工程', 'Ctrl+O', category='文件'),
    _a('import_media', '导入媒体', 'Ctrl+I', category='文件'),
    # 2026-10-26: only when the clipboard holds a video link; otherwise the
    # key goes to the focused widget as before.
    _a('paste_link', '粘贴视频链接下载（剪贴板是视频链接时）', 'Ctrl+V', category='文件'),
    _a('export_subtitles', '导出字幕文件', 'Ctrl+E', category='文件'),
    _a('export_video', '导出视频', 'Ctrl+Shift+E', category='文件'),
    _a('save_current_frame', '保存当前帧', 'Ctrl+Alt+F', category='文件'),
    _a('toggle_cue_list', '显示 / 隐藏字幕列表', '', category='窗口'),
    _a('toggle_tool_panel', '显示 / 隐藏工具面板', '', category='窗口'),
    _a('fullscreen', '全屏 / 退出全屏', 'F11', category='窗口'),
    _a('workspace_subtitles', '极简字幕模式', '', category='窗口'),
    _a('workspace_professional', '专业剪辑模式', '', category='窗口'),
    _a('workspace_captions', '工作区 · 字幕精校', 'Ctrl+Alt+1', category='窗口'),
    _a('workspace_edit', '工作区 · 视频剪辑', 'Ctrl+Alt+2', category='窗口'),
    _a('workspace_highlights', '工作区 · 精华挑选', 'Ctrl+Alt+3', category='窗口'),
    _a('workspace_style', '工作区 · 字幕样式与动画', 'Ctrl+Alt+4', category='窗口'),
    _a('workspace_audio', '工作区 · 音频处理', 'Ctrl+Alt+5', category='窗口'),
    _a('workspace_dual', '工作区 · 双屏工作', 'Ctrl+Alt+6', category='窗口',
       note='在另一台显示器预览，关闭预览窗口即可放回'),
    _a('workspace_custom', '工作区 · 切换自定义布局', 'Ctrl+Alt+7', category='窗口'),
    _a('workspace_picture', '工作区 · 大画面', 'Ctrl+Alt+8', category='窗口'),
    _a('workspace_previous', '恢复上一个工作区', 'Ctrl+Alt+9', category='窗口'),
    _a('workspace_default', '恢复默认布局', 'Ctrl+Alt+0', category='窗口'),
    _a('workspace_focus_list', '聚焦字幕列表', 'Alt+1', category='窗口'),
    _a('workspace_focus_tools', '聚焦工具面板', 'Alt+2', category='窗口'),
    _a('workspace_focus_preview', '聚焦预览画面', 'Alt+3', category='窗口'),
    _a('workspace_focus_timeline', '聚焦时间轴', 'Alt+4', category='窗口'),
    _a('workspace_maximize', '放大鼠标所在面板 / 还原', 'F9', category='窗口',
       note='再次按下或按 Esc 还原。输入文字时保留编辑键。'),
    _a('workspace_max_preview', '放大预览 / 还原', 'Ctrl+F9', category='窗口'),
    _a('workspace_max_timeline', '放大时间轴 / 还原', 'Shift+F9', category='窗口'),
    _a('workspace_preview_window', '独立预览窗口 / 放回工作台', 'Ctrl+Shift+F9', category='窗口'),
    _a('speaker_manager', '说话人管理', '', category='窗口'),
    _a('performance_panel', '播放性能面板', 'Ctrl+Shift+P', category='窗口'),
    # Studio — review mode
    _a('toggle_review', '进入 / 退出审核模式', 'R', category='审核'),
    _a('review_play_context', '播放当前审核片段', 'Space', 'studio.review', '审核'),
    _a('confirm_review', '确认当前审核', 'Return', 'studio.review', '审核'),
    _a('confirm_next_review', '确认并播放下一条审核', 'Ctrl+Return', 'studio.review', '审核'),
    _a('reasr_review', '重新识别当前审核', 'Ctrl+Shift+R', 'studio.review', '审核'),
    _a('adopt_suggestion', '采纳高亮修改建议', 'Shift+R', 'studio.review', '审核'),
    _a('skip_review', '跳过当前审核', 'Ctrl+Down', 'studio.review', '审核'),
    _a('review_previous', '上一条待审核', 'Up', 'studio.review', '审核'),
    _a('review_next', '下一条待审核', 'Down', 'studio.review', '审核'),
    _a('review_next_w', '下一条待审核 (W)', 'W', 'studio.review', '审核'),
    _a('review_next_a', '下一条待审核 (D)', 'D', 'studio.review', '审核'),
    _a('review_previous_s', '上一条待审核 (S)', 'S', 'studio.review', '审核'),
    _a('review_previous_d', '上一条待审核 (A)', 'A', 'studio.review', '审核'),
    _a('exit_review', '退出优先审核', 'Esc', 'studio.review', '审核'),
    _a('review_adopt_1', '采用第 1 个候选', '1', 'studio.review', '审核'),
    _a('review_adopt_2', '采用第 2 个候选', '2', 'studio.review', '审核'),
    _a('review_adopt_3', '采用第 3 个候选', '3', 'studio.review', '审核'),
    _a('review_adopt_4', '采用第 4 个候选', '4', 'studio.review', '审核'),
    # 2026-12-08 (user): Shift+F works in the whole workbench, not only in review: it changes the
    # pronoun of the caption being played without opening E. The id stays, so saved keys stay.
    _a('review_cycle_pronoun', '切换目标代称（他 → 她 → 它）', 'Shift+F', 'studio', '编辑',
       note='播放或暂停时直接改播放头处字幕，不用先按 E；E 编辑框里改草稿'),
    # 智能听校 (2026-12-24): one key per decision, taken by the listen-check list while it has the focus.
    _a('listen.confirm_extra', '确认多字，删除', 'A', 'studio.listen', '听校'),
    _a('listen.keep_spoken', '确实有说，保留', 'S', 'studio.listen', '听校'),
    _a('listen.correct', '识别错误，修改', 'D', 'studio.listen', '听校'),
    _a('listen.move_prev', '移至前一句', 'F', 'studio.listen', '听校'),
    _a('listen.move_next', '移至后一句', 'Shift+F', 'studio.listen', '听校'),
    _a('listen.editing_choice', '剪辑需要（不学习）', 'X', 'studio.listen', '听校'),
    _a('listen.unsure', '不确定', 'U', 'studio.listen', '听校'),
    _a('listen.skip', '跳过', 'K', 'studio.listen', '听校'),
    _a('listen.play', '播放 / 重听原声', 'Space', 'studio.listen', '听校'),
    _a('listen.next', '下一条', 'Tab', 'studio.listen', '听校'),
    _a('listen.previous', '上一条', 'Shift+Tab', 'studio.listen', '听校'),
    _a('listen.undo', '撤销上一个决定', 'Ctrl+Z', 'studio.listen', '听校'),
    _a('listen.exit', '退出智能听校', 'Esc', 'studio.listen', '听校'),
    # Home page
    _a('home.start_run', '开始生成字幕', 'Ctrl+Return', 'home', '首页'),
    _a('home.choose_media', '选择素材', 'Ctrl+O', 'home', '首页'),
    _a('home.search', '搜索功能与设置', 'Ctrl+P', 'home', '首页'),
    _a('home.open_studio', '打开字幕工作台', '', 'home', '首页'),
    # AI 词库校对 page
    _a('proofread.find', '查找', 'Ctrl+F', 'proofread', '词库校对页'),
    _a('proofread.replace', '替换', 'Ctrl+H', 'proofread', '词库校对页'),
    _a('proofread.undo', '撤销', 'Ctrl+Z', 'proofread', '词库校对页'),
    _a('proofread.redo', '重做', 'Ctrl+Y', 'proofread', '词库校对页'),
    _a('proofread.redo_alt', '重做（备用）', 'Ctrl+Shift+Z', 'proofread', '词库校对页'),
    # Everywhere
    _a('app.zoom_in', '放大界面', 'Ctrl+=', 'app', '全局', '界面缩放（不影响字幕与导出；工作台内部不缩放）'),
    _a('app.zoom_in_alt', '放大界面（备用）', 'Ctrl++', 'app', '全局'),
    _a('app.zoom_out', '缩小界面', 'Ctrl+-', 'app', '全局'),
    _a('app.zoom_reset', '界面缩放复原', 'Ctrl+0', 'app', '全局'),
    _a('app.open_settings', '打开应用设置', 'Ctrl+,', 'app', '全局'),
)

BY_ID = {action.id: action for action in ACTIONS}
SCOPE_LABELS = {'studio': '字幕工作台', 'studio.review': '审核模式（工作台内）', 'studio.listen': '智能听校（审核模式内）',
                'studio.editor': '独立字幕编辑框', 'home': '首页',
                'proofread': 'AI 词库校对页', 'app': '全局'}
CATEGORY_ORDER = ('播放', '编辑', '时间轴', '剪辑', '工作台', '审核', '听校', '文件', '窗口', '首页', '词库校对页', '全局')

# Kept out of the editor on purpose; listed in settings so nobody guesses.
FIXED_GESTURES = (
    ('⌘ / Ctrl + 滚轮（工作台）' if sys.platform == 'darwin' else 'Ctrl + 滚轮（工作台）',
     '时间轴以鼠标为中心缩放；工作台以外是界面缩放'),
    ('Ctrl + 拖动字幕相接处', '双边修剪（相邻两条一起改）'),
    ('Ctrl / Shift + 点击', '多选、范围选择'),
    ('Alt + 拖动', '复制拖动；拖动时按住 Alt 暂停吸附'),
    ('Alt + 单击片段', '只选影片或只选音频，按 Delete 只删这一半，另一半留下'),
    ('Shift + 点击时间尺', '平移时间轴'),
    ('双击字幕块', '在时间轴上定位字幕句首'),
    ('Shift+F / Shift+A、D / Shift+E / Shift+S（字幕编辑）', '直接替换代称 / 候选循环 / 确认编辑 / 返回正文'),
    ('字幕编辑框里的 Enter / Esc / Ctrl+Enter / Shift+Enter / Tab', '提交 / 取消 / 提交并编辑下一条 / 换行 / 下一条'),
    ('对话框里的 Esc 与 Enter', '关闭 / 确认（系统约定）'),
)

# Keys the operating system or a text field owns; refused when recording.
RESERVED = {
    'win32': {'Alt+F4', 'Ctrl+Alt+Del', 'Meta+L', 'Meta+D', 'Meta+Tab', 'Alt+Tab', 'Ctrl+Esc', 'Ctrl+Shift+Esc'},
    'darwin': {'Ctrl+Q', 'Ctrl+H', 'Ctrl+M', 'Ctrl+Tab', 'Ctrl+Space', 'Ctrl+Alt+Esc', 'Ctrl+Alt+H'},
}


def platform_defaults(platform: str | None = None) -> dict[str, str]:
    """Defaults with macOS standard keys (Command = ``Ctrl`` in PortableText)."""
    platform = platform or sys.platform
    values = {action.id: action.default for action in ACTIONS}
    if platform == 'darwin':
        # Cmd+H hides the app on macOS; Cmd+Shift+F is free and close to Find.
        values['find_replace'] = 'Ctrl+Shift+F'
        values['proofread.replace'] = 'Ctrl+Shift+F'
        values['redo'] = 'Ctrl+Shift+Z'
        values['redo_alt'] = ''
        values['proofread.redo'] = 'Ctrl+Shift+Z'
        values['proofread.redo_alt'] = ''
        values['fullscreen'] = 'Ctrl+Meta+F'  # F11 shows the desktop on macOS
        values['quick_palette'] = 'Ctrl+P'  # Command+Space is Spotlight's
    return values


def normalize(sequence: str) -> str:
    """One spelling per key: Enter → Return, keypad prefix dropped, Del → Delete."""
    text = str(sequence or '').strip()
    if not text:
        return ''
    try:
        from PySide6.QtGui import QKeySequence
        portable = QKeySequence(text).toString(QKeySequence.SequenceFormat.PortableText)
        if portable:
            text = portable
    except Exception:
        pass
    if ', ' in text:
        text = text.split(', ', 1)[0]  # chords are not supported: first combination only
    parts = text.split('+')
    if len(parts) > 1 and parts[-1] == '' and parts[-2] == '':
        parts = parts[:-2] + ['+']  # "Ctrl++"
    out = []
    for part in parts:
        if part == 'Num':
            continue
        out.append({'Enter': 'Return', 'Del': 'Delete', 'Escape': 'Esc', 'Ins': 'Insert'}.get(part, part))
    return '+'.join(out)


def scopes_overlap(first: str, second: str) -> bool:
    if first == second or 'app' in (first, second):
        return True
    return False


def shadows(first: str, second: str) -> bool:
    """Review keys win while review is on; a shared key is a note, not an error."""
    return {first, second} == {'studio', 'studio.review'}


CTRL_K_MIGRATION = '_migrated_ctrl_k_split'
CTRL_K_PREVIOUS = (('split_at_playhead', 'Ctrl+Alt+K'), ('quick_palette', 'Ctrl+K'), ('home.search', 'Ctrl+K'))
# 2026-12-05: Shift+← / → became 5 frames; stored copies of the old 1 s defaults move to Ctrl.
FIVE_FRAME_MIGRATION = '_migrated_five_frame_step'
FIVE_FRAME_PREVIOUS = (('seek_back', 'Shift+Left'), ('seek_forward', 'Shift+Right'))
# 2026-12-16 (user): the search opens with one hand, Ctrl+Space; stored copies of Ctrl+P follow (not on macOS).
CTRL_SPACE_MIGRATION = '_migrated_ctrl_space_search'
MIGRATION_MARKERS = (CTRL_K_MIGRATION, FIVE_FRAME_MIGRATION, CTRL_SPACE_MIGRATION)
# Where a default goes when the user already put another command on its key; without a free one it stays unbound.
FALLBACK_KEYS = {'jump_cue_boundary': ('Alt+Shift+J', 'Ctrl+Shift+J', 'Alt+Shift+K'), 'quick_palette': ('Ctrl+P',)}


def _migrate_review_pronoun(stored):
    legacy = stored.pop('review_flip_pronoun', '')
    old = normalize(legacy) if isinstance(legacy, str) else ''
    # The previous action's empty default still had a hardwired Shift+F.
    # Preserve custom keys and let the new action own explicit unbinding.
    if old and old.upper() not in {'P', 'SHIFT+P', 'ALT+P'}:
        stored.setdefault('review_cycle_pronoun', old)


def load_values(stored: dict | None, platform: str | None = None) -> tuple[dict[str, str], list[str]]:
    """Merged bindings and the ids whose new default was left unbound.

    Stored files hold every Studio id (defaults included). A new action whose
    default would collide with a key the user deliberately chose stays unbound
    and is reported, so a new default never steals a custom binding.
    """
    defaults = platform_defaults(platform)
    stored = {str(k): str(v) for k, v in dict(stored or {}).items() if isinstance(k, str)}
    stored.pop('editor_flip_pronoun', None)
    for retired in ('editor_pronoun_he', 'editor_pronoun_she', 'editor_pronoun_it'):
        stored.pop(retired, None)
    _migrate_review_pronoun(stored)
    if 'quick_palette' not in stored and 'add_marker' in stored and normalize(stored['add_marker']) == 'Shift+M':
        stored.pop('add_marker')
    if CTRL_K_MIGRATION not in stored:
        # 2026-12-04: Ctrl+K went back to the cut, the search to Ctrl+P. Stored copies of the
        # previous defaults follow; keys the user chose stay. Once saved, the marker keeps a
        # later deliberate choice of the old keys.
        for action_id, previous in CTRL_K_PREVIOUS:
            if action_id in stored and normalize(stored[action_id]) == previous:
                stored.pop(action_id)
    if FIVE_FRAME_MIGRATION not in stored:
        for action_id, previous in FIVE_FRAME_PREVIOUS:
            if action_id in stored and normalize(stored[action_id]) == previous:
                stored.pop(action_id)
    if (CTRL_SPACE_MIGRATION not in stored and defaults['quick_palette'] != 'Ctrl+P'
            and normalize(stored.get('quick_palette', '')) == 'Ctrl+P'):
        stored.pop('quick_palette')
    values = {}
    for action_id, default in defaults.items():
        values[action_id] = normalize(stored[action_id]) if action_id in stored else default
    # Historic migrations (moved here from the Studio page, unchanged): the
    # merge tool's old default M became B; review keys R / Shift+R swapped.
    if values.get('merge_tool', '').upper() == 'M':
        values['merge_tool'] = defaults['merge_tool']
    if stored.get('reasr_review', '').strip().upper() == 'R':
        values['reasr_review'] = defaults['reasr_review']
    if values.get('toggle_review', '').upper() == 'SHIFT+R':
        values['toggle_review'] = defaults['toggle_review']
    # 2026-10-13: E was hard-wired to "edit at playhead" in every mode, which
    # made the stored "edit_review: E" dead. Keep E's behaviour, drop the alias.
    stored.pop('edit_review', None)
    # Ctrl+Enter used to be stored but never matched; same key, real spelling.
    for action_id in ('confirm_review', 'confirm_next_review'):
        if action_id in stored:
            values[action_id] = normalize(stored[action_id])
    # This session's requested review mapping supersedes the historic A/D
    # mapping, including stored copies of those defaults.
    for action_id in ('review_next_w', 'review_next_a', 'review_previous_s', 'review_previous_d', 'adopt_suggestion'):
        values[action_id] = defaults[action_id]
    if values.get('reasr_review', '').upper() == 'SHIFT+R':
        values['reasr_review'] = defaults['reasr_review']
    unbound = []
    # 2026-12-08: the pronoun key used to be a review key that a workbench key could share. Now
    # that it is a workbench key itself, a workbench key the user put on the same combination
    # keeps it and the pronoun key is left unbound (reported like a new default would be).
    pronoun = values.get('review_cycle_pronoun', '')
    if pronoun and any(other != 'review_cycle_pronoun' and key.casefold() == pronoun.casefold()
                       and BY_ID[other].scope == 'studio' and other in stored
                       for other, key in values.items()):
        values['review_cycle_pronoun'] = ''
        unbound.append('review_cycle_pronoun')
    custom = {action_id: value for action_id, value in values.items()
              if action_id in stored and value and value != defaults.get(action_id)}
    for action_id, value in list(values.items()):
        if action_id in stored or not value:
            continue
        scope = BY_ID[action_id].scope
        owners = [other for other, key in custom.items()
                  if key.casefold() == value.casefold() and scopes_overlap(scope, BY_ID[other].scope)]
        if owners:
            # A newly added default must not displace an older custom key.
            fallback = next((candidate for candidate in FALLBACK_KEYS.get(action_id, ())
                             if not any(key.casefold() == candidate.casefold()
                                        and (scopes_overlap(scope, BY_ID[other].scope)
                                             or shadows(scope, BY_ID[other].scope))
                                        for other, key in values.items() if other != action_id)), '')
            if fallback:
                values[action_id] = fallback
                continue
            values[action_id] = ''
            unbound.append(action_id)
    return values, unbound


@dataclass(frozen=True)
class Conflict:
    key: str
    first: str
    second: str
    blocking: bool

    def describe(self) -> str:
        a, b = BY_ID[self.first], BY_ID[self.second]
        if self.blocking:
            return f'“{self.key}”同时给了“{a.label}”和“{b.label}”（{SCOPE_LABELS[a.scope]}）'
        review, normal = (a, b) if a.scope == 'studio.review' else (b, a)
        return f'“{self.key}”：审核模式中由“{review.label}”优先，平时是“{normal.label}”'


def conflicts(values: dict[str, str]) -> list[Conflict]:
    found = []
    items = [(action_id, normalize(key)) for action_id, key in values.items() if key and action_id in BY_ID]
    for index, (first, key) in enumerate(items):
        for second, other in items[index + 1:]:
            if key.casefold() != other.casefold():
                continue
            scope_a, scope_b = BY_ID[first].scope, BY_ID[second].scope
            if scopes_overlap(scope_a, scope_b):
                found.append(Conflict(key, first, second, True))
            elif shadows(scope_a, scope_b):
                found.append(Conflict(key, first, second, False))
    return found


def blocking_conflicts(values: dict[str, str]) -> list[Conflict]:
    return [item for item in conflicts(values) if item.blocking]


def reserved_reason(sequence: str, platform: str | None = None) -> str:
    platform = platform or sys.platform
    key = normalize(sequence)
    if key in RESERVED.get(platform, set()):
        return '这个组合由系统使用，不能设为快捷键。'
    return ''


def display(sequence: str, platform: str | None = None) -> str:
    """Key names for menus and tooltips: native (⌘) names on macOS.

    Elsewhere the English names of the settings page's key caps (Enter,
    Delete, Space, Win). Qt's native text is translated by the app's Qt
    translator ("Ctrl+回车") and says Return / Del, so the same key would
    read differently in a tooltip and on its key cap.
    """
    text = normalize(sequence)
    if not text:
        return ''
    if (platform or sys.platform) == 'darwin':
        try:
            from PySide6.QtGui import QKeySequence
            return QKeySequence(text).toString(QKeySequence.SequenceFormat.NativeText) or text
        except Exception:
            return text
    names = {'Return': 'Enter', 'Meta': 'Win'}
    return '+'.join(names.get(part, part) for part in text.split('+'))


def export_payload(values: dict[str, str]) -> str:
    return json.dumps({'format': FORMAT, 'version': FORMAT_VERSION,
                       'bindings': {key: values.get(key, '') for key in BY_ID}},
                      ensure_ascii=False, indent=2) + '\n'


def import_payload(text: str) -> dict[str, str]:
    """Bindings from an exported file; unknown ids are ignored, keys normalized."""
    payload = json.loads(text)
    if not isinstance(payload, dict) or payload.get('format') != FORMAT:
        raise ValueError('不是兔白字幕导出的快捷键文件。')
    bindings = payload.get('bindings')
    if not isinstance(bindings, dict):
        raise ValueError('快捷键文件缺少 bindings。')
    _migrate_review_pronoun(bindings)
    return {key: normalize(value) for key, value in bindings.items()
            if key in BY_ID and isinstance(value, str)}


# ----------------------------------------------------------------- store

def settings_path():
    from ..projects.studio_project import studio_settings_path
    return studio_settings_path()


def read_stored() -> dict:
    from ..storage import kept_copy
    try:
        payload = kept_copy.load(settings_path())       # held for a moment: its copy answers, not the defaults
        value = payload.get('shortcuts', {}) if isinstance(payload, dict) else {}
        return dict(value) if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def current_values() -> dict[str, str]:
    return load_values(read_stored())[0]


def save_values(values: dict[str, str]) -> None:
    """Merge into the Studio settings file, keeping every other key."""
    from ..storage.studio_settings import update_settings
    values = dict(values)
    _migrate_review_pronoun(values)

    def mutate(payload):
        stored = dict(payload.get('shortcuts') or {})
        _migrate_review_pronoun(stored)
        stored.update({key: normalize(value) for key, value in values.items() if key in BY_ID})
        stored.pop('edit_review', None)
        for marker in MIGRATION_MARKERS:
            stored[marker] = '1'
        payload['shortcuts'] = stored

    update_settings(settings_path(), mutate)
    _notify()


_listeners = []


def subscribe(callback) -> None:
    """``callback(values)`` after every save (pages refresh keys and tooltips)."""
    _listeners.append(callback)


def unsubscribe(callback) -> None:
    try:
        _listeners.remove(callback)
    except ValueError:
        pass


def _notify() -> None:
    values = current_values()
    for callback in list(_listeners):
        try:
            callback(values)
        except RuntimeError:
            unsubscribe(callback)  # the widget behind it was deleted


def keep_keys(bindings: dict, *, owner=None) -> None:
    """Give widgets their registry keys now and after every save.

    ``bindings`` maps action id -> a QShortcut, or a callable ``apply(key)``
    (for buttons with ``setShortcut`` and tooltips). Entries whose Qt object
    was deleted are dropped automatically. Retire the whole group with its
    owner even if the next shortcut edit never comes.
    """
    from PySide6.QtGui import QKeySequence

    def apply(values):
        alive = False
        for action_id, target in list(bindings.items()):
            key = values.get(action_id, '')
            try:
                if callable(target) and not hasattr(target, 'setKey'):
                    target(key)
                else:
                    target.setKey(QKeySequence(key))
                alive = True
            except RuntimeError:
                bindings.pop(action_id, None)  # the widget behind it was deleted
        if not alive:
            raise RuntimeError('no live shortcut targets')

    apply(current_values())
    subscribe(apply)
    if owner is not None:
        owner.destroyed.connect(lambda: unsubscribe(apply))


def key_for(action_id: str, values: dict | None = None) -> str:
    values = values if values is not None else current_values()
    return values.get(action_id, '')


def tooltip_key(action_id: str, values: dict | None = None) -> str:
    """Key text for a tooltip, or 未绑定."""
    key = key_for(action_id, values)
    return display(key) if key else '未绑定'
