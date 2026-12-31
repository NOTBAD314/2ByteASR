"""Opt-in walk through the changes of 2026-12-25: the user's small files come back when they are damaged or gone, half an
emoji no longer stops a project being saved, the drive may go away while a project is open, paid lines are on the disk
batch by batch, and an export leaves a file of the same name alone.

Called by ``rc_studio`` on its disposable copy (case ``data-safety``). Everything it damages it made itself, inside the
output folder. No service is asked.
"""
from __future__ import annotations

import os
from pathlib import Path

from .studio_acceptance_audit import require

COUNT = 6


def exercise(window, p, out, app, wait, pump, log, step, shot):
    with step('small-files'):
        small_files(out, log)
    with step('paid-lines'):
        paid_lines(out, log)
    with step('half-an-emoji'):
        half_an_emoji(p, out, wait, log)
    with step('own-file'):
        own_file(p, out, log)
    with step('drive-away'):                     # last: it opens another project
        drive_away(p, out, wait, pump, log, shot)


def curves():
    from ..runtime_paths import user_data_root
    from ..studio import keyframe_tools as tools
    from ..timeline import easing

    def add(n):
        tools.add_custom_preset(easing.bezier(.1, .4, .2, n / 40))

    def left():
        tools._CACHE.clear()
        have = {curve for _name, curve in tools.load_custom_presets()}
        return sum(easing.bezier(.1, .4, .2, n / 40) in have for n in range(1, COUNT + 1))
    return user_data_root() / 'keyframe_ease_presets.json', add, left


def teaching():
    from ..app import film_notes
    from ..projects.studio_project import studio_data_root
    return (studio_data_root() / 'film-teaching.json', lambda n: film_notes.tick(f'p{n}', 'step'),
            lambda: sum(bool(film_notes.film(f'p{n}')[1]) for n in range(1, COUNT + 1)))


def glossary():
    import subtitle_core as core

    def add(n):
        core.load_learned_term_payload()                 # as the start, the page and every recognition do
        core.add_learned_mapping('我的游戏', f'错字{n}', f'保住的词{n}')
        core.load_learned_term_payload()                 # the list shows the new word: reading keeps the spare copy

    def left():
        raw = Path(core.LEARNED_TERMS_PATH).read_text('utf-8')
        return sum(f'保住的词{n}"' in raw for n in range(1, COUNT + 1))
    return Path(core.LEARNED_TERMS_PATH), add, left


def small_files(out, log):
    """Fill, damage, do one ordinary save, and count what is left of the first six."""
    result = {}
    for name, make in (('curves', curves), ('teaching', teaching), ('glossary', glossary)):
        path, add, left = make()
        require(path.resolve().is_relative_to(out), f'{name} escaped')
        for n in range(1, COUNT + 1):
            add(n)
        require(left() == COUNT, f'{name}: {left()} written')
        for turn, how in enumerate(('half', 'empty', 'gone')):
            raw = path.read_bytes()
            if how == 'gone':
                path.unlink()
            else:
                path.write_bytes(raw[:len(raw) // 2] if how == 'half' else b'')
                os.utime(path, (path.stat().st_mtime - 3600,) * 2)     # damaged a while ago, not half way through a write
            add(30 + turn)
            result[f'{name}-{how}'] = left()
    log('small-files', left=result)
    require(set(result.values()) == {COUNT}, str(result))


def paid_lines(out, log):
    from ..subtitle_rules import recognition_translation as module
    require(module.cache_path().resolve().is_relative_to(out), 'the cache escaped')
    cache = module.load_cache()
    run = module.KeptAnswers(cache)
    for batch in range(3):
        cache.update({f'walk-{batch}-{n}': {'text': '付过钱的译文'} for n in range(40)})
        run.keep(cache)
    seen = sum(key.startswith('walk-') for key in module.load_cache())     # what a start after a crash finds
    run.done(cache)
    after = sum(key.startswith('walk-') for key in module.load_cache())
    log('paid-lines', before_the_end=seen, after=after, run_file_left=run.path.exists())
    require(seen == after == 120 and not run.path.exists(), 'paid lines were lost')


def save(p, wait):
    done = []
    p.project_controller.save(on_finished=lambda _path, error: done.append(error))
    wait(lambda: done, 40)
    return done[0]


def half_an_emoji(p, out, wait, log):
    from ..exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from ..projects.document_read import read_cues
    from ..projects.studio_project import load_project
    key = read_cues(p.project)[2].id
    p.cue_controller.set_text(key, '太好笑了\ud83d')
    try:
        error = save(p, wait)
        text = next(c.text for c in read_cues(load_project(p.project_path)) if c.id == key)
        log('half-an-emoji', error=repr(error), saved=text.encode('unicode_escape').decode())
        made = export_subtitle_artifacts(p.project, out / 'emoji', 'film', SubtitleExportOptions(formats=frozenset({'srt', 'ass'})))
        require(all('太好笑了' in Path(item.path).read_text('utf-8-sig') for item in made if item.path.suffix in ('.srt', '.ass')), 'exported')
    finally:
        p.cue_controller.set_text(key, '太好笑了')
        save(p, wait)
    require(error is None and text.startswith('太好笑了') and '\ud83d' not in text, 'the project was not saved')


def own_file(p, out, log):
    from ..exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    folder = out / 'exported'
    folder.mkdir()
    (folder / 'film.srt').write_text('我自己排的', 'utf-8')
    options = SubtitleExportOptions(formats=frozenset({'srt'}))
    kept = [a.kept for a in export_subtitle_artifacts(p.project, folder, 'film', options) if a.kept]
    again = [a.kept for a in export_subtitle_artifacts(p.project, folder, 'film', options) if a.kept]
    log('own-file', kept=[k.name for k in kept], again=len(again), files=sorted(f.name for f in folder.iterdir()))
    require(len(kept) == 1 and kept[0].read_text('utf-8') == '我自己排的' and not again, 'the file of the user was replaced')


def drive_away(p, out, wait, pump, log, shot):
    from ..projects.document_read import read_cues
    from ..projects.persistence_queue import queue_for
    from ..projects.studio_project import load_project, recovery_to_offer, save_project, studio_data_root
    here, away = out / 'drive', out / 'drive-away'
    here.mkdir()
    film = here / 'film.2byteproj'
    project = load_project(p.project_path)
    project.project_id = 'project-on-a-drive'
    # The window reads some attachments when it opens a project. It never asks for this one, so saving has to.
    project.generation_metadata['independent_asr_runs'] = [f'{n} ' + 'x' * 80 for n in range(900)]
    save_project(project, film)
    attached = list(here.glob('recognition_evidence.*.json.gz'))
    kept = studio_data_root() / 'evidence-kept'
    ready = []
    p.open_project(film, on_ready=lambda: ready.append(1))
    wait(lambda: ready and Path(p.project_path).resolve() == film, 40)
    pump(.5)
    key = read_cues(p.project)[1].id
    p.cue_controller.set_text(key, '断线以前改的')
    require(save(p, wait) is None, 'saved while the drive is there')
    wait(lambda: any(kept.rglob('*.json.gz')), 10)
    here.rename(away)
    p.cue_controller.set_text(key, '断线以后改了两小时')
    p._capture_studio_state()
    p._start_autosave_worker(p._autosave_generation)
    wait(lambda: not queue_for(p).busy, 40)
    pump(.5)
    points = sorted((studio_data_root() / 'autosaves').glob('*.2byteproj'))
    shot('drive-away')
    away.rename(here)
    offered = recovery_to_offer(film)
    back = load_project(offered) if offered else None
    text = next(c.text for c in read_cues(back) if c.id == key) if back else ''
    runs = len(back.generation_metadata.get('independent_asr_runs') or ()) if back else 0
    log('drive-away', attached=len(attached), kept_here=len(list(kept.rglob('*.json.gz'))), points=len(points),
        offered=str(offered), text=text, runs=runs, said=p.save_state.text())
    require(attached and points and text == '断线以后改了两小时' and runs == 900, 'what was done while the drive was away is offered')
    require(save(p, wait) is None, 'saved when the drive is back')
    p.undo_stack.setClean()
