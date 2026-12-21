"""兔白's own things to do in Subtitle Studio's editor, the term library and the recognition history (2026-12-01).

User (2026-12-01): in Subtitle Studio she nearly always sleeps — too few ways to interact, dull to
watch; more actions to pass the time, but nothing that grabs the pointer. On 术语库 and 识别记录 she
still does the home page's set and plays with nothing there.

So, mixed into ``BunnyErrands`` like ``bunny_scenes.SceneErrands``:

* editor (a project open; she is small and keeps to the safe spots of the subtitle list and the tool
  panel, never over the timeline, the picture or the cue editor): read the script (a real line of the
  project), watch the picture (sways along while it plays), wipe her glasses, a yawn and a stretch,
  count the subtitles (the real number), drum along while the user types, a little dance while it
  plays, cheer an edit now and then, nod off and wake with a start, peek, patrol to another safe spot
  — and still the old nap, much less often. No pounce here at all.
* 术语库: study a real term of the open library under her magnifier, hop along the library list and
  say a library's real name and size, sit on the search box.
* 识别记录: browse the records (real media names), stamp a good one, point at a failed one and say
  where to look, sit on the search box.

Lines in the editor come at most every ``EDITOR_LINE_GAP_S`` so they never chatter while one works.
Everything is ``Step``s and generators on the errands' clock, like the rest; nothing is clicked.
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QModelIndex, QPoint, QPointF, QRect, Qt

TERMS_PAGE, HISTORY_PAGE = '术语库', '识别记录'
LIST_HEIGHT = 124                 # her height on the term library and the history (logical px at 100 %)
EDITOR_LINE_GAP_S = 18.0          # in the editor, at most one line this often
DANCE_AFTER_S = 6.0               # playing this long, a dance may come
TYPING_S = 8.0                    # a key this recently: she may drum along
CHEER_GAP_S = 50.0                # an edit is cheered at most this often
REST_AFTER_MIN = 40               # minutes in the editor before her stretch says take a break

PAGE_POOLS = {
    'pounce_flop': (
        ('啪叽！地板怎么这么硬！', '扑空了……脸先着地。', '哎哟！摔得结结实实。',
         '咚！刚才那下没人看见吧？', '指针跑了，地板接住了我……', '失手了……下次不扑了。',
         '就差一点点，地心引力太狠了！', '摔个大马趴，让我躺三秒。', '扑空还摔跤，今天手气不行。',
         '砰！我就是想躺会儿，才没扑空！'),
        ('啪叽……摔倒了……', '呜，扑空了……', '地板好硬……', '咚……脸先着地了。',
         '没抓到，还摔了一跤……', '摔倒了……', '扑了个空，有点丢脸。',
         '地板接住我了……', '躺一下下就起来。', '摔得有点晕……'),
    ),
    'pounce_flop_up': (
        ('哼，算你跑得快，下回没这么好运。', '拍拍灰……刚才的事不许提！', '没事，我故意躺的。',
         '起来了，小摔一跤，耳朵都没歪。', '下回起跳先看好落脚点。', '有本事再从我头顶晃过去试试。',
         '揉下脑袋……行，当什么都没发生。', '这跤记指针账上，回头算。', '倒是不痛，就是有点没面子……',
         '站起来，丢人也要站直。'),
        ('拍拍灰，站起来了。', '不痛，没事的。', '下次小心一点……', '呼，还好。',
         '揉揉脑袋，好多了～', '刚才的事保密吧……', '站稳了，继续陪你。',
         '不乱扑了……大概。', '摔一下没关系的。', '耳朵没事，放心～'),
    ),
    'ed_read': (
        ('「{cue}」……念了两遍，顺的。', '瞄一眼稿子：「{cue}」，写得不错。', '「{cue}」——这句有画面。',
         '翻到这句「{cue}」，读着刚好。', '默念了一遍「{cue}」，舌头没打结。', '「{cue}」，停在这儿想什么呢？',
         '「{cue}」，断得挺舒服。', '看到「{cue}」了，改挺快啊。', '「{cue}」……这说法我记下了。',
         '「{cue}」，念着顺口。'),
        ('「{cue}」……读着挺顺的。', '在看你的稿子：「{cue}」。', '「{cue}」，写得很好。', '小声念一下：「{cue}」～',
         '「{cue}」……再念一遍。', '读到这句了：「{cue}」。', '「{cue}」，看懂了～',
         '翻到「{cue}」了。', '「{cue}」……挺有意思的。', '认真看稿中：「{cue}」。'),
    ),
    'ed_watch': (
        ('瞄两眼画面，这段在讲什么呢？', '留神看看，字幕别挡着要紧的东西。', '这帧画面好看，先别切走。',
         '我看片，你专心改。', '看着呢，看入迷了。', '这段不错，字幕别盖住脸就行。',
         '这儿有意思，倒回去再放一次？', '看得我都想进去逛逛了。', '嘴动了，字也该出来了吧？',
         '我看画面你看字，分工明确。'),
        ('我也看看画面。', '画面挺好看的～', '字幕一句一句跳出来。', '陪你一起看片。',
         '看着看着走神了……', '这一段有意思。', '我帮你看着画面。',
         '这里的光好漂亮～', '安安静静看一会儿。', '画面里好热闹。'),
    ),
    'ed_glasses': (
        ('盯字幕盯得镜片起雾了，擦一下。', '眼镜花了，擦完接着看。', '擦擦镜片，这下清楚多了。',
         '字太密，眼镜先投降了。', '呵口气擦两下，亮了。', '镜片上有个小点，差点当错字揪了。',
         '擦好了！连标点都清清楚楚。', '看久了，眼镜比我还累。', '擦个眼镜，你也眨眨眼。',
         '干净了，继续盯错字。'),
        ('眼镜起雾了，擦一下。', '擦擦镜片，清楚多了。', '呼，擦干净了～', '眼镜得亮亮的才行。',
         '擦完继续陪你看。', '镜片干净了。', '看久了，眼镜也累了。',
         '擦好了，精神点。', '你也揉揉眼睛吧～', '擦完看字舒服多了。'),
    ),
    'ed_stretch': (
        ('坐久了活动下……你也起来走两步？', '腰坐僵了，伸一下。', '歇十秒，满血回来。',
         '甩甩爪子，接着干。', '舒展完了，字幕还多，慢慢弄。', '改好一阵了，喝口水去。',
         '动一下脑子转得快。', '换个姿势坐，你也挪挪。', '陪你改了 {minutes} 分钟了，眼睛歇会儿。',
         '舒服了，你要不要转转脖子？'),
        ('动一动身子。', '坐久了活动一下吧。', '你也歇会儿～', '喝口水再继续吧。',
         '舒展一下，舒服多了。', '慢慢来，不急。', '已经改了 {minutes} 分钟了，歇一歇～',
         '活动完有精神了。', '眼睛酸就看看远处吧。', '我陪着你，慢慢来。'),
    ),
    'ed_count': (
        ('数过了，一共 {count} 条字幕。', '{count} 条字幕……量不小啊。', '清点完：{count} 条，一条没少。',
         '一共 {count} 条，改到哪我都在。', '{count} 条！慢慢磨，我看着。', '盘完了，{count} 条排得整整齐齐。',
         '{count} 条，比我攒的胡萝卜还多。', '一共 {count} 条，今天啃完一半就挺猛。', '数到 {count} 条，眼睛差点花。',
         '{count} 条字幕全排队等你审呢。'),
        ('一共有 {count} 条字幕。', '数了一下，{count} 条。', '{count} 条字幕，辛苦了～', '数完了，{count} 条。',
         '有 {count} 条在等你改。', '{count} 条，慢慢弄就好。', '{count} 条，挺多的呢。',
         '{count} 条都整整齐齐的。', '陪你改完这 {count} 条～', '一共 {count} 条。'),
    ),
    'ed_drum': (
        ('你敲键盘我敲桌，哒哒哒。', '帮你伴奏，虽然我拍的是桌边。', '键盘声挺有节奏，我打拍子。',
         '哒哒哒，改字手速真快。', '旁边给你配个鼓点。', '敲敲敲，错字全改掉！',
         '你打字我拍桌，挺合拍。', '打太快了，爪子跟不上了！', '节奏稳，接着来。',
         '加速——哒哒哒。'),
        ('我也跟着敲两下。', '哒哒哒，陪你打字～', '敲键盘的声音挺好听。', '轻轻敲着给你加油。',
         '跟着你的节奏拍桌子。', '小爪子也动起来了。', '打字好快呀。',
         '帮你打个小拍子～', '哒哒哒，一起干活。', '敲着挺开心的。'),
    ),
    'ed_dance': (
        ('这段好听，忍不住晃两下。', '音乐一响脚自己就动了。', '我在下面跳一段，不挡你改字。',
         '节奏不错，跟着摇摇。', '片子放着呢，正好活动一下。', '这段有劲，跳起来！',
         '跟着画面晃，挺自在。', '这段给满分，跳两步庆祝。', '你继续看，我继续晃。',
         '音乐好听，字幕也卡得准。'),
        ('这段好好听～', '跟着音乐晃一晃。', '有点想跟着跳。', '节奏挺舒服的。',
         '小小跳两下～', '听着心情变好了。', '跟着画面摇摇。',
         '这段音乐我喜欢。', '一起听一会儿吧。', '晃着晃着就笑出来了～'),
    ),
    'ed_cheer': (
        ('改得好，这句顺多了。', '利落，这下干净。', '刚才那处改对了，看着舒服。',
         '又修好一处！', '这改动清楚多了。', '这改法我站你。',
         '漂亮，接着来。', '一处一处修，快得很。', '改完这句顺眼多了吧？',
         '我看着呢，改得挺准。'),
        ('改得真好。', '又修好一处了～', '越来越顺了。', '给你拍拍手。',
         '这样改清楚多了。', '辛苦了，改得很细。', '一点一点变好了～',
         '挺好的。', '我看到了，改得准。', '继续加油吧。'),
    ),
    # 2026-12-08 (user: more props than the book and the wrench; more to do on every page)
    'ed_listen': (
        ('耳机戴上，这句说的啥来着？', '这段声音挺清楚。', '跟着点点头，别管我，你改你的。',
         '耳机一戴，世界清静。', '这句语速够快的，字幕得跟紧。', '听着呢，音量刚好。',
         '这声音听着顺耳。', '这段配乐不错，循环都行。', '刚才那下停顿，我差点以为播完了。',
         '耳朵这么长，不听白不听。', '边听边点头，节奏对了。'),
        ('戴上耳机听一听。', '声音很清楚。', '跟着节拍点点头～', '这段音乐好听。', '我帮你听着呢。',
         '耳机有点大，往下滑了。', '听着很舒服～', '这句说得好快。', '戴着耳机暖暖的。', '一边听一边陪你。'),
    ),
    'ed_listen_quiet': (
        ('咦，没声？按一下播放我再听。', '耳机戴好了，就等你播。', '静得能听见自己眨眼……放一段？',
         '没在播啊，那我先戴着占个位。', '播放键在那儿，按下去我帮你听。', '戴半天才发现没放，白摆造型了。',
         '想听哪句点一下字幕就能跳过去。', '静悄悄的，在专心改字吧，我不吵你。', '空格一按就能播，我随时听着。',
         '耳机里只有风声……行吧，是我自己喘气。'),
        ('咦，没声音呢。', '等你按播放。', '安安静静的也挺好～', '耳机先戴着等。', '想听的时候叫我。',
         '没在播，我乖乖等着。', '在认真改字吧，我不出声。', '按一下空格就能听。', '我准备好听了～',
         '不急，慢慢来。'),
    ),
    'ed_tea': (
        ('改累了喝口茶，我先替你喝一口。', '热茶配字幕，还挺讲究。', '茶是热的，人是醒的，挺好。',
         '你忙你的，我负责把茶喝完。', '润润嗓子，虽然说话的不是我。', '奖励自己一杯，你也去倒点水。',
         '嘶，烫……慢慢喝，字也慢慢改。', '茶歇到了，眼睛歇十秒。', '一口茶一行字，节奏刚好。',
         '喝完这杯帮你盯后半段。', '坐久了记得喝水，别光看我喝。'),
        ('喝口热茶歇一会。', '呼，暖暖的～', '茶挺香的。', '你也喝点水吧。', '慢慢喝，慢慢改。', '小口喝。',
         '有点烫，吹一吹～', '喝完精神点了。', '陪你歇一下。', '暖乎乎的。'),
    ),
    'ed_notes': (
        ('这句改得好，记本子上了。', '记一笔，这处断句不错。', '今天的修改要点全抄下来了。',
         '你今天改得最多的是哪个词来着？', '好记性不如烂笔头，我也记着。', '写下来了，下回别再认错。',
         '本子快满了，今天干得不少。', '这种名字，放进术语库更省事。', '这个专有名词我先画个圈。',
         '笔记最后一条：今天也没白坐。', '别偷看，工作日志。'),
        ('记到小本本上了。', '写下来了～', '这句要记着。', '我也在认真记笔记。', '一笔一划慢慢写。', '今天学到不少。',
         '记好了，不会忘～', '本子快写满了。', '把你改的记一记。', '写完这行就好。'),
    ),
    'ed_snack': (
        ('咔嚓——别看我，吃东西不耽误看字幕。', '加餐时间，胡萝卜管够。', '补口体力，接着盯错字。',
         '这根脆，听声就知道新鲜。', '你改一行我啃一口，看谁快。', '嚼着呢……哎，刚才那句好像有错字。',
         '兔子啃胡萝卜天经地义，不算摸鱼。', '啃完这根立马认真干活。', '来一口不？哦，你够不着。',
         '咔嚓！对了，你吃饭没？', '零食在手，干活不愁。'),
        ('咔嚓咔嚓～', '胡萝卜甜甜的。', '吃一口有力气了。', '小口慢慢啃。', '你也记得吃点东西。', '好脆～',
         '加餐时间。', '啃完继续陪你改。', '挺好吃的。', '嚼嚼……'),
    ),
    'record_note': (
        ('这条没跑完，我先记下，回头查原因。', '记一笔：失败了，日志里应该有线索。', '本子上添一条，免得忘了重跑。',
         '先记着，有空点开看卡哪步了。', '失败记录也留档，下回少踩坑。', '写下来了，这个文件回头再试。',
         '记好了，重跑前先瞅眼设置。', '这条得查查，做个记号。', '登记上了，别急，先看原因再跑。',
         '笔记：这条没跑成，不是你的错。'),
        ('这条没成，记下来。', '我帮你记着。', '写本子上了，不会忘～', '没关系，回头再试。',
         '先做个记号。', '记好了，等下再看。', '失败了不要紧的。', '回头我陪你再跑一次。', '慢慢来，先记一笔。',
         '小本本上添一条～'),
    ),
    'ed_doze': (
        ('我没睡！闭眼帮你听字幕呢。', '醒着呢，眼睛歇一秒而已。', '哈？一直在看，真的！',
         '刚才在思考，没打瞌睡。', '谁睡着了，我在默背字幕。', '吓醒……不对，本来就醒着！',
         '没睡，耳朵一直竖着呢。', '眼皮自己合上的，不赖我。', '醒了醒了，改到哪条了？',
         '咳，刚才是省电模式。'),
        ('我没有睡着……', '呀，差点睡着了。', '醒了醒了。', '眼睛自己闭上了……',
         '没有偷懒……', '哈……我在呢。', '好像做了个小梦。',
         '揉揉眼睛，继续陪你～', '我一直在听着呢。', '刚才有点困了……'),
    ),
    'term_study': (
        ('「{term}」……记住了，下次听到我认得。', '翻到「{term}」，挺好记。', '「{term}」，写进脑子了。',
         '看一眼「{term}」，写法记牢。', '这个「{term}」，校对时我盯着。', '「{term}」，念两遍就熟了。',
         '原来「{term}」这么写。', '「{term}」也背下来，词库越来越熟。', '「{term}」……以前好像见过！',
         '「{term}」，念着还挺拗口。'),
        ('「{term}」，记住了。', '翻到了「{term}」～', '「{term}」，名字挺特别的。', '认真背一下：「{term}」。',
         '「{term}」，记本子上了。', '这个词是「{term}」。', '「{term}」，念着有意思～',
         '学会「{term}」了。', '「{term}」，下次不写错。', '仔细看看「{term}」。'),
    ),
    'term_library': (
        ('《{name}》，{count} 个词，挺厚实。', '这本《{name}》收了 {count} 个词。', '《{name}》攒了 {count} 个词，不少啊。',
         '巡逻到《{name}》，{count} 个词都在。', '《{name}》，{count} 个词，排得齐整。', '跳上《{name}》看看，{count} 个词。',
         '《{name}》我也翻过，{count} 个词。', '《{name}》有 {count} 个词，还要补新的吗？', '踩一下《{name}》，{count} 个词，结实！',
         '《{name}》这 {count} 个词，识别时会用上。'),
        ('《{name}》有 {count} 个词呢。', '跳到《{name}》上了～', '《{name}》，{count} 个词。', '这本《{name}》挺厚的。',
         '《{name}》攒了 {count} 个词～', '看看《{name}》。', '《{name}》里好多词。',
         '《{name}》，{count} 个，真不少。', '来看看《{name}》。', '《{name}》整整齐齐的。'),
    ),
    'search_peek': (
        ('找{what}直接在这儿输几个字就行。', '我坐搜索框上，找{what}从这儿进。', '这框能搜{what}，记不全也能翻出来。',
         '找不到{what}？先这儿搜搜。', '借搜索框坐会儿，它能搜{what}。', '想找哪个{what}？打两个字试试。',
         '这儿搜{what}最快，比一页页翻强。', '帮你看门，搜{what}走这边。', '搜索框我先占着，要用喊我让开。',
         '输几个字就能筛{what}，省事。'),
        ('找{what}可以在这里搜。', '坐在搜索框上歇会儿～', '这里能搜{what}。', '想找{what}吗？打字试试。',
         '搜索框坐着挺稳的。', '找{what}从这里开始。', '输几个字就能找到{what}～',
         '我帮你看着搜索框。', '要用的时候我让开。', '这里搜{what}方便。'),
    ),
    'record_browse': (
        ('《{name}》，这片我记得。', '翻到《{name}》的记录了。', '《{name}》……那次跑得挺顺吧？',
         '《{name}》的记录都在这儿。', '《{name}》，以前做过的，留着档呢。', '巡逻记录：《{name}》，在！',
         '《{name}》要重新打开结果也从这儿进。', '这条是《{name}》，时间记得清清楚楚。', '《{name}》，又一条做过的片子。',
         '踩一下《{name}》，记录完好。'),
        ('《{name}》，我记得。', '看到《{name}》了～', '《{name}》的记录在这里。', '翻翻《{name}》。',
         '《{name}》，做过的呢。', '这条是《{name}》。', '《{name}》，记录好好的。',
         '来看看《{name}》～', '《{name}》，有点怀念。', '《{name}》整整齐齐的。'),
    ),
    'record_good': (
        ('盖章，这次识别漂亮！', '成功的记录，赏个红章。', '顺顺利利跑完，值得夸。',
         '成功，这条给五星。', '没出岔子，盖章通过。', '这回干得利落，章盖上了。',
         '跑成的记录看着就痛快。', '全绿，盖章！', '又攒下一条成功记录。',
         '好记录，章没盖歪吧？'),
        ('盖个小章，完成了～', '这条做得很好。', '成功的记录，真好。', '给它盖个章。',
         '顺顺利利跑完了～', '盖章通过。', '挺稳的一次识别。',
         '这条干干净净的。', '我给它盖好章了。', '成功了，拍拍手。'),
    ),
    'record_failed': (
        ('这条没跑完，点「详情」能看卡在哪步。', '失败了，原因在详情里，要不要看？', '这条卡住了，喊我能帮你翻原始记录。',
         '别慌，详情里写着哪步出的错。', '这条红了，想重试从这里进。', '没跑成的这条，我可以帮你查。',
         '出了点毛病，先点开详情看看。', '红色这条，问我就能看记录分析。', '没跑完，原因查得到。',
         '失败了没事，详情里有线索。'),
        ('这条没跑完……', '这次失败了，详情里能看原因。', '别急，可以叫我帮你看看。', '这条卡住了。',
         '要不要点开详情？', '我可以帮你查原因的～', '失败了也没关系。',
         '这条红了，要看看吗？', '重试一下说不定就好了。', '我陪你一起找原因。'),
    ),
}


def _shown(widget) -> bool:
    try:
        return widget is not None and widget.isVisible() and not widget.visibleRegion().isEmpty()
    except RuntimeError:
        return False


def _short(text, limit: int = 14) -> str:
    words = ' '.join(str(text or '').split())
    return words if len(words) <= limit else words[:limit - 1] + '…'


class PageErrands:
    """Mixed into BunnyErrands (``self`` is the errands)."""

    # ------------------------------------------------------------ shared
    def _say_pool(self, key: str, **values) -> None:
        text = self._from_pool(key)
        try:
            text = text.format(**values)
        except (KeyError, IndexError, ValueError):
            return
        self._line(text)

    def _editor_say(self, key: str, chance: float = .75, **values) -> None:
        now = time.monotonic()
        if now - getattr(self, '_editor_line_at', -1e9) < EDITOR_LINE_GAP_S or random.random() > chance:
            return
        self._editor_line_at = now
        self._say_pool(key, **values)

    def _go(self, spot):
        if spot is not None and math.hypot(spot.x() - self.puck.pos.x(), spot.y() - self.puck.pos.y()) > 3:
            from .bunny_errands import Hop
            yield Hop(self, spot)
        self.home = QPointF(self.puck.pos)

    # ------------------------------------------------------------ the editor
    def _project(self):
        studio = self._studio()
        return getattr(studio, 'project', None) if studio is not None else None

    def _video_rect(self):
        studio = self._studio()
        video = getattr(studio, 'video_overlay_host', None) if studio is not None else None
        return self._rect(video) if _shown(video) else None

    def editor_playing(self) -> bool:
        studio = self._studio()
        video = getattr(studio, 'video', None) if studio is not None else None
        try:
            return video is not None and not bool(video.playback_position_snapshot().paused)
        except Exception:  # noqa: BLE001 - no player: not playing
            return False

    def editor_watch(self) -> None:
        """Called from ``_consider`` in the editor: playback and edits, for her choices."""
        now = time.monotonic()
        self.__dict__.setdefault('_editor_since', now)
        playing = self.editor_playing()
        if playing and not getattr(self, '_playing_since', 0.0):
            self._playing_since = now
        elif not playing:
            self._playing_since = 0.0
        studio = self._studio()
        stack = getattr(studio, 'undo_stack', None) if studio is not None else None
        try:
            index = stack.index() if stack is not None else None
        except RuntimeError:
            index = None
        last = getattr(self, '_undo_index', None)
        self._undo_index = index
        if index is not None and last is not None and index > last:
            self._edited_at = now

    def editor_pick(self):
        spots = self._safe_spots()
        nest = self.chat.nest
        if not spots:
            return ('to_bed', True) if nest.open else None       # the column took the last free places
        here = QPointF(self.puck.pos)

        def far(spot):
            return math.hypot(spot.x() - here.x(), spot.y() - here.y())
        near = min(spots, key=far)
        from .bunny_errands import PLACED_QUIET_S
        placed = time.monotonic() - self.puck.placed_at < PLACED_QUIET_S
        safe = self._safe_here()
        spot = QPointF(here) if safe and (placed or random.random() < .75) else near
        now = time.monotonic()
        # nap 1.4 -> 1.9 (2026-12-08): four more things to do below; her nap keeps the share it had (about 9%).
        options = [('nap', spot, 1.9), ('ed_read', spot, 3.0), ('ed_glasses', spot, 1.6), ('ed_stretch', spot, 1.2),
                   ('ed_count', spot, 1.3), ('ed_doze', spot, 1.2), ('ed_peek', spot, 1.0)]
        # 2026-12-08 (user: more props, more to do on every page): tea, a carrot, notes, headphones.
        playing = bool(getattr(self, '_playing_since', 0.0))
        edited = now - getattr(self, '_edited_at', -1e9) < 15.0
        options += [('ed_tea', spot, 1.5), ('ed_snack', spot, 1.2), ('ed_notes', spot, 2.6 if edited else 1.3),
                    ('ed_listen', spot, 3.0 if playing else 1.0)]
        if self._video_rect() is not None:
            options.append(('ed_watch', spot, 2.4))
        if getattr(self, '_playing_since', 0.0) and now - self._playing_since > DANCE_AFTER_S:
            options.append(('ed_dance', spot, 3.0))
        if now - getattr(self, '_key_at', -1e9) < TYPING_S:
            options.append(('ed_drum', spot, 3.0))
        if now - getattr(self, '_edited_at', -1e9) < 12.0 and now - getattr(self, '_cheered_at', -1e9) > CHEER_GAP_S:
            options.append(('ed_cheer', spot, 4.0))
        others = [other for other in spots if far(other) > 70]
        if others and not placed:
            options.append(('ed_patrol', random.choice(others), 2.0))
        if nest.open:                                             # she sleeps in her nest instead
            options = [item for item in options if item[0] not in ('nap', 'ed_doze')]
        fresh = [item for item in options if item[0] != self.last] or options
        name, target, _weight = random.choices(fresh, weights=[item[2] for item in fresh])[0]
        return name, target

    def _cue_line(self) -> str:
        project = self._project()
        cues = [cue for cue in (getattr(project, 'cues', None) or ()) if 2 <= len(str(getattr(cue, 'text', '')).strip()) <= 18]
        return _short(random.choice(cues).text, 16) if cues else ''

    def _ed_read(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.hold('book')
            mascot.play('read')
            self._focus((0.0, .75))
            yield 2.2
            cue = self._cue_line()
            if cue:
                self._editor_say('ed_read', cue=cue)
            yield random.uniform(3.0, 5.0)
            self._focus((random.choice((-.7, .7)), .1))       # a look up from the page
            yield .8
            self._focus((0.0, .75))
            yield random.uniform(1.5, 3.0)
            mascot.stop_move('read')
            mascot.put_away('book')
            mascot.act('yes')
            yield .9
        finally:
            mascot.stop_move('read')
            self._cleanup(prop=True)

    def _ed_watch(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            video = self._video_rect()
            body = self._drawn(self.puck.pos)
            if video is not None:
                dx = video.center().x() - body.center().x()
                dy = video.center().y() - body.center().y()
                length = max(1.0, math.hypot(dx, dy))
                self._face(dx < 0)
                self._focus((max(-1.0, min(1.0, 1.4 * dx / length)), max(-.6, min(.6, dy / length))))
            yield 1.2
            if self.editor_playing():
                mascot.stick('notes')
                for _ in range(3):
                    mascot.play('nod')
                    yield 1.1
            else:
                mascot.act(random.choice(('wonder', 'hmm')))
                yield 1.6
            self._editor_say('ed_watch', chance=.55)
            yield random.uniform(2.0, 3.5)
        finally:
            self._cleanup(prop=False)

    def _ed_glasses(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('fog')
            yield 2.3
            self._editor_say('ed_glasses', chance=.6)
            mascot.act('serious')
            yield 1.4
        finally:
            self._cleanup(moves=('fog',), prop=False)

    def _ed_stretch(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('yawn')
            yield 1.9
            mascot.act('stretch')
            yield 1.7
            minutes = int((time.monotonic() - getattr(self, '_editor_since', time.monotonic())) / 60)
            self._editor_say('ed_stretch', chance=1.0 if minutes >= REST_AFTER_MIN else .45, minutes=max(1, minutes))
            yield 1.0
        finally:
            self._cleanup(moves=('yawn', 'stretch'), prop=False)

    def _ed_count(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('peer')                        # 2026-12-08: a real magnifier in her paw
            mascot.hold('magnifier')
            self._focus((.6, .5))
            yield 2.6
            mascot.stop_move('peer')
            mascot.put_away('magnifier')
            count = len(getattr(self._project(), 'cues', None) or ())
            if count:
                mascot.act('idea')
                self._editor_say('ed_count', count=count)
            yield 1.6
        finally:
            self._cleanup(moves=('peer',))

    def _ed_drum(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('drum')
            self._editor_say('ed_drum', chance=.6)
            yield random.uniform(2.6, 4.0)
            mascot.stop_move('drum')
            mascot.act('yes')
            yield .8
        finally:
            self._cleanup(moves=('drum',), prop=False)

    def _ed_dance(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('dance')
            mascot.stick('notes')
            self._editor_say('ed_dance', chance=.6)
            yield 3.3
            if self.editor_playing() and random.random() < .5:
                mascot.play('dance')
                yield 3.3
        finally:
            self._cleanup(moves=('dance',), prop=False)

    def _ed_cheer(self, spot):
        mascot = self.mascot
        self._cheered_at = time.monotonic()
        try:
            yield from self._go(spot)
            if random.random() < .6:                   # 2026-12-08: a little flag waved for you
                mascot.play('wave_flag')
                mascot.hold('flag')
                yield 1.7
                mascot.stop_move('wave_flag')
                mascot.put_away('flag')
            mascot.act(random.choice(('love', 'bloom', 'excited')))
            self._overlay().burst('sparkle', self.puck.window_point((458.0, 300.0)), self.clock(), .7)
            self._editor_say('ed_cheer', chance=.8)
            yield 2.0
        finally:
            self._cleanup(moves=('wave_flag',))

    # 2026-12-08 (user: 「可以給她新增更多道具讓她不止讀書和扳手修理」, more to do in every scene): four
    # more quiet things in the editor, each with something in her paws (``design/bunny_props``).
    def _ed_listen(self, spot):
        """Headphones on: with the video playing she nods along to it; with nothing playing she waits."""
        mascot = self.mascot
        try:
            yield from self._go(spot)
            video = self._video_rect()
            if video is not None:
                self._face(video.center().x() < self._drawn(self.puck.pos).center().x())
            mascot.hold('headphones')
            yield .6
            if self.editor_playing():
                mascot.play('bob')
                mascot.stick('notes')
                self._editor_say('ed_listen', chance=.6)
                for _ in range(random.randint(4, 7)):
                    yield 1.0
                    if not self.editor_playing():
                        break                              # it stopped: so does she
                mascot.stop_move('bob')
            else:
                mascot.play('tilt')
                yield 1.6
                self._editor_say('ed_listen_quiet', chance=.5)
                yield 1.4
            mascot.unstick('notes')
            mascot.put_away('headphones')
            yield .4
        finally:
            mascot.unstick('notes')
            self._cleanup(moves=('bob',))

    def _ed_tea(self, spot):
        from ..design.bunny_moves import SIP_S
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('sip')
            mascot.hold('teacup')
            yield SIP_S * random.choice((1, 2)) - .1       # whole sips
            self._editor_say('ed_tea', chance=.6)
            yield SIP_S
            mascot.stop_move('sip')
            mascot.put_away('teacup')
            mascot.act(random.choice(('yes', 'bloom')))
            yield .8
        finally:
            self._cleanup(moves=('sip',))

    def _ed_notes(self, spot):
        from ..design.bunny_moves import WRITE_S
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('write')
            mascot.hold('notes')
            self._focus((-.4, .8))
            yield WRITE_S * random.choice((1, 2)) - .1     # whole lines
            self._editor_say('ed_notes', chance=.6)
            yield WRITE_S
            mascot.stop_move('write')
            mascot.put_away('notes')
            mascot.act(random.choice(('yes', 'idea')))
            yield .8
        finally:
            self._cleanup(moves=('write',))

    def _ed_snack(self, spot):
        from ..design.bunny_props import CARROT_BITE_S, CARROT_BITES
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('nibble')
            mascot.hold('carrot')
            yield CARROT_BITE_S * 2
            self._editor_say('ed_snack', chance=.6)
            yield CARROT_BITE_S * (CARROT_BITES - 2) + .7  # down to the last piece
            mascot.stop_move('nibble')
            mascot.put_away('carrot')
            mascot.act(random.choice(('yes', 'bloom')))
            yield .8
        finally:
            self._cleanup(moves=('nibble',))

    def _ed_doze(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('doze')
            mascot.stick('zzz')
            yield random.uniform(4.0, 7.0)
            mascot.unstick('zzz')
            mascot.stop_move('doze')
            mascot.play('wake')
            mascot.stick('exclaim')
            yield .6
            self._editor_say('ed_doze', chance=.7)
            mascot.act('startled')
            yield 1.2
        finally:
            mascot.unstick('zzz')
            self._cleanup(moves=('doze', 'wake'), prop=False)

    def _ed_peek(self, spot):
        mascot = self.mascot
        try:
            yield from self._go(spot)
            mascot.play('peek')
            yield 2.3
            mascot.act(random.choice(('hello', 'smirk')))
            yield 1.4
        finally:
            self._cleanup(moves=('peek',), prop=False)

    def _ed_patrol(self, spot):
        mascot = self.mascot
        try:
            mascot.play('search')
            yield 1.2
            mascot.stop_move('search')
            yield from self._go(spot)
            mascot.act(random.choice(('hmm', 'yes', 'wonder')))
            yield 1.0
        finally:
            self._cleanup(moves=('search',), prop=False)

    # ------------------------------------------------------------ 术语库 / 识别记录
    def _term_view(self):
        page = getattr(self.window, 'term_library_page', None)
        return getattr(page, 'library', None) if page is not None else None

    def _visible_rows(self, view, limit: int = 12) -> list:
        """(index, window rect) of the rows of an item view that show whole."""
        try:
            model = view.model()
            viewport = view.viewport()
        except (AttributeError, RuntimeError):
            return []
        if model is None:
            return []
        rows = []
        seen = viewport.rect()
        for row in range(min(model.rowCount(QModelIndex()), 400)):
            index = model.index(row, 0)
            rect = view.visualRect(index)
            if not rect.isValid() or not seen.contains(rect.adjusted(2, 2, -2, -2)):
                if rows and rect.top() > seen.bottom():
                    break
                continue
            rows.append((index, QRect(viewport.mapTo(self.window, rect.topLeft()), rect.size())))
            if len(rows) >= limit:
                break
        return rows

    def _beside(self, rect: QRect):
        """(spot, mirrored) with her front paw at ``rect``'s nearer side, or None."""
        from .bunny_errands import PAW_FRONT
        here = self.puck.pos
        options = []
        for mirrored, x in ((False, rect.left() + 6), (True, rect.right() - 6)):
            spot = self.puck.spot_for(PAW_FRONT, QPointF(x, rect.center().y()), mirrored=mirrored)
            if self._fits(spot):
                options.append((math.hypot(spot.x() - here.x(), spot.y() - here.y()), spot, mirrored))
        if not options:
            return None
        options.sort(key=lambda row: row[0])
        return options[0][1], options[0][2]

    def page_candidates(self, context: str) -> list:
        found = []
        if context == 'terms':
            library = self._term_view()
            if library is None:
                return []
            listing = getattr(library, 'listing', None)
            if _shown(listing):
                rows = [(index, rect) for index, rect in self._visible_rows(listing)
                        if str(index.data(Qt.ItemDataRole.DisplayRole) or '').strip() and self._beside(rect) is not None]
                if rows:
                    found += [('term_study', random.choice(rows))] * 3
            games = getattr(library, 'game_list', None)
            if _shown(games):
                rows = self._library_rows(games)
                if len(rows) >= 2:
                    found += [('library_hop', rows)] * 2
            search = getattr(library, 'search', None)
            if _shown(search) and self._seat_spot(search) is not None:
                found.append(('search_seat', (search, '词')))
        elif context == 'history':
            page = self.window.built_page('history') if callable(getattr(self.window, 'built_page', None)) else None
            if page is None:
                return []
            groups = [group for group in getattr(page, '_groups', {}).values() if _shown(getattr(group, 'header', None))
                      and self._seat_spot(group.header, point=self._feet()) is not None]
            if len(groups) >= 1:
                found += [('record_browse', groups)] * 2
            cards = [card for card in getattr(page, '_cards', []) if _shown(card) and self._beside(self._rect(card)) is not None]
            if cards:
                found += [('record_stamp', random.choice(cards))] * 2
            search = getattr(page, 'search', None)
            if _shown(search) and self._seat_spot(search) is not None:
                found.append(('search_seat', (search, '记录')))
        return found

    def _library_rows(self, games) -> list:
        rows = []
        for row in range(min(games.count(), 60)):
            item = games.item(row)
            widget = games.itemWidget(item)
            rect = games.visualItemRect(item)
            if widget is None or not games.viewport().rect().contains(rect.adjusted(2, 2, -2, -2)):
                continue
            name = getattr(getattr(widget, 'name_label', None), 'text', lambda: '')()
            count = getattr(getattr(widget, 'count_label', None), 'text', lambda: '')()
            if name and self._beside(self._rect(widget)) is not None:
                rows.append((widget, _short(name, 10), ''.join(ch for ch in str(count) if ch.isdigit()) or str(count)))
        return rows

    def _term_study(self, target):
        index, rect = target
        mascot = self.mascot
        term = _short(index.data(Qt.ItemDataRole.DisplayRole), 12)
        place = self._beside(rect)
        if place is None or not term:
            return
        from .bunny_errands import Hop
        try:
            yield Hop(self, place[0])
            side = self._face(place[1])
            mascot.play('peer')                        # 2026-12-08: a real magnifier in her paw
            mascot.hold('magnifier')
            self._focus((.85 * side, .1))
            now = self.clock()
            self._overlay().burst('sparkle', QPointF(rect.center()), now, 1.0)
            yield 2.2
            mascot.stop_move('peer')
            mascot.put_away('magnifier')
            mascot.act(random.choice(('idea', 'yes', 'serious')))
            self._say_pool('term_study', term=term)
            yield 1.8
            if random.random() < .4:                   # ... and now and then she writes the term down
                from ..design.bunny_moves import WRITE_S
                mascot.play('write')
                mascot.hold('notes')
                self._focus((-.4, .8))
                yield WRITE_S - .1
                mascot.stop_move('write')
                mascot.put_away('notes')
                yield .4
        finally:
            self._cleanup(moves=('peer', 'write'))
        yield Hop(self, self.home)

    def _library_hop(self, rows):
        from .bunny_errands import Hop
        mascot = self.mascot
        chain = rows[:]
        random.shuffle(chain)
        chain = chain[:random.choice((2, 3))]
        try:
            for index, (widget, name, count) in enumerate(chain):
                place = self._beside(self._rect(widget))
                if place is None:
                    continue
                yield Hop(self, place[0])
                side = self._face(place[1])
                self._focus((.85 * side, 0.0))
                self.fx.kick(widget, pivot=(.5, 1.0), angle=10 * side, squash=1.2)
                if index == len(chain) - 1 or random.random() < .4:
                    self._say_pool('term_library', name=name, count=count)
                mascot.act(random.choice(('wonder', 'yes', 'hmm')))
                yield random.uniform(1.0, 1.6)
        finally:
            self._cleanup(*[row[0] for row in chain], prop=False)
        yield Hop(self, self.home)

    def _search_seat(self, target):
        widget, what = target
        mascot = self.mascot
        spot = self._seat_spot(widget)
        if spot is None:
            return
        from .bunny_errands import Leap
        try:
            yield Leap(self, spot, height=40)
            self.fx.hold(widget, pivot=(.5, 1.0), y=2, squash=.02)
            mascot.play('sit')
            self._focus((0.0, .6))
            yield 1.0
            self._say_pool('search_peek', what=what)
            yield random.uniform(4.0, 7.0)
        finally:
            self._cleanup(widget, moves=('sit',), prop=False)
        self.home = QPointF(self.puck.pos)            # she stays up there for a while

    def _record_browse(self, groups):
        from .bunny_errands import Leap
        mascot = self.mascot
        chain = sorted(groups, key=lambda group: self._rect(group.header).top())[:random.choice((2, 3))]
        standing = []
        try:
            for index, group in enumerate(chain):
                header = group.header
                spot = self._seat_spot(header, point=self._feet())
                if spot is None:
                    continue

                def landed(widget=header):
                    self.fx.kick(widget, pivot=(.5, 1.0), squash=1.6, y=30)
                    standing.append(widget)
                yield Leap(self, spot, height=48, on_land=landed)
                title = _short(getattr(getattr(group, 'title', None), 'text', lambda: '')(), 12)
                if title and (index == 0 or random.random() < .5):
                    self._say_pool('record_browse', name=title)
                mascot.play('peer')                    # 2026-12-08: a real magnifier in her paw
                mascot.hold('magnifier')
                self._focus((0.0, .7))
                yield random.uniform(1.4, 2.0)
                mascot.stop_move('peer')
                mascot.put_away('magnifier')
                yield .2
            yield Leap(self, self.home, height=46)
        finally:
            self._cleanup(*standing, moves=('peer',))

    def _record_stamp(self, card):
        from .bunny_errands import Hop
        try:
            from ..recognition.recognition_history import _FAILED_LIKE as failed_like
        except ImportError:                                # pragma: no cover
            failed_like = ('failed', 'error', 'cancelled')
        mascot = self.mascot
        place = self._beside(self._rect(card))
        if place is None:
            return
        status = str(getattr(getattr(card, 'record', None), 'status', '') or '')
        failed = status in failed_like
        try:
            yield Hop(self, place[0])
            side = self._face(place[1])
            if failed:
                mascot.act('wonder')
                self.fx.shake(card, .6, self.clock(), px=1.0, degrees=1.0)
                yield 1.2
                if random.random() < .5:               # 2026-12-08: she writes it down
                    from ..design.bunny_moves import WRITE_S
                    mascot.play('write')
                    mascot.hold('notes')
                    self._focus((-.4, .8))
                    self._say_pool('record_note')
                    yield WRITE_S - .1
                    mascot.stop_move('write')
                    mascot.put_away('notes')
                    yield .5
                else:
                    self._say_pool('record_failed')
                    mascot.act('serious')
                    yield 2.0
            else:
                yield from self._knocks(card, 1, side)
                self._overlay().burst('sparkle', QPointF(self._rect(card).center()), self.clock(), .8)
                self._say_pool('record_good')
                mascot.act(random.choice(('yes', 'cheer', 'bloom')))
                yield 1.6
        finally:
            self._cleanup(card, moves=('knock', 'write'))
        yield Hop(self, self.home)


__all__ = ['HISTORY_PAGE', 'LIST_HEIGHT', 'PAGE_POOLS', 'PageErrands', 'TERMS_PAGE']
