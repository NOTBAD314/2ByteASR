"""Prepare independent native ASS caption rows in bounded data-only batches.

Workers return pre-collision events. Scope selection, collision offsets,
independent parser read-back and publication all remain in the exporting process.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
import marshal
import os
import subprocess
import sys


def _row(fields):
    """A caption row from its ``vars``, with what a styled display copy remembers beside its fields."""
    from ..projects.studio_project import StudioCue
    row = object.__new__(StudioCue)
    vars(row).update(fields)
    return row


def _prepare(data):
    from collections import deque
    from fractions import Fraction
    from ..caption_style.bilingual_layout import project_display_cues
    from ..caption_style.export_caption_metrics import ExportCaptionMetrics
    from ..projects.studio_project import SubtitleProject, StudioMedia, SubtitleStyle, StudioSpeaker
    from ..rendering.ass_compiler import _ass_lines, _style_line
    config, inputs = data
    project = SubtitleProject(media=StudioMedia(**config['media']), cues=[_row(r) for r in inputs],
        styles=[SubtitleStyle(**r) for r in config['styles']], speakers=[StudioSpeaker(**r) for r in config['speakers']],
        effects=config['effects'], style_recipes=config['recipes'], generation_metadata=config['metadata'],
        studio_state=config['state'], render_settings=config['settings'])
    project._export_track_visibility = {}
    cache = project._export_caption_metrics = ExportCaptionMetrics()
    shown = project_display_cues(project, project.cues)
    rate = Fraction(*config['rate']) if config['rate'] else None
    deque(_ass_lines(cues=shown, styles=project.styles, speakers=project.speakers, effects=project.effects,
        style_recipes=project.style_recipes, play_res_x=int(project.render_settings.get('play_res_x',1920)),
        play_res_y=int(project.render_settings.get('play_res_y',1080)), translations=None, frame_rate=rate,
        caption_metrics=cache, karaoke_tag=config.get('karaoke_tag', '')), maxlen=0)
    styles, groups = {}, []
    for cue in shown:
        style = cache.ass_styles[id(cue)]
        # Text-specific ink corrections only move the event's position, never
        # its style-table columns. A style hash also includes the wrap count.
        if style.id not in styles:
            styles[style.id] = _style_line(style)
        groups.append((vars(cue), style.id, cache.ass_events[id(cue)][1]))
    compiled = sum(len(variant[2]) for variant in cache.templates.values())
    return styles, groups, compiled


def prepare_large_scope(project, cues, stop=None):
    if len(cues) < 3200 or getattr(sys, 'frozen', False) or (os.cpu_count() or 1) < 2:
        return None
    from ..caption_style.speaker_names import enabled
    from ..caption_style.word_animation import needs_word_plan
    from ..glossary.glossary_binding import applied_library_ids
    if (enabled(project.studio_state) or project.render_settings.get('_cue_domain') != 'timeline'
        or applied_library_ids(project)[0] or getattr(project, '_visual_glossary_snapshot', None) is not None
        or project.studio_state.get('caption_group_transform') or getattr(project, '_word_animation_plans', None)
        or needs_word_plan(project.effects.get('none', {}))
        or any(c.effect_id != 'none' or c.id.endswith('#tr') for c in cues)):
        return None
    from ..caption_style.caption_parents import ref_of
    if any(ref_of(project, c.id) for c in cues):
        return None  # The workers get no video tracks, so no parents.
    from ..timeline.caption_frame_time import project_frame_rate
    from ..diagnostics.subtitle_export_work import checkpoint
    from ..timeline.studio_edit_sequence import source_cue_id_of
    from ..system.processes import popen_hidden_subprocess
    rate = project_frame_rate(project)
    # Only layer visibility, styling and the stored render translation view
    # feed this path. Exclude owned acoustic/archive data and the edit history from the worker.
    from ..projects.document_read import EDIT_JOURNAL_KEY
    source = project.studio_state
    state = {k:source[k] for k in source if k not in ('caption_timeline','term_word_overrides',EDIT_JOURNAL_KEY)}
    metadata = {k:project.generation_metadata[k] for k in ('language','canonical_terms','glossary_terms')
                if k in project.generation_metadata}
    records = project.generation_metadata.get('translation_records')
    if isinstance(records, dict) and isinstance(records.get('records'), dict):
        metadata['translation_records'] = {'target':records.get('target'), 'records':{}}
    translations = project.generation_metadata.get('translations') or {}
    config = dict(media=vars(project.media), styles=[vars(s) for s in project.styles],
        speakers=[vars(s) for s in project.speakers], effects=project.effects, recipes=project.style_recipes,
        state=state, settings=project.render_settings, rate=rate.as_integer_ratio() if rate else None,
        # The prepared events are written as they are, so the K-axis tags go in here.
        karaoke_tag=getattr(project, '_export_karaoke_tag', ''))
    count = min(6, (os.cpu_count() or 2), max(2, len(cues)//1500))
    block = (len(cues)+count-1)//count
    active, futures, output = [], [], []
    def transfer(proc, rows):
        keys = {key for row in rows for key in (row.id, source_cue_id_of(row.id))}
        view = {key:translations[key] for key in keys if key in translations}
        options = dict(config, metadata=dict(metadata, translations=view))
        payload = marshal.dumps((options, [vars(cue) for cue in rows]), 4)
        result, _ = proc.communicate(payload, timeout=60)
        if proc.returncode:
            raise OSError('ASS projection worker exited')
        return marshal.loads(result)
    with ThreadPoolExecutor(max_workers=count, thread_name_prefix='ass-projection') as pool:
        try:
            for start in range(0,len(cues),block):
                checkpoint()
                proc = popen_hidden_subprocess([sys.executable, '-B', '-m', __name__],
                    purpose='subtitle appearance projection', cwd=str(Path(__file__).resolve().parents[2]),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                active.append(proc)
                futures.append(pool.submit(transfer, proc, cues[start:start+block]))
            remaining = set(futures)
            while remaining:
                _, remaining = wait(remaining, timeout=.05)
                checkpoint()
                if stop is not None and stop.is_set():
                    return None
            cache = project._export_caption_metrics
            for future in futures:
                styles, groups, compiled = future.result()
                cache.worker_template_count += compiled
                cache.worker_count += 1
                for fields, style, events in groups:
                    row = _row(fields)
                    cache.ass_styles[id(row)] = (style, styles[style])
                    cache.ass_events[id(row)] = (row, events)
                    output.append(row)
        except (OSError, ValueError, TypeError, EOFError, subprocess.TimeoutExpired):
            return None
        finally:
            for proc in active:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
    return output


if __name__ == '__main__':
    sys.stdout.buffer.write(marshal.dumps(_prepare(marshal.loads(sys.stdin.buffer.read())), 4))
