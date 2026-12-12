"""Touching 「问问兔白」: what each part of her does when tapped, rubbed or pulled (2026-11-26).

User (2026-11-26): far more and richer interactions, like a character that reacts to everything,
not plain Live2D. From the drafts (``tmp/bunny-physics-drafts-20261126/``), on top of picking her
up (``bunny_puck``):

* rub the top of her head (the pointer going back and forth, no button): she is patted — ears lie
  back, eyes shut, cheeks pink, hearts, she leans into the hand;
* pull an ear: it stretches toward the pointer and she winces; let go and it springs back; pull too
  far and she is lifted by that ear;
* tap a cheek: it squashes, she blushes; three taps in a row and she pouts;
* tap the glasses: they hop and flash; the paws: a high five; the key ring: it spins round;
* wiggle the pointer fast over her paws or face: she is tickled;
* shaken while held, she is dizzy after; the pointer rushing past her makes her jump.

The head and face keep the old tap (``BunnyChat.poke``: a hop and a line or a tip). Her short
lines go through the chat box like a poke's, and only when the chat has nothing else to say.
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QTimer

PAT_TURNS = 3                 # direction changes of a rub within TURN_WINDOW_S that make a pat
TICKLE_TURNS = 5
TURN_WINDOW_S = 1.4
TICKLE_SPEED = 450.0          # px/s of the pointer over her paws or face
PAT_HOLD_S = 0.5              # the pat goes on this long after the pointer stops
LONG_PAT_S = 2.4              # 2026-12-08: one pat this long asks her errands for a belly roll (petted_long)
HEART_EVERY_S = 1.6
CHEEK_TAPS = 3                # taps within CHEEK_WINDOW_S that make her pout
CHEEK_WINDOW_S = 2.5
LINE_GAP_S = 1.0              # at most one touch line this often
EAR_PULL_LIFT = 1.4           # an ear pulled this many ear-lengths past its own lifts her by it
RECENT_HISTORY = 4            # avoid repeating any of the last N lines per interaction
BUMP_LINE_DELAY_MS = 220      # after she comes to rest, her words about the hardest bump

# Dual-style (lively = 活泼调皮, soft = 软萌乖巧) touch/grab/shake/pat pools (>= 10 unique lines each).
TOUCH_POOLS = {
    'ring': (
        (
            '叮铃叮铃～钥匙圈晃得挺清脆吧？',
            '别转啦别转啦，眼珠都要跟着转圈咯。',
            '咔哒咔哒……再拧两圈我就自己溜走哦。',
            '再转下去我要变成桌面小风车起飞了。',
            '干嘛老拨这个铁环，拿来解压啊？',
            '叮当～晃起来是挺好玩，别把我晃晕就行。',
            '喂，挂在环上转，红框眼镜都要滑下来了！',
            '耳朵都被带起一阵风了……再来半圈？算了别转了。',
            '金属环凉凉的，转一下叮铃响一声还不错。',
            '呼呼——行了行了，再转要打结咯。',
        ),
        (
            '叮铃叮铃～',
            '钥匙扣转起来啦～',
            '亮晶晶的好听吗？',
            '转圈圈好像小风车呀～',
            '清脆叮当响，心情也变好咯～',
            '金属环凉凉的，转起来好开心～',
            '挂在钥匙扣上晃呀晃～',
            '轻轻转一下就好啦～',
            '叮当～像不像风铃的声音呀？',
            '哇，转得一闪一闪的～',
        ),
    ),
    'glasses': (
        (
            '叮！推推红框眼镜，真相只有一个～',
            '镜片亮闪闪，待会儿错字别想蒙过去。',
            '__其实不戴眼镜也看得清……__ 干嘛一直点镜框！',
            '扶正！找错字模式随时都能切过来。',
            '别老拿光标弹我镜框，歪了难受死了。',
            '哇哦，刚刚那一下反光是不是特像动画片？',
            '擦擦镜片～这下字儿看着利落多了。',
            '哎哟！再弹眼镜框我就把头扭过去咯！',
            '哼哼，戴上这副红框瞬间像个正经助手吧？',
            '别乱掀啊，眼镜是本体的一部分！',
        ),
        (
            '看清楚了！',
            '红框眼镜闪亮登场～',
            '嘿嘿，我的眼镜好看吧？',
            '擦擦镜片，字都变得好清楚呀～',
            '轻轻推一下眼镜框～',
            '红框眼镜和兔耳朵最配啦！',
            '亮晶晶的反光小特效～',
            '戴上眼镜就可以帮你找错字咯～',
            '眼镜滑下来一点点了，扶一扶～',
            '唔，别把镜框弹歪啦～',
        ),
    ),
    'cheek': (
        (
            '噗！干嘛突然戳脸！',
            '脸颊不是减压捏捏球啊喂！',
            '唔……手感好也不能一直按吧！',
            '再戳一下我真偏头躲开咯。',
            '左戳一下右戳一下，对称强迫症啊？',
            '呼……行吧，只限你轻轻碰两下。',
            '嘟——脸都要被戳扁了，换个地方摸。',
            '哼，就爱拿鼠标戳软脸蛋消遣是吧。',
            '脸热乎乎的，别老伸指头试温度。',
            '干嘛啦！不说话光戳脸算怎么回事！',
        ),
        (
            '噗！',
            '唔……',
            '脸、脸颊！',
            '好痒呀～',
            '软软的吧，嘿嘿～',
            '别戳那么用力嘛～',
            '脸蛋热乎乎的～',
            '呜，小兔纸好坏呀～',
            '像不像刚蒸好的小糯米团子？',
            '再戳一下就要鼓起来了哦～',
        ),
    ),
    'cheek_pout': (
        (
            '喂！连戳三下过分了哦！',
            '哼，我不理你啦！脸都要被你按成面饼了！',
            '一次一根胡萝卜，兔白先拿小本本记账！',
            '停手啊！再戳我就去把你按钮拍倒一排！',
            '不许再点啦！再点真的会生气的！',
            '坏蛋！再戳我就躲到窗口角落不出来咯！',
            '哼……气十秒钟，这十秒自己玩鼠标去！',
            '三连点偷袭算什么本事，摸摸头才对嘛！',
            '脸蛋抗议！今天这片拒绝再营业了！',
            '警告！再点一下涨价成两根胡萝卜，绝不打折！',
        ),
        (
            '哼！不准再戳脸了',
            '脸蛋要被戳扁啦……',
            '再戳就要收费咯，一次一根胡萝卜！',
            '鼓起腮帮子了哦，哼～',
            '连续戳三下太狡猾啦！',
            '呜，兔白的脸都要红透了……',
            '不理你两秒钟……好啦一秒钟。',
            '明明很软，不要老是欺负它嘛～',
            '好痛不至于，就是好害羞呀……',
            '再捏一下下就要躲起来咯～',
        ),
    ),
    'paws': (
        (
            '啪叽！小爪子给你拍一下，算打过招呼了。',
            '来，击个掌，今天算你手气好。',
            '啪！爪垫软乎乎的吧，只能拍这一下哦。',
            '好耶～击掌完毕，继续各忙各的……还是找我聊？',
            '别老抓着小爪子不放，毛要搓乱了。',
            '默契击掌！今天干活记得顺手带我玩。',
            '啪！打中了！力气别使那么大呀。',
            '好耶！快点再来拍一下！',
            '啪叽～感觉力气一下满出来啦！',
            '爪子干净着呢，刚才没踩脏键盘。',
        ),
        (
            '耶！击掌！',
            '啪叽～合作愉快！',
            '干得漂亮！',
            '击掌成功，继续加油呀～',
            '小爪子拍拍，能量满满！',
            '嘿嘿，和小兔纸最合拍啦～',
            '轻轻拍一下，今天也很努力呢！',
            '啪～感觉精神一下子回来咯！',
            '真好，想再击一次掌吗？',
            '小爪子软乎乎的吧～',
        ),
    ),
    'ear': (
        (
            '别偷戳耳尖，痒死了！',
            '呜哇！耳朵灵敏得很，一碰就抖！',
            '耳朵不是天线，拨它也收不到信号！',
            '哼，偷袭长耳朵可是要付摸头赔礼的。',
            '爪子拿开啦，耳尖碰着怪痒的。',
            '呀！猛一下点到耳朵，毛都要炸起来了！',
            '毛茸茸的确实很好摸，也不能老偷偷扒拉！',
            '再拨耳朵我就用大耳朵扫你光标咯。',
            '呜……只能轻轻碰一下，别揪！',
            '抓到你手欠拨我耳朵了啊！',
        ),
        (
            '耳朵好敏感……',
            '呼呼，痒痒的～',
            '轻轻摸一下下就好哦',
            '呜哇，被偷袭到耳朵了～',
            '耳朵抖了一下，好痒呀～',
            '毛茸茸的，别弄乱咯～',
            '耳尖最怕突然被点到了……',
            '像小扇子一样抖一抖～',
            '好啦，只能轻飘飘碰一下哦～',
            '呀，耳朵要藏不住害羞了～',
        ),
    ),
    'tug_warn': (
        (
            '痛痛痛——耳朵不是橡皮筋啊喂！！',
            '喂喂！干嘛扯我耳朵，快松手！！',
            '住手！再拉真的要喊疼给你看咯！',
            '呜哇——要被拽成垂耳兔了啦！！',
            '轻点轻点！耳根都要被你扯红了呜……',
            '别拉了别拉了，刚我不该乱拍按钮行了吧！',
            '疼死啦！这耳朵原装的，扯坏没得换啊！',
            '饶命饶命～先松开耳朵再说话行不行？',
            '救命！有人拿兔耳朵当把手拽！',
            '再扯等下真扑上去抱住你鼠标咬两口哦！',
        ),
        (
            '痛痛痛——耳朵不行！',
            '呜哇，轻一点呀……',
            '耳朵不能这样扯啦……',
            '好痛呀，快松手嘛～',
            '呜……耳根都要被拉红了……',
            '再拉真的要哭出来了哦……',
            '别、别扯耳朵嘛……',
            '坏蛋，欺负兔白的耳朵！',
            '好晕，被扯得站不稳了……',
            '放开耳朵，给你摸摸头好不好？',
        ),
    ),
    'tug_lift': (
        (
            '耳朵要断了啦！！松手松手！！',
            '哪有人只拎一只耳朵就把东西吊起来的！！',
            '救命啊——头皮都要跟着起飞了！！',
            '呜哇——挂耳朵上晃来晃去吓死兔子啦！！',
            '停停停！我要变成单耳螺旋桨了啦！',
            '喂！想拎我就抓钥匙环或者抱一下不行吗！',
            '好高好晃！！快接住啊，脚踩不到地了！',
            '可恶……等落地立刻躺键盘上罢工五分钟！',
            '耳朵抗议！快拉成两米长天线了啦！！',
            '飞起来了但完全笑不出来！快放下来——！',
        ),
        (
            '耳朵要断了啦！',
            '呜哇！被拎起来了……',
            '好痛好高……快放我下来呀！',
            '只拎一只耳朵太犯规了……',
            '救命呀，挂在耳朵上晃来晃去……',
            '呜呜，眼泪都要掉出来了……',
            '慢、慢点放我下来嘛……',
            '再这样耳朵会变好长好长的……',
            '害怕……不敢往下看了……',
            '小兔纸是大坏蛋，就知道欺负人……',
        ),
    ),
    'tug_end': (
        (
            '哼……下次再敢揪耳朵，直接抱住你鼠标不还！',
            '差点扯长两厘米，算你松手得快。',
            '总算落回地面了……揉两下耳朵才算扯平。',
            '呼……幸好还是原装长度，刚才吓我一跳。',
            '下次要抱请拎钥匙圈，谢绝单耳起吊！',
            '哼，差点就想躲到角落不出来啦……这次就算了！',
            '嘶——耳根还有点烫，自己揉揉……',
            '记了一笔：今天被拽耳朵一次，回头顺两口胡萝卜补回来。',
            '哼！以为放手就完了……好吧，摸摸头勉强算了。',
            '咻啪——还算有弹性，毛也没掉几根。',
        ),
        (
            '哼……坏蛋……',
            '呜……揉一揉耳朵才好……',
            '下次不准扯耳朵了哦……',
            '好险，差点被拎走呢……',
            '要摸摸头道歉才原谅你～',
            '耳朵弹回来好疼呀，哼～',
            '呼～总算安全着陆了……',
            '以后要温柔一点对待兔白呀～',
            '揉揉，幸好还毛茸茸的～',
            '原谅你这一次吧……哼～',
        ),
    ),
    'pat': (
        (
            '嘿嘿……好舒服呀，稍微往耳后一点！',
            '唔，今天顺毛手法真不错，别停嘛～',
            '最喜欢被小兔纸摸摸头啦……再来两下！',
            '勉强准你摸三秒钟～……行吧，多摸五秒也可以！',
            '刚蹦跶完累了，这样被摸头真开心呀～',
            '对对，头顶那撮翘起来的呆毛顺手压一下！',
            '呜……本来还想闹别扭的，一摸头就开心了！',
            '就顺着这里轻轻揉一揉，可舒服了～',
            '先说好，摸完这会儿该干活我也会认真帮你的！',
            '嘿嘿，手暖乎乎的，好像晒了太阳一样！',
            '再搓两下头发要翘起来啦……不过好开心～',
            '好啦好啦，算你手巧，今天多让你摸一会儿！',
        ),
        (
            '嘿嘿……',
            '再摸一下下',
            '好舒服～',
            '最喜欢被摸头啦～',
            '耳朵都自动垂下来享福咯～',
            '暖洋洋的，要融化了～',
            '咕噜咕噜……好安心呀～',
            '顺毛顺得心情软绵绵的～',
            '不要停嘛，再来两下～',
            '小兔纸的手好温柔～',
            '感觉一整天的累都被摸走啦～',
            '嘿嘿，头顶呆毛都要开心得晃起来了～',
        ),
    ),
    'tickle': (
        (
            '哈哈哈好痒！！爪子拿开爪子拿开！',
            '呜哇哈哈别挠下巴！！笑得喘不上气啦！',
            '停手啊！再挠都要笑成一团球滚下去了！',
            '停停停！！再挠把你按钮拍得七歪八扭哦！',
            '哈哈救命！手速全拿来挠小兔子痒痒是吧！',
            '笑出眼泪了哈哈哈哈！快把指针移开！',
            '太赖皮了！明明知道最怕爪底和脸颊痒！',
            '喘不过气啦哈哈哈——认输认输别晃了！',
            '哈哈哈够了啦！！再挠真要笑瘫在地上不动了！',
            '好痒呀哈哈！服了服了，先休战十秒钟！',
        ),
        (
            '哈哈哈好痒！不要啦～',
            '呜哇好痒呀哈哈～',
            '停停停！笑不动啦～',
            '哈哈哈救命呀，好痒好痒～',
            '小爪子和脸都很怕痒的呀哈哈哈～',
            '别再晃鼠标了哈哈哈～',
            '要笑得滚来滚去了啦～',
            '哈哈求求放过小兔子吧～',
            '眼角都笑出小泪花啦哈哈哈～',
            '投降投降，彻底笑软了～',
        ),
    ),
    'pick_ring': (
        (
            '哇呀！突然拎起钥匙环要带去哪边？',
            '叮铃叮铃——空运钥匙扣挂件发车了！',
            '倒挂着晃悠还挺凉快，就是视野有点高。',
            '搬去哪儿？别把我挂在没东西好玩的光秃角落啊！',
            '钥匙扣确实是这样拎的没错……晃慢点行不！',
            '双脚离地了～晃呀晃像挂在背包拉链上！',
            '起吊中！下面按钮请自己注意避让～',
            '叮当当～吊在半空巡逻一圈感觉还不赖。',
            '去哪兜风？先说好不准顺手往窗口外甩。',
            '从上往下看，整个窗口小小的挺好玩。',
            '喂！挂在铁环上飘来飘去，眼镜差点飞出去！',
            '抓稳钥匙环咯～看你要把我挪到哪张卡片上。',
        ),
        (
            '被挂起来了～',
            '叮铃叮铃～出发咯！',
            '要去哪里？',
            '晃呀晃呀～好像荡秋千！',
            '哇，从上面看屏幕好宽广呀～',
            '抓紧钥匙圈就不会掉下去啦～',
            '风吹在耳朵上凉飕飕的～',
            '轻飘飘起飞了呢！',
            '这是要带兔白去散步吗～',
            '挂在空中当真钥匙扣啦～',
            '稳稳当当地被拎着走～',
        ),
    ),
    'pick_body': (
        (
            '喂！谁突然拎人后颈啊！',
            '哇啊——起飞咯！放轻点，别乱甩！',
            '干嘛突然把我抱起来？我刚才没踩按钮！',
            '救命！野生桌面挂件被就地抓获啦！',
            '偷袭啊！一点声响都没有就一把抄起来了！',
            '放我下去～我只是在旁边转悠，没打算拆家！',
            '咦？要挪地方提前说一声呗，晃悠死啦！',
            '抓这么紧干嘛，难不成我还能钻进屏幕跑了？',
            '哼，我才不慌……__就是脚踩不着地有点悬__。',
            '被拎住命运的后颈了！行吧行吧，你要搬我去哪儿？',
            '手速好快呀！怎么一下就把我逮住啦！',
            '抗议！未经本人同意擅自挪动看板娘工位！',
        ),
        (
            '哇啊——',
            '放、放我下来！',
            '咦咦？突然被抱住了～',
            '突然飞起来了～',
            '吓了兔白一跳呢！',
            '怎么啦怎么啦，要换个地方坐吗～',
            '软绵绵地被抓起来了～',
            '好高呀，脚丫踩不到地面了！',
            '稳稳接住我哦，不许松手太突然～',
            '被一把捧起来咯～',
            '像小玩偶一样被拎走啦～',
        ),
    ),
    'flip': (
        (
            '头朝下了啦！！快翻回来！！',
            '倒立看屏幕感觉血液全往耳朵里冲了！',
            '眼镜要掉下去了啦！！救命！！',
            '天和地翻了个个儿！快停下快停下！',
            '呜哇——重力怎么突然倒过来长了！',
            '脑袋里刚记的词全要倒洒出来了啊喂！！',
            '两只长耳朵垂成大扫把了啦！',
            '别让我倒挂着看字幕，字全倒着念不通！',
            '这样拎着很难受的啊，赶紧摆正！！',
            '彻底倒置了！快帮我正过来——！',
        ),
        (
            '头朝下了啦！',
            '天旋地转了呜～',
            '要掉下去了啦！',
            '眼镜要滑下来了呜呜～',
            '屏幕整个倒过来了呀！',
            '脑瓜子轰轰的，快正过来～',
            '呜哇，耳朵全部垂下去了！',
            '不要倒着拎兔白嘛～',
            '心跳加速了，赶紧摆正呀！',
            '好怕掉下去，抱紧点……',
        ),
    ),
    'shake': (
        (
            '别晃了啦，脑浆都要被摇匀了！',
            '呜哇停停停！眼睛已经变成蚊香圈了！',
            '住手啊……再摇刚偷吃的零食都要震出来了！',
            '救命啊！！你是把兔子当摇摇乐摇吗！！',
            '停下！！眼前全是星星和残影在乱飘！！',
            '喂！！哪有这么使劲甩小挂件的！！',
            '呜呜天旋地转……看见三个按钮在眼前重影！',
            '晕死啦——快放回桌面上让我靠两秒！！',
            '抗议！！再甩下去等会儿落地要歪着走啦！！',
            '我是钥匙扣不是拨浪鼓啊喂！！快松手！',
            '晕……耳朵都要被甩打成麻花结了……',
            '服了服了彻底头晕！求轻拿轻放啊老板！！',
        ),
        (
            '不要摇了啦～',
            '呜……头好晕呀……',
            '轻轻晃就好啦～',
            '眼冒金星了呜呜……',
            '晃得耳朵都要打结了……',
            '求求停下来呀，晕乎乎的……',
            '要、要转出小漩涡眼睛了……',
            '兔白不是拨浪鼓嘛～轻一点～',
            '停下之后让我坐着缓十秒钟……',
            '天和地混成一团啦呜～',
            '摇得脑海里全在晃荡……',
            '晕了晕了，再摇就要躺平了……',
        ),
    ),
    'hop': (
        (
            '嘿咻！换个边角蹲着。',
            '跳！嗖地一下蹿过去～',
            '这一蹦稳不稳？一点水花都没有。',
            '哒哒哒～去那头看看有没有新动静。',
            '蹦！原地起跳，轻轻松松。',
            '挪个窝～离你光标近一点方便发呆。',
            '瞧好吧，一蹦就上高台！',
            '落地满分，连眼镜框都没晃歪半毫米。',
            '嗖——跨越屏幕一角，巡逻去咯。',
            '蹦过去踩点，看看那边哪个按钮松了。',
        ),
        (
            '嘿咻！',
            '跳～',
            '看我的！',
            '轻飘飘蹦起来啦～',
            '哒哒～跳个小步子！',
            '起跳成功，开心～',
            '小兔子当然很能跳呀！',
            '咻——换个舒服的位置～',
            '蹦蹦跳跳最自在啦～',
            '安全落地准备就绪！',
        ),
    ),
    'bump': (
        (
            '呜哇！撞墙上了！这框也太硬了！',
            '嘶……谁把窗口边界设这么结实的！',
            '砰！脑壳嗡嗡作响，刚才没刹住……',
            '哎哟喂！差点把红框眼镜磕出火花！',
            '撞得耳朵铃铛响，别笑，没看见！',
            '咚！……没事，皮厚耐撞！__其实额头好痛__。',
            '刹车失灵纯属路面太滑，绝对不是我笨！',
            '砰——！还好脸颊软绵绵的帮着缓冲了一下。',
            '痛痛痛！下次扔过来前先看准落点好吧！',
            '撞得晕头转向的，等我蹲在墙角缓五秒！',
        ),
        (
            '呜哇！',
            '痛……',
            '呀！好疼……',
            '呜，撞到边框上了……',
            '砰的一声，小脑袋好晕……',
            '哎呦，撞得眼泪汪汪了……',
            '幸好眼镜没摔坏……',
            '壁咚太用力啦呜～',
            '揉一揉脑门……不疼了不疼了……',
            '下次请把兔白轻轻放下来呀～',
        ),
    ),
}


class _Rub:
    """Direction changes of the pointer moving across her (a rub, a tickle)."""

    def __init__(self):
        self.last_x = None
        self.direction = 0
        self.travel = 0.0
        self.turns = []

    def feed(self, x: float, now: float, min_travel: float) -> int:
        if self.last_x is not None:
            dx = x - self.last_x
            if abs(dx) >= .5:
                sign = 1 if dx > 0 else -1
                if sign != self.direction:
                    if abs(self.travel) > min_travel:
                        self.turns.append(now)
                    self.direction, self.travel = sign, 0.0
                self.travel += dx
        self.last_x = x
        self.turns = [t for t in self.turns if now - t < TURN_WINDOW_S]
        return len(self.turns)

    def reset(self):
        self.last_x, self.direction, self.travel, self.turns = None, 0, 0.0, []


class BunnyTouch:
    def __init__(self, chat):
        self.chat = chat
        self.pat = _Rub()
        self.tickle = _Rub()
        self.patting = False
        self.pat_since, self.long_pat = 0.0, True
        self.heart_at = -9.0
        self.cheek_taps = []
        self.line_at = -9.0
        self.tug = None                # (ear id, moved, said)
        self.hover_at = None           # (x, now) of the last hover move, for its speed
        self.flip_said = False
        self.shake_said = False

    # ------------------------------------------------------------ helpers
    @property
    def mascot(self):
        return self.chat.mascot

    @property
    def life(self):
        mascot = self.mascot
        return mascot.life if mascot is not None else None

    def _now(self) -> float:
        return self.mascot.clock()

    def _free(self) -> bool:
        chat = self.chat
        return not (chat.busy or chat.typer.running or chat._pending)

    def _line(self, text: str, mood: str, chance: float = 1.0):
        """A short line of hers in the chat box (only when it has nothing else going on)."""
        from . import bunny_persona
        now = self._now()
        if random.random() > chance or now - self.line_at < LINE_GAP_S:
            return
        self.line_at = now
        if not self._free():
            self.chat._spoke('喵', 'surprised')
            return
        self.chat._asked = False
        self.chat.say(bunny_persona.BunnyReply(lines=[text], mood=mood))

    def _sfx(self, name: str) -> None:
        from .bunny_sfx import play
        play(self.chat, name)

    def _at_rest(self) -> bool:
        puck = self.chat.puck
        return puck is None or puck.docked or puck.mode == 'rest'

    def _pick(self, lively: tuple, soft: tuple, *, key: str = ''):
        from . import bunny_permissions
        pool = soft if bunny_permissions.current_style() == 'soft' else lively
        recent = self.__dict__.setdefault('_recent_picks', {}).get(key, ()) if key else ()
        choices = [item for item in pool if (item[0] if isinstance(item, tuple) else item) not in recent]
        if not choices and recent:
            choices = [item for item in pool if (item[0] if isinstance(item, tuple) else item) != recent[-1]]
        if not choices:
            choices = list(pool)
        picked = random.choice(choices)
        if key:
            val = picked[0] if isinstance(picked, tuple) else picked
            self._recent_picks[key] = (*recent, val)[-RECENT_HISTORY:]
        return picked

    def _from_pool(self, key: str):
        return self._pick(*TOUCH_POOLS[key], key=key)

    # ------------------------------------------------------------ taps
    def click(self, region: str | None):
        life, mascot = self.life, self.mascot
        if life is None:
            self.chat.poke()
            return
        now = self._now()
        if region == 'ring':
            life.part('ring').spin += random.choice((-1, 1)) * 26
            self._sfx('catch')                     # 2026-11-27: the keychain rings
            mascot.stick('sparkle')
            self._line(self._from_pool('ring'), 'happy', .65)
        elif region == 'glasses':
            life.part('glasses').lift_v -= 420
            life.face(now, flash=True, glare=True)
            self._sfx('sparkle')
            self._line(self._from_pool('glasses'), 'excited', .75)
        elif region in ('cheekL', 'cheekR'):
            side = -1 if region == 'cheekL' else 1
            cheek = mascot.rig_to_widget(368 if side < 0 else 548, 578) - mascot.com_point()
            life.squash.kick(life.carried.angle if life.carried is not None else 0.0, 2.6,
                             (cheek.x(), cheek.y()), now)
            life.lean_target, life.lean_until = -side * .12, now + .35
            life.face(now, blush=1.6, open_=.22)
            self._sfx('pop')                       # a boop on the cheek
            self.cheek_taps = [t for t in self.cheek_taps if now - t < CHEEK_WINDOW_S] + [now]
            if len(self.cheek_taps) >= CHEEK_TAPS:
                self.cheek_taps = []
                mascot.act('pout')
                self._line(self._from_pool('cheek_pout'), 'teasing')
            else:
                self._line(self._from_pool('cheek'), 'shy', .75)
        elif region == 'paws':
            life.part('paws').lift_v -= 520
            mascot.hop()
            mascot.stick('sparkle')
            self._line(self._from_pool('paws'), 'excited')
        elif region in ('earL', 'earR'):
            life.part(region).spin += (-1 if region == 'earL' else 1) * 10
            self._sfx('pip')
            self._line(self._from_pool('ear'), 'shy', .75)
        else:
            self.chat.poke()

    # ------------------------------------------------------------ an ear pulled
    def start_tug(self, ear: str, point: QPointF):
        life = self.life
        if life is None:
            return
        self.tug = [ear, False, False]
        life.tugging = True
        state = life.part(ear)
        state.k_mul, state.limit_mul = 5.0, 1.25

    def update_tug(self, point: QPointF):
        """The pointer at ``point`` (her widget's coordinates) pulls the ear; the ear's tip (a rig
        point) when she should now be lifted by it, else None."""
        from ..design.bunny_physics import PART_BY_ID, wrap
        life, mascot = self.life, self.mascot
        if life is None or self.tug is None:
            return None
        ear = self.tug[0]
        part, state = PART_BY_ID[ear], life.part(ear)
        pivot = mascot.rig_to_widget(*part.pivot)
        vx, vy = point.x() - pivot.x(), point.y() - pivot.y()
        reach = part.length * mascot.scale
        distance = math.hypot(vx, vy)
        if distance > 3:
            self.tug[1] = True
        state.target = max(-1.3, min(1.3, wrap(math.atan2(vy, vx) - part.angle)))
        over = max(0.0, distance - reach)
        state.stretch_target = max(0.0, min(.42, over / reach * .6))
        now = self._now()
        pull = min(1.0, over / (reach * EAR_PULL_LIFT))
        life.lean_target, life.lean_until = max(-.3, min(.3, vx / 240)) * pull, now + .3
        if over > reach * .2:
            life.face(now, closed=.15, open_=.15)
            if not self.tug[2]:
                self.tug[2] = True
                mascot.stick('sweat')
                self._line(self._from_pool('tug_warn'), 'surprised')
        if over > reach * EAR_PULL_LIFT:
            self._end_tug_state()
            self._line(self._from_pool('tug_lift'), 'scared')
            return part.tip
        return None

    def _end_tug_state(self):
        life = self.life
        if self.tug is None or life is None:
            self.tug = None
            return
        state = life.part(self.tug[0])
        state.target, state.k_mul, state.limit_mul, state.stretch_target = 0.0, 1.0, 1.0, 0.0
        life.tugging = False
        life.lean_until = 0.0
        self.tug = None

    def end_tug(self):
        tug = self.tug
        self._end_tug_state()
        if tug is None:
            return
        ear, moved, said = tug
        if not moved:
            self.click(ear)
        elif said:
            QTimer.singleShot(250, lambda: self._line(self._from_pool('tug_end'), 'teasing'))

    # ------------------------------------------------------------ hovering
    def hover(self, event):
        """The pointer moving over her with no button: rubs and tickles."""
        from ..design.bunny_physics import HEAD, region_at
        life, mascot = self.life, self.mascot
        if life is None or not self._at_rest():
            return
        errands = getattr(self.chat, 'errands', None)
        if errands is not None and errands.touchable():
            return                     # 2026-12-08: nuzzling or on her back, the errand reads the pointer
        now = self._now()
        point = QPointF(event.position())
        region = region_at(*mascot.rig_point(point))
        speed = 0.0
        if self.hover_at is not None and now > self.hover_at[1]:
            speed = abs(point.x() - self.hover_at[0]) / max(1e-3, now - self.hover_at[1])
        self.hover_at = (point.x(), now)
        if region == 'head':
            if self.pat.feed(point.x(), now, 8) >= PAT_TURNS or now < life.patted_until:
                if now >= life.patted_until:
                    self._sfx('pat')
                    self._line(self._from_pool('pat'), 'shy')
                    self.pat_since, self.long_pat = now, False
                elif not self.long_pat and now - self.pat_since >= LONG_PAT_S:
                    self.long_pat = True       # 2026-12-08: petted a while, she may roll over for a belly rub
                    if errands is not None:
                        errands.petted_long()
                if now - self.pat_since > .6:
                    # 2026-12-11 (user: petting should sound like a kitten's purr): after her 「mi～」, a
                    # purr for as long as the pointer strokes her head (it fades once the hand stops)
                    from .bunny_sfx import purr
                    purr(self.chat, .45 + .55 * min(1.0, speed / 450.0), sleepy=False)
                life.patted_until = now + PAT_HOLD_S
                head = mascot.rig_to_widget(*HEAD)
                life.lean_target = max(-1.0, min(1.0, (point.x() - head.x()) / 40)) * .1
                life.lean_until = life.patted_until
                if now - self.heart_at > HEART_EVERY_S:
                    self.heart_at = now
                    mascot.stick('heart')
        else:
            self.pat.reset()
        if region in ('paws', 'face'):
            turns = self.tickle.feed(point.x(), now, 6)
            if (speed > TICKLE_SPEED and turns >= TICKLE_TURNS) or now < life.tickled_until:
                if now >= life.tickled_until:
                    self._sfx('giggle')
                    mascot.stick('notes')
                    self._line(self._from_pool('tickle'), 'happy')
                    life.tickled_until = now + 1.8
                else:
                    life.tickled_until = max(life.tickled_until, now + .3)
        else:
            self.tickle.reset()

    def leave(self):
        self.pat.reset()
        self.tickle.reset()
        self.hover_at = None

    # ------------------------------------------------------------ the puck's moments
    def picked_up(self, by_ring: bool):
        self.flip_said = self.shake_said = False
        line = self._from_pool('pick_ring' if by_ring else 'pick_body')
        self._line(line, 'surprised', .55)

    def while_held(self, phys):
        from ..design.bunny_physics import wrap
        if not self.flip_said and abs(wrap(phys.pose.angle)) > 2.3:
            self.flip_said = True
            self._line(self._from_pool('flip'), 'surprised')
        if not self.shake_said and phys.hold is not None and phys.hold.shook:
            self.shake_said = True
            self._line(self._from_pool('shake'), 'scared')

    def hopping_up(self):
        self._line(self._from_pool('hop'), 'happy', .45)

    def bumped(self, power: float):
        """She hit an edge in flight. 2026-12-08 (user: she stutters as she hits a screen edge): a line
        lays out her card or the bubble over her head (6–19 ms measured), so the hardest bump is only
        remembered here and spoken once she rests (``settled``); the hit frame stays as cheap as flying."""
        self.__dict__['_bump'] = max(self.__dict__.get('_bump', 0.0), float(power))

    def settled(self, folded: bool = False):
        """Her flight ended. Folded away, her landing reaction (bunny_errands) speaks for her instead."""
        power, self.__dict__['_bump'] = self.__dict__.get('_bump', 0.0), 0.0
        if power > .6 and not folded:
            def speak():
                try:
                    self._line(self._from_pool('bump'), 'surprised', .55)
                except RuntimeError:               # her chat closed meanwhile
                    pass
            QTimer.singleShot(BUMP_LINE_DELAY_MS, speak)

    def startle(self):
        """The pointer rushed past her on the card."""
        mascot = self.mascot
        if mascot is None or not self._at_rest() or not self._free():
            return
        mascot.act('startled')
        mascot.hop()
        self.chat._spoke('呀', 'surprised')


__all__ = ['BunnyTouch']
