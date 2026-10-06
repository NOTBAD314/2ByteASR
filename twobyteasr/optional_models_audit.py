# SPDX-License-Identifier: GPL-3.0-only
"""Explicit local audit through the normal queue; raw data stays under tmp."""
from pathlib import Path
import contextlib
import copy
import json
import os
import sys
import traceback

def main(spec_path):
    spec_path=Path(spec_path).resolve();spec=json.loads(spec_path.read_text('utf8'))
    output=Path(spec['output']).resolve()
    boundary=(Path(os.environ.get('TWOBYTEASR_INVOKER_CWD') or Path.cwd())/'tmp').resolve()
    if not output.is_relative_to(boundary) or not spec_path.is_relative_to(boundary):raise ValueError('Owned tmp boundary required')
    output.mkdir(parents=True,exist_ok=True)
    import subtitle_core as legacy
    from .settings import DEFAULT_SETTINGS
    from . import cache,reporting
    from .service import RunOptions,run_media_queue
    settings=copy.deepcopy(DEFAULT_SETTINGS)
    settings['switches'].update(enable_ai_polish=False,use_ai_grouping=False,unified_glm_processing=False)
    settings['models'].update(primary_asr_backend=spec['model_key'],speaker_source=spec.get('speaker_source','native'),
        firered_asr_backend='local',qwen_asr_backend='off')
    legacy.adopt_profile_runtime_settings(settings)
    if spec.get('mode')=='ui':
        import moss_firered_pipeline as pipeline
        from .optional_models_headed_audit import run
        return run(spec,output,legacy,pipeline)
    legacy.CACHE_ROOT=cache.CACHE_ROOT=str(output/'cache');reporting.REPORT_ROOT=output/'reports'
    media=Path(spec['audio']).resolve()
    if not media.is_relative_to(output):raise ValueError('Normal export requires an owned media copy')
    result=dict(executable=sys.executable,frozen=bool(getattr(sys,'frozen',False)),model_key=spec['model_key'],
        speaker_source=spec.get('speaker_source','native'),test_kind='engineering integration; no acoustic accuracy claim')
    with (output/'runtime.log').open('w',encoding='utf8') as stream,contextlib.redirect_stdout(stream),contextlib.redirect_stderr(stream):
        try:
            options=RunOptions(settings_snapshot_json=json.dumps(settings),speaker_source=result['speaker_source'],
                output_speaker_tracks=True,expected_speakers=0,studio_project_path=str(output/'result.2byteproj'))
            queue=run_media_queue([str(media)],options=options)
            result.update(queue=[vars(item) for item in queue.results],passed=not queue.failures and bool(queue.successes))
        except BaseException as exc:
            result.update(passed=False,error=f'{type(exc).__name__}: {exc}');traceback.print_exc()
    (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    return 0 if result['passed'] else 1
