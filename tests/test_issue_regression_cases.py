"""Every reproduced issue that is solved stays solved.

The cases are data: ``issue_regression/cases/*.json``. A case number starts with its issue, so
``-k 28-`` runs the cases of #28. Defects that are still open are kept in
``issue_regression/open_defects.json`` and are run by ``python -m issue_regression run --open``;
taking a number out of that file is all it needs to be tested here from then on.
"""
import json

import pytest

from issue_regression import registry
from issue_regression.checks import run_check
from issue_regression.runner import PASS, compare

RECORDS = registry.load()
# Whole-window cases name an ordinary test file, which pytest already runs by itself.
SOLVED = [case for case in RECORDS.select() if case.id not in RECORDS.open_ids and case.check != 'pytest']


@pytest.mark.parametrize('case', SOLVED, ids=[case.id for case in SOLVED])
def test_issue_case(case):
    outcome = compare(case, run_check(case.check, case.input))
    assert outcome.status == PASS, (f'#{case.issue} {case.why}\nexpected {json.dumps(case.expect, ensure_ascii=False)}'
                                    f'\n{outcome.status}: {outcome.detail}')
