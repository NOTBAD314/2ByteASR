"""One whole recognition against services on this computer, started by ``--paid-answers-audit <spec.json>``.

The caller counts what its stand-in services were asked, renames the film between two starts and starts this again;
``scripts/verify_paid_answers.py`` is that caller. Runs only on a test profile, and only with addresses on 127.0.0.1.
"""
import contextlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
from urllib.parse import urlsplit


def main(spec_path):
    root = os.environ.get('TWOBYTEASR_TEST_ROOT')
    spec_path = Path(spec_path).resolve()
    if not root or not spec_path.is_relative_to(Path(root).resolve()):
        raise SystemExit('--paid-answers-audit runs only inside TWOBYTEASR_TEST_ROOT')
    spec = json.loads(spec_path.read_text('utf-8'))
    out = spec_path.parent
    result = dict(film=spec['film'], frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable, passed=False)
    with (out / 'program.log').open('a', encoding='utf-8') as stream, contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
        try:
            result.update(recognize(spec))
        except BaseException as error:
            result['error'] = f'{type(error).__name__}: {error}'
            traceback.print_exc()
    spec_path.with_suffix('.result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if result['passed'] else 1


def recognize(spec):
    import subtitle_core as legacy
    from ..diagnostics.build_identity import load_build_identity
    from ..projects.studio_project import load_project
    from ..providers import llm_config
    from ..recognition.service import RunOptions, run_media_queue
    from ..recognition.speaker_strategy import resolve
    urls = [value for key, value in spec['models'].items() if key.endswith('_url')]
    urls += [profile['base_url'] for profile in spec['models'].get('provider_profiles', {}).values()]
    if not urls or any(urlsplit(url).hostname != '127.0.0.1' for url in urls):
        raise ValueError('every service of this check is on 127.0.0.1')
    settings = legacy.RUNTIME_SETTINGS
    settings.setdefault('models', {}).update(spec['models'])
    settings.setdefault('switches', {}).update(spec['switches'])
    for url in urls:
        llm_config.save_api_key_for('custom', url, 'sk-loopback')
    legacy.configure_runtime_asr(settings['models'])
    if spec.get('streamer'):
        from ..glossary import knowledge_base
        knowledge_base.create('streamer', spec['streamer'], summary=spec['summary'])
    options = RunOptions(settings_snapshot_json=json.dumps(settings, ensure_ascii=False),
                         speaker_source=resolve(settings), recognition_language=spec['language'])
    started = time.perf_counter()
    queue = run_media_queue([spec['film']], options)
    media = queue.results[0]
    cues = [(c.start_ms, c.end_ms, c.text, c.speaker_id) for c in load_project(media.project_path).cues] if media.project_path else []
    return dict(passed=media in queue.successes and bool(cues), status=str(media.status), error=media.error, cues=cues,
                seconds=round(time.perf_counter() - started, 1), build=load_build_identity().to_dict())
