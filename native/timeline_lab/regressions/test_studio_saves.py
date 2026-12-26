"""What is on the disk after a save of the shipping Python core went wrong.

The real save and load code runs on throwaway projects. A save is cut off the
way a crash does it: a forked process does the save and dies on the spot at the
chosen file operation, or at the chosen byte of a file it is writing (the kernel
kills it there). A full disk is the same limit with the error returned to the
program. Nothing of the application is replaced or patched.

A test states what the user is promised. TIMELINE_LAB_SOURCE names another
source tree, as in test_studio_core.py.
"""
import json
import os
import resource
import shutil
import signal
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

import test_studio_core as core
from twobyteasr.projects import damaged_project, studio_project as sp
from twobyteasr.projects.project_disk import SaveConflictError, writing
from twobyteasr.projects.project_read_cache import identity
from twobyteasr.projects.studio_save import capture_manual_save

pytestmark = pytest.mark.skipif(not hasattr(os, 'fork'), reason='a save is cut off in a forked process')
CHANGES = {'os.rename', 'os.remove', 'os.link', 'os.mkdir', 'os.rmdir', 'os.truncate', 'os.symlink'}
KILLED = 77


# ---- a project with a history of saves ----

class Work:
    """A folder with one open project, saved as `v1` and `v2`, and with `v3` not saved yet."""

    def __init__(self, folder, layout, evidence):
        self.folder = Path(folder) / 'work'
        self.folder.mkdir()
        self.path = self.folder / 'lab.2byteproj'
        if layout == 'folders':
            (self.folder / 'backup').mkdir()
            (self.folder / 'autosave').mkdir()
        (self.folder / 'a.mp4').write_bytes(b'media' * 100)
        other = core.project(['另一个工程'])
        self.other = sp.save_project(other, self.folder / 'other.2byteproj')
        p = core.project(['v1', '第二句'], clips=((0, 4000), (4000, 9000)))
        if evidence:
            p.generation_metadata['independent_asr_runs'] = {'runs': [{'n': k, 'text': '证据' * 40} for k in range(400)]}
        sp.save_project(p, self.path)
        self.page = core.Page(sp.load_project(self.path))
        core.bind_studio_reader(self.page.project)
        self.edit('v2')
        self.save()
        self.edit('v3')

    def edit(self, text):
        self.page.type_text('c0', text)

    def save(self, base=None):
        """As the window's save does: only over the file this project came from."""
        base = base or self.page.project._studio_disk_version
        with writing(self.path, base) as ticket:
            sp.save_project_revision(capture_manual_save(self.page, self.page.project, 0), self.path, compact=True)
            self.page.project._studio_disk_version = ticket.receipt()

    def keep(self):
        """The folder as it is now; `back` returns to it."""
        self.kept = self.folder.with_name('kept')
        shutil.copytree(self.folder, self.kept)

    def back(self):
        shutil.rmtree(self.folder)
        shutil.copytree(self.kept, self.folder)
        self.page.project._studio_disk_version = identity(self.path)

    def files(self):
        return {str(f.relative_to(self.folder)): f.read_bytes() for f in self.folder.rglob('*') if f.is_file()}


def text(path):
    """The caption that tells the versions apart, out of a project that opens completely."""
    p = sp.load_project(path)
    assert len(p.cues) == 2 and [len(t.clips) for t in p.video_tracks] == [2]
    runs = p.generation_metadata.get('independent_asr_runs')
    assert runs is None or len(runs['runs']) == 400
    return next(c.text for c in p.cues if c.id == 'c0')


@pytest.fixture(params=['bak-plain', 'folders-plain', 'folders-evidence'])
def work(request, tmp_path):
    layout, evidence = request.param.split('-')
    w = Work(tmp_path, layout, evidence == 'evidence')
    w.keep()
    return w


# ---- cutting off ----

def in_child(job):
    """Run `job` in a forked process. Returns its exit code, or minus the signal that ended it."""
    sys.stdout.flush()
    child = os.fork()
    if child == 0:
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
            job()
            os._exit(0)
        except BaseException:
            os._exit(1)
    return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])


def at_step(folder, number, act):
    """Call `act` just before change number `number` to a file of `folder` (from 1)."""
    folder, seen = os.path.realpath(folder), [0]

    def hook(event, args):
        if event == 'open':
            path, mode, flags = args
            changes = isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
        else:
            path, changes = args[0] if args else None, event in CHANGES
        if changes and isinstance(path, (str, bytes, os.PathLike)) and os.path.realpath(os.fsdecode(path)).startswith(folder):
            seen[0] += 1
            if seen[0] == number:
                act()
    sys.addaudithook(hook)


def cut_off_at_step(folder, number, job):
    """Returns False when the job was done before it got that far."""
    def run():
        at_step(folder, number, lambda: os._exit(KILLED))
        job()
    code = in_child(run)
    assert code in (0, KILLED), code
    return code == KILLED


def cut_off_at_byte(size, job):
    """The process dies while a file it writes reaches `size` bytes."""
    def run():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        job()
    code = in_child(run)
    assert code in (0, -signal.SIGXFSZ), code
    return code != 0


@contextmanager
def full_disk(size):
    """No file can grow beyond `size` bytes: writing more is refused with an error."""
    old = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, old[1]))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, old)


# ---- interrupted saves ----

def check_after_a_crash(work, first):
    """`v3` was being saved over `v2`; `v1` was the previous save."""
    found = text(work.path)
    assert found in ('v2', 'v3')
    assert text(sp.project_backup_path(work.path)) == {'v2': 'v1', 'v3': 'v2'}[found]
    now = work.files()
    for name in ('other.2byteproj', 'a.mp4'):
        assert now[name] == first[name]
    # Work goes on: the next save is a normal one.
    page = core.Page(sp.load_project(work.path))
    page.type_text('c0', 'v4')
    with writing(work.path, page.project._studio_disk_version):
        sp.save_project_revision(capture_manual_save(page, page.project, 0), work.path)
    assert text(work.path) == 'v4' and text(sp.project_backup_path(work.path)) == found
    return found


def test_a_save_cut_off_at_any_step_leaves_one_of_the_two_versions(work):
    first, found = work.files(), []
    for step in range(1, 60):
        work.back()
        if not cut_off_at_step(work.folder, step, work.save):
            break
        found.append(check_after_a_crash(work, first))
    else:
        pytest.fail('the save never came to its end')
    assert text(work.path) == 'v3' and text(sp.project_backup_path(work.path)) == 'v2'
    # Before the new file is in place it is the old version, from then on the new one.
    assert found == sorted(found) and set(found) == {'v2', 'v3'}


def test_a_save_cut_off_at_any_byte_leaves_the_old_version(work):
    first = work.files()
    sizes = [0, 1, 100, 4096, 8192] + [len(first['lab.2byteproj']) * k // 7 for k in range(1, 7)]
    cut = 0
    for size in sizes:
        work.back()
        if cut_off_at_byte(size, work.save):
            cut += 1
            assert check_after_a_crash(work, first) == 'v2'
    assert cut >= 8


def test_opening_after_a_crash_can_itself_be_cut_off(work):
    """Opening finishes what the save left undone; that may be interrupted too."""
    first, cut = work.files(), 0
    for step in range(1, 60):
        work.back()
        if not cut_off_at_step(work.folder, step, work.save):
            break
        crashed = work.folder.with_name('crashed')
        shutil.rmtree(crashed, ignore_errors=True)
        os.rename(work.folder, crashed)
        for again in range(1, 20):
            shutil.rmtree(work.folder, ignore_errors=True)
            os.rename(crashed, work.folder)         # a copy would lose the identity the open looks for
            ended = not cut_off_at_step(work.folder, again, lambda: sp.load_project(work.path))
            cut += not ended
            found = text(work.path)
            assert found in ('v2', 'v3') and text(sp.project_backup_path(work.path)) == {'v2': 'v1', 'v3': 'v2'}[found]
            if ended:
                break
            os.rename(work.folder, crashed)
        assert {k: v for k, v in work.files().items() if k in ('other.2byteproj', 'a.mp4')} == {k: first[k] for k in ('other.2byteproj', 'a.mp4')}
    assert cut >= 1


def test_the_first_save_of_a_project_never_leaves_a_part_of_a_file(tmp_path):
    p = core.project(['v1', '第二句'], clips=((0, 4000), (4000, 9000)))
    for number in range(1, 40):
        folder = tmp_path / str(number)
        folder.mkdir()
        path = folder / 'new.2byteproj'
        if not cut_off_at_step(folder, number, lambda: sp.save_project(p, path)):
            break
        assert not path.exists() or text(path) == 'v1'
    assert text(path) == 'v1'
    for size in (0, 1, 500, 3000):
        folder = tmp_path / f'bytes-{size}'
        folder.mkdir()
        assert cut_off_at_byte(size, lambda: sp.save_project(p, folder / 'new.2byteproj'))
        assert not (folder / 'new.2byteproj').exists()


# ---- a full disk ----

def test_a_full_disk_is_reported_and_changes_nothing(work):
    first = work.files()
    for size in (0, 1, 4096, len(first['lab.2byteproj']) // 2, len(first['lab.2byteproj']) - 1):
        with full_disk(size), pytest.raises(OSError):
            work.save()
        assert work.files() == first            # also no part of a new file is left lying about
    work.save()                                 # the edits are still there and can be saved later
    assert text(work.path) == 'v3' and text(sp.project_backup_path(work.path)) == 'v2'


# ---- damaged files ----

def damages(data):
    for part in (0, 1, len(data) // 4, len(data) // 2, len(data) - 3):
        yield f'first {part} bytes', data[:part]
    for at in (0, len(data) // 3, len(data) - 512):
        yield f'512 zero bytes at {at}', data[:at] + bytes(512) + data[at + 512:]
    yield 'only zero bytes', bytes(len(data))
    yield 'another kind of file', b'PK\x03\x04' + data[4:]


def test_a_damaged_project_is_reported_and_the_previous_save_can_be_put_back(work):
    good, backup = work.path.read_bytes(), sp.project_backup_path(work.path)
    for name, data in damages(good):
        work.back()
        previous = backup.read_bytes()
        work.path.write_bytes(data)
        with pytest.raises(sp.ProjectValidationError):
            sp.load_project(work.path)
        assert damaged_project.state(work.path) == 'damaged', name
        found = damaged_project.newest_readable(work.path)
        assert found is not None and found.path == backup and next(c.text for c in found.project.cues if c.id == 'c0') == 'v1', name
        assert work.path.read_bytes() == data and backup.read_bytes() == previous, name     # looking changes nothing
        aside = damaged_project.put_back(work.path, found)
        assert text(work.path) == 'v1' and aside.read_bytes() == data and backup.read_bytes() == previous, name


def test_putting_a_save_back_can_be_cut_off(work):
    damaged = work.path.read_bytes()[:700]
    for step in range(1, 60):
        work.back()
        work.path.write_bytes(damaged)
        found = damaged_project.newest_readable(work.path)
        if not cut_off_at_step(work.folder, step, lambda: damaged_project.put_back(work.path, found)):
            break
        # Either still damaged with the previous save beside it, or whole.
        if work.path.read_bytes() == damaged:
            assert text(damaged_project.newest_readable(work.path).path) == 'v1'
        else:
            assert text(work.path) == 'v1'
            assert damaged in work.files().values()
    assert text(work.path) == 'v1'


def test_an_open_project_does_not_write_over_a_file_that_was_damaged_meanwhile(work):
    for _name, data in damages(work.path.read_bytes()):
        work.back()
        base = work.page.project._studio_disk_version
        work.path.write_bytes(data)
        before = work.files()
        with pytest.raises(SaveConflictError):
            work.save(base)
        assert work.files() == before
    work.back()
    work.save()
    assert text(work.path) == 'v3'


def test_a_lost_or_damaged_attachment_is_restored_or_reported(tmp_path):
    work = Work(tmp_path, 'folders', True)
    work.keep()
    blob, = work.folder.glob('recognition_evidence.*.json.gz')
    whole = blob.read_bytes()
    for name, data in (('missing', None), ('empty', b''), ('half', whole[:len(whole) // 2]), ('zeros', whole[:200] + bytes(300) + whole[500:])):
        work.back()
        blob.unlink() if data is None else blob.write_bytes(data)
        before = work.path.read_bytes()
        try:
            assert text(work.path) == 'v2'
        except (sp.ProjectValidationError, ValueError) as error:
            assert '证据' in str(error), name
        assert work.path.read_bytes() == before, name


def test_the_attachment_comes_back_when_the_open_project_is_saved(tmp_path):
    work = Work(tmp_path, 'folders', True)
    blob, = work.folder.glob('recognition_evidence.*.json.gz')
    for data in (None, b'', b'damaged' * 50):
        blob.unlink(missing_ok=True) if data is None else blob.write_bytes(data)
        work.edit('again')
        work.save()
        assert text(work.path) == 'again'
        work.edit('and again')


# ---- two programs, other versions ----

def test_the_second_of_two_programs_is_told_and_loses_nothing(work):
    second = core.Page(sp.load_project(work.path))
    second.type_text('c0', 'of the other window')
    work.save()
    before = work.files()
    with pytest.raises(SaveConflictError):
        with writing(work.path, second.project._studio_disk_version):
            sp.save_project_revision(capture_manual_save(second, second.project, 0), work.path)
    assert work.files() == before
    copy = work.folder / 'copy.2byteproj'       # the way out: save it under another name
    sp.save_project_revision(capture_manual_save(second, second.project, 0), copy)
    assert text(copy) == 'of the other window' and text(work.path) == 'v3'


def overtaken(work, tmp_path):
    """Lets another program finish its save before each step of this one.
    Returns the number of steps, those at which this program was not told, and
    those after which the other save was nowhere."""
    second = core.Page(sp.load_project(work.path))
    second.type_text('c0', 'of the other program')
    other = sp.save_project_revision(capture_manual_save(second, second.project, 0), tmp_path / 'other.2byteproj')[0]
    untold, lost = [], []
    for step in range(1, 60):
        work.back()
        staged = work.folder.with_name('incoming')
        shutil.copy(other, staged)

        def run():
            at_step(work.folder, step, lambda: os.rename(staged, work.path))
            try:
                work.save()
            except SaveConflictError:
                os._exit(3)
        code = in_child(run)
        if staged.exists():
            return step - 1, untold, lost
        assert code in (0, 3)
        if code == 3:       # told that somebody else saved: then that save still is the project
            assert text(work.path) == 'of the other program', f'step {step}'
        else:
            untold.append(step)
        if 'of the other program' not in (text(work.path), text(sp.project_backup_path(work.path))):
            lost.append(step)


def test_another_program_that_saves_meanwhile_is_noticed_up_to_the_last_step(work, tmp_path):
    steps, untold, _lost = overtaken(work, tmp_path)
    assert steps >= 5 and len(untold) <= 1


def test_another_program_that_saves_meanwhile_is_never_lost(work, tmp_path):
    assert overtaken(work, tmp_path)[2] == []


def test_a_project_of_a_newer_version_is_refused_and_not_written_over(work):
    newer = json.loads(work.path.read_text(encoding='utf-8'))
    newer['schema_version'] += 1
    newer['something new'] = {'the old version': 'does not know'}
    data = json.dumps(newer, ensure_ascii=False).encode()
    base = work.page.project._studio_disk_version
    work.path.write_bytes(data)
    with pytest.raises(sp.ProjectValidationError, match='schema_version'):
        sp.load_project(work.path)
    with pytest.raises(SaveConflictError):      # an older program that still has it open
        work.save(base)
    assert work.path.read_bytes() == data


# ---- automatic saves ----

def autosave(work):
    return sp.save_autosave_revision(capture_manual_save(work.page, work.page.project, 1), work.path, session_id='lab1')[0]


def test_an_automatic_save_never_touches_the_project(work):
    first = work.path.read_bytes()
    for step in range(1, 40):
        work.back()
        cut = cut_off_at_step(work.folder, step, lambda: autosave(work))
        assert work.path.read_bytes() == first and text(work.path) == 'v2'
        found = sp.recoverable_autosave(work.path)
        assert found is None or text(found) == 'v3'
        if not cut:
            break


def test_only_a_newer_automatic_save_of_this_project_is_offered(work):
    saved = autosave(work)
    assert sp.recoverable_autosave(work.path) == saved and text(saved) == 'v3'
    os.utime(saved, ns=(1, 1))
    for beside in saved.parent.glob(saved.name + '*'):
        os.utime(beside, ns=(1, 1))
    assert sp.recoverable_autosave(work.path) is None                       # older than the project
    os.utime(saved)
    foreign = json.loads(saved.read_text(encoding='utf-8'))
    foreign['project_id'] = 'somebody else'
    saved.write_text(json.dumps(foreign, ensure_ascii=False), encoding='utf-8')
    assert sp.recoverable_autosave(work.path) is None


def test_a_damaged_automatic_save_is_not_offered(work):
    """A disk that loses the content of a file does not change its time."""
    for cut in (0, 300, -200):
        work.back()
        saved = autosave(work)
        data, at = saved.read_bytes(), saved.stat().st_mtime_ns
        saved.write_bytes(data[:cut] if cut >= 0 else data[:len(data) + cut])
        os.utime(saved, ns=(at, at))
        found = sp.recoverable_autosave(work.path)
        assert found is None or text(found) == 'v3'
        assert text(work.path) == 'v2'


def test_a_copy_of_a_project_is_a_project_of_its_own(work):
    copy = work.folder / 'copy.2byteproj'
    shutil.copy(work.path, copy)
    page = core.Page(sp.load_project(copy))
    page.type_text('c0', 'only in the copy')
    before = work.path.read_bytes()
    with writing(copy, page.project._studio_disk_version):
        sp.save_project_revision(capture_manual_save(page, page.project, 0), copy)
    assert text(copy) == 'only in the copy' and work.path.read_bytes() == before
    work.save()
    assert text(work.path) == 'v3' and text(copy) == 'only in the copy'
