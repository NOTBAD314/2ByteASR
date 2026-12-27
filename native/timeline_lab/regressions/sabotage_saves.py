"""Do the save tests notice a save that is written wrongly?

Puts one mistake at a time into a copy of the application's save code and runs
test_studio_saves.py on it. Prints which tests notice; fails when none does
that did not fail before.

    python native/timeline_lab/regressions/sabotage_saves.py [SOURCE TREE]
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get('TIMELINE_LAB_SOURCE') or HERE.parents[2]).resolve()
PROJECT, DISK = 'twobyteasr/projects/studio_project.py', 'twobyteasr/projects/project_disk.py'
MISTAKES = {
    'the old file is moved away before the new one is there': ('''        before_replace(temporary, target)
        replace_atomic(temporary, target)
    except BaseException:''', '''        before_replace(temporary, target)
        replace_atomic(target, backup)
        replace_atomic(temporary, target)
        return 0.0
    except BaseException:'''),
    'a file that could not be written completely is published': ('''            fsync_ms = (time.perf_counter() - fsync_started) * 1000.0
        with phase('file.atomic_replace'):
            backup_ms = _publish_json(temporary, path)
    except BaseException:''', '''            fsync_ms = (time.perf_counter() - fsync_started) * 1000.0
        with phase('file.atomic_replace'):
            backup_ms = _publish_json(temporary, path)
    except OSError:
        _publish_json(temporary, path)
        return dict(persist_ms=0.0, fsync_ms=0.0, bytes_written=0, backup_ms=0.0)
    except BaseException:'''),
    'the old file is deleted before the new one takes its name': ('''        before_replace(temporary, target)
        replace_atomic(temporary, target)
    except BaseException:''', '''        before_replace(temporary, target)
        target.unlink()
        replace_atomic(temporary, target)
    except BaseException:'''),
    'an unfinished rename is never finished': ('''    if pending.is_file() and not pending.is_symlink():
        replace_atomic(pending''', '''    if False:
        replace_atomic(pending'''),
    'nobody looks whether another program saved': ('''        ticket.incoming = (ticket.key, *identity(temporary)[1:])
        ticket.check()
''', '''        ticket.incoming = (ticket.key, *identity(temporary)[1:])
'''),
    'a damaged file opens as an empty project': ('''    except (OSError, ValueError) as exc:
        raise ProjectValidationError(f"could not read project {project_path}: {exc}") from exc
''', '''    except (OSError, ValueError) as exc:
        return SubtitleProject(media=StudioMedia('/lab/a.mp4', duration_ms=1000))
'''),
}


def failures(tree):
    r = subprocess.run([sys.executable, '-m', 'pytest', str(HERE / 'test_studio_saves.py'), '-q', '-p', 'no:cacheprovider'],
                       capture_output=True, text=True, env=dict(os.environ, TIMELINE_LAB_SOURCE=str(tree)))
    if r.returncode not in (0, 1):
        raise SystemExit(r.stdout[-3000:] + r.stderr[-3000:])
    return set(re.findall(r'^(?:FAILED|ERROR) \S+::(\S+)', r.stdout, re.M))


with tempfile.TemporaryDirectory() as folder:
    tree = Path(folder) / 'tree'
    skip = {'native', '.git', 'node_modules', 'docs'}
    tree.mkdir()
    for entry in SOURCE.iterdir():
        if entry.name not in skip:
            (shutil.copytree if entry.is_dir() else shutil.copy2)(entry, tree / entry.name)
    good = {name: (tree / name).read_text(encoding='utf-8') for name in (PROJECT, DISK)}
    before = failures(tree)
    print(f'as it is: {len(before)} fail ({", ".join(sorted({n.split("[")[0] for n in before}))})')
    missed = []
    for name, (old, new) in MISTAKES.items():
        places = [file for file, text in good.items() if text.count(old) == 1]
        if len(places) != 1:
            raise SystemExit(f'the save code has changed; look again at: {name}')
        for file, text in good.items():
            (tree / file).write_text(text.replace(old, new) if file in places else text, encoding='utf-8')
        found = failures(tree) - before
        print(f'{name}: {len(found)} more fail ({", ".join(sorted({n.split("[")[0] for n in found}))})')
        if not found:
            missed.append(name)
sys.exit(f'not noticed: {missed}' if missed else 0)
