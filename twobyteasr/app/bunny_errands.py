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
        ('晕晕的……谁把我甩成小陀螺的啊！', '眼前一堆小星星绕着圈飘……', '呜……眼镜框都在眼皮底下晃重影了！',
         '地面自己在斜来斜去……站不稳了啦！', '这一甩把视线晃出三四个重影来了……', '呜哇，两只耳朵全绕成麻花了……',
         '晕机啦……先原地蹲三秒别惹我！', '晃得脑袋嗡嗡响，刚想干嘛来着？', '世界怎么还在自己打转啊喂！',
         '等、等我十秒，深呼吸顺一顺……'),
        ('晕晕的……', '星星在转～', '小脑袋晕乎乎的……', '地面在轻轻晃呀……',
         '缓一下下就站稳啦～', '耳朵晃得软绵绵的……', '眼睛变成小蚊香咯～',
         '呼……深呼吸恢复中……', '轻轻放我下来嘛，好晕呀～', '转得小发卡都要歪掉了……'),
    ),
    'land_cheer': (
        ('哈哈落得挺稳，刚才视野还怪开阔的～', '再来一次？刚刚在半空吹风挺舒服！', '呀吼～安稳落地，一滴灰没沾着！',
         '芜湖！刚才差点在半空翻个小跟头～', '稳稳踩住桌面！小兔子当然不会摔跤！', '好耶，这下飞高高体验挺过瘾的～',
         '空中俯瞰了一下全屏，每个角落都看清了！', '哒！安全着陆，耳朵都没歪半点～', '叮当落回原地，继续逛逛看！',
         '刚才那道弧线还蛮标准的吧？拍拍爪子继续～'),
        ('再来一次！', '好玩！再扔一次～', '呀吼～', '飞起来好开心呀！',
         '嘿嘿，安全着陆成功！', '像小降落伞一样飘下来了～', '轻飘飘的真好玩！',
         '落地满分～有没有吓到你？', '好耶，又活蹦乱跳了呢！', '下次再带着兔白飞高高～'),
    ),
    'land_pout': (
        ('哼，突然丢过来干嘛，这笔先记小本本上！', '我要闹脾气了啊！等下看见你光标晃过去就扑！', '你等着～竟敢随便丢小兔子！',
         '喂！扔之前好歹数个一二三吧，吓我一跳！！', '差点一屁股坐地上！别靠过来，让我哼一会儿！', '再乱扔我就蹲角落用背对着你了哦！',
         '哼唧！连个落脚垫都不给铺，摔疼了怎么办！', '气鼓鼓！今天先不主动凑过去帮你按东西了……大概。', '算你狠，等我缓过来顺手去拍歪你一个按钮！',
         '不搭理你五秒钟……四、三……行了别拿光标逗我！'),
        ('哼，扔我！', '我要报仇！', '你等着～', '坏蛋，欺负兔白……',
         '突然被抛出去吓一跳嘛～', '哼，不理你三秒钟！', '下次不能这么丢小兔子呀……',
         '小嘴要翘起来啦，哼～', '轻点放我回桌面嘛～', '小心我等下偷扑你的光标哦～'),
    ),
    'land_spin': (
        ('转一圈～落地！给几分？', '满分落位，顺便转晕了一丢丢……没有的事！', '空中旋风小回旋！落点正正好好～',
         '叮铃！空中 360 度转身安全着陆！', '刚才那个落地挺利落吧？自己都意外！', '哒！收尾姿势摆稳了，不用鼓掌也行～',
         '转呀转～正好把刚刚那点晕乎劲甩出去！', '哼哼，论四脚着地这一项从没输过！', '滴溜溜一转，又蹲回老地方了！',
         '完美着陆，连头顶那撮呆毛都没乱！'),
        ('转一圈～落地！', '满分落地！', '滴溜溜转着落下来啦～', '嘿嘿，转得像小裙摆吧！',
         '完美着陆，哒！', '稳稳当当站好咯～', '转圈降落好优雅呀～',
         '亮晶晶的一圈落地成功！', '没有摔跤，超棒的对吧？', '小爪子拍拍灰，站直啦～'),
    ),
    'land_flap': (
        ('耳朵扇一扇就飘回来了，降落伞实锤！', '嘿嘿，没事～耳朵扑棱两下就稳住！', '靠双耳滑翔下来，这招挺省力吧？',
         '耳朵启动！扑棱扑棱安全着陆！', '还好耳力惊人……不对，耳朵够大，直接空中刹住车！', '大耳朵展开当滑翔翼——呼，稳得很！',
         '刚才差点脸着地，多亏耳朵兜了一把风！', '扑棱棱～飞回来一点不费劲！', '谁说长耳朵只是摆设的，关键时刻能当翅膀用！',
         '耳尖带风，轻飘飘落地一点没磕着～'),
        ('飞起来啦～', '嘿嘿，没事～', '耳朵扑棱扑棱飞回来啦～', '长耳朵当小翅膀用咯～',
         '轻飘飘落地，一点都不疼！', '呜哇，差点像小羽毛飘走呢～', '扇扇耳朵就稳住平衡啦！',
         '顺风滑翔成功～', '耳朵软软的好像真会飞呢～', '平安落地，继续陪着你呀～'),
    ),
    'pounce_caught': (
        ('抓到了！动来动去的，不抓怎么行！', '嘿！逮住你了，看你光标还往哪儿溜！', '抱住不放了！谁让你刚才一直从头顶晃过去～',
         '捉捕成功！先挂在上面玩两秒再还给你～', '逮到一只大老鼠……不对，鼠标指针！咬一口看看。', '抓住咯！顺便搭个便车在窗口逛逛～',
         '嘻嘻，吊在光标底下像挂了个小铃铛吧？', '一抓一个准！别乱晃了，把我晃掉算你的哦！', '不撒手！让我多挂两秒过过瘾！',
         '动来动去的实在忍不住嘛，抓住就不放啦～', '哇哦，空中拦截成功！快带我去那边看看！', '抓紧了抓紧了，往旁边按钮滑过去呗！'),
        ('抓到了！', '嘿！逮到你了', '喵呜～', '不放手啦～',
         '成功抱住光标啦！', '嘿嘿，跟我一起荡秋千吧～', '抓紧鼠标不掉下去哦～',
         '小兔白挂在指针上啦，好不好玩？', '逮住啦～今天也要陪着我呀！', '蹭蹭光标，让我挂一会儿嘛～',
         '抓得牢牢的，风吹不走咯～', '跟着鼠标一起滑呀滑～'),
    ),
    'pounce_lost': (
        ('瞄了半天，你倒先跑了！', '欸欸，我还没数到三呢！', '刚蹲好就溜，耍赖是吧？', '算你溜得快，这回先记账上。',
         '屁股都扭热了，目标没了……', '跑这么远，当我长了弹簧腿啊？', '哼，不追了，省点力气下回用。',
         '别以为跑远了我就忘了，等着。', '起跳姿势白摆了，可惜没人看见。', '这距离……算了，兔子不做亏本买卖。',
         '好嘛，热身完毕，就当做了组深蹲。'),
        ('咦，跑远啦……', '还没准备好你就走了呀～', '蹲了好久呢，下次等等我嘛。', '太远了，跳不到呀……',
         '那我先歇一下，等你回来～', '呼，白扭了半天屁股。', '跑得好快，看不见啦。', '下次慢一点点好不好？',
         '没关系，我在这儿等你～', '嘿嘿，就当做了个小热身。'),
    ),
    'bat_hit': (
        ('啪！拍到了，手感不错。', '别在我脑袋边上晃，晃一次拍一次！', '嘿，这下老实了吧？', '连中！今天爪子状态在线。',
         '再晃？再晃还拍你。', '就这点速度，躲得过我的爪子？', '拍拍拍——好玩，再来一轮！', '光标先生，你被兔白盯上了。',
         '打地鼠我可是练过的！', '一爪一个准，服不服？', '在我头顶转悠，就得交过路费。'),
        ('啪嗒，拍到啦～', '嘿嘿，碰到你了！', '软软地拍一下，不疼吧？', '再陪我玩一会儿嘛～', '拍拍，抓到小光标啦。',
         '你一晃我就想伸爪子呀。', '好好玩，再来一次～', '轻轻拍一下，打个招呼。', '碰到啦，今天运气真好！',
         '小爪子也是很准的哦～'),
    ),
    'bat_miss': (
        ('啧，空气倒是拍了不少。', '躲什么躲，又不疼！', '爪子短了一截……不对，是你犯规。', '一下都没碰着？这不科学。',
         '有本事别动，让我拍一下！', '行吧，今天先放你一马。', '晃完就跑，没礼貌。', '差一点点！真的就一点点。',
         '我那是在赶蚊子，没在拍你。', '下回把你按在原地再拍。'),
        ('咦，没拍到……', '你躲得好快呀～', '爪子够不着啦。', '差一点点就碰到了呢。', '再靠近一点点好不好？',
         '呜，拍了个空。', '走掉啦？下次再玩哦～', '我的小爪子太短了嘛……', '没关系，下次一定拍到！',
         '回来嘛，我还没玩够呢～'),
    ),
    'pounce_missed': (
        ('欸？跑掉了，手速溜得跟泥鳅一样！', '差一厘米！刚才差点就抱住它尾巴了！', '切，跑得真快……其实刚才我只是想原地跳一下！',
         '可恶！就差 0.1 秒就能挂上去了！', '扭这么快干嘛，故意躲着我玩对不对？', '呜哇扑空了……才没有扑空，我本来就是想跳高高玩！',
         '停停停！怎么爪子一伸过去你就闪开了！', '稳稳落地……可惜爪子里是空的。', '滑走也太狡猾了吧，有本事再原速晃一次！',
         '算你跑得快，等下蹲好角度再逮你一次！'),
        ('欸？跑掉了', '好快！', '下次一定抓到', '呜哇，扑了个空呢……',
         '滑溜溜的好难抓呀～', '就差一点点了嘛……', '鼠标跑得好快呀，追不上咯～',
         '哼唧，不跟我玩捉迷藏吗～', '落地啦……可是没抓到呢。', '乖乖停下来让我抱一下嘛～'),
    ),
    'fix_gear_start': (
        ('齿轮卡着看着难受，我拿扳手拧两下～', '这只齿轮转一顿一顿的，等我看看咋回事。', '交给兔白吧，逛归逛，修东西可顺手了！',
         '咔嚓！听这声就知道缺了点润滑劲儿！', '谁把设置齿轮拧歪啦？顺手帮你正一正～', '拿上家伙！看看里面是不是螺丝松了。',
         '让我蹲近点瞧瞧怎么咔哒咔哒响……', '别急，我先敲两下听听响声对不对！', '发现偷懒不转的小齿轮一颗，修一下！',
         '拎起大扳手！虽然比我胳膊还粗一圈，照样能拧动！'),
        ('我来修修看！', '齿轮好像卡住了？', '交给兔白～', '让我拿着小扳手瞧瞧～',
         '怎么卡住啦，我来帮帮忙～', '叮叮当当～开始小维修咯！', '齿轮别偷懒呀，快动起来～',
         '仔细检查一下这颗小齿轮～', '准备动手修修看哦！', '兔白会小心一点拧紧的～'),
    ),
    'fix_gear_loose': (
        ('果然松了！怪不得刚才晃来晃去的。', '哎呀，螺丝晃得快掉下来了，难怪转不动！', '找到毛病了——这颗齿轮松了一截！',
         '难怪卡壳！等我叮当敲四下把它砸实诚！', '就是这儿松着呢，站稳别晃，两下修好！', '松成这样还能撑着挂这儿，真不容易！',
         '嘎吱嘎吱响，我帮你敲回原本的卡槽里～', '找准缝隙！一二三四，敲紧它！', '小毛病，敲两扳手包它立马顺溜！',
         '歪得这么明显，还好我瞎逛路过看见了！'),
        ('齿轮松了！', '真的松掉一点点呢～', '啊，摇摇晃晃的好危险～', '马上帮你敲紧实哦！',
         '怪不得刚才不听话呀～', '找到原因啦，我来拧一拧～', '一二三四，轻敲复位～',
         '乖乖站好别歪咯～', '这就给你敲回原位呀！', '再拧紧一点点就好～'),
    ),
    'fix_gear_done': (
        ('修好啦！看吧，转起来顺溜多了吧～', '丝滑如新！顺手还给擦了擦灰呢～', '搞定！这下它能好好转一阵了！',
         '亮晶晶～刚才那点杂音总算没了！', '啪！修机收工，继续回去找角落打盹～', '完美搞定，总比一直咔咔响顺眼多啦！',
         '拧紧咯，顺便用帕子蹭掉点油灰～', '小意思，以后看到歪齿轮我还顺手帮你敲。', '嘿嘿，这把大扳手用起来越来越趁手了！',
         '叮～维修完成，不用谢，记得干完活摸两下头就行～'),
        ('修好啦！', '擦擦汗，完美修好咯～', '叮～转得好顺滑呀！', '搞定啦，开心～',
         '齿轮乖乖归位了呢！', '亮晶晶的好精神呀～', '小修理成功，拍拍手！',
         '呼～累一点点但是值得～', '现在可以稳稳当当地转咯！', '兔白厉害吧～夸夸我！'),
    ),
    'fix_gear_need_key': (
        ('要填好 Key 才会转哦，没钥匙我也发动不了呀～', '外面齿轮拧顺了，里边还得自己填把 Key 才行！', '没 API Key 齿轮也是空转，只能先把位置摆正～',
         '叮！顺便提醒：里边放上 Key 之后就会彻底转起来了。', '敲得再响，里面没填 Key 它还只是只装饰齿轮哦～', '记得进去填 Key 呀，不然文字 AI 唤醒不了的！',
         '外头我都整理齐整了，就等小兔纸把 Key 填进去～', '齿轮算是修利落了，剩下的看你的 Key 啦！', '先把位置给你摆端正，填好 Key 就能直接开跑！',
         '扳手只能修机械部分，Key 得老板自己亲手填哦～'),
        ('要填好 Key 才会转哦', '记得把 Key 填进去才会启动呀～', '修好位置啦，还差设置好 Key 呢～', '填完 API Key 就能陪你好好干活了～',
         '光拧好齿轮还不够，里面要写 Key 呀！', '等小兔纸放进 Key，这里就会转动咯～', '先把连接准备好哦～',
         '兔白帮你敲好啦，剩下的就靠 Key 了呢～', '记得去里面测试一下连接哦～', '就差最后一把 Key 钥匙啦～'),
    ),
    'read_book_start': (
        ('借术语库翻两眼～顺便认认里边的新词。', '让我看看这本厚书里最近又加了啥奇怪角色名～', '多认几个词，回头帮你校对的时候不容易漏！',
         '拿来看两秒就还！绝不弄皱一页纸～', '偷瞄一眼里边写了什么游戏专名，很好奇！', '学习时间～免得老被人说只会蹲角落打盹。',
         '这书看着这么厚，肯定记了一堆游戏招式和黑话！', '借这本词典翻十秒，一会儿就原路放回去～', '来背几个难读的人名，下次听写准一点！',
         '瞅瞅这里都收了哪些常见错写法，涨点见识！'),
        ('借术语库看看～', '让兔白翻翻这本', '今天学几个新词', '借小本本看一眼哦～',
         '让我来学习里面的名字呀～', '好奇里面记了哪些好词呢！', '安安静静读一会儿书～',
         '看书时间到咯～', '把常用词都偷偷记在小脑袋里！', '翻开书页看看都有什么～'),
    ),
    'read_book_borrow': (
        ('借一下～马上看完就放回去！', '咻！接稳了，还挺沉一本的！', '起飞！自己飞到我爪子里来了～',
         '临时征用五秒钟参考资料～', '捧起来翻两页看看字！', '哎呀接住了！密密麻麻全都是名词啊！',
         '就浏览两页，保证不乱涂乱画不折角！', '拿走瞄两眼～放心，肯定记得还！', '啪！稳稳抱住飞过来的小词典～',
         '翻页中……暂时先别催我。'),
        ('借一下～', '小心翼翼接住啦！', '捧在怀里看一看～', '马上看完就还给你哦～',
         '轻轻翻开第一页～', '好多整整齐齐的字呀！', '让我靠着坐着看一会儿～',
         '唔……仔细找找重点词～', '飞到小爪子里来啦～', '借用两秒钟哦！'),
    ),
    'read_book_learned': (
        ('嗯嗯，记住了！下次不会把那几个词听歪了～', '原来这个名字这么写呀，怪不得老觉得哪里违和！', '又多认了几个词，脑瓜子充实了一点点～',
         '记牢了！下回校对的时候一眼就能拎出来！', '收到！以后绝不把好端端的人名写错字！', '记下来了！回头干活绝对派得上用场～',
         '哦豁，居然还有这种别名写法，不看书真不知道！', '好多词看着好眼熟，以前看实况直播好像刷到过！', '弄懂啦，再遇上肯定分毫不差写出来！',
         '哇，连这么偏的角色外号都在里头，真全啊！'),
        ('嗯嗯，记住了！', '原来这个词这样写', '又学到了～', '小脑袋记下好几个新词啦！',
         '以后遇到不会再写错咯～', '好多有趣的专有名词呀！', '认真背下来了呢～',
         '知识一点点变多啦～', '记牢了记牢了！', '谢谢这本小字典教我那么多～'),
    ),
    'read_book_return': (
        ('还给你～完好无损一页没丢！', '咻——精准丢回！正好卡回原来缝里！', '看完了放回去！有借有还才能下次再借～',
         '啪嗒！归位！这准头还不赖吧？', '原路送回～过两天再来借两眼！', '还书成功！没有超期不用交胡萝卜罚款吧？',
         '回去吧小书～今天勉强算用功五秒钟了！', '嗖！稳稳插回原本那个按钮里！', '搞定！书本一根线头都没蹭松，放回去了！',
         '物归原主，继续去巡逻看哪儿好蹲了～'),
        ('还给你～', '轻轻放回原位啦～', '完好无损地还回来咯！', '谢谢借给我看，拜拜～',
         '咻～接好小书本呀！', '安全回到按钮里啦～', '读完啦，放回去整整齐齐～',
         '下次再来看新的词哦！', '完美归还，心情美美的～', '放好咯，拍拍小爪子！'),
    ),
    'push_try': (
        ('嘿——咻！让我看看这东西推不推得动！', '使劲推两下——怎么焊在上面似的这么沉！', '动一动啊喂！再不挪窝我也用两只爪子一起顶了！',
         '用力——！感觉它故意站着跟我较劲！', '1、2、3——推歪它！就推歪一丢丢！', '看着这么整齐就特别想推推看嘛！',
         '哼，今天非看看它能歪出多少像素不可！', '呀啊——连吃胡萝卜的力气都使出来了！', '推歪一厘米算我赢！快动呀！',
         '嘎吱嘎吱——快被我挪动一点了喂！'),
        ('嘿——咻！', '使劲推一推～', '好重呀，动起来动起来！', '兔白用全身力气推咯～',
         '一、二、三，用力呀！', '摇摇晃晃地快推歪啦～', '小爪子顶住，冲呀！',
         '有点沉沉的呢，嘿咻！', '加油加油，再推一点点～', '呼～推得好卖力呀！'),
    ),
    'push_tumble': (
        ('哎呦……它居然自己弹回来把我顶翻了！！', '呜哇！没推动反而把自己弹了一屁股墩！', '嘶——后撤打滚……__刚其实只是想翻个身晒肚子__！',
         '太赖皮了！还没推正经就先弹回来撞人！', '哎哟喂！滚了一圈幸好眼镜架得稳没摔着！', '可恶！弹性这么大，这把先打个平手！',
         '砰！……没事没事一点都不疼，才没出糗呢！', '呜，被个小按钮弹坐地上了，好没面子……', '呜哇弹力好足！差点一路滚去窗口另一端！',
         '咕噜噜翻了个跟头坐那儿……不许笑！'),
        ('哎呦……', '呜哇，弹回来好痛……', '咕噜滚了一圈呀……', '哇呀，按钮弹得太快了！',
         '哎呦喂，坐了一个小屁股墩……', '幸好有软毛缓冲，不痛不痛～', '它突然弹回来了啦呜～',
         '小脑袋敲地板一下下……', '没站稳，翻了个小跟斗～', '呜，按钮欺负小兔子……'),
    ),
    'tug_try': (
        ('拉、拉不动……钉死在面板上了吗？！', '嘿咻——给我往这边挪两毫米呗！', '拔萝卜似的拽它，咋纹丝不动啊！！',
         '使劲——！这按钮抓地力也太夸张了吧！', '啊——！感觉快要把整个框边扯弯了！', '别死撑着了，跟我一起退一步嘛～',
         '咬紧牙关！今天偏要拉得它晃一晃！', '呀啊啊——小型拔河现场，裁判呢！', '怎么死活拉不动，底层代码焊死了不成？！',
         '快了快了！已经看见它微微颤了两下！'),
        ('拉、拉不动……', '好沉呀，像在拔大萝卜～', '使劲往后拉呀拉～', '嘿咻嘿咻，怎么这么重呀～',
         '抓住边缘拼命往回拽～', '哇，固定得好牢固呀！', '一、二、三，用力扯一点！',
         '快拉动了吧？再试一下下！', '爪子都要打滑了啦～', '好倔强的按钮呢～'),
    ),
    'tug_tumble': (
        ('呜哇！突然撒手太阴险了吧！！', '啪叽！直接飞坐地上了……', '救命——往后仰太猛差点栽进缝里！',
         '哇啊！！松这么脆，惯性一下把我弹飞了！', '咕噜噜滚三圈！__还好没让谁看到……吧？__', '哪个按钮学会突然松手弹人了！！太奸诈了！',
         '呜哇！！翻了个大跟头，幸好屁股毛厚垫了一下！', '可恶，差点摔晕，下次踩稳重心再来拽它！', '哎呦！背着地摔得好响！容我爬起来拍拍灰……',
         '弹这么远干嘛不改行当弹簧床去啊喂！'),
        ('呜哇！', '啪叽一下飞出来啦……', '呜，一下子弹开了，吓一跳！', '咕噜噜滚到后面去了～',
         '呀啊，惯性好大呀！', '摔了一跤……快爬起来拍拍～', '怎么突然松掉了呀呜呜……',
         '翻了一个小小的跟头～', '哎呀，小耳朵甩到前面来了！', '差点飞过头了，真危险呀～'),
    ),
    'stomp': (
        ('弹弹床～免费小蹦床先踩两脚！', '蹦！跳高高！踩起来 Q 弹 Q 弹的真解压～', '哒哒～最后一跳直接窜起半截！',
         '芜湖！这按钮的回弹力居然还挺好～', '1 跳、2 跳、3 跳——起飞！！', '踩踩踩！看看上面能撑住我蹦几下！',
         '软绵绵的像弹性海绵垫，蹦着停不下来！', '看我三连跳踩出一地小星星～', '小兔子蹦床时间到！嘿咻——！',
         '咚咚咚！放心，我轻着呢，绝对踩不坏你的界面～'),
        ('弹弹床～', '蹦蹦跳跳好开心呀～', '像柔软的小海绵垫子！', '一二三，跳高高！',
         '哇，弹起来好高好高～', '哒哒，最后大跳冲上天！', '按钮软绵绵的真舒服呢！',
         '兔白要在上面开小派对咯～', '跳得停不下来啦，嘿嘿～', '最喜欢这只弹性十足的按钮了！'),
    ),
    'knock_ask': (
        ('有人在里面吗？扣扣扣～', '敲三下看看，里面是不是藏了什么小彩蛋！', '喂？里面住着哪个平时看不见的按钮吗？',
         '咚咚！例行检查一下门板结不结实～', '奇怪，敲起来回声空空的，里面不会真是空的吧？', '芝麻开门？……万一真弹出一串文字呢！',
         '哈喽？有人在里面摸鱼睡午觉没？', '敲三下赌里面会不会掉出一根胡萝卜～', '在不在呀？不吱声我就继续敲咯！',
         '笃笃笃——快吱一声，兔白路过看看～'),
        ('有人在家吗？', '咚咚咚，请开一下门～', '里面住着谁呀？', '轻轻敲三下问个好～',
         '哈喽～有谁在休息吗？', '敲一敲听听什么声音呀～', '好奇里面是什么样子的～',
         '叩叩～兔白来串门咯！', '小手手敲敲门板～', '喂？听得到兔白说话吗？'),
    ),
    'knock_moved': (
        ('哇！它自己动了！！里面真住着啥啊？！', '%%呜哇%%！怎么敲一下真的抖起来了？！', '吓我一跳！按钮还能自己喘气的吗？！',
         '救命！这东西成精了要反咬人了！！', '快闪快闪！敲个门真有回应也太吓兔子了！', '哇哦！！居然带震动回礼，吓一激灵！',
         '妈呀！刚才它绝对晃着朝我瞪过来了！', '赶紧后退两步！原来按钮也有起床气～', '吓得呆毛全炸直了！溜了溜了不敲了！',
         '不逗它玩了！里面真藏了什么东西吧！！'),
        ('哇！它动了！', '呀！真的摇起来了，吓一跳！', '里面真的住着谁吗？！', '呜哇，差点以为要开门了呢～',
         '抖了一下下，好好玩呀！', '小退一步，怕怕又好奇～', '竟然真的有回应耶！',
         '吓得耳朵都立直啦！', '它是不是也被敲醒了呀？', '嘿嘿，还会打招呼的按钮～'),
    ),
    'flick': (
        ('嘿嘿，转起来了！弹这一指准头如何？', '叮！小陀螺上线，看能自己转几圈不倒！', '指尖轻轻一拨～图标转成小风扇了！',
         '转得好圆！比预期还多转了两圈半～', '滴溜溜～把静止的小图标拨成大风车啦！', '手痒拨一下！看它滴溜溜转着好有意思～',
         '咻啪——！看我这一弹！', '转吧转吧！看最后停下来指向哪一头～', '轻轻一弹就转出 560 度大回旋，厉害吧！',
         '哈哈，图标转得像坐上了游乐场咖啡杯～'),
        ('嘿嘿，转起来了', '转呀转呀像小陀螺～', '轻轻一拨就转好多圈呢！', '哇，转得亮晶晶的！',
         '滴溜溜转起来好好看～', '一二三，转圈圈比赛开始！', '图标跟着跳了一支小圆舞曲～',
         '手艺不错吧～转得好圆呢！', '呼呼，风车转转转！', '转晕了没有呀，小按钮～'),
    ),
    'tickle': (
        ('它在笑耶！原来按钮也怕被挠痒痒！', '看我无影小爪子——哈哈哈终于憋不住了吧！', '哈哈它抖成小波浪线了，再轻挠两下！',
         '别板着脸装严肃啦，快笑出来！', '挠出一连串小心心啦，全给它逗笑咯～', '痒不痒啊？再抖两下我就放过你～',
         '原来硬邦邦的界面控件也经不起挠痒痒！', '嘿嘿嘿，看把它笑得前仰后合的！', '找到痒痒肉了！今天要把这排按钮全逗笑～',
         '嘀咕嘀咕～笑得整个边框都在轻轻颤了！'),
        ('它在笑耶！', '嘿嘿，按钮也被逗笑啦～', '哈哈好痒吧，冒出小心心了呢！', '小爪子轻轻挠一挠～',
         '扭来扭去的样子好可爱呀！', '一起笑得开心一点嘛～', '看，它也喜欢被挠痒痒！',
         '咕叽咕叽～逗笑一只按钮成功！', '冒出好多粉色爱心泡泡～', '笑容传染过来啦，好幸福！'),
    ),
    'polish_wipe': (
        ('擦一擦～顺手帮按钮掸掸灰！', '左边刷刷右边刷刷，比擦玻璃还仔细！', '上面落了一层灰，几天没管这里了吧？',
         '呼哧呼哧～闹腾完顺手做做保洁～', '这块污渍交给我，三秒擦回原色！', '嘿咻嘿咻，左边擦完换右边！',
         '一二三四擦一擦，干干净净看着爽！', '免费帮小兔纸擦亮工作区，厉害吧～', '刷刷刷——连小边角都擦一遍！',
         '刷刷擦得干干净净，这样看着才舒服嘛！'),
        ('擦一擦～', '左擦擦，右擦擦，变干净咯～', '拿出小手帕认真擦拭～', '把小灰尘全部擦走啦！',
         '沙沙沙～大扫除开始咯！', '细心擦干净每一个小角落～', '按钮也要干干净净才精神嘛！',
         '晃呀晃地擦得好起劲～', '小手帕派上大用场咯！', '一会儿就变得一尘不染啦～'),
    ),
    'polish_shine': (
        ('亮晶晶～擦得像刚装上的新按钮一样！', 'blingbling！干净得能反光当镜子照了！', '哇哦，闪闪发亮，手艺不赖吧？',
         '搞定！反光亮堂堂的，看着舒坦多了！', '趁反光顺便照一下我眼镜有没有歪～', '焕然一新！干完正经保洁心里美滋滋～',
         '闪闪发光！今天的大扫除收工大吉！', '叮～擦出黄金小星星特效的感觉还挺爽！', '搞定！看，平时瞎玩归玩，干活还是像样的吧！',
         '锃光瓦亮！待会儿点起来手感估计能滑溜两倍～'),
        ('亮晶晶～', '擦得闪闪发光啦！', '哇，好干净好漂亮呀！', '亮得都能照出小兔耳朵了～',
         '完美擦亮，开心地转一圈～', '像刚拆封的一样崭新呢！', '好棒，按钮开心地发光了呢～',
         '清理完毕，成就感满满！', '这样看起来是不是舒服多啦～', '亮晶晶的好喜欢呀！'),
    ),
    'domino': (
        ('倒了倒了～排那么齐，不拍倒手真的好痒！！', '我就轻轻碰了一下哦……它们自己倒一排的！', '哒哒哒哒——整整齐齐全倒下来也太好玩了吧！',
         '哇哦！一个挨着一个全倒下去，简直强迫症福音！', '哈哈好整齐！__等下它们自己弹回去应该不会露馅吧__？', '今日快乐源泉：一爪子推平一整排按钮！',
         '连环倒下成功！先声明不是我先动的手！', '咔嚓咔嚓全趴下啦！__快溜快溜假装刚才没来过～__', '这声响听得真解压，手痒治好了一半！',
         '一巴掌扫倒一整排～__好啦好啦它们马上会自己站起来的__。'),
        ('倒了倒了～', '一个接一个倒下去好好看！', '哗啦啦像小多米诺骨牌一样～', '哒哒哒～一排全倒完啦！',
         '好有节奏感的声音呀，好听～', '哇，全部排着队弯腰咯！', '成功推倒一整排，好开心！',
         '像一阵小风吹过去一样呢～', '看着它们整齐倒下好解压呀！', '嘿嘿，等下还会自己弹回来哦～'),
    ),
    'lift': (
        ('嘿……好重……举铁还是稍微高估这双小胳膊了！', '啊——！举起这整块按钮算我高估自己！', '别看个头小，举起来还是勉强……__发抖中__',
         '举高高挑战！撑住三秒算我赢！', '呜哇好沉——这里面到底塞了多少功能代码啊！！', '颤抖吧重量！今天偏要把它顶上头顶！',
         '1、2、3……快放下来！！差点砸着自己脚面！', '咬牙硬撑……哎哟爪子要打滑抽筋了！', '在举起来和原地躺平之间疯狂坚持！',
         '好重好重……平时怎么点着不觉得它这么沉呢！'),
        ('嘿……好重……', '用双手举起来啦……好沉呀……', '哇，举过头顶咯！摇摇晃晃的……', '坚持住坚持住，一二三～',
         '呀，比想象中还要重一点点呢～', '呼……累坏小兔子了，快放下来吧！', '力量爆发！努力举起来了呢！',
         '顶在头上好重呀，擦擦汗～', '锻炼手臂时间到……呼呼……', '啪嗒放下，好险没砸到脚～'),
    ),
    'blow': (
        ('呼～干净了！兔子牌便携小风枪！', '把讨厌的陈年浮灰一口气吹散！', '呼——！顺便给过热的界面降降温！',
         '肺活量超级稳，吸足气——呼！', '灰尘退散！这吹得比气吹还好使！', '大口深呼吸——噗呼！！透亮干爽啦！',
         '省了你拿刷子扫了，厉害不？', '开工前习惯性掸掸土，待会儿用着清爽！', '呼——哇，差点把我刘海一起吹翘起来！',
         '清爽咯清爽咯，看着顺眼多了！'),
        ('呼～干净了', '轻轻一吹，小灰尘飞走咯！', '吸一口气，呼——！清清爽爽～', '把积灰都吹散啦～',
         '小微风吹过去，舒服多了呢～', '呼呼～小按钮变清爽咯！', '吹走灰尘，好运快来～',
         '像小蒲公英一样把灰吹走咯！', '呼～一点灰都不剩啦！', '干净啦，满意地笑一笑～'),
    ),
    'lean_nap': (
        ('我、我没睡！刚才只是闭目检查刚才有没有漏掉什么！', '呜哇！？谁推我——一直醒着盯着呢！', '刚才绝对没打瞌睡……只是不小心眯了一小下！',
         '惊醒！随时待命，绝对没有在摸鱼！', '差点就靠这儿睡着了，亏得按钮抖了我一把！', '哈啊——干嘛干嘛？该干正事了吗？！',
         '__明明才打了一小会盹……__ 才没有流口水！', '呜啊！靠山动了！！差点一头栽下去！', '没睡着没睡着！只是眼镜戴太舒服犯迷糊！',
         '哪有打盹！刚才是在闭眼养神准备随时干活！'),
        ('我、我没睡！', '呜哇！被按钮晃醒了呀～', '没有偷懒打瞌睡……只有一点点困～', '差点就睡着了呢，吓一跳！',
         '嘿嘿，靠着这里暖洋洋的好好睡～', '哈啊……刚才只闭上眼睛几秒钟啦～', '惊醒了！耳朵立刻竖直！',
         '抱歉抱歉，马上打起精神来！', '被靠着的按钮轻轻弹醒啦～', '揉揉眼睛，兔白一直都很清醒哦～'),
    ),
    'sit_on': (
        ('坐一下下～这个高位置我先蹲了！', '上面视野挺阔朗，顺便能看清你在忙啥。', '借用按钮顶歇两分钟，晃晃脚真舒坦～',
         '把两只脚垂下来晃悠，挺自在的～', '占到制高点！先声明这个好位置归我了！', '坐高点儿一眼就能瞄到光标在哪晃！',
         '借用一会儿当临时小板凳，歇够就下去～', '宝座占好咯，要干活还是发会儿呆？', '占到好座位啦，今天这块地盘归我看管！',
         '高处风景还行，感觉比蹲右下角风凉快～'),
        ('坐一下下～', '这里视野不错', '借我坐坐', '晃着小脚丫在这里歇会儿～',
         '占到一个舒服的小位置啦！', '从高处看大家工作好有趣～', '安静坐在这里陪着你哦！',
         '像小阳台一样通风又好坐～', '蹭蹭位置，乖乖坐好不乱动～', '歇息一下再跳回去呀！'),
    ),
    'card_hop_start': (
        ('跳过去～挨个检阅一下这几张卡片！', '一、二、三！看兔白踏着卡片轻功跳！', '这张工程瞅一眼～刚刚好像看到熟词了！',
         '跳格子开局！爪子踩过去咯～', '蹦蹦蹦！每一张卡片我都要巡视一遍！', '开始小巡逻！从头到尾每张卡片踩一脚～',
         '顺着卡片跳一圈，帮你瞧瞧最近做了多少！', '哒哒哒连续小跳跃——冲！', '这张借过一脚，下一张我也来踩一下！',
         '走起！把整排卡片当台阶一阶阶跳过去！'),
        ('跳过去～', '一、二、三！', '这个工程看看～', '哒哒哒，跳格子玩咯～',
         '顺着小卡片一格格跳过去～', '轻巧踩过去，看看这一张！', '像小青蛙一样连续跳过去啦！',
         '这一排卡片好像小台阶呢～', '换个卡片继续逛逛～', '稳稳当当跳到另一张上面咯！'),
    ),
    'card_hop_end': (
        ('好多工程呀！看来最近真没少做东西！', '跳累了～先跳回角落蹲两秒喘口气！', '巡逻一圈回来咯，满满一排全是战绩！',
         '哇哦攒这么多素材，产能挺猛啊！', '三连跳平安返航！今日份运动量达标～', '跑完一圈喘口气，快抓抓耳背犒劳下自己～',
         '每一张卡片都稳稳踩过去了，轻功满分！', '工程列表排得像零食柜一样整齐好看！', '跳了一圈舒坦了，回老地方继续蹲着看你干活～',
         '全卡片巡逻完毕！平安落回原点，收工！'),
        ('好多工程呀', '跳累了～', '哇，每张卡片都去看了一遍呢！', '小脚丫跳得有点酸酸的，回去歇会儿～',
         '这么多作品真厉害呀！', '逛了一圈好满足～', '一二三，平安跳完回原地啦！',
         '呼～深呼吸，开心的小巡逻结束咯！', '每张都暖洋洋的，真好～', '跳完收工，回去坐好陪着你～'),
    ),
    # 2026-12-08 (user: more props than the book and the wrench): a break where she stands
    'snack_carrot': (
        ('逛累了，先啃根胡萝卜。', '咔嚓！补充一下兔子能量。', '这根是我藏了好久的，终于能吃了。',
         '吃东西的时候别跟我说话……好吧可以说。', '胡萝卜配软件界面，下饭。', '啃到一半才想起来，你要不要也歇会儿？',
         '脆的！今天这根选对了。', '兔子的下午茶就是这么朴素。', '吃完这根就去帮你看看还有什么要弄的。',
         '咔嚓咔嚓，声音大了点，见谅。', '我吃我的，你要开始识别随时叫我。'),
        ('啃根胡萝卜歇一歇～', '咔嚓咔嚓，好脆呀～', '甜甜的胡萝卜～', '兔白的小零食时间～', '吃饱了才有力气陪你～',
         '你也休息一下吧～', '小口小口慢慢吃～', '这根胡萝卜好新鲜～', '嚼嚼嚼，真好吃～', '吃完就继续陪着你哦～'),
    ),
    'snack_tea': (
        ('泡了杯茶，站着喝也挺有腔调。', '呼——先喝一口，事情慢慢来。', '热茶在手，再长的视频也不慌。',
         '你要是也渴了，就去倒杯水吧。', '茶是好茶，就是杯子比我爪子还大。', '喝茶的时候适合发呆，别催我。',
         '嘶，烫烫烫……吹两下再喝。', '这一口下去，耳朵都舒展开了。', '下午茶时间，今天不配点心。',
         '喝完这杯，陪你把今天的活干完。', '软件开着，茶泡着，日子就算有着落了。'),
        ('喝口热茶暖暖的～', '呼，好舒服呀～', '茶香香的～', '慢慢喝，不着急～', '你也喝点水吧～', '有点烫，吹一吹～',
         '捧着杯子暖暖爪子～', '兔白的茶歇时间～', '喝完更有精神啦～', '陪你一起歇一会儿～'),
    ),
    'inspect': (
        ('这个模型看着挺猛，回头做字幕肯定靠它！', '嗯……下载要等一小会儿，不急，我帮你看着进度～', '兔白记住它名字了！下回换方案好帮你找！',
         '仔仔细细瞧了一遍——嗯，参数看着挺靠谱的呀！', '凑近看看说明，这不正好对上你平时的需求吗？', '研究完毕：确实实用，适合放进常用列表！',
         '细节鉴定结束！是个扛打的好模型，放心下！', '贴这么近把版本号跟体积都帮你瞄准了～', '哇哦，感觉等下安装好一定比之前快一截！',
         '就挑中这个啦，等下载完就能直接派上用场～'),
        ('这个模型看起来很厉害', '嗯……下载要等一下', '兔白记住它了', '拿着小放大镜认真看一看～',
         '仔细检查完啦，好像很可靠的呢！', '好棒的工具，等下完就能用咯～', '字都看清楚啦，兔白记在心里咯！',
         '哇，感觉这个模型好温柔好好用～', '凑近瞧瞧细节……嗯嗯不错不错！', '以后就拜托这位模型伙伴咯～'),
    ),
    # 2026-12-08: rubbing her head on the pointer, and lying belly up.
    'nuzzle_happy': (
        ('嗯哼，今天的光标手感及格了。', '蹭够了！这份服务费记你账上。', '好啦好啦，头发都被你揉乱了。',
         '舒服……咳，我只是在检查光标有没有静电。', '光标暖烘烘的，再借我靠两秒。', '刚才那几下力道刚好，准你继续上班。',
         '呼——充电完毕，干活！', '头顶的呆毛被你摸得服服帖帖。', '哼，下次摸之前要先打招呼哦。',
         '被摸头这件事……不许截图！'),
        ('嘿嘿，好舒服～', '再摸摸嘛～', '暖暖的，好开心呀～', '头发软软的吧？', '谢谢你陪兔白玩～',
         '蹭一蹭，心情变好啦～', '光标好温柔呀～', '摸摸头，好幸福～', '兔白喜欢这样～', '嘿嘿，耳朵都放松啦～'),
    ),
    'nuzzle_left': (
        ('诶？手怎么跑了，我还没蹭完呢！', '走就走嘛，我才不追……就追一点点。', '摸一半就溜，这算半途而废吧？',
         '哼，光标跑得比我还快。', '好吧，你去忙，我在这儿等着。', '刚靠过去就走了，耳朵白往后贴了。',
         '光标先生，你掉了一只兔子。', '没摸完的部分先记账，回头补上。', '看来那边的按钮比我好玩……',
         '嗯？走了啊……那我自己晃晃。'),
        ('诶，走掉了呀……', '下次再来摸摸哦～', '好吧，你先忙～', '兔白在这里等你～', '呜，还想再蹭一下的……',
         '光标拜拜～', '忙完记得回来呀～', '没关系，兔白不难过～', '那兔白自己玩一会儿～', '嗯……好像被留下了呢～'),
    ),
    'belly': (
        ('翻个面晒晒肚皮，别看！', '躺一会儿，地板凉凉的正好。', '打个滚～这是兔子的高级休息法。',
         '今天的工作量……先躺一下再说。', '咕噜咕噜，滚过来又滚过去。', '肚皮朝天，信任值拉满了哦。',
         '别戳肚子，戳了要收费的。', '翻过来晒一晒，免得长蘑菇。', '躺着看屏幕，视角还挺新鲜。',
         '嘿，倒过来看你的光标也挺顺眼。'),
        ('翻个身～', '躺一下下～', '咕噜咕噜～', '地板凉凉的好舒服～', '打个滚给你看～', '肚皮晒晒太阳～',
         '嘿嘿，滚来滚去～', '兔白躺下啦～', '软软的，躺着真好～', '倒过来看世界～'),
    ),
    'belly_rub': (
        ('哈哈哈痒！住手住手！', '肚子是禁区！……好吧就一下。', '再挠我就要踢腿了！', '痒痒痒，投降投降！',
         '你这是在挠痒痒还是在调试我？', '哎呀，笑得眼镜都歪了！', '不行不行，肚皮怕痒！',
         '嘿嘿……咳，严肃点，在上班呢。', '这一下算你偷袭成功。', '最多再摸三下，三！二！'),
        ('好痒呀～', '嘻嘻嘻～', '肚子痒痒的～', '哈哈，别挠啦～', '轻一点点嘛～', '好舒服又好痒～',
         '兔白要笑出声啦～', '嘿嘿，再一下下～', '呀，被摸肚子了～', '痒得打滚啦～'),
    ),
    'belly_done': (
        ('好，休息结束，起来干活！', '一骨碌爬起来，满血复活。', '滚够了，头发都沾上地板味了。',
         '起来！刚才躺下的事不许说出去。', '嘿咻！重新开机完成。', '躺够啦，看看你在忙什么。', '翻身成功，稳稳站好。',
         '拍拍背，继续营业。', '刚才那几圈滚得还挺标准吧？', '恢复站姿，耳朵也归位了。'),
        ('起来啦～', '嘿咻～站好啦～', '休息好啦～', '滚够了呢～', '精神满满～', '继续陪着你～', '拍拍身上～',
         '站直直～', '好舒服的一会儿～', '兔白回来啦～'),
    ),
    # 2026-12-11 (user: her purr when petted, more ways to play with the pointer)
    'belly_purr': (
        ('咕噜咕噜……这是开机自检的声音，不是撒娇。', '肚子这块，算你摸对地方了。', '好吧，就允许你多摸一会儿。',
         '咕噜……我在思考，别停。', '这个手法，给你打五颗星。', '嗯……字幕的事待会儿再说。',
         '再这样摸下去我要睡着了喔。', '咕噜声是自己冒出来的，不怪我。', '躺平中，勿扰——你除外。',
         '舒服到耳朵都不想竖起来了。'),
        ('咕噜咕噜～', '好舒服呀～', '再摸摸嘛～', '暖乎乎的～', '兔白要睡着啦～', '嗯……好喜欢这样～',
         '肚皮软软的～', '慢慢摸，慢慢摸～', '呼噜……呼噜……', '舒服得不想起来～'),
    ),
    'belly_more': (
        ('嗯？怎么停了？', '还没摸完呢，继续。', '手呢？我还躺着呢。', '就这？再来一点。', '喂，刚才那个再来一次。',
         '停下来是要收费吗？', '我还没喊停呢！', '再摸三下，说好的。', '肚子还在这里，没走。', '加个班嘛，就一下。'),
        ('还要～', '再摸摸嘛～', '怎么不摸啦？', '嗯？还想要～', '再一下下好不好～', '手手回来～', '兔白还没够呢～',
         '别走嘛～', '继续继续～', '肚皮在等你哦～'),
    ),
    'hug': (
        ('抓到了！这个光标归我了。', '抱住，不许跑。', '这样按着我，是想干嘛？', '好吧，抱一下，就一下。',
         '光标被我扣押了。', '按住不放？那我也不放。', '这是拥抱，不是拖拽，记住了。', '安静一会儿……充个电。',
         '嗯，你的手很稳嘛。', '抱紧了，数到三再松开。'),
        ('抱抱～', '暖暖的～', '抓住你啦～', '不放开～', '这样好安心～', '嗯……再抱一会儿～', '光标好温暖～',
         '兔白抱紧啦～', '不许跑哦～', '靠一下下～'),
    ),
    'welcome': (
        ('你回来啦！刚才去哪了？', '哟，终于想起我了！', '回来得正好，我正无聊呢。', '我数到第三百只羊你才回来。',
         '欢迎回来，进度我替你看着呢。', '嘿！这边这边！', '还以为你下班了。', '我在这儿守了好久了！',
         '回来啦？那继续干活！', '刚好，我正想你的光标呢。'),
        ('你回来啦～', '欢迎回来～', '等你好久啦～', '嘿嘿，又见面啦～', '兔白在这里哦～', '回来就好～', '想你啦～',
         '终于回来啦～', '一起继续吧～', '见到你好开心～'),
    ),
    'sniff': (
        ('嗯？这个光标闻起来有加班的味道。', '闻一闻……是刚剪完视频的手。', '咦，有点咖啡味。', '先验个货。嗯，合格。',
         '这是什么？能吃吗？', '闻到字幕的味道了。', '嗅嗅……没有 bug 的味道。', '这个箭头好像刚点过保存。',
         '嗯，熟悉的光标，放行。', '鼻子痒痒的……阿嚏！'),
        ('嗅嗅～', '闻一闻～', '是你的味道～', '香香的～', '这是什么呀？', '嗯……好熟悉～', '鼻子动一动～',
         '小鼻子在工作～', '咦？是光标呀～', '阿嚏～'),
    ),
    'shy': (
        ('别、别靠这么近……', '你盯着我看干嘛啦。', '离脸太近了，会脸红的！', '停！安全距离！',
         '这么近……眼镜都要起雾了。', '慢慢靠过来，是想吓我吗？', '咳，这个距离不太合适吧。', '看够了没有……',
         '我脸上有字幕吗？', '再近我就要躲起来了！'),
        ('好近呀……', '会不好意思的～', '别盯着看嘛～', '脸红红了～', '呜……太近啦～', '躲起来～', '有点难为情～',
         '捂住脸～', '嘿嘿……好近～', '看什么呀～'),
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

    def __init__(self, errands, to: QPointF, face: bool = True):
        self.e, self.to, self.face = errands, QPointF(to), face

    def _begin(self):
        puck, mascot = self.e.puck, self.e.mascot
        self.a = QPointF(puck.pos)
        self.b = puck._clamp(QPointF(self.to))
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
                 hops: int | None = None):
        super().__init__(errands, to, face)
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
        if not self.e.window.rect().adjusted(8, 8, -8, -8).contains(point.toPoint()):
            self.stop()                         # the pointer left the window: she cannot follow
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
        if distance > self.leave:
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
from .bunny_scenes import HOME_SUGGEST_IDLE_S, LOADING, SCENE_GAP_S, SCENES, SUGGEST_GAP_S, SceneErrands  # noqa: E402


class BunnyErrands(PageErrands, SceneErrands, QObject):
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
            on_screen = self.window.isVisible() and not self.window.isMinimized()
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
        if not self.window.rect().contains(point.toPoint()):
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
        if not chat.collapsed or puck.docked or puck.mode != 'rest' or puck.press is not None:
            return False
        if getattr(chat, 'fold_reason', '') not in ('user', 'start'):
            return False                   # folded only while carried: the card is on its way back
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
        if not chat.collapsed or getattr(chat, 'fold_reason', '') not in ('user', 'start') or chat.busy:
            return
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
                if not _visible(card) or self._ours(card):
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
        if context == 'editor':
            # 2026-12-01 (user: in the studio she nearly always slept): many quiet things to do, nap rarer.
            return self.editor_pick()
        mischief = self._mischief()
        if mischief is not None:
            return mischief
        found = self.candidates()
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
            mascot.play('push')
            self._line(self._from_pool('push_try'))
            now = self.clock()
            self.fx.hold(widget, pivot=(1.0 if side > 0 else 0.0, 1.0), angle=9 * side, x=7 * side)
            self.fx.shake(widget, 1.7, now, px=.9, degrees=1.2)
            yield 1.8
            mascot.stop_move('push')
            self.fx.release(widget)
            self.fx.kick(widget, angle=-110 * side, x=-90 * side)            # it springs back at her
            mascot.play('tumble')
            here = self.puck.pos
            yield Hop(self, QPointF(here.x() - 40 * side, here.y()), trot=False, face=False, height=16, hops=1)
            self._line(self._from_pool('push_tumble'))
            yield 1.0
        finally:
            self._cleanup(widget, moves=('push', 'tumble'))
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
            mascot.play('push')
            yield .45

            def fall(index):
                self.fx.kick(line[index], pivot=(1.0 if side > 0 else 0.0, 1.0), angle=250 * side)
                self._sfx('knock', pitch=1.0 + .07 * index)     # each one falls a little higher
            yield Beats(len(line), .13, 0.0, fall)
            mascot.stop_move('push')
            mascot.act('cheer')
            self._line(self._from_pool('domino'))
            yield 1.4
        finally:
            for button in row:
                self.fx.release(button)
            self._cleanup(moves=('push',), prop=False)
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
        if not self._watchable():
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
        return math.hypot(point.x() - head.x(), point.y() - head.y()) <= BAT_REACH * self.mascot.mascot_height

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
        return math.hypot(point.x() - centre.x(), point.y() - centre.y()) > POUNCE_REACH + past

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
            caught = math.hypot(now_at.x() - paws.x(), now_at.y() - paws.y()) < CATCH_RADIUS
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
        if getattr(self.chat, 'fold_reason', '') not in ('user', 'start') or self.context() == 'editor':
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
