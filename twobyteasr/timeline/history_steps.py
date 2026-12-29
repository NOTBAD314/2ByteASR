"""One new edit, undo or redo of the history: carried out whole, or not at all.

Qt calls a command's ``redo`` and ``undo`` from C++. When one raises there, Qt has already taken
the command in, or moved its index, before anybody can know: the project stood on one step and the
history on another. So the command runs here first, and Qt moves only once it went through, with
the command's own work switched off for that moment.
"""
import copy
import logging
from contextlib import contextmanager

from PySide6.QtGui import QUndoCommand

from ..projects.document_read import EDIT_JOURNAL_KEY, StudioState, state_copy

BACK = {'undo': 'redo', 'redo': 'undo'}


class OwnKeys:
    """What a step changes in ``studio_state`` or ``generation_metadata``, key by key.

    A lock, the background typed for a translation and the settings of a window are written there
    beside the history. A step that put the whole dictionary back took them away again. The history
    itself is kept there too, and looks after itself."""

    def __init__(self, before, after):
        keys = [key for key in dict.fromkeys((*before, *after)) if key != EDIT_JOURNAL_KEY
                and (key not in before or key not in after or before[key] != after[key])]
        self.keys = keys
        self.sides = [{key: copy.deepcopy(side[key]) for key in keys if key in side} for side in (before, after)]

    def put(self, fields, forward):
        """``fields`` as they stand now, with this step's own values of one side, as a new dictionary."""
        fields = (state_copy(fields, self.keys) if isinstance(fields, StudioState)      # its history stays packed
                  else {key: value for key, value in dict(fields).items() if key not in self.keys})
        fields.update(copy.deepcopy(self.sides[bool(forward)]))
        return fields


class GaveUp(Exception):
    """A command that failed, put the project back and did not raise."""

    def __init__(self, command):
        super().__init__(command.text())
        self.command = command


def parts(command, way):
    """The commands that do the work, in the order they do it. A macro is only its children."""
    if type(command) is not QUndoCommand:
        return [command]
    rows = [part for number in range(command.childCount()) for part in parts(command.child(number), 'redo')]
    return rows[::-1] if way == 'undo' else rows


def in_turn(commands, way):
    """Run each command's ``way``. When one fails, those before it are put back and it raises."""
    done = []
    for command in commands:
        try:
            getattr(command, way)()
        except Exception:
            in_turn(done[::-1], BACK[way])
            raise
        done.append(command)


def perform(command, way, revision):
    """Run ``command``'s ``way`` ('undo' or 'redo'); raises when it was refused, with nothing changed.

    Some commands catch their own error, put the project back and only say so: they turn obsolete,
    or note an ``error`` while ``revision()``, the count of changes made to the project, stands still.
    The other way round, an error after the change was made (a page that could not be painted) undoes
    nothing: it is returned."""
    done, late = [], None
    for part in parts(command, way):
        obsolete, before = part.isObsolete(), revision()
        try:
            getattr(part, way)()
            if part.isObsolete() and not obsolete or getattr(part, 'error', '') and revision() == before:
                raise GaveUp(part)
        except Exception as error:
            if isinstance(error, GaveUp) or revision() != before + 1:
                in_turn(done[::-1], BACK[way])
                raise
            late = late or error
        done.append(part)
    return late


@contextmanager
def idle(command, way):
    """While Qt files a command that has already run, its ``way`` does nothing."""
    rows = [(part, vars(part).get(way)) for part in parts(command, way)]
    for part, _own in rows:
        setattr(part, way, _nothing)
    try:
        yield
    finally:
        for part, own in rows:
            # Qt may have merged the command into the one before and deleted its C++ half.
            vars(part).pop(way, None)
            if own is not None:
                vars(part)[way] = own


def _nothing():
    pass


@contextmanager
def one_step(stack, label):
    """What is pushed inside is one step of the undo list. When it fails half way nothing of it stays:
    no change, no step to undo and none in the history. Inside another such action, that one takes it back."""
    inside = stack.index() < stack.count() and not stack.canRedo()      # Qt redoes nothing while a macro is open
    stack.beginMacro(label)
    try:
        yield
    except BaseException:
        if inside:
            stack.endMacro()
        else:
            _take_back(stack)
        raise
    stack.endMacro()


def _take_back(stack):
    macro = stack.command(stack.count()-1)
    try:
        perform(macro, 'undo', getattr(stack, '_revision', int))
    except Exception:
        logging.getLogger(__name__).exception('%s: an edit made before the failure cannot be undone; the step stays', macro.text())
        stack.endMacro()
        return
    if hasattr(stack, '_macro_records'):
        stack._macro_records, stack._macro_captions = [], set()
    stack.endMacro()
    # Undone already. Qt drops a command that is marked obsolete without undoing it.
    macro.setObsolete(True)
    stack.undo()
