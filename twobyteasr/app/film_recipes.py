"""新手教学: the six kinds of film people make here, five steps each (2026-12-21, user: drafts 二 + 三 together).

Only words and picture names; what is already done in a film is read by ``film_facts``, where a step is done
by ``film_guide``. No Qt here. Every sentence is source text (zh), translated like any other text.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    id: str                       # what is done: the same id means the same work in every kind
    title: str
    line: str                     # one sentence on the card
    picture: str                  # assets/onboarding/recipes/<picture>.webp
    how: tuple[str, ...]          # what to press, in the words of the buttons
    chapter: str = ''             # the demonstration that shows it (tutorial_chapters)
    go: str = '带我去做'


@dataclass(frozen=True)
class Kind:
    key: str
    name: str
    title: str
    line: str
    steps: tuple[Step, ...]
    first: str                    # the button that begins one without a project
    sets: tuple[tuple[str, str], ...] = ()     # what that button really does first: (icon, words)


def _start(title, line, picture, *how, chapter='first', go='选视频') -> Step:
    return Step('captions', title, line, picture, how, chapter, go)


def _finish(title, line, picture, *how, step='export') -> Step:
    return Step(step, title, line, picture, how, 'render')


NAMES = Step('names', '把名字改对', '改一次，全片都对，下一期也不会错。', 'name',
             ('左边「专名与方案」列出你反复改过的字', '点一下，全片一起改', '同时记进术语库，下次识别照着写'), 'fix')
COLOURS = Step('colours', '两个人两种颜色', '一眼就知道是谁在说。', 'two',
               ('点那个人的任意一句字幕', '右边「样式」里，「应用到」选「说话人」', '挑一个颜色，他的每一句都跟着变'), 'speakers')
BIG = Step('big', '放大那一句', '好笑的地方放大，一分钟一两次就够。', 'pop',
           ('播放头停在那一句', '时间轴上面点「文字」，打上那几个字', '在画面上拖到喜欢的地方'), 'style')
EXPORT_HOW = ('右上「导出音视频」是带字幕的视频', '「导出字幕」只要字幕文件，平台上传时能一起交')
COVER_HOW = ('画面下面的「截图」里有「制作封面」；没有那一条时，「截图」在「画面工具」里（播放按钮右边，或「更多」里）', '套一张模板，改几个字就好', '再点右上「导出音视频」')
CHAPTERS_HOW = ('右边「视频」里找到「章节进度条」', '点「打开章节向导」，它先帮你分好', '名字改顺就写进去')

KINDS: tuple[Kind, ...] = (
    Kind('game', '游戏实况', '游戏实况，这样做', '名字多、话快、两个人抢着说。先让字对，再让画面热闹。', (
        _start('拖进来，先出字幕', '首页放入录屏，点「开始生成字幕」。', 'in',
               '把录屏拖进首页', '「内容与术语」里选好是哪款游戏', '点「开始生成字幕」'),
        NAMES, COLOURS, BIG,
        _finish('做封面，再导出', '用当前画面套一张模板。', 'cover', *COVER_HOW, step='cover')),
         '选录屏，照这套做', (('fa5s.book', '先选好是哪款游戏'), ('fa5s.closed-captioning', '再放进录屏'))),
    Kind('live', '直播切片', '直播切片，这样做', '一场几小时，只要最好笑的几分钟。先找段落，再裁成手机上看的样子。', (
        _start('贴上回放的链接', '「链接下载」下载好会自己放进来。', 'link',
               '首页点「链接下载」，贴上地址', '手上有文件的话，直接拖进来也行', '点「开始生成字幕」', go='贴链接'),
        Step('highlights', '找出好笑的几段', '「剪辑助手」会先听一遍，挑给你看。', 'high',
             ('右边打开「剪辑助手」', '选「找值得剪的片段」，让它先挑', '不要的取消勾选，再放上时间轴'), 'cut'),
        Step('hop', '让字跳出来', '「动效」里挑一个，整段套用。', 'hop',
             ('右边打开「动效」', '「应用到」选「全片」', '点一个动效，马上能在画面上看到'), 'style'),
        Step('tall', '裁成竖的', '导出时把尺寸改成竖屏。', 'tall',
             ('点右上「导出音视频」', '「分辨率」选「自定义」', '填 1080 和 1920，先导出一小段看看'), 'render'),
        _finish('只导出这一段', '按 I 和 O 圈住开头、结尾。', 'span',
                '播放头放在开头按 I，放在结尾按 O', '点右上「导出音视频」', '画面下面选「入点到出点」')),
         '贴链接，照这套做', (('fa5s.link', '先打开链接下载'),)),
    Kind('talk', '聊天、播客', '聊天、播客，这样做', '话多、人多、时间长。先分清谁在说，再把废话剪掉。', (
        _start('拖进来，先出字幕', '首页放入录音或视频，点「开始生成字幕」。', 'in',
               '把录音或视频拖进首页', '几个人在说，「高级设置」里可以先填好', '点「开始生成字幕」'),
        Step('people', '给每个人起名', '改一次就记住，下期直接用。', 'names',
             ('工具栏上点「说话人管理」', '点名字就能改，同一个人被分成两个就合并', '点「记住名字」，下一期直接套用'), 'speakers'),
        Step('trim', '把废话剪掉', '勾掉那几个字，视频跟着剪。', 'words',
             ('右边打开「剪辑助手」', '选「剪掉多余的」，点「开始找」', '清单里听一听，再点剪掉'), 'cut'),
        Step('duck', '说话时音乐变小', '「音频处理」里打开自动闪避。', 'duck',
             ('把音乐拖到时间轴的音轨上', '「音频处理」里打开「BGM 自动闪避」', '放一段听听，再调变小多少'), 'audio'),
        Step('sections', '分成几段，再导出', '听众能直接跳到想听的。', 'chap-talk', CHAPTERS_HOW + ('最后点右上「导出音视频」',), 'render')),
         '选录音或视频，照这套做', (('fa5s.closed-captioning', '先放进录音或视频'),)),
    Kind('teach', '讲课、教程', '讲课、教程，这样做', '有讲稿最省事。字要准，停顿要短，学生要能跳着看。', (
        _start('有讲稿，直接对上去', '「匹配文稿」会自己配好时间。', 'script',
               '首页放入视频', '有讲稿就点「匹配文稿」，整篇贴进去', '没有讲稿，直接点「开始生成字幕」'),
        Step('terms', '记下专有名词', '下一堂课也照着写。', 'box',
             ('首页「内容与术语」里点「管理词库」', '一行写一个，听错的写在括号里', '按「记住」，以后每堂课都照着改'), 'terms'),
        Step('pauses', '停顿太长的剪掉', '先试听剪口，再点剪掉。', 'gap',
             ('右边打开「剪辑助手」', '选「剪掉多余的」，只勾「停顿」', '清单里听一听，再点剪掉'), 'cut'),
        Step('sections', '分成几段', '「章节向导」先帮你分好。', 'chap-teach', CHAPTERS_HOW, 'render'),
        _finish('字幕单独存一份', '上传平台时能一起交。', 'srt', *EXPORT_HOW)),
         '选视频，照这套做', (('fa5s.closed-captioning', '先放进视频'), ('fa5s.file-alt', '有讲稿就能直接对上'))),
    Kind('movie', '外语片加翻译', '外语片加中文，这样做', '听懂、翻顺、两行都看得清。人名先统一，后面就不用一句句改。', (
        _start('选好片子说的话', '不确定是什么话，就选「自动识别」。', 'foreign',
               '首页放入视频', '「视频里说」选好语言', '「字幕显示」选「双语」，再点「开始生成字幕」'),
        Step('translate', '加上中文', '原文和中文一起出来，时间对着原文。', 'both',
             ('左边打开「AI 工具」，点「翻译」', '选好译成什么、什么语气', '翻好以后两行一起显示'), 'ai'),
        Step('pairs', '统一人名译法', '记下外语名，翻译都照着写。', 'pairs',
             ('打开「术语库」，点那个名字的卡片', '点「添加语言」，写上原文怎么叫，再保存', '名字很多，就在右上「⋯」里让 AI 查'), 'terms'),
        Step('redo', '单独重翻怪句', '右键点「重翻此句」，别的不动。', 'redo',
             ('在左边找到那一句', '右键，点「重翻此句」', '还是怪，直接改字也行'), 'ai'),
        _finish('两行排好，再导出', '两行可以分开拖、分开改大小。', 'lines',
                '右边「样式」里先选「原文」或「译文」', '各自改大小和颜色，在画面上拖位置', '再点右上「导出音视频」')),
         '选片子，照这套做', (('fa5s.language', '「字幕显示」先改成双语'), ('fa5s.closed-captioning', '再放进片子'))),
    Kind('song', '唱歌、歌词', '唱歌、歌词，这样做', '歌词要跟着唱亮起来，关键是每个字的时间对得准。', (
        _start('把歌放进来', '贴上歌词，或让它听。', 'in',
               '首页放入歌或视频', '有歌词就点「匹配文稿」贴进去', '没有歌词，直接点「开始生成字幕」'),
        Step('stems', '先把人声分出来', '「音频处理」里做人声分离。', 'split',
             ('「音频处理」里点「人声分离」', '人声和伴奏会分成两条音轨', '歌词对时间时，听人声更准'), 'audio'),
        Step('lyrics', '每个字对上时间', '「K 轴编辑」里逐字对。', 'lyric',
             ('选好那几句，按 I 和 O 圈住', '左边「AI 工具」里点「对齐选区歌词」', '差一点的字，在「K 轴编辑」里拖'), 'style'),
        Step('karaoke', '跟着唱亮起来', '「动效」里选卡拉 OK。', 'kara',
             ('右边打开「动效」', '「应用到」选「全片」', '选一个「卡拉 OK」动效'), 'style'),
        _finish('做封面，再导出', '用当前画面套一张模板。', 'cover', *COVER_HOW, step='cover')),
         '选歌，照这套做', (('fa5s.music', '先放进歌或视频'),)),
)
BY_KEY = {kind.key: kind for kind in KINDS}
# The picture beside a finding that has no lines of the film to show.
THING_PICTURES = {'library': 'term', 'music': 'duck', 'gaps': 'gap', 'untranslated': 'both', 'sections': 'chap-talk', 'nameless': 'names'}
# The head of the page while a step is the one to do now.
HEADS = {
    'captions': '这支片，先出字幕', 'names': '这支片，先把名字改对', 'colours': '这支片，该给每个人分颜色了',
    'big': '这支片，挑一句放大', 'cover': '这支片，做张封面就能导出了', 'export': '这支片，可以导出了',
    'highlights': '这支片，先找出好笑的几段', 'hop': '这支片，让字跳出来', 'tall': '这支片，裁成竖的',
    'people': '这支片，先给每个人起名', 'trim': '这支片，把废话剪掉', 'duck': '这支片，让音乐给说话让路',
    'sections': '这支片，该分段了', 'terms': '这支片，先把专有名词记下来', 'pauses': '这支片，把长停顿剪短',
    'translate': '这支片，该加翻译了', 'pairs': '这支片，把人名译法统一', 'redo': '这支片，挑出翻得怪的句子',
    'stems': '这支片，先把人声分出来', 'lyrics': '这支片，把每个字对上时间', 'karaoke': '这支片，让歌词跟着唱亮',
}
DEFAULT_KIND = 'game'


def kind_of(key: str) -> Kind:
    return BY_KEY.get(str(key or '')) or BY_KEY[DEFAULT_KIND]


def step_of(kind: str, step: str) -> Step | None:
    return next((item for item in kind_of(kind).steps if item.id == step), None)


def picture_path(name: str):
    from ..runtime_paths import detect_install_root
    return detect_install_root() / 'assets' / 'onboarding' / 'recipes' / f'{name}.webp'


__all__ = ['BY_KEY', 'DEFAULT_KIND', 'HEADS', 'KINDS', 'Kind', 'Step', 'kind_of', 'picture_path', 'THING_PICTURES', 'step_of']
