"""Real-window timing: delete a track, speakers, AI glossary review, cut and seek (2026-12-07).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs the ``studio-lean-fast`` acceptance scenario
(``twobyteasr/acceptance/studio_lean_fast_audit.py``) on a generated project: 340 captions of four
speakers 50 ms apart, word evidence, every built-in glossary and one of 10,000 terms. Offline.

    python -X utf8 scripts/verify_studio_lean_fast_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from verify_caption_transform_keyframes_headed import main

COUNT, STEP, SECONDS = 340, 880, 300
LIBRARY, TERMS = '万词压力库', 10_000


def _fixture(out: Path, tools: Path) -> Path:
    import subtitle_core as legacy
    from twobyteasr.projects.studio_project import project_from_runtime_cues, save_project
    folder = out / 'projects' / 'lean-fast'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=640x360:r=30:d={SECONDS}',
                    '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={SECONDS}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(folder / 'talk.mp4')],
                   check=True, timeout=240, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    # A library of 10,000 terms (the reported freeze grew with the library), one of them
    # misspelt in the captions so that the free local match proposes corrections.
    legacy.add_learned_mapping(LIBRARY, '迪摩', '迪莫', category='其他', origin='手动')
    payload = legacy.load_learned_term_payload(strict=True)
    entry = next(item for item in payload['games'].values() if item.get('game') == LIBRARY)
    row = entry['mappings'][0]
    entry['mappings'] += [{**row, 'from': f'压力别名{n}', 'to': f'压力词{n}'} for n in range(TERMS)]
    legacy.atomic_write_json(legacy.LEARNED_TERMS_PATH, payload)
    names = ('迪摩', '圣光迪莫', '团灭', '开黑', 'BOSS战')
    cues, evidence, start = [], {}, 0
    for index in range(COUNT):
        # Four speakers follow each other 50 ms apart: the reported blink. The last speaker's
        # captions are short, so deleting that track leaves 400 ms between its neighbours.
        speaker = index % 4
        end = start + (300 if speaker == 3 else STEP - 50)
        text = f'这是第 {index} 句，说到{names[index % len(names)]}和别的事情 {index * 7919 % 1000}'
        cues.append(SimpleNamespace(cue_id=f'asr-{index}', start=start / 1000, end=end / 1000,
                                    text=text, speaker=f'API_S0{speaker}'))
        evidence[f'segment:{index}'] = dict(
            text=text, start_ms=start, end_ms=end, primary_source='mai',
            words=[dict(text=ch, start_ms=start + n * (end - start) // len(text),
                        end_ms=start + (n + 1) * (end - start) // len(text) - 1, p=.9,
                        candidates=[dict(text=ch, score=.9), dict(text='的', score=.05)]) for n, ch in enumerate(text)])
        start = end + 50
    metadata = {'language': {'code': 'zh', 'requested': 'zh'}}
    project = project_from_runtime_cues(folder / 'talk.mp4', cues, generation_metadata=metadata,
                                        asr_evidence=evidence,
                                        glossary_ids=[str(row['id']) for row in legacy.glossary_catalog()])
    return save_project(project, folder / 'lean-fast.2byteproj')


if __name__ == '__main__':
    raise SystemExit(main('studio-lean-fast', _fixture, __doc__))
