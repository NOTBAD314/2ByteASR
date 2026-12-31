import inspect
import json
import pytest
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights

CASES = {
    'A': ['我以為這道門是出口。', '結果門後是售票口。', '還得再買一張票。'],
    'B': [],
    'C': ['如果不動就不會被發現。', '原來我才是警衛。', '今天算我曠工吧。'],
    'D': ['這張椅子坐著真舒服。', '屁股下面在倒數。', '快把它搬走。'],
}


def sample(lines):
    p = SubtitleProject(media=StudioMedia(path='fixture.mp4', duration_ms=90000), cues=[
        StudioCue(str(i), 20000+i*2500, 22200+i*2500, text) for i, text in enumerate(lines)])
    p.validate()
    return p


@pytest.mark.parametrize('key', ['D', 'B', 'A', 'C'])
def test_route(key, tmp_path):
    words = {'B': ['刷屏666']*90, 'C': ['笑死我了', '反轉了', '自己抓自己', '警衛還能曠工']*10}.get(key, [])
    xml = tmp_path/'reaction.xml'
    xml.write_text('<i>'+''.join(f'<d p="{26+i*.04},1">{t}</d>' for i,t in enumerate(words))+'</i>', 'utf8')
    kw = {}
    if key == 'D' and 'audio_peaks' in inspect.signature(analyze_highlights).parameters:
        kw['audio_peaks'] = [(i*250, .9 if 93 <= i <= 95 else .04) for i in range(360)]
    r = analyze_highlights(sample(CASES[key]), danmaku_path=str(xml) if words else '', runtime_settings={}, **kw)
    cuts = [x.clip_range for x in r['candidates']]
    print(json.dumps([key, r['llm_status'], cuts, r.get('signals')], ensure_ascii=False))
    assert cuts == ([] if key == 'B' else [(20000, 27200)])
    if key == 'C':
        assert 3000 <= r['signals']['delay_ms'][0] <= 5500
        assert any(row['raw_time_ms'] == 26000 for row in r['candidates'][0].evidence if row['kind']=='danmaku')
