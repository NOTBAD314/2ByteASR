"""The laboratory stays separate from what it judges."""
import ast
import json
from pathlib import Path
import sys

LAB = Path(__file__).resolve().parent.parent


def imported(path):
    for node in ast.walk(ast.parse(path.read_text('utf8'))):
        if isinstance(node, ast.Import):
            yield from (name.name.split('.')[0] for name in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module.split('.')[0]


def test_only_numpy_and_the_standard_library():
    allowed = set(sys.stdlib_module_names) | {'numpy', '__future__'}
    for path in (LAB / 'mtlab').glob('*.py'):
        assert set(imported(path)) <= allowed, path.name


def test_only_the_bridge_imports_the_product():
    users = [p.relative_to(LAB).as_posix() for p in LAB.rglob('*.py') if 'work' not in p.parts and 'twobyteasr' in set(imported(p))]
    assert users == ['bridge/product_worker.py']


def test_the_oracle_shares_no_arithmetic_with_the_model():
    names = {n.name for node in ast.walk(ast.parse((LAB / 'mtlab' / 'oracle.py').read_text('utf8')))
             if isinstance(node, ast.ImportFrom) for n in node.names}
    assert names.isdisjoint({'Plan', 'VideoTrack', 'floor', 'ceil', 'to_int'})


def test_committed_results_name_no_private_folder():
    for path in [*LAB.rglob('dataset/**/*.json'), *LAB.rglob('evidence/**/*.json')]:
        text = path.read_text('utf8')
        json.loads(text)
        for word in ('/home/', '/tmp/', '/root/', 'C:\\\\Users', '@gmail'):
            assert word not in text, (path.name, word)
