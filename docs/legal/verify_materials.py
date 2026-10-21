"""Read-only material/packaging review, not a license compliance certification.

Run from any directory with Python 3.10+. No network or product imports.
Only an explicitly requested NEW --output under repository tmp/ is written.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def literal_assignments(path):
    tree = ast.parse(path.read_text('utf-8-sig'))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                pass
    return tree, values


def verify():
    index = json.loads((ROOT / 'licenses/component-index.json').read_text('utf8'))
    components = index['components']
    assert len(components) == index['component_count']
    assert len({c['id'] for c in components}) == len(components)
    files = index['material_files']
    assert len({m['path'] for m in files}) == len(files)
    indexed = {m['path'] for m in files}
    for record in files:
        p = (ROOT / record['path']).resolve()
        assert p.is_relative_to(ROOT / 'licenses')
        assert p.is_file() and p.stat().st_size == record['bytes'] > 0, record['path']
        assert digest(p) == record['sha256'], record['path']
    for c in components:
        assert set(c['scopes']) <= set('ABCDE')
        assert c['audit_evidence_status'] == c['evidence_status']
        assert all(p in indexed for p in c['local_materials'])
        assert all(Path(e.get('path', '')).suffix.lower() not in {'.dll', '.pyd', '.exe', '.node'}
                   for e in c['license_evidence']), c['id']

    authored = ['THIRD_PARTY_NOTICES.md', 'CONTRIBUTING.md', 'licenses/COMPONENTS.md',
                'licenses/MODELS.md', 'licenses/SOURCES.md', 'licenses/DISTRIBUTION-STATUS.md',
                'docs/legal/README.md', 'docs/legal/REVIEW.md']
    link_count = 0
    for relative in authored:
        p = ROOT / relative
        for target in re.findall(r'\]\(([^)]+)\)', p.read_text('utf-8-sig')):
            if '://' in target or target.startswith('#'):
                continue
            path = target.split('#')[0]
            if path:
                assert (p.parent / path).exists(), (relative, target)
                link_count += 1

    # Inspect actual build rules without importing main(), changing dependencies,
    # instantiating Qt, or building a product. Execute only the pure path predicate.
    build_tree, build_values = literal_assignments(ROOT / 'scripts/build_release.py')
    folders = next(ast.literal_eval(n.iter) for n in ast.walk(build_tree)
                   if isinstance(n, ast.For) and isinstance(n.target, ast.Name) and n.target.id == 'folder')
    assert 'licenses' in folders and 'docs' not in folders and 'docs/legal' not in folders
    assert {'LICENSE', 'THIRD_PARTY_NOTICES.md'} <= build_values['ROOT_FILES']
    assert 'NOTICE' not in build_values['ROOT_FILES']
    for rel in indexed:
        assert Path(rel).suffix.lower() not in build_values['BAD_EXT'], rel
        assert not any(p.lower() in build_values['EXCLUDED'] for p in Path(rel).parts), rel
    identity_tree, identity_values = literal_assignments(ROOT / 'twobyteasr/build_identity.py')
    fn = next(n for n in identity_tree.body if isinstance(n, ast.FunctionDef) and n.name == '_is_source_file')
    namespace = dict(identity_values, Path=Path)
    exec(compile(ast.Module(body=[fn], type_ignores=[]), '<pure source path predicate>', 'exec'), namespace)
    drafts = ['docs/legal/LICENSE.proposed.txt', 'docs/legal/README.md',
              'docs/legal/REVIEW.md', 'docs/legal/review-evidence.json', 'docs/legal/verify_materials.py']
    assert all(not namespace['_is_source_file'](p) for p in drafts)
    spec_tree = ast.parse((ROOT / 'packaging/2byteasr_main.spec').read_text('utf-8-sig'))
    pairs = next(ast.literal_eval(n.iter) for n in spec_tree.body if isinstance(n, ast.For)
                 and isinstance(n.target, ast.Tuple)
                 and [x.id for x in n.target.elts if isinstance(x, ast.Name)] == ['source', 'destination'])
    assert ('licenses', 'licenses') in pairs
    assert not any(a == 'docs' or a.startswith('docs/legal') for a, _ in pairs)
    inno = (ROOT / 'installer/2ByteASR-frozen.iss').read_text('utf-8-sig')
    assert 'LicenseFile={#PayloadDir}\\LICENSE' in inno
    assert 'Source: "{#PayloadDir}\\*"' in inno and 'recursesubdirs' in inno

    root_license = (ROOT / 'LICENSE').read_text('utf-8-sig')
    assert digest(ROOT / 'LICENSE') == '3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986'
    assert 'SPDX-License-Identifier: GPL-3.0-only' in (ROOT / 'PROJECT_LICENSE.md').read_text('utf-8-sig')
    draft = (ROOT / 'docs/legal/LICENSE.proposed.txt').read_text('utf8')
    assert '历史未采用方案' in draft and 'GPL-3.0-only' in draft
    for p in (ROOT / 'licenses').rglob('*'):
        assert not p.name.endswith('.proposed.txt'), p
    return {'component_count': len(components), 'material_files': len(files),
            'material_bytes': sum(x['bytes'] for x in files),
            'sha256_and_sizes_valid': True, 'local_links_checked': link_count,
            'source_packaging_rule_coverage': True, 'legal_drafts_excluded_by_current_rules': True,
            'root_gpl3_only_adopted': True, 'audit_evidence_statuses_preserved': True,
            'installer_rebuilt': None, 'installer_contains_new_materials_verified': None,
            'limitation': 'Static file/rule checks only; not complete legal clearance, dependency replacement validation or new Setup acceptance.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output:
        out = args.output.resolve()
        assert out.is_relative_to(ROOT / 'tmp') and not out.exists()
    result = verify()
    if args.output:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
