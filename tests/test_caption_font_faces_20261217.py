
"""Exact Windows faces, language runs and persistence in the normal caption inspector."""
import json
import os
from pathlib import Path
import subprocess

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontInfo
from PySide6.QtTest import QTest

from tests.test_presentation_scope_contract import page
from twobyteasr.caption_style.bilingual_layout import BilingualSettings, display_cues
from twobyteasr.caption_style.caption_font_faces import latin_ranges, qt_caption_font
from twobyteasr.caption_style.font_metadata import has_character, resolve_local_face
from twobyteasr.caption_style.resolved_caption_style import resolve_caption_style
from twobyteasr.caption_style.scoped_style import effective_layer_style
from twobyteasr.caption_style.style_recipe import StyleRecipe, compile_native_recipe
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle, save_project, load_project
from twobyteasr.rendering.ass_compiler import compile_ass

LATIN = 'Courier New'
SANS = 'Source Han Sans SC Medium'
SERIF = 'Source Han Serif SC Medium'


def example(text='过了80抽后 ABC123，版本v1.3！', **kwargs):
    root = SubtitleProject(media=StudioMedia(path='', duration_ms=3000, width=640, height=360),
        styles=[SubtitleStyle(id='default', name='字体验收', font_family=SANS, **kwargs)],
        cues=[StudioCue('line', 100, 1900, text, style_id='default')])
    root.validate()
    return root


def ass_fontnames(ass):
    by_id = {x.split(',')[0]:x.split(',')[1] for x in ass.splitlines() if x.startswith('Style: ')}
    return [by_id['Style: '+x.split(',')[3]] for x in ass.splitlines() if x.startswith('Dialogue:')]


def test_script_offsets_latin_and_numbers():
    text = '中文80，ABC123和80及3D，élan-v1.3。終わり 한글 😀 !end'
    assert [text[a:b] for a,b in latin_ranges(text)] == ['ABC123', '3D', 'élan-v1.3', 'end']
    assert not latin_ranges('过了80抽后。')
    assert not latin_ranges('123 !!! 한글 🤍')


def test_stale_font_file_and_bilingual_translation_face():
    serif, _ = resolve_local_face(SERIF)
    assert serif.family != resolve_local_face(SANS)[0].family
    got, warning = resolve_local_face(SANS, filename=serif.file, index=serif.index)
    assert got.file != serif.file and not warning
    medium = resolve_local_face(SANS)[0]
    heavy, _ = resolve_local_face(medium.family, weight=900, filename=medium.file, index=medium.index)
    assert heavy.family == medium.family and heavy.weight == 900 and heavy.file != medium.file
    p = example(font_file=serif.file)
    p.styles[0].font_family = SERIF
    for mode in ('bilingual', 'translation'):
        rows = display_cues(p.cues, translations={'line':'中译 ABC'}, settings=BilingualSettings(
            mode=mode, translation_font=SANS), styles=p.styles, speakers=p.speakers,
            style_recipes={}, play_res_x=640, play_res_y=360)
        fonts = ass_fontnames(compile_ass(p, display_cues=rows, validated=True))
        assert SANS in fonts and (SERIF in fonts) is (mode == 'bilingual')


def test_ass_split_and_inherited_font_legacy(tmp_path):
    old = example()
    untouched = compile_ass(old)
    assert r'\fn' not in untouched
    p = example(latin_font_family=LATIN)
    name = resolve_local_face(LATIN)[0].full_name
    ass = compile_ass(p)
    events = [row for row in ass.splitlines() if row.startswith('Dialogue:')]
    assert SANS in ass_fontnames(ass)
    assert r'\fn'+name in events[0] and '}ABC123' in events[0] and '}v1.3' in events[0]
    assert r'}过了80抽后\h' in events[0]
    reloaded = load_project(save_project(p,tmp_path/'split.2byteproj'))
    assert reloaded.styles[0].latin_font_family == LATIN
    assert compile_ass(reloaded)==ass
    assert r'\fn' not in compile_ass(example('中文80，かな 한글',latin_font_family=LATIN))
    assert r'\fn' not in compile_ass(example(latin_font_family='A missing sample family'))
    assert compile_native_recipe(StyleRecipe.from_dict({'name':'Split face','typography':{'latinFontFamily':LATIN}})).style.latin_font_family == LATIN


def test_workbench_inspector_scope_reset_and_undo(page, tmp_path):
    widget = page
    widget.resize(1450, 900)
    widget.show()
    widget.context_drawer.setCurrentIndex(1)
    project = widget.project
    first = project.cues[0]
    widget.select_cue(first.id)
    widget.style_scope.setCurrentIndex(widget.style_scope.findData('current'))
    combo = widget.style_font_latin
    start = widget.undo_stack.index()
    combo.commit_family(LATIN)
    widget._commit_style_now()
    QTest.qWait(70)
    def value(layer='original'):
        return effective_layer_style(project,project.cues[0],layer).latin_font_family
    assert value() == LATIN and value('translation') in ('', LATIN)
    assert not effective_layer_style(project,project.cues[1]).latin_font_family
    assert widget.undo_stack.index() == start+1
    widget.undo_stack.undo()
    assert not value()
    widget.undo_stack.redo()
    assert value() == LATIN
    widget.style_layer.setCurrentIndex(widget.style_layer.findData('translation'))
    second = 'Georgia'
    combo.commit_family(second)
    widget._commit_style_now()
    assert value('translation') == second and value() == LATIN
    project_file = save_project(project,tmp_path/'language.2byteproj')
    saved = load_project(project_file)
    assert effective_layer_style(saved,saved.cues[0],'original').latin_font_family == LATIN
    assert effective_layer_style(saved,saved.cues[0],'translation').latin_font_family == second
    QTest.mouseClick(widget.style_font_latin_reset, Qt.LeftButton)
    widget._commit_style_now()
    assert not value('translation') and value()==LATIN


def test_fontname_binds_registered_windows_face(page, monkeypatch):
    from PySide6.QtGui import QGuiApplication, QFontDatabase
    if QGuiApplication.platformName() != 'windows':
        pytest.skip('Windows native font database')
    # Real feedback font when installed, not a fixture redistributed with tests.
    if os.environ.get('STUDIO_LOCAL_USER_APPDATA'):
        monkeypatch.setenv('LOCALAPPDATA', os.environ['STUDIO_LOCAL_USER_APPDATA'])
    from twobyteasr.caption_style import font_metadata
    for fn in (font_metadata.local_faces, font_metadata._faces_by_alias, font_metadata.resolve_local_face):
        fn.cache_clear()
    family = '三极泼墨体'
    if not QFontDatabase.hasFamily(family):
        pytest.skip('feedback font not installed')
    p = example()
    p.styles[0].font_family = family
    resolved = resolve_caption_style(p.styles,p.speakers,p.cues[0],p.style_recipes,640,360)
    resolved_face = json.loads(resolved.font_face_json)
    assert resolved_face['postscript']=='pomo'
    assert all(has_character(resolved_face['file'],resolved_face['index'],c) for c in '过了80抽后ABC')
    font = qt_caption_font(resolved.style)
    assert QFontInfo(font).family() in ('SJpomo', family)
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from twobyteasr.rendering.advanced_live_renderer import caption_ink_layout
    snap=build_visual_cue_snapshot(p,'line',width=640,height=360)
    preview_font,*_ = caption_ink_layout(snap)
    assert QFontInfo(preview_font).family() in ('SJpomo',family)
    assert ass_fontnames(compile_ass(p)) == ['pomo']


def test_ffmpeg_burn_in_exercises_two_fonts(tmp_path):
    root = Path(__file__).resolve().parents[1]
    bin_folders = (root/'tools/ffmpeg', root.parents[1]/'dist/2ByteASR/tools/ffmpeg')
    ffmpeg = next((exe for folder in bin_folders for exe in folder.rglob('ffmpeg.exe')),None)
    if ffmpeg is None:
        pytest.skip('pinned Windows FFmpeg not available')
    p = example(latin_font_family=LATIN)
    (tmp_path/'caption.ass').write_text(compile_ass(p),'utf-8-sig')
    # Local synthetic frames, production ASS compiler, same shippped renderer.
    from shutil import copy2
    font_dir = tmp_path/'fonts'; font_dir.mkdir()
    copy2(resolve_local_face(SANS)[0].file,font_dir/'primary.otf')
    args = [str(ffmpeg),'-hide_banner','-loglevel','verbose','-f','lavfi','-i','color=s=640x360:r=5:d=0.6',
            '-vf','ass=caption.ass:fontsdir=fonts','-frames:v','3','-c:v','libx264','-preset','ultrafast','output.mp4']
    result=subprocess.run(args,cwd=tmp_path,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15)
    assert result.returncode==0, result.stderr.decode('utf8','replace')
    fonts = [line for line in result.stderr.decode('utf8','replace').splitlines() if 'fontselect:' in line]
    assert any('SourceHanSans' in line.split(' -> ')[-1] for line in fonts)
    assert any('CourierNew' in line.split(' -> ')[-1] for line in fonts)
    decode=subprocess.run([str(ffmpeg),'-v','error','-i',str(tmp_path/'output.mp4'),'-f','null','-'],
                           capture_output=True,timeout=10)
    assert decode.returncode==0


def test_advanced_export_freezes_latin_marks_and_face():
    from twobyteasr.rendering.advanced_renderer import compile_composition_data
    p=example(latin_font_family=LATIN)
    p.style_recipes['default']=StyleRecipe(name='gradient', colors={'fill':{
        'type':'linear-gradient','stops':[{'offset':0,'color':'#FFFF0000'},{'offset':1,'color':'#FF0000FF'}]}}).to_dict()
    props=compile_composition_data(p,width=640,height=360,fps=30.,start_seconds=0,duration_seconds=2)
    cue,=props['cues']
    marks=cue['visual']['wordAnimation']['marks']
    assert any(mark['font']==resolve_local_face(LATIN)[0].full_name for mark in marks)
    assert cue['latinFontIdentity']['sha256']
    assert resolve_local_face(LATIN)[0].full_name in {font['family'] for font in props['fontFaces']}
