"""Replay cases on released versions and work out when each one broke and was fixed.

``git archive`` copies a version into ``tmp/issue-regression/trees/``; the checkout itself, its
branches and its history are never touched. Results are kept in ``evidence/replay.json`` as one
letter per version: P pass, F fail, N not available yet, E error, ``.`` not run.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tarfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from . import runner
from .registry import HERE, REPOSITORY, WORK

EVIDENCE = HERE / 'evidence' / 'replay.json'
LETTER = {runner.PASS: 'P', runner.FAIL: 'F', runner.NOT_AVAILABLE: 'N', runner.ERROR: 'E'}
_TAG = re.compile(r'v(\d+)\.(\d+)\.(\d+)$')
# Never read by a case. Data cases do need assets/ (a project looks up its bundled fonts).
SKIPPED = ('docs', 'website', 'licenses')
SKIPPED_FOR_DATA = ('renderer', 'tests', 'native', 'puppet')


def git(*arguments, binary=False):
    done = subprocess.run(['git', '-C', str(REPOSITORY), *arguments], capture_output=True)
    if done.returncode:
        raise RuntimeError(f"git {arguments[0]}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout if binary else done.stdout.decode('utf-8', 'replace').strip()


def released():
    """Every desktop release tag, oldest first."""
    tags = [tag for tag in git('tag', '--list', 'v*').splitlines() if _TAG.match(tag)]
    return sorted(tags, key=version_key)


def version_key(name):
    match = _TAG.match(name)
    return tuple(int(part) for part in match.groups()) if match else (10 ** 6,)


def describe(name):
    commit, date = git('log', '-1', '--format=%H %cs', name).split()
    return {'commit': commit[:12], 'date': date}


def tree_of(name, *, windows=True):
    """A copy of one version. Returns (folder, files it lacked and got from this checkout)."""
    commit = git('rev-parse', '--verify', f'{name}^{{commit}}')
    folder = WORK / 'trees' / f"{re.sub(r'[^0-9A-Za-z.]+', '-', name)}-{commit[:10]}{'' if windows else '-data'}"
    done = folder / '.issue-regression-ready.json'
    if done.is_file():
        return folder, json.loads(done.read_text(encoding='utf-8'))['supplied']
    if folder.exists():
        shutil.rmtree(folder)                               # an interrupted copy made by this function
    folder.mkdir(parents=True)
    top = git('ls-tree', '--name-only', commit).splitlines()
    wanted = [entry for entry in top if entry not in SKIPPED + (() if windows else SKIPPED_FOR_DATA)]
    with tarfile.open(fileobj=BytesIO(git('archive', commit, '--', *wanted, binary=True))) as bundle:
        bundle.extractall(folder)
    supplied = _supply_assets(folder) if windows else []
    done.write_text(json.dumps({'commit': commit, 'supplied': supplied}, indent=1), encoding='utf-8')
    return folder, supplied


def _supply_assets(folder):
    """1.3.0 to 1.3.2 left files such as assets/brushes/ out of the public source, and Studio
    does not open without them. Take only what is absent, and say so."""
    supplied = []
    for name in git('ls-files', 'assets').splitlines():
        if not (folder / name).exists() and (REPOSITORY / name).is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPOSITORY / name, folder / name)
            supplied.append(name)
    return supplied


def load_evidence(path: Path = EVIDENCE):
    if not path.is_file():
        return {'versions': [], 'results': {}}
    return json.loads(path.read_text(encoding='utf-8'))


def merge(evidence, name, about, outcomes):
    """Add one version's results; a row stays as long as the version list."""
    versions, results = evidence['versions'], evidence['results']
    names = [row['name'] for row in versions]
    if name not in names:
        at = next((i for i, other in enumerate(names) if version_key(other) > version_key(name)), len(names))
        versions.insert(at, {'name': name, **about})
        for key, row in results.items():
            results[key] = row[:at] + '.' + row[at:]
        names.insert(at, name)
    at = names.index(name)
    versions[at] = {'name': name, **about}
    for case_id, outcome in outcomes.items():
        row = results.get(case_id, '').ljust(len(names), '.')
        results[case_id] = row[:at] + LETTER[outcome.status] + row[at + 1:]
    return evidence


def save_evidence(evidence, path: Path = EVIDENCE):
    path.parent.mkdir(parents=True, exist_ok=True)
    width = max(map(len, evidence['results']), default=0)
    versions = ',\n'.join('  ' + json.dumps(row, ensure_ascii=False) for row in evidence['versions'])
    results = ',\n'.join(f'  {json.dumps(key)}: {" " * (width - len(key))}{json.dumps(row)}'
                         for key, row in sorted(evidence['results'].items()))
    legend = 'P pass, F fail, N not available in that version, E error, . not run'
    path.write_text('{\n "legend": ' + json.dumps(legend) + ',\n "versions": [\n' + versions
                    + '\n ],\n "results": {\n' + results + '\n }\n}\n', encoding='utf-8')


def replay(cases, names, *, python='', jobs=3, timeout=300, progress=print):
    """{version: {case id: Outcome}}. Versions run side by side, cases of one version in turn.

    The small copies for data cases are removed again; those for window tests are kept, since
    they are slow to make and are looked at when a test fails.
    """
    windows = any(case.check == 'pytest' for case in cases)

    def one(name):
        folder, supplied = tree_of(name, windows=windows)
        try:
            outcomes = runner.run(cases, folder, python=python, timeout=timeout)
        finally:
            if not windows:
                shutil.rmtree(folder, ignore_errors=True)
        count = {status: sum(outcome.status == status for outcome in outcomes.values()) for status in LETTER}
        progress(f"{name}: " + ', '.join(f'{number} {status}' for status, number in count.items() if number)
                 + (f' ({len(supplied)} files missing from its source were supplied)' if supplied else ''))
        return name, outcomes

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        return dict(pool.map(one, names))


def story(row, names):
    """What one row of letters says.

    first_bad / fixed_in are release names. ``since_start`` means that the oldest version in
    which the feature exists already fails, so the defect came with the feature (or is older).
    """
    seen = [(name, letter) for name, letter in zip(names, row) if letter in 'PF']
    if not seen:
        return {'state': 'unknown', 'first_bad': '', 'fixed_in': '', 'returned_in': '', 'since_start': False}
    changes = [(name, letter) for i, (name, letter) in enumerate(seen) if i == 0 or seen[i - 1][1] != letter]
    bad = [name for name, letter in changes if letter == 'F']
    good_after = [name for i, (name, letter) in enumerate(changes) if letter == 'P' and i > 0]
    ever_good_before_bad = seen[0][1] == 'P'
    returned = bad[1] if len(bad) > 1 else ''
    state = 'broken' if seen[-1][1] == 'F' else ('fixed' if bad else 'always-good')
    return {'state': state, 'first_bad': bad[0] if bad else '', 'fixed_in': good_after[-1] if good_after else '',
            'returned_in': returned, 'since_start': bool(bad) and not ever_good_before_bad}


def suspects(first_bad, names, paths=()):
    """Commits between the last good and the first bad release, newest last: where to look first."""
    at = names.index(first_bad)
    if at == 0:
        return []
    listed = git('log', '--reverse', '--format=%h %cs %s', f'{names[at - 1]}..{first_bad}', *(['--', *paths] if paths else []))
    return listed.splitlines()
