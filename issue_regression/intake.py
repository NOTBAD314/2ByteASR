"""A new issue in, a standard record draft out: likely modules, tests to add, related issues,
the few questions worth asking, and the variants to check after the fix.

The draft never claims an expected answer. ``expect: null`` keeps a case out of every run until
somebody has written down what the right behaviour is.
"""
from __future__ import annotations

import json
import re
import subprocess
import urllib.request

from .privacy import scrub
from .registry import HERE, UNSEEN, WORK, Registry

PROJECT = 'NOTBAD314/2ByteASR'
_VERSION = re.compile(r'(?<![\d.])v?([01]\.\d{1,2}(?:\.\d{1,2})?)(?![\d.])', re.IGNORECASE)
_QUOTED = re.compile(r'[「『“"`]([^「」『』“”"`\n]{1,80})[」』”"`]')
_SYSTEMS = (('Windows', r'windows|win1[01]|视窗|視窗'), ('macOS', r'mac\s?os|macbook|\bmac\b|apple silicon'), ('Linux', r'linux|ubuntu|docker'))
_AGAIN = re.compile(r'好像还是|好像還是|还是没|還是沒|依然|仍然|又出现|又出現|再次|之前.{0,12}(?:可以|能)|still|again|regress', re.IGNORECASE)
_STEPS = re.compile(r'点击|點擊|點|按下|选择|選擇|打开|打開|步骤|步驟|然后|然後|click|press|open|steps', re.IGNORECASE)
WEAK = 4                         # below one word in the title plus one in the text
_EXPECTED = re.compile(r'应该|應該|希望|预期|預期|期望|expected|should', re.IGNORECASE)


def areas():
    return json.loads((HERE / 'modules.json').read_text(encoding='utf-8'))


def _hits(keyword, text):
    """An English word has to stand alone: "report" is not in "reporter"."""
    if re.fullmatch(r'[a-z ]+', keyword):
        return len(re.findall(rf'\b{re.escape(keyword)}\b', text))
    return text.count(keyword)


def suggest(title, body, registry: Registry, *, limit=3):
    """The best matching areas, the title counting three times. No keyword, no guess."""
    title, body = str(title).casefold(), str(body).casefold()
    found = []
    for area in areas()['areas']:
        matched = [(keyword, 3 * _hits(keyword.casefold(), title) + min(3, _hits(keyword.casefold(), body)))
                   for keyword in area['keywords']]
        score = sum(value for _keyword, value in matched)
        if score:
            found.append((score, area, [keyword for keyword, value in matched if value]))
    found.sort(key=lambda row: -row[0])
    best = found[0][0] if found else 0
    chosen = [row for row in found if row[0] * 3 >= best][:limit]
    related = list(dict.fromkeys(number for _score, area, _words in chosen for number in area['issues'] if number in registry.issues))
    return {'areas': [{'key': area['key'], 'title': area['title'], 'score': score, 'matched': words}
                      for score, area, words in chosen],
            'modules': list(dict.fromkeys(name for _s, area, _w in chosen for name in area['modules'])),
            'tests': list(dict.fromkeys(name for _s, area, _w in chosen for name in area['tests'])),
            'checks': list(dict.fromkeys(name for _s, area, _w in chosen for name in area['checks'])),
            'related': related,
            'variants': list(dict.fromkeys(name for _s, area, _w in chosen for name in area['variants']))}


def read_facts(title, body):
    """What the text states. A digit such as "1.3 倍" is not a version, so the word is needed or two dots."""
    text = f'{title}\n{body}'
    versions = [match.group(1) for match in _VERSION.finditer(text)
                if match.group(1).count('.') == 2 or re.search(r'版本|version|\[\s*v?$|v$', text[max(0, match.start() - 10):match.start(1)], re.IGNORECASE)]
    return {'versions': list(dict.fromkeys(versions)),
            'systems': [name for name, pattern in _SYSTEMS if re.search(pattern, text, re.IGNORECASE)],
            'seen_before': bool(_AGAIN.search(text)), 'has_steps': len(_STEPS.findall(text)) >= 2,
            'has_expectation': bool(_EXPECTED.search(text)),
            'quoted': list(dict.fromkeys(match.group(1).strip() for match in _QUOTED.finditer(text) if match.group(1).strip()))[:8]}


def questions(facts, suggestion):
    """At most five, the specific ones first; what the text already says is not asked again."""
    table = areas()
    specific = [question for area in table['areas'] if area['key'] in {row['key'] for row in suggestion['areas'][:1]} for question in area['ask']]
    version, system, steps, expected = table['always_ask']
    general = [question for question, known in ((version, facts['versions']), (steps, facts['has_steps']),
                                                (expected, facts['has_expectation']), (system, facts['systems'])) if not known]
    return (specific[:3] + general)[:5] if specific else general


_TEMPLATES = {
    'translation.validate': lambda quoted: {'source': quoted or 'TODO 原文', 'answer': 'TODO 正確譯文', 'language': 'TODO ja/en/ko/zh', 'target': 'zh-Hans'},
    'translation.run': lambda quoted: {'cues': [quoted or 'TODO 原文'], 'replies': {quoted or 'TODO 原文': 'TODO 正確譯文'}, 'language': 'TODO'},
    'translation.locate': lambda _quoted: {'cues': ['TODO'], 'language': 'TODO', 'steps': [{'do': 'fail', 'reasons': {'c0': 'missing'}}], 'clicks': 1},
    'translation.retranslate_one': lambda quoted: {'cues': [quoted or 'TODO 原文'], 'language': 'TODO', 'id': 'c0', 'replies': {}},
    'text.find': lambda quoted: {'text': quoted or 'TODO 字幕文字', 'needle': 'TODO 搜尋字元'},
    'punctuation.project': lambda quoted: {'rows': [[0, 1, quoted or 'TODO 第一條', 'S01'], [1.1, 2, 'TODO 第二條', 'S01']], 'language': 'zh'},
    'punctuation.outputs': lambda quoted: {'rows': [[0, 1, quoted or 'TODO 第一條', 'S01'], [1.1, 2, 'TODO 第二條', 'S01']], 'language': 'zh'},
    'punctuation.workbench': lambda quoted: {'rows': [[0, 1, quoted or 'TODO 第一條', 'S01'], [1.1, 2, 'TODO 第二條', 'S01']], 'language': 'zh'},
    'punctuation.edit': lambda quoted: {'rows': [[0, 1, quoted or 'TODO', 'S01'], [1.1, 2, 'TODO', 'S01']], 'language': 'zh', 'do': 'merge', 'cues': [0, 1]},
    'sources.restore': lambda quoted: {'texts': [quoted or 'TODO', 'TODO']},
    'sources.usable': lambda quoted: {'text': quoted or 'TODO'},
    'script.convert': lambda quoted: {'text': quoted or 'TODO', 'script': 'zh-Hant'},
    'math.caption': lambda quoted: {'text': quoted or 'TODO $x$'},
    'requirements.declares': lambda _quoted: {'file': 'requirements-main.txt', 'package': 'TODO'},
    'source.has_file': lambda _quoted: {'file': 'TODO', 'read_by': 'TODO'},
    'pytest': lambda _quoted: {'file': 'tests/TODO.py', 'select': 'TODO'},
}


def draft(number, title, body, registry: Registry, *, reported='', url=''):
    """(record, case file, report for people). Personal details are taken out before anything else."""
    title, removed_title = scrub(title)
    body, removed_body = scrub(body)
    suggestion, facts = suggest(title, body, registry), read_facts(title, body)
    quoted = facts['quoted'][0] if facts['quoted'] else ''
    asked = questions(facts, suggestion)
    cases = [dict(id=f"{number}-draft-{i}-{check.replace('.', '-')}", check=check, role='boundary', origin='issue-text' if quoted else 'synthetic',
                  why='TODO 這個案例要證明什麼', input=_TEMPLATES[check](quoted), expect=None)
             for i, check in enumerate(suggestion['checks'], 1)]
    missing = 'TODO 使用者沒有寫明'
    record = dict(id=number, title=title, url=url or f'https://github.com/{PROJECT}/issues/{number}', kind='user-report', draft=True,
                  reported=reported, closed='', found_in=', '.join(facts['versions']) or missing, user_action='TODO 用一句話寫操作（不要貼整段原文）',
                  expected='TODO' if facts['has_expectation'] else missing, actual='TODO', modules=suggestion['modules'],
                  minimal='TODO', fixes=[], existing_tests=[], original_material=UNSEEN, review='TODO')
    report = [f'#{number} {title}', '', '可能涉及：' + ('、'.join(f"{row['title']}（{'、'.join(row['matched'])}）" for row in suggestion['areas']) or '沒有命中任何關鍵字，請人工判斷')]
    if suggestion['areas'] and suggestion['areas'][0]['score'] < WEAK:
        report += ['', '線索很少，以下只是起點，請人工確認。']
    report += ['', '模組：'] + [f'- {name}' for name in suggestion['modules']]
    if facts['seen_before']:
        report += ['', '注意：文字顯示以前正常或以前就遇過，請先當作復發處理。']
    if suggestion['related']:
        report += ['', '相關舊問題：'] + [f"- #{n} {registry.issues[n]['title']}" for n in suggestion['related']]
    report += ['', '先跑的測試：'] + [f'- python -m pytest -q {name}' for name in suggestion['tests']]
    report += ['', '要補的案例：'] + [f"- {case['check']}" for case in cases]
    report += ['', '最少要問使用者：'] + [f'- {question}' for question in asked]
    report += ['', '修好後要驗證的變體：'] + [f'- {name}' for name in suggestion['variants']]
    removed = sorted(set(removed_title + removed_body))
    report += ['', '已移除的內容：' + ('、'.join(removed) if removed else '無') + '。人名無法自動辨識，請再看一次草稿。']
    return record, {'issue': number, 'cases': cases}, '\n'.join(report)


def write_draft(record, cases, folder=None):
    """Drafts go to the ignored work folder; moving them into issues/ and cases/ is a decision."""
    folder = folder or WORK / 'inbox'
    folder.mkdir(parents=True, exist_ok=True)
    paths = (folder / f"{record['id']:04d}.issue.json", folder / f"{record['id']:04d}.cases.json")
    if any(path.exists() for path in paths):
        raise FileExistsError(f'{paths[0]} already exists; move or delete the earlier draft first')
    for path, value in zip(paths, (record, cases)):
        path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return paths


def fetch(number=None):
    """Read public issues with GET and nothing else. ``gh`` when present, plain HTTPS otherwise."""
    path = f'repos/{PROJECT}/issues' + (f'/{int(number)}' if number else '?state=all&per_page=100')
    try:
        done = subprocess.run(['gh', 'api', '--method', 'GET', path], capture_output=True, text=True, encoding='utf-8', timeout=60)
        if done.returncode == 0:
            return json.loads(done.stdout)
        problem = done.stderr.strip()[:200]
    except (OSError, subprocess.TimeoutExpired) as exc:
        problem = type(exc).__name__
    try:
        request = urllib.request.Request('https://api.github.com/' + path, method='GET',
                                         headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'issue-regression'})
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.loads(answer.read())
    except OSError as exc:
        raise RuntimeError(f'could not read the issue: {problem or exc}') from exc


def new_issues(registry: Registry, listed):
    """Numbers that have no record yet. Pull requests are not issues."""
    return [row for row in listed if 'pull_request' not in row and row['number'] not in registry.issues]
