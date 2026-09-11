"""Authored revision of the three rejected examples, not a generator fallback."""
from pathlib import Path
import argparse,json,re,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
OUT=ROOT/'examples/web-themes/balatro-material-20260911'

def write(p,value):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')

def tr(s,p,a,b,start=0,end=1,ease='power2.out',**extra):
    return dict(selector=s,phase=p,start=start,end=end,ease=ease,**{'from':a,'to':b},**extra)

def type_layers(extra=''):
    return '<div class="lettering"><span class="ink" data-semantic-text="true">{{text}}</span><span class="type-grain" aria-hidden="true">{{text}}</span><span class="type-scan" aria-hidden="true">{{text}}</span>'+extra+'</div>'

COMMON='''
.wt-cue{position:absolute;inset:0;pointer-events:none}
.object{position:absolute;transform-style:flat}
.lettering{position:absolute;display:grid;place-items:center;white-space:nowrap;text-align:center}
.lettering span{grid-area:1/1;font-family:var(--wt-font);font-size:var(--wt-size);line-height:1.16;font-weight:400;font-synthesis:none;letter-spacing:0;white-space:nowrap;display:block}
.ink{position:relative;z-index:2;color:#eeddba}
.type-grain,.type-scan{position:relative;z-index:3;color:transparent;-webkit-text-fill-color:transparent;background-clip:text;-webkit-background-clip:text;pointer-events:none}
.type-grain{background-image:repeating-linear-gradient(0deg,transparent 0px 3px,rgba(24,16,8,.8) 3px 4px);opacity:.16}
.type-scan{background-color:#fff1c5;clip-path:inset(38% 0% 48% 0%);opacity:.55}
.micro{font:400 15px var(--wt-font);letter-spacing:2px}
.chips-stack{position:absolute;width:36px;height:25px}
.chips-stack i{position:absolute;left:0;width:29px;height:9px;border-radius:50%;border:2px solid #91a9ab;background:#365a68;box-shadow:0 3px 0 #233d47}
.chips-stack i:first-child{top:10px}.chips-stack i:last-child{top:0;left:3px}
.mult-flame{display:inline-block;width:14px;height:17px;background:#a14742;clip-path:polygon(0% 100%,10% 40%,35% 65%,50% 0%,65% 50%,86% 27%,100% 100%)}
.foil-shimmer{position:absolute;pointer-events:none;background:linear-gradient(110deg,transparent 15%,rgba(255,238,173,.35) 40%,rgba(215,154,163,.28) 52%,rgba(155,191,167,.25) 61%,transparent 84%)}
.crt-local{position:absolute;inset:0;pointer-events:none;background:repeating-linear-gradient(0deg,transparent 0px 3px,rgba(8,12,9,.16) 3px 4px)}
'''

def definitions():
    a_html='''<div class="object a-dealer"><div class="a-deck"><div class="a-back back-one"></div><div class="a-back back-two"></div></div><div class="card-slider"><div class="a-stock"><div class="a-border"></div><div class="a-corner joker-mark">J<span>♦</span></div><div class="a-corner a-bottom">J<span>♦</span></div><div class="a-print">'''+type_layers()+'''</div><div class="a-footer micro">JOKER <span>EDITION 01</span></div><div class="a-stamp"><div class="chips-stack"><i></i><i></i></div><div class="mult-flame"></div></div><div class="foil-shimmer"></div></div><div class="a-faceback"></div></div></div>'''
    a_css='''
.a-dealer{left:340px;top:809px;width:1240px;height:206px;perspective:1400px}
.a-deck{position:absolute;left:0;top:-9px;width:184px;height:210px}
.a-back{position:absolute;inset:0;border-radius:13px;background:repeating-linear-gradient(45deg,transparent 0px 7px,rgba(221,179,147,.23) 7px 9px,transparent 9px 14px),#773335;border:7px solid #dfcaaa;box-shadow:inset 0 0 0 3px #8b4a43,0 5px 0 #45362c}
.back-one{transform:rotate(-12deg);left:-17px;top:-4px}.back-two{transform:rotate(-5deg);left:-4px;top:0}
.card-slider{position:absolute;left:30px;top:0;width:1210px;height:190px;transform-origin:10% 60%}
.a-stock{position:absolute;inset:0;border-radius:14px;border:3px solid #cbb396;background:repeating-linear-gradient(23deg,rgba(121,79,48,.033) 0px 1px,transparent 1px 5px),linear-gradient(112deg,#f1dfb9,#e9d1a7 68%,#d9bb90);box-shadow:0 3px 0 #f7e6c7,0 7px 0 #cbb291,0 10px 0 #41302a,0 14px 17px rgba(25,17,12,.30);overflow:hidden}
.a-border{position:absolute;inset:12px;border:2px solid #934d49;border-radius:9px;box-shadow:inset 0 0 0 4px #e8cfa8,inset 0 0 0 5px #b58669}
.a-corner{position:absolute;left:24px;top:22px;color:#803734;font:400 37px var(--wt-font);line-height:34px}.a-corner span{display:block;font-size:31px}.a-bottom{left:auto;top:auto;right:24px;bottom:20px;transform:rotate(180deg)}
.a-print{position:absolute;left:85px;right:85px;top:25px;height:122px}.a-print .lettering{inset:0}.a-print .ink{color:#763638;text-shadow:1px 1px 0 #b68b68}.a-print .type-grain{background-image:repeating-linear-gradient(0deg,transparent 0px 4px,rgba(246,222,180,.9) 4px 5px);opacity:.24}.a-print .type-scan{background-color:#b87951;opacity:.34}
.a-footer{position:absolute;bottom:19px;left:102px;right:145px;color:#956749;font-size:13px;letter-spacing:5px}.a-footer span{float:right;font-size:11px;letter-spacing:3px}
.a-stamp{position:absolute;right:103px;bottom:15px;width:70px;height:30px}.a-stamp .chips-stack{left:0;top:0;transform:scale(.68)}.a-stamp .mult-flame{position:absolute;right:0;bottom:8px;width:10px;height:13px}
.a-stock .foil-shimmer{left:0;top:0;width:370px;height:100%;opacity:.3}
.a-faceback{position:absolute;inset:0;border-radius:13px;border:8px solid #e6d2ad;background:repeating-linear-gradient(45deg,transparent 0px 7px,rgba(222,178,146,.32) 7px 9px,transparent 9px 14px),#753538;box-shadow:inset 0 0 0 4px #a46f58;opacity:0}
'''
    a_tracks=[tr('.a-deck','build',{'rotation':-5,'opacity':0},{'rotation':0,'opacity':1},0,.24),
        tr('.card-slider','build',{'rotationY':-76,'rotation':-6,'scaleX':.16,'y':-42},{'rotationY':0,'rotation':0,'scaleX':1,'y':0},0,1,'power3.out'),
        tr('.a-faceback','build',{'opacity':1},{'opacity':0},.30,.57,'none'),
        tr('.a-print','build',{'clipPath':'inset(0% 100% 0% 0%)'},{'clipPath':'inset(0% 0% 0% 0%)'},.20,.88),
        tr('.type-grain','breathe',{'backgroundPositionY':0},{'backgroundPositionY':10},0,1,'steps(5)',repeat=3),
        tr('.type-scan','breathe',{'clipPath':'inset(0% 0% 88% 0%)'},{'clipPath':'inset(88% 0% 0% 0%)'},0,1,'none',repeat=2),
        tr('.foil-shimmer','breathe',{'x':0},{'x':800},0,1,'sine.inOut',repeat=1,yoyo=True),
        tr('.a-print','resolve',{'clipPath':'inset(0% 0% 0% 0%)'},{'clipPath':'inset(0% 100% 0% 0%)'},0,.7,'power2.in'),
        tr('.a-faceback','resolve',{'opacity':0},{'opacity':1},.18,.6),
        tr('.card-slider','resolve',{'rotationY':0,'rotation':0,'scaleX':1,'y':0},{'rotationY':-74,'rotation':-9,'scaleX':.14,'y':-18},0,1,'power3.in'),
        tr('.a-dealer','resolve',{'opacity':1},{'opacity':0},.78,1)]

    b_html='''<div class="object b-mint"><div class="b-case card-slider"><div class="b-edge"></div><div class="b-band micro"><span class="joker-mark">JOKER</span><span>GOLD EDITION</span><div class="chips-stack"><i></i><i></i></div><i class="mult-flame"></i></div><div class="b-imprint">'''+type_layers()+'''</div><div class="crt-local"></div><div class="b-stud stud-one"></div><div class="b-stud stud-two"></div></div><div class="b-coin"><div class="b-rim"><div class="b-die"><b>$</b><span class="micro">LUCKY</span></div><div class="foil-shimmer"></div><i class="b-shine"></i></div></div><div class="b-strike"></div></div>'''
    b_css='''
.b-mint{left:333px;top:806px;width:1254px;height:213px;perspective:1200px}
.b-case{position:absolute;left:118px;right:0;top:10px;height:180px;background:repeating-linear-gradient(0deg,rgba(166,115,56,.08) 0px 1px,transparent 1px 4px),linear-gradient(100deg,#34281c,#241f17 65%,#38281b);border:3px solid #917343;border-radius:20px 10px 10px 20px;box-shadow:inset 0 0 0 4px #17150f,inset 0 0 0 5px #795931,0 6px 0 #17140e,0 10px 0 #5c4126,0 16px 16px rgba(14,11,6,.34);overflow:hidden}
.b-edge{position:absolute;top:8px;left:10px;right:10px;height:3px;background:linear-gradient(90deg,#635032,#be9960,#5a4529);opacity:.7}
.b-band{position:absolute;left:125px;right:25px;top:14px;height:24px;color:#9b8158;font-size:13px;letter-spacing:4px;display:flex;gap:24px}.b-band span:nth-child(2){margin-left:auto;font-size:11px;letter-spacing:2px}.b-band .chips-stack{position:relative;transform:scale(.52);width:25px;top:-2px}.b-band .mult-flame{position:relative;top:0px;width:10px;height:15px}
.b-imprint{position:absolute;left:125px;right:40px;top:43px;height:115px}.b-imprint .lettering{inset:0}.b-imprint .ink{color:#e5ba6b;text-shadow:0 3px 0 #81522c,1px 4px 0 #0c0b08}.b-imprint .type-grain{background-image:repeating-linear-gradient(0deg,transparent 0px 2px,rgba(53,31,9,.95) 2px 4px,transparent 4px 7px);opacity:.2}.b-imprint .type-scan{background-color:#fff0ba;opacity:.72}
.b-case .crt-local{opacity:.3}.b-stud{position:absolute;right:18px;width:6px;height:6px;background:#997646;box-shadow:0 2px 0 #0a0906;border-radius:50%}.stud-one{top:16px}.stud-two{bottom:14px}
.b-coin{position:absolute;left:10px;top:-12px;width:217px;height:217px;perspective:800px;transform-origin:50% 50%}
.b-rim{position:absolute;inset:0;border-radius:50%;border:5px solid #ae8040;background:repeating-conic-gradient(#a97935 0deg 5deg,#e0b965 5deg 10deg);box-shadow:0 5px 0 #6b4827,0 9px 0 #33281a,0 13px 18px rgba(14,10,5,.40);overflow:hidden}
.b-die{position:absolute;inset:13px;border-radius:50%;border:4px solid #edcc81;background:radial-gradient(ellipse at 35% 20%,#e2c37b,#bd8d48 65%,#9f7137);box-shadow:inset 0 0 0 4px #986932,inset 0 0 0 6px #d9ad5d,inset 0 7px 12px rgba(51,29,6,.23)}
.b-die b{position:absolute;inset:11px 0 0;display:flex;justify-content:center;font:400 115px var(--wt-font);color:#604624;text-shadow:1px 2px 0 #e6ca8a}.b-die span{position:absolute;bottom:21px;left:0;right:0;text-align:center;color:#79552d;font-size:13px;letter-spacing:5px}
.b-rim .foil-shimmer{left:-90px;top:0;width:145px;height:100%;opacity:.75}.b-shine{position:absolute;right:35px;top:20px;width:23px;height:23px;background:#fff0bf;clip-path:polygon(43% 0%,57% 0%,57% 40%,100% 40%,100% 60%,57% 60%,57% 100%,43% 100%,43% 60%,0% 60%,0% 40%,43% 40%);opacity:.85}
.b-strike{position:absolute;left:198px;top:17px;width:6px;height:165px;background:linear-gradient(transparent,#ffe5a3 28% 65%,transparent);opacity:0}
'''
    b_tracks=[tr('.b-case','build',{'clipPath':'inset(0% 100% 0% 0%)'},{'clipPath':'inset(0% 0% 0% 0%)'},.2,.94),
        tr('.b-coin','build',{'rotationY':-78,'scaleX':.35,'scaleY':.35,'y':-63},{'rotationY':0,'scaleX':1,'scaleY':1,'y':0},0,.64,'power3.out'),
        tr('.b-imprint','build',{'clipPath':'inset(0% 100% 0% 0%)'},{'clipPath':'inset(0% 0% 0% 0%)'},.32,1,'steps(12)'),
        tr('.b-strike','build',{'x':0,'opacity':1},{'x':975,'opacity':0},.3,1,'power2.out'),
        tr('.type-scan','breathe',{'clipPath':'inset(0% 0% 84% 0%)'},{'clipPath':'inset(84% 0% 0% 0%)'},0,1,'none',repeat=3),
        tr('.type-grain','breathe',{'backgroundPositionY':0},{'backgroundPositionY':14},0,1,'steps(7)',repeat=4),
        tr('.foil-shimmer','breathe',{'x':0},{'x':270},0,1,'none',repeat=3),
        tr('.b-shine','breathe',{'opacity':.18,'scaleX':.7,'scaleY':.7},{'opacity':.88,'scaleX':1,'scaleY':1},0,1,'sine.inOut',repeat=5,yoyo=True),
        tr('.b-imprint','resolve',{'clipPath':'inset(0% 0% 0% 0%)'},{'clipPath':'inset(0% 100% 0% 0%)'},0,.76,'steps(10)'),
        tr('.b-case','resolve',{'clipPath':'inset(0% 0% 0% 0%)'},{'clipPath':'inset(0% 100% 0% 0%)'},.14,.9,'power2.in'),
        tr('.b-coin','resolve',{'rotationY':0,'scaleX':1,'scaleY':1,'y':0},{'rotationY':78,'scaleX':.25,'scaleY':.25,'y':28},.2,1,'power3.in'),
        tr('.b-mint','resolve',{'opacity':1},{'opacity':0},.8,1)]

    ghosts='<span class="type-ghost ghost-top" aria-hidden="true">{{text}}</span><span class="type-ghost ghost-bottom" aria-hidden="true">{{text}}</span>'
    c_html='''<div class="object c-tv"><div class="c-depth"></div><div class="c-cabinet"><div class="c-bezel"><div class="c-glass card-slider"><div class="c-osd micro"><span class="joker-mark">JOKER TV</span><span>16 BIT</span></div><div class="c-screen-type">'''+type_layers(ghosts)+'''</div><div class="c-noise"></div><div class="crt-local"></div><div class="c-reflection foil-shimmer"></div><div class="c-signal"><div class="chips-stack"><i></i><i></i></div><div class="mult-flame"></div></div></div><div class="c-powerline"></div></div><div class="c-controls"><div class="c-knob knob-one"><i></i></div><div class="c-knob knob-two"><i></i></div><div class="c-led"></div><div class="c-vent"></div></div></div></div>'''
    c_css='''
.c-tv{left:334px;top:773px;width:1252px;height:254px}
.c-depth{position:absolute;inset:12px -8px -10px 12px;background:linear-gradient(90deg,#1c201b,#141915 80%,#30362a);border-radius:53px 28px 32px 48px;box-shadow:0 7px 15px rgba(7,11,8,.4)}
.c-cabinet{position:absolute;inset:0;background:repeating-linear-gradient(17deg,rgba(141,147,109,.035) 0px 1px,transparent 1px 4px),linear-gradient(110deg,#65684d,#3c4535 42%,#4d533d 83%,#343e31);border:3px solid #858a68;border-bottom:8px solid #202b22;border-right:8px solid #263024;border-radius:46px 26px 30px 46px;box-shadow:inset 0 2px 0 #a0a081,inset 0 -3px 0 #535c41}
.c-bezel{position:absolute;left:19px;right:122px;top:15px;bottom:16px;background:#101b15;border:6px solid #28352a;border-radius:55px / 38px;box-shadow:0 2px 0 #85866a,inset 0 4px 0 #090f0b;overflow:hidden}
.c-glass{position:absolute;inset:5px 7px;border-radius:48px / 30px;background:radial-gradient(ellipse at 50% 30%,#28352b,#15241c 60%,#0c1811 100%);overflow:hidden;transform-origin:50% 50%}
.c-osd{position:absolute;left:32px;right:35px;top:16px;color:#7c996e;font-size:12px;letter-spacing:3px;display:flex;justify-content:space-between}.c-osd span:last-child{color:#a8af77}
.c-screen-type{position:absolute;left:32px;right:32px;top:48px;bottom:33px}.c-screen-type .lettering{inset:0}.c-screen-type .ink{color:#c4df9e;text-shadow:1px 0 0 #babb72,-1px 0 0 #678e73,0 0 3px rgba(190,217,141,.3)}.c-screen-type .type-grain{background-image:repeating-linear-gradient(0deg,transparent 0px 3px,rgba(9,33,15,.82) 3px 5px),repeating-linear-gradient(90deg,transparent 0px 3px,rgba(11,40,17,.36) 3px 4px);opacity:.3}.c-screen-type .type-scan{background-color:#e9efb6;opacity:.8}
.type-ghost{position:relative;z-index:4;color:#94bfa1;opacity:0;clip-path:inset(18% 0% 64% 0%)}.ghost-bottom{color:#d4bf84;clip-path:inset(68% 0% 16% 0%)}
.c-noise{position:absolute;inset:-20px;background-image:repeating-conic-gradient(rgba(207,231,167,.37) 0% 25%,transparent 0% 50%);background-size:5px 3px;opacity:.065;mix-blend-mode:screen}.c-glass .crt-local{z-index:5;opacity:.6}.c-reflection{inset:0;background:linear-gradient(164deg,rgba(181,194,144,.12),transparent 24% 72%,rgba(185,201,150,.035) 86%,transparent);border-radius:50%;opacity:.8}
.c-signal{position:absolute;left:36px;bottom:7px;right:35px;height:18px;border-bottom:2px solid #354b31}.c-signal .chips-stack{left:0;top:-7px;transform:scale(.43);transform-origin:0% 50%}.c-signal .mult-flame{position:absolute;right:0;bottom:3px;width:10px;height:12px;opacity:.65}
.c-controls{position:absolute;right:15px;top:25px;width:80px;height:205px}.c-knob{position:absolute;left:7px;width:59px;height:59px;border-radius:50%;border:4px solid #232d21;background:repeating-conic-gradient(#626b4d 0deg 8deg,#3c4632 8deg 16deg);box-shadow:0 4px 0 #1b251b,0 5px 0 #777c57,inset 0 0 0 6px #636f4d}.c-knob i{position:absolute;left:24px;top:10px;width:4px;height:17px;background:#b5b992;border-radius:2px;transform:rotate(22deg);transform-origin:50% 100%}.knob-one{top:0}.knob-two{top:79px}.knob-two i{transform:rotate(-38deg)}
.c-led{position:absolute;left:8px;bottom:12px;width:9px;height:9px;background:#d4b36c;border-radius:50%;box-shadow:0 0 3px rgba(203,179,87,.4)}.c-vent{position:absolute;left:27px;right:0;bottom:4px;height:28px;background:repeating-linear-gradient(0deg,#1e2b20 0px 2px,transparent 2px 6px)}
.c-powerline{position:absolute;left:3%;right:3%;top:50%;height:3px;background:#dce8af;opacity:0;box-shadow:0 0 7px rgba(193,217,147,.4);transform-origin:50% 50%}
'''
    c_tracks=[tr('.c-tv','build',{'opacity':0},{'opacity':1},0,.13),
        tr('.c-glass','build',{'scaleY':.018,'scaleX':.22},{'scaleY':1,'scaleX':1},.04,.7,'power3.out'),
        tr('.c-screen-type','build',{'clipPath':'inset(0% 100% 0% 0%)'},{'clipPath':'inset(0% 0% 0% 0%)'},.15,.78,'steps(12)'),
        tr('.ghost-top','build',{'x':28,'opacity':.9},{'x':0,'opacity':0},.25,1,'steps(8)'),
        tr('.ghost-bottom','build',{'x':-24,'opacity':.8},{'x':0,'opacity':0},.2,.94,'steps(6)'),
        tr('.type-scan','breathe',{'clipPath':'inset(0% 0% 84% 0%)'},{'clipPath':'inset(84% 0% 0% 0%)'},0,1,'none',repeat=3),
        tr('.type-grain','breathe',{'backgroundPositionY':0},{'backgroundPositionY':40},0,1,'steps(16)',repeat=6),
        tr('.c-noise','breathe',{'backgroundPositionX':0,'backgroundPositionY':0},{'backgroundPositionX':35,'backgroundPositionY':21},0,1,'steps(12)',repeat=11),
        tr('.c-led','breathe',{'opacity':.65},{'opacity':1},0,1,'sine.inOut',repeat=3,yoyo=True),
        tr('.ghost-top','resolve',{'x':0,'opacity':0},{'x':32,'opacity':.65},0,.32,'steps(4)'),
        tr('.ghost-bottom','resolve',{'x':0,'opacity':0},{'x':-22,'opacity':.5},0,.32,'steps(4)'),
        tr('.c-glass','resolve',{'scaleY':1},{'scaleY':.008},.1,.65,'power3.in'),
        tr('.c-powerline','resolve',{'opacity':0},{'opacity':1},.43,.65),
        tr('.c-powerline','resolve',{'scaleX':1,'opacity':1},{'scaleX':.01,'opacity':0},.65,1,'power2.in'),
        tr('.c-tv','resolve',{'opacity':1},{'opacity':0},.76,1)]
    return [('A','翻牌印字',a_html,a_css,a_tracks,'#763638',99,500,330),
            ('B','金币压印',b_html,b_css,b_tracks,'#e5ba6b',99,460,300),
            ('C','显像管',c_html,c_css,c_tracks,'#c4df9e',99,460,320)]

def main():
    from twobyteasr.web_theme import WebThemeDocument,theme_archive_html
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=OUT);a=p.parse_args()
    for ident,name,html,css,tracks,color,size,build,resolve in definitions():
        if ident=='A':
            css+=' .a-footer{right:235px;color:#75482f}'
            # A real flip exposes one face at a time; avoid ghost print through
            # the back and give the edition label its own space.
            for t in tracks:
                if t['selector']=='.a-faceback':
                    t.update(start=.40,end=.44,ease='none')
            tracks.extend([tr('.a-stock','build',{'opacity':0},{'opacity':1},.44,.55,'none'),
                           tr('.a-stock','resolve',{'opacity':1},{'opacity':0},.28,.4,'none')])
        if ident=='B':
            # Nested perspective makes Chromium cache a different coin edge
            # raster after rewind. Orthographic Y rotation preserves the flip.
            css+=' .b-mint,.b-coin{perspective:none}.b-coin{will-change:transform}'
            css+=' .b-die b{inset:6px 0 auto;height:110px;font-size:99px;line-height:1}.b-die span{bottom:15px;color:#392814}'
        if ident=='C':
            css+='''
.c-glass{isolation:isolate;will-change:transform}
.c-knob{background:radial-gradient(circle at 35% 28%,#788160,#535f42 49%,#34422f 73%,#1d291d 76%,#75805d 80%,#36432e 89%)}
.c-knob i{transform:none;left:20px;top:10px;width:17px;height:20px;clip-path:polygon(70% 0%,96% 0%,30% 100%,4% 100%)}
.knob-two i{transform:none;clip-path:polygon(4% 0%,30% 0%,96% 100%,70% 100%)}
.c-powerline{will-change:opacity;clip-path:inset(0% 0% 0% 0%)}
.c-noise{background-image:radial-gradient(circle at 7px 3px,rgba(202,134,124,.8) 0px 1px,transparent 1px),radial-gradient(circle at 11px 9px,rgba(150,190,166,.8) 0px 1px,transparent 1px),repeating-conic-gradient(rgba(207,231,167,.37) 0% 25%,transparent 0% 50%);background-size:17px 13px,23px 19px,5px 3px}
'''
            for t in tracks:
                if t['selector']=='.c-powerline' and 'scaleX' in t['from']:
                    t['from'].pop('scaleX');t['to'].pop('scaleX')
                    t['from']['clipPath']='inset(0% 0% 0% 0%)';t['to']['clipPath']='inset(0% 49.5% 0% 49.5%)'
        css=re.sub(r'(-?\d+(?:\.\d+)?)px',lambda m:f'{float(m[1])/10.8:.6f}vh',COMMON+css)
        theme=WebThemeDocument.from_dict(dict(name='Balatro · '+name,concept='用户负评返修；实体材质与字面交互，非本地默认生成稿。',
            palette=dict(primary=color,text=color),appearance=dict(fontFamily='Cubic 11, Source Han Sans SC',fontSize=size,bold=False),
            stageHtml='',stageCss='',cueHtml=html,cueCss=css,
            motionSpec=dict(version=1,runtime='gsap',buildMs=build,resolveMs=resolve,tracks=tracks))).to_dict()
        folder=a.output/ident;write(folder/'theme.json',theme)
        write(folder/'theme.html',theme_archive_html(theme,sample_text='啊感觉他就是你看',duration_seconds=3,auto_replay=False))
        still=dict(theme);still.pop('motionSpec');write(folder/'surface.html',theme_archive_html(still,sample_text='',duration_seconds=3,auto_replay=False))
        print(ident,name,len(tracks),flush=True)

if __name__=='__main__':main()
