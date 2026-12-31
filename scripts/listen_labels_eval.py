"""Hold a person's listen labels against what the recognition rules did with the same cases.

    python -X utf8 scripts/listen_labels_eval.py <labels.json> <cases.json> [--include-unheard] [--practice] [--json]

``labels.json`` is a label file of the listen check (schema ``2byteasr.listen-labels``), ``cases.json`` the case
list the label set was built from (``v4``: what the rules did). Printed: how much is labelled, how many of each
answer, and for the labelled cases only

* of the words a person says were NOT said: how many the rules removed by themselves, and how many they removed
  or put on the listening list (recall);
* of the words a person says WERE said: how many the rules would have removed (false removal).

Only answers a person made count, and only those given after the word had been heard played (``--include-unheard``
adds the others). A group of fewer than ten gets counts and no rate. Practice labels are refused unless
``--practice`` is given, and then every line says so. The cases are words that only the main recogniser wrote:
the figures speak for such words, not for all recognised text.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LEAST = 10                       # below this a rate says nothing; only the counts are printed
ANSWERS = ('extra', 'spoken', 'corrected', 'moved_left', 'moved_right', 'not_sure', 'editing_need', 'skipped')
OUTCOMES = ('removed', 'listed', 'moved', 'kept', 'not_judged')


class Refused(ValueError):
    pass


def outcome(rule):
    rule = rule or {}
    action = str(rule.get('action') or '')
    if not rule.get('judged'):
        return 'not_judged'
    return {'remove': 'removed', 'review': 'listed', 'move': 'moved', 'keep': 'kept'}.get(action, 'listed')


def rate(part, whole):
    return round(part/whole, 4) if whole >= LEAST else None


def evaluate(data, cases, *, practice=False, include_unheard=False):
    """Counts and rates as a dict. ``cases``: the rows of cases.json."""
    from twobyteasr.subtitle_rules import listen_labels
    data = listen_labels.check(data)
    if listen_labels.is_practice(data) and not practice:
        raise Refused('These labels were made for practice; they are not an evaluation of the real cases.')
    natural = {row['id']: row for row in cases if row.get('solo') and row.get('kind') == 'fake'}
    skipped = dict(not_a_person=0, unknown_case=[], other_word_or_place=[], unheard=0)
    used, answers, reloaded = [], dict.fromkeys(ANSWERS, 0), 0
    for row in data['labels']:
        if not listen_labels.by_person(row):
            skipped['not_a_person'] += 1
            continue
        case = natural.get(row.get('case_id'))
        if case is None:
            skipped['unknown_case'].append(row.get('case_id') or row.get('item_id'))
            continue
        start = (row.get('original_time') or [None])[0]
        if case['text'] != row['word'] or case['set'] != row.get('set') or start is None or abs(float(start)-float(case['start'])) > .03:
            skipped['other_word_or_place'].append(row['case_id'])
            continue
        answers[row['decision']] += 1
        reloaded += bool(row.get('reloaded'))
        if row.get('heard') is not True:
            skipped['unheard'] += 1
            if not include_unheard:
                continue
        used.append((row, outcome(case.get('v4'))))

    def group(*names):
        rules = [rule for row, rule in used if row['decision'] in names]
        return dict(count=len(rules), rules={name: rules.count(name) for name in OUTCOMES})
    extra, spoken = group('extra'), group('spoken')
    labelled = sum(answers.values())
    return dict(
        practice=listen_labels.is_practice(data), include_unheard=include_unheard,
        coverage=dict(cases=len(natural), labelled=labelled, used=len(used), rate=rate(labelled, len(natural))),
        answers=answers, reloaded=reloaded, left_out=skipped,
        extra=dict(extra, removed_rate=rate(extra['rules']['removed'], extra['count']),
                   removed_or_listed_rate=rate(extra['rules']['removed']+extra['rules']['listed'], extra['count'])),
        spoken=dict(spoken, false_removal_rate=rate(spoken['rules']['removed'], spoken['count'])),
        corrected=group('corrected'), moved=group('moved_left', 'moved_right'), not_sure=group('not_sure'))


def _said(part, whole, value):
    return f'{part} / {whole}' + (f'  ({value*100:.1f}%)' if value is not None else f'  (fewer than {LEAST}: no rate)')


def report(result):
    mark = '[PRACTICE - not an evaluation] ' if result['practice'] else ''
    cover, extra, spoken = result['coverage'], result['extra'], result['spoken']
    lines = [f"labelled cases: {_said(cover['labelled'], cover['cases'], cover['rate'])}; used below: {cover['used']}"
             + ('' if result['include_unheard'] else ' (heard before answering)'),
             'answers: ' + ', '.join(f'{name} {count}' for name, count in result['answers'].items()),
             f"confirmed not said: {extra['count']}; rules: " + ', '.join(f'{k} {v}' for k, v in extra['rules'].items()),
             f"  removed by the rules: {_said(extra['rules']['removed'], extra['count'], extra['removed_rate'])}",
             f"  removed or listed:    {_said(extra['rules']['removed']+extra['rules']['listed'], extra['count'], extra['removed_or_listed_rate'])}",
             f"confirmed said: {spoken['count']}; rules: " + ', '.join(f'{k} {v}' for k, v in spoken['rules'].items()),
             f"  the rules would have removed (false removal): {_said(spoken['rules']['removed'], spoken['count'], spoken['false_removal_rate'])}"]
    for name, title in (('corrected', 'another word was said'), ('moved', 'said, but belongs to a neighbour'), ('not_sure', 'not sure')):
        lines.append(f"{title}: {result[name]['count']}; rules: " + ', '.join(f'{k} {v}' for k, v in result[name]['rules'].items()))
    left = result['left_out']
    lines.append(f"left out: answered without hearing it {left['unheard']}{' (counted anyway)' if result['include_unheard'] else ''}, "
                 f"not a person's answer {left['not_a_person']}, not in this case list {left['unknown_case'] or 0}, "
                 f"another word or place under that number {left['other_word_or_place'] or 0}")
    if result['reloaded']:
        lines.append(f"of the answers, {result['reloaded']} came back through a loaded label file")
    return '\n'.join(mark+line for line in lines)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('labels', type=Path)
    parser.add_argument('cases', type=Path)
    parser.add_argument('--include-unheard', action='store_true')
    parser.add_argument('--practice', action='store_true')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(arguments)
    from twobyteasr.subtitle_rules import listen_labels
    try:
        result = evaluate(listen_labels.read(args.labels), json.loads(args.cases.read_text('utf-8')), practice=args.practice,
                          include_unheard=args.include_unheard)
    except (Refused, listen_labels.LabelFileError) as exc:
        print(f'refused: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1) if args.json else report(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
