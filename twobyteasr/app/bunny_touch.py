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
            '叮铃一声，钥匙圈响得挺脆吧？',
            '别转了，眼珠要跟着绕圈了。',
            '再拧两圈我可自己溜了啊。',
            '再转我要变风车起飞了！',
            '老拨铁环，拿我解压呢？',
            '晃起来还行，别把我晃晕。',
            '喂，眼镜都要滑下来了！',
            '耳朵都被带起风了……行了停。',
            '铁环凉凉的，转一下还挺响。',
            '停停，再转要打结了。',
        ),
        (
            '叮铃叮铃～',
            '钥匙圈转起来了。',
            '听着挺清脆的。',
            '晃得像小风车。',
            '叮当一声，挺好听的～',
            '铁环凉凉的。',
            '挂在上面晃呀晃。',
            '轻轻转一下就好。',
            '像风铃一样～',
            '转得一闪一闪的。',
        ),
    ),
    'glasses': (
        (
            '推下镜框，错字别想躲。',
            '镜片刚擦亮，看字清楚得很。',
            '其实不戴也能看清…… 别老弹镜框！',
            '扶正，找错字模式随时开。',
            '别拿光标弹我眼镜，歪了难受。',
            '刚才那下反光挺帅吧？',
            '擦一下镜片，字看着利落多了。',
            '再弹镜框我把头扭过去了啊！',
            '戴上红框是不是像个正经助手了？',
            '别乱掀，眼镜是本体一部分。',
        ),
        (
            '看清楚了。',
            '红框眼镜扶正了～',
            '眼镜……好看吗？',
            '擦完镜片，字清楚多了。',
            '轻轻推一下镜框。',
            '眼镜和耳朵还挺配的。',
            '镜片闪了一下～',
            '戴好眼镜帮你找错字。',
            '滑下来一点，扶一下。',
            '别把镜框弹歪了呀。',
        ),
    ),
    'cheek': (
        (
            '干嘛突然戳脸！',
            '脸颊不是解压球啊喂。',
            '手感好也不能一直按吧？',
            '再戳我偏头躲了啊。',
            '左一下右一下，强迫症啊？',
            '行吧，只准轻碰两下。',
            '脸要被戳扁了，换个地儿。',
            '就爱拿鼠标戳我消遣是吧。',
            '脸热乎的，别老试温度。',
            '不说话光戳脸算怎么回事！',
        ),
        (
            '噗……',
            '唔……',
            '脸、脸颊……',
            '有点痒～',
            '软软的吧。',
            '别戳太用力。',
            '脸有点热了。',
            '别老戳我嘛……',
            '戳扁了怎么办。',
            '再戳我要鼓嘴了～',
        ),
    ),
    'cheek_pout': (
        (
            '连戳三下过分了啊！',
            '哼，不理你了，脸都快按成面饼了。',
            '一次一根胡萝卜，记账上了。',
            '停手！再戳我去拍倒你按钮。',
            '不许再点了，真生气了啊。',
            '再戳我躲角落不出来了。',
            '气十秒，这十秒你自己玩鼠标去。',
            '三连点偷袭算什么，摸头才对。',
            '脸蛋抗议，今天先不营业了！',
            '再点涨价两根胡萝卜，不打折。',
        ),
        (
            '哼，不准再戳脸了。',
            '脸要被戳扁了……',
            '再戳要收费的，一根胡萝卜。',
            '鼓起腮帮子了，哼～',
            '连戳三下太狡猾了。',
            '脸都红了……',
            '不理你两秒……算了一秒。',
            '别老欺负我的脸嘛。',
            '不疼，就是有点不好意思……',
            '再捏我就躲起来了。',
        ),
    ),
    'paws': (
        (
            '啪，击个掌，算打过招呼了。',
            '来，击掌，今天手气不错。',
            '爪垫软吧，只准拍这一下。',
            '击掌完事，继续干活还是聊天？',
            '别抓着爪子不放，毛要搓乱。',
            '默契击掌！干活记得带我。',
            '拍中了，力气小点啊！',
            '再来拍一下！',
            '啪叽，力气满回来了。',
            '爪子干净着呢，没踩脏键盘。',
        ),
        (
            '击掌！',
            '啪叽，合作愉快～',
            '干得好。',
            '击掌完了，继续加油。',
            '拍一下，精神多了。',
            '跟小兔纸挺合拍的～',
            '轻轻拍一下。',
            '啪，感觉缓过来了。',
            '还想再击一次吗？',
            '爪子软软的吧～',
        ),
    ),
    'ear': (
        (
            '别偷戳耳尖，痒！',
            '耳朵敏得很，一碰就抖。',
            '耳朵不是天线，拨它也没信号。',
            '偷袭耳朵要摸头赔礼的。',
            '拿开，耳尖碰着怪痒的。',
            '猛一下点耳朵，毛都炸起来了！',
            '好摸也不能老偷偷扒拉。',
            '再拨我用耳朵扫你光标了啊。',
            '只能轻碰一下，别揪！',
            '抓到了，又手欠拨我耳朵。',
        ),
        (
            '耳朵好敏感……',
            '呼，有点痒～',
            '轻轻碰一下就好。',
            '被偷袭到耳朵了。',
            '耳朵抖了一下，痒～',
            '别把毛弄乱了。',
            '耳尖最怕突然被点到……',
            '忍不住抖了抖。',
            '只能轻轻碰一下哦。',
            '耳朵藏不住了……',
        ),
    ),
    'tug_warn': (
        (
            '痛痛痛，耳朵不是橡皮筋！',
            '干嘛扯我耳朵，快松手！',
            '住手！再拉真喊疼了！',
            '要被拽成垂耳兔了！',
            '轻点，耳根都要扯红了……',
            '别拉了，刚我不该拍按钮行了吧。',
            '疼死了！这耳朵原装的，没得换！',
            '饶命，先松手再说话行不？',
            '救命，有人拿兔耳朵当把手拽！',
            '再扯我扑上去咬你鼠标了啊。',
        ),
        (
            '痛……耳朵不行！',
            '呜哇，轻一点……',
            '耳朵不能这样扯。',
            '好痛，快松手！',
            '耳根都要拉红了……',
            '再拉真的要哭了……',
            '别扯耳朵嘛……',
            '欺负我的耳朵！',
            '被扯得站不稳了……',
            '松开耳朵，给你摸头好不好？',
        ),
    ),
    'tug_lift': (
        (
            '耳朵要断了，松手松手！',
            '哪有人只拎一只耳朵吊起来的！',
            '救命，头皮都要跟着起飞了！',
            '挂耳朵上晃来晃去吓死我了！',
            '停停停，要变单耳螺旋桨了！',
            '想拎就抓钥匙环，别揪耳朵！',
            '好高好晃，脚踩不着地了。',
            '等落地我躺键盘上罢工五分钟。',
            '快拉成两米长天线了！',
            '飞起来了但笑不出来，快放下！',
        ),
        (
            '耳朵要断了！',
            '呜哇，被拎起来了……',
            '好痛好高，快放我下来！',
            '只拎一只耳朵太犯规了……',
            '救命，挂在耳朵上晃……',
            '眼泪都要出来了……',
            '慢点放我下来……',
            '耳朵会被拉长好多……',
            '害怕，不敢往下看！',
            '总欺负我……',
        ),
    ),
    'tug_end': (
        (
            '哼，下回再揪耳朵，我抱住鼠标不还！',
            '差点扯长两厘米，算你松手快。',
            '总算落地了，揉两下才算扯平。',
            '呼，还好还是原装长度。',
            '下次要拎抓钥匙圈，谢绝单耳起吊。',
            '差点躲角落不出来了……这次算了。',
            '嘶，耳根还热着呢，自己揉揉。',
            '记账上了，回头拿两根胡萝卜抵。',
            '以为松手就完了？摸下头勉强算了。',
            '还好有弹性，毛也没掉。',
        ),
        (
            '哼……',
            '揉一揉耳朵才好……',
            '下次不准扯耳朵了。',
            '好险，差点被拎走。',
            '摸下头道歉我才原谅你。',
            '弹回来好疼……',
            '呼，总算落地了～',
            '以后轻一点嘛。',
            '揉揉，还好毛茸茸的。',
            '这次先原谅你吧……',
        ),
    ),
    'pat': (
        (
            '挺舒服的，往耳后挪一点。',
            '今天顺毛手法行啊，别停。',
            '被小兔纸摸头还挺顺心的，再来两下。',
            '准你摸三秒……行吧，多加五秒。',
            '刚逛累了，摸头正好歇会儿。',
            '头顶那撮翘毛顺手压一下。',
            '本来想闹别扭，一摸头又算了。',
            '就顺着这儿揉，舒服。',
            '先说好，摸完该干活我照样靠谱。',
            '手暖乎乎的，像晒了太阳。',
            '再搓头发要翘起来了……不过行吧。',
            '算你手巧，今天多给摸会儿。',
        ),
        (
            '嘿嘿……',
            '再摸一下。',
            '好舒服～',
            '喜欢被摸头。',
            '耳朵自己垂下来了～',
            '暖洋洋的，很安心。',
            '呼……好放松。',
            '顺毛顺得心情软下来了。',
            '别停，再来两下～',
            '小兔纸的手很轻。',
            '累意好像被摸走了一点。',
            '头顶那撮毛都开心得晃了～',
        ),
    ),
    'tickle': (
        (
            '哈哈哈好痒！爪子拿开！',
            '别挠下巴，笑得喘不上气了！',
            '停手，再挠要笑成球滚下去了！',
            '停停停，再挠我拍歪你按钮了！',
            '救命，手速全用来挠我痒痒是吧！',
            '笑出眼泪了，快把指针移开！',
            '赖皮，明知道爪底和脸颊怕痒。',
            '喘不过气了哈哈哈，认输认输。',
            '够了够了，真要笑瘫了。',
            '服了服了，休战十秒。',
        ),
        (
            '哈哈哈好痒，别挠了！',
            '呜哇好痒呀～',
            '停停停，笑不动了！',
            '救命，好痒好痒……',
            '爪子和脸都怕痒的哈哈哈～',
            '别再晃鼠标了！',
            '要笑得滚来滚去了。',
            '放过我吧哈哈哈～',
            '眼角都笑出泪了……',
            '投降投降，笑软了。',
        ),
    ),
    'pick_ring': (
        (
            '哇，突然拎钥匙环要带我去哪？',
            '叮铃叮铃，空运挂件发车。',
            '吊着晃还挺凉快，就是有点高。',
            '搬去哪儿？别扔光秃秃的角落啊。',
            '钥匙扣这么拎没错……晃慢点行不！',
            '脚离地了，像挂在背包拉链上。',
            '起吊中，下面按钮自己让开。',
            '吊半空巡一圈还不错。',
            '去哪兜风？不准往窗口外甩啊。',
            '从上往下看，窗口小了一圈。',
            '喂，晃太快眼镜要飞了！',
            '抓稳环了，看你要挪我去哪。',
        ),
        (
            '被挂起来了～',
            '叮铃叮铃，出发了。',
            '要去哪里？',
            '晃呀晃，像荡秋千～',
            '从上面看屏幕好宽。',
            '抓紧钥匙圈就不会掉。',
            '风吹耳朵凉飕飕的。',
            '轻飘飘飞起来了。',
            '带我去散步吗～',
            '挂空中当真钥匙扣了。',
            '稳稳被拎着走。',
        ),
    ),
    'pick_body': (
        (
            '喂！谁突然拎后颈！',
            '起飞了！放轻点别乱甩！',
            '干嘛突然抓我？刚没踩按钮！',
            '救命，桌面挂件被就地抓获！',
            '偷袭啊，一点声没有就抄起来了！',
            '放我下去，我就转悠转悠，没拆家。',
            '挪地方提前说一声呗，晃死了。',
            '抓这么紧干嘛，我还能钻屏幕跑了？',
            '我才不慌……就是脚踩不着地有点悬。',
            '被拎后颈了，行吧，搬我去哪？',
            '手速够快的，一下就逮住了。',
            '抗议！擅自挪动助手工位！',
        ),
        (
            '哇啊……',
            '放、放我下来！',
            '突然被抱起来了。',
            '飞起来了～',
            '吓我一跳！',
            '怎么了，要换地方坐吗？',
            '被抓起来了……',
            '好高，脚踩不到地！',
            '稳稳接住我，别突然松手。',
            '被捧起来了～',
            '像玩偶一样被拎走了。',
        ),
    ),
    'flip': (
        (
            '头朝下了！快翻回来！',
            '倒立看屏幕，血全往耳朵冲了！',
            '眼镜要掉了，救命！',
            '天地翻个儿了，快停下！',
            '重力怎么倒过来了！',
            '刚记的词全要倒洒出来了！',
            '两只耳朵垂成扫把了。',
            '倒着看字幕全念不通。',
            '这样拎着难受，赶紧摆正。',
            '倒过来了，帮我正回来。',
        ),
        (
            '头朝下了！',
            '天旋地转的……',
            '要掉下去了！',
            '眼镜要滑下来了……',
            '屏幕整个倒过来了！',
            '脑袋嗡嗡的，快正过来。',
            '耳朵全垂下去了。',
            '别倒着拎我嘛……',
            '心跳好快，快摆正！',
            '怕掉下去，抱紧点……',
        ),
    ),
    'shake': (
        (
            '别晃了，脑浆要摇匀了！',
            '停停停，眼睛变蚊香圈了！',
            '住手，刚吃的零食要震出来了！',
            '救命，拿兔子当摇摇乐呢！',
            '停下，眼前全是重影！',
            '哪有这么使劲甩挂件的！',
            '看见三个按钮在晃……',
            '晕死了，快放回桌面让我靠两秒。',
            '再甩落地要歪着走了。',
            '我是钥匙扣，不是拨浪鼓。',
            '耳朵都要甩打结了……',
            '服了服了，求轻拿轻放。',
        ),
        (
            '不要摇了……',
            '头好晕呀……',
            '轻轻晃就好。',
            '眼冒金星了……',
            '耳朵都要打结了。',
            '停下来吧，晕乎乎的！',
            '眼睛要转出漩涡了……',
            '我不是拨浪鼓，轻一点。',
            '停下让我缓十秒……',
            '天和地混一块了！',
            '脑袋里全在晃。',
            '晕了，再摇真要躺下了……',
        ),
    ),
    'hop': (
        (
            '嘿咻，换个角蹲着。',
            '跳！蹿过去。',
            '这蹦得稳不稳，一点不晃。',
            '去那头看看有没有新动静。',
            '原地起跳，轻松。',
            '挪个窝，离光标近点。',
            '瞧好，一蹦上高台！',
            '落地稳，镜框都没歪。',
            '跨过屏幕一角，巡逻去。',
            '蹦过去瞅瞅哪个按钮松了。',
        ),
        (
            '嘿咻。',
            '跳～',
            '看这边。',
            '轻轻蹦起来了。',
            '跳一小步～',
            '起跳成功。',
            '兔子本来就很能跳。',
            '换个舒服的位置～',
            '蹦蹦跳跳挺自在的。',
            '落地站稳了。',
        ),
    ),
    'bump': (
        (
            '呜哇！撞墙了，这框太硬了！',
            '谁把窗口边设这么结实的！',
            '砰！脑壳嗡嗡的，没刹住……',
            '哎哟，差点把眼镜磕出火花！',
            '撞得耳朵响，别笑！',
            '没事，耐撞！其实额头好痛。',
            '刹车失灵是地太滑，才不是我笨。',
            '还好脸缓冲了一下。',
            '痛痛痛，下次扔之前看准落点行不！',
            '撞晕了，蹲墙角缓五秒。',
        ),
        (
            '呜哇！',
            '痛……',
            '好疼……',
            '撞到边框上了。',
            '砰一下，脑袋好晕……',
            '撞得眼泪汪汪的。',
            '还好眼镜没坏……',
            '撞太用力了！',
            '揉揉脑门，不疼了。',
            '下次轻轻放我下来吧……',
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
        if self.chat.nest.asleep or random.random() > chance or now - self.line_at < LINE_GAP_S:
            return
        self.line_at = now
        if not self._free():
            self.chat._spoke('喵', 'surprised')
            return
        if self.chat.nest.out:                 # the column is for talking: this one goes over her head
            self.chat.mutter(text, mood)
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
