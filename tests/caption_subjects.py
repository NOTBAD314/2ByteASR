"""Subjects a caption is asked for, each with the kind of answer an AI gives. Written by hand: no provider was called.

They cover the acceptance list of 2026-12-31: each subject keeps its own things, colours, face, particles and pace,
and none is turned into another work's scene. test_caption_subjects.py reads them; the headed look uses the same ones.
"""


def look(light, metal, deep, energy, accent, **rest):
    return dict(light=light, metal=metal, deep=deep, energy=energy, accent=accent, **rest)


def moves(*parts, **rest):
    return dict(rest, parts=[dict(zip(('i', 'action', 'at', 'span', 'turn', 'pulse'), (i, *p))) for i, p in enumerate(parts)])


MINECRAFT = dict(subject='我的世界像素風格', text='方塊世界，出發', layers=[
    dict(kind='blocks', role='focus', map=['1112221', '1233321', '1234321', '1123211', '.11211.'],
         paint=['eeeEEEe', 'eEEEEEe', 'eEElEEe', 'eeEEEee', '.eeeee.'], side=['mmmmmmm', 'mmdmmmm', 'mmmmdmm', 'mdmmmmm', '.mmdmm.'], y=-34),
    dict(kind='blocks', map=['.3.', '343', '.3.'], paint=['.E.', 'EeE', '.E.'], side=['.e.', 'eme', '.e.'], cell=17, x=-214, y=-78),
    dict(kind='pixels', rows=['EEeeEEee', 'eEeeeeEe', 'eddeedde', 'EddeEdde', 'eeeddeee', 'eEddddee', 'eeddddEe', 'eedeedee'], cell=12, x=228, y=-88)],
    style=look('#FFFFFF', '#8A5A34', '#2A2119', '#6BAA3C', '#F6D24A', face='pixel', finish='step', plate='none', layout='crown', size=92,
               spacing=2, edge=5, atmosphere='voxel', amount='few', effects=[]),
    score=moves(('fall', 0, .7), ('fall', .2, .6), ('scale', .4, .4), build=760, resolve=420, feel='step', entry='drop', exit='drop', textAt=.25))

STARDEW = dict(subject='《星露谷物语》像素风字幕', text='今天去钓鱼吧', layers=[
    dict(kind='pixels', role='focus', rows=[
        '....................mm......', '..................mm........', '.....aaaa.......mm..........', '....aAAAAa....mm..l.........',
        '...aAllAAAa.mm.....l........', '..aaaaaaaaaam.......l.......', '...lllllll..........l.......', '...ldlldll..........l.......',
        '...lllllll..........a.......', '..EeeeeeeeE.......eeeee.....', '.EeeeeeeeeeE....eelllllee...', '.mmmmmmmmmmm..eeeeeeeeeeeee.'], cell=13, y=-46),
    dict(kind='pixels', rows=['.a.a.', 'aaaaa', 'aaaaa', '.aaa.', '..a..'], cell=9, x=252, y=-120, rim=True)],
    style=look('#FFF3D0', '#B5763A', '#4A2412', '#5FA8C4', '#E46A5C', face='pixel', finish='plain', plate='step', size=88, spacing=2, edge=2,
               atmosphere='off', effects=[]),
    score=moves(('draw', 0, .6), ('float', .5, .4), build=620, resolve=360, feel='step', entry='type', exit='fade', textAt=.3))

POKEMON = dict(subject='宝可梦像素风格', text='就决定是你了', layers=[
    dict(kind='pixels', role='focus', rows=['....aaaa....', '..aalaaaaa..', '.aalaaaaaaa.', '.aaaaaaaaaa.', 'aaaaddddaaaa', 'dddddlldddd.',
                                           'lllldllldlll', 'llllddddllll', '.llllllllll.', '.lllllllLLl.', '..llllLLLl..', '....llll....'], cell=15, y=-50),
    dict(kind='pixels', rows=['...ee', '..ee.', '.eeee', '..ee.', '.ee..', '.e...'], cell=13, x=-190, y=-60),
    dict(kind='pixels', rows=['...ee', '..ee.', '.eeee', '..ee.', '.ee..', '.e...'], cell=13, x=190, y=-60)],
    style=look('#FFFFFF', '#D9DEE8', '#24306B', '#FFD51F', '#EE3B3B', face='pixel', finish='offset', size=94, spacing=3, edge=4, atmosphere='pixel',
               amount='few', effects=['sparks']),
    score=moves(('spin', 0, .55), ('scale', .5, .3), ('scale', .56, .3), build=520, resolve=300, feel='bounce', entry='surge', exit='collapse', textAt=.35))

OCEAN = dict(subject='海洋科普字幕，深海与海浪', text='座头鲸会唱歌', layers=[
    dict(kind='flow', lines=[[[-420, 40], [-210, 4], [0, 46], [210, 2], [420, 38]]], n=3, width=20, gap=30, ink='metal', glow='light', opacity=.8),
    dict(kind='path', role='focus', fill='energy', ink='none',
         d='M-250 -46C-190 -130 -40 -150 70 -104C130 -80 176 -58 214 -84C206 -112 220 -140 258 -150C250 -118 262 -98 292 -92C262 -70 240 -62 222 -44C170 0 60 34 -60 24C-150 18 -226 -4 -250 -46Z'),
    dict(kind='path', fill='light', ink='none', opacity=.85, d='M-240 -36C-160 -8 -60 4 40 -8C-20 22 -190 24 -240 -36Z'),
    dict(kind='path', ink='light', line=3, d='M-150 -118C-156 -170 -190 -176 -206 -160M-150 -118C-144 -172 -112 -182 -92 -164'),
    dict(kind='flare', n=8, r=5, inner=4, x=-178, y=-54, fill='deep', ink='none')],
    style=look('#F2FBFF', '#2F7FA3', '#0B2A3C', '#4FB3CF', '#FFC9A3', face='sans', titleFace='xiaowei', finish='plain', size=96, spacing=8, edge=2.5,
               atmosphere='tide', amount='some', glow='none', effects=['sheen']),
    score=moves(('draw', 0, .7), ('float', .12, .6), ('float', .18, .55), ('draw', .5, .4), ('scale', .5, .2), build=1050, resolve=620, feel='soft',
                entry='rise', exit='fade', textAt=.35))

VLOG = dict(subject='海浪 Vlog，夏天的水波感', text='去看海吧', layers=[
    dict(kind='path', role='focus', fill='accent', ink='none', d='M-78 -20A78 78 0 1 1 78 -20Z', y=-30),
    dict(kind='flow', lines=[[[-330, 0], [-165, -26], [0, 6], [165, -24], [330, 4]]], n=3, width=9, gap=24, ink='energy', glow='light', y=0)],
    style=look('#FFFFFF', '#8ED6E6', '#2A7C96', '#48C3D9', '#FFB26B', titleFace='xiaowei', face='serif', finish='gradient', size=104, spacing=12, edge=2,
               atmosphere='off', effects=[]),
    score=moves(('lift', 0, .6), ('draw', .2, .6), build=820, resolve=480, feel='soft', entry='wipe', exit='wipe', textAt=.3))

GREEN = dict(subject='青綠山水，水墨國畫', text='只此青綠', layers=[
    dict(kind='path', gradient=['energy', 'metal', 'light'], gradientAngle=90, ink='none', opacity=.75, d='M-420 60C-330 -40 -270 -90 -220 -40C-180 -110 -110 -170 -50 -80C-10 -30 40 -20 90 60Z'),
    dict(kind='path', role='focus', gradient=['accent', 'energy', 'light'], gradientAngle=90, ink='none',
         d='M-120 70C-60 -20 0 -120 60 -186C90 -150 110 -90 150 -60C190 -100 230 -130 262 -96C310 -40 360 20 430 70Z'),
    dict(kind='brush', ink='metal', strokes=[[[60, -186, 2], [92, -120, 6], [84, -40, 4], [116, 30, 1]], [[262, -96, 2], [270, -40, 5], [306, 20, 1]]], dry=.6),
    dict(kind='brush', ink='metal', strokes=[[[-440, 74, 1], [-150, 64, 5], [180, 78, 6], [440, 66, 1]]], dry=.7, wash=.6)],
    style=look('#FBF6E6', '#2F6B62', '#1E3A34', '#3E9C8C', '#1F7A8C', titleFace='zhuque', face='serif', finish='plain', size=118, spacing=10, edge=2,
               atmosphere='off', effects=[]),
    score=moves(('draw', 0, .7), ('draw', .12, .7), ('draw', .4, .4), ('draw', .3, .6), build=1300, resolve=700, feel='soft', entry='wipe', exit='fade', textAt=.4))

INK = dict(subject='纯黑白留白水墨', text='山高水长', layers=[
    dict(kind='brush', role='focus', ink='deep', strokes=[
        [[-300, 60, 3], [-210, -30, 20], [-120, -120, 30], [-70, -150, 8], [-10, -70, 24], [70, 10, 10]],
        [[10, 20, 3], [100, -50, 14], [160, -80, 20], [240, -10, 9], [310, 50, 2]]], dry=.75, wash=.8),
    dict(kind='brush', ink='metal', strokes=[[[-340, 90, 1], [-100, 80, 6], [120, 96, 4], [350, 84, 1]]], dry=.8)],
    style=look('#FFFFFF', '#8A8A88', '#111111', '#444444', '#666666', titleFace='zhimang', face='serif', finish='dry', size=124, spacing=8, edge=2.5,
               atmosphere='ink', amount='few', effects=[]),
    score=moves(('draw', 0, .8), ('draw', .3, .6), build=1200, resolve=600, feel='soft', entry='fade', exit='fade', textAt=.45))

JAPANESE = dict(subject='日系清爽，浅底深字', text='早上好呀', layers=[
    dict(kind='path', role='focus', fill='energy', ink='none', d='M-150 20C-120 -70 -40 -110 60 -112C40 -30 -40 22 -150 20Z', x=-40),
    dict(kind='path', ink='light', line=2.4, d='M-150 20C-90 -30 -20 -76 60 -112', x=-40),
    dict(kind='flare', n=5, r=44, inner=20, fill='accent', ink='none', x=120, y=-50),
    dict(kind='flare', n=12, r=11, inner=8, fill='deep', ink='none', x=120, y=-50)],
    style=look('#2F3B45', '#A9C7D0', '#FBF8F1', '#8CC3B5', '#F2A7A0', titleFace='zhuque', face='sans', finish='plain', plate='soft', size=84, spacing=8,
               edge=0, atmosphere='off', effects=[], glow='none'),
    score=moves(('draw', 0, .6), ('draw', .25, .5), ('spin', .4, .4), ('scale', .55, .3), build=560, resolve=360, feel='soft', entry='rise', exit='fade', textAt=.25))

SAKURA = dict(subject='賽博朋克櫻花，霓虹與枯枝', text='夜之城的春天', layers=[
    dict(kind='chronograph', r=150, sweep=120, opacity=.7, ink='metal', y=-30),
    dict(kind='brush', ink='metal', strokes=[[[-330, 70, 9], [-180, 0, 8], [-40, -40, 6], [90, -120, 3]], [[-120, -20, 5], [-80, -100, 3], [-20, -150, 1]], [[-20, -50, 5], [120, -30, 4], [240, -80, 1]]], dry=.3),
    dict(kind='flare', role='focus', n=5, r=70, inner=28, fill='energy', ink='light', line=2, x=92, y=-120),
    dict(kind='flare', n=5, r=42, inner=17, fill='energy', ink='accent', line=2, x=-22, y=-150),
    dict(kind='flare', n=5, r=48, inner=19, fill='accent', ink='light', line=2, x=236, y=-84),
    dict(kind='matrix', bits=['1010110010', '0110101101', '1101001011'], pitch=11, ink='accent', x=-250, y=-90)],
    style=look('#FFF1FA', '#7A5CFF', '#14061F', '#FF4FA3', '#32E6FF', face='slant', finish='gradient', size=100, spacing=4, edge=4, tilt=-6,
               atmosphere='signal', amount='some', glow='beam', effects=['sheen', 'echo']),
    score=moves(('spin', 0, .6), ('draw', .05, .6), ('scale', .4, .4, 24), ('scale', .5, .35), ('scale', .55, .35), ('draw', .4, .4), build=820, resolve=460,
                feel='snap', entry='slice', exit='cut', textAt=.3, launch='slash', pulseMs=1400))

CRYSTAL = dict(subject='科幻水晶，折射光', text='晶核啟動', layers=[
    dict(kind='dial', r=170, n=24, ink='metal', opacity=.6, y=-30),
    dict(kind='path', role='focus', gradient=['light', 'energy', 'metal'], gradientAngle=60, ink='light', line=2, bevel=.9, d='M0 -200L62 -96L40 60L-40 60L-62 -96Z'),
    dict(kind='path', gradient=['energy', 'metal'], ink='light', line=1.6, bevel=.7, d='M96 -120L132 -56L112 62L58 62L70 -60Z'),
    dict(kind='path', gradient=['energy', 'metal'], ink='light', line=1.6, bevel=.7, d='M-104 -140L-68 -58L-58 62L-116 62L-136 -64Z'),
    dict(kind='arc', r=210, sweep=70, ink='accent', line=3, angle=60, y=-30), dict(kind='arc', r=210, sweep=70, ink='accent', line=3, angle=-120, y=-30)],
    style=look('#F1FBFF', '#5F86C6', '#0A1430', '#6CF0FF', '#C79BFF', face='sans', finish='glass', size=104, spacing=10, edge=3, atmosphere='dust',
               amount='some', glow='scan', effects=['sheen']),
    score=moves(('spin', 0, .7, 40), ('lift', .1, .5, 0, True), ('lift', .22, .5), ('lift', .28, .5), ('draw', .4, .4), ('draw', .46, .4), build=960, resolve=520,
                feel='soft', entry='focus', exit='collapse', textAt=.38, pulseMs=1800))

FAST = dict(subject='短影音快節奏大字', text='衝啊', seconds=.8, layers=[
    dict(kind='path', role='focus', fill='energy', ink='none', d='M-260 -10L-60 -90L-90 -40L250 -120L60 0L110 -30L-260 -10Z'),
    dict(kind='path', fill='metal', ink='none', d='M-210 40L-20 -10L-50 26L220 -30L40 56L70 34Z')],
    style=look('#FFFFFF', '#FF5A36', '#111111', '#FFD23F', '#33C1FF', face='black', finish='offset', size=132, spacing=0, edge=5, tilt=-8, atmosphere='off',
               effects=['echo']),
    score=moves(('blade', 0, .6), ('blade', .15, .6), build=240, resolve=160, feel='snap', entry='surge', exit='cut', textAt=.05))

GRAFFITI = dict(subject='街头涂鸦字幕，喷漆', text='今晚开练', layers=[
    dict(kind='print', role='focus', d='M-300 30L-210 -110L-120 -40L-40 -150L40 -50L150 -140L190 -30L310 -70L240 60L-240 70Z', fill='metal', under='accent', shift=[12, 9], dots='light', grain=13),
    dict(kind='brush', ink='energy', strokes=[[[-260, 84, 6], [-60, 66, 13], [160, 82, 10], [290, 60, 3]]], dry=.5)],
    style=look('#FFFFFF', '#8A2BE2', '#1A1A1A', '#39FF88', '#FF3DA5', face='black', finish='step', size=116, spacing=1, edge=5, tilt=-5, atmosphere='pop',
               amount='some', effects=[]),
    score=moves(('scale', 0, .5), ('draw', .3, .5), build=480, resolve=300, feel='bounce', entry='slice', exit='scatter', textAt=.2))

DRAGONFLY = dict(subject='昆虫复眼科普', text='蜻蜓的眼睛', layers=[
    dict(kind='path', fill='metal', ink='none', opacity=.7, d='M20 -60C120 -170 280 -190 380 -150C290 -110 140 -60 20 -40Z', mirror=True),
    dict(kind='compound', role='focus', r=74, pitch=12, ink='energy', x=-62, y=-40), dict(kind='compound', r=74, pitch=12, ink='energy', x=62, y=-40),
    dict(kind='path', fill='accent', ink='none', d='M-22 10L22 10L14 84L-14 84Z')],
    style=look('#FFFFFF', '#7FAF5A', '#1F2A16', '#C6E04A', '#E89A3C', face='sans', finish='plain', size=92, spacing=6, edge=3, atmosphere='off', effects=[]),
    score=moves(('float', 0, .6), ('scale', .2, .5), ('scale', .28, .5), ('draw', .4, .4), build=700, resolve=420, feel='soft', entry='fade', exit='fade', textAt=.3))

ALL = dict(minecraft=MINECRAFT, stardew=STARDEW, pokemon=POKEMON, ocean=OCEAN, vlog=VLOG, green_landscape=GREEN, ink=INK, japanese=JAPANESE,
           cyber_sakura=SAKURA, crystal=CRYSTAL, fast=FAST, graffiti=GRAFFITI, dragonfly=DRAGONFLY)
