"""Run cases against a source tree and decide pass or fail.

Data cases go to one ``worker.py`` process per tree. ``pytest`` cases (whole windows) run the
*current* test file inside that tree, so an old version is measured with today's test.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

from .registry import HERE, REPOSITORY, Case

PASS, FAIL, NOT_AVAILABLE, ERROR = 'pass', 'fail', 'na', 'error'


@dataclass(frozen=True)
class Outcome:
    status: str
    detail: str = ''


def compare(case: Case, answer: dict) -> Outcome:
    """``expect`` names the parts of the answer that matter; every named part must be equal."""
    if answer['status'] == 'na':
        return Outcome(NOT_AVAILABLE, answer.get('detail', ''))
    if answer['status'] != 'ok':
        return Outcome(ERROR, answer.get('detail', ''))
    value = answer['value']
    wrong = {key: value.get(key) for key, wanted in case.expect.items() if key not in value or value[key] != wanted}
    return Outcome(FAIL, json.dumps(wrong, ensure_ascii=False)) if wrong else Outcome(PASS)


def _environment(**extra):
    env = {key: value for key, value in os.environ.items() if not key.endswith('_API_KEY')}
    env.update(QT_QPA_PLATFORM='offscreen', PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', **extra)
    env.pop('TWOBYTEASR_TEST_ROOT', None)
    return env


def _run_data(cases, tree, python, timeout):
    requests = ''.join(json.dumps({'id': case.id, 'check': case.check, 'input': case.input}, ensure_ascii=False) + '\n'
                       for case in cases)
    try:
        done = subprocess.run([python, str(HERE / 'worker.py'), str(tree)], input=requests, capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=timeout, env=_environment())
        output, error = done.stdout, done.stderr
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout.decode('utf-8', 'replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
        error = f'no answer within {timeout} s'
    answers = {}
    for line in output.splitlines():
        try:
            row = json.loads(line)
            answers[row['id']] = row
        except (ValueError, KeyError, TypeError):
            continue
    lost = {'status': 'error', 'detail': 'the worker stopped before this case: ' + (error or '').strip()[-300:]}
    return {case.id: compare(case, answers.get(case.id, lost)) for case in cases}


def _junit(path):
    results = []
    for row in ElementTree.parse(path).getroot().iter('testcase'):
        bad = row.find('failure') if row.find('failure') is not None else row.find('error')
        results.append((row.get('name', ''), bad is None and row.find('skipped') is None,
                        '' if bad is None else str(bad.get('message', ''))[:200]))
    return results


def _run_pytest(case, tree, python, timeout):
    """``input``: file, optional ``select`` (-k) and ``needs`` (a product file the test is about).

    ``absent: fail`` marks an issue that *is* the missing feature: without the file it fails.
    """
    needs = case.input.get('needs')
    if needs and not (tree / needs).exists():
        return Outcome(FAIL if case.input.get('absent') == 'fail' else NOT_AVAILABLE,
                       f'{needs} does not exist in this version')
    source, borrowed = REPOSITORY / case.input['file'], None
    target = tree / case.input['file']
    if tree.resolve() != REPOSITORY.resolve():
        target = borrowed = target.with_name('issue_replay_' + case.id.replace('-', '_') + '_' + target.name)
        shutil.copyfile(source, borrowed)
    with tempfile.TemporaryDirectory(prefix='issue-regression-') as folder:
        report = Path(folder) / 'result.xml'
        command = [python, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-W', 'ignore', f'--junitxml={report}', str(target)]
        if case.input.get('select'):
            command += ['-k', case.input['select']]
        try:
            done = subprocess.run(command, cwd=tree, capture_output=True, text=True, encoding='utf-8', errors='replace',
                                  timeout=timeout, env=_environment())
            tail = (done.stdout + done.stderr).strip()[-300:]
        except subprocess.TimeoutExpired:
            return Outcome(ERROR, f'no result within {timeout} s')
        finally:
            if borrowed is not None:
                borrowed.unlink(missing_ok=True)
        results = _junit(report) if report.is_file() else []
    if not results or all(message == 'collection failure' for _name, _good, message in results):
        return Outcome(ERROR, 'the test could not start in this version: ' + tail)
    bad = [f'{name}: {message}' for name, good, message in results if not good]
    return Outcome(FAIL, '; '.join(bad)[:400]) if bad else Outcome(PASS)


def run(cases, tree: Path = REPOSITORY, *, python: str = '', timeout: float = 300, progress=None) -> dict[str, Outcome]:
    python = python or sys.executable
    tree = Path(tree).resolve()
    outcomes = {}
    data = [case for case in cases if case.check != 'pytest']
    if data:
        outcomes.update(_run_data(data, tree, python, timeout))
    for case in cases:
        if case.check == 'pytest':
            if progress:
                progress(f'{case.id} …')
            outcomes[case.id] = _run_pytest(case, tree, python, timeout)
    return outcomes
