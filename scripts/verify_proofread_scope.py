"""Whole film or only the doubtful lines: what does the program really send to the proofreader, and what does it keep?

    python -X utf8 scripts/verify_proofread_scope.py --out tmp/<folder> [--exe <2ByteASR.exe>] [--before <2ByteASR.exe>]

Every step starts the program anew on an isolated profile and recognises a whole film. The recognition service and the
text model are the stand-ins of ``verify_paid_answers.py`` on 127.0.0.1: nothing leaves this computer, nothing is paid.
``--before``: the previous daily recognises the film first, and the new program must not ask again.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT)]
from verify_paid_answers import Program, Services, speech  # noqa: E402

PLAIN = ['我们今天继续看这个故事。', '他说明天再来找你。', '这个地方以前没有人。', '大家觉得怎么样？', '我觉得这样很好。', '等一下我们再回来看。']
# What the recognition service answers in these places: no words, letters in a Chinese line, a number to format.
ODD = {5: '直接放秦权去咬他了。', 14: '这是 dino 的队伍。', 23: '我们直接放秦权吧。'}
NUMBER = {9: '这里一共有十二个人。'}
SWITCH = 'ai_polish_doubtful_only'


def lines(rows, odd):
    texts = {i: PLAIN[i % len(PLAIN)] for i in range(len(rows))}
    texts.update(NUMBER)
    if odd:
        texts.update(ODD)
    return [dict(row, text=texts[i]) for i, row in enumerate(rows)]


def asked_lines(services):
    """Every line the proofreader got, and the requests with the note about the read-only neighbours."""
    cues, noted = [], 0
    for request in services.proofread:
        messages = json.loads(request)['messages']
        cues += json.loads(messages[-1]['content'])['cues']
        noted += '没有列出的句子不需要校对' in messages[0]['content']
    return cues, noted


def saved_summary(out, film):
    """The proofreading counts in the newest report of this film."""
    found = []
    for path in out.rglob('*.json'):
        try:
            text = path.read_text('utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        if '"polishing_summary"' in text and film.stem in text:
            value = json.loads(text)
            if isinstance(value, dict) and isinstance(value.get('polishing_summary'), dict):
                found.append((path.stat().st_mtime, value['polishing_summary']))
    return max(found, key=lambda row: row[0])[1] if found else {}


def walk(program, services, film, rows, before):
    checks, films = {}, program.out / 'films'
    films.mkdir()
    services.rows = lines(rows, odd=True)
    one = films / '有疑点.mp4'
    shutil.copyfile(film, one)

    def paid(result):
        return sum(count for kind, count in result['asked'].items() if kind != 'lyrics')   # sung background: asked every time

    def run(label, target, doubtful=None):
        program.switches.pop(SWITCH, None)
        if doubtful is not None:
            program.switches[SWITCH] = doubtful
        result = program.recognize(label, target)
        cues, noted = asked_lines(services)
        return result, cues, noted

    if before:
        new, program.command = program.command, [str(before)]
        old, cues, _ = run('the previous daily', one)
        program.command = new
        checks['the previous daily asked about the whole film'] = old['passed'] and len(cues) >= len(rows)
        whole, cues, noted = run('new, no choice saved yet', one)
        checks['its answers are kept: nothing is asked again'] = whole['passed'] and not paid(whole)
        checks['and the captions are the same'] = whole['cues'] == old['cues']
    else:
        whole, cues, noted = run('no choice saved: the whole film', one)
        checks['no choice saved: every line is asked, without the note'] = whole['passed'] and len(cues) >= len(rows) and not noted
        checks['no choice saved: no neighbours'] = not any('before' in cue or 'after' in cue for cue in cues)

    some, cues, noted = run('only the doubtful lines', one, True)
    texts = [cue.get('text') or cue.get('moss') or json.dumps(cue, ensure_ascii=False) for cue in cues]
    program.runs[-1]['sent'] = texts
    checks['doubtful: the film is not recognised again'] = some['passed'] and not some['asked']['recognition']
    checks['doubtful: the odd lines are asked'] = all(any(word in text for text in texts) for word in ('秦权', 'dino'))
    checks['doubtful: few lines, with the note and a neighbour'] = 0 < len(cues) <= len(rows) // 3 and noted == len(services.proofread) and any('before' in cue for cue in cues)
    checks['doubtful: the same captions'] = some['cues'] == whole['cues']
    checks['doubtful: numbers are still written as digits'] = any('12' in cue[2] for cue in some['cues'])
    summary = saved_summary(program.out, one)
    program.runs[-1]['summary'] = {k: summary.get(k) for k in ('scope', 'success_cues', 'not_sent_cues', 'fallback_cues')}
    checks['doubtful: the report counts them, none as a failure'] = (summary.get('scope') == 'doubtful' and summary.get('success_cues') == len(cues)
                                                                     and summary.get('not_sent_cues', 0) > 0 and not summary.get('fallback_cues'))
    again, _, _ = run('only the doubtful lines, again', one, True)
    checks['doubtful: and then kept'] = again['passed'] and not paid(again)
    back, _, _ = run('back to the whole film', one, False)
    checks['back to the whole film: the first answers still count'] = back['passed'] and not back['asked']['proofreading'] and back['cues'] == whole['cues']

    services.rows = lines(rows, odd=False)
    two = films / '没有疑点.mp4'
    two.write_bytes(film.read_bytes() + b'\0' * 64)
    clean, _, _ = run('a film without doubts', two, True)
    checks['no doubts: the proofreader is not asked at all'] = clean['passed'] and clean['asked']['recognition'] > 0 and not clean['asked']['proofreading']
    checks['no doubts: whole captions'] = len(clean['cues']) >= len(rows) // 2 and any('12' in cue[2] for cue in clean['cues'])
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--exe', default='')
    parser.add_argument('--before', default='')
    args = parser.parse_args()
    out = args.out.resolve()
    if 'tmp' not in out.parts or out.exists():
        parser.error('--out is a new folder under tmp')
    out.mkdir(parents=True)
    ready = out.parent / 'paid-answers-speech'
    rows, sound = speech(ready)
    services = Services(rows, sound)
    program = Program(out, services, args.exe)
    checks = walk(program, services, ready / 'film.mp4', rows, args.before)
    services.server.shutdown()
    report = dict(passed=all(checks.values()), checks=checks, runs=[{**r, 'cues': len(r['cues'])} for r in program.runs])
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), 'utf-8')
    for name, ok in checks.items():
        print('ok  ' if ok else 'FAIL', name)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
