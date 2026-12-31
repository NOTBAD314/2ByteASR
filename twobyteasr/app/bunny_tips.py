"""兔白's little tips (2026-11-16): what she says when clicked, and now and then on her own.

User (2026-11-16): 「点击兔白的时候也多让它说说关于软件内的相关知识和小窍门 tips，让用户在聊天或无聊的时候
她也能多多教会用户一些操作，还有一些不定期小对话气泡也可以显示」.

Every tip comes from her manual (``bunny_manual``): only buttons and keys that exist (every 「name」
is checked against the source by ``tests/test_bunny_tips.py``). Tips for the page on screen come
first; the ones already said are skipped until all of that page's were heard, and where she is in
the list is kept with her other state, so the next start goes on instead of starting over. No Qt.
"""
from __future__ import annotations

import random

SEEN_KEY = 'bunny_tips_seen'
IDLE_KEY = 'bunny_idle_tips'          # 「兔白不定期说小窍门」 on/off (in 「兔白权限」, on by default)
HOME, STUDIO, ANY = '首页', '字幕工作台', ''

# (where it helps, the tip). Short, high-signal, plain Chinese, <= 60 chars each.
TIPS = (
    (ANY, '界面字太小？按 **Ctrl+=** 放大，只缩界面不影响成片。'),
    (ANY, '「说明」→「打开范例工程」不用视频就能试全部特效。'),
    (ANY, '「设置」→「兔白权限」能切「兔白性格风格」：调皮或软萌！'),
    (ANY, '聊天框喇叭按钮一按静音，连兔白走路叮当声也一起关掉。'),
    (ANY, '怕「我的改动」改坏打不开？启动按住 **Shift** 跳过改动。'),
    (ANY, '想知道花了多少 Key 钱？看「设置」→「查看用量与估算费用」。'),
    (ANY, '在「兔白权限」开截图权限后，兔白能自己看报错画面。'),
    (ANY, '聊天框按 Ctrl+V 直接贴截图，报错懒得打字就甩图过来。'),
    (HOME, '忘按钮在哪？首页按 **Ctrl+P** 直接搜「搜索功能与设置」。'),
    (HOME, '复制好视频链接回首页直接 **Ctrl+V**，立刻弹出下载队列。'),
    (HOME, '网站要登录下不了？「链接下载」点「使用兔白助手…」。'),
    (HOME, '开识别前在「内容与术语」选好游戏，角色名少错一大半。'),
    (HOME, '已经有稿子？点「匹配文稿」，不用从头再听一遍。'),
    (HOME, '做日语实况想带词级时间？「模型工坊」下 Haas-ja-v1.0。'),
    # 2026-12-11 (user): which models go together (bunny_pairings)
    (HOME, '「主力转写」先试这三个：**MOSS**、**MAI 2.5**、**Qwen Audio 4**。'),
    (HOME, '中文视频：MOSS 出字，「字幕时间轴」配 FireRedASR2-AED。'),
    (HOME, '没有 NVIDIA 显卡？主力用云端 MAI 2.5，时间轴配 Qwen3 对齐。'),
    (HOME, '不想占显卡又要分清谁在说话？主力试试云端的 Qwen Audio 4。'),
    (HOME, '日语的「字幕时间轴」可以试 Qwen3 对齐、Cohere 或 Haas 原生时间。'),
    (HOME, '英语、韩语视频：「字幕时间轴」用 Qwen3 对齐，主力试试 MAI 2.5。'),
    (HOME, '模型不知道怎么搭？问我“日语视频怎么搭配模型”，兔白帮你查。'),
    (HOME, '「字幕语言与输出」选「双语」，一键出双语工程。'),
    (HOME, '一次拖多个视频进来，做好一个就能先开工作台改，不用干等。'),
    (STUDIO, '轨道太多滚轮老左右滑？放左边轨名上滚，或按住 Shift 滚！'),
    (STUDIO, '字幕挤成一团是要放大时间轴！按 **=** 拉开，Shift+Z 看全局。'),
    (STUDIO, '整片字幕慢半拍？Ctrl+A 全选按 **Alt+←** 每次提前 0.1 秒。'),
    (STUDIO, '中间漏了一段？**I / O** 框住右键「只重新识别这一段字幕…」。'),
    (STUDIO, '同一错字满屏飞：**Ctrl+H**「批量替换」一次搞定还支持正则。'),
    (STUDIO, '打轴神键 **F5 / F6 / F7**：播整句、听开头、听结尾，F8 循环。'),
    (STUDIO, '按 **E** 改播放头这句，Ctrl+Enter 直接提交并跳下一条。'),
    (STUDIO, '字中间切开：编辑时放好光标按 **Shift+C** 一刀两断。'),
    (STUDIO, '按 **R** 进审核模式，1–4 挑候选、Enter 确认自动跳下一条。'),
    (STUDIO, '选中片段按 **G** 只调这一段的音量；**Shift+G** 开整条音轨的调音台。'),
    (STUDIO, '音量忽大忽小？「工程音量 / 响度」先「重新测量」再对齐。'),
    (STUDIO, '双语字幕在画面上按住哪一行就只拖哪一行，不用进菜单。'),
    (STUDIO, '「剪辑助手」里的「剪掉多余的」能找出停顿、说错和口头禅，列成清单，先试听再剪。'),
    (STUDIO, '「专名与方案」把重复错词一键全改，开「新片自动」下集省事。'),
    (STUDIO, '画面下面点「截图」→「制作封面」，选「封面模板」可「换上当前画面」预览。'),
    (STUDIO, '双语某一句翻得怪？在列表右键「重翻此句」单独改这一条。'),
    (STUDIO, '「说话人管理」改完名字点「记住名字」，下集「套用常用名」。'),
    (STUDIO, '只想导出中间精彩片段？设好 I / O，「导出音视频」选「入点到出点」。'),
    (STUDIO, '显卡压制失败先别慌，窗口里有「改用 CPU 编码…」兜底。'),
    (STUDIO, '右键某条字幕点「问兔白这条」，兔白直接带着那句来帮你。'),
    (STUDIO, '样式调好记得「保存为新预设」，以后「应用范围」直接选全片。'),
)
SOFT_OPENERS = ('说个小窍门～', '偷偷告诉你一个：', '你知道这个吗？', '记一下这个吧：', '顺便说个小技巧：',
                '这个可能用得上：', '有个省事的办法：')
LIVELY_OPENERS = ('喂，告诉你一招：', '刚翻到个好用的：', '记一下，这个省事：', '顺手教你个小招：', '别光点我，学一下这个：',
                  '对了，有个快办法：', '这个你可能还不知道：', '试过这招没？')
OPENERS = (*SOFT_OPENERS, *LIVELY_OPENERS)


def _seen() -> list:
    from .onboarding import load_state
    value = load_state().get(SEEN_KEY)
    return [int(index) for index in value if isinstance(index, int)] if isinstance(value, list) else []


def _remember_seen(seen: list) -> None:
    from .onboarding import load_state, save_state
    save_state(dict(load_state(), **{SEEN_KEY: seen[-len(TIPS):]}))


def next_tip(page: str = '', *, rng=random) -> tuple[int, str]:
    """(index, text) of a tip she has not said yet, the page on screen first."""
    seen = set(_seen())
    here = [index for index, (where, _text) in enumerate(TIPS) if where in (page, ANY)]
    fresh = [index for index in here if index not in seen and TIPS[index][0] == page] or \
            [index for index in here if index not in seen]
    if not fresh:                                         # all heard here: start this page's round again
        seen -= set(here)
        _remember_seen([index for index in _seen() if index in seen])
        fresh = here
    index = rng.choice(fresh)
    _remember_seen([*[i for i in _seen() if i != index], index])
    return index, TIPS[index][1]


def tip_lines(page: str = '', *, rng=random) -> list[str]:
    """Her bubbles for one tip: a short opener, then the tip."""
    from . import bunny_permissions
    _index, text = next_tip(page, rng=rng)
    pool = SOFT_OPENERS if bunny_permissions.current_style() == 'soft' else LIVELY_OPENERS
    return [rng.choice(pool), text]


def idle_allowed() -> bool:
    from .onboarding import load_state
    return load_state().get(IDLE_KEY, True) is not False


def set_idle_allowed(on: bool) -> None:
    from .onboarding import load_state, save_state
    save_state(dict(load_state(), **{IDLE_KEY: bool(on)}))


__all__ = ['IDLE_KEY', 'LIVELY_OPENERS', 'OPENERS', 'SOFT_OPENERS', 'TIPS', 'idle_allowed', 'next_tip',
           'set_idle_allowed', 'tip_lines']
