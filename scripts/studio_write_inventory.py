"""Enumerate named project writes, editor commands and submission sites without running the UI.

Use from a source checkout. The packaged diagnostics report only observed activity and configured
capabilities. This audit is deliberately separate: it needs Python sources and the review register.
"""
import ast
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from twobyteasr.projects import project_fields
from twobyteasr.projects.project_fields import FORMAL, GROUPS, HISTORY, UNKNOWN

ROOT = Path(__file__).parents[1]
PACKAGE = ROOT/'twobyteasr'
WHOLE = frozenset(project_fields.table()['root']['formal'])
CHANGING = {'pop', 'setdefault', 'update', 'clear', 'append', 'extend', 'insert', 'remove'}
KNOWN = ROOT / 'tests/project_writes.json'


@lru_cache(maxsize=20)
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
def _inventory():
    """``(file, function, holder, group, key or None, writes)`` of every use of a project entry by name."""
    found, classes, sites = [], [], []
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
                if isinstance(node, ast.ClassDef):
                    bases = [ast.unparse(b).rsplit('.', 1)[-1] for b in node.bases]
                    methods = {m.name for m in node.body if isinstance(m, ast.FunctionDef)}
                    classes.append((name, function, node.lineno, node.name, bases, {'undo', 'redo'} <= methods))
                else:
                    called = _called(node, called)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                method = node.func.attr
                if method in ('beginMacro', 'submit_native', '_send', 'push'):
                    receiver = ast.unparse(node.func.value)
                    if method == '_send':
                        method = (node.args[0].value if node.args and isinstance(node.args[0], ast.Constant)
                                  else 'studio_edit|apply_listen_decision' if function == 'Unified.commit' else '')
                    if (method in ('studio_edit|apply_listen_decision', 'studio_checkout', 'studio_native',
                                  'studio_bind', 'studio_restore', 'submit_native')
                            or method == 'beginMacro' and receiver != 'super()'
                            or method == 'push' and (receiver.endswith('undo_stack') or receiver in ('step', 'stack'))):
                        sites.append(dict(file=name, function=function, line=node.lineno, method=method,
                                          receiver=receiver))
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
    parents = {'QUndoCommand'}
    while True:
        new = {cls for _, _, _, cls, bases, _ in classes if parents.intersection(bases)} - parents
        if not new:
            break
        parents.update(new)
    commands = [dict(file=file, function=func, line=line, command=cls)
                for file, func, line, cls, bases, methods in classes if methods or parents.intersection(bases)]
    return found, commands, sites


def scan():
    return _inventory()[0]


def writes():
    """How often each function writes content of ``project``, or something whose name is only known when it runs."""
    return Counter(f'{file}::{function}' for file, function, holder, group, key, changes in scan()
                   if changes and holder.split('.')[-1] == 'project' and (group not in GROUPS or key is None
                                   or project_fields.kind(group, key) in (FORMAL, HISTORY, UNKNOWN)))

# These adapters can prepare a direct delta. Match the concrete type, never
# an inherited command with additional work. A failed precondition can still
# send any of them to a draft, or to the live staging path.
_ADAPTERS = {
    'rust_native_commands': """
        SetCueTranslationCommand SetCuesFieldsCommand SetCuesAppearanceCommand VisibilityCommand
        IssueDecisionsCommand IgnoreProofreadGroupCommand IgnoreProofreadRowCommand IgnoreProofreadRowsCommand
    """,
    'field_projection': """
        DurableProposal SetCueFieldsCommand TrackStateCommand _SetCaptionLocks TrackGainCommand
        SetCaptionRippleCommand SetBilingualDisplayCommand SetMathFormulasCommand SetSpeakerNamesCommand
        CanvasBackgroundCommand ChapterBarCommand SoundEventsCommand
    """,
    'field_batches': """
        AudioMasterCommand ConfirmNoSpeechCommand ConfirmMixedLanguageCommand SetSpeakerRolesCommand
        SetPunctuationStyleCommand ConfirmEmptySourceCommand BilingualPlan PaintPatchCommand GroupTransformCommand
        _ChangeKeys ReorderSubtitleTracksCommand Edit ChangeMask Batch PasteAttributes ProjectDefaultsCommand
        BindDanmaku HeardCaptions ClipGainCommand CurveCommand TransitionsCommand Change MediaPoolAssetsCommand
        MediaGraphCommand LayerEditCommand SetCuePresentationCommand SetCuesPresentationCommand BatchReplaceTextCommand
    """,
    'track_proposals': 'SetSpeakersVisibilityCommand ApplyLimitedMaster ImportSubtitlesCommand RealignWordsCommand',
    'timing_proposal': 'BatchTimingCommand EditCueIntervalsCommand ManagedIntervals',
    'splice_proposal': 'ManagedSplice CaptionSplitCommand',
    'caption_proposals': """
        ApplySafeFixesCommand ConvertChineseScriptCommand ManualTranslationCommand
        ApplyTranslationSnapshotCommand AdoptReviewCandidateCommand
    """,
    'media_proposals': """
        ClipEditCommand DeleteTrackCommand MediaDropCommand PlacedMediaDropCommand MediaContractCommand
        SourceInsertCommand FreezeFrameCommand VaultInsert LibraryDropCommand HoldCommand
    """,
}
_ADAPTER = {name: module for module, names in _ADAPTERS.items() for name in names.split()}
_OTHER = {'DocumentChange', 'CoverEditor', 'Collection', 'DocumentClient', 'HistoryStack',
          'DecomposeDialog', 'QualityReview', 'RustHistory'}
_CURSOR = {'NativeCursor', 'FieldCursor', '_Checkout'}


def _routes(command):
    name = command['command']
    if name in _OTHER:
        return dict(routes=[], scope='other_history_or_controller')
    if name in _CURSOR:
        return dict(routes=['checkout'], scope='history_cursor')
    if name == 'DurableProposal':
        return dict(scope='project_command', adapter='field_projection', routes=['delta'])
    adapter = _ADAPTER.get(name)
    return dict(scope='project_command', adapter=adapter,
                routes=(['delta'] if adapter else []) + ['rehearsal', 'staged'])


def inventory():
    """Current static routes, including every fallback. Runtime counts are separate."""
    from twobyteasr.diagnostics.native_ownership import capabilities
    _, commands, sites = _inventory()
    register = json.loads(KNOWN.read_bytes())['places']
    ownership = {key: owner for owner, group in register.items() for key in group}
    direct = [dict(place=place, writes=count, owner=ownership.get(place)) for place, count in writes().items()]
    commands = [dict(row, **_routes(row)) for row in commands]
    return dict(capabilities=capabilities(), commands=commands, sites=sites, writes=direct,
                native={'studio/native_text.py': ['manual_text'],
                        'studio/native_intent.py': ['split', 'move', 'trim_start', 'trim_end', 'timing', 'delete', 'ripple']},
                counts=dict(commands=Counter(row['scope'] for row in commands),
                            candidates=Counter(route for row in commands for route in row['routes']),
                            sites=Counter(row['method'] for row in sites),
                            writers=len(direct), writes=sum(r['writes'] for r in direct)))


if __name__ == '__main__':
    print(json.dumps(inventory(), ensure_ascii=False, indent=2))
