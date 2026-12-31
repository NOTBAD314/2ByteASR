"""One HTML file to label a listen label set without the program: a double click opens it, nothing is sent.

    python -X utf8 scripts/build_listen_page.py <label-set project (.2byteproj)> <output .html> [--tools <folder>]

Every case of the set (scripts/build_listen_label_set.py) with a short clip of its recording inside the page.
The answers stay in the browser, and the page writes and reads the same label file as the program
(``2byteasr.listen-labels`` 1, ``tool: "offline-page"``); ``heard`` is true only when the clip was played to
its end, aloud, before the answer.
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEMPLATE = ROOT / 'packaging' / 'listen_trial' / 'page.html'
BEFORE, AFTER = 2.5, 2.0


def clip(ffmpeg, media, start, end):
    done = subprocess.run([str(ffmpeg), '-v', 'error', '-ss', f'{start:.3f}', '-t', f'{end-start:.3f}', '-i', str(media), '-map', '0:a:0',
                           '-c:a', 'libmp3lame', '-b:a', '64k', '-f', 'mp3', '-'], capture_output=True, timeout=120, check=True,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return base64.b64encode(done.stdout).decode('ascii')


def page_data(project, ffmpeg):
    from twobyteasr.subtitle_rules import listen_label_set, listen_labels
    from twobyteasr.subtitle_rules.listen_candidates import reason_text
    from twobyteasr.timeline import listen_commands
    found = listen_label_set.info(project)
    if found is None:
        raise ValueError('this project holds no label set')
    items = listen_label_set.build(project)
    empty = listen_labels.payload(project, items)
    bounds = {row['set']: (row['offset_s'], row['offset_s']+row['seconds']) for row in found['recordings']}
    titles = {row['set']: row['title'] for row in found['recordings']}
    text = {str(cue.id): str(cue.text) for cue in project.cues}

    def movable(item, name):
        try:
            return bool(listen_commands.make_record(project, item, name))
        except listen_commands.DecisionRefused:
            return False                                    # not at that end of the line, or no line there

    def one(item):
        case = items.cases[item['id']]
        low, high = bounds[case['set']]
        start, end = max(low, case['at_s'][0]-BEFORE), min(high, case['at_s'][1]+AFTER)
        return dict(case_id=case['id'], item_id=item['id'], word=case['word'], kind=item['kind'], clock='source',
                    source_range=item['source_range'], set=case['set'], original_time=[case['start'], case['end']], line=case['line'],
                    at=case['at'], prev=text.get(case.get('prev_cue_id'), ''), next=text.get(case.get('next_cue_id'), ''),
                    title=titles[case['set']], said=str(reason_text(item)).split(' · ', 1)[-1], others=case.get('others') or [],
                    rule=case.get('rule') or {}, moves=[movable(item, 'move_prev'), movable(item, 'move_next')], mark=[round(case['at_s'][0]-start, 3), round(case['at_s'][1]-start, 3)],
                    audio=clip(ffmpeg, project.media.path, start, end))
    with ThreadPoolExecutor(6) as pool:
        cases = list(pool.map(one, items.items))
    return dict(schema=empty['schema'], version=empty['version'], practice=empty['practice'], label_set=empty['label_set'],
                project=empty['project'], media=empty['media'], cases=cases)


def build(project_path, output, ffmpeg):
    from twobyteasr.projects.studio_project import load_project
    data = page_data(load_project(project_path), ffmpeg)
    text = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    page = TEMPLATE.read_text('utf-8')
    if page.count('/*DATA*/null') != 1:
        raise ValueError('the page template has no place for the cases')
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(page.replace('/*DATA*/null', text), 'utf-8', newline='\n')
    return dict(page=str(output), cases=len(data['cases']), bytes=output.stat().st_size, practice=data['practice'])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('project', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--tools', type=Path, default=ROOT / 'tools')
    args = parser.parse_args()
    ffmpeg = next(p for p in (args.tools / 'ffmpeg/bin/ffmpeg.exe', args.tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    print(json.dumps(build(args.project, args.output, ffmpeg), ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
