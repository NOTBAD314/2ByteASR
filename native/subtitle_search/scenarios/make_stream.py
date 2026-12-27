"""The stream the scenario tests ask about: a real Studio project, written by the Studio's own classes.

    python scenarios/make_stream.py        (from the repository's environment; it writes scenarios/stream.2byteproj)

Every line is: start seconds + length, speaker, caption ID, text. The errors in the text are the kinds recognizers make;
most of the misheard names come from the repository's game_profiles.json.
"""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

CAPTIONS = """
5.0+2.4 兔 open 大家晚上好，欢迎来到兔白的直播间
8.0+2.0 兔 today 今天我们来玩洛克王国
10.4+2.2 鹿 trad 終於開始了，我等了三十分鐘
13.0+1.6 杰 hello 嗨嗨嗨
15.0+3.0 兔 dimo1 这位是迪莫，我们的第一只精灵
18.2+2.6 兔 dimo2 迪莫是一个光系的精灵，很可爱
21.0+1.4 鹿 cute 真的好可爱啊
24.0+2.4 兔 dimo_err 底墨现在是十五级
27.0+1.8 杰 lv15 15级有点低吧
30.0+2.6 兔 grass 我们先去抓一只喵喵
34.0+2.0 兔 scratch 喵喵用了抓挠
36.5+1.2 鹿 laugh1 哈哈哈哈
38.0+2.2 杰 kick 飞踢！飞踢！快用飞踢
41.0+2.0 兔 skill_err 用抽汁把它绑住
43.4+1.6 鹿 what 什么技能？
46.0+2.4 兔 bossin 前面就是第二阶段的boss
49.0+2.2 杰 boss2 BOSS 二階段血量好厚
52.0+2.0 兔 hp50 还有百分之五十的血
54.5+1.8 鹿 hp50b 50%了 加油
57.0+2.6 兔 quietly 我跟你们说一个秘密
60.0+1.2 兔 joke 其实我昨天掉到湖里了
61.8+1.4 鹿 laugh2 笑死我了
63.4+1.2 杰 laugh3 哈哈哈哈哈哈
68.0+2.0 兔 self 哈哈哈你们别笑
74.0+2.4 兔 money 这个皮肤要一万五千块
77.0+1.8 杰 money2 15000？太贵了吧
80.0+1.6 鹿 money3 1.5万也有人买
83.0+2.0 兔 kaidan1 兄弟们准备好了吗
86.0+1.6 鹿 ready 准备好了
90.0+1.8 兔 split1 接下来就是最难的火焰
91.8+1.6 兔 split2 冲锋环节了，大家小心
95.0+2.0 杰 zhongmo 周末地什么时候出
98.0+2.2 兔 zhongmo2 终末地好像下个月公测
101.0+2.0 鹿 jixing 你骑行买了吗
104.0+2.0 兔 jixing2 纪行我买了大的
110.0+2.0 兔 kaidan2 兄弟们准备好了吗
114.0+2.2 杰 near1 我刚才看到针叶寻灵了
117.0+2.0 兔 near2 哪里哪里，在草路那边吗
121.0+2.0 杰 tone 他用的是致盲技能
124.0+2.0 鹿 tone2 智能手机都没这么灵
128.0+2.4 兔 catgirl 猫宫又奈新皮肤也不错
131.0+1.8 杰 catgirl2 猫又永远的神
134.0+2.0 鹿 eous Eous 好可爱，绝区零的邦布
138.0+2.2 兔 eng 这波 critical hit 打得漂亮
141.0+2.0 杰 eng2 CRITICAL！暴击了
145.0+2.2 兔 comma 等等,我先存个档
148.0+2.2 鹿 comma2 好的，没问题。
151.0+2.4 杰 number 服务器在线人数 1,234,567 人
155.0+2.0 兔 heping 和平精英我也玩
158.0+2.0 鹿 variant 裡面還有一個寶箱
161.0+1.8 兔 variant2 里面还有一个宝箱
165.0+2.0 兔 locked 迪莫的技能表我已经校对过了
168.0+2.2 兔 confirmed 迪莫进化之后更强
171.0+2.0 兔 manual 迪莫你快上啊
174.0+2.2 兔 ass {\\an8}迪莫{\\i1}大招{\\i0}来了
178.0+2.4 兔 math 伤害公式是 $a+b$，a 是攻击
182.0+2.0 导 track_locked 导播说迪莫该休息了
186.0+1.8 兔 kaidan3 兄弟們準備好了嗎
190.0+2.0 兔 homo 我们来看一下他的势力
193.0+2.0 杰 homo2 他的视力真好
196.0+2.0 鹿 homo3 这是实力问题
200.0+2.0 兔 word cat 和 category 不一样
203.0+2.0 兔 quit 今天先到这里吧
206.0+2.2 杰 thanks 谢谢大家的礼物
209.0+2.0 兔 dimo_last 迪莫跟大家说再见
212.0+1.6 鹿 bye 拜拜
214.0+1.6 杰 bye2 掰掰
""".strip().splitlines()

SPEAKERS = {'兔': ('S01', '兔白'), '鹿': ('S02', '小鹿'), '杰': ('S03', '阿杰'), '导': ('S04', '导播')}
# id, kind, start, end, confirmed: marks on the clock, without a speaker, as the Studio keeps them.
SOUNDS = [('n1', 'laugh', 61.6, 65.0, True), ('n2', 'applause', 141.2, 144.0, False), ('n3', 'music', 0.0, 4.8, True),
          ('n4', 'laugh', 146.9, 147.8, False)]
TRANSLATIONS = {'dimo1': 'This is Dimo, our first spirit', 'boss2': 'The second phase boss has so much HP',
                'eng': 'That critical hit was beautiful', 'dimo_last': 'Dimo says goodbye to everyone'}


def build():
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    cues = []
    for line in CAPTIONS:
        when, who, name, text = line.split(' ', 3)
        start, length = (round(float(v) * 1000) for v in when.split('+'))
        cues.append(StudioCue(id=name, start_ms=start, end_ms=start + length, text=text, speaker_id=SPEAKERS[who][0]))
    project = SubtitleProject(media=StudioMedia(path='stream.mp4', duration_ms=220_000), cues=cues,
                              speakers=[StudioSpeaker(id=i, name=n) for i, n in SPEAKERS.values()])
    project.project_id = 'scenario-stream'
    project.created_at = project.updated_at = '2026-01-01T00:00:00+00:00'
    project.generation_metadata['language'] = {'requested': 'zh', 'code': 'zh'}
    project.generation_metadata['translation_records'] = {
        'version': 1, 'target': 'en',
        'records': {k: {'text': v, 'target': 'en', 'origin': 'manual', 'status': 'done'} for k, v in TRANSLATIONS.items()}}
    project.studio_state.update(
        locked_cue_ids=['locked'], locked_speakers=['S04'], review_confirmations={'confirmed': {'text': True}},
        manual_caption_text={'manual': '迪莫你快上啊'},
        sound_event_notes=[dict(id=i, kind=k, start_ms=round(a * 1000), end_ms=round(b * 1000), confirmed=c) for i, k, a, b, c in SOUNDS])
    return project


if __name__ == '__main__':
    out = Path(__file__).with_name('stream.2byteproj')
    out.write_text(json.dumps(build().to_dict(), ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print(out, len(CAPTIONS), 'captions')
