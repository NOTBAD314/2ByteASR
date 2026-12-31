"""What an edit asks the page, the timeline and the canvas for is there, though it is set only when used."""
import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]/'twobyteasr'


def _stands_in():
    """The names with a value on the class for that reason, and the value."""
    from twobyteasr.playback.audio_engine import StudioAudioEngine
    from twobyteasr.studio.object_mask_ui import MaskCompositionScene
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    names = {
        SubtitleStudioPage: '''_readiness _canvas_editor _list_inline_editor _shortcut_settings_panel object_masks
            _gain_preview_values _clip_gain_preview _mix_audio_engines _published_seek _caption_layer_geometry
            _inserted_selection_target _pending_review_start _picked_tool_page _cut_locks _cut_done
            _rough_cut_request _caption_split_session _after_caption_paint chinese_script_button
            _studio_ime_composing _caption_following _jump_pending _highlight_seeking _pushing_rough_cut
            _style_application_busy _syncing_layer_from_table _review_fast_select _text_input_in_progress
            _recognition_running _defer_clip_edit_seek _shortcut_is_repeat _selected_video_offset
            _caption_transform_preview_serial _shuttle_speed _active_key_group _caption_transform_preview''',
        WaveformTimeline: '''_track_gain_drag _gain_previews _clip_gain_previews _file_drop_preview _media_drop_preview
            _timing_paint_input _shot_layer owns_shortcut _wave_arrivals _track_resize_near _caption_layout_pending
            _caption_transform_active _gain_line_click _track_gain_row''',
        MpvCanvas: '_frame_step_pending _closing',
        StudioAudioEngine: '_released_video_wait',
        MaskCompositionScene: '_keeping_native_geometry'}
    return {name: vars(owner)[name] for owner, text in names.items() for name in text.split()}


def test_the_value_on_the_class_is_the_one_every_reader_falls_back_to():
    here, wrong = _stands_in(), []
    for path in ROOT.rglob('*.py'):
        source = path.read_text(encoding='utf8')
        if not any(name in source for name in here):
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or len(node.args) < 2:
                continue
            name = node.args[1].value if isinstance(node.args[1], ast.Constant) else None
            if name not in here:
                continue
            if node.func.id == 'hasattr':
                wrong.append(f'{path.name}:{node.lineno} hasattr {name}')       # always true now
            elif node.func.id == 'getattr' and len(node.args) > 2:
                try:
                    fallback = ast.literal_eval(node.args[2])
                except ValueError:
                    fallback = object()
                if fallback != here[name] and not (fallback in (None, False) and here[name] in (None, False)):
                    wrong.append(f'{path.name}:{node.lineno} {name}: {ast.unparse(node.args[2])} is not {here[name]!r}')
    assert not wrong, '\n'.join(wrong)
