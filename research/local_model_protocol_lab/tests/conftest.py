"""Run through ``python scripts/run_isolated_tests.py research/local_model_protocol_lab/tests``.

That runner points every user folder at a throwaway directory, drops API keys and lets Python
connect to loopback only. Without it these tests would read the operator's own settings.
"""
import os
import sys
from pathlib import Path

import pytest

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB))


def pytest_configure(config):
    if not os.environ.get('TWOBYTEASR_TEST_ROOT'):
        raise pytest.UsageError('Start these tests with scripts/run_isolated_tests.py; it keeps your own data out of reach.')
