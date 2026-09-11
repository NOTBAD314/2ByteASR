"""Application-owned, offline font faces; models cannot inject asset URLs."""
import base64
import json
from functools import lru_cache
from .runtime_paths import detect_install_root

FONT_FILES={'Cubic 11':('Cubic11.ttf','truetype'),
            'Source Han Sans SC':('SourceHanSansSC-Medium.woff2','woff2'),
            'Source Han Sans SC Heavy':('SourceHanSansSC-Heavy.otf','opentype'),
            '思源黑体 Heavy':('SourceHanSansSC-Heavy.otf','opentype'),
            'Source Han Sans SC Medium':('SourceHanSansSC-Medium.otf','opentype'),
            'Smiley Sans':('SmileySans-Oblique.woff2','woff2'),
            'ZCOOL KuaiLe':('ZCOOLKuaiLe-Regular.ttf','truetype'),
            'ZCOOL QingKe HuangYou':('ZCOOLQingKeHuangYou-Regular.ttf','truetype')}


def css_font_stack(family):
    """Quote each named face: a bare number makes an entire CSS stack invalid."""
    generic={'serif','sans-serif','monospace','cursive','fantasy','system-ui','ui-serif','ui-sans-serif','ui-monospace','ui-rounded','emoji','math','fangsong'}
    names=[n.strip().strip('"\'') for n in str(family or '').split(',')]
    return ', '.join(n.lower() if n.lower() in generic else json.dumps(n,ensure_ascii=False)
                     for n in names if n) or 'sans-serif'


@lru_cache(maxsize=16)
def offline_font_css(family):
    faces=[]
    names=[name.strip().strip('\"\'') for name in str(family).split(',')]
    for name in names:
        if name not in FONT_FILES:continue
        filename,format_name=FONT_FILES[name]
        data=(detect_install_root()/'assets/fonts'/filename).read_bytes()
        encoded=base64.b64encode(data).decode('ascii')
        faces.append(f'@font-face{{font-family:"{name}";src:url(data:font/{format_name};base64,{encoded}) format("{format_name}");font-weight:100 900;font-style:normal;font-display:block;}}')
    return '\n'.join(faces)
