"""Create an ordinary non-rendering control above the tracked clip."""
from ..i18n import bind_text, tr
from ..playback import adjustment_transform
from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
from ..timeline.studio_media_commands import media_graph_command
from ..timeline.studio_media_pool import set_clip_effect_keys
from ..timeline.video_keyframes import MOTION


def create_control(page, first, end, keys):
    project = page.project
    spec = GeneratorSpec('adjustment', width=project.media.width or 1920,
                         height=project.media.height or 1080, duration_ms=end-first)
    insert = CreateGeneratorCommand(project, spec, first, '')
    insert.asset.display_name = tr('追踪控制层')
    from .rehearsal import one_step
    with one_step(page.undo_stack, project, tr('新建追踪控制层')) as step:
        step.push(insert)
        track_id, clip_id = next((t.id, c.id) for t in step.project.video_tracks for c in t.clips
                                 if c.asset_id == insert.asset.asset_id)
        step.push(media_graph_command(step.project, tr('写入追踪变换'), lambda working: set_clip_effect_keys(
            working, track_id, clip_id, {adjustment_transform.BELOW: False, MOTION: keys})))
    page.object_mask_button.setChecked(False)
    page._ensure_timeline_lane_space()
    page._video_clip_selected(track_id, clip_id)
    page._refresh_video_transform_panel()
    bind_text(page.save_state, '已生成追踪控制层。选中贴图或文字，把父级设为该控制层。')
    return clip_id
