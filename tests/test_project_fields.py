"""The table of project entries is complete, and nobody writes project content past the writer unnoticed."""
import ast
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path

import pytest

from twobyteasr.projects import project_fields
from twobyteasr.projects.project_fields import FORMAL, GROUPS, HISTORY, UNKNOWN

ROOT = Path(__file__).parents[1]
PACKAGE = ROOT/'twobyteasr'
LISTS = ('media_pool', 'video_tracks', 'audio_tracks', 'av_track_groups', 'cues', 'speakers', 'styles')
WHOLE = {*GROUPS, *LISTS, 'media', 'effects', 'style_recipes', 'glossary_ids'}
CHANGING = {'pop', 'setdefault', 'update', 'clear', 'append', 'extend', 'insert', 'remove'}
KNOWN = Path(__file__).with_name('project_writes.json')


@lru_cache(maxsize=None)
def _tree(path):
    return ast.parse(path.read_text(encoding='utf-8-sig'))


@lru_cache(maxsize=None)
def _constants(path):
    """``KEY = 'text'`` of one module."""
    tree = _tree(path)
    return {target.id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
            for target in node.targets if isinstance(target, ast.Name)}


def _names(path):
    """The names of texts in one module: its own, and those it takes from another one of the package.
    A name that stands for two texts in two functions says nothing."""
    found = {key: {value} for key, value in _constants(path).items()}
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.ImportFrom) and node.level and node.module:
            source = path.parents[node.level - 1].joinpath(*node.module.split('.')).with_suffix('.py')
            if source.is_file():
                theirs = _constants(source)
                for item in node.names:
                    if item.name in theirs:
                        found.setdefault(item.asname or item.name, set()).add(theirs[item.name])
    return {name: min(texts) for name, texts in found.items() if len(texts) == 1}


def _entry(node, called):
    """``(holder, group)`` of ``page.project.studio_state``, also by way of ``getattr`` or a name it was given."""
    if isinstance(node, ast.Attribute) and node.attr in WHOLE:
        return ast.unparse(node.value), node.attr
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'getattr' and len(node.args) > 1:
        name = node.args[1]
        if isinstance(name, ast.Constant) and name.value in WHOLE:
            return ast.unparse(node.args[0]), name.value
    if isinstance(node, ast.BoolOp):
        return _entry(node.values[0], called)
    return called.get(node.id) if isinstance(node, ast.Name) else None


def _called(function, outer):
    """``state = getattr(project, 'studio_state', None)``: what the names in one function stand for."""
    called = dict(outer)
    todo = list(function.body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, ast.Assign) and (entry := _entry(node.value, {})) is not None:
            called.update({target.id: entry for target in node.targets if isinstance(target, ast.Name)})
        todo.extend(ast.iter_child_nodes(node))
    return called


@lru_cache(maxsize=1)
def scan():
    """``(file, function, holder, group, key or None, writes)`` of every use of a project entry by name."""
    found = []
    for path in sorted(PACKAGE.rglob('*.py')):
        if 'acceptance' in path.parts:              # walks of the program itself, never in a build
            continue
        name = path.relative_to(ROOT).as_posix()
        tree, names = _tree(path), _names(path)

        def text(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
            return names.get(node.id) if isinstance(node, ast.Name) else None

        def walk(node, function, called):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                function = f'{function}.{node.name}' if function else node.name
                if not isinstance(node, ast.ClassDef):
                    called = _called(node, called)
            if isinstance(node, ast.Subscript) and (entry := _entry(node.value, called)):
                found.append((name, function, *entry, text(node.slice), isinstance(node.ctx, (ast.Store, ast.Del))))
            elif isinstance(node, ast.Attribute) and node.attr in WHOLE and isinstance(node.ctx, ast.Store):
                found.append((name, function, *_entry(node, called), None, True))
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and (entry := _entry(node.func.value, called)):
                changing = node.func.attr in CHANGING
                if changing or node.func.attr == 'get':
                    key = text(node.args[0]) if node.args and node.func.attr in ('get', 'pop', 'setdefault') else None
                    found.append((name, function, *entry, key, changing))
            for child in ast.iter_child_nodes(node):
                walk(child, function, called)
        walk(tree, '', {})
    return found


def writes():
    """How often each function writes content of ``project``, or something whose name is only known when it runs."""
    return Counter(f'{file}::{function}' for file, function, holder, group, key, changes in scan()
                   if changes and holder.split('.')[-1] == 'project' and (group not in GROUPS or key is None
                                   or project_fields.kind(group, key) in (FORMAL, HISTORY, UNKNOWN)))


def test_every_entry_the_program_names_is_listed():
    missing = {f'{group}.{key}': file for file, _, _, group, key, _ in scan()
               if group in GROUPS and key and project_fields.kind(group, key) == UNKNOWN}
    assert not missing, f'add them to project_fields.json: {missing}'


def test_an_entry_has_one_kind():
    for group in GROUPS:
        table = project_fields.table()[group]
        keys = [key for kind in ('formal', 'view', 'derived', 'history') for key in table[kind]]
        assert [key for key, count in Counter(keys).items() if count > 1] == []
        assert set(table.get('unrecorded', ())) <= set(table['formal'])


def test_no_new_way_to_write_project_content():
    known = json.loads(KNOWN.read_text(encoding='utf-8'))
    allowed = {place: count for rows in known['places'].values() for place, count in rows.items()}
    more = {place: count for place, count in writes().items() if count > allowed.get(place, 0)}
    assert not more, f'{known["about"]} {more}'


def test_an_entry_of_a_later_version_is_never_written_over():
    """An undo takes back what its step wrote; a value that something else put there since stays."""
    from twobyteasr.studio.history_drawer_ui import _replay
    step = [['studio_state', 'of_a_later_version'], [1], [2]]
    data = {'studio_state': {'of_a_later_version': 2}}
    _replay(data, step, True)
    assert data['studio_state'] == {'of_a_later_version': 1}
    data['studio_state']['of_a_later_version'] = 7
    _replay(data, step, False)
    assert data['studio_state'] == {'of_a_later_version': 7}
    with pytest.raises(ValueError):                 # going to a point of the history refuses, as it always did
        _replay(data, step, False, strict=True)
    look = [['studio_state', 'zoom'], [1], [2]]
    assert project_fields.kind(*look[0]) == 'view'
    seen = {'studio_state': {'zoom': 9}}
    _replay(seen, look, True, strict=True)          # what a session looks at follows its step
    assert seen['studio_state'] == {'zoom': 1}
