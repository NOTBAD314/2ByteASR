"""Issue records, cases and the list of still-open defects, read from the JSON files beside this one."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parent
WORK = REPOSITORY / 'tmp' / 'issue-regression'          # ignored by git
UNSEEN = '尚未重現原案例'

# original: words or data given in the issue itself. guard: must keep being refused or left alone,
# so that a fix cannot pass by switching a check off. entry: the same problem through another way in.
ROLES = ('original', 'boundary', 'language', 'entry', 'similar', 'guard')
ORIGINS = ('issue-text', 'maintainer-sample', 'synthetic')
ISSUE_KINDS = ('user-report', 'maintainer-report', 'feature-request', 'duplicate')
ISSUE_FIELDS = ('id', 'title', 'url', 'kind', 'reported', 'closed', 'found_in', 'user_action', 'expected', 'actual',
                'modules', 'minimal', 'fixes', 'existing_tests', 'original_material', 'review')
FIX_FIELDS = ('version', 'ref', 'what')


class RecordError(ValueError):
    """A record that people or tools cannot rely on."""


@dataclass(frozen=True)
class Case:
    id: str
    issue: int
    check: str
    role: str
    origin: str
    why: str
    input: dict
    expect: dict | None

    @property
    def draft(self):
        """An intake skeleton: somebody still has to write down the right answer."""
        return self.expect is None


@dataclass
class Registry:
    issues: dict[int, dict]
    cases: dict[str, Case]
    open_defects: list[dict] = field(default_factory=list)

    @property
    def open_ids(self):
        return {case_id for group in self.open_defects for case_id in group['cases']}

    def cases_of(self, issue):
        return [case for case in self.cases.values() if case.issue == issue]

    def select(self, *, issues=(), patterns=(), roles=(), include_drafts=False):
        from fnmatch import fnmatch
        return [case for case in self.cases.values()
                if (not issues or case.issue in issues) and (not roles or case.role in roles)
                and (not patterns or any(fnmatch(case.id, pattern) for pattern in patterns))
                and (include_drafts or not case.draft)]


def _read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise RecordError(f'{path.name}: {exc}') from exc


def load(root: Path = HERE) -> Registry:
    issues, cases = {}, {}
    for path in sorted((root / 'issues').glob('*.json')):
        record = _read(path)
        issues[int(record['id'])] = record
    for path in sorted((root / 'cases').glob('*.json')):
        body = _read(path)
        for row in body['cases']:
            case = Case(issue=int(body['issue']), **row)
            if case.id in cases:
                raise RecordError(f'{path.name}: {case.id} is used twice')
            cases[case.id] = case
    opened = _read(root / 'open_defects.json')['defects'] if (root / 'open_defects.json').is_file() else []
    return Registry(issues, cases, opened)


def problems(registry: Registry) -> list[str]:
    """Everything that would make the records misleading; an empty list means they can be used."""
    from .checks import CHECKS
    found = []
    for number, record in registry.issues.items():
        missing = [name for name in ISSUE_FIELDS if name not in record]
        if missing:
            found.append(f'#{number}: missing {", ".join(missing)}')
        if record.get('kind') not in ISSUE_KINDS:
            found.append(f"#{number}: unknown kind {record.get('kind')!r}")
        found += [f'#{number}: a fix needs {name}' for fix in record.get('fixes', ()) for name in FIX_FIELDS if name not in fix]
        if record.get('draft'):
            found.append(f'#{number}: still an intake draft')
    for case in registry.cases.values():
        if case.issue not in registry.issues:
            found.append(f'{case.id}: no record for #{case.issue}')
        if case.role not in ROLES or case.origin not in ORIGINS:
            found.append(f'{case.id}: unknown role or origin ({case.role}, {case.origin})')
        if case.role == 'original' and case.origin == 'synthetic':
            found.append(f'{case.id}: made-up data cannot be the original case')
        if case.check != 'pytest' and case.check not in CHECKS:
            found.append(f'{case.id}: unknown check {case.check}')
        if case.draft:
            found.append(f'{case.id}: expected answer not written yet')
    listed = [case_id for group in registry.open_defects for case_id in group['cases']]
    found += [f'open_defects.json: no such case {case_id}' for case_id in listed if case_id not in registry.cases]
    found += [f'open_defects.json: {case_id} listed twice' for case_id in sorted(set(listed)) if listed.count(case_id) > 1]
    return found
