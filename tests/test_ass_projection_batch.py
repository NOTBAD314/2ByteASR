from twobyteasr.caption_style.bilingual_layout import project_display_cues
from twobyteasr.caption_style.export_caption_metrics import ExportCaptionMetrics
from twobyteasr.exports.ass_projection_batch import _prepare
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.rendering.ass_compiler import compile_ass


def test_precollision_events_are_reusable_across_speakers_and_batch_edges():
    cues = [StudioCue('a', 100, 990, '第一行', 'S0'), StudioCue('b', 900, 1500, '两人重叠', 'S1'),
            StudioCue('c', 1350, 2200, '硬换行\n末尾', 'S0'), StudioCue('d', 2300, 2555, '尾部', 'S1')]
    project = SubtitleProject(StudioMedia('', duration_ms=3000), cues=cues,
        speakers=[StudioSpeaker('S0', '甲'), StudioSpeaker('S1', '乙')])
    project.render_settings['_cue_domain'] = 'timeline'
    project.generation_metadata['translations'] = {c.id:'译文'+c.id for c in cues}
    project.studio_state['bilingual'] = {'mode':'bilingual', 'order':'translation_first'}
    project.validate()
    config = dict(media=vars(project.media), styles=[vars(s) for s in project.styles],
        speakers=[vars(s) for s in project.speakers], effects=project.effects, recipes=project.style_recipes,
        metadata=project.generation_metadata, state=project.studio_state, settings=project.render_settings, rate=None)
    cache = ExportCaptionMetrics()
    prepared = []
    for chunk in (cues[:1], cues[1:3], cues[3:]):
        styles, groups, _ = _prepare((config, [vars(c) for c in chunk]))
        for fields, key, events in groups:
            cue = StudioCue(**fields)
            cache.ass_styles[id(cue)] = key, styles[key]
            cache.ass_events[id(cue)] = cue, events
            prepared.append(cue)
    for speaker in ('', 'S0', 'S1'):
        project.cues = [c for c in cues if not speaker or c.speaker_id == speaker]
        expected = compile_ass(project, validated=True, display_cues=project_display_cues(project))
        project._export_caption_metrics = cache
        rows = [c for c in prepared if not speaker or c.speaker_id == speaker]
        actual = compile_ass(project, validated=True, display_cues=rows)
        del project._export_caption_metrics
        assert actual == expected
