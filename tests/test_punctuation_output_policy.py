import os
import json
import copy

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import Qt
from twobyteasr.projects.studio_project import (SubtitleProject, StudioMedia, StudioCue,
    StudioSpeaker, save_project, load_project)
from twobyteasr.subtitle_rules.punctuation_style import (style_text, style_translation,
    style_cues, MODE_ADD, MODE_NONE, MODE_ORIGINAL, state_value)
from twobyteasr.exports.studio_subtitle_export import (export_subtitle_artifacts,
    export_language_layers, SubtitleExportOptions)


@pytest.mark.parametrize('marks', ['?', '!', '？', '！', '?!', '!?', '？！', '！？', '‼', '⁇', '⁈', '⁉', '‼️'])
def test_default_and_none_remove_all_question_exclamation_forms_and_keep_mapping(marks):
    text = 'えBGM' + marks + 'めっちゃいい' + marks + ' い' + marks + ' な' + marks
    for mode in (MODE_ORIGINAL, MODE_NONE):
        styled = style_text(text, mode)
        assert styled.text == 'えBGM めっちゃいい い な'
        assert style_translation(text, mode) == styled.text
        assert style_text(styled.text, mode).text == styled.text
        assert all(target is None or styled.text[target] == text[index]
                   for index, target in enumerate(styled.index_map))
    assert marks in style_text(text, MODE_ADD).text


def test_default_keeps_other_punctuation_spacing_url_and_terms():
    text = '  3.14，12:30。  https://example.test/a?x=1!2&y=3 Node.js Who?! え?'
    styled = style_text(text, MODE_ORIGINAL, protected_terms=('Who?!',))
    assert styled.text == '  3.14，12:30。  https://example.test/a?x=1!2&y=3 Node.js Who?! え'
    assert style_text('えBGMめっちゃいい? い? な!', MODE_ORIGINAL).text == 'えBGMめっちゃいい い な'
    from twobyteasr.subtitle_rules.chinese_punctuation import clean
    assert clean('术语?!') == '术语?!'


@pytest.mark.parametrize('choice', [None, 'original', {'mode': 'original', 'version': 1}, {'mode': 'none', 'version': 1}])
def test_old_project_outputs_preview_list_layers_and_json_are_reversible(tmp_path, choice):
    from twobyteasr.studio.studio_cue_table import CueTableModel
    original = 'えBGMめっちゃいい? い? な!'
    translated = 'BGM真好听？！ 是吧⁉'
    p = SubtitleProject(StudioMedia('', duration_ms=4000),
        cues=[StudioCue('a', 0, 3000, original, 'S00')], speakers=[StudioSpeaker('S00', '人物')])
    p.generation_metadata['translations'] = {'a': translated}
    if choice is not None:
        p.studio_state['punctuation'] = choice
    p.validate()
    before = copy.deepcopy(p.to_dict())
    artifacts = export_subtitle_artifacts(p, tmp_path, 'plain',
        SubtitleExportOptions(frozenset({'srt', 'txt', 'ass', 'json'}), 'both'))
    payload = json.loads(next(a.path for a in artifacts if a.format == 'json').read_text(encoding='utf-8'))
    assert payload['cues'][0]['text'] == 'えBGMめっちゃいい い な'
    assert payload['cues'][0]['original_text'] == original
    result = export_language_layers(p, tmp_path, 'layers', ('original', 'translation', 'bilingual'), speaker_mode='both')
    for artifact in result.artifacts:
        assert not any(mark in artifact.path.read_text(encoding='utf-8') for mark in '?!？！‼⁇⁈⁉')
    assert style_cues(p, p.cues)[0].text == 'えBGMめっちゃいい い な'
    model = CueTableModel()
    model.set_project(p)
    model.set_text_layer('translation')
    assert model.data(model.index(0, 3), Qt.DisplayRole) == 'BGM真好听 是吧'
    assert model.data(model.index(0, 3), Qt.EditRole) == 'BGM真好听 是吧'
    model.set_text_layer('original')
    assert model.data(model.index(0, 3), Qt.DisplayRole) == 'えBGMめっちゃいい い な'
    assert model.data(model.index(0, 3), Qt.EditRole) == 'えBGMめっちゃいい い な'
    assert p.to_dict() == before
    reopened = load_project(save_project(p, tmp_path / 'keep.2byteproj'))
    reopened.studio_state['punctuation'] = state_value(MODE_ADD)
    assert '?' in style_cues(reopened, reopened.cues)[0].text
    assert reopened.cues[0].text == original


@pytest.mark.parametrize("mode",[MODE_NONE,MODE_ORIGINAL])
def test_manual_text_is_verbatim_until_explicit_mode_switch(mode,tmp_path):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand,add_cue_command,BatchReplaceTextCommand
    from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand, WritePunctuationCommand,permanent_changes
    from twobyteasr.studio.studio_cue_table import CueTableModel
    p=SubtitleProject(StudioMedia('',duration_ms=3000),cues=[StudioCue('a',0,1000,'什么？！','S00')])
    p.validate();p.studio_state['punctuation']=state_value(mode)
    m=CueTableModel();m.set_project(p)
    assert m.data(m.index(0,3),Qt.EditRole)=='什么'
    cmd=SetCueFieldsCommand(p,'a',{'text':'什么?!'},'编辑原文')
    cmd.redo()
    assert style_cues(p,p.cues)[0].text=='什么?!'
    cmd.undo();assert style_cues(p,p.cues)[0].text=='什么'
    cmd.redo()
    add=add_cue_command(p,StudioCue('b',1050,1950,'新建？！','S00'));add.redo()
    batch=BatchReplaceTextCommand(p,{'b':'替换！？'});batch.redo()
    assert [c.text for c in style_cues(p,p.cues)]==['什么?!','替换！？']
    reopened=load_project(save_project(p,tmp_path/'saved.2byteproj'))
    artifacts=export_subtitle_artifacts(reopened,tmp_path,'manual',SubtitleExportOptions(frozenset({'srt','txt','ass','json'}),'both'))
    for file in artifacts:
        assert '什么?!' in file.path.read_text(encoding='utf-8-sig'),file
    explicit=SetPunctuationStyleCommand(p,MODE_NONE if mode==MODE_ORIGINAL else MODE_ORIGINAL)
    explicit.redo();assert style_cues(p,p.cues)[0].text=='什么'
    explicit.undo();assert style_cues(p,p.cues)[0].text=='什么?!'
    write=WritePunctuationCommand(p,permanent_changes(p,mode));write.redo()
    assert p.cues[0].text=='什么'
    write.undo();assert p.cues[0].text=='什么?!'


def test_manual_translation_and_retyped_raw_marks(tmp_path):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    from twobyteasr.studio.studio_punctuation import SetPunctuationStyleCommand
    from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
    from twobyteasr.studio.studio_cue_table import CueTableModel
    p=SubtitleProject(StudioMedia('',duration_ms=1000),cues=[StudioCue('a',0,800,'え?!')])
    p.validate()
    mode=SetPunctuationStyleCommand(p,MODE_NONE);mode.redo()
    cmd=SetCueFieldsCommand(p,'a',{'text':'え?!'},'重新输入')
    cmd.redo()
    assert style_cues(p,p.cues)[0].text=='え?!'
    translation=ManualTranslationCommand(p,p.cues[0],'真的？！')
    translation.redo()
    model=CueTableModel();model.set_project(p)
    assert model.translation_text(p.cues[0])=='真的？！'
    files=export_language_layers(p,tmp_path,'translated',('translation',),speaker_mode='both').artifacts
    assert files and all('真的？！' in f.path.read_text(encoding='utf-8-sig') for f in files)
    explicit=SetPunctuationStyleCommand(p,MODE_ORIGINAL);explicit.redo()
    assert model.translation_text(p.cues[0])=='真的'
    explicit.undo();assert model.translation_text(p.cues[0])=='真的？！'


def test_burn_in_manual_punctuation_changes_encoded_pixels(tmp_path):
    import subprocess
    from twobyteasr.exports.export_timeline import write_export_ass
    from twobyteasr.rendering.ass_compiler import compile_ass_revision
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    p=SubtitleProject(StudioMedia('',duration_ms=1200),cues=[StudioCue('a',0,1000,'Hello?!')])
    p.validate();p.studio_state['punctuation']=state_value(MODE_NONE)
    def frame():
        write_export_ass(p,tmp_path/'source.ass')
        subprocess.run([str(ffmpeg_tool()),'-v','error','-y','-f','lavfi','-i','color=s=640x360:d=0.4:r=10',
                        '-vf','ass=source.ass','-an','-c:v','libx264','-preset','ultrafast','burn.mp4'],
                        cwd=tmp_path,check=True,timeout=8)
        return subprocess.check_output([str(ffmpeg_tool()),'-v','error','-i','burn.mp4','-frames:v','1','-f','rawvideo',
                                       '-pix_fmt','gray','pipe:1'],cwd=tmp_path,timeout=8)
    plain=frame()
    cmd=SetCueFieldsCommand(p,'a',{'text':'Hello?!'},'手动标点');cmd.redo()
    assert 'Hello?!' in compile_ass_revision(StudioRevisionStore(p).render)
    marked=frame()
    assert 'Hello?!' in (tmp_path/'source.ass').read_text(encoding='utf-8-sig') and plain!=marked
