"""CI compares the unit tests with a list of known failures: scripts/report_test_suite.py --known."""
import json
from pathlib import Path
import sys

import pytest

from scripts import report_test_suite

ROOT = Path(__file__).resolve().parents[1]
FILE = 'tests/test_report_known_failures.py'    # any file that exists: entries for files that are gone are reported
CRASH = 0xC0000409


@pytest.fixture
def report(tmp_path, monkeypatch, capsys):
    """Report one file's results against a list; gives the exit code and what was printed."""
    monkeypatch.delenv('GITHUB_STEP_SUMMARY', raising=False)

    def run(known, tests, code=1, timed_out=False, file=FILE, finished=True):
        folder = tmp_path / 'run' / 'case'
        folder.mkdir(parents=True, exist_ok=True)
        if tests is not None:
            nodes = {'fail': '<failure message="x">E   boom</failure>', 'skip': '<skipped/>', 'pass': ''}
            cases = ''.join(f'<testcase name="{name}">{nodes[result]}</testcase>' for name, result in tests.items())
            (folder / 'junit.xml').write_text(f'<testsuites><testsuite>{cases}</testsuite></testsuites>', 'utf8')
        result = dict(files=[dict(file=file, artifact_dir='D:\\a\\case', exit_code=code, timed_out=timed_out)],
                      checks=[], identity_start=dict(test_files=1), counts=dict(passed=0, failed=0, errors=0, skipped=0))
        if finished:
            result['passed'] = not code
        (folder.parent / 'result.json').write_text(json.dumps(result), 'utf8')
        arguments = ['report', str(folder.parent)]
        if known is not None:
            (tmp_path / 'known.txt').write_text('# a cause\n' + known, 'utf8')
            arguments += ['--known', str(tmp_path / 'known.txt')]
        monkeypatch.setattr(sys, 'argv', arguments)
        return report_test_suite.main(), capsys.readouterr().out
    return run


def section(text, title):
    lines = text.split(title, 1)[1].splitlines()[1:]
    return [line.strip() for line in lines[:lines.index('')]]


def test_a_listed_failure_does_not_count(report):
    code, text = report(f'fails {FILE}::test_a[x|y z]', {'test_a[x|y z]': 'fail', 'test_b': 'pass'})
    assert code == 0
    assert '0 not on the list' in text and f'{FILE}::test_a[x|y z] | boom' in section(text, 'Failing tests')


def test_a_failure_that_is_not_listed_counts(report):
    code, text = report(f'fails {FILE}::test_a', {'test_a': 'fail', 'test_b': 'fail'})
    assert code == 1
    assert section(text, 'New: not on the list') == [f'{FILE}::test_b | boom']


def test_without_a_list_every_failure_counts(report):
    code, text = report(None, {'test_a': 'fail'})
    assert code == 1 and 'known' not in text.splitlines()[0]


@pytest.mark.parametrize('result, why', [('pass', 'passes now'), ('skip', 'did not run'), (None, 'did not run')])
def test_a_listed_test_that_no_longer_fails_is_named_and_does_not_count(report, result, why):
    tests = {'test_b': 'pass', **({'test_a': result} if result else {})}
    code, text = report(f'fails {FILE}::test_a', tests, code=0)
    assert code == 0
    gone, = section(text, 'No longer as listed')
    assert gone.startswith(f'fails {FILE}::test_a | {why}')


@pytest.mark.parametrize('result', ['pass', 'fail'])
def test_an_unstable_test_never_counts(report, result):
    code, text = report(f'unstable {FILE}::test_a', {'test_a': result}, code=int(result == 'fail'))
    assert code == 0 and 'No longer as listed' not in text
    assert ('Unstable ones on the list that failed' in text) == (result == 'fail')


@pytest.mark.parametrize('kind, tests, code, expected', [
    ('crashes', {'test_a': 'pass'}, CRASH, 0),
    ('crashes', None, CRASH, 1),            # it has lost its results
    ('no-results', None, CRASH, 0),
    ('no-results', None, 124, 0),
    ('no-results', {'test_a': 'pass'}, CRASH, 0),
    ('unstable', {'test_a': 'pass'}, CRASH, 0),
    ('unstable', None, 124, 0),
    ('unstable', {'test_a': 'pass'}, 0, 0),
    ('', {'test_a': 'pass'}, CRASH, 1),
    ('', None, 124, 1),
])
def test_a_file_that_crashes_or_hangs_counts_unless_listed(report, kind, tests, code, expected):
    known = f'{kind} {FILE}' if kind else ''
    result, text = report(known, tests, code=code, timed_out=code == 124)
    assert result == expected
    assert ('New: not on the list' in text) == bool(expected)


def test_a_new_crash_says_where_python_was(report, tmp_path):
    folder = tmp_path / 'run' / 'case'
    folder.mkdir(parents=True)
    (folder / 'output.log').write_text(
        'tests/a.py::test_a PASSED\ntests/a.py::test_b Windows fatal exception: access violation\n\n'
        'Thread 0x01 (most recent call first):\n  File "other.py", line 1 in wait\n\n'
        'Current thread 0x02 (most recent call first):\n  File "app.py", line 7 in paint\n'
        '  File "D:\\Lib\\site-packages\\_pytest\\python.py", line 167 in pytest_pyfunc_call\n\n', 'utf8')
    code, text = report('', None, code=CRASH)
    assert code == 1
    assert section(text, f'Details of {FILE}') == [
        'Windows fatal exception: access violation', 'Current thread 0x02 (most recent call first):',
        'File "app.py", line 7 in paint']


def test_a_listed_crash_does_not_hide_a_new_failure_in_the_same_file(report):
    code, text = report(f'crashes {FILE}', {'test_a': 'fail'}, code=CRASH)
    assert code == 1 and section(text, 'New: not on the list') == [f'{FILE}::test_a | boom']


def test_a_listed_test_without_a_result_is_not_called_repaired(report):
    code, text = report(f'unstable {FILE}\nfails {FILE}::test_a', None, code=CRASH)
    assert code == 0 and 'No longer as listed' not in text


def test_a_listed_crash_that_is_over_is_named(report):
    code, text = report(f'crashes {FILE}', {'test_a': 'pass'}, code=0)
    assert code == 0 and section(text, 'No longer as listed') == [f'crashes {FILE} | ends normally now']


def test_entries_of_a_file_that_is_gone_are_named(report):
    code, text = report('fails tests/test_no_such_file.py::test_a', {'test_a': 'pass'}, code=0)
    assert code == 0
    assert section(text, 'No longer as listed') == ['fails tests/test_no_such_file.py::test_a | the file is gone']


def test_a_run_that_stopped_before_its_end_counts(report):
    code, text = report('', {'test_a': 'pass'}, code=0, finished=False)
    assert code == 1 and 'the run stopped before its end' in text


@pytest.mark.parametrize('line', ['fail tests/a.py::test_a', 'tests/a.py::test_a', 'fails tests/a.py',
                                  'crashes tests/a.py::test_a', 'fails tests/a.py::test_a\nunstable tests/a.py::test_a'])
def test_a_list_with_a_wrong_line_is_refused(tmp_path, line):
    (tmp_path / 'known.txt').write_text(line, 'utf8')
    with pytest.raises(SystemExit, match='not a valid entry, or listed twice'):
        report_test_suite.known_failures(tmp_path / 'known.txt')


def test_the_list_that_ci_uses_can_be_read():
    assert report_test_suite.known_failures(ROOT / 'tests/known_failures.txt')


@pytest.fixture
def report_twice(tmp_path, monkeypatch, capsys):
    """Report a run of FILE and its second run, each given as (its tests or None, exit code)."""
    monkeypatch.delenv('GITHUB_STEP_SUMMARY', raising=False)
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')

    def write(folder, tests, code):
        (folder / 'case').mkdir(parents=True)
        if tests is not None:
            nodes = {'fail': '<failure message="x">E   boom</failure>', 'skip': '<skipped/>', 'pass': ''}
            cases = ''.join(f'<testcase name="{name}">{nodes[result]}</testcase>' for name, result in tests.items())
            (folder / 'case/junit.xml').write_text(f'<testsuites><testsuite>{cases}</testsuite></testsuites>', 'utf8')
        (folder / 'case/output.log').write_text(f'the end of {folder.name}', 'utf8')
        result = dict(files=[dict(file=FILE, artifact_dir='D:\\a\\case', exit_code=code, timed_out=False)], checks=[],
                      identity_start=dict(test_files=1), counts=dict(passed=0, failed=0, errors=0, skipped=0), passed=not code)
        (folder / 'result.json').write_text(json.dumps(result), 'utf8')

    def run(first, second=None, known='', *options):
        write(tmp_path / 'run', *first)
        if second:
            write(tmp_path / 'run/again', *second)
        (tmp_path / 'known.txt').write_text(known, 'utf8')
        monkeypatch.setattr(sys, 'argv', ['report', str(tmp_path / 'run'), '--known', str(tmp_path / 'known.txt'), *options])
        return report_test_suite.main(), capsys.readouterr().out
    return run


def test_a_failure_that_the_second_run_does_not_show_is_a_warning_and_does_not_count(report_twice):
    code, text = report_twice(({'test_a': 'fail', 'test_b': 'pass'}, 1), ({'test_a': 'pass', 'test_b': 'pass'}, 0))
    assert code == 0
    assert '0 not on the list of known failures, 1 more failed once' in text.splitlines()[0]
    assert section(text, 'Failed once') == [f'{FILE}::test_a | boom'] and 'New: not on the list' not in text
    assert text.splitlines()[-1] == f'::warning title=Failed only once::{FILE}::test_a | boom'


def test_a_failure_that_happens_again_counts(report_twice):
    code, text = report_twice(({'test_a': 'fail'}, 1), ({'test_a': 'fail'}, 1))
    assert code == 1
    assert section(text, 'New: not on the list') == [f'{FILE}::test_a | boom [failed again]']
    assert 'Failed once' not in text and '::warning ' not in text


def test_another_new_failure_in_the_second_run_counts_with_the_first(report_twice):
    code, text = report_twice(({'test_a': 'fail', 'test_b': 'pass'}, 1), ({'test_a': 'pass', 'test_b': 'fail'}, 1))
    assert code == 1
    assert section(text, 'New: not on the list') == [f'{FILE}::test_a | boom [passed in the second run]',
                                                     f'{FILE}::test_b | boom [only in the second run]']


def test_a_known_failure_in_the_second_run_does_not_count(report_twice):
    code, text = report_twice(({'test_a': 'fail', 'test_b': 'fail'}, 1), ({'test_a': 'pass', 'test_b': 'fail'}, 1),
                              f'fails {FILE}::test_b')
    assert code == 0 and section(text, 'Failed once') == [f'{FILE}::test_a | boom']


@pytest.mark.parametrize('second, known', [
    (({'test_a': 'skip'}, 0), ''),
    (({'test_b': 'pass'}, 0), ''),
    ((None, CRASH), f'unstable {FILE}'),        # the crash is known, but it hides whether the test passes
    ((None, CRASH), f'no-results {FILE}'),
])
def test_a_new_failure_counts_when_its_test_does_not_run_again(report_twice, second, known):
    code, text = report_twice(({'test_a': 'fail'}, 1), second, known)
    assert code == 1
    assert section(text, 'New: not on the list') == [f'{FILE}::test_a | boom [no result in the second run]']


def test_a_crash_that_the_second_run_does_not_show_is_a_warning_with_its_details(report_twice):
    code, text = report_twice(({'test_a': 'pass'}, CRASH), ({'test_a': 'pass'}, 0))
    crash, = section(text, 'Failed once')
    assert code == 0 and crash.startswith(f'{FILE}: crashed')
    assert section(text, f'Details of {crash}') == ['the end of run']


def test_a_crash_that_happens_again_counts(report_twice):
    code, text = report_twice(({'test_a': 'pass'}, CRASH), (None, CRASH))
    crash, = section(text, 'New: not on the list')
    assert code == 1 and crash.endswith('[failed again]') and section(text, f'Details of {crash}') == ['the end of run']


def test_a_crash_only_in_the_second_run_counts_with_its_details(report_twice):
    code, text = report_twice(({'test_a': 'fail'}, 1), ({'test_a': 'pass'}, CRASH))
    _, crash = section(text, 'New: not on the list')
    assert code == 1 and crash.endswith('[only in the second run]')
    assert section(text, f'Details of {crash}') == ['the end of again']


@pytest.mark.parametrize('second, expected', [({'test_a': 'pass'}, 0), (None, 1)])
def test_a_file_that_could_not_be_imported_is_settled_by_a_second_run_with_results(report_twice, second, expected):
    module = FILE[:-3].replace('/', '.')
    code, text = report_twice(({module: 'fail'}, 2), (second, CRASH if second is None else 0), f'unstable {FILE}')
    assert code == expected


def test_a_file_without_a_second_run_counts(report_twice, tmp_path):
    code, text = report_twice(({'test_a': 'fail'}, 1))
    assert code == 1 and section(text, 'New: not on the list') == [f'{FILE}::test_a | boom']


@pytest.mark.parametrize('known, expected', [('', f'{FILE}\n'), (f'fails {FILE}::test_a\nunstable {FILE}::test_b', '')])
def test_the_files_to_run_again_are_those_with_a_new_failure(report_twice, known, expected):
    assert report_twice(({'test_a': 'fail', 'test_b': 'fail'}, 1), None, known, '--new-files') == (0, expected)


@pytest.mark.parametrize('tests,code,timed_out,gone', [
    (None, 124, True, []),
    (None, CRASH, False, []),
    ({'test_a': 'pass'}, 0, False, [f'hangs {FILE} | ends normally now']),
])
def test_a_file_listed_as_hanging_never_counts_and_is_named_once_it_ends(report, tests, code, timed_out, gone):
    result, text = report(f'hangs {FILE}', tests, code=code, timed_out=timed_out)
    assert result == 0
    assert (section(text, 'No longer as listed') if gone else []) == gone and ('No longer as listed' in text) == bool(gone)


def test_a_new_failure_counts_in_a_file_that_was_listed_as_hanging(report):
    code, text = report(f'hangs {FILE}', {'test_a': 'fail', 'test_b': 'pass'})
    assert code == 1
    assert section(text, 'New: not on the list') == [f'{FILE}::test_a | boom']


@pytest.mark.parametrize('line', [f'hangs {FILE}::test_a'])
def test_only_a_whole_file_can_be_listed_as_hanging(tmp_path, line):
    (tmp_path / 'known.txt').write_text(line, 'utf8')
    with pytest.raises(SystemExit):
        report_test_suite.known_failures(tmp_path / 'known.txt')
