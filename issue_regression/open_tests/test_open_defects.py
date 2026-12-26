"""The defects that are still open, as plain failing tests.

Not part of ``tests/``: they fail until the product is fixed. Run them while working on one:

    python -m pytest -q issue_regression/open_tests -k 27-find
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from issue_regression import registry  # noqa: E402
from issue_regression.checks import run_check  # noqa: E402
from issue_regression.runner import PASS, compare  # noqa: E402

RECORDS = registry.load()
OPEN = [RECORDS.cases[case_id] for case_id in sorted(RECORDS.open_ids)]


@pytest.mark.parametrize('case', OPEN, ids=[case.id for case in OPEN])
def test_open_defect(case):
    outcome = compare(case, run_check(case.check, case.input))
    assert outcome.status == PASS, (f'#{case.issue} {case.why}\nexpected {json.dumps(case.expect, ensure_ascii=False)}'
                                    f'\n{outcome.status}: {outcome.detail}')
