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
        ('啪叽！……地板怎么这么硬！', '扑、扑空了……脸先着地了……', '哎哟！这下摔得结结实实……',
         '咚！……刚才那一下谁都没看见对吧？', '呜哇——指针跑了，地板接住了我……', '失手了……坏事果然不能做……',
         '啪！……就差一点点，地心引力太狠了！', '摔了个大马趴……先躺三秒再说……', '呜……扑空还摔跤，今天运气不行……',
         '砰！……我只是想躺一下，才不是没扑到！'),
        ('啪叽……摔倒了……', '呜……扑空了……', '哎呀，地板好硬……', '咚，脸先着地了……',
         '呜呜，没抓到还摔跤……', '小兔子摔倒了……', '扑了个空，好丢脸呀……',
         '地板接住兔白了……', '躺一下下就起来……', '摔得晕乎乎的……'),
    ),
    'pounce_flop_up': (
        ('哼，这次算你跑得快，下回可没这么好运！', '拍拍灰……刚才的事谁都不许提！', '没事没事，我是故意躺一下的。',
         '爬起来了！小摔一跤而已，耳朵都没歪。', '记下了，下次扑之前先看好落脚的地方。', '哼，再从我头顶晃过去试试看！',
         '揉揉脑袋……好啦，假装什么都没发生。', '这一跤先记在指针账上，以后一起算！', '摔一跤也不痛，就是有点没面子……',
         '起来起来，坏事失败也要站得笔直！'),
        ('拍拍灰，站起来啦～', '不痛不痛，兔白很坚强～', '下次要小心一点了……', '呼……没事啦～',
         '揉揉小脑袋，好多了～', '刚才的事要保密哦……', '站稳咯，继续陪你～',
         '再也不乱扑了……大概。', '摔一跤也没关系的～', '耳朵还好好的，放心～'),
    ),
    'ed_read': (
        ('「{cue}」……这句我念了两遍，挺顺的。', '偷看一眼你的稿子：「{cue}」，写得不错嘛。', '「{cue}」——嗯，标点也对，过关！',
         '翻到一句「{cue}」，读起来刚刚好。', '默念中：「{cue}」……没有错字，放心。', '我在帮你通读，「{cue}」这句没毛病。',
         '「{cue}」，这句断得挺舒服的。', '读到「{cue}」了，你改到哪儿我就看到哪儿。', '「{cue}」……这个说法我记下了。',
         '捧着稿子看：「{cue}」，读着很顺口。'),
        ('「{cue}」……读起来好顺呀～', '兔白在看你的稿子：「{cue}」', '「{cue}」，这句写得好好～', '小声念念：「{cue}」',
         '「{cue}」……没有错字哦～', '一起读稿子吧：「{cue}」', '「{cue}」，兔白读懂啦～',
         '翻到这一句：「{cue}」', '「{cue}」……好像很有趣呢～', '认真读稿中：「{cue}」'),
    ),
    'ed_watch': (
        ('我也看看画面……嗯，这段字幕跟得上。', '盯一会儿画面，帮你看看字幕有没有挡住东西。', '画面这里挺好看的，字幕位置也合适。',
         '我坐这儿看片，你专心改就行。', '看着呢看着呢，字幕出来的时机刚好。', '这一段画面我喜欢，字幕别挡住主角就行。',
         '帮你盯着画面，有奇怪的地方我喊你。', '嗯……这一帧的字幕颜色挺显眼的。', '看片时间～字幕跟着嘴型走，舒服。',
         '我在看画面，你在看字幕，分工明确！'),
        ('兔白也来看画面～', '画面好好看呀～', '字幕在画面上很清楚呢～', '陪你一起看片～',
         '看着看着就入迷了……', '这一段好有意思～', '兔白帮你看着画面哦～',
         '字幕出来的时候刚刚好～', '安安静静看一会儿～', '画面里好热闹呀～'),
    ),
    'ed_glasses': (
        ('盯字幕盯得眼镜都起雾了，擦一擦。', '眼镜花了，等我擦干净再接着看。', '擦擦镜片……这下每个字都看清了。',
         '字太密了，眼镜先投降了，擦一下。', '呵一口气，擦擦——嗯，亮了。', '镜片上有个小点，我还以为是错别字。',
         '擦好了！现在连标点都看得清清楚楚。', '看太久了，眼镜比我还累。', '擦眼镜中，你也眨眨眼休息一下。',
         '干净了！继续帮你盯错字。'),
        ('眼镜起雾啦，擦一擦～', '擦擦镜片，看得更清楚～', '呼……擦干净咯～', '眼镜要亮晶晶的才行～',
         '擦一擦，继续陪你看字幕～', '镜片干净啦，好清楚～', '看太久眼镜都累了呢～',
         '擦好了，兔白又精神了～', '你也揉揉眼睛吧～', '亮晶晶的镜片，好舒服～'),
    ),
    'ed_stretch': (
        ('坐太久了，活动活动……你也起来走两步？', '腰都坐直了，动一动筋骨。', '休息十秒——好，满血回来了。',
         '活动一下爪子，下一段继续。', '舒展完毕！字幕还有好多，慢慢来。', '你已经改了好一阵了，喝口水吧。',
         '动一动，脑子才转得快。', '换个姿势继续陪你，你也换个姿势吧。', '已经陪你改了 {minutes} 分钟啦，眼睛歇一歇。',
         '舒服了！你要不要也站起来转转脖子？'),
        ('动一动身子～', '坐久了要活动一下哦～', '你也休息一下吧～', '喝口水再继续嘛～',
         '舒展舒展，好舒服～', '慢慢来，不着急的～', '陪你改了 {minutes} 分钟啦，歇一歇～',
         '活动完又有精神啦～', '眼睛累了就看看远处哦～', '兔白陪你，一起加油～'),
    ),
    'ed_count': (
        ('数了一下，这个工程一共 {count} 条字幕。', '{count} 条字幕……你的工作量不小啊。', '清点完毕：{count} 条，一条都没少。',
         '这里有 {count} 条字幕，改到哪儿都有我陪着。', '{count} 条！慢慢改，我帮你看着。', '盘点了一下，{count} 条字幕整整齐齐。',
         '这工程 {count} 条字幕，比我的胡萝卜还多。', '一共 {count} 条，今天能改完一半就很厉害了。', '数到 {count} 了，眼睛差点数花。',
         '{count} 条字幕在这儿排队等你检查。'),
        ('一共有 {count} 条字幕呢～', '兔白数了数：{count} 条～', '{count} 条字幕，辛苦啦～', '数好啦，{count} 条～',
         '有 {count} 条字幕在等你哦～', '{count} 条，慢慢改就好～', '哇，{count} 条字幕好多呀～',
         '{count} 条字幕整整齐齐～', '兔白陪你改完这 {count} 条～', '数完啦，一共 {count} 条～'),
    ),
    'ed_drum': (
        ('你打字我也打，哒哒哒——', '帮你一起敲！虽然我敲的是桌子。', '键盘声好有节奏，我来打拍子。',
         '哒哒哒，改字幕的速度好快。', '我在旁边给你伴奏～', '敲敲敲，错字快走开！',
         '你敲键盘，我敲桌边，配合完美。', '打字好快！我的爪子跟不上了。', '节奏不错，继续继续！',
         '一起加速——哒哒哒哒！'),
        ('兔白也一起敲～', '哒哒哒，陪你打字～', '你打字的声音好好听～', '敲敲敲，加油加油～',
         '跟着你的节奏敲桌子～', '小爪子也在打字哦～', '打字好快呀，好厉害～',
         '兔白给你打拍子～', '哒哒哒～一起努力～', '敲着敲着好开心～'),
    ),
    'ed_dance': (
        ('这段好听，忍不住跟着晃。', '音乐一响，我的脚就自己动了。', '放着片子跳一段，不影响你改。',
         '这个节奏好，跟着摇一摇。', '片子放着呢，我在下面小小跳一下。', '这段声音好有劲，跳起来！',
         '跟着画面一起晃，好开心。', '这段我给满分，跳个舞庆祝一下。', '听着就想动，你继续看，我继续跳。',
         '音乐真不错，字幕也跟得上！'),
        ('这段好好听呀～', '跟着音乐晃一晃～', '兔白也想跳舞～', '好有节奏感呢～',
         '小小跳一下下～', '听着好开心呀～', '跟着画面摇摆～',
         '这段音乐好喜欢～', '一起开心一下吧～', '跳着跳着就笑起来了～'),
    ),
    'ed_cheer': (
        ('改得好！这句顺多了。', '漂亮，这一下改得干净利落。', '刚才那处改得对，我看着都舒服。',
         '又修好一处，进度在涨！', '好改动！字幕更清楚了。', '这个改法我赞成。',
         '干得漂亮，继续保持。', '一处一处修，很快就好。', '改完这句，舒服多了吧？',
         '我在旁边看着呢，改得真不错。'),
        ('改得好棒呀～', '又修好一处啦～', '好厉害，越来越好了～', '兔白给你拍拍手～',
         '这样改好多了呢～', '辛苦啦，改得真好～', '一点一点变完美～',
         '好棒好棒～', '兔白看到啦，改得好～', '继续加油哦～'),
    ),
    # 2026-12-08 (user: more props than the book and the wrench; more to do on every page)
    'ed_listen': (
        ('戴上耳机，帮你听听这句有没有听错。', '嗯嗯，这段声音挺清楚的，字幕对得上。', '跟着节拍点头中，别管我，你继续改。',
         '耳机一戴，世界安静……有错我照样喊你。', '这句语速好快，字幕得跟紧一点。', '我在听呢，听到对不上的地方就举手。',
         '声音和字幕踩在一个点上，舒服。', '这段背景音乐不错，循环一下也行。', '听出来了，刚才那句停顿的位置很准。',
         '耳朵竖起来听——嗯，没毛病。', '边听边点头，说明这段节奏对了。'),
        ('戴上耳机听一听～', '声音好清楚呀～', '跟着节拍点点头～', '这段音乐真好听～', '兔白帮你听着呢～',
         '字幕和声音对上啦～', '嗯嗯，听得很舒服～', '这句说得好快呀～', '耳机里暖暖的～', '一边听一边陪着你～'),
    ),
    'ed_listen_quiet': (
        ('咦，没声音？你按一下播放我再听。', '耳机戴好了，就等你点播放。', '安静得能听见自己眨眼……放一段呗？',
         '没在播呀，那我先戴着占个位。', '播放键在那儿，按下去我帮你听。', '戴了半天才发现没开始，白摆造型了。',
         '想听哪一句？点一下字幕就能跳过去。', '静悄悄的，是在专心改字吧，那我不吵你。', '空格键一按就能播，我随时待命。',
         '耳机里只有风声……哦，那是我自己的呼吸。'),
        ('咦，还没有声音呀～', '等你按播放哦～', '安安静静的也很好～', '耳机先戴着等一等～', '想听的时候叫兔白呀～',
         '没在播放呢，我乖乖等着～', '静悄悄的，你在认真改字吧～', '按一下空格就能听啦～', '兔白准备好听啦～',
         '不着急，慢慢来～'),
    ),
    'ed_tea': (
        ('改累了就喝口茶，我先替你喝一口。', '呼——热茶配字幕，今天也是文化兔。', '茶是热的，时间轴是齐的，完美。',
         '你忙你的，我负责把茶喝完。', '喝口茶润润嗓子，虽然说话的不是我。', '这杯是给自己的奖励，你也去倒一杯吧。',
         '嘶，有点烫……慢慢喝，字幕也慢慢改。', '茶歇时间到，眼睛也该歇十秒了。', '一口茶一行字，效率刚刚好。',
         '喝完这杯，再帮你盯后半段。', '坐久了记得喝水，别光看我喝。'),
        ('喝口热茶歇一歇～', '呼，暖暖的～', '茶好香呀～', '你也喝点水吧～', '慢慢喝，慢慢改～', '小口小口地喝～',
         '有点烫，吹一吹～', '喝完茶更有精神啦～', '陪你一起休息一下～', '暖乎乎的真舒服～'),
    ),
    'ed_notes': (
        ('这句改得好，记到小本本上。', '记一笔：这里的断句值得学。', '唰唰唰——今天的修改要点都在这儿了。',
         '我在记你常改的字，下次好提醒你。', '好记性不如烂笔头，兔白也要做笔记。', '写下来写下来，这个词以后别再认错。',
         '本子快写满了，说明你今天很努力。', '记好了！回头整理成词库就省事了。', '嗯……这个专有名词我先画个圈。',
         '笔记第三条：改完记得保存。', '别偷看，这是我的工作日志。'),
        ('记到小本本上～', '写呀写呀～', '这句要记下来～', '兔白也在认真做笔记哦～', '一笔一划慢慢写～', '今天学到好多呀～',
         '记好啦，不会忘的～', '小本本快写满啦～', '把你改的都记下来～', '写完这一行就好～'),
    ),
    'ed_snack': (
        ('咔嚓咔嚓——别看我，改字幕不耽误吃。', '加餐时间，胡萝卜管够。', '吃一口补充体力，接着帮你盯错字。',
         '这根很脆，听声音就知道新鲜。', '你改一行我啃一口，看谁先完。', '嚼嚼嚼……嗯？刚才那句好像有个错字。',
         '兔子吃胡萝卜，天经地义，不算摸鱼。', '啃完这根就认真干活，真的。', '要不要来一口？哦，你够不着。',
         '咔嚓！对了，你吃饭了吗？', '零食在手，字幕不愁。'),
        ('咔嚓咔嚓～', '胡萝卜甜甜的～', '吃一口就有力气啦～', '小口小口地啃～', '你也记得吃东西哦～', '好脆好脆～',
         '兔白的加餐时间～', '啃完再陪你改～', '好好吃呀～', '嚼嚼嚼～'),
    ),
    'record_note': (
        ('这条没跑完，我先记下来，回头看看原因。', '记一笔：这次失败了，日志里应该有线索。', '小本本上添一条，免得忘了重跑。',
         '先记着，等你有空点开看看是哪一步出的错。', '失败的也要留档，下次少走弯路。', '写下来了：这个文件要再试一次。',
         '记好了，重试之前可以先看看设置。', '唔，这条得查查，我做个记号。', '登记在案，别担心，多半重跑就好。',
         '笔记：这条没成功，不是你的错。'),
        ('这条没成功，记下来～', '兔白帮你记着哦～', '写在小本本上，不会忘～', '没关系，回头再试一次～',
         '先做个记号呀～', '记好啦，等下再看看～', '失败了也不要紧的～', '兔白陪你再试一次～', '慢慢来，记一笔～',
         '小本本上添一条～'),
    ),
    'ed_doze': (
        ('我、我没睡！刚才在闭眼帮你听字幕。', '醒着呢！刚才只是眼睛休息了一秒。', '哈？我一直在看！真的！',
         '刚才那是在思考，不是在打瞌睡。', '谁说我睡着了，我在默背字幕。', '吓醒了……不对，我本来就醒着！',
         '没睡没睡，耳朵一直竖着听呢。', '刚才眼皮自己合上了，不关我的事。', '醒了醒了，你改到哪儿了？',
         '咳，刚才是省电模式。'),
        ('兔白没有睡着哦……', '呀，差点睡着了……', '醒啦醒啦～', '眼睛刚才偷偷闭上了……',
         '没有偷懒哦～', '哈……兔白在呢～', '刚才好像做了个小梦……',
         '揉揉眼睛，继续陪你～', '兔白一直在听着呢～', '咦，刚才有点困了……'),
    ),
    'term_study': (
        ('「{term}」……记住了，下次识别听到我认得。', '翻到「{term}」，这个名字挺好记的。', '「{term}」——写进脑子里了。',
         '研究一下「{term}」，嗯，写法记牢了。', '这个「{term}」，校对的时候我会盯着。', '「{term}」，念两遍就记住了。',
         '原来「{term}」是这么写的，涨知识了。', '把「{term}」也背下来，词库越来越熟。', '「{term}」……这个词我以前见过！',
         '放大镜检查：「{term}」，写法没问题。'),
        ('「{term}」，兔白记住啦～', '翻到了「{term}」～', '「{term}」，好特别的名字～', '认真背：「{term}」～',
         '「{term}」……记在小本本上了～', '这个词是「{term}」呀～', '「{term}」，读起来好有趣～',
         '兔白学会「{term}」啦～', '「{term}」，下次不会写错咯～', '仔细看看「{term}」～'),
    ),
    'term_library': (
        ('《{name}》，{count} 个词，挺丰富的。', '这本《{name}》有 {count} 个词呢。', '《{name}》……{count} 个词，攒了不少。',
         '巡逻到《{name}》，{count} 个词都在。', '《{name}》，{count} 个词，整整齐齐。', '跳到《{name}》上看看——{count} 个词。',
         '《{name}》这本我也翻过，{count} 个词。', '《{name}》，{count} 个词，要不要再补点新词？', '踩一下《{name}》，{count} 个词，结实！',
         '《{name}》有 {count} 个词，识别时会用上。'),
        ('《{name}》有 {count} 个词呢～', '跳到《{name}》上啦～', '《{name}》，{count} 个词～', '这本《{name}》好厚呀～',
         '《{name}》，攒了 {count} 个词～', '看看《{name}》～', '《{name}》里有好多词～',
         '《{name}》，{count} 个，好多呀～', '兔白来看看《{name}》～', '《{name}》整整齐齐的～'),
    ),
    'search_peek': (
        ('要找{what}的话，在这儿输入几个字就行。', '我坐在搜索框上，找{what}从这里开始。', '这个框能搜{what}，名字记不全也能找。',
         '找不到{what}？先在这里搜一搜。', '搜索框借我坐坐，顺便提醒你它能搜{what}。', '想找哪个{what}？打两个字试试。',
         '这里搜{what}最快，比一页页翻省事。', '坐这儿帮你看门——搜{what}请从这里进。', '搜索框我先占着，要用喊我让开。',
         '输几个字就能筛{what}，挺方便的。'),
        ('要找{what}就在这里搜哦～', '兔白坐在搜索框上～', '这里可以搜{what}呢～', '想找{what}吗？打字试试～',
         '搜索框好软，坐一下～', '找{what}从这里开始～', '输入几个字就能找到{what}～',
         '兔白帮你看着搜索框～', '要用的时候兔白就让开～', '这里搜{what}最方便啦～'),
    ),
    'record_browse': (
        ('《{name}》，这个我记得。', '翻到《{name}》的记录了。', '《{name}》……那次识别挺顺的吧？',
         '看看《{name}》，记录都在这儿。', '《{name}》，之前做过的，记录留着呢。', '巡逻记录——《{name}》，到！',
         '《{name}》，要重新打开结果也是从这儿。', '这条是《{name}》，时间都记得清清楚楚。', '《{name}》，又一个做过的视频。',
         '踩一下《{name}》，记录完好。'),
        ('《{name}》，兔白记得～', '看到《{name}》啦～', '《{name}》的记录在这里～', '翻翻《{name}》～',
         '《{name}》，做过的呢～', '这条是《{name}》哦～', '《{name}》，记录好好的～',
         '兔白来看看《{name}》～', '《{name}》，好怀念呀～', '《{name}》整整齐齐～'),
    ),
    'record_good': (
        ('盖个章：这次识别做得好！', '这条是成功的，给它盖个小红章。', '顺利完成的记录，值得表扬。',
         '成功！这条我给五星。', '这条没出问题，盖章通过。', '做得漂亮的一次，章盖上了。',
         '完成的记录看着就舒服。', '这条全绿，盖章！', '又一条成功记录，攒起来了。',
         '好记录，章盖正了没？'),
        ('盖个小章章：完成啦～', '这条做得好好～', '成功的记录，开心～', '给它一个小红花～',
         '顺顺利利完成啦～', '盖章通过～', '好棒的一次识别～',
         '这条亮晶晶的～', '兔白给它盖章啦～', '成功啦，拍拍手～'),
    ),
    'record_failed': (
        ('这条没做完……点「详情」能看出在哪一步停的。', '这次失败了，原因在详情里，要不要看看？', '这条卡住了，可以问我帮你分析原始记录。',
         '失败的记录别慌，详情里写着哪步出的问题。', '这条红了……想重试的话从这里来。', '没成功的这条，我可以帮你查原因。',
         '这次出了点问题，点开详情先看看。', '红色这条，问问我就能看原始记录分析。', '这条没跑完，原因能查到的。',
         '失败了也没关系，详情里有线索。'),
        ('这条没做完呢……', '这次好像失败了，详情里能看原因哦～', '别难过，可以问兔白帮你看看～', '这条卡住了呀……',
         '要不要点开详情看看？', '兔白可以帮你查原因哦～', '失败了也没关系的～',
         '这条红红的，要看看吗？', '重试一下说不定就好啦～', '兔白陪你一起找原因～'),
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
        if not spots:
            return None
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
