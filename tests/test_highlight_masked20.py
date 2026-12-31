"""Sealed-key synthetic challenge. The detector gets only anonymous sources."""
import inspect
import json
import random
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights

# Timings shared by every case, distractors included.
INPUTS = [
    (['我保證這裡絕對安全。','結果安全門把我關在外面。','大家先把我放進去。'], [], False),
    (['接下来看看左边菜单。','点开第二个按钮。','把亮度调到中间。'], ['打卡打卡！！']*60, False),
    (['明明是我在追小偷。','没想到他在给我带路。','这下还得给他小费。'], ['哈哈哈','带路还行','笑死我了','导游上线']*10, False),
    (['這台電梯好像壞了。','它正在橫著走。','讓我看看窗外。'], [], True),
    (['今天播放背景音乐。','这是第二首曲子。','我们继续听。'], [], False),
    (['这次我一定能跳过去。','结果我把桥拆了。','现在谁也过不去了。'], ['怎么回去','全都困住了','笑死我了']*14, True),
    (['这边是本期的目录。','下一页是提问时间。','先看看第一页。'], [], 'click'),
    (['大家先把材料放在桌上。','我去开一下灯。','继续往下看。'], [], True),
]


def test_masked(tmp_path):
    rows = []
    order = list(range(len(INPUTS)))
    random.Random(713).shuffle(order)
    for key in order:
        lines, words, sound = INPUTS[key]
        p = SubtitleProject(media=StudioMedia(path='masked.mp4',duration_ms=75000), cues=[
            StudioCue(str(i), 30000+i*2300, 32000+i*2300, t) for i,t in enumerate(lines)])
        p.validate()
        xml = tmp_path/'input.xml'
        xml.write_text('<i>'+''.join(f'<d p="{36+i*.05},1">{t}</d>' for i,t in enumerate(words))+'</i>', 'utf8')
        opts = {}
        if 'audio_peaks' in inspect.signature(analyze_highlights).parameters:
            opts['audio_peaks'] = [(i*250, .75 if sound and (i==132 or sound is True and i==133)
                                     else .06) for i in range(300)]
        result = analyze_highlights(p, runtime_settings={}, danmaku_path=str(xml) if words else '', **opts)
        rows.append((key, [c.clip_range for c in result['candidates']]))
    keyset = {0,2,3,5}
    hits = sum(k in keyset and (30000,36600) in cuts for k,cuts in rows)
    false = sum(sum(bool(c) for c in cuts) for _, cuts in rows)-hits
    print('masked', json.dumps(dict(rows=rows,hits=hits,misses=len(keyset)-hits,false=false)))
    assert all(len(cuts)<=1 for _,cuts in rows)
    if 'audio_peaks' in inspect.signature(analyze_highlights).parameters:
        assert hits == 4 and false <= 1
