"""The Issue Regression command line. ``python -m issue_regression --help`` lists the commands.

Nothing here writes to GitHub: issues are read with GET, and drafts stay in ``tmp/``.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

from . import generate, history, intake, privacy, registry, report, runner
from .registry import HERE, REPOSITORY, UNSEEN, WORK

EXIT_OK, EXIT_PROBLEM, EXIT_USAGE = 0, 1, 2
WORD = {'broken': '仍失敗', 'fixed': '已修好', 'always-good': '一直正常', 'unknown': '未測'}


def say(*parts):
    print(*parts, flush=True)


def _chosen(records, options):
    cases = records.select(issues=options.issue or (), patterns=options.case or ())
    if getattr(options, 'open', False):
        cases = [case for case in cases if case.id in records.open_ids]
    if getattr(options, 'data_only', False):
        cases = [case for case in cases if case.check != 'pytest']
    if not cases:
        raise SystemExit('沒有符合條件的案例。')
    return cases


def _known(records, number):
    if number not in records.issues:
        raise SystemExit(f'沒有 #{number} 的紀錄。新 Issue 請用 intake。')
    return records.issues[number]


# --- looking ---------------------------------------------------------------

def cmd_list(records, _options):
    evidence = history.load_evidence()
    for number, record in sorted(records.issues.items()):
        say(f"#{number:<3} {report.state_of(records, evidence, number).replace('**', '')}｜{record['title']}")
    return EXIT_OK


def cmd_show(records, options):
    record, evidence = _known(records, options.number), history.load_evidence()
    if options.json:
        say(json.dumps({**record, 'cases': [vars(case) for case in records.cases_of(options.number)]}, ensure_ascii=False, indent=1))
        return EXIT_OK
    names = [row['name'] for row in evidence['versions']]
    say('\n'.join(report._section(records, evidence, names, options.number, record)).strip())
    return EXIT_OK


def cmd_history(records, options):
    """Where each case broke and was fixed, and the commits to read first."""
    _known(records, options.number)
    evidence = history.load_evidence()
    names, starts = [row['name'] for row in evidence['versions']], {}
    for case, row, told in report.rows_of(records, evidence, options.number):
        say(f"{case.id:<34} {row}  {WORD[told['state']]}"
            + (f"，{told['first_bad']} 起失敗" + ('（或更早）' if told['since_start'] else '') if told['first_bad'] else '')
            + (f"，{told['fixed_in']} 修好" if told['fixed_in'] else '') + (f"，{told['returned_in']} 又失敗" if told['returned_in'] else ''))
        if told['first_bad'] and not told['since_start']:
            starts.setdefault(told['first_bad'], []).append(case.id)
    say(f'\n{names[0]} → {names[-1]}，每個字母是一個版本：P 通過、F 失敗、N 無此功能、E 無法執行、. 未測')
    modules = [name for name in records.issues[options.number]['modules'] if (REPOSITORY / name).exists()]
    for first_bad, case_ids in sorted(starts.items(), key=lambda row: names.index(row[0])):
        say(f'\n{first_bad} 起失敗（{len(case_ids)} 個案例），先看這些提交：')
        for line in history.suspects(first_bad, names, modules) or ['（這些模組在該版本沒有變動）']:
            say('  ' + line)
    return EXIT_OK


def cmd_recurrence(records, _options):
    say(report.recurrence(records).split('\n', 2)[2].strip())
    return EXIT_OK


# --- running ---------------------------------------------------------------

def cmd_run(records, options):
    """Known open defects may fail; anything else that does not pass is a problem."""
    cases = _chosen(records, options)
    tree = Path(options.tree).resolve() if options.tree else REPOSITORY
    outcomes = runner.run(cases, tree, python=options.python, timeout=options.timeout, progress=say)
    known, bad, promotable = 0, [], []
    for case in cases:
        outcome, is_open = outcomes[case.id], case.id in records.open_ids
        if outcome.status == runner.PASS:
            promotable += [case.id] * is_open
        elif is_open and outcome.status == runner.FAIL and not options.strict:
            known += 1
        else:
            bad.append((case, outcome))
        if options.verbose:
            say(f'{outcome.status:<5} {case.id} {outcome.detail}'.rstrip())
    for case, outcome in bad:
        say(f'\n✗ {case.id}（#{case.issue}，{case.why}）\n  應該：{json.dumps(case.expect, ensure_ascii=False)}\n  {outcome.status}：{outcome.detail}')
    passed = sum(outcome.status == runner.PASS for outcome in outcomes.values())
    say(f'\n{len(cases)} 個案例：{passed} 通過，{len(bad)} 失敗' + (f'，{known} 個已知未解決' if known else ''))
    if promotable:
        say('這些已知問題現在通過了，請從 open_defects.json 移除編號，讓它們成為永久測試：\n  ' + '\n  '.join(promotable))
    if options.json:
        Path(options.json).write_text(json.dumps({key: vars(value) for key, value in outcomes.items()}, ensure_ascii=False, indent=1) + '\n',
                                      encoding='utf-8')
    return EXIT_PROBLEM if bad else EXIT_OK


def cmd_replay(records, options):
    """Run today's cases on released versions. The checkout is not touched."""
    names = history.released()
    if options.version:
        for name in options.version:
            history.describe(name)                      # an unknown name stops here
        names = options.version
    elif options.since:
        names = [name for name in names if history.version_key(name) >= history.version_key(options.since)]
    if not names:
        raise SystemExit('找不到版本標籤。先執行：git fetch --tags')
    cases, started = _chosen(records, options), time.monotonic()
    outcomes = history.replay(cases, names, python=options.python, jobs=options.jobs, timeout=options.timeout, progress=say)
    say(f'{len(names)} 個版本，{len(cases)} 個案例，{time.monotonic() - started:.0f} 秒')
    if options.save:
        evidence = history.load_evidence()
        for name in names:
            if name in history.released():
                history.merge(evidence, name, history.describe(name), outcomes[name])
        history.save_evidence(evidence)
        say('已更新 evidence/replay.json。接著執行：python -m issue_regression matrix --write')
    else:
        for case in cases:
            say(f"{case.id:<34} {''.join(history.LETTER[outcomes[name][case.id].status] for name in names)}")
    return EXIT_OK


# --- making material -------------------------------------------------------

def cmd_generate(records, options):
    kinds = options.kind or [kind for kind in generate.KINDS if kind != 'video']
    issues = options.issue or sorted(records.issues)
    for number in issues:
        _known(records, number)
    out = Path(options.out) if options.out else WORK / 'generated'
    for path in generate.generate(records, issues, kinds, out, python=options.python):
        say(path)
    say(f'影片、工程、字幕與步驟都是合成內容：{UNSEEN}。')
    return EXIT_OK


def cmd_serve(_records, options):
    from .serve import make_server
    replies = json.loads(Path(options.replies).read_text(encoding='utf-8'))['replies']
    server = make_server(replies, model=options.model, port=options.port, log=say)
    say(f'http://127.0.0.1:{server.server_port}/v1　模型：{options.model}　共 {len(replies)} 句。Ctrl+C 停止。')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return EXIT_OK


def cmd_desktop(records, options, ask=input):
    """Walk through the steps of one scene and write down what the tester saw."""
    scene = next((row for row in generate.scenes() if row['name'] == options.scene), None)
    if scene is None:
        say('可用的場景：\n  ' + '\n  '.join(f"{row['name']}　#{row['issue']} {row['title']}" for row in generate.scenes()))
        return EXIT_USAGE if options.scene else EXIT_OK
    say(f"#{scene['issue']} {records.issues[scene['issue']]['title']}\n{UNSEEN}：內容為合成。\n\n準備：")
    for line in scene['prepare']:
        say('  ' + line)
    results = []
    for i, (action, expected) in enumerate(scene['steps'], 1):
        say(f'\n{i}. {action}\n   應該：{expected}')
        answer = ''
        while answer not in ('p', 'f', 's', 'q'):
            answer = ask('   p 通過 / f 失敗 / s 跳過 / q 停止：').strip().lower()[:1]
        if answer == 'q':
            break
        note, _removed = privacy.scrub(ask('   看到什麼（可留空）：').strip()) if answer == 'f' else ('', [])
        results.append({'step': i, 'action': action, 'expected': expected, 'result': {'p': 'pass', 'f': 'fail', 's': 'skipped'}[answer], 'note': note})
    done = {'scene': scene['name'], 'issue': scene['issue'], 'original_case': UNSEEN, 'system': f'{platform.system()} {platform.release()}',
            'complete': len(results) == len(scene['steps']) and all(row['result'] != 'skipped' for row in results), 'steps': results}
    folder = Path(options.out) if options.out else WORK / 'desktop'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{scene['name']}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(done, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    say(f'\n已存檔：{path}')
    return EXIT_PROBLEM if any(row['result'] == 'fail' for row in results) else EXIT_OK


# --- new issues ------------------------------------------------------------

def _issue_text(options):
    """(number, title, body, date, url) from --number, a saved JSON or a text file."""
    if options.file:
        text = Path(options.file).read_text(encoding='utf-8') if options.file != '-' else sys.stdin.read()
        try:
            row = json.loads(text)
        except ValueError:
            row = None
        if not isinstance(row, dict):
            title, _newline, body = text.strip().partition('\n')
            row = {'title': options.title or title, 'body': body if not options.title else text}
    elif options.number:
        row = intake.fetch(options.number)
        if 'pull_request' in row:
            raise SystemExit(f'#{options.number} 是 Pull Request，不是 Issue。')
    else:
        raise SystemExit('請給 --number 或 --file。')
    return (int(options.number or row.get('number') or 0), str(row.get('title') or ''), str(row.get('body') or ''),
            str(row.get('created_at') or '')[:10], str(row.get('html_url') or ''))


def cmd_intake(records, options):
    number, title, body, reported, url = _issue_text(options)
    if not number:
        raise SystemExit('文字檔沒有 Issue 編號，請加 --number。')
    if number in records.issues:
        raise SystemExit(f'#{number} 已有紀錄：{HERE / "issues" / f"{number:04d}.json"}')
    record, cases, text = intake.draft(number, title, body, records, reported=reported, url=url)
    say(text)
    try:
        paths = intake.write_draft(record, cases, Path(options.out) if options.out else None)
    except FileExistsError as exc:
        raise SystemExit(str(exc)) from exc
    say('\n草稿：\n  ' + '\n  '.join(map(str, paths)))
    say('把 TODO 與 expect 填好、刪掉 draft，再分別移到 issue_regression/issues/ 與 issue_regression/cases/，檔名用四位數編號。')
    return EXIT_OK


def cmd_suggest(records, options):
    _number, title, body, _reported, _url = _issue_text(options)
    say(intake.draft(options.number or 0, title, body, records)[2])
    return EXIT_OK


def cmd_fetch(records, _options):
    """Public issues that have no record yet."""
    found = intake.new_issues(records, intake.fetch())
    for row in found:
        say(f"#{row['number']}　{row['state']}　{privacy.scrub(row['title'])[0]}")
    say(f'{len(found)} 個 Issue 還沒有紀錄。' + ('用 intake --number 編號 建立草稿。' if found else ''))
    return EXIT_OK


# --- keeping the records honest --------------------------------------------

def cmd_validate(records, _options):
    found = registry.problems(records)
    evidence = history.load_evidence()
    names = [row['name'] for row in evidence['versions']]
    found += [f'open_defects.json: {case_id} 在 {names[-1]} 沒有失敗紀錄，不能列為未解決' for case_id in sorted(records.open_ids)
              if evidence['results'].get(case_id, '.')[-1] != 'F']
    found += privacy.check_files(sorted(HERE.rglob('*.json')))
    for line in found:
        say(line)
    say('紀錄沒有問題。' if not found else f'{len(found)} 個問題')
    return EXIT_PROBLEM if found else EXIT_OK


def cmd_matrix(records, options):
    changed = []
    for name, write in report.DOCUMENTS.items():
        text, path = write(records), HERE / name
        if not path.is_file() or path.read_text(encoding='utf-8') != text:
            changed.append(name)
            if options.write:
                path.write_text(text, encoding='utf-8')
    if options.write:
        say('已更新：' + '、'.join(changed) if changed else '沒有變動。')
        return EXIT_OK
    if options.check:
        say('與資料不同，請執行 matrix --write：' + '、'.join(changed) if changed else '文件與資料一致。')
        return EXIT_PROBLEM if changed else EXIT_OK
    say(report.matrix(records))
    return EXIT_OK


def cmd_privacy(_records, options):
    found = privacy.check_files([Path(name) for name in options.files])
    for line in found:
        say(line)
    say('沒有找到個人資訊（人名無法自動辨識）。' if not found else f'{len(found)} 處需要處理')
    return EXIT_PROBLEM if found else EXIT_OK


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m issue_regression', description='兔白字幕：歷史 Issue 的重現、重播與新 Issue 建檔。只讀取 GitHub，不會留言或修改。')
    commands = parser.add_subparsers(dest='command', required=True, metavar='指令')

    def add(name, function, text):
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(function=function)
        return command

    def choosing(command):
        command.add_argument('--issue', type=int, action='append', help='只選這個 Issue，可重複')
        command.add_argument('--case', action='append', help='案例編號，可用 * ，可重複')
        command.add_argument('--data-only', action='store_true', help='跳過視窗測試')
        command.add_argument('--timeout', type=float, default=300, help='每個版本或每個視窗測試的秒數上限')
        command.add_argument('--python', default='', help='用另一個 Python 執行產品程式')
        return command

    add('list', cmd_list, '列出所有 Issue 與實際狀態')
    show = add('show', cmd_show, '一個 Issue 的完整紀錄')
    show.add_argument('number', type=int)
    show.add_argument('--json', action='store_true')
    add('history', cmd_history, '每個案例在哪一版壞掉、哪一版修好、先看哪些提交').add_argument('number', type=int)
    add('recurrence', cmd_recurrence, '容易復發的問題')

    run = choosing(add('run', cmd_run, '在目前的原始碼執行案例'))
    run.add_argument('--open', action='store_true', help='只跑尚未解決的案例')
    run.add_argument('--strict', action='store_true', help='已知未解決的也算失敗')
    run.add_argument('--tree', default='', help='改測另一份原始碼資料夾')
    run.add_argument('--json', default='', help='把結果寫到檔案')
    run.add_argument('-v', '--verbose', action='store_true')
    replay = choosing(add('replay', cmd_replay, '在舊版本重播案例'))
    replay.add_argument('--version', action='append', help='標籤或提交，可重複；預設為所有發行版')
    replay.add_argument('--since', default='', help='從這個標籤開始')
    replay.add_argument('--jobs', type=int, default=3)
    replay.add_argument('--save', action='store_true', help='寫入 evidence/replay.json（只記發行版）')

    make = add('generate', cmd_generate, '產生測試檔、固定回覆、字幕、影片、工程與 Windows 步驟')
    make.add_argument('--issue', type=int, action='append')
    make.add_argument('--kind', action='append', choices=generate.KINDS, help='預設全部，但不含影片')
    make.add_argument('--out', default='')
    make.add_argument('--python', default='')
    serve = add('serve', cmd_serve, '在本機提供固定模型回覆，讓桌面程式連線')
    serve.add_argument('replies')
    serve.add_argument('--port', type=int, default=8765)
    serve.add_argument('--model', default='fixed-replies')
    desktop = add('desktop', cmd_desktop, '逐步執行 Windows 重播步驟並記錄結果')
    desktop.add_argument('scene', nargs='?', default='')
    desktop.add_argument('--out', default='')

    for name, function, text in (('intake', cmd_intake, '新 Issue → 標準紀錄草稿'), ('suggest', cmd_suggest, '只顯示建議，不建檔')):
        command = add(name, function, text)
        command.add_argument('--number', type=int, default=0, help='Issue 編號；沒有 --file 時從 GitHub 讀取')
        command.add_argument('--file', default='', help='Issue 的 JSON 或文字檔，- 表示標準輸入')
        command.add_argument('--title', default='')
        if name == 'intake':
            command.add_argument('--out', default='')
    add('fetch', cmd_fetch, '列出 GitHub 上還沒建檔的 Issue')

    add('validate', cmd_validate, '檢查紀錄、未解決清單與個人資訊')
    matrix = add('matrix', cmd_matrix, 'Issue 驗證矩陣')
    matrix.add_argument('--write', action='store_true', help='更新三份 Markdown')
    matrix.add_argument('--check', action='store_true', help='只檢查 Markdown 是否最新')
    add('privacy', cmd_privacy, '檢查檔案有沒有個人資訊').add_argument('files', nargs='+')
    return parser


def main(arguments=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')      # a Windows console may use cp950 or cp936
    options = build_parser().parse_args(arguments)
    try:
        return options.function(registry.load(), options)
    except (registry.RecordError, RuntimeError, OSError) as exc:
        say(f'錯誤：{exc}')
        return EXIT_PROBLEM
