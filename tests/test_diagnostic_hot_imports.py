import ast
import builtins
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

from twobyteasr.playback import playback_gc_budget as budget
from twobyteasr.recognition.task_journal import public_config


def test_large_public_config_has_no_imports(monkeypatch):
    rows = [{'nested': [{'token': 'x', 'api_key_env': 'ok', 'name': str(index)}]}
            for index in range(10000)]
    original = builtins.__import__
    calls = []

    def counted(name, *args, **kwargs):
        calls.append(name)
        return original(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, '__import__', counted)
        start = perf_counter()
        result = public_config(rows)
        elapsed = perf_counter() - start
    print(f'public_config: {elapsed * 1000:.1f} ms, {len(calls)} imports')
    assert not calls
    assert elapsed < 0.15
    assert len(result) == len(rows)
    assert result[-1] == {'nested': [{'api_key_env': 'ok', 'name': '9999'}]}


def test_config_cycles_shared_nodes_and_secrets():
    shared = {'url': 'https://u:p@example.org/page?key=bad#secret', 'Headers': 'bad'}
    loop = [shared, shared]
    loop.append(loop)
    assert public_config(loop) == [{'url': 'https://example.org/page'}] * 2 + [None]
    deep = nested = {}
    for _ in range(2000):
        nested['next'] = nested = {}
    assert public_config(deep)['next'] is not None


def test_paused_sweep_still_runs_when_due_or_memory_low(monkeypatch):
    paused = SimpleNamespace(playing=False, busy=lambda: False)
    monkeypatch.setattr(budget, '_holders', set())
    monkeypatch.setattr(budget, 'collection_enabled', lambda: True)
    monkeypatch.setattr(budget, 'input_collection_deferred', lambda: False)
    monkeypatch.setattr(budget, 'gc', SimpleNamespace(isenabled=lambda: False,
                                                     get_stats=lambda: [{}, {}, {'collections': 3}]))
    calls = []
    monkeypatch.setattr(budget, '_collect_observed', lambda generation, **kwargs: calls.append(generation))
    for due, available, expected in [(False, 2**31, []), (True, 2**31, [2]), (False, 2**29, [2, 2])]:
        monkeypatch.setattr(budget, '_collector', SimpleNamespace(active=True, full_due=lambda: due))
        monkeypatch.setattr(budget.memory_budget, 'memory_status', lambda: {'available': available})
        paused._collections_at_pause = 3
        budget.PlaybackGcBudget._collect_paused(paused)
        assert calls == expected


def _recursive(function):
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        target = node.func
        if isinstance(target, ast.Name) and target.id == function.name:
            return True
        if (isinstance(target, ast.Attribute) and target.attr == function.name
                and isinstance(target.value, ast.Name) and target.value.id == 'self'):
            return True
    return False


def test_no_imports_in_recursive_functions_loops_or_gui_hot_paths():
    root = Path(__file__).resolve().parents[1] / 'twobyteasr'
    paths = {'recognition/task_journal.py': {'public_config', '_public_value'},
             'playback/playback_gc_budget.py': {'_collect_observed', '_collect_paused', 'tick', '_skip_extra_sweep'},
             'projects/studio_runtime_state.py': {'_snapshot_tree'},
             'diagnostics/event_log.py': {'record', '_cook', 'emit', 'recorder'},
             'glossary/proofread_caption_list.py': {'eventFilter', 'paintEvent'}}
    failures = set()
    for path, hot in paths.items():
        tree = ast.parse((root / path).read_text(encoding='utf-8-sig'))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name not in hot and not _recursive(node):
                    continue
            elif not isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                continue
            for child in ast.walk(node):
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    failures.add(f'{path}:{child.lineno} {ast.unparse(child)}')
    assert not failures, sorted(failures)
