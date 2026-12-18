"""Reusable inline SVG shapes stay within the current caption and one SVG."""
from pathlib import Path
import shutil
import subprocess

import pytest

from twobyteasr.caption_design.authored_html import html_problems
from twobyteasr.caption_design.web_theme import WebThemeDocument, WebThemeValidationError, sanitize_html

PATH = '<path id="petal" pathLength="100" d="M0 0 L50 10 Z"/>'
USE = '<use href="#petal" transform="rotate(60)"/>'
SVG = f'<svg viewBox="0 0 50 50"><defs>{PATH}</defs>{USE}{USE}</svg>'


def test_local_shape_round_trip_and_multiple_instances():
    markup = SVG + '<span>{{text}}</span>'
    assert not html_problems(markup)
    assert sanitize_html(markup,section='cue') == markup
    data = dict(name='花瓣',palette=dict(primary='#FFFFFF',text='#FFFFFF'),cueHtml=markup,
                cueCss='span{font-family:var(--wt-font);font-size:var(--wt-size)}')
    document = WebThemeDocument.from_dict(data)
    assert document.validate().cue_html == markup
    assert WebThemeDocument.from_dict(document.to_dict()).cue_html == markup
    group = SVG.replace(PATH,'<g id="petal"><path d="M0 0Z"/><circle r="2" pathLength="25"/></g>')
    assert sanitize_html(group, section='cue') == group


@pytest.mark.parametrize('markup',[
    USE, '<svg>'+USE+'</svg>', '<svg>'+PATH+USE+'</svg>',
    '<svg><defs>'+PATH+'</defs></svg><svg>'+USE+'</svg>',
    '<svg><defs>'+PATH+'</defs><svg>'+USE+'</svg></svg>',
    SVG.replace(PATH,PATH*2), SVG.replace(PATH,'<text id="petal">a</text>'),
    SVG.replace(PATH,'<g id="petal">'+USE+'</g>'),
    SVG.replace(PATH,'<g id="petal"><rect fill="url(#nested)"/></g>'),
    SVG.replace(PATH,'<g id="petal">'+'<path d="M0 0"/>'*32+'</g>'),
    SVG.replace(USE, USE*65), SVG.replace('href=', 'xlink:href='),
    SVG.replace('href=', 'href="#petal" href='),
    SVG.replace(USE, '<use/>'), SVG.replace(USE,'<use href="#petal" onload="alert(1)"/>'),
    SVG.replace('#petal','https://test.invalid/a.svg#petal'),SVG.replace('#petal','//invalid/a'),
    SVG.replace('#petal','data:image/svg+xml,a'),SVG.replace('#petal','file:///C:/test.svg#petal'),
    SVG.replace('#petal','javascript:alert(1)'),SVG.replace('#petal','#petal#id'),
    '<path pathLength="2"/>','<div pathLength="2"></div>',SVG.replace('"100"','"0"'),
    SVG.replace('"100"','"inf"'),SVG.replace('"100"','"1000001"'),
    SVG.replace(PATH,'<g id="petal">'+'<circle r="1"/>'*15+'</g>').replace(USE,USE*35),
])
def test_reject_nonlocal_or_unbounded_use(markup):
    with pytest.raises(WebThemeValidationError):
        sanitize_html(markup,section='cue')
    assert html_problems(markup)


def test_svg_instance_namespace_is_local_stable_and_shared_by_references():
    node = shutil.which('node')
    if not node:
        pytest.skip('requires Node')
    source = """
    const assert=require('node:assert/strict');
    require('./renderer/src/webThemeClock.js');
    const make=()=>{
      const def={id:'petal'};
      const svg={querySelectorAll:()=>[def]};
      const refs=[0,1].map(()=>({ownerSVGElement:svg,href:'#petal',
        getAttribute(k){return this[k]},setAttribute(k,v){this[k]=v}}));
      const root={querySelectorAll:()=>refs};
      __2byteIsolateSvgUses(root);
      const id=def.id;
      __2byteIsolateSvgUses(root);
      assert.equal(def.id,id);
      assert.notEqual(def.id,'petal');
      assert.ok(refs.every(ref=>ref.href==='#'+id));
      return id;
    };
    assert.notEqual(make(),make());
    """
    subprocess.run([node,'-e',source],cwd=Path(__file__).resolve().parents[1],check=True,timeout=12)
