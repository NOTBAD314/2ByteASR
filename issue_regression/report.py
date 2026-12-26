"""MATRIX.md, OPEN_DEFECTS.md and RECURRENCE.md, written from the records and the replay evidence."""
from __future__ import annotations

import json

from .history import load_evidence, story
from .registry import HERE, UNSEEN, Registry

NOTICE = '<!-- 由 python -m issue_regression matrix --write 產生，請改 JSON 後重新產生。 -->'
KIND = {'user-report': '使用者回報', 'maintainer-report': '維護者回報', 'feature-request': '功能需求', 'duplicate': '重複回報'}
ROLE = {'original': 'Issue 原資料', 'boundary': '邊界', 'language': '語言', 'entry': '其他入口', 'similar': '相似問題', 'guard': '不可放寬'}
LETTER = {'P': '通過', 'F': '失敗', 'N': '無此功能', 'E': '無法執行', '.': '未測'}


def _cell(text):
    return str(text).replace('|', '\\|').replace('\n', ' ')


def _versions(evidence):
    return [row['name'] for row in evidence['versions']]


def rows_of(registry, evidence, issue):
    names = _versions(evidence)
    result = []
    for case in registry.cases_of(issue):
        row = evidence['results'].get(case.id, '')
        result.append((case, row, story(row, names)))
    return result


def reproduced(registry, issue):
    cases = registry.cases_of(issue)
    if not cases:
        return '—'
    return '已用 Issue 內文的資料重現' if any(case.origin == 'issue-text' for case in cases) else UNSEEN + '（合成案例）'


def state_of(registry, evidence, issue):
    """One line on where the issue really stands, whatever GitHub says about it."""
    record = registry.issues[issue]
    if record.get('duplicate_of'):
        return f"重複，見 #{record['duplicate_of']}"
    rows = [row for row in rows_of(registry, evidence, issue)]
    broken = [row for row in rows if row[2]['state'] == 'broken']
    if any(row[2]['state'] == 'unknown' for row in rows):
        return '尚未驗證'
    if not broken:
        return '已加入，案例全部通過' if record['kind'] == 'feature-request' else '已修復，案例全部通過'
    returned = [row for row in broken if not row[2]['since_start'] and row[2]['first_bad'] == _last_fix(record)]
    if all(row[0].role in ('similar',) for row in broken):
        return f'原問題已修復；另有 {len(broken)} 個相似問題未解決'
    if record['kind'] == 'maintainer-report' and not any(row[0].role == 'original' for row in broken):
        return f'原問題已修復；{len(broken)} 個變體仍失敗'
    return f'**未完全解決**：{len(broken)} 個案例仍失敗' + (f'，其中 {len(returned)} 個是修正後才出現' if returned else '')


def _last_fix(record):
    return 'v' + record['fixes'][-1]['version'] if record.get('fixes') else ''


def matrix(registry: Registry, evidence=None):
    evidence = evidence or load_evidence()
    names = _versions(evidence)
    latest = evidence['versions'][-1]
    lines = [NOTICE, '# Issue 驗證矩陣', '',
             f"驗證到 {latest['name']}（{latest['commit']}）。重播了 {names[0]}–{names[-1]} 共 {len(names)} 個發行版；視窗測試只重播修復前後的版本。", '',
             f'共 {len(registry.issues)} 個 Issue、{len(registry.cases)} 個案例。GitHub 上全部是「已關閉」，下表是實際測試結果。', '',
             '| Issue | 標題 | 類型 | 回報 | 目前實際狀態 | 最早失敗 | 案例（通過／全部） | 原案例 |', '|---|---|---|---|---|---|---|---|']
    for number, record in sorted(registry.issues.items()):
        rows = rows_of(registry, evidence, number)
        good = sum(row[2]['state'] in ('fixed', 'always-good') for row in rows)
        real = [row[2]['first_bad'] for row in rows if row[2]['first_bad'] and row[0].role not in ('guard', 'similar')]
        first = min(real, key=names.index) if real else '—'
        lines.append(f"| [#{number}]({record['url']}) | {_cell(record['title'])} | {KIND[record['kind']]} | {record['reported']} | "
                     f"{state_of(registry, evidence, number)} | {first} | {f'{good}／{len(rows)}' if rows else '—'} | {reproduced(registry, number)} |")
    lines += ['', f'「最早失敗」是測得到的最早版本。{names[2]} 以前的程式結構不同，無法用同一份測試執行，所以 {names[2]} 表示「這一版或更早」。', '', '## 逐項說明']
    for number, record in sorted(registry.issues.items()):
        lines += _section(registry, evidence, names, number, record)
    return '\n'.join(lines) + '\n'


def _section(registry, evidence, names, number, record):
    lines = ['', f"### #{number} {record['title']}", '', '| 項目 | 內容 |', '|---|---|']
    fixes = '；'.join(f"{fix['version']}（`{fix['ref']}`）{fix['what']}" + ('，部分修復' if fix.get('partial') else '') for fix in record['fixes']) or '無'
    rows = rows_of(registry, evidence, number)
    fields = [('問題 ID', f'#{number}'), ('發生版本', record['found_in']), ('使用者操作', record['user_action']), ('預期結果', record['expected']),
              ('實際結果', record['actual']), ('涉及模組', '、'.join(f'`{name}`' for name in record['modules']) or '—'), ('最小重現條件', record['minimal']),
              ('已知修復', fixes), ('既有測試', '、'.join(f'`{name}`' for name in record['existing_tests']) or '無'),
              ('新增案例', f'{len(rows)} 個' if rows else '—'), ('最新原始碼狀態', state_of(registry, evidence, number)),
              ('原案例', f"{reproduced(registry, number)}。{record['original_material']}"), ('審查結論', record['review'])]
    if record.get('follow_ups'):
        fields.insert(5, ('後續留言', '；'.join(record['follow_ups'])))
    lines += [f'| {name} | {_cell(value)} |' for name, value in fields]
    if rows:
        lines += ['', '<details><summary>案例與版本歷史</summary>', '', '| 案例 | 用途 | 說明 | 最早失敗 | 修好 | 目前 |', '|---|---|---|---|---|---|']
        for case, row, told in rows:
            note = '（修正後才出現）' if told['state'] == 'broken' and not told['since_start'] and told['first_bad'] == _last_fix(record) else ''
            lines.append(f"| `{case.id}` | {ROLE[case.role]} | {_cell(case.why)} | {told['first_bad'] or '—'} | "
                         f"{told['fixed_in'] or '—'} | {LETTER.get(row[-1:] or '.', '')}{note} |")
        lines += ['', '</details>']
    return lines


def _short(value, limit=150):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit - 1] + '…'


def open_defects(registry: Registry, evidence=None):
    evidence = evidence or load_evidence()
    names = _versions(evidence)
    count = len(registry.open_ids)
    lines = [NOTICE, '# 尚未真正解決的問題', '', f'以下 {len(registry.open_defects)} 組、{count} 個案例在 {names[-1]} 仍失敗。每一個都可以重跑：', '',
             '```bash', 'python -m issue_regression run --open', '```', '',
             'P1：正常操作會遇到，或修正時新帶進來。P2：常見但有替代做法。P3：少見，或沒有人回報過。', '',
             '| 編號 | 優先 | Issue | 問題 | 案例 | 最早失敗 |', '|---|---|---|---|---|---|']
    ordered = sorted(registry.open_defects, key=lambda group: (group['priority'], int(group['id'][1:])))
    for group in ordered:
        told = [story(evidence['results'].get(case_id, ''), names)['first_bad'] for case_id in group['cases']]
        lines.append(f"| {group['id']} | {group['priority']} | #{group['issue']} | {_cell(group['title'])} | {len(group['cases'])} | "
                     f"{'、'.join(sorted({name for name in told if name}, key=names.index)) or '—'} |")
    for group in ordered:
        lines += ['', f"## {group['id']}　{group['title']}", '', f"**{group['priority']}** · #{group['issue']}", '', group['why'], '',
                  '- 看這裡：' + '、'.join(f'`{name}`' for name in group['where']), f"- 建議：{group['fix']}", '',
                  '| 案例 | 輸入 | 應該 | 說明 |', '|---|---|---|---|']
        for case_id in group['cases']:
            case = registry.cases[case_id]
            lines.append(f'| `{case_id}` | `{_cell(_short(_readable(case.input)))}` | `{_cell(_short(_readable(case.expect), 90))}` | {_cell(case.why)} |')
    return '\n'.join(lines) + '\n'


def _readable(value):
    if set(value) >= {'source', 'answer'}:
        return f"{value['source']} → {value['answer']}"
    if value == {'error': ''}:
        return '接受譯文'
    if 'rows' in value:
        return '｜'.join(str(row[2]) for row in value['rows'])
    if set(value) == {'lines'} or set(value) == {'lines', 'stopped'}:
        return '｜'.join(value['lines'])
    if 'needle' in value:
        return f"在「{value['text']}」找「{value['needle']}」"
    if set(value) == {'hits'}:
        return '找到 ' + ' '.join(value['hits'])
    if 'replies' in value and 'cues' in value:
        return '；'.join(f'{source} → {answer}' for source, answer in value['replies'].items()) or value['cues'][0]
    if 'translations' in value:
        return '｜'.join(value['translations'])
    return value


def recurrence(registry: Registry, evidence=None):
    evidence = evidence or load_evidence()
    names = _versions(evidence)
    areas = json.loads((HERE / 'recurrence.json').read_text(encoding='utf-8'))
    lines = [NOTICE, '# 容易復發的問題', '', areas['about'], '', '| 類別 | 回報或修正次數 | 目前仍失敗 |', '|---|---|---|']
    ranked = sorted(areas['areas'], key=lambda area: -len(area['reports']))
    for area in ranked:
        broken = [case.id for case in registry.select(patterns=area['cases'])
                  if story(evidence['results'].get(case.id, ''), names)['state'] == 'broken'] if area['cases'] else []
        lines.append(f"| {area['title']} | {len(area['reports'])} | {len(broken) if area['cases'] else '沒有案例'} |")
    for area in ranked:
        lines += ['', f"## {area['title']}", '', f"**為什麼會再發生**：{area['why']}", '', f"**怎麼防**：{area['guard']}", '',
                  '| 時間／版本 | 來源 | 內容 |', '|---|---|---|']
        lines += [f"| {row['when']} | {row['source']} | {_cell(row['what'])} |" for row in area['reports']]
    return '\n'.join(lines) + '\n'


DOCUMENTS = {'MATRIX.md': matrix, 'OPEN_DEFECTS.md': open_defects, 'RECURRENCE.md': recurrence}
