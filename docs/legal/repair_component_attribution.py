"""Repair the existing catalog, never infer ownership from a license's author.

No network, dependency changes or product execution. --apply writes only the
existing JSON/Markdown catalog. Without --apply it checks that repair is applied.
Full original materials are never modified. Contextual lines stay as observations.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]


def repair(index):
    for c in index['components']:
        if 'unreviewed_copyright_observations' not in c:
            c['unreviewed_copyright_observations'] = c.get('copyright_evidence', [])
        c['copyright_evidence'] = []
        c['copyright_attribution'] = []
        for relative in c['local_materials']:
            p = ROOT / relative
            if p.suffix in {'.gz', '.xz', '.bz2'}:
                continue
            s = p.read_text('utf-8-sig', errors='replace')
            # Only a component-specific MIT/BSD notice preceding its grant.
            # Qt's license template collection is NOT component attribution.
            if '/qt/' in relative or '/common/' in relative:
                continue
            grant = re.search(r'Permission is hereby granted|Redistribution and use in source and binary forms', s)
            if not grant or grant.start() > 3000:
                continue
            prefix = s[:grant.start()]
            if any(x in prefix.lower() for x in ('this license is copyright', 'free software foundation', 'treaty', '[year]', '<year>')):
                continue
            for line_no, line in enumerate(prefix.splitlines(), 1):
                q = line.strip().strip('*').strip()
                if re.match(r'(?i)^copyright\s*(?:\([cC]\)|©)?\s*\d{4}', q) and len(q) < 300:
                    c['copyright_attribution'].append({'notice': q, 'path': relative, 'line': line_no,
                        'status': 'component-specific notice; not an exhaustive ownership determination'})
        # Exact-version source headers are specific evidence, not generic grants.
        header = {'qt:Qt6DataVisualization': 'qbardataitem.h.txt',
                  'qt:Qt6VirtualKeyboard': 'qvirtualkeyboardinputcontext.h.txt'}.get(c['id'])
        if header:
            rel = 'licenses/materials/qt/6.9.2/' + header
            c['copyright_attribution'].append({'notice': 'Copyright (C) 2016 The Qt Company Ltd.',
                'path': rel, 'line': 1, 'status': 'representative module source header; not all contributors'})
        c['copyright_evidence'] = list(dict.fromkeys(a['notice'] for a in c['copyright_attribution']))
        c['copyright'] = ('；'.join(c['copyright_evidence']) if c['copyright_evidence'] else
            '组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者')
    index['copyright_attribution_method'] = ('Only component-specific leading MIT/BSD notices and explicitly checked source headers are displayed; '
        'other extracted lines remain unreviewed observations, never component owners. Original text/hash unchanged.')
    return index


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--apply', action='store_true'); args = ap.parse_args()
    path = ROOT / 'licenses/component-index.json'
    old = json.loads(path.read_text('utf8')); new = repair(json.loads(json.dumps(old)))
    catalog = ROOT / 'licenses/COMPONENTS.md'; text = catalog.read_text('utf8')
    iterator = iter(new['components'])
    def row(match):
        c = next(iterator)
        return '- 许可：' + ' '.join(str(c['license']).split()) + '。组件版权声明：' + c['copyright'] + '。\n'
    updated = re.sub(r'^- (?:许可/权利人：|许可：).*?(?=^- 来源：)', row, text, flags=re.M | re.S)
    assert next(iterator, None) is None
    note = ('版权字段仅展示可定位到组件专属授权前言或核对过的源文件头的声明，不代表穷尽全部权利人。'
            '通用许可起草者、字体例外和条约句子不作为组件权利人；未核实项保留状态，完整原文不裁剪。')
    if note not in updated:
        updated = updated.replace('# 实际发行组件与许可材料目录\n', '# 实际发行组件与许可材料目录\n\n' + note + '\n')
    if args.apply:
        path.write_text(json.dumps(new, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
        catalog.write_text(updated, encoding='utf8')
    else:
        assert old == new and text == updated, 'Run --apply to repair attribution'
    print(json.dumps({'attribution_repaired': True, 'original_materials_unchanged': True}))


if __name__ == '__main__':
    main()
