"""兔白 busy with the software's own parts while her dialog box is folded away (2026-11-26).

User (2026-11-26): with the dialog box folded away she should do more — play with the software's
parts and animate with them, so she feels like a real character: really take a wrench to the AI
settings gear, really read the term library's book, play on the page's elements.

Round 2, the same night (user): the first errands were not smooth — she seemed to jump to the
place and jump back; before using a button she must plainly do something with it, so one sees
she took the book out of it; the gear fix looked odd and never landed; a dozen more actions that
really affect the buttons (crooked, shaking); and on the home page she may wander to new places,
but in Subtitle Studio she stays where she is.

So now:

* She moves hop by hop (``Hop``: take-off, a little arc, a squash on landing, ears and feet
  bouncing; about 60 px a hop) or with one jump (``Leap``: crouch, arc, landing) — never a
  sudden glide across the page.
* What she does to a button shows on the button (``design.bunny_button_fx``): it rattles, goes
  crooked, jolts at each hit, squashes under her, swings while she hangs on it, springs back with
  a wobble. Borrowed things fly between the button and her paws (``bunny_overlay``).
* Errands (each a generator of steps): fix_gear, read_book, push, tug, stomp, knock, flick,
  tickle, polish, domino, lift, blow, lean_nap, sit_on — and ``wander`` on the home page.
  (2026-12-03, user: too shrill and noisy — ``hang_on``, swinging along the header buttons with
  their jingle, is gone.)

When: with the card folded by the user (or at start), now and then when she rests, the software is
in front, the user has not clicked or typed for a moment and nothing is in the way (a dialog, a
menu, the tutorial, an answer on its way, her dozing). Never in Subtitle Studio. Put down by the
user, she does not wander off for a while; put down gently on a gear, the book
or a seat she starts the matching errand there. A press on her, a page change or the window
resizing stops an errand where it is; borrowed icons go back and the buttons spring back.

Round 3 (2026-11-27, user): more to do in 模型工坊; in the project library (工程库) she hops from
project to project; in Subtitle Studio's editor she must keep clear of the timeline and other
important places — smaller, strolling about, or asleep at the bottom or top of the subtitle list
or the tool panel — so she seems really there. So the errands depend on where she is
(``context``): home / workshop / hub (the studio's project library) / editor. In the editor she
turns smaller with a little spin (``resize``), then only naps in the corners of the subtitle list
and the tool panel (``nap``), moving between them now and then; never over the timeline or the
picture. Out of the editor she grows back. ``card_hop`` (cards of the library, the workshop's
model cards, the home page's cards) and ``inspect`` (a model card under her magnifier) are new.

Round 4 (2026-11-27, user): waiting ten or twenty seconds before she did anything was too long — she
should be lively from the moment she appears. And the pointer: her eyes already follow it; when it
rushes past over her head she leaps up like a cat to catch it, and when it rests on a button near
her she pounces on that button — often enough that people find out she can. So: the first errand
comes after 2.5–4.5 s and the next every 7–14 s; between them she fidgets every few seconds (a
look round, an ear, a little hop, a step or two); ``_watch`` samples the pointer 30 times a second
(``pounce``). None of this in the studio's editor, where she naps.

Everything here runs on ``self.clock`` (``tick``), the mascot's moves on ``mascot.clock`` — a
review replaces both and renders exact frames (``tmp/bunny-roam-20261126/demo.py``). Nothing is
clicked and nothing is sent to the AI.
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

FIRST_S = (2.5, 4.5)          # after she appears (or her card folds away), the first errand
GAP_S = (7.0, 14.0)           # between errands
FIDGET_S = (2.2, 4.5)         # between little fidgets while she waits for the next errand
WATCH_MS = 33                 # the pointer is looked at this often while she stands folded
POUNCE_SPEED = 650.0          # px/s of the pointer over her head that makes her leap for it
# 2026-11-27 (user: she jumped every time the pointer crossed her head; it should be now and then):
# a quick pass over her head makes her leap only with POUNCE_CHANCE, and at most every POUNCE_GAP_S;
# the other passes she only notices (ears up, a look).
POUNCE_CHANCE = 0.3
POUNCE_GAP_S = 12.0
POUNCE_REACH = 260.0          # px she can leap from where she stands
POUNCE_DROP = 20.0            # px below where she stands she may land
CATCH_RADIUS = 56.0           # px from her raised paws to the pointer: caught
DANGLE_S = (2.6, 4.2)         # caught, she hangs on the pointer this long
NOTICE_GAP_S = 3.0
SWAT_HOVER_S = 0.6            # the pointer resting this long on a button near her ...
SWAT_CHANCE = 0.35            # ... makes her pounce on it now and then,
SWAT_GAP_S = 18.0             # ... at most this often
MISCHIEF_S = 10.0             # thrown about, she is up to mischief for this long after landing
SWAT_REACH = 300.0            # px from her body to the button
INPUT_QUIET_S = 2.5           # no click, key or wheel this long before she sets off
PLACED_QUIET_S = 120.0        # put down by the user, she does not wander off for this long
WANDER_SHARE = 0.3            # how often (on the home page) it is a walk to a new place
CHECK_MS = 600
FRAME_MS = 16
PACE = 1.0                    # every duration is this many times as long (tests run them fast)
HOP_PX = 62.0                 # one hop's length
HOP_S = 0.30                  # one hop in the air ...
LAND_S = 0.07                 # ... and the moment on the ground before the next
MAX_HOPS = 12
# Points on her rig canvas (bunny_mascot / rig.json).
FEET = (455.0, 668.0)         # under her shoes
SEAT = (458.0, 652.0)         # where she sits on a ledge (her shoes hang over its edge)
RING = (452.0, 14.0)          # the top of her key ring
PAWS = (458.0, 612.0)
BOOK_AT = (458.0, 628.0)      # the book in her paws
PAW_FRONT = (524.0, 612.0)    # the front edge of her right paw
LIFT_TOP = (458.0, 404.0)     # her paws held over her head ('lift')
# Gears she can mend, in order: the AI card's 「AI 设置」, the home page's 「高级设置」, the header's 「设置」.
GEARS = ('ai_settings_button', 'home_task_settings_button', 'app_settings_button')
SEATS = ('start_button', 'media_frame', 'studio_recent_hero', 'home_process_card', 'add_glossary_button',
         'home_task_settings_button')
HOME_PAGE, STUDIO_PAGE, WORKSHOP_PAGE = '首页', '字幕工作台', '模型工坊'
SMALL_HEIGHT = 96             # her height in the studio's editor (logical px at 100 %)
RESIZE_S = .38                # her size eases to another page's over this long (``Resize``)
NAP_S = (22.0, 42.0)          # one nap in a corner of the editor
DOZE_S = (20.0, 35.0)         # 2026-12-01: dozed off with nothing to do, she wakes by herself after this
EDITOR_QUIET_S = 1.0          # in the editor she may go to a corner even while the user works
ONE_BUTTON = ('push', 'tug', 'knock', 'flick', 'tickle', 'polish', 'lift', 'blow', 'lean_nap')
SNACKS = ('carrot', 'tea')    # 2026-12-08: what she has on a break (``_snack``)
# 2026-12-08 (user: she keeps sneaking up on the pointer; let her rub her head on it to be petted like a
# kitten instead of grabbing it, and now and then flop over and show her belly):
NUZZLE_SHARE = 0.65           # of her approaches to the pointer (a button hover, after a throw): a nuzzle, not a pounce
NUZZLE_HOVER_S = 1.0          # the pointer resting this long near her (off the buttons) ...
NUZZLE_CHANCE = 0.45          # ... makes her creep up to nuzzle it now and then,
NUZZLE_GAP_S = 14.0           # ... at most this often
NUZZLE_REACH = 360.0          # px from her head to the pointer
NUZZLE_STILL_PX = 8.0         # the pointer moving less than this between samples counts as resting
NUZZLE_S = (2.6, 3.6)         # one nuzzle; petting keeps it going ...
NUZZLE_MAX_S = 8.0            # ... up to this long
NUZZLE_LEAN = 0.24            # rad she leans her head into the pointer
HEAD_RUB = (606.0, 286.0)     # rig canvas: the upper side of her head she rubs with (facing right)
PET_SPEED = (25.0, 900.0)     # px/s of the pointer over her head that reads as petting
# 2026-12-08 (user: going for the pointer should move in richer, more natural ways):
POUNCE_WIND_S = 0.45          # before a leap she settles low and shimmies, her eyes on the pointer ('wiggle')
POUNCE_LOST = 300.0           # px past her reach: the pointer gone this far while she took aim, she lets it go
SKID_SHARE = 0.45             # of her misses: she lands on her feet and looks round (the others fall flat)
RETRY_CHANCE = 0.5            # ... and then, the pointer still near, she leaps once more
RETRY_NEAR = 80.0             # px past her reach that still counts as near
BAT_REACH = 0.9               # of her height, from her head: a pointer dawdling this near she bats at
BAT_HOVER_S = 0.7             # ... once it has been there this long
BAT_MOVED_PX = 30.0           # ... and has moved this far (a pointer at rest she nuzzles instead),
BAT_CHANCE = 0.5              # ... now and then,
BAT_GAP_S = 12.0              # ... at most this often
BAT_SWATS = (2, 4)            # swats in one go
BAT_RADIUS = 0.4              # of her height, from her paw to the pointer: the swat lands
BAT_UP = 0.25                 # of her height: a pointer this far above her head's middle she reaches up for
HEAD_MIDDLE = (458.0, 330.0)  # rig canvas
PET_BELLY_S = 2.4             # petted this long: she may roll over and show her belly ...
PET_BELLY_CHANCE = 0.5
BELLY_IDLE_CHANCE = 0.07      # of her fidgets, now and then: she lies down belly up by herself
BELLY_GAP_S = 90.0            # ... at most this often (after petting: BELLY_PET_GAP_S)
BELLY_PET_GAP_S = 25.0
BELLY_LOOPS = (2, 3)          # rolls on her back; a rub or a click adds one, up to BELLY_MAX_LOOPS
BELLY_MAX_LOOPS = 6
# 2026-12-11 (user: petting her on her back gave a grating 「嘻嘻嘻」; she should purr like a kitten, with
# more sounds and more detail):
BELLY_CENTRE = (458.0, 540.0)  # rig canvas: her tummy as she lies (where a stroke is petting)
BELLY_PET_SPEED = (25.0, 1600.0)  # px/s: a brisk tummy rub is still petting (on her head it would be a rush)
BELLY_MAX_S = 24.0            # on her back at most this long, however long she is petted
BELLY_PEEK_AFTER_S = 1.5      # petted this long and then left: she opens her eyes and beckons — more?
BELLY_PEEK_GAP_S = 5.0        # ... at most this often
BELLY_REACH_GAP_S = 1.4       # the pointer hovering above her: a swat up at it at most this often
PURR_SOFT = 0.45              # her purr's loudness for the slowest stroke ...
PURR_FULL_SPEED = 450.0       # ... full from this pointer speed (px/s) up
# 2026-12-11 (user: more ways to play with the pointer): what the pointer's last seconds add up to
# (bunny_pointer_games.PointerTrail), as her pointer watch sees it while she stands free:
GAME_GAP_S = 6.0              # one pointer game at most this often
CIRCLE_S = 4.0                # the pointer going round her within this long ...
CIRCLE_TURNS = 2.0            # ... this many times: she gets dizzy (from half a turn her eyes follow it)
CIRCLE_RING = (.45, 2.4)      # ... between these many of her heights from her middle
TOY_S = 1.5                   # the pointer wiggled to and fro this recently ...
TOY_TURNS = 4                 # ... turning back this often ...
TOY_SPEED = 250.0             # ... this fast (px/s) ...
TOY_SWING = 24.0              # ... in swings this long (px), near her: she pounces like at a cat toy
SHY_S = 1.2                   # the pointer creeping up to her face over this long ...
SHY_CLOSER = .5               # ... this much nearer (of her height) ...
SHY_SPEED = 160.0             # ... never faster (px/s) ...
SHY_WITHIN = .5               # ... ending this near her face (of her height): she turns shy
SHY_CHANCE = .6
SNIFF_NEAR = .22              # of her height: the pointer resting this near her nose ...
SNIFF_HOVER_S = .6            # ... this long: she sniffs it
NOSE = (458.0, 500.0)         # rig canvas
WELCOME_AWAY_S = 45.0         # the pointer out of the window (or the app behind) this long, then back: welcome
WELCOME_GAP_S = 300.0
RECENT_HISTORY = 4

# 2026-11-28: Dual-style (lively = 活泼调皮, soft = 软萌乖巧) head-bubble pools (>= 10 unique lines each).
ERRAND_POOLS = {
    'land_dizzy': (
        ('晕……谁把我甩成陀螺的！', '眼前一堆星星绕圈飘。', '眼镜框都在晃重影了。',
         '地面自己在斜，站不稳了！', '这一甩晃出三个重影来。', '耳朵全绕成麻花了……',
         '晕机了，蹲三秒别惹我。', '脑袋嗡嗡的，刚才想干嘛来着？', '世界怎么还在自己转！',
         '等我十秒，喘口气顺顺。'),
        ('晕晕的……', '星星在转～', '脑袋晕乎乎的。', '地面好像在晃。',
         '缓一下就站稳了。', '耳朵晃软了……', '眼睛转圈了～',
         '呼，深呼吸……', '轻点放嘛，好晕。', '转得有点找不着北了。'),
    ),
    'land_cheer': (
        ('落得挺稳，刚才视野还怪开阔。', '再来一次？半空吹风挺爽！', '安稳落地，一粒灰没沾。',
         '差点在半空翻个跟头！', '稳稳踩住，兔子哪那么容易摔。', '飞高高还挺过瘾的。',
         '刚俯瞰了一遍全屏，角落全看清了。', '安全着陆，耳朵都没歪。', '落回原地，继续逛。',
         '刚才那道弧线标准吧？'),
        ('再来一次！', '好玩，还想飞～', '落稳了。', '飞起来挺开心的。',
         '安全着陆了。', '像降落伞一样飘下来～', '轻飘飘的真好玩。',
         '落得挺稳，没吓到你吧？', '又站稳了。', '下次再带我飞一次～'),
    ),
    'land_pout': (
        ('哼，突然丢过来，记小本本上了。', '闹脾气了啊，等下见你光标就扑！', '你等着，敢随便丢兔子。',
         '扔之前好歹数个一二三，吓我一跳！', '差点一屁股坐地上，让我哼会儿。', '再乱扔我蹲角落背对你了啊。',
         '连个垫子都不铺，摔疼了怎么办。', '先不主动帮你按东西了……大概。', '算你狠，缓过来我拍歪你一个按钮。',
         '不理你五秒……四、三，别拿光标逗我！'),
        ('哼，扔我。', '我要记仇了。', '你等着……', '欺负我……',
         '突然抛出去吓一跳。', '不理你三秒钟！', '下次别这么丢我了。',
         '嘴翘起来了，哼～', '轻点放回桌面嘛。', '等下偷偷扑你光标。'),
    ),
    'land_spin': (
        ('转一圈落地，给几分？', '满分落位，绝对没转晕。', '空中回旋，落点正正好！',
         '360 度转身着陆！', '刚才那下挺利落吧？自己都意外。', '姿势摆稳了，不用鼓掌也行。',
         '转一圈正好把晕劲甩掉。', '论稳稳落地，我从没输过。', '一转又蹲回老地方了。',
         '完美着陆，呆毛都没乱！'),
        ('转一圈，落地～', '满分落地。', '滴溜溜转着落下来了。', '转得像小裙摆吧？',
         '稳稳着陆了。', '站好咯～', '转圈降落挺优雅的。',
         '亮晶晶转了一圈。', '没摔跤，还不错吧？', '拍拍灰，站直了。'),
    ),
    'land_flap': (
        ('耳朵扇两下就飘回来了，自带降落伞。', '没事，扑棱两下就稳住！', '双耳滑翔，省力吧？',
         '耳朵启动，安全着陆。', '还好耳朵够大，直接空中刹车。', '当滑翔翼使，稳得很。',
         '差点脸着地，多亏耳朵兜了把风！', '扑棱棱飞回来，不费劲。', '谁说长耳朵只是摆设，关键时刻能当翅膀。',
         '耳尖带风，一点没磕着。'),
        ('飞起来了～', '嘿嘿，没事。', '耳朵扑棱扑棱飘回来了。', '长耳朵当翅膀用～',
         '轻轻落地，一点不疼。', '差点像羽毛一样飘走。', '扇扇耳朵就稳住了。',
         '顺风滑翔成功～', '耳朵软软的，真像会飞。', '平安落地了。'),
    ),
    'pounce_caught': (
        ('抓到了！晃来晃去的，不抓怎么行！', '逮住了，看光标还往哪溜。', '抱住不放，谁让你一直从头顶晃过去。',
         '捕猎成功，先挂两秒再还你。', '逮到指针，咬一口试试。', '抓住了，顺便搭车逛逛窗口。',
         '吊在光标底下像挂了个铃铛吧？', '一抓一个准！别乱晃，甩掉算你的。', '不撒手，让我多挂两秒。',
         '晃来晃去实在忍不住，抓住就不放。', '空中拦截成功，带我去那边看看！', '抓紧了，往旁边按钮滑过去呗。'),
        ('抓到了！', '逮住你了。', '抱稳了～', '不放手。',
         '抱住光标了。', '一起荡秋千吧～', '抓紧了，不会掉下去。',
         '挂在指针上了，好玩吗？', '逮住了，陪我待会儿～', '蹭蹭光标，让我挂一下。',
         '抓得牢牢的。', '跟着鼠标滑呀滑～'),
    ),
    'pounce_lost': (
        ('瞄半天，你倒先跑了！', '欸，我还没数到三呢。', '刚蹲好就溜，耍赖啊？', '算你溜得快，先记账上。',
         '蓄力半天，目标没了……', '跑这么远，当我长了弹簧腿？', '哼，不追了，省点力气。',
         '别以为跑远我就忘了，等着。', '起跳姿势白摆了，没人看见。', '这距离……算了，不做亏本买卖。',
         '行吧，当做了组深蹲。'),
        ('咦，跑远了……', '还没准备好你就走了。', '蹲了好久呢，下次等等我。', '太远了，跳不到……',
         '那我先歇着，等你回来～', '呼，白蓄力了。', '跑得好快。', '下次慢一点好不好？',
         '没关系，我在这儿等～', '当做个小热身吧。'),
    ),
    'bat_hit': (
        ('啪，拍到了，手感行。', '别在脑袋边上晃，晃一次拍一次！', '这下老实了吧？', '连中！今天爪子状态在线。',
         '再晃还拍你。', '这点速度躲得过我？', '拍拍拍，再来一轮。', '光标先生，你被盯上了。',
         '打地鼠我练过的！', '一爪一个准，服不服？', '头顶转悠得交过路费。'),
        ('啪嗒，拍到了～', '碰到你了。', '轻轻拍一下，不疼吧？', '再陪我玩一会儿吧～', '拍到小光标了。',
         '你一晃我就想伸爪子。', '好玩，再来一次～', '轻拍一下，打个招呼。', '碰到了，运气不错。',
         '小爪子也挺准的。'),
    ),
    'bat_miss': (
        ('啧，空气拍了不少。', '躲什么，又不疼！', '爪子短了点……不对，是你犯规。', '一下没碰着？不科学。',
         '有本事别动，让我拍一下！', '行，今天先放你一马。', '晃完就跑，没礼貌。', '差一点点，真就一点。',
         '我在赶蚊子，没拍你。', '下回按原地再拍。'),
        ('咦，没拍到……', '躲得好快。', '爪子够不着了。', '差一点就碰到了。', '再靠近一点好不好？',
         '拍了个空……', '走掉了？下次再玩～', '爪子有点短……', '没关系，下次一定拍到。',
         '回来嘛，还没玩够～'),
    ),
    'pounce_missed': (
        ('跑掉了，溜得跟泥鳅似的！', '差一厘米，差点抱住尾巴！', '切，跑挺快……其实我就是想原地跳一下。',
         '就差 0.1 秒就能挂上去了！', '扭这么快，故意躲我呢？', '没扑空，我本来就是跳高玩。',
         '怎么爪子一伸你就闪开了！', '落地挺稳，可惜爪子空着。', '滑走太狡猾了，原速再晃一次。',
         '算你快，等下蹲好角度再逮。'),
        ('咦，跑掉了。', '好快！', '下次一定抓到。', '扑了个空……',
         '滑溜溜的，难抓～', '就差一点点……', '鼠标跑太快，追不上。',
         '不跟我玩捉迷藏吗？', '落地了，没抓到。', '停下来让我抱一下嘛～'),
    ),
    'fix_gear_start': (
        ('齿轮卡着难受，拿扳手拧两下。', '这齿轮一顿一顿的，我瞧瞧。', '交给我，修东西我顺手。',
         '听这声就是缺劲儿，拧一下！', '谁把设置齿轮拧歪了？帮你正正。', '拿上家伙，看是不是螺丝松了。',
         '蹲近点听听怎么咔哒响。', '先敲两下听听动静。', '逮到偷懒不转的齿轮，修一下！',
         '扳手比胳膊粗照样拧得动。'),
        ('我来修修看。', '齿轮好像卡住了？', '交给我吧～', '拿小扳手瞧瞧。',
         '卡住了，我帮帮忙。', '叮叮当当，开始修了～', '齿轮别偷懒，动起来。',
         '仔细检查一下。', '准备动手修修看。', '我会小心拧紧的。'),
    ),
    'fix_gear_loose': (
        ('果然松了，怪不得晃。', '螺丝晃得快掉了，难怪转不动！', '找到毛病，这颗松了一截。',
         '敲四下给它砸实诚！', '就这儿松着，站稳，两下修好。', '松成这样还挂着，真不容易。',
         '嘎吱响，敲回卡槽里去。', '找准缝，一二三四敲紧。', '小毛病，敲两扳手准顺溜。',
         '歪这么明显，还好我路过看见了。'),
        ('齿轮松了。', '真的松了一点～', '摇摇晃晃的，有点危险。', '马上帮你敲紧。',
         '怪不得刚才不转。', '找到原因了，拧一下。', '一二三四，轻敲回去～',
         '站好别歪了。', '敲回原位就好。', '再拧紧一点点。'),
    ),
    'fix_gear_done': (
        ('修好了！这下转得利索。', '顺滑了，杂音也没了。', '搞定，能稳转一阵了。',
         '亮堂多了，干活利落。', '收工，回角落歇会儿。', '比刚才咔咔响顺眼多了。',
         '拧紧了，油灰也擦掉点。', '小意思，以后歪了我还帮敲。', '这大扳手越用越趁手！',
         '维修完事，干完活记得摸下头。'),
        ('修好了！', '擦擦汗，弄好了～', '转得挺顺滑的。', '搞定了。',
         '齿轮归位了。', '亮晶晶的，精神多了。', '修好了，拍拍手～',
         '呼，有点累但值了。', '现在能稳稳转了。', '修得还行吧？'),
    ),
    'fix_gear_need_key': (
        ('得填好 Key 才会转，没钥匙发动不了。', '外面拧顺了，里边还得你自己填 Key！', '没 API Key 齿轮只能空转，先给你摆正了。',
         '提醒一句，填上 Key 就能彻底转起来。', '敲再响，里头没 Key 它也只是摆设。', '记得进去填 Key，不然文字 AI 醒不了！',
         '外头理顺了，就等你把 Key 填进去。', '齿轮修利落了，剩下看你的 Key。', '位置摆正了，填好 Key 直接开跑。',
         '扳手只管修机械，Key 得你亲手填。'),
        ('填好 Key 才会转哦。', '记得把 Key 填进去才会动～', '位置修好了，还差填 Key。', '填完 API Key 就能干活了。',
         '光拧齿轮不够，里面要写 Key。', '等你放进 Key，这里就会转了～', '填上 Key 就能连上了。',
         '齿轮敲好了，剩下靠 Key 了。', '填好 Key 记得测一下连接。', '就差最后一把 Key 了～'),
    ),
    'read_book_start': (
        ('借术语库翻两眼，认认新词。', '看看厚书里又加了啥怪名字。', '多认几个词，回头校对不容易漏！',
         '看两秒就还，不折页。', '瞄一眼里头收了哪些游戏专名。', '补点课，免得老说我光打盹。',
         '这么厚，肯定记了一堆招式和黑话。', '借翻十秒，原路放回。', '背几个难读的人名，下次听写准点。',
         '瞅瞅常见错写法，涨点见识。'),
        ('借术语库看看～', '让我翻翻这本。', '今天学几个新词。', '借看一眼。',
         '学学里面的名字。', '好奇记了些什么词。', '安安静静看会儿书～',
         '看书时间到了。', '把常用词偷偷记下来。', '翻开看看都有什么。'),
    ),
    'read_book_borrow': (
        ('借一下，看完就放回。', '接稳了，还挺沉！', '自己飞到爪子里来了。',
         '临时征用五秒资料。', '捧起来翻两页。', '接住了，密密麻麻全是名词。',
         '就瞄两页，不涂画不折角。', '借看两眼，放心肯定还。', '稳稳抱住小词典。',
         '翻页中，先别催。'),
        ('借一下～', '小心接住了。', '捧着看一看。', '看完马上还。',
         '轻轻翻开第一页～', '字都整整齐齐的。', '靠着坐会儿看。',
         '找找重点词……', '飞到爪子里来了。', '借用两秒。'),
    ),
    'read_book_learned': (
        ('记住了，下回不听歪！', '原来这么写，怪不得以前看着别扭。', '多认了几个词，脑子充实点。',
         '记牢了，校对一眼拎出来。', '收到，以后人名不写错。', '记下来了，干活派得上用场。',
         '居然还有这别名，不看真不知道。', '好几个词眼熟，实况里见过。', '弄懂了，下回一字不差。',
         '连这么偏的外号都收了，够全！'),
        ('记住了。', '原来这样写。', '又学到了～', '记下好几个新词。',
         '以后遇到不写错了。', '专有名词挺有意思的。', '认真背下来了～',
         '懂的东西多了一点。', '记牢了。', '谢谢这本小词典。'),
    ),
    'read_book_return': (
        ('还给你，一页没少。', '精准丢回，正好卡原缝里！', '看完放回，有借有还。',
         '归位，准头不赖吧？', '原路送回，过两天再借。', '还书成功，不用交胡萝卜罚款吧？',
         '回去吧，今天算用功五秒了。', '稳稳插回原按钮里！', '一根线头没蹭松，放好了。',
         '物归原主，继续巡逻去。'),
        ('还给你～', '轻轻放回原位了。', '完好无损还回来。', '谢谢借我看，拜拜～',
         '接好小书本。', '回到按钮里了。', '放得整整齐齐。',
         '下次再来看新词。', '归还完了～', '放好，拍拍爪子。'),
    ),
    'push_try': (
        ('嘿咻，看推不推得动！', '焊在上面似的，怎么这么沉！', '动一动啊，再不动我两只爪子顶了。',
         '用力——它故意跟我较劲呢。', '一二三，就推歪一丢丢。', '排这么齐，手痒想推一下。',
         '今天非看它能歪几像素不可。', '吃胡萝卜的力气都使上了！', '推歪一厘米算我赢。',
         '嘎吱响，好像动了一点点！'),
        ('嘿咻……', '使劲推一推～', '好重，动一动。', '用全身力气推了。',
         '一、二、三，用力！', '好像晃了一点。', '爪子顶住，推。',
         '有点沉呢。', '再推一点点～', '呼，好费力。'),
    ),
    'push_tumble': (
        ('哎呦，它弹回来把我顶翻了！', '没推动，倒把自己弹坐地上了！', '后撤打滚……其实刚想翻身躺躺。',
         '赖皮，还没推正经就弹人！', '滚一圈还好眼镜没摔着。', '弹力这么大，这把算平手。',
         '砰！不疼，才没出糗！', '被个按钮弹坐地上，好没面子……', '弹力太足，差点滚窗口那头去！',
         '翻个跟头坐这儿……不许笑！'),
        ('哎呦……', '弹回来好痛！', '滚了一圈……', '按钮弹得好快！',
         '坐了个屁股墩……', '还好毛软，不怎么疼。', '突然就弹回来了……',
         '脑袋磕了一下地板。', '没站稳，翻了个跟斗～', '按钮欺负人……'),
    ),
    'tug_try': (
        ('拉不动……钉死在面板上了？', '给我往这边挪两毫米呗！', '拔萝卜似的拽，纹丝不动。',
         '使劲——抓地力也太猛了！', '感觉快把框边扯弯了。', '别死撑了，跟我退一步嘛。',
         '咬紧牙，今天非拉晃它不可。', '小型拔河现场，裁判呢？', '代码焊死了不成，死活不动。',
         '快了，看见它颤了两下！'),
        ('拉、拉不动……', '好沉，像拔大萝卜。', '使劲往后拉～', '怎么这么重呀。',
         '抓住边往回拽。', '固定得好牢。', '一、二、三，拉！',
         '快动了吧，再试一下。', '爪子要打滑了……', '好倔强的按钮。'),
    ),
    'tug_tumble': (
        ('呜哇！突然撒手太阴险了！', '啪叽，直接飞坐地上了……', '往后仰太猛，差点栽缝里！',
         '松这么脆，惯性一下弹飞我！', '滚三圈……没人看见吧？', '按钮还学会突然松手了！',
         '翻个大跟头，眼镜先落地的！', '差点摔晕，下次踩稳再拽。', '背着地好响，爬起来拍灰。',
         '弹这么远，干脆改行当弹簧床去！'),
        ('呜哇！', '啪叽飞出来了……', '一下弹开，吓一跳！', '咕噜滚后面去了。',
         '惯性好大！', '摔一跤，快爬起来拍拍。', '怎么突然松了……',
         '翻了个小跟头。', '耳朵全甩前面来了！', '差点飞过头，好险……'),
    ),
    'stomp': (
        ('免费小蹦床，先踩两脚。', '跳高高，踩着还挺 Q 弹。', '最后一跳窜高点！',
         '这按钮回弹还不错。', '一跳、二跳、三跳，起飞！', '看上面能撑我蹦几下。',
         '像海绵垫似的，停不下来。', '三连跳，稳！', '蹦床时间到。',
         '放心，我轻着呢，踩不坏界面。'),
        ('弹弹床～', '蹦蹦跳跳挺开心。', '像软软的小垫子。', '一二三，跳高高！',
         '弹起来好高～', '最后大跳一下。', '踩着软绵绵的。',
         '在上面小小蹦一会儿。', '跳得停不下来～', '这只按钮弹性真好。'),
    ),
    'knock_ask': (
        ('有人在里面吗？扣扣。', '敲三下，看有没有藏彩蛋。', '里面住着隐藏按钮吗？',
         '咚咚，例行查查门板结不结实。', '回声空空的，里头真没东西？', '芝麻开门？万一弹出串字呢。',
         '哈喽，有人在里面午睡吗？', '敲三下赌掉不掉胡萝卜。', '在不在，不吱声我接着敲了啊。',
         '笃笃笃，吱一声呗。'),
        ('有人在吗？', '咚咚咚，打扰一下。', '里面住着谁呀？', '轻轻敲三下问好～',
         '有人在休息吗？', '敲敲听听声音。', '有点好奇里面是什么。',
         '叩叩，来串门了～', '轻敲一下门板。', '听得到我说话吗？'),
    ),
    'knock_moved': (
        ('哇！它自己动了！里头真住着啥？', '%%呜哇%%，敲一下真抖起来了！', '吓一跳，按钮还能自己喘气？',
         '救命，这东西成精了！', '快闪，敲门真有回应太吓人了！', '居然带震动回礼，吓一激灵！',
         '刚才它绝对晃着瞪我了。', '后退两步，按钮也有起床气。', '呆毛全炸直了，溜了不敲了！',
         '不逗它了，里头准藏着东西。'),
        ('哇，它动了！', '真的摇起来了，吓一跳！', '里面真住着谁吗？', '差点以为要开门了……',
         '抖了一下，还有点好玩。', '退一步，又怕又好奇。', '居然真有回应！',
         '吓得耳朵竖直了！', '把它敲醒了吗？', '还会打招呼的按钮～'),
    ),
    'flick': (
        ('转起来了！这一弹准头行吧？', '小陀螺上线，看能转几圈。', '指尖一拨，变小风扇了。',
         '转得够圆，比想的多两圈半。', '静图标变大风车！', '手痒拨一下，滴溜溜挺好玩。',
         '咻啪，看我这指法！', '转吧，看最后指哪头。', '轻轻一弹就转这么多圈。',
         '转得像游乐场咖啡杯。'),
        ('嘿嘿，转起来了。', '像小陀螺一样～', '轻轻一拨就转好多圈。', '转得亮晶晶的。',
         '滴溜溜的挺好看～', '一二三，转圈圈。', '图标跳了个小圆舞曲。',
         '转得好圆呢。', '像小风车一样～', '不会转晕吧，小按钮？'),
    ),
    'tickle': (
        ('它在笑！按钮也怕痒啊？', '无影爪子一上，憋不住了吧！', '抖成波浪线了，再轻挠两下。',
         '别装严肃了，笑出来。', '逗笑咯，冒心心了。', '痒不痒？再抖两下放过你。',
         '硬邦邦控件也经不起挠痒。', '看它笑得前仰后合的。', '找到痒痒肉了，全排挨个逗！',
         '边框都在跟着颤。'),
        ('它在笑呢。', '按钮也被逗笑了～', '好痒吧，冒小心心了。', '小爪子轻轻挠一挠。',
         '扭来扭去挺可爱的。', '笑一笑开心点～', '原来它也怕痒。',
         '逗笑一只按钮了。', '冒出好多小泡泡～', '看着它笑，我也开心。'),
    ),
    'polish_wipe': (
        ('擦一下，顺手掸掸灰。', '左刷刷右刷刷，比擦玻璃细。', '落一层灰了，几天没管这儿？',
         '闹完顺手做个保洁。', '这块渍交给我，三秒擦净！', '嘿咻，左边擦完换右边。',
         '一二三四，擦干净看着爽。', '免费帮你擦工作区，客气啥。', '连边角都带一遍。',
         '擦利索了，点着才舒服。'),
        ('擦一擦～', '左擦擦右擦擦，变干净了。', '拿手帕认真擦一下。', '灰尘都擦走了。',
         '沙沙沙，打扫一下～', '边角也轻轻擦擦。', '按钮干净才精神。',
         '擦得挺起劲的。', '小手帕派上用场了～', '一会儿就干净了。'),
    ),
    'polish_shine': (
        ('亮晶晶，像刚装的新按钮！', '干净得能当镜子照了。', '闪闪发亮，手艺行吧？',
         '搞定，亮堂堂看着舒坦。', '趁反光照一眼眼镜歪没歪。', '焕然一新，保洁收工。',
         '擦得发亮，今天收工大吉！', '擦出反光来还挺解压。', '平时瞎玩归瞎玩，干活像样吧？',
         '锃光瓦亮，点起来肯定顺手。'),
        ('亮晶晶的～', '擦得发亮了。', '好干净，真好看。', '亮得能照出耳朵了～',
         '擦亮了，挺开心。', '像新的一样。', '按钮好像亮起来了。',
         '清理完了。', '这样看着舒服多了～', '亮晶晶的真好。'),
    ),
    'domino': (
        ('倒了倒了，排那么齐实在手痒！', '我就轻碰了一下，它们自己倒一排的。', '哒哒哒全倒下来，挺好玩！',
         '一个挨一个趴下，看着解压。', '齐刷刷倒完……等下自己弹回去不会露馅吧？', '一爪子扫平一整排，痛快。',
         '先声明，不是我先动手的。', '全趴下了，快溜假装没来过。', '这声响听着真解气。',
         '一巴掌推倒……反正马上自己站起来。'),
        ('倒了倒了……', '一个接一个倒下去，挺好看。', '像多米诺骨牌一样～', '哒哒哒，全倒完了。',
         '声音挺有节奏的。', '排着队弯腰了。', '推倒一整排了……',
         '像一阵风吹过去～', '齐刷刷倒下挺解压的。', '等下会自己弹回来的。'),
    ),
    'lift': (
        ('好重……举铁高估这双胳膊了。', '举整块按钮算我嘴硬！', '个头小份量不小……发抖中。',
         '撑住三秒算我赢！', '沉死了，里头塞了多少代码！', '今天偏要顶上头顶。',
         '一二三，快放下来，差点砸脚！', '咬牙撑着，爪子要打滑了。', '举起来还是躺平，纠结。',
         '平时点着不沉，举起来要命。'),
        ('嘿……好重……', '双手举起来了，好沉。', '举过头顶了，摇摇晃晃的……', '坚持一下，一二三。',
         '比想的还要重一点～', '呼，好累，快放下来。', '使劲举起来了！',
         '顶头上好重，擦擦汗。', '练练手臂……呼……', '放下啦，还好没砸脚。'),
    ),
    'blow': (
        ('呼，干净了，便携小风枪。', '陈年浮灰一口吹散！', '顺便给过热的界面降降温。',
         '肺活量稳得很，吸气——呼！', '灰尘退散，比气吹好使。', '深呼吸噗呼一下，透亮。',
         '省得拿刷子扫了，行不？', '开工前掸掸土，用着清爽。', '差点把自己刘海吹翘起来！',
         '清爽了，顺眼多了。'),
        ('呼，干净了～', '轻轻一吹，灰飞走了。', '吸口气，呼，清爽了。', '积灰吹散了～',
         '微风吹过去，舒服。', '小按钮变清爽了。', '吹走灰尘。',
         '像吹蒲公英一样～', '一点灰都不剩了。', '干净了，真好。'),
    ),
    'lean_nap': (
        ('我没睡！闭眼复盘刚才有没有漏项！', '谁推我？一直醒着呢！', '绝对没打瞌睡，就眯了一小下。',
         '惊醒！随时待命，没摸鱼！', '差点靠这儿睡着，多亏按钮抖一下。', '干嘛干嘛，要干正事了？',
         '才打了一小会儿盹…… 绝没流口水！', '靠山动了，差点一头栽下去！', '没睡着，眼镜戴太舒服犯迷糊。',
         '闭眼养神不算打盹，随时能干活。'),
        ('我、我没睡！', '被按钮晃醒了……', '没偷懒，就一点点困。', '差点睡着，吓一跳！',
         '靠着这里暖暖的，容易困～', '刚才只闭眼几秒……', '醒了，耳朵竖直了！',
         '抱歉，马上打起精神。', '被靠着的按钮弹醒了。', '揉揉眼睛，我清醒着呢。'),
    ),
    'sit_on': (
        ('坐一下，这高位置归我了。', '上面视野阔朗，能看清你在忙啥。', '借按钮顶歇两分钟，晃晃脚。',
         '脚垂下来晃着，挺自在。', '占到制高点了！', '坐高点一眼能瞄到光标。',
         '当会儿小板凳，歇够就下。', '宝座占好，干活还是发呆？', '这块地盘今天归我看管。',
         '高处凉快，比蹲右下角强。'),
        ('坐一下下～', '这儿视野不错。', '借我坐会儿。', '晃着脚歇会儿～',
         '占了个舒服位置。', '从高处看你干活挺有意思。', '安静坐这儿陪你。',
         '像小阳台一样通风。', '乖乖坐好不乱动～', '歇会儿再跳下去。'),
    ),
    'card_hop_start': (
        ('跳过去，挨个检阅卡片。', '一二三，看我踏卡片轻功跳！', '瞅眼这张工程，刚见着熟词了。',
         '跳格子开局，踩过去咯。', '每张卡片我都要巡一遍！', '小巡逻开始，从头踩到尾。',
         '顺着跳一圈，瞧瞧最近做了多少。', '连续小跳，冲！', '这张借过一脚，换下张。',
         '把卡片当台阶一阶阶跳过去。'),
        ('跳过去～', '一、二、三。', '看看这个工程。', '跳格子玩了～',
         '顺着卡片一格格跳。', '轻巧踩过去，看看这张。', '连续跳过去了。',
         '这排卡片像小台阶～', '换下一张逛逛。', '稳稳跳到另一张上了。'),
    ),
    'card_hop_end': (
        ('好多工程啊，最近没少干活！', '跳累了，回角落喘口气。', '巡完一圈，满排全是战绩。',
         '攒这么多素材，产能挺猛。', '三连跳返航，今天运动量够了。', '跑完喘口气，抓抓耳背。',
         '每张都稳稳踩过，轻功满分！', '列表排得像零食柜一样整齐。', '跳舒坦了，回老地方看你干活。',
         '全卡片巡完，平安收工。'),
        ('好多工程呀。', '跳累了～', '每张卡片都看了一遍。', '脚有点酸，回去歇会儿。',
         '做了这么多，真厉害。', '逛完一圈挺满足的～', '平安跳回原地了。',
         '呼，巡逻结束。', '每张看着都挺好。', '跳完了，回去坐好陪你～'),
    ),
    # 2026-12-08 (user: more props than the book and the wrench): a break where she stands
    'snack_carrot': (
        ('逛累了，先啃根胡萝卜。', '咔嚓，补点兔子能量。', '这根藏好久了，总算能吃。',
         '吃东西别找我……好吧找也行。', '胡萝卜配软件界面，下饭。', '啃一半想起来，你也歇会儿？',
         '脆！今天这根挑对了。', '下午茶就这么朴素。', '吃完这根帮你看还剩啥活。',
         '咔嚓声大了点，见谅。', '我吃我的，要开识别随时喊。'),
        ('啃根胡萝卜歇会儿～', '咔嚓咔嚓，挺脆的。', '甜甜的胡萝卜。', '小零食时间。', '吃饱了才有力气陪你。',
         '你也歇一下吧～', '小口慢慢吃。', '这根挺新鲜的。', '嚼嚼，好吃～', '吃完接着陪你。'),
    ),
    'snack_tea': (
        ('泡杯茶，站着喝也挺有范儿。', '呼，先喝一口，事慢慢来。', '热茶在手，多长的片都不慌。',
         '渴了就去倒杯水吧。', '茶是好茶，杯子比爪子大。', '喝茶适合发呆，别催。',
         '嘶，烫，吹两下再喝。', '一口下去耳朵都舒展了。', '下午茶时间，今天不配点心。',
         '喝完这杯陪你把活收完。', '软件开着茶泡着，踏实。'),
        ('喝口热茶暖暖～', '呼，挺舒服的。', '茶香香的。', '慢慢喝，不急。', '你也喝点水吧～', '有点烫，吹一下。',
         '捧杯子暖暖爪子。', '茶歇时间。', '喝完精神点了～', '陪你歇一会儿。'),
    ),
    'inspect': (
        ('这模型看着挺猛。', '名字带这么多字母，谁起的。', '记住名字了，下回换方案好找！',
         '参数好多，我先看看有多大。', '凑近看看说明，写得还挺细。', '适不适合你的电脑，看清楚再下。',
         '先瞄一眼体积，硬盘够不够？', '版本号和体积我都瞄清了。', '想装哪个？拿不准就问我。',
         '挑花眼了吧，我也是。'),
        ('这模型看着挺厉害。', '嗯，下载要等一下。', '我记住它了。', '凑近认真看一眼～',
         '字好小，凑近一点看。', '原来有这么多种。', '字看清了，记心里了～',
         '这个是做什么的呢？', '看完这张看下一张～', '以后就拜托它了。'),
    ),
    # 2026-12-08: rubbing her head on the pointer, and lying belly up.
    'nuzzle_happy': (
        ('嗯哼，今天光标手感及格。', '蹭够了，服务费记账上。', '行了，头发都揉乱了。',
         '舒服……咳，我查光标有没有静电呢。', '光标暖烘烘的，再借靠两秒。', '刚才力道刚好，准你继续干活。',
         '充电完毕，开工！', '呆毛被摸服帖了。', '下次摸之前先打招呼。',
         '摸头这事……不许截图！'),
        ('嘿嘿，好舒服～', '再摸摸嘛。', '暖暖的，挺开心。', '头发软软的吧？', '谢谢陪我玩～',
         '蹭一下心情好了。', '光标挺轻的。', '摸摸头，安心。', '我喜欢这样～', '耳朵都放松了。'),
    ),
    'nuzzle_left': (
        ('诶，手怎么跑了，还没蹭完呢！', '走就走，才不追……就追一点。', '摸一半溜，半途而废啊？',
         '哼，光标跑得比我快。', '行，你去忙，我这儿等着。', '刚靠过去就走，耳朵白贴了。',
         '光标先生，你掉了一只兔子。', '没摸完的先记账，回头补。', '那边按钮比我好玩是吧……',
         '走了啊……那我自己晃会儿。'),
        ('诶，走掉了……', '下次再来摸吧～', '好，你先忙。', '我在这儿等你。', '还想再蹭一下的……',
         '光标拜拜～', '忙完记得回来。', '没关系，不难过。', '那我自己玩会儿。', '好像被留下了呢……'),
    ),
    'belly': (
        ('翻面晒晒肚皮，别看！', '躺会儿，地板凉凉的正好。', '打个滚，兔子高级休息法。',
         '今天工作量……先躺下再说。', '滚过来再滚过去。', '肚皮朝天，够信任你了吧。',
         '别戳肚子，戳了收费。', '翻过来晾晾，免得长蘑菇。', '躺着看屏幕视角还挺新鲜。',
         '倒过来看光标也挺顺眼。'),
        ('翻个身～', '躺一下。', '咕噜咕噜。', '地板凉凉的挺舒服。', '打个滚给你看～', '肚皮晒晒太阳。',
         '滚来滚去。', '躺下了～', '软软的，躺着真好。', '倒过来看世界。'),
    ),
    'belly_rub': (
        ('哈哈哈痒！住手住手！', '肚子是禁区！……行吧就一下。', '再挠我要踢腿了！', '痒痒痒，投降投降！',
         '你这是挠痒还是调试我呢？', '笑得眼镜都歪了！', '不行不行，肚皮怕痒！',
         '咳，严肃点，上班呢。', '这下算你偷袭成功。', '最多再摸三下，三、二！'),
        ('好痒呀～', '嘻嘻……', '肚子痒痒的。', '哈哈，别挠了！', '轻一点点嘛。', '又舒服又痒～',
         '要笑出声了！', '再一下下……', '呀，被摸肚子了。', '痒得要打滚了～'),
    ),
    'belly_done': (
        ('休息结束，起来干活！', '一骨碌爬起来，满血。', '滚够了，头发都沾地板味了。',
         '起来，刚才躺下的事别外传。', '嘿咻，重新开机。', '躺够了，看你在忙啥。', '翻身站稳。',
         '拍拍背，继续干。', '刚才那几圈滚得标准吧？', '站回来了，耳朵归位。'),
        ('起来了～', '嘿咻，站好了。', '休息好了。', '滚够了。', '有精神了～', '继续陪你。', '拍拍身上。',
         '站直了。', '刚才挺舒服的。', '我回来了～'),
    ),
    # 2026-12-11 (user: her purr when petted, more ways to play with the pointer)
    'belly_purr': (
        ('呼噜呼噜……开机自检声，不是撒娇。', '肚子这块算你摸对地方了。', '行吧，准你多摸会儿。',
         '呼……我在思考，别停。', '这手法给五星。', '字幕的事待会儿再说。',
         '再摸下去我要睡着了。', '呼噜声自己冒出来的，不赖我。', '躺平勿扰，你除外。',
         '舒服得耳朵都不想竖了。'),
        ('呼噜呼噜～', '好舒服。', '再摸摸嘛～', '暖乎乎的。', '要睡着了……', '嗯，喜欢这样。',
         '肚皮软软的。', '慢慢摸……', '呼……呼……', '舒服得不想起来～'),
    ),
    'belly_more': (
        ('嗯？怎么停了？', '还没摸完呢，继续。', '手呢？我还躺着呢。', '就这？再来点。', '喂，刚才那个再来一次。',
         '停下来要收费啊？', '我还没喊停呢！', '说好再摸三下的。', '肚子还在这儿，没跑。', '加个班呗，就一下。'),
        ('还要～', '再摸摸嘛。', '怎么不摸了？', '还想要一点……', '再一下好不好？', '手回来～', '还没够呢。',
         '别走嘛。', '继续呀～', '肚皮还等着呢。'),
    ),
    'hug': (
        ('抓到了，这光标归我了！', '抱住，不许跑。', '按着我想干嘛？', '行，抱一下，就一下。',
         '光标暂时扣押。', '你不放，我也不放。', '这是抱，不是拖，记住。', '安静会儿……充个电。',
         '你的手挺稳嘛。', '抱紧了，数三下松开。'),
        ('抱抱～', '暖暖的。', '抓住你了。', '不放开～', '这样很安心。', '再抱一会儿吧。', '光标挺暖和的。',
         '抱紧了～', '别跑哦。', '靠一下下。'),
    ),
    'welcome': (
        ('回来啦？刚才去哪了？', '哟，总算想起我了！', '回来正好，正无聊呢。', '数到三百只羊你才回。',
         '进度我替你看着呢。', '嘿，这边！', '还以为你下班了。', '守这儿好半天了。',
         '回来就接着干活！', '刚好，正想你的光标呢。'),
        ('回来啦～', '欢迎回来。', '等你好一会儿了。', '又见面了～', '我在这儿呢。', '回来就好。', '有点想你了。',
         '终于回来了～', '一起继续吧。', '见到你挺开心的。'),
    ),
    'sniff': (
        ('这光标闻着有加班味。', '闻一下……刚剪完视频的手。', '咦，有点咖啡味。', '验个货，合格。',
         '啥东西，能吃不？', '闻到字幕味了。', '嗅嗅，没 bug 味。', '这箭头刚点过保存吧？',
         '熟悉的光标，放行。', '鼻子痒……阿嚏！'),
        ('嗅嗅～', '闻一闻。', '是你的味道。', '挺好闻的。', '这是什么？', '很熟悉……', '鼻子动一动。',
         '小鼻子干活中。', '咦，是光标呀～', '阿嚏。'),
    ),
    'shy': (
        ('别、别靠这么近……', '盯着我看干嘛。', '离脸太近会脸红的！', '停！安全距离！',
         '这么近，眼镜都要起雾了。', '慢慢靠过来想吓我啊？', '咳，这距离不太合适吧。', '看够了没……',
         '我脸上有字幕？', '再近我真躲起来了！'),
        ('好近……', '会不好意思的。', '别一直盯着看嘛～', '脸热起来了。', '太近了……', '躲起来。', '有点难为情。',
         '捂住脸～', '嘿嘿……好近。', '看什么呀……'),
    ),
}


from .bunny_page_errands import LIST_HEIGHT, PAGE_POOLS, PageErrands  # noqa: E402

ERRAND_POOLS.update(PAGE_POOLS)          # 2026-12-01: the editor's, the term library's and the history's lines


def _say(text: str) -> str:
    from ..i18n import ui_literal
    return ui_literal(text)


def _visible(widget) -> bool:
    try:
        return widget is not None and widget.isVisible() and widget.width() > 4 and widget.height() > 4
    except RuntimeError:
        return False


def _ease(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def icon_centre(button, window) -> QPoint:
    """Where a button's icon is drawn (its content is centred: icon, a gap, the text), in window coordinates."""
    if callable(getattr(button, 'icon_spot', None)):       # the buttons of Home draw their icon themselves
        return button.mapTo(window, button.icon_spot().toPoint())
    size = button.iconSize()
    text = button.text() if hasattr(button, 'text') else ''
    text_w = button.fontMetrics().horizontalAdvance(text) if text else 0
    total = size.width() + (6 if text_w else 0) + text_w
    x = round(button.width() / 2 - total / 2 + size.width() / 2)
    return button.mapTo(window, QPoint(x, button.height() // 2))


# ---------------------------------------------------------------------- steps
class Step:
    seconds = 0.0

    def start(self, now: float):
        self.t0 = now

    def update(self, now: float) -> bool:
        return now - self.t0 >= self.seconds * PACE

    def stop(self):
        pass


class Wait(Step):
    def __init__(self, seconds: float):
        self.seconds = float(seconds)


class Beats(Step):
    """``count`` beats of ``period`` s; ``on_beat(i)`` at ``phase`` of each (the moment a paw lands)."""

    def __init__(self, count: int, period: float, phase: float, on_beat):
        self.count, self.period, self.phase, self.on_beat = int(count), float(period), float(phase), on_beat
        self.fired = 0

    def update(self, now: float) -> bool:
        elapsed = (now - self.t0) / PACE
        while self.fired < self.count and elapsed >= (self.fired + self.phase) * self.period:
            index, self.fired = self.fired, self.fired + 1
            self.on_beat(index)
        return elapsed >= self.count * self.period


class Resize(Step):
    """Her height eases to ``height`` about the point under her shoes (2026-12-08; user: changing
    pages she jerked off her place and back — it was a spin with the new size put on in one frame).

    Growing, the bigger pictures come first, drawn at the old size; shrinking, they come last. Either
    way the pictures on screen are the bigger set made smaller (``BunnyMascot.zoom``), so nothing is
    blown up and the change of set is not seen."""

    seconds = RESIZE_S

    def __init__(self, errands, height: int):
        self.e, self.height = errands, int(height)
        self.done = False

    def start(self, now: float):
        self.t0 = now
        mascot, puck = self.e.mascot, self.e.puck
        old = mascot.mascot_height
        self.grow = self.height > old
        self.small = (old / self.height) if self.grow else (self.height / max(1, old))
        if self.grow:
            mascot.zoom = self.small
            puck.set_bunny_height(self.height)

    def update(self, now: float) -> bool:
        if self.done:
            return True
        k = max(0.0, min(1.0, (now - self.t0) / max(1e-6, self.seconds * PACE)))
        eased = k * k * (3 - 2 * k)
        mascot = self.e.mascot
        mascot.zoom = self.small + (1 - self.small) * eased if self.grow else 1 + (self.small - 1) * eased
        mascot.keep_lively(.2)
        mascot.update()
        if k >= 1.0:
            self.stop()
        return self.done

    def stop(self):
        """Also when something cuts in: she ends at the size she was going to."""
        if self.done:
            return
        self.done = True
        mascot, puck = self.e.mascot, self.e.puck
        mascot.zoom = 1.0
        if not self.grow:
            puck.set_bunny_height(self.height)
        mascot.update()


class _Move(Step):
    """Shared by Hop and Leap: she is out of 'rest' while moving, and lands softly."""

    clamp = True                      # to a place inside BunnyPuck.limits()

    def __init__(self, errands, to: QPointF, face: bool = True):
        self.e, self.to, self.face = errands, QPointF(to), face

    def _begin(self):
        puck, mascot = self.e.puck, self.e.mascot
        self.a = QPointF(puck.pos)
        self.b = puck._clamp(QPointF(self.to)) if self.clamp else QPointF(self.to)
        dx = self.b.x() - self.a.x()
        if self.face and abs(dx) > 6:
            mascot.mirrored = dx < 0
        puck.walking = True
        puck.mode = 'walk'
        puck.timer.stop()
        puck.glide.stop()
        puck.home_timer.stop()
        puck.settle_timer.stop()

    def _place(self, at: QPointF, angle: float = 0.0):
        puck = self.e.puck
        puck._sync_body(at, angle)
        puck._place(at)

    def _land(self, power: float):
        mascot, puck = self.e.mascot, self.e.puck
        life = mascot.life
        if life is not None:
            life.squash.kick(math.pi / 2, power, (0.0, puck.phys.radius()), mascot.clock())

    def _end(self):
        puck, mascot = self.e.puck, self.e.mascot
        self._place(self.b)
        mascot.stretch = 0.0
        puck.walking = False
        if puck.mode == 'walk':
            puck.mode = 'rest'
        puck.carrier.rest()
        return True

    def stop(self):
        puck, mascot = self.e.puck, self.e.mascot
        mascot.stretch = 0.0
        if mascot.current_move == 'trot':
            mascot.stop_move('trot')
        puck.walking = False
        if puck.mode == 'walk':
            puck.mode = 'rest'
            puck.carrier.rest()


class Hop(_Move):
    """Hop by hop from where she is to ``to`` (card-sized top-left, window coordinates)."""

    def __init__(self, errands, to: QPointF, trot: bool = True, face: bool = True, height: float | None = None,
                 hops: int | None = None, clamp: bool = True):
        super().__init__(errands, to, face)
        self.clamp = clamp
        self.trot, self.height, self.hops = trot, height, hops

    def start(self, now: float):
        super().start(now)
        self._begin()
        from . import ui_zoom
        d = math.hypot(self.b.x() - self.a.x(), self.b.y() - self.a.y())
        unit = ui_zoom.px(HOP_PX)
        self.n = 0 if d < 3 else (self.hops or max(1, min(MAX_HOPS, round(d / unit))))
        leg = d / self.n if self.n else 0.0
        self.air = HOP_S * (.85 + .3 * min(1.6, leg / unit)) * PACE
        self.rest = LAND_S * PACE
        self.h = self.height if self.height is not None else min(64.0, 9 + .3 * leg)
        self.last = -1
        if self.trot and self.n:
            self.e.mascot.play('trot')

    def update(self, now: float) -> bool:
        if not self.n:
            return self._end()
        cycle = self.air + self.rest
        elapsed = now - self.t0
        index = int(elapsed // cycle)
        if index >= self.n:
            self._land(1.6)
            self.e._sfx('plop', volume=.7)
            if self.trot:
                self.e.mascot.stop_move('trot')
            return self._end()
        if index != self.last:
            if self.last >= 0:
                self._land(1.1)
            self.last = index
            self.e._sfx('hop')                    # 2026-11-27: a light "pyon" at every hop
        u = (elapsed - index * cycle) / self.air
        air = min(1.0, u)
        f = .5 - .5 * math.cos(math.pi * air)
        k = (index + f) / self.n
        at = QPointF(self.a.x() + (self.b.x() - self.a.x()) * k, self.a.y() + (self.b.y() - self.a.y()) * k)
        lift = self.h * math.sin(math.pi * air) if u <= 1 else 0.0
        mascot = self.e.mascot
        mascot.stretch = .07 * math.sin(math.pi * air) if u <= 1 else -.09
        direction = 1 if self.b.x() >= self.a.x() else -1
        self._place(QPointF(at.x(), at.y() - lift), .06 * direction * math.sin(math.pi * air) if u <= 1 else 0.0)
        return False


class Chase(_Move):
    """A leap that homes in: ``aim()`` (card-sized top-left, window coordinates) is asked on every
    frame and where she will come down follows it, eased, so she follows the pointer in the air.
    It ends up in the air at the aim (no landing): a Dangle or a Leap down comes after."""

    FOLLOW = 14.0                 # 1/s: how quickly where she is heading follows the aim

    def __init__(self, errands, aim, height: float = 18.0, crouch: float = .12):
        super().__init__(errands, aim(), face=False)
        self.aim, self.height, self.crouch_s = aim, height, crouch

    def start(self, now: float):
        super().start(now)
        self._begin()
        self.goal = QPointF(self.b)
        self.last = now
        d = math.hypot(self.b.x() - self.a.x(), self.b.y() - self.a.y())
        self.crouch = self.crouch_s * PACE
        self.fly = (.36 + min(.3, d / 1400)) * PACE

    def update(self, now: float) -> bool:
        mascot, puck = self.e.mascot, self.e.puck
        dt = max(0.0, min(.05, now - self.last))
        self.last = now
        try:
            wanted = puck._clamp(QPointF(self.aim()))
        except RuntimeError:
            wanted = self.goal
        k = 1 - math.exp(-self.FOLLOW * dt / max(1e-3, PACE))
        self.goal = QPointF(self.goal.x() + (wanted.x() - self.goal.x()) * k,
                            self.goal.y() + (wanted.y() - self.goal.y()) * k)
        elapsed = now - self.t0
        if elapsed < self.crouch:
            mascot.stretch = -.16 * _ease(elapsed / max(1e-6, self.crouch))
            self.b = QPointF(self.goal)
            self._place(self.a)
            return False
        if not getattr(self, 'sprung', False):
            self.sprung = True
            self.e._sfx('pounce')
        u = min(1.0, (elapsed - self.crouch) / self.fly)
        # Where she comes down follows the aim, less and less as she arrives (no snapping at the end).
        self.b = QPointF(self.goal)
        e = u * u * (3 - 2 * u)
        x = self.a.x() + (self.b.x() - self.a.x()) * e
        y = self.a.y() + (self.b.y() - self.a.y()) * e - self.height * 4 * u * (1 - u)
        if abs(self.b.x() - self.a.x()) > 8:
            mascot.mirrored = self.b.x() < self.a.x()
        mascot.stretch = .12 * max(0.0, 1 - 2.5 * u)
        direction = 1 if self.b.x() >= self.a.x() else -1
        self._place(QPointF(x, y), .14 * direction * math.sin(math.pi * u))
        if u >= 1:
            mascot.stretch = 0.0
            return True                   # still in the air, still 'walk': the next step takes over
        return False

    def stop(self):
        super().stop()


class Dangle(Step):
    """Caught the pointer: she hangs from it by her raised paws, swinging as it moves (the same
    physics as being carried), for ``seconds``; then she lets go and drops with the swing she has."""

    def __init__(self, errands, seconds: float):
        self.e, self.seconds = errands, float(seconds)
        self.released = False

    def start(self, now: float):
        super().start(now)
        puck, mascot = self.e.puck, self.e.mascot
        grip = puck.window_point(LIFT_TOP)
        puck.walking = False
        puck.timer.stop()
        puck.phys.grab(LIFT_TOP, (grip.x(), grip.y()), link=False)
        puck.mode = 'held'
        puck.target = self.e._cursor_point()
        puck.history = [(time.perf_counter(), QPointF(puck.phys.pose.x, puck.phys.pose.y))]
        puck.last = time.perf_counter()
        if mascot.life is not None:
            mascot.life.struggling = True       # her feet kick while she hangs
        self.e._sfx('catch')
        puck.timer.start()

    def update(self, now: float) -> bool:
        puck = self.e.puck
        if puck.mode != 'held' or puck.press is not None:
            self.released = True                # the user took her (or something else did)
            return True
        point = self.e._cursor_point()
        if (not self.e.window.rect().adjusted(8, 8, -8, -8).contains(point.toPoint())
                or self.e.chat.nest.holds(point)):
            self.stop()                         # the pointer left the window, or went to the column: she lets go
            return True
        puck.target = point
        if now - self.t0 >= self.seconds:          # real seconds: how long she hangs on
            self.stop()
            return True
        return False

    def stop(self):
        if self.released:
            return
        self.released = True
        puck, mascot = self.e.puck, self.e.mascot
        if puck.mode != 'held' or puck.press is not None:
            return
        if mascot.life is not None:
            mascot.life.struggling = False
        now = time.perf_counter()
        recent = [(t, p) for t, p in puck.history if now - t <= 0.09] or puck.history[-1:]
        (t0, p0), (t1, p1) = recent[0], puck.history[-1]
        velocity = (p1 - p0) / max(t1 - t0, 0.012) if now - t1 < 0.12 else QPointF()
        speed = math.hypot(velocity.x(), velocity.y())
        if speed > 1400:
            velocity = velocity * (1400 / speed)
        puck.target = None
        puck.shook = puck.phys.release((velocity.x(), velocity.y()))
        puck.started = puck.last = now
        puck.mode = 'fly'
        puck.arm_edges()                        # 2026-12-08: an edge hit on the way down costs no frame
        puck.timer.start()


class Leap(_Move):
    """One jump: a crouch, an arc to ``to``, a landing (``on_land`` runs as she touches down)."""

    def __init__(self, errands, to: QPointF, height: float | None = None, crouch: float = .16, on_land=None,
                 face: bool = True):
        super().__init__(errands, to, face)
        self.height, self.crouch_s, self.on_land = height, crouch, on_land

    def start(self, now: float):
        super().start(now)
        self._begin()
        d = math.hypot(self.b.x() - self.a.x(), self.b.y() - self.a.y())
        self.crouch = self.crouch_s * PACE
        self.fly = (.40 + min(.4, d / 1500)) * PACE
        self.h = (self.height if self.height is not None else 36 + .2 * d) + .5 * abs(self.b.y() - self.a.y())

    def update(self, now: float) -> bool:
        mascot = self.e.mascot
        elapsed = now - self.t0
        if elapsed < self.crouch:
            mascot.stretch = -.16 * _ease(elapsed / max(1e-6, self.crouch))
            self._place(self.a)
            return False
        if not getattr(self, 'sprung', False):
            self.sprung = True
            self.e._sfx('leap')
        u = (elapsed - self.crouch) / self.fly
        if u >= 1:
            self._land(2.2)
            self.e._sfx('land')
            done = self._end()
            if self.on_land is not None:
                self.on_land()
            return done
        x = self.a.x() + (self.b.x() - self.a.x()) * u
        y = self.a.y() + (self.b.y() - self.a.y()) * u - self.h * 4 * u * (1 - u)
        mascot.stretch = .12 * max(0.0, 1 - 2.5 * u) - .04 * max(0.0, u - .8) / .2
        direction = 1 if self.b.x() >= self.a.x() else -1
        self._place(QPointF(x, y), .16 * direction * math.sin(math.pi * u))
        return False


class Fall(_Move):
    """Missed in the air: she drops straight to ``to`` under gravity (2026-12-01, user: she used to
    jump back to where she started; a miss should end on the floor), and hits it with a thud."""

    GRAVITY = 2600.0               # px/s² at 100 %

    def __init__(self, errands, to: QPointF, drift: float = 0.0, thud: bool = True):
        super().__init__(errands, to, face=False)
        self.drift, self.thud = drift, thud       # thud False: she comes down on her feet (``_skid``)

    def start(self, now: float):
        super().start(now)
        self._begin()
        drop = max(0.0, self.b.y() - self.a.y())
        self.fly = max(.12, math.sqrt(2 * max(drop, 8.0) / self.GRAVITY)) * PACE

    def update(self, now: float) -> bool:
        mascot = self.e.mascot
        u = min(1.0, (now - self.t0) / self.fly)
        x = self.a.x() + (self.b.x() - self.a.x()) * u + self.drift * u * (1 - u)
        y = self.a.y() + (self.b.y() - self.a.y()) * u * u
        mascot.stretch = .1 * u                        # stretched out as she falls
        self._place(QPointF(x, y), .2 * u * (1 if self.drift >= 0 else -1))
        if u >= 1:
            self._land(3.0 if self.thud else 1.8)
            self.e._sfx('land')
            if self.thud:
                from .bunny_sfx import part_volume
                self.e._sfx('bonk', volume=.8 * part_volume('bonk'))
            return self._end()
        return False


class Watch(Step):
    """She keeps her eyes on the pointer for ``seconds`` (it went away: she looks after it)."""

    def __init__(self, errands, seconds: float):
        self.e, self.seconds = errands, float(seconds)

    def update(self, now: float) -> bool:
        self.e._look_at(self.e._cursor_point())
        return super().update(now)

    def stop(self):
        self.e._focus(None)


class Nuzzle(Step):
    """2026-12-08: she leans her head into the pointer and rubs it from side to side, eyes shut, ears
    back, like a kitten asking to be petted — and never grabs it. The pointer moving gently over her
    head is petting: it keeps her going (up to NUZZLE_MAX_S) and hearts float up. ``outcome``: 'done'
    (time up), 'left' (the pointer went away), 'belly' (petted long enough to roll over) or 'taken'."""

    def __init__(self, errands, side: int):
        self.e, self.side = errands, side
        self.outcome = ''
        self.petted = 0.0
        self.stroke_until = -1e9

    def start(self, now: float):
        super().start(now)
        e, mascot = self.e, self.e.mascot
        self.seconds = random.uniform(*NUZZLE_S)
        self.end = now + self.seconds * PACE
        self.last = now
        self.cursor = e._cursor_point()
        self.heart_at = now
        self.leave = max(60.0, mascot.mascot_height * .62)      # px from her head: the pointer has gone
        self.zone = max(40.0, mascot.mascot_height * .45)       # px from her head: a stroke on her head
        self.belly_ok = e._belly_allowed(after_pet=True) and random.random() < PET_BELLY_CHANCE
        mascot.play('nuzzle')                                   # with its 'pat' (bunny_sfx.MOVE_SOUNDS)
        self._lean()

    def _lean(self):
        mascot = self.e.mascot
        life = mascot.life
        if life is None:
            return
        t = mascot.clock()
        life.lean_target, life.lean_until = self.side * NUZZLE_LEAN, t + .3
        life.patted_until = max(life.patted_until, t + .3)      # ears lie back, a warm blush

    def update(self, now: float) -> bool:
        e = self.e
        if e.puck.mode != 'rest':
            self.outcome = 'taken'
            return True
        point = e._cursor_point()
        dt = max(1e-3, now - self.last)
        self.last = now
        moved = math.hypot(point.x() - self.cursor.x(), point.y() - self.cursor.y())
        self.cursor = point
        head = e.puck.window_point(HEAD_RUB)
        distance = math.hypot(point.x() - head.x(), point.y() - head.y())
        e._look_at(point)
        if distance > self.leave or e.chat.nest.holds(point):
            self.outcome = 'left'
            return True
        speed = moved / dt                                      # the pointer's own speed (not paced)
        if distance < self.zone and PET_SPEED[0] <= speed <= PET_SPEED[1]:
            self.stroke_until = now + .2                        # (the pointer is read every frame: smoothed)
        if distance < self.zone and now < self.stroke_until:
            from .bunny_sfx import purr
            self.petted += dt
            self.end = min(max(self.end, now + PACE), self.t0 + NUZZLE_MAX_S * PACE)
            # 2026-12-11 (user: petting should sound like a kitten's purr): she purrs while stroked
            purr(e.chat, PURR_SOFT + (1 - PURR_SOFT) * min(1.0, speed / PURR_FULL_SPEED), sleepy=False)
            if now - self.heart_at > 1.3 * PACE:
                self.heart_at = now
                e.mascot.stick('heart')
            if self.belly_ok and self.petted >= PET_BELLY_S * PACE:
                self.outcome = 'belly'
                return True
        self._lean()
        if now >= self.end:
            self.outcome = 'done'
            return True
        return False

    def poke(self, _region):
        """A click on her while she rubs: a heart, a squeak, a little longer."""
        e = self.e
        e.mascot.stick('heart')
        e._sfx('pat')
        self.end = min(self.end + PACE, self.t0 + NUZZLE_MAX_S * PACE)
        life = e.mascot.life
        if life is not None:
            life.squash.kick(math.pi / 2, 1.4, (0.0, e.puck.phys.radius()), e.mascot.clock())

    def stop(self):
        from .bunny_sfx import stop_purr
        mascot = self.e.mascot
        stop_purr(self.e.chat)
        mascot.stop_move('nuzzle')
        life = mascot.life
        if life is not None:
            life.lean_until = 0.0
            life.focus = None


class BellyUp(Step):
    """2026-12-08: on her back, rolling from side to side. 2026-12-11 (user: petting her there gave a
    grating 「嘻嘻嘻」; it should be a kitten's purr, with more detail): the pointer stroking her tummy —
    she stops rolling, shuts her eyes and purrs (``bunny_sfx.Purr``: soft, then deep with a 咕噜, then
    sleepy), and stays while she is petted (up to BELLY_MAX_S). Petted a good while and then left, she
    opens her eyes and beckons with a paw — more? A click on her tummy: her feet kick (ticklish). The
    pointer hovering above her: she swats up at it."""

    ONE_SHOTS = ('kick', 'peek', 'reach')

    def __init__(self, errands, loops: int):
        self.e, self.loops = errands, int(loops)
        self.state = 'roll'                 # roll, purr, or a one-shot: kick, peek, reach
        self.stroke_until = -1e9
        self.purred = 0.0                   # seconds of this spell of petting
        self.back_at = 0.0                  # when the one-shot is over
        self.kick_at = self.peek_at = self.reach_at = self.said_at = self.heart_at = -1e9
        self.hover_since = None

    def start(self, now: float):
        from ..design.bunny_moves import BELLY_S
        super().start(now)
        self.roll_s = BELLY_S
        self.last = now
        self.cursor = self.e._cursor_point()
        self.e.mascot.play('belly_up')

    @property
    def end(self) -> float:
        return self.t0 + min(self.loops * self.roll_s + self.extra, BELLY_MAX_S) * PACE

    extra = 0.0                             # seconds she stays on beyond her rolls (petted)

    def _play(self, state: str, move: str, blend: float = .25):
        self.state = state
        self.e.mascot.play(move, blend=blend)

    def update(self, now: float) -> bool:
        from ..design.bunny_moves import BELLY_PEEK_S
        from .bunny_sfx import purr, stop_purr
        e = self.e
        if e.puck.mode != 'rest':
            return True
        point = e._cursor_point()
        dt = max(1e-3, now - self.last)
        self.last = now
        moved = math.hypot(point.x() - self.cursor.x(), point.y() - self.cursor.y())
        self.cursor = point
        speed = moved / dt                                      # the pointer's own speed (not paced)
        h = float(e.mascot.mascot_height)
        centre = e.puck.window_point(BELLY_CENTRE)              # lying, her body is low and wide
        near = math.hypot(point.x() - centre.x(), point.y() - centre.y()) < max(50.0, h * .6)
        if near and BELLY_PET_SPEED[0] <= speed <= BELLY_PET_SPEED[1]:
            self.stroke_until = now + .25
        petted = near and now < self.stroke_until
        if self.state in self.ONE_SHOTS and now < self.back_at and not (petted and self.state == 'peek'):
            return False
        if petted:
            if self.state != 'purr':
                self._play('purr', 'belly_purr')
            self.purred += dt
            purr(e.chat, PURR_SOFT + (1 - PURR_SOFT) * min(1.0, speed / PURR_FULL_SPEED))
            self.extra = max(self.extra, (now - self.t0) / PACE + 1.2 - self.loops * self.roll_s)
            if now - self.heart_at > 2.4 * PACE:
                self.heart_at = now
                e.mascot.stick('heart')
            if self.purred > 1.5 * PACE and now - self.said_at > 7.0 * PACE:
                self.said_at = now
                e._line(e._from_pool('belly_purr'))
        elif self.state == 'purr':
            if now < self.stroke_until + .3 * PACE:
                return False                                    # a pause between strokes
            stop_purr(e.chat)                                   # (its own timer may not have noticed yet)
            if self.purred >= BELLY_PEEK_AFTER_S * PACE and now - self.peek_at > BELLY_PEEK_GAP_S * PACE:
                self.peek_at, self.back_at = now, now + BELLY_PEEK_S * PACE
                self._play('peek', 'belly_peek')                # with its 「mi?」 (MOVE_SOUNDS)
                e._look_at(point)
                self.extra = max(self.extra, (now - self.t0) / PACE + BELLY_PEEK_S + .8 - self.loops * self.roll_s)
                if now - self.said_at > 2.0 * PACE:
                    self.said_at = now
                    e._line(e._from_pool('belly_more'))
            else:
                self._play('roll', 'belly_up')
            self.purred = 0.0
            return False
        elif self.state in self.ONE_SHOTS:
            self._play('roll', 'belly_up')
            e._focus(None)
        elif self._above(point, centre, h) and speed < PET_SPEED[1]:
            if self.hover_since is None:
                self.hover_since = now
            elif now - self.hover_since > .35 * PACE and now - self.reach_at > BELLY_REACH_GAP_S * PACE:
                self._reach(now, point)
        else:
            self.hover_since = None
        return now >= self.end

    @staticmethod
    def _above(point, centre, h: float) -> bool:
        """The pointer over her as she lies (within a paw's reach above her tummy)."""
        return abs(point.x() - centre.x()) < .45 * h and .3 * h < centre.y() - point.y() < 1.0 * h

    def _reach(self, now: float, point):
        from ..design.bunny_moves import BELLY_REACH_S
        e = self.e
        self.reach_at, self.back_at, self.hover_since = now, now + BELLY_REACH_S * PACE, None
        self._play('reach', 'belly_reach', blend=.12)
        e._look_at(point)
        e._sfx('swat')

    def poke(self, _region):
        """A click on her tummy: her feet kick, she squirms (ticklish), and stays a little longer."""
        from ..design.bunny_moves import BELLY_KICK_S
        e, mascot = self.e, self.e.mascot
        now = e.clock()
        if now - self.kick_at < .25 * PACE:
            return
        self.kick_at, self.back_at = now, now + BELLY_KICK_S * PACE
        self._play('kick', 'belly_kick', blend=.1)              # with its kick sound (MOVE_SOUNDS)
        mascot.stick('notes')
        life = mascot.life
        if life is not None:
            t = mascot.clock()
            life.face(t, closed=.5, blush=1.8)
            life.squash.kick(math.pi / 2, 1.6, (0.0, e.puck.phys.radius()), t)
        self.loops = min(BELLY_MAX_LOOPS, self.loops + 1)
        if now - self.said_at > 3.0 * PACE:
            self.said_at = now
            e._line(e._from_pool('belly_rub'))

    def stop(self):
        from .bunny_sfx import stop_purr
        stop_purr(self.e.chat)
        for name in ('belly_up', 'belly_purr', 'belly_peek', 'belly_kick', 'belly_reach'):
            self.e.mascot.stop_move(name)


# ---------------------------------------------------------------------- the errands
from .bunny_nest import NestErrands  # noqa: E402
from .bunny_scenes import HOME_SUGGEST_IDLE_S, LOADING, SCENE_GAP_S, SCENES, SUGGEST_GAP_S, SceneErrands  # noqa: E402


class BunnyErrands(PageErrands, SceneErrands, NestErrands, QObject):
    def __init__(self, chat):
        super().__init__(chat)
        from ..design.bunny_button_fx import ButtonFx
        self.chat = chat
        self.clock = time.perf_counter
        self.manual = False                # a review drives tick() itself
        self.fx = ButtonFx()
        self.overlay = None
        self._gen = None
        self._step = None
        self.name = ''                     # the errand under way ('' when none)
        self.last = ''
        self.home = None                   # where she rests between errands (card-sized top-left)
        self.input_at = 0.0
        self.next_at = time.monotonic() + random.uniform(*FIRST_S)
        from ..design.frame_clock import FrameTimer
        self._frame = FrameTimer(self, FRAME_MS, motion=True)
        self._frame.autonomous = True
        self._frame.timeout.connect(self.tick)
        self._check = QTimer(self)
        self._check.setInterval(CHECK_MS)
        self._check.timeout.connect(self._look_round)
        self._check.start()
        self.fidget_at = time.monotonic() + random.uniform(*FIDGET_S)
        self._cursor = None                # (window point, time) of the last pointer sample
        self._hover = None                 # (button, since) the pointer rests on
        self.pounce_at = self.swat_at = -1e9
        from .bunny_pointer_games import PointerTrail
        self._trail = PointerTrail()       # 2026-12-11: the pointer's last seconds (her pointer games)
        self.game_at = self.welcome_at = -1e9
        self._present_at = time.monotonic()  # the pointer last seen in the window
        self._following = False
        self._sniff_rest = None
        self._watcher = QTimer(self)
        self._watcher.setInterval(WATCH_MS)
        self._watcher.timeout.connect(self._watch)
        self._watcher.start()
        try:
            from ..design import app_events
            app_events.listen(self, (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.Wheel),
                              self._input)
        except Exception:  # noqa: BLE001 - without it she only waits for her own timer
            pass
        self._closed = False
        self._guarded_library = None
        self.window.installEventFilter(self)
        self._sync_activity()
        pages = getattr(chat.window_, 'pages', None)
        if pages is not None:
            # The page behind the studio's loading card may change while she sits on the card.
            pages.currentChanged.connect(self._page_changed)

    def _page_changed(self, _index):
        if self.context() != LOADING:
            self.interrupt()
        self._sync_activity()

    def _sync_activity(self):
        if self._closed:
            return
        library = getattr(self._studio(), 'project_library_scroll', None)
        if library is not None and self._guarded_library is not library:
            self._guarded_library = library
            library.installEventFilter(self)
        # 2026-12-08 (user: entering the library or a project she simply paused, sometimes for good; "I
        # still want her to move normally"): since 2026-12-05 both timers stopped whenever the window
        # was activated with a project open, and only a page change started them again — one dialog or
        # Alt+Tab in the editor and she never moved again; while a project loaded, the stillness of the
        # loading was never taken back either. Now: the pointer watch (30 a second) runs while the app
        # is the one in front, in the editor too; the look round (CHECK_MS) runs whenever the window is
        # on the screen, and behind another program it only ends a loading stillness (``_look_round``).
        try:
            on_screen = (not getattr(self.chat, '_owner_suspended', False)
                         and self.window.isVisible() and not self.window.isMinimized())
            front = on_screen and self._in_front()
        except RuntimeError:
            return
        self._front = front
        for timer, run in ((self._watcher, front), (self._check, on_screen)):
            if run and not timer.isActive():
                timer.start()
            elif not run and timer.isActive():
                timer.stop()

    def _in_front(self) -> bool:
        """The main window, her card or her own layer has the focus."""
        if self.window.isActiveWindow():
            return True
        active = QApplication.activeWindow()
        return active is not None and active is not self.window and self._ours(active)

    def _look_round(self):
        """``_check``'s beat. Behind another program she starts nothing new, but a project that
        finished loading there still gives her back her own drawing (``_release_still``)."""
        if getattr(self, '_front', True):
            self._consider()
            return
        try:
            self._release_still(time.monotonic())
        except RuntimeError:
            pass

    # ------------------------------------------------------------ helpers
    @property
    def puck(self):
        return self.chat.puck

    @property
    def mascot(self):
        return self.chat.mascot

    @property
    def window(self):
        return self.chat.window_

    def _input(self, _watched, event) -> bool:
        self.input_at = time.monotonic()
        try:
            if event.type() == QEvent.Type.KeyPress:
                self._key_at = self.input_at        # 2026-12-01: typing, for her drumming along
        except RuntimeError:
            pass
        return False

    def busy(self) -> bool:
        return self._gen is not None

    def postpone(self, seconds: float | None = None):
        self.next_at = time.monotonic() + (random.uniform(*GAP_S) if seconds is None else seconds)

    def after_landing(self, thrown: bool) -> None:
        """She came down where she was thrown (or dropped from the pointer, or put down gently).
        2026-11-27 (user: after being grabbed and thrown she stayed quiet for a long while; more
        lively and mischievous): a reaction at once, and her next errand soon — for a while after
        a throw that is often a leap for the pointer."""
        now = time.monotonic()
        self.fidget_at = now + random.uniform(1.2, 2.2)
        if not thrown:
            self.postpone(random.uniform(2.5, 5.0))
            return
        self.mischief_until = now + MISCHIEF_S
        self.postpone(random.uniform(1.4, 3.0))
        QTimer.singleShot(260, self._landing_reaction)

    def _landing_reaction(self) -> None:
        puck, mascot = self.puck, self.mascot
        if puck is None or mascot is None or self._gen is not None or puck.mode != 'rest' or puck.press is not None:
            return
        if mascot.current_move == 'dizzy':
            self._line(self._from_pool('land_dizzy'))
            return
        name, pool_key = random.choice((
            ('cheer', 'land_cheer'),
            ('pout', 'land_pout'),
            ('spin', 'land_spin'),
            ('ear_flap', 'land_flap'),
        ))
        if not mascot.act(name):
            mascot.play(name)
        self._line(self._from_pool(pool_key))
        mascot.keep_lively(1.5)

    def _mischief(self):
        """Just thrown: often she goes straight for the pointer (if it is near enough)."""
        if time.monotonic() > getattr(self, 'mischief_until', 0.0) or self.context() in ('editor', LOADING):
            return None
        point = self._cursor_point()
        if not self.window.rect().contains(point.toPoint()) or self.chat.nest.holds(point):
            return None
        body = self._drawn(self.puck.pos)
        centre = QPointF(body.center())
        if math.hypot(point.x() - centre.x(), point.y() - centre.y()) > POUNCE_REACH + 140 or random.random() > .6:
            return None
        self.pounce_at = time.monotonic()
        return self._sneak_choice(point)

    def _sneak_choice(self, point: QPointF):
        """She goes for the pointer: 2026-12-08 (user: when she sneaks up she should not always grab it,
        but rub her head on it like a kitten) mostly a nuzzle, sometimes the old pounce."""
        if random.random() < NUZZLE_SHARE and self._nuzzle_spot(point) is not None:
            self.nuzzle_at = time.monotonic()
            return ('nuzzle', point)
        return ('pounce', point)

    def _pick(self, lively: tuple, soft: tuple, *, key: str = '') -> str:
        from . import bunny_permissions
        pool = soft if bunny_permissions.current_style() == 'soft' else lively
        recent = self.__dict__.setdefault('_recent_picks', {}).get(key, ()) if key else ()
        choices = [item for item in pool if item not in recent]
        if not choices and recent:
            choices = [item for item in pool if item != recent[-1]]
        if not choices:
            choices = list(pool)
        picked = random.choice(choices)
        if key:
            self._recent_picks[key] = (*recent, picked)[-RECENT_HISTORY:]
        return picked

    def _from_pool(self, key: str) -> str:
        return self._pick(*ERRAND_POOLS[key], key=key)

    def _line(self, text: str):
        """A few words in the bubble over her head."""
        if self.puck is not None:
            self.puck.bubble_line(_say(text))

    def _overlay(self):
        if self.overlay is None:
            from .bunny_overlay import FxOverlay
            self.overlay = FxOverlay(self.puck.carrier)
            from .bunny_sfx import part_volume
            # 2026-11-27: flights pop, sparkles ring
            self.overlay.sound = lambda name: self._sfx(name, volume=part_volume(name))
        return self.overlay

    def _sfx(self, name: str, **options) -> bool:
        """2026-11-27 (user: every action of hers needs a cute sound): ``bunny_sfx`` through her chat."""
        from .bunny_sfx import play
        return play(self.chat, name, **options)

    @staticmethod
    def _s(seconds: float) -> float:
        return seconds * PACE

    def _studio(self):
        built = getattr(self.window, 'built_page', None)
        try:
            return built('studio') if callable(built) else None
        except Exception:  # noqa: BLE001
            return None

    def context(self) -> str:
        """'home', 'workshop', 'hub' (the studio's project library), 'editor' (a project open), one of
        the scenes (bunny_scenes: 'progress', 'result', 'proofread', 'export') or 'other'."""
        scene = self.scene()
        if scene:
            return scene
        page = self.page()
        if page == STUDIO_PAGE:
            studio = self._studio()
            library = getattr(studio, 'project_library_scroll', None) if studio is not None else None
            return 'hub' if _visible(library) else 'editor'
        return {HOME_PAGE: 'home', WORKSHOP_PAGE: 'workshop', '术语库': 'terms', '识别记录': 'history'}.get(page, 'other')

    def _height_for(self, context: str) -> int:
        from . import ui_zoom
        from .bunny_chat import BunnyChat
        if context == 'editor':
            return ui_zoom.px(SMALL_HEIGHT)
        if context in ('terms', 'history'):
            return ui_zoom.px(LIST_HEIGHT)          # 2026-12-01: a little smaller over those lists
        return ui_zoom.px(BunnyChat.MASCOT_HEIGHT)

    def _prepare_height(self, height: int):
        """Ask for her pictures at ``height`` ahead, so the change shows no placeholder."""
        mascot = self.mascot
        try:
            mascot._assets.request(int(height), mascot.devicePixelRatioF())
        except Exception:  # noqa: BLE001
            pass

    def _height_ready(self, height: int) -> bool:
        mascot = self.mascot
        try:
            key = mascot._assets.request(int(height), mascot.devicePixelRatioF())
            return mascot._assets.cache.get(key) is not None
        except Exception:  # noqa: BLE001
            return True

    def page(self) -> str:
        from .bunny_chat import current_page
        try:
            return current_page(self.window)
        except RuntimeError:
            return ''

    def _free(self, *, allow_fidget: bool = False) -> bool:
        chat, puck, mascot = self.chat, self.puck, self.mascot
        if puck is None or mascot is None or mascot.reduced_motion:
            return False
        if puck.docked or puck.mode != 'rest' or puck.press is not None or not self._page_is_hers():
            return False
        if not chat.collapsed and (chat._pending or chat.typer.running):
            return False                   # the column is open and she is talking
        window = self.window
        try:
            if not window.isVisible() or window.isMinimized():
                return False
        except RuntimeError:
            return False
        app = QApplication.instance()
        if app.applicationState() != Qt.ApplicationState.ApplicationActive:
            return False
        if app.activeModalWidget() is not None or app.activePopupWidget() is not None:
            return False
        touch = getattr(chat, 'touch', None)
        if chat.busy or getattr(chat, '_dozing', False) or (touch is not None and touch.tug is not None):
            return False
        if mascot.held or mascot.entering():
            return False
        if mascot.current_move and not (allow_fidget and mascot.current_move in self.FIDGETS):
            return False
        from .startup_warmup import warming
        if warming(window):
            return False                   # 2026-12-01: not under the launch screen
        from .bunny_resident import tour_open
        return not tour_open(window)

    def _page_is_hers(self) -> bool:
        """The card is folded away (not only while she is carried: then it is on its way back), or it is the
        column, which leaves her the rest of the window (2026-12-21, bunny_nest)."""
        chat = self.chat
        return getattr(chat, 'fold_reason', '') in ('user', 'start') if chat.collapsed else chat.nest.open

    def _still_for_loading(self) -> None:
        """A project loads: she stands still where she is, as one picture, until it is done
        (2026-12-03). Tossed or held, she settles first; the next look round stills her."""
        mascot, puck = self.mascot, self.puck
        if mascot is None or puck is None or puck.press is not None or puck.mode != 'rest':
            return
        # A new angle or an interrupted prop can outlive navigation. Keep the
        # live widget drawing until the independent player has that exact pose.
        if not mascot.held_still and not mascot.reduced_motion:
            self._prepare_away()
            ready = getattr(mascot.away, 'ready_for', None)
            if ready is not None and not ready(mascot):
                mascot.keep_lively(.4)
                return
        mascot.hold_still(True, 'loading')
        self._still_until = math.inf               # until the card goes (_release_still)

    def _prepare_away(self) -> None:
        """While she rests with nothing going on, her resting loop is drawn ahead of time for the
        player that keeps her moving while a project loads (2026-12-04, ``bunny_loop_player``)."""
        mascot, puck = self.mascot, self.puck
        if mascot is None or puck is None or mascot.held_still or mascot.reduced_motion:
            return
        # Out on the page and at rest (a fidget or a greeting may be under way: it is left out of
        # the pictures); not while carried, docked on her card or in the minimised window.
        if puck.docked or puck.mode != 'rest' or puck.press is not None:
            return
        try:
            if not self.window.isVisible() or self.window.isMinimized():
                return
        except RuntimeError:
            return
        try:
            from . import bunny_loop_player
            if not bunny_loop_player.enabled():
                return
            away = mascot.away
            if away is None or away.puck is not puck:
                if away is not None:
                    away.close()
                away = mascot.away = bunny_loop_player.BunnyAway(puck)
            away.prepare(mascot)
        except Exception:  # noqa: BLE001 - without it she stands still while a project loads
            pass

    def _stop_for_loading(self) -> None:
        """A project starts loading: whatever she was doing stops where she is (2026-12-03, user:
        loading speed first, she may simply stop). Mid-hop she lands straight down, not in mid-air."""
        step, puck = self._step, self.puck
        ground = None
        if isinstance(step, _Move) and puck is not None and hasattr(step, 'a') and hasattr(step, 'b'):
            a, b, at = step.a, step.b, puck.pos
            span = b.x() - a.x()
            t = 1.0 if abs(span) < 1 else max(0.0, min(1.0, (at.x() - a.x()) / span))
            ground = QPointF(at.x(), a.y() + (b.y() - a.y()) * t)
        self.interrupt()
        if ground is not None and puck.press is None:
            step._place(puck._clamp(ground))
        self._still_for_loading()

    def _loading_mood(self) -> bool:
        """Sad with the card when opening fails (herself again, not a picture); True while failed."""
        session = getattr(self.window, '_studio_loading_session', None)
        failed = self.context() == LOADING and getattr(session, 'state', '') == 'failed'
        if failed != getattr(self, '_loading_sad', False) and self.mascot is not None:
            self._loading_sad = failed
            if failed:
                self._still_until = 0.0
                self.mascot.hold_still(False, 'loading')
                self.mascot.set_mood('sad')
                self._line(random.choice(('没打开……按「重试」再试一次？', '呜，没能打开工程')))
            else:
                self.mascot.set_mood('idle')
        return failed

    def _release_still(self, now: float) -> bool:
        """After the loading card: still until ``_still_until`` (bunny_scenes), or a touch."""
        mascot, puck = self.mascot, self.puck
        if mascot is None or not mascot.held_still or self.context() == LOADING:
            return False                               # while it loads, the LOADING branch decides
        until = getattr(self, '_still_until', 0.0)
        if until == math.inf:
            from . import bunny_scenes
            until = self._still_until = now + bunny_scenes.LOADING_SETTLE_S
        touched = puck is None or puck.press is not None   # picked up: herself at once
        if now < until and not touched:
            return True
        self._still_until = 0.0
        mascot.hold_still(False, 'loading')
        return False

    def _consider(self):
        if getattr(self.chat, '_owner_suspended', False):
            return
        now = time.monotonic()
        if self._release_still(now):
            return
        context = self.context()
        if context != getattr(self, '_context', None):
            changed = getattr(self, '_context', None) is not None
            self._context = context
            if context == LOADING:
                if self.name != 'resize':
                    self._stop_for_loading()           # 2026-12-03: she stops where she is, at once
            elif changed and self._gen is not None and self.name != 'resize':
                self.interrupt()                       # e.g. a project opened under her: those cards are gone
            if context == 'editor':
                self.next_at = min(self.next_at, now + 1.2)   # out of the way soon
                self._prepare_height(self._height_for(context))
        self._loading_mood()
        if self._release_still(now):
            return                                     # the card just went: still while it settles in
        try:
            self.scene_report(context)                 # progress and suggestions, also mid-errand
        except RuntimeError:
            pass
        if context == 'editor':
            self.editor_watch()                        # 2026-12-01: playback and edits, for her choices
        else:
            self.__dict__.pop('_editor_since', None)
        if context != LOADING:
            self._prepare_away()                       # 2026-12-04: her loop for the next loading
        if self._gen is not None:
            return
        if context == LOADING:
            if not self._loading_mood():
                self._still_for_loading()              # put down or settled meanwhile: still now
            view = self.loading_view()
            if view is not None and self.mascot is not None:
                view.set_live_bunny(self.mascot.isVisible())   # 2026-11-27: one bunny, not two
            return                                     # no errands while a project loads
        self._wake_from_doze(now)
        quiet = EDITOR_QUIET_S if context == 'editor' else INPUT_QUIET_S
        if now - self.input_at < quiet or not self._free():
            return
        wanted = self._height_for(context)
        if self.mascot.mascot_height != wanted:
            self.start('resize', wanted)
            return
        if now < self.next_at:
            if context != LOADING and now >= self.fidget_at:
                self.fidget_at = now + random.uniform(*FIDGET_S) * (1.6 if context == 'editor' else 1.0)
                self._fidget(may_step=context != 'editor')     # 2026-12-01: small ones in the editor too
            return
        choice = self.pick()
        if choice is None:
            self.postpone(8.0)
            return
        self.start(*choice)

    def _wake_from_doze(self, now: float) -> None:
        """2026-12-01 (user: in Subtitle Studio she nearly always slept): her chat's doze used to last until
        the pointer came near her, and blocked every errand meanwhile. Now she wakes up on her own after a
        while (folded by the user or at start, the window in front) and carries on."""
        chat = self.chat
        if not getattr(chat, '_dozing', False):
            self.__dict__.pop('_doze_since', None)
            return
        since = self.__dict__.setdefault('_doze_since', now)
        if now - since < getattr(self, '_doze_for', DOZE_S[0]):
            return
        if chat.nest.asleep or not self._page_is_hers() or chat.busy:
            return                         # (in her nest she has her own time to wake: Nest.watch)
        try:
            if QApplication.instance().applicationState() != Qt.ApplicationState.ApplicationActive:
                return
        except RuntimeError:
            return
        self._doze_for = random.uniform(*DOZE_S)
        self.__dict__.pop('_doze_since', None)
        awake = getattr(chat, '_awake', None)
        if callable(awake):
            awake()
            self.postpone(random.uniform(1.5, 3.0))

    # ------------------------------------------------------------ the frame
    def tick(self):
        now = self.clock()
        if self._gen is not None and self.mascot is not None:
            self.mascot.keep_lively(0.4)
        self.fx.step(now)
        overlay = self.overlay
        if overlay is not None:
            overlay.step(now)
            if self.puck is not None:
                self.puck.carrier.set_extra(overlay.bounds() if overlay.busy() else QRect())
        step = self._step
        if step is not None and step.update(now):
            self._step = None
            self._advance(now)
        if (self._gen is None and not self.fx.busy() and not (overlay is not None and overlay.busy())
                and self._frame.isActive()):
            self._frame.stop()

    def _run_frames(self):
        if not self.manual and not self._frame.isActive():
            self._frame.start()

    def _advance(self, now: float):
        while self._gen is not None:
            try:
                command = next(self._gen)
            except StopIteration:
                self._finished()
                return
            except Exception:  # noqa: BLE001 - an errand going wrong never breaks her
                import traceback
                traceback.print_exc()
                self.interrupt()
                return
            step = command if isinstance(command, Step) else Wait(float(command))
            step.start(now)
            if not step.update(now):
                self._step = step
                return
        self._step = None

    def _finished(self):
        finished = self.name
        self._gen = None
        self._step = None
        self.name = ''
        if self.mascot is not None:
            self.mascot.mirrored = False
        if finished == 'resize' and self.context() == 'editor':
            self.postpone(.6)
        elif finished == 'nap':
            self.postpone(random.uniform(4.0, 12.0))
        elif self.context() == 'editor':
            self.postpone(random.uniform(5.0, 11.0))     # 2026-12-01: livelier in the editor
        elif self.context() in SCENES:
            self.postpone(random.uniform(*SCENE_GAP_S))   # pages for waiting: something to watch often
        else:
            self.postpone()

    def interrupt(self, go_home: bool = False):
        """Stop the errand where it is (a press on her, a page change): borrowed icons go back, the
        buttons spring back, what she held goes away. ``go_home`` hops her back afterwards."""
        gen, step = self._gen, self._step
        self._gen = self._step = None
        if step is not None:
            step.stop()
        if gen is not None:
            try:
                gen.close()
            except Exception:  # noqa: BLE001
                pass
        if gen is None and step is None:
            return
        self.name = ''
        self.fx.release()
        self._run_frames()                 # the buttons spring back on their own
        if self.mascot is not None:
            self.mascot.mirrored = False
        self.postpone()
        puck = self.puck
        if go_home and puck is not None and not puck.docked and puck.press is None and self.home is not None:
            self._gen = self._go_home()
            self._advance(self.clock())

    def _go_home(self):
        yield Hop(self, self.home)

    def close(self):
        self._closed = True
        self.interrupt()
        self.fx.clear()
        mascot = self.mascot
        away = getattr(mascot, 'away', None) if mascot is not None else None
        if away is not None:
            mascot.away = None
            away.close()
        self._frame.stop()
        self._check.stop()
        self._watcher.stop()
        if self.overlay is not None:
            self.overlay.clear()
        try:
            from ..design import app_events
            app_events.unlisten(self)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ choosing
    def _rect(self, widget) -> QRect:
        return QRect(widget.mapTo(self.window, QPoint(0, 0)), widget.size())

    def _fits(self, spot: QPointF) -> bool:
        return self.puck.limits().adjusted(-1, -1, 1, 1).contains(spot)

    def _ours(self, widget) -> bool:
        chat, puck = self.chat, self.puck
        try:
            return (chat.isAncestorOf(widget) or widget is chat
                    or (puck is not None and (puck.carrier.isAncestorOf(widget) or widget is puck.carrier)))
        except RuntimeError:
            return True

    def _buttons(self) -> list:
        """The page's buttons she may play with: shown whole, below the header, a usual size, free to wobble."""
        from ..design.bunny_button_fx import usable
        window = self.window
        found = []
        for button in window.findChildren(QAbstractButton):
            try:
                if not (button.isVisible() and button.isEnabled() and usable(button) and button.window() is window):
                    continue
                if self.chat.nest.hides(button):
                    continue
                if self._ours(button) or not (50 <= button.width() <= 360 and 22 <= button.height() <= 72):
                    continue
                if 'danger' in button.objectName():
                    continue                   # 2026-11-27: never plays with 安全取消 and the like
                rect = self._rect(button)
                if rect.top() < 110 or not window.rect().contains(rect):
                    continue
                seen = button.visibleRegion().boundingRect()
                if seen.width() < button.width() * .9 or seen.height() < button.height() * .9:
                    continue
            except RuntimeError:
                continue
            found.append(button)
        return found

    def _side_spot(self, widget, contact):
        """(spot, mirrored) with her front paw (canvas ``contact``) on ``widget``'s near side, or None."""
        rect = self._rect(widget)
        y = rect.center().y()
        here = self.puck.pos
        options = []
        for mirrored, x in ((False, rect.left() + 2), (True, rect.right() - 2)):
            spot = self.puck.spot_for(contact, QPointF(x, y), mirrored=mirrored)
            if self._fits(spot):
                options.append((math.hypot(spot.x() - here.x(), spot.y() - here.y()), spot, mirrored))
        if not options:
            return None
        options.sort(key=lambda row: row[0])
        return options[0][1], options[0][2]

    def _wrench_spot(self, button):
        """(spot, mirrored) that brings her wrench down on ``button``'s icon, or None when she does not fit."""
        from ..design.bunny_props import wrench_jaw
        gear = QPointF(icon_centre(button, self.window))
        jaw = wrench_jaw()
        for mirrored in (False, True):
            spot = self.puck.spot_for(jaw, gear, mirrored=mirrored)
            if self._fits(spot):
                return spot, mirrored
        return None

    def _seat_spot(self, widget, x: float | None = None, point=SEAT):
        rect = self._rect(widget)
        if rect.top() < 150:                       # not up near the header: she would not fit above it
            return None
        if x is None:
            x = rect.center().x() + random.uniform(-.25, .25) * rect.width() if rect.width() > 160 else rect.center().x()
        x = max(rect.left() + 8.0, min(float(x), rect.right() - 8.0))
        spot = self.puck.spot_for(point, QPointF(x, rect.top() + 3))
        return spot if self._fits(spot) else None

    def _row(self, buttons) -> list:
        """Three or more buttons side by side on one line (for the dominoes), or []."""
        rows = {}
        for button in buttons:
            rect = self._rect(button)
            rows.setdefault((round(rect.center().y() / 6), id(button.parentWidget())), []).append((rect.left(), button))
        best = []
        for row in rows.values():
            row.sort(key=lambda item: item[0])
            line = [button for _x, button in row]
            ok = all(self._rect(b).left() - self._rect(a).right() < 48 for a, b in zip(line, line[1:]))
            if ok and len(line) >= 3 and len(line) > len(best):
                best = line
        return best

    def _cards(self) -> list:
        """Cards she can hop between: the project library's, the workshop's model cards, the home page's."""
        context = self.context()
        window = self.window
        if context == 'hub':
            studio = self._studio()
            cards = list(getattr(studio, '_hub_card_widgets', []) or []) if studio is not None else []
        elif context == 'workshop':
            from PySide6.QtWidgets import QFrame
            workshop = window.built_page('workshop')
            # A deferred card can already have geometry while the viewport
            # still paints placeholders. Wait for the visible page to settle.
            if workshop is None or not workshop.page_settled():
                return []
            cards = [w for w in workshop.findChildren(QFrame) if type(w).__name__ == 'ModelCard']
        elif context == 'home':
            cards = [getattr(window, name, None) for name in ('media_frame', 'studio_recent_hero', 'home_process_card')]
        else:
            cards = self.scene_cards(context)
        found = []
        for card in cards:
            try:
                if not _visible(card) or self._ours(card) or self.chat.nest.hides(card):
                    continue
                seen = card.visibleRegion().boundingRect()
                if seen.height() < card.height() * .6 or self._seat_spot(card, point=FEET) is None:
                    continue
            except RuntimeError:
                continue
            found.append(card)
        return found

    def candidates(self) -> list:
        """(errand, target) for what is on screen now."""
        from ..design.bunny_moves import KNOCK_PAW
        window = self.window
        found = []
        context = self.context()
        if context in ('editor', LOADING):
            return []
        if context in ('terms', 'history'):
            # 2026-12-01 (user: there she still did the home page's set, playing with nothing): only what
            # is really on those pages, and now and then a button of the page itself.
            found = self.page_candidates(context)
            buttons = [b for b in self._buttons() if self._side_spot(b, PAW_FRONT) is not None]
            random.shuffle(buttons)
            for button in buttons[:1]:
                found.append((random.choice(('polish', 'knock', 'flick', 'tickle')), button))
            found.append(('snack', random.choice(SNACKS)))     # 2026-12-08: a break where she stands
            return found
        if context in SCENES:
            found += self.scene_candidates(context)
        elif context == 'home' and time.monotonic() - self.input_at > HOME_SUGGEST_IDLE_S:
            suggestion = self._suggestion('home')
            if suggestion is not None and time.monotonic() - getattr(self, '_suggested_at', -1e9) > SUGGEST_GAP_S:
                found += [('suggest', suggestion)] * 2       # 2026-11-27: she points at the next step
        cards = self._cards()
        if len(cards) >= 2:
            found.append(('card_hop', cards))
        if context == 'workshop' and cards:
            card = random.choice(cards)
            if self._side_spot(card, PAW_FRONT) is not None:
                found.append(('inspect', card))
        gear = next((widget for widget in (getattr(window, name, None) for name in GEARS)
                     if _visible(widget) and self._wrench_spot(widget) is not None), None)
        if gear is not None:
            found.append(('fix_gear', gear))
        book = getattr(window, 'add_glossary_button', None)
        if _visible(book) and self._side_spot(book, self._contact(KNOCK_PAW)) is not None:
            found.append(('read_book', book))
        seats = [getattr(window, name, None) for name in SEATS]
        seats = [widget for widget in seats if _visible(widget) and self._seat_spot(widget) is not None]
        if seats:
            found.append(('sit_on', random.choice(seats)))
        if context not in SCENES:
            found.append(('snack', random.choice(SNACKS)))     # 2026-12-08: a break where she stands
        buttons = self._buttons()
        row = self._row(buttons)
        if row:
            found.append(('domino', row))
        wide = [b for b in buttons if b.width() >= 110 and self._seat_spot(b, point=FEET) is not None]
        if wide:
            found.append(('stomp', random.choice(wide)))
        random.shuffle(buttons)
        for button in buttons[:4]:
            name = random.choice(ONE_BUTTON)
            if name == 'lift' and (button.width() > 170 or self._lift_spot(button) is None):
                name = 'flick'
            if name != 'lift' and self._side_spot(button, PAW_FRONT) is None:
                continue
            found.append((name, button))
        return found

    def pick(self):
        context = self.context()
        if context == LOADING:
            return None                    # 2026-12-03: she stays where she is while a project loads
        nest = self.chat.nest
        if nest.open and time.monotonic() >= nest.tired_at:
            return ('to_bed', True)
        if context == 'editor':
            # 2026-12-01 (user: in the studio she nearly always slept): many quiet things to do, nap rarer.
            return self.editor_pick()
        mischief = self._mischief()
        if mischief is not None:
            return mischief
        found = [item for item in self.candidates() if not self._under_column(item[1])]
        if context in ('home', 'workshop', 'hub') and time.monotonic() - self.puck.placed_at > PLACED_QUIET_S:
            if not found or random.random() < WANDER_SHARE:
                spot = self._wander_spot()
                if spot is not None:
                    return ('wander', spot)
        fresh = [item for item in found if item[0] != self.last] or found
        if not fresh:
            return None
        here = self.puck.pos

        def weight(item):
            target = item[1]
            widget = target[0] if isinstance(target, list) else target
            try:
                rect = self._rect(widget)
            except (RuntimeError, AttributeError, TypeError):     # no widget to go to ('snack')
                return 1.0
            return 1.0 / (1.0 + math.hypot(rect.center().x() - here.x(), rect.center().y() - here.y()) / 600)
        return random.choices(fresh, weights=[weight(item) for item in fresh])[0]

    def _under_column(self, target) -> bool:
        parts = target if isinstance(target, (list, tuple)) else (target,)
        return any(isinstance(part, QWidget) and self.chat.nest.hides(part) for part in parts)

    def start(self, name: str, target) -> bool:
        """Begin the errand ``name`` on ``target`` now (False when she cannot)."""
        puck = self.puck
        if puck is None or puck.docked or self._gen is not None:
            return False
        maker = getattr(self, '_' + name, None)
        if maker is None:
            return False
        self.name = self.last = name
        self.home = QPointF(puck.pos)
        self._gen = maker(target)
        self._run_frames()
        self._advance(self.clock())
        return True

    # ------------------------------------------------------------ small pieces the errands share
    def _face(self, mirrored: bool) -> int:
        self.mascot.mirrored = bool(mirrored)
        return -1 if mirrored else 1

    def _focus(self, value):
        life = self.mascot.life
        if life is not None:
            life.focus = value

    def _look_at(self, point: QPointF):
        """Her eyes on ``point`` (window coordinates). Her gaze is drawn inside the mirror, so it is
        turned round when she faces left."""
        puck, mascot = self.puck, self.mascot
        head = puck.window_point((458.0, 330.0))
        reach = max(40.0, mascot.mascot_height * .8)
        x = max(-1.0, min(1.0, (point.x() - head.x()) / reach))
        y = max(-.6, min(.6, (point.y() - head.y()) / reach))
        self._focus((-x if mascot.mirrored else x, y))

    @staticmethod
    def _contact(paw):
        from ..design.bunny_props import paw_point
        return paw_point(PAW_FRONT, 'right', paw)

    def _paw_point(self, paw) -> QPointF:
        return self.puck.window_point(self._contact(paw))

    def _knocks(self, widget, count: int, side: int):
        from ..design.bunny_moves import KNOCK_HIT, KNOCK_PAW, KNOCK_S
        self.mascot.play('knock')

        def knock(_index):
            now = self.clock()
            self.fx.kick(widget, pivot=(.5, 1.0), angle=46 * side, x=40 * side)
            self.fx.shake(widget, .18, now, px=1.2, degrees=1.5)
            self._sfx('knock')
            self._overlay().burst('tap', self._paw_point(KNOCK_PAW), now, .3, direction=0.0 if side > 0 else math.pi)
        yield Beats(count, KNOCK_S, KNOCK_HIT, knock)
        self.mascot.stop_move('knock')

    def _approach(self, widget, contact):
        """Hop to ``widget``'s side with her paw at ``contact``; returns the side (+1: it is on her right)."""
        place = self._side_spot(widget, contact)
        if place is None:
            return 0
        spot, mirrored = place
        yield Hop(self, spot)
        return self._face(mirrored)

    def _cleanup(self, *widgets, moves=(), prop=True):
        for widget in widgets:
            if widget is not None:
                self.fx.release(widget)
        for move in moves:
            self.mascot.stop_move(move)
        if prop:
            self.mascot.put_away()
        self._focus(None)
        self.mascot.unstick('zzz')

    # ------------------------------------------------------------ 1. mend the gear
    def _fix_gear(self, button):
        from ..design.bunny_moves import STRIKE_HIT, STRIKE_S
        mascot = self.mascot
        place = self._wrench_spot(button)
        if place is None:
            return
        spot, mirrored = place
        gear = QPointF(icon_centre(button, self.window))
        self._line(self._from_pool('fix_gear_start'))
        try:
            yield Hop(self, spot)
            side = self._face(mirrored)
            now = self.clock()
            mascot.act('wonder')                       # head tilted at it ...
            self.fx.shake(button, 1.0, now, px=1.8, degrees=4.5)
            self.fx.hold(button, pivot=(.5, 1.0), angle=-6 * side, y=1)   # ... it rattles and hangs crooked
            self._focus((.9 * side, -.1))
            yield 1.2
            self._line(self._from_pool('fix_gear_loose'))
            mascot.hop()
            mascot.hold('wrench')                      # out comes her wrench
            yield .45
            mascot.play('strike')

            def hit(index):
                now = self.clock()
                self._overlay().burst('spark', gear, now, .38, direction=math.pi / 2 * index)
                self._sfx('clank', pitch=1.0 + .05 * (index % 2))
                self.fx.kick(button, pivot=(.5, 1.0), angle=(-80 if index % 2 else 80) * side, y=70, squash=2.6)
                self.fx.spin(button, 300 * side)
                if index == 3:
                    self.fx.release(button)            # the last blow sets it straight
            yield Beats(4, STRIKE_S, STRIKE_HIT, hit)
            mascot.stop_move('strike')
            mascot.put_away('wrench')
            self._focus(None)
            self._overlay().burst('sparkle', QPointF(self._rect(button).center()), self.clock(), 1.0, size=1.3)
            yield .3
            mascot.play('wipe_brow')
            mascot.stick('sweat')
            ready = bool(getattr(self.chat, 'ready', True))
            self._line(self._from_pool('fix_gear_done')
                       if ready or button is not getattr(self.window, 'ai_settings_button', None)
                       else self._from_pool('fix_gear_need_key'))
            yield 1.3
        finally:
            self._cleanup(button, moves=('strike', 'wipe_brow'))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 2. borrow the term library's book
    def _read_book(self, button):
        from ..design.bunny_moves import KNOCK_PAW
        mascot = self.mascot
        taken = False
        self._line(self._from_pool('read_book_start'))
        try:
            side = yield from self._approach(button, self._contact(KNOCK_PAW))
            if not side:
                return
            yield from self._knocks(button, 2, side)
            self._line(self._from_pool('read_book_borrow'))
            yield .2
            icon = self.fx.take_icon(button)
            taken = True
            if icon.isNull():                       # a button of words only: the book comes out of them
                from ..design.themed_icons import themed_icon
                icon = themed_icon('fa5s.book', 'accent')
            start = QPointF(icon_centre(button, self.window))
            pixmap = icon.pixmap(button.iconSize(), button.devicePixelRatioF())
            self.fx.kick(button, pivot=(.5, 1.0), y=-150, squash=-2.2)     # it pops the book out
            self._overlay().fly(pixmap, start, self.puck.window_point(BOOK_AT), self.clock(), self._s(.55),
                                lift=58, grow=2.4, spin=360 * side)
            yield .55
            mascot.hold('book')
            mascot.play('read')
            self._focus((0.0, .75))
            yield 2.4
            self._focus((.85 * side, .1))             # a look at where it came from
            yield .7
            self._focus((0.0, .75))
            yield 1.8
            self._line(self._from_pool('read_book_learned'))
            yield .6
            mascot.stop_move('read')
            mascot.put_away('book')
            self._focus(None)
            self._overlay().fly(pixmap, self.puck.window_point(BOOK_AT), start, self.clock(), self._s(.5),
                                lift=70, grow=2.0, spin=-360 * side)
            yield .5
            self.fx.give_icon(button)
            taken = False
            self.fx.kick(button, pivot=(.5, 1.0), angle=-70 * side, y=90, squash=2.8)   # caught it
            self._line(self._from_pool('read_book_return'))
            mascot.act('yes')
            yield .9
        finally:
            if taken:
                self.fx.give_icon(button)
            self._cleanup(button, moves=('read', 'knock'))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 3. push it over (it springs back)
    def _push(self, widget):
        from ..design.bunny_moves import PUSH_PAW
        mascot = self.mascot
        try:
            side = yield from self._approach(widget, self._contact(PUSH_PAW))
            if not side:
                return
            mascot.play('heave')
            self._line(self._from_pool('push_try'))
            now = self.clock()
            self.fx.hold(widget, pivot=(1.0 if side > 0 else 0.0, 1.0), angle=9 * side, x=7 * side)
            self.fx.shake(widget, 1.7, now, px=.9, degrees=1.2)
            yield 1.8
            mascot.stop_move('heave')
            self.fx.release(widget)
            self.fx.kick(widget, angle=-110 * side, x=-90 * side)            # it springs back at her
            mascot.play('tumble')
            here = self.puck.pos
            yield Hop(self, QPointF(here.x() - 40 * side, here.y()), trot=False, face=False, height=16, hops=1)
            self._line(self._from_pool('push_tumble'))
            yield 1.0
        finally:
            self._cleanup(widget, moves=('heave', 'tumble'))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 4. tug at it (it snaps away)
    def _tug(self, widget):
        from ..design.bunny_moves import PULL_PAW
        mascot = self.mascot
        try:
            side = yield from self._approach(widget, self._contact(PULL_PAW))
            if not side:
                return
            mascot.play('pull')
            self._line(self._from_pool('tug_try'))
            now = self.clock()
            self.fx.hold(widget, pivot=(1.0 if side > 0 else 0.0, .5), angle=-4 * side, x=-12 * side)
            self.fx.shake(widget, 1.5, now, px=1.0, degrees=1.0)
            yield 1.6
            mascot.stop_move('pull')
            self.fx.release(widget)
            self.fx.kick(widget, x=170 * side, angle=70 * side)              # it snaps back
            mascot.play('tumble')
            here = self.puck.pos
            yield Leap(self, QPointF(here.x() - 60 * side, here.y()), height=22, crouch=.02, face=False)
            self._line(self._from_pool('tug_tumble'))
            yield 1.0
        finally:
            self._cleanup(widget, moves=('pull', 'tumble'))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 5. stomp on it like a trampoline
    def _stomp(self, widget):
        mascot = self.mascot
        top = self._seat_spot(widget, point=FEET)
        if top is None:
            return

        def landed(power):
            def hit():
                self.fx.kick(widget, pivot=(.5, 1.0), squash=3.2 * power, y=70 * power,
                             angle=random.choice((-1, 1)) * 30 * power)
                self.fx.hold(widget, pivot=(.5, 1.0), squash=.07, y=2)
            return hit
        try:
            here = self.puck.pos
            if math.hypot(top.x() - here.x(), top.y() - here.y()) > 260:
                yield Hop(self, QPointF(top.x() - 90, top.y() + 40))
            yield Leap(self, top, on_land=landed(1.0))
            self._line(self._from_pool('stomp'))
            for power in (.8, 1.0):
                yield Leap(self, top, height=30, crouch=.1, on_land=landed(power), face=False)
            mascot.stick('sparkle')
            yield Leap(self, top, height=120, crouch=.18, on_land=landed(1.4), face=False)
            yield .3
            self.fx.release(widget)
            yield Leap(self, self.home, height=50)
        finally:
            self._cleanup(widget, prop=False)
        yield .4

    # ------------------------------------------------------------ 6. knock knock
    def _knock(self, widget):
        from ..design.bunny_moves import KNOCK_PAW
        mascot = self.mascot
        try:
            side = yield from self._approach(widget, self._contact(KNOCK_PAW))
            if not side:
                return
            yield from self._knocks(widget, 3, side)
            self._line(self._from_pool('knock_ask'))
            mascot.act('wonder')
            yield 1.1
            now = self.clock()
            self.fx.shake(widget, .7, now, px=3.2, degrees=6, pivot=(.5, .5))   # it answers!
            self.fx.kick(widget, pivot=(.5, .5), y=-90)
            mascot.act('startled')
            here = self.puck.pos
            yield Hop(self, QPointF(here.x() - 34 * side, here.y()), trot=False, face=False, height=30, hops=1)
            self._line(self._from_pool('knock_moved'))
            yield 1.0
        finally:
            self._cleanup(widget, moves=('knock',))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 7. flick it round
    def _flick(self, button):
        mascot = self.mascot
        try:
            side = yield from self._approach(button, PAW_FRONT)
            if not side:
                return
            mascot.play('flick')
            yield .2
            self.fx.kick(button, pivot=(.5, .5), angle=560 * side)
            if button.property('_themed_icon'):
                self.fx.spin(button, 600 * side)
            self._overlay().burst('tap', self._paw_point((60.0, -36.0, -20.0, 1.2)), self.clock(), .3,
                                  direction=0.0 if side > 0 else math.pi)
            yield .5
            mascot.act('smirk')
            self._line(self._from_pool('flick'))
            yield 1.3
        finally:
            self._cleanup(button, moves=('flick',))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 8. tickle it
    def _tickle(self, button):
        mascot = self.mascot
        try:
            side = yield from self._approach(button, PAW_FRONT)
            if not side:
                return
            mascot.play('tickle')
            now = self.clock()
            self.fx.shake(button, 1.9, now, px=2.6, degrees=7.5, pivot=(.5, .5))
            self._overlay().burst('hearts', QPointF(self._rect(button).center()), now, 1.2)
            yield .6
            self._line(self._from_pool('tickle'))
            yield 1.3
            mascot.stop_move('tickle')
            mascot.act('excited')
            yield 1.0
        finally:
            self._cleanup(button, moves=('tickle',))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 9. polish it
    def _polish(self, button):
        from ..design.bunny_moves import POLISH_S
        mascot = self.mascot
        try:
            side = yield from self._approach(button, PAW_FRONT)
            if not side:
                return
            mascot.hold('cloth')
            yield .3
            mascot.play('polish')
            self._line(self._from_pool('polish_wipe'))

            def wipe(index):
                self.fx.kick(button, pivot=(.5, 1.0), angle=(26 if index % 2 else -26), x=(20 if index % 2 else -20))
                self._sfx('wipe', pitch=1.0 if index % 2 else 1.08)
            yield Beats(4, POLISH_S, .5, wipe)
            mascot.stop_move('polish')
            mascot.put_away('cloth')
            self._overlay().burst('sparkle', QPointF(self._rect(button).center()), self.clock(), 1.1, size=1.3)
            self._line(self._from_pool('polish_shine'))
            mascot.act('bloom')
            yield 1.4
        finally:
            self._cleanup(button, moves=('polish',))
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 10. dominoes
    def _domino(self, row):
        from ..design.bunny_moves import PUSH_PAW
        mascot = self.mascot
        if len(row) < 3:
            return
        first, last = row[0], row[-1]
        try:
            contact = self._contact(PUSH_PAW)
            left = self.puck.spot_for(contact, QPointF(self._rect(first).left() + 2, self._rect(first).center().y()))
            right = self.puck.spot_for(contact, QPointF(self._rect(last).right() - 2, self._rect(last).center().y()),
                                       mirrored=True)
            if self._fits(left):
                spot, mirrored, line = left, False, row
            elif self._fits(right):
                spot, mirrored, line = right, True, list(reversed(row))
            else:
                return
            yield Hop(self, spot)
            side = self._face(mirrored)
            mascot.play('heave')
            yield .45

            def fall(index):
                self.fx.kick(line[index], pivot=(1.0 if side > 0 else 0.0, 1.0), angle=250 * side)
                self._sfx('knock', pitch=1.0 + .07 * index)     # each one falls a little higher
            yield Beats(len(line), .13, 0.0, fall)
            mascot.stop_move('heave')
            mascot.act('cheer')
            self._line(self._from_pool('domino'))
            yield 1.4
        finally:
            for button in row:
                self.fx.release(button)
            self._cleanup(moves=('heave',), prop=False)
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 11. lift it over her head
    def _lift_spot(self, button):
        rect = self._rect(button)
        spot = self.puck.spot_for(LIFT_TOP, QPointF(rect.center().x(), rect.bottom() + 4))
        return spot if self._fits(spot) else None

    def _lift(self, button):
        mascot = self.mascot
        spot = self._lift_spot(button)
        if spot is None:
            return
        try:
            yield Hop(self, spot)
            self._face(False)
            mascot.play('lift')
            now = self.clock()
            self.fx.hold(button, pivot=(.5, 1.0), y=-24, angle=3)
            self.fx.shake(button, 1.8, now, px=1.6, degrees=2.4)
            self._line(self._from_pool('lift'))
            yield 1.9
            mascot.stop_move('lift')
            self.fx.release(button)
            self.fx.kick(button, pivot=(.5, 1.0), y=320, squash=3.0)          # down it comes
            self.fx.shake(button, .3, self.clock(), px=2.0, degrees=2)
            mascot.play('wipe_brow')
            mascot.stick('sweat')
            yield 1.3
        finally:
            self._cleanup(button, moves=('lift', 'wipe_brow'), prop=False)
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 12. blow the dust off
    def _blow(self, button):
        mascot = self.mascot
        try:
            side = yield from self._approach(button, PAW_FRONT)
            if not side:
                return
            mascot.play('blow')
            yield .75
            now = self.clock()
            rect = self._rect(button)
            self._overlay().burst('dust', QPointF(rect.center()), now, .9, direction=0.0 if side > 0 else math.pi)
            self.fx.shake(button, .5, now, px=1.4, degrees=2.6)
            self.fx.kick(button, pivot=(.5, 1.0), angle=30 * side)
            yield .7
            self._line(self._from_pool('blow'))
            yield 1.0
        finally:
            self._cleanup(button, moves=('blow',), prop=False)
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 13. lean on it and doze off
    def _lean_nap(self, widget):
        mascot = self.mascot
        try:
            side = yield from self._approach(widget, PAW_FRONT)
            if not side:
                return
            mascot.play('lean_nap')
            self.fx.hold(widget, pivot=(1.0 if side > 0 else 0.0, 1.0), angle=3.5 * side, x=2.5 * side)
            mascot.stick('zzz')
            yield 3.6
            mascot.unstick('zzz')
            mascot.stop_move('lean_nap')
            self.fx.release(widget)
            self.fx.kick(widget, angle=-60 * side)
            mascot.act('startled')
            self._line(self._from_pool('lean_nap'))
            yield 1.2
        finally:
            self._cleanup(widget, moves=('lean_nap',), prop=False)
        yield Hop(self, self.home)

    # ------------------------------------------------------------ 14. sit on it
    def _sit_on(self, target):
        mascot = self.mascot
        widget, x = target if isinstance(target, tuple) else (target, None)
        spot = self._seat_spot(widget, x)
        if spot is None:
            return
        self._line(self._from_pool('sit_on'))
        side = random.choice((-1, 1))

        def sat():
            self.fx.kick(widget, pivot=(.5, 1.0), squash=2.8, y=60, angle=20 * side)
            self.fx.hold(widget, pivot=(.5, 1.0), y=2, angle=1.6 * side, squash=.04)
        try:
            here = self.puck.pos
            if math.hypot(spot.x() - here.x(), spot.y() - here.y()) > 260:
                yield Hop(self, QPointF(spot.x() - 80 * side, spot.y() + 50))
            yield Leap(self, spot, height=40, on_land=sat)
            self._face(side < 0)
            mascot.play('sit')
            self._focus((random.choice((-.7, .7)), .35))
            yield 2.4
            self._focus(None)
            mascot.stick(random.choice(('notes', 'sparkle', 'flower')))
            yield 2.0
            if random.random() < .5:
                mascot.stop_move('sit')
                kind = random.choice(('yawn', 'stretch', 'hmm'))
                mascot.play('yawn') if kind == 'yawn' else mascot.act(kind)
                yield 1.8
                mascot.play('sit')
                yield 1.0
            mascot.stop_move('sit')
            yield Leap(self, self.home, height=46)
            self.fx.release(widget)
            self.fx.kick(widget, pivot=(.5, 1.0), y=-60, squash=-1.5)
        finally:
            self._cleanup(widget, moves=('sit',), prop=False)
        yield .4

    # ------------------------------------------------------------ 16. hop from card to card
    def _card_hop(self, cards):
        mascot = self.mascot
        here = self.puck.pos
        chain, left = [], list(cards)
        point = QPointF(here)
        for _ in range(min(len(left), random.choice((3, 4)))):
            card = min(left, key=lambda c: math.hypot(self._rect(c).center().x() - point.x(),
                                                      self._rect(c).center().y() - point.y()) + random.uniform(0, 80))
            left.remove(card)
            chain.append(card)
            point = QPointF(self._rect(card).center())
        standing = []

        def landed(card):
            def done():
                side = random.choice((-1, 1))
                self.fx.kick(card, pivot=(.5, 1.0), squash=2.2, y=50, angle=14 * side)
                self.fx.hold(card, pivot=(.5, 1.0), y=2, squash=.025)
                standing.append(card)
            return done
        self._line(self._from_pool('card_hop_start'))
        index = 0
        try:
            for index, card in enumerate(chain):
                spot = self._seat_spot(card, point=FEET)
                if spot is None:
                    continue
                yield Leap(self, spot, height=46 if index else 56, on_land=landed(card))
                for previous in standing[:-1]:
                    self.fx.release(previous)
                    self.fx.kick(previous, pivot=(.5, 1.0), y=-50, squash=-1.2)
                del standing[:-1]
                if random.random() < .5:
                    mascot.act(random.choice(('wonder', 'hmm', 'yes')))
                yield random.uniform(.5, 1.0)
            if index >= 2:
                self._line(self._from_pool('card_hop_end'))
            yield Leap(self, self.home, height=50)
        finally:
            for card in standing:
                self.fx.release(card)
            self._cleanup(prop=False)
        yield .3

    # ------------------------------------------------------------ 17. a model card under her magnifier
    def _inspect(self, card):
        mascot = self.mascot
        try:
            side = yield from self._approach(card, PAW_FRONT)
            if not side:
                return
            mascot.play('peer')                        # 2026-12-08: a real magnifier in her paw
            mascot.hold('magnifier')
            self._focus((.85 * side, .1))
            now = self.clock()
            self.fx.shake(card, 1.2, now, px=.8, degrees=.8)
            yield 2.2
            mascot.stop_move('peer')
            mascot.put_away('magnifier')
            self._focus(None)
            self.fx.kick(card, pivot=(.5, 1.0), angle=20 * side)
            mascot.act(random.choice(('idea', 'excited', 'hmm')))
            self._line(self._from_pool('inspect'))
            yield 1.4
        finally:
            self._cleanup(card, moves=('peer',))
        yield Hop(self, self.home)

    def _snack(self, kind):
        """2026-12-08 (user: 「可以給她新增更多道具讓她不止讀書和扳手修理」): a break where she stands — a
        carrot nibbled down bite by bite (``kind`` 'carrot'), or a cup of hot tea ('tea')."""
        from ..design.bunny_moves import SIP_S
        from ..design.bunny_props import CARROT_BITE_S, CARROT_BITES
        mascot = self.mascot
        tea = kind == 'tea'
        move, prop = ('sip', 'teacup') if tea else ('nibble', 'carrot')
        try:
            mascot.stop_move()
            mascot.play(move)
            mascot.hold(prop)
            yield SIP_S - .1 if tea else CARROT_BITE_S * 2
            if random.random() < .75:
                self._line(self._from_pool('snack_tea' if tea else 'snack_carrot'))
            yield SIP_S if tea else CARROT_BITE_S * (CARROT_BITES - 2) + .7
            mascot.stop_move(move)
            mascot.put_away(prop)
            mascot.act(random.choice(('yes', 'bloom')))
            yield .9
        finally:
            self._cleanup(moves=(move,))

    # ------------------------------------------------------------ studio editor: smaller, in the corners
    def _resize(self, height):
        mascot, puck = self.mascot, self.puck
        self._prepare_height(height)
        waited = 0.0
        while not self._height_ready(height) and waited < 1.5:
            yield .05
            waited += .05
        if mascot.current_move:
            mascot.stop_move()                     # a fidget under way would be scaled along
        yield Resize(self, height)
        self.home = QPointF(puck.pos)

    def _source_controls(self):
        """The open source monitor (its picture, desk and close button): like the main picture, a
        place she does not pick to sit. 2026-12-08 (user: the source preview hid her): she used to be
        masked out wherever she overlapped its controls, which read as the panel covering her; she is
        now drawn whole above it, as above the main video, and only her spots keep clear of it."""
        monitor = getattr(self._studio(), 'source_monitor', None)
        return [widget for widget in getattr(monitor, 'bunny_exclusion_widgets', ()) if _visible(widget)]

    def eventFilter(self, watched, event):
        kind = event.type()
        if self._closed:
            return False
        if (watched is self.window or watched is self._guarded_library) and kind in (
                QEvent.Type.WindowActivate, QEvent.Type.WindowDeactivate, QEvent.Type.WindowStateChange,
                QEvent.Type.Show, QEvent.Type.Hide):
            QTimer.singleShot(0, self, self._sync_activity)
        return False

    def _editor_blockers(self) -> list:
        """The timeline, the picture and the subtitle editor: never cover these."""
        studio = self._studio()
        rects = []
        rects.extend(self._rect(widget).adjusted(-7, -9, 7, 9) for widget in self._source_controls())
        for name in ('timeline', 'video_overlay_host', 'cue_editor', 'subtitle_edit_dock', 'review_summary_strip'):
            widget = getattr(studio, name, None) if studio is not None else None
            if _visible(widget):
                rects.append(self._rect(widget))
        return rects

    def _drawn(self, spot: QPointF) -> QRect:
        mascot = self.mascot
        rect = mascot.drawn_rect().translated(-round(mascot.room.x()), -round(mascot.room.y()))
        return rect.translated(spot.toPoint())

    def _controls_in(self, panel) -> list:
        """Buttons, tabs, fields and lists of ``panel`` she must not sit on (window rects)."""
        from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QLineEdit, QSlider, QTabBar
        rects = []
        for widget in panel.findChildren(QWidget):
            if isinstance(widget, (QAbstractButton, QTabBar, QLineEdit, QComboBox, QAbstractSpinBox, QSlider)):
                try:
                    if widget.isVisible() and widget.width() > 4 and not widget.visibleRegion().isEmpty():
                        rects.append(self._rect(widget))
                except RuntimeError:
                    continue
        return rects

    def _safe_spots(self) -> list:
        """Places along the bottom and top of the subtitle list and the tool panel that cover neither the
        timeline, the picture, the subtitle editor nor any button, tab or field of those panels."""
        studio = self._studio()
        if studio is None:
            return []
        mascot = self.mascot
        drawn_w = mascot.docked_size().width() - 2 * mascot.pad_x
        from PySide6.QtGui import QRegion
        hard = [r.adjusted(2, 2, -2, -2) for r in self._editor_blockers()]
        limits = self.puck.limits().adjusted(-1, -1, 1, 1)
        local_body = self._drawn(QPointF()).adjusted(4, 6, -4, -2)
        panels = []
        for name in ('cue_list_panel', 'context_panel'):
            panel = getattr(studio, name, None)
            if not _visible(panel):
                continue
            rect = self._rect(panel)
            blocked = QRegion()
            irregular = []
            # Obstacles and the drawn body stay fixed during this one query.
            # QRegion checks their union without re-creating every rectangle
            # for every possible perch. Preserve QRect's narrow-edge behaviour.
            for obstacle in [*hard, *(r.adjusted(2, 2, -2, -2) for r in self._controls_in(panel))]:
                if obstacle.isValid():
                    blocked |= QRegion(obstacle)
                else:
                    irregular.append(obstacle)
            # Low along the bottom first (asleep at the bottom of the list), then tucked in at the top.
            x = rect.left() + drawn_w * .55
            xs = []
            while x <= rect.right() - drawn_w * .55:
                xs.append(x)
                x += 22
            panels.append((rect, blocked, irregular, xs))
        spread = []
        # This is the previous stable sort order: rank first, then panel,
        # then x. Once eight separated seats are found, later rows cannot win.
        for rank in range(12):
            for rect, blocked, irregular, xs in panels:
                if rank < 7:
                    point, y = FEET, rect.bottom() - 4 - 20 * rank
                else:
                    point, y = RING, rect.top() + 34 + 20 * (rank-7)
                for x in xs:
                    spot = self.puck.spot_for(point, QPointF(x, y))
                    if not limits.contains(spot):
                        continue
                    body = local_body.translated(spot.toPoint())
                    if not rect.contains(body.center()):
                        continue
                    if blocked.intersects(body) or any(body.intersects(r) for r in irregular):
                        continue
                    if all(math.hypot(spot.x()-other.x(),spot.y()-other.y()) > 70 for other in spread):
                        spread.append(spot)
                        if len(spread) == 8:
                            return spread
        return spread

    def _safe_here(self) -> bool:
        studio = self._studio()
        soft = []
        for name in ('cue_list_panel', 'context_panel'):
            panel = getattr(studio, name, None) if studio is not None else None
            if _visible(panel):
                soft += self._controls_in(panel)
        body = self._drawn(self.puck.pos).adjusted(4, 6, -4, -2)
        return not any(body.intersects(rect.adjusted(2, 2, -2, -2)) for rect in self._editor_blockers() + soft)

    def _nap(self, spot):
        mascot = self.mascot
        try:
            if math.hypot(spot.x() - self.puck.pos.x(), spot.y() - self.puck.pos.y()) > 3:
                yield Hop(self, spot)
            self._face(random.random() < .5)
            mascot.play('curl_nap')
            mascot.stick('zzz')
            self.home = QPointF(self.puck.pos)
            yield random.uniform(*NAP_S)
            mascot.unstick('zzz')
            mascot.stop_move('curl_nap')
            mascot.act('stretch')
            yield 1.6
        finally:
            mascot.unstick('zzz')
            mascot.stop_move('curl_nap')
        self.home = QPointF(self.puck.pos)

    # ------------------------------------------------------------ round 4: fidgets and the pointer
    FIDGETS = ('tilt', 'ears_up', 'one_ear', 'brow_raise', 'nod', 'ear_flap', 'stretch', 'glint')

    def _fidget(self, may_step: bool = True):
        """Something small while she waits: a move of her own, a hop, a glance, or a step or two."""
        mascot, puck = self.mascot, self.puck
        roll = random.random()
        if may_step and random.random() < BELLY_IDLE_CHANCE and self._belly_allowed():
            self.start('belly_up', False)              # 2026-12-08: now and then she flops on her back
            return
        if may_step and roll < .3:
            here = puck.pos
            side = random.choice((-1, 1))
            spot = QPointF(here.x() + side * random.uniform(40, 90), here.y())
            if self._fits(spot):
                self.start('stroll_step', spot)
                return
        if roll < .55:
            mascot.play(random.choice(self.FIDGETS))
        elif roll < .75:
            mascot.hop()
            if random.random() < .4:
                mascot.stick(random.choice(('notes', 'sparkle', 'heart')))
        else:
            life = mascot.life
            if life is not None:                       # a look somewhere and back
                life.gaze_target = (random.uniform(-1, 1), random.uniform(-.6, .4))
                life.next_glance = life.now + 1.4
            mascot.ear_bias = random.choice((-18.0, 18.0))

    def _stroll_step(self, spot):
        yield Hop(self, spot)
        self.home = QPointF(self.puck.pos)

    def _watchable(self) -> bool:
        """Folded, resting and free enough to go for the pointer (a fidget move may be cut short)."""
        return (not self.busy() and self._free(allow_fidget=True)
                and self.context() not in ('editor', LOADING))

    def _head_zone(self):
        mascot, puck = self.mascot, self.puck
        top = puck.window_point((458.0, 90.0))
        face = puck.window_point((458.0, 520.0))
        half = (mascot.docked_size().width() - 2 * mascot.pad_x) * .7
        return QRectF(top.x() - half, top.y() - 150, 2 * half, face.y() - top.y() + 150)

    def _watch(self):
        now = time.monotonic()
        point = self._cursor_point()
        back = self._returned(point, now)
        if not self._watchable() or self.chat.nest.holds(point):    # (over the column the pointer is the user's)
            self._cursor = None
            self._hover = None
            self._rest_at = None
            self._dawdle = None
            self._trail.clear()
            self._sniff_rest = None
            if self._following:
                self._following = False
                self._focus(None)
            return
        if back and self.start('welcome', point):
            return
        speed = 0.0
        if self._cursor is not None and now > self._cursor[1]:
            last, then = self._cursor
            speed = math.hypot(point.x() - last.x(), point.y() - last.y()) / (now - then)
        self._cursor = (point, now)
        self._trail.add(point.x(), point.y(), now)
        if self._pointer_games(point, speed, now):
            return
        if speed > POUNCE_SPEED and self._head_zone().contains(point):
            if now - self.pounce_at > POUNCE_GAP_S and random.random() < POUNCE_CHANCE:
                self.pounce_at = now
                self.start('pounce', point)
                return
            if now - getattr(self, '_noticed_at', -1e9) > NOTICE_GAP_S:
                self._noticed_at = now          # most passes she only notices it
                if not self.mascot.current_move:
                    self.mascot.play(random.choice(('ears_up', 'ears_up', 'tilt')))
        button = self._button_under(point)
        if button is None:
            self._hover = None
            if not self._dawdling_pointer(point, speed, now):
                self._resting_pointer(point, speed, now)
            return
        self._rest_at = None
        self._dawdle = None
        if self._hover is None or self._hover[0] is not button:
            self._hover = (button, now)
            return
        if now - self._hover[1] >= SWAT_HOVER_S and now - self.swat_at > SWAT_GAP_S and self._reachable(point):
            self._hover = (button, now + 3600)  # this rest on it is decided: once
            if random.random() < SWAT_CHANCE:
                self.swat_at = self.pounce_at = now
                self._hover = None
                self.start(*self._sneak_choice(point))

    def _returned(self, point: QPointF, now: float) -> bool:
        """2026-12-11: the pointer is back in the window after WELCOME_AWAY_S away (out of the window, or
        the app behind another one — her watch only runs while it is in front)."""
        try:
            inside = self.window.rect().contains(point.toPoint())
        except RuntimeError:
            return False
        if not inside:
            return False
        away, self._present_at = now - self._present_at, now
        return away >= WELCOME_AWAY_S and now - self.welcome_at >= WELCOME_GAP_S

    def _pointer_games(self, point: QPointF, speed: float, now: float) -> bool:
        """2026-12-11 (user: more ways to play with the pointer): it goes round and round her — dizzy (her
        eyes follow it from half a turn); it wiggles to and fro near her like a cat toy — she pounces; it
        creeps up to her face — shy; it rests at her nose — she sniffs it. Not while the user clicks,
        types or holds a button. True when she set off."""
        if (now - self.input_at < INPUT_QUIET_S or QApplication.mouseButtons() != Qt.MouseButton.NoButton
                or now - self.game_at < GAME_GAP_S):
            return False
        h = float(self.mascot.mascot_height)
        middle = QPointF(self._drawn(self.puck.pos).center())
        turned = self._trail.circled(middle.x(), middle.y(), CIRCLE_RING[0] * h, CIRCLE_RING[1] * h, CIRCLE_S)
        if turned >= CIRCLE_TURNS * 2 * math.pi:
            return self._game('dizzy_circle', point, now)
        if turned >= math.pi:
            self._following = True
            self._look_at(point)
        elif self._following:
            self._following = False
            self._focus(None)
        near = math.hypot(point.x() - middle.x(), point.y() - middle.y()) <= POUNCE_REACH
        if (near and now - self.pounce_at > POUNCE_GAP_S * .5 and not self._over_video(point)
                and self._trail.wiggles(TOY_S, TOY_SPEED, TOY_SWING) >= TOY_TURNS):
            self.pounce_at = now
            return self._game('pounce', point, now)
        nose = self.puck.window_point(NOSE)
        if (self._trail.creeping(nose.x(), nose.y(), SHY_S, SHY_CLOSER * h, SHY_SPEED, SHY_WITHIN * h)
                and random.random() < SHY_CHANCE):
            return self._game('shy', point, now)
        if math.hypot(point.x() - nose.x(), point.y() - nose.y()) <= SNIFF_NEAR * h \
                and speed * WATCH_MS / 1000.0 <= NUZZLE_STILL_PX:
            if self._sniff_rest is None:
                self._sniff_rest = now
            elif now - self._sniff_rest >= SNIFF_HOVER_S:
                self._sniff_rest = None
                self._rest_at = (point, now + 3600)     # this rest is the sniff's, not a nuzzle's
                return self._game('sniff', point, now)
        else:
            self._sniff_rest = None
        return False

    def _game(self, name: str, point: QPointF, now: float) -> bool:
        self.game_at = now
        self._trail.clear()
        if self._following:
            self._following = False
            self._focus(None)
        return self.start(name, point)

    def _bat_zone(self, point: QPointF) -> bool:
        head = self.puck.window_point(HEAD_MIDDLE)
        return (math.hypot(point.x() - head.x(), point.y() - head.y()) <= BAT_REACH * self.mascot.mascot_height
                and not self.chat.nest.holds(point))

    def _dawdling_pointer(self, point: QPointF, speed: float, now: float) -> bool:
        """2026-12-08 (user: going for the pointer should be richer): the pointer moving about right by her
        head — not rushing past (a leap), not at rest (a nuzzle) — now and then she bats at it with a paw.
        True when she set off."""
        if speed > POUNCE_SPEED or not self._bat_zone(point):
            self._dawdle = None
            return False
        dawdle = getattr(self, '_dawdle', None)
        if dawdle is None:
            self._dawdle = (now, 0.0)
            return False
        since, moved = dawdle
        moved += speed * WATCH_MS / 1000.0
        self._dawdle = (since, moved)
        if now - since < BAT_HOVER_S or moved < BAT_MOVED_PX:
            return False
        self._dawdle = (now + 3600, 0.0)       # this visit is decided: once
        if (now - self.input_at < INPUT_QUIET_S or now - getattr(self, 'bat_at', -1e9) < BAT_GAP_S
                or QApplication.mouseButtons() != Qt.MouseButton.NoButton or self._over_video(point)
                or random.random() >= BAT_CHANCE):
            return False
        self.bat_at = now
        return self.start('bat', point)

    def _resting_pointer(self, point: QPointF, speed: float, now: float):
        """2026-12-08: the pointer resting near her (off the buttons) — now and then she creeps up and
        nuzzles it. Not while the user clicks, types or holds a button, and not on a video or a dialog
        (``_watchable`` / ``_free``)."""
        rest = getattr(self, '_rest_at', None)
        if rest is None or speed * WATCH_MS / 1000.0 > NUZZLE_STILL_PX \
                or math.hypot(point.x() - rest[0].x(), point.y() - rest[0].y()) > NUZZLE_STILL_PX * 2:
            self._rest_at = (point, now)
            return
        if now - rest[1] < NUZZLE_HOVER_S:
            return
        self._rest_at = (point, now + 3600)    # this rest is decided: once
        if (now - self.input_at < INPUT_QUIET_S or now - getattr(self, 'nuzzle_at', -1e9) < NUZZLE_GAP_S
                or QApplication.mouseButtons() != Qt.MouseButton.NoButton or not self.window.rect().contains(point.toPoint())):
            return
        head = self.puck.window_point(HEAD_RUB)
        if math.hypot(point.x() - head.x(), point.y() - head.y()) > NUZZLE_REACH or self._over_video(point):
            return
        if random.random() < NUZZLE_CHANCE and self._nuzzle_spot(point) is not None:
            self.nuzzle_at = now
            self.start('nuzzle', point)

    def _over_video(self, point: QPointF) -> bool:
        """The pointer on a playing picture (a video frame, the studio's preview): she leaves it alone."""
        try:
            widget = self.window.childAt(point.toPoint())
        except RuntimeError:
            return True
        while widget is not None and widget is not self.window:
            name = type(widget).__name__.lower()
            if 'video' in name or 'mpv' in name or 'player' in name or 'preview' in name:
                return True
            widget = widget.parentWidget()
        return False

    def _button_under(self, point: QPointF):
        try:
            widget = self.window.childAt(point.toPoint())
        except RuntimeError:
            return None
        while widget is not None and widget is not self.window:
            if isinstance(widget, QAbstractButton) and not self._ours(widget):
                return widget
            widget = widget.parentWidget()
        return None

    def _reachable(self, point: QPointF) -> bool:
        body = self._drawn(self.puck.pos)
        centre = QPointF(body.center())
        return math.hypot(point.x() - centre.x(), point.y() - centre.y()) <= SWAT_REACH and point.y() < body.bottom()

    def _cursor_point(self) -> QPointF:
        from PySide6.QtGui import QCursor
        return QPointF(self.window.mapFromGlobal(QCursor.pos()))

    def _pointer_lost(self, past=None) -> bool:
        """The pointer more than ``past`` px (POUNCE_LOST) beyond what she can leap, in the window or out of it."""
        point = self._cursor_point()
        centre = QPointF(self._drawn(self.puck.pos).center())
        past = POUNCE_LOST if past is None else past
        return self.chat.nest.holds(point) or math.hypot(point.x() - centre.x(), point.y() - centre.y()) > POUNCE_REACH + past

    def _pounce(self, target, again=False):
        """Leap for the pointer like a cat: in the air she keeps homing in on where it is now
        (2026-11-27, user: she used to jump to one fixed spot). Caught, she hangs on it for a few
        seconds, dangling as it moves, then lets go and drops; missed, she lands and sulks.

        2026-12-08 (user: going for the pointer should move in richer, more natural ways): she takes aim
        first — low, shimmying, her eyes on it — and lets it go if it has run far off meanwhile; a miss
        ends flat on the floor or on her feet (``_skid``), from where she may leap once more (``again``)."""
        mascot, puck = self.mascot, self.puck
        start = QPointF(puck.pos)
        button = self._button_under(QPointF(target))

        def aim():
            point = self._cursor_point()
            spot = puck.spot_for(LIFT_TOP, point, mirrored=mascot.mirrored)   # her paws, as she faces now
            dx, dy = spot.x() - start.x(), min(POUNCE_DROP, spot.y() - start.y())
            reach = math.hypot(dx, dy)
            if reach > POUNCE_REACH:
                dx, dy = dx * POUNCE_REACH / reach, dy * POUNCE_REACH / reach
            return QPointF(start.x() + dx, start.y() + dy)

        try:
            mascot.stop_move()
            mascot.stick('exclaim')
            first = aim()
            self._face(first.x() < start.x() - 4)
            if not again:
                mascot.play('wiggle')
                yield Watch(self, POUNCE_WIND_S)
                mascot.stop_move('wiggle')
                if self._pointer_lost():
                    mascot.play('tilt')
                    if random.random() < .7:
                        self._line(self._from_pool('pounce_lost'))
                    yield Watch(self, 1.3)
                    return
                self._face(aim().x() < start.x() - 4)
            mascot.play('catch')
            chase = Chase(self, aim, height=18, crouch=.12)
            yield chase
            paws = puck.window_point(LIFT_TOP)
            now_at = self._cursor_point()
            caught = (math.hypot(now_at.x() - paws.x(), now_at.y() - paws.y()) < CATCH_RADIUS
                      and not self.chat.nest.holds(now_at))
            if button is not None:
                self.fx.kick(button, pivot=(.5, 1.0), angle=random.choice((-1, 1)) * 110, y=-60, squash=1.6)
                self._overlay().burst('tap', QPointF(target), self.clock(), .3, direction=-math.pi / 2)
            if caught and self.window.rect().contains(now_at.toPoint()):
                self._overlay().burst('sparkle', paws, self.clock(), .7)
                self._line(self._from_pool('pounce_caught'))
                mascot.stop_move('catch')
                mascot.play('cling')
                yield Dangle(self, random.uniform(*DANGLE_S))
                return                         # let go: she drops, the puck lands her (after_landing)
            # 2026-12-01 (user: she pounced and came straight back, abrupt; a miss should leave her on
            # the floor, then a few words — mischief that failed): she drops where she is, falls flat,
            # lies there a moment, gets up, dusts off or rubs her head, and stays where she fell.
            if random.random() < SKID_SHARE:
                yield from self._skid(start, again)
            else:
                yield from self._flop(start)
        finally:
            for name in ('wiggle', 'catch', 'cling', 'search'):
                mascot.stop_move(name)
            mascot.unstick('stars')
            self._focus(None)

    def _skid(self, start: QPointF, again: bool):
        """2026-12-08: a miss that does not end flat on her face — she comes down on her feet, looks
        round for where it went and, the pointer still near, has one more go at it (once)."""
        mascot, puck = self.mascot, self.puck
        here = QPointF(puck.pos)
        ground = QPointF(here.x(), max(start.y(), here.y()))
        if not self._fits(ground):
            ground = puck._clamp(ground)
        mascot.stop_move('catch')
        yield Fall(self, ground, drift=18.0 if mascot.mirrored else -18.0, thud=False)
        self._overlay().burst('dust', puck.window_point(FEET), self.clock(), .5, direction=-math.pi / 2)
        self.home = QPointF(puck.pos)          # she stays where she came down
        mascot.play('search')
        yield .9
        mascot.stop_move('search')
        if not again and random.random() < RETRY_CHANCE and not self._pointer_lost(RETRY_NEAR):
            yield from self._pounce(self._cursor_point(), again=True)
            return
        self._line(self._from_pool('pounce_missed'))
        if random.random() < .5:
            mascot.act(random.choice(('pout', 'hmph', 'smirk')))
            yield 1.0
        self.home = QPointF(puck.pos)

    def _bat(self, target):
        """2026-12-08 (user: going for the pointer should be richer and more natural): the pointer
        dawdling by her head, she bats at it with one paw like a kitten, a few times, her eyes on it —
        reaching up when it is over her head. A swat that lands gives a tap. She stays where she stands
        and never catches it; the pointer gone, she looks after it."""
        from ..design.bunny_moves import BAT_HIT, BAT_PAW, BAT_S, BAT_UP_PAW
        mascot, puck = self.mascot, self.puck
        swats = hits = 0
        try:
            mascot.stop_move()
            for _ in range(random.randint(*BAT_SWATS)):
                point = self._cursor_point()
                if not self._bat_zone(point) or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
                    break
                head = puck.window_point(HEAD_MIDDLE)
                self._face(point.x() < head.x())
                self._look_at(point)
                up = head.y() - point.y() > BAT_UP * mascot.mascot_height
                mascot.play('bat_up' if up else 'bat')     # each swat from its start
                yield BAT_S * BAT_HIT
                swats += 1
                point = self._cursor_point()
                paw = self._paw_point(BAT_UP_PAW if up else BAT_PAW)
                if math.hypot(point.x() - paw.x(), point.y() - paw.y()) <= BAT_RADIUS * mascot.mascot_height:
                    hits += 1
                    self._overlay().burst('tap', point, self.clock(), .3, direction=-math.pi / 2)
                yield BAT_S * (1 - BAT_HIT)
            mascot.stop_move('bat')
            mascot.stop_move('bat_up')
            if not swats:
                return
            if hits:
                if random.random() < .7:
                    self._line(self._from_pool('bat_hit'))
                mascot.stick(random.choice(('notes', 'sparkle')))
                mascot.hop()
                yield .8
            else:
                mascot.play('tilt')
                if random.random() < .6:
                    self._line(self._from_pool('bat_miss'))
                yield Watch(self, 1.2)
        finally:
            mascot.stop_move('bat')
            mascot.stop_move('bat_up')
            self._focus(None)

    def _flop(self, start: QPointF):
        from ..design.bunny_moves import FLOP_S, FLOP_UP
        mascot, puck = self.mascot, self.puck
        here = QPointF(puck.pos)
        ground = QPointF(here.x(), max(start.y(), here.y()))
        if not self._fits(ground):
            ground = puck._clamp(ground)
        mascot.stop_move('catch')
        yield Fall(self, ground, drift=18.0 if mascot.mirrored else -18.0)
        self._overlay().burst('dust', puck.window_point(FEET), self.clock(), .7, direction=-math.pi / 2)
        mascot.play('flop')                  # on the floor she loses her balance and falls flat
        flop_s = FLOP_S * PACE
        yield .35 * PACE
        mascot.stick('stars')
        self._line(self._from_pool('pounce_flop'))
        yield max(0.0, flop_s * FLOP_UP - .35 * PACE)
        mascot.unstick('stars')
        yield flop_s * (1 - FLOP_UP) + .05
        mascot.stop_move('flop')
        mascot.play(random.choice(('dust_off', 'rub_head')))
        yield 1.5
        if random.random() < .7:
            self._line(self._from_pool('pounce_flop_up'))
        if random.random() < .5:
            mascot.act(random.choice(('pout', 'hmph', 'smirk')))
            yield 1.0
        self.home = QPointF(puck.pos)          # she stays where she fell

    # ------------------------------------------------------------ 2026-12-08: nuzzle the pointer, belly up
    def _nuzzle_spot(self, point: QPointF):
        """(where she stands to rub her head on ``point``, the side it is on: +1 her right), or None when
        a window edge keeps her head from getting there."""
        puck, mascot = self.puck, self.mascot
        body = self._drawn(puck.pos)
        side = 1 if point.x() >= body.center().x() else -1
        h = float(mascot.mascot_height)
        at = QPointF(point.x() - side * .08 * h, point.y() + .05 * h)   # the pointer's tip on her head
        raw = puck.spot_for(HEAD_RUB, at, mirrored=side < 0)
        spot = puck._clamp(raw)
        head = QPointF(at.x() + spot.x() - raw.x(), at.y() + spot.y() - raw.y())
        if math.hypot(point.x() - head.x(), point.y() - head.y()) > max(40.0, .4 * h):
            return None
        return spot, side

    def touchable(self) -> bool:
        """Nuzzling or on her back: a click is a pat for the errand (``touched``), not the end of it."""
        return self._gen is not None and hasattr(self._step, 'poke')

    def touched(self, region) -> bool:
        step = self._step
        if self._gen is None or not hasattr(step, 'poke'):
            return False
        step.poke(region)
        return True

    def _belly_allowed(self, after_pet: bool = False) -> bool:
        mascot = self.mascot
        if mascot is None or mascot.reduced_motion or self.context() in ('editor', LOADING):
            return False
        gap = BELLY_PET_GAP_S if after_pet else BELLY_GAP_S
        return time.monotonic() - getattr(self, 'belly_at', -1e9) >= gap

    def petted_long(self) -> bool:
        """Her head patted a while by the pointer (BunnyTouch.hover): now and then she rolls over."""
        if self.busy() or not self._free(allow_fidget=True) or not self._belly_allowed(after_pet=True):
            return False
        if random.random() >= PET_BELLY_CHANCE:
            return False
        return self.start('belly_up', True)

    def _nuzzle(self, target):
        """2026-12-08 (user: she keeps sneaking up on the pointer; instead of grabbing it she should rub
        her head on it to be petted, like a kitten). She creeps up low, leans her head into the pointer
        and rubs it from side to side (Nuzzle). Petted long enough she may roll onto her back; the
        pointer gone, she looks after it and gives up. She never catches the pointer here."""
        mascot, puck = self.mascot, self.puck
        place = self._nuzzle_spot(QPointF(target))
        if place is None:
            return
        spot, side = place
        try:
            mascot.stop_move()
            self._face(side < 0)
            self._look_at(QPointF(target))
            distance = math.hypot(spot.x() - puck.pos.x(), spot.y() - puck.pos.y())
            if distance > 3:
                from . import ui_zoom
                mascot.play('creep')
                hops = max(2, min(MAX_HOPS, round(distance / (ui_zoom.px(HOP_PX) * .55))))
                yield Hop(self, spot, trot=False, face=False, height=4.0, hops=hops)
                mascot.stop_move('creep')
            rub = Nuzzle(self, side)
            yield rub
            rub.stop()                                 # (a finished step is not stopped by _advance)
            self.home = QPointF(puck.pos)
            if rub.outcome == 'belly':
                yield from self._belly_up(True)
            elif rub.outcome == 'left':
                mascot.play('tilt')
                self._line(self._from_pool('nuzzle_left'))
                yield Watch(self, 1.4)
            elif rub.outcome == 'done':
                mascot.stick('heart')
                mascot.hop()
                self._line(self._from_pool('nuzzle_happy'))
                yield .9
        finally:
            mascot.stop_move('creep')
            mascot.stop_move('nuzzle')
            self._focus(None)
            if mascot.life is not None:
                mascot.life.lean_until = 0.0
        self.home = QPointF(puck.pos)

    # ------------------------------------------------------------ 2026-12-11: her pointer games
    def _dizzy_circle(self, target):
        """The pointer went round and round her: she gets dizzy."""
        mascot = self.mascot
        try:
            mascot.stop_move()
            mascot.play('dizzy')                   # with its wobbly 「woo-woo」 (bunny_sfx.MOVE_SOUNDS)
            mascot.stick('stars')
            self._line(self._from_pool('land_dizzy'))
            yield 2.4
        finally:
            mascot.stop_move('dizzy')
            self._focus(None)

    def _shy(self, target):
        """The pointer crept up to her face: she hides it behind her paws, blushing."""
        mascot = self.mascot
        try:
            mascot.stop_move()
            self._look_at(QPointF(target))
            mascot.play('shy')                     # with its small 「i～mi」
            if random.random() < .7:
                self._line(self._from_pool('shy'))
            yield 2.0
        finally:
            mascot.stop_move('shy')
            self._focus(None)

    def _sniff(self, target):
        """The pointer resting at her nose: she leans in and sniffs it."""
        from ..design.bunny_moves import SNIFF_S
        mascot = self.mascot
        try:
            mascot.stop_move()
            self._face(QPointF(target).x() < self._drawn(self.puck.pos).center().x())
            self._look_at(QPointF(target))
            mascot.play('sniff')                   # with her sniffing (bunny_sfx.MOVE_SOUNDS)
            if random.random() < .5:
                self._line(self._from_pool('sniff'))
            yield SNIFF_S
        finally:
            mascot.stop_move('sniff')
            self._focus(None)

    def _welcome(self, target):
        """The pointer is back after a long while: she waves it welcome."""
        mascot = self.mascot
        self.welcome_at = time.monotonic()
        try:
            mascot.stop_move()
            self._look_at(QPointF(target))
            self._sfx('welcome')
            mascot.play('wave', sound=False)
            mascot.stick('heart')
            self._line(self._from_pool('welcome'))
            yield 1.8
        finally:
            mascot.stop_move('wave')
            self._focus(None)

    def _belly_up(self, petted=False):
        """2026-12-08 (user: now and then she just flops down and shows her belly): she rolls onto her
        back (her rig turned about her feet, paws curled, feet up), rolls there for a few seconds — a rub
        or a click makes her giggle and stay a little longer — and gets back up. 2026-12-11: petted there
        she purrs instead (BellyUp)."""
        from ..design.bunny_moves import ROLL_OVER_S, ROLL_UP_S
        mascot = self.mascot
        self.belly_at = time.monotonic()
        try:
            mascot.stop_move()
            if not petted:
                self._face(random.random() < .5)
            mascot.play('roll_over')
            yield ROLL_OVER_S - .02                # belly_up starts where roll_over ends (no upright frame)
            self._line(self._from_pool('belly'))
            yield BellyUp(self, random.randint(*BELLY_LOOPS))
            from .bunny_sfx import stop_purr
            stop_purr(self.chat)
            self._focus(None)
            mascot.play('roll_up', blend=.25)          # (she may be purring or peeking, not mid-roll)
            yield ROLL_UP_S
            if random.random() < .6:
                self._line(self._from_pool('belly_done'))
            yield .3
        finally:
            for name in ('roll_over', 'belly_up', 'belly_purr', 'belly_peek', 'belly_kick', 'belly_reach', 'roll_up'):
                mascot.stop_move(name)
        self.home = QPointF(self.puck.pos)

    # ------------------------------------------------------------ wandering on the home page
    def _wander_spot(self):
        window = self.window
        puck = self.puck
        limits = puck.limits()
        start = getattr(window, 'start_button', None)
        bottom = self._rect(start).top() - 4 if _visible(start) else window.height()
        drawn = puck.mascot.docked_size()
        seats = [getattr(window, name, None) for name in SEATS] + self._buttons()[:6]
        seats = [widget for widget in seats if _visible(widget)]
        options = []
        for _ in range(12):
            if seats and random.random() < .5:
                spot = self._seat_spot(random.choice(seats), point=FEET)
            else:
                low, high = max(limits.top(), 150.0 - drawn.height() * .2), min(limits.bottom(), bottom - drawn.height())
                if high <= low:
                    continue
                spot = QPointF(random.uniform(limits.left() + 40, limits.right() - 40), random.uniform(low, high))
            if spot is None or not self._fits(spot):
                continue
            far = math.hypot(spot.x() - puck.pos.x(), spot.y() - puck.pos.y())
            if 120 < far < 700:
                options.append(spot)
        return random.choice(options) if options else None

    def _wander(self, spot):
        mascot = self.mascot
        here = QPointF(self.puck.pos)
        middle = QPointF((here.x() + spot.x()) / 2 + random.uniform(-40, 40), (here.y() + spot.y()) / 2)
        try:
            if random.random() < .5 and self._fits(middle):
                yield Hop(self, middle)
                mascot.play('search')                  # a look round on the way
                yield 1.4
                mascot.stop_move('search')
            yield Hop(self, spot)
            mascot.act(random.choice(('hello', 'stretch', 'hmm', 'yes')))
            yield .8
        finally:
            mascot.stop_move('search')
            self._focus(None)
        self.home = QPointF(self.puck.pos)            # she stays at her new place

    # ------------------------------------------------------------ put down on something
    def landed(self) -> bool:
        """Put down gently with the card folded: on a gear, the book or a seat she
        gets busy there."""
        puck, mascot = self.puck, self.mascot
        if puck is None or mascot is None or puck.docked or self._gen is not None or mascot.reduced_motion:
            return False
        if not self._page_is_hers() or self.context() == 'editor':
            return False
        window = self.window
        paws = puck.window_point(PAWS)
        feet = puck.window_point(FEET)
        for name, target in self.candidates():
            if name in ('fix_gear', 'read_book'):
                if self._rect(target).adjusted(-20, -20, 20, 20).contains(paws.toPoint()):
                    return self.start(name, target)
        under = window.childAt(feet.toPoint() + QPoint(0, 4))
        seats = [getattr(window, name, None) for name in SEATS]
        while under is not None and under is not window:
            if under in seats or isinstance(under, QAbstractButton):
                rect = self._rect(under)
                if abs(feet.y() - rect.top()) < 46 and self._seat_spot(under, feet.x()) is not None:
                    return self.start('sit_on', (under, feet.x()))
                break
            under = under.parentWidget()
        return False


__all__ = ['BunnyErrands', 'Beats', 'Fall', 'Hop', 'Leap', 'Step', 'Wait', 'icon_centre']
