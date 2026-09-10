"""Immutable caption appearance shared by native, LIVE and export consumers.

JSON strings own nested state. Accessors return copies, never mutable aliases.
Font metrics are measured before presentation and cached by font/text/width.
"""
from __future__ import annotations
from dataclasses import asdict, dataclass
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
from .style_resolution import resolve_cue_visual_from_records
from .studio_project import SubtitleStyle
from .style_recipe import StyleRecipe, recipe_payload_for_style


def one_line_text(text):
    return re.sub(r'[\r\n\u2028\u2029]+', ' ', str(text)).replace(r'\N', ' ')


@lru_cache(maxsize=128)
def font_face(family, bold):
    root=Path(__file__).resolve().parents[1]
    fonts=root/'assets/fonts'
    known={
        'ZCOOL KuaiLe':'ZCOOLKuaiLe-Regular.ttf',
        '站酷快乐体':'ZCOOLKuaiLe-Regular.ttf',
        'ZCOOL QingKe HuangYou':'ZCOOLQingKeHuangYou-Regular.ttf',
        '站酷庆科黄油体':'ZCOOLQingKeHuangYou-Regular.ttf',
    }
    if family in known and (fonts/known[family]).is_file():
        return family,str(fonts/known[family]),True
    if any(name in family for name in ('Source Han','思源黑体')):
        path=fonts/('SourceHanSansSC-Heavy.otf' if bold or 'Heavy' in family else 'SourceHanSansSC-Medium.otf')
        if path.is_file():return family,str(path),True
    if os.name=='nt':
        import winreg
        key_path=r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'
        # Query the requested face only. Never enumerate Qt's GDI font database.
        aliases=[family+(' Bold' if bold else '')+' (TrueType)', family+' (TrueType)']
        for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive,key_path) as key:
                    for alias in aliases:
                        try:
                            filename=winreg.QueryValueEx(key,alias)[0]
                            path=Path(filename)
                            if not path.is_absolute():path=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'/path
                            if path.is_file():return family,str(path),True
                        except OSError:pass
            except OSError:pass
        if family in ('Microsoft YaHei UI','Microsoft YaHei'):
            path=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'/('msyhbd.ttc' if bold else 'msyh.ttc')
            if path.is_file():return family,str(path),True
    path=fonts/'SourceHanSansSC-Medium.otf'
    return 'Source Han Sans SC',str(path),False


@lru_cache(maxsize=4096)
def fit_single_line(text,family,bold,size,spacing,max_width,scale_x):
    from PIL import ImageFont
    actual,path,loaded=font_face(family,bold)
    try:
        font=ImageFont.truetype(path,1000)
        em_width=font.getlength(text)/1000
    except OSError:
        # Stable explicit fallback if the packaged font itself is unavailable.
        actual,loaded='sans-serif',False
        em_width=sum(.65 if ord(c)<128 else 1.05 for c in text)
    available=max(1,max_width/max(.01,scale_x))
    fitted=min(float(size),max(1,(available-max(0,len(text)-1)*spacing)/max(.001,em_width)))
    needs_split=fitted<min(24,float(size))
    fitted=max(min(24,float(size)),int(fitted*64)/64)
    return actual,loaded,fitted,round((em_width*fitted+max(0,len(text)-1)*spacing)*scale_x,3),needs_split


@dataclass(frozen=True,slots=True)
class ResolvedCaptionStyle:
    style_json: str
    recipe_json: str
    text: str
    max_width: float
    measured_width: float
    font_loaded: bool
    requires_split: bool
    line_count: int = 1

    @property
    def style(self):return SubtitleStyle(**json.loads(self.style_json))
    @property
    def recipe(self):return StyleRecipe.from_dict(json.loads(self.recipe_json))
    @property
    def style_hash(self):
        return hashlib.sha256((self.style_json+self.recipe_json+str(self.max_width)).encode()).hexdigest()
    def to_dict(self):
        return {**asdict(self),'style_hash':self.style_hash}


def resolve_caption_style(styles,speakers,cue,recipes,play_res_x=1920):
    from .visual_snapshot import _materialize_recipe_appearance
    visual=resolve_cue_visual_from_records(styles,speakers,cue)
    style=visual.style
    payload=recipe_payload_for_style(recipes,cue.style_id)
    recipe=StyleRecipe.from_dict(payload) if payload else StyleRecipe(name=style.name,motion={})
    text=one_line_text(cue.text)
    max_width=max(1,float(play_res_x)-max(40,style.margin_l)-max(40,style.margin_r)-2*(max(style.outline_width,style.outline2_width)+style.shadow+4))
    family,loaded,size,width,requires_split=fit_single_line(text,style.font_family,style.bold,
        style.font_size,style.spacing,max_width,style.scale_x/100)
    style.font_family,style.font_size=family,size
    if any(item.id in {getattr(cue,'base_preset_id',''),cue.style_id} for item in styles):
        recipe=_materialize_recipe_appearance(recipe,style,visual.appearance_override)
    else:
        recipe.typography.update(fontFamily=family,fontSize=size)
    recipe.layout.update(singleLine=True,maxWidthPx=max_width,fitLocked=True)
    encode=lambda value:json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    return ResolvedCaptionStyle(encode(asdict(style)),encode(recipe.to_dict()),text,max_width,width,loaded,requires_split)


def split_overlong_caption_commands(project,cue_ids,stack,changed=None):
    """Split at the data boundary, preserving exact text and total interval.

    No new acoustic claim is made: proportional boundaries are editable. A cue
    too short to split safely stays flagged by requires_split for review.
    """
    from .studio_commands import split_cue_command
    pending=list(cue_ids);created=[]
    while pending:
        cue_id=pending.pop(0)
        cue=next((item for item in project.cues if item.id==cue_id),None)
        if cue is None:continue
        caption=resolve_caption_style(project.styles,project.speakers,cue,project.style_recipes,
            int(project.render_settings.get('play_res_x',1920)))
        if not caption.requires_split or len(cue.text)<2:continue
        duration=cue.end_ms-cue.start_ms
        if duration<100:continue
        middle=len(cue.text)//2
        # Prefer a nearby punctuation boundary while retaining punctuation.
        candidates=[i+1 for i,char in enumerate(cue.text) if char in '，。！？、,; ' and middle*.7<=i+1<=middle*1.3]
        boundary=min(candidates,key=lambda index:abs(index-middle)) if candidates else middle
        split_ms=min(cue.end_ms-50,max(cue.start_ms+50,cue.start_ms+round(duration*boundary/len(cue.text))))
        old_ids={item.id for item in project.cues}
        stack.push(split_cue_command(project,cue.id,split_ms,cue.text[:boundary],cue.text[boundary:],changed))
        replacements=[item.id for item in project.cues if item.id not in old_ids or item.id==cue.id]
        created.extend(replacements);pending.extend(replacements)
    return created
