"""Real daily rehearsal on an independent Windows checkout. No writes to the live installation.

--fixture-check performs only the small offscreen checkpoint preflight.
--run needs an exclusive desktop slot and disk space for two daily copies and one candidate.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
import traceback
from uuid import uuid4

import psutil

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[3]
sys.path.insert(0, str(SCRIPT.parent))
from isolated_windows_desktop import run_on_desktop, require_own_data
from studio_daily_rehearsal import BASE, BAT, BUILD, GUI, Rehearsal, encoded, require, safe

DRIVER = ROOT / 'tmp/studio2-r2/rehearsal-driver'
FIXTURE = ROOT / 'tmp/rust7/pairs/prod-ae-01/A-0-production/A/fixture/test.2byteproj'
MOVIE = ROOT / 'tmp/rust7/matched-barcode-v1/movie.mp4'
OLD = ROOT / 'releases/local-daily-20261226b-history-save'
OLD_COMMIT = '629603ffe98e2bd9faf165baa312c12ddcd47c72'
PINS = dict(current='c3ffe1ba24ce44b2da1ce382621daf9a9798e0534aca06d2adc527a8272bb599',
            exe='53772f41ad8c7371b4eccbdbb97240157abf9e1bfdf5fa30578c32de1e78c525',
            bat='7ec0e739d46af9e7ac91eb326d6e5e849845a5b5a6a696ef2d48fc07421aa73d',
            old='876f4e4702f24e9433830033a9777398eb95c14e86b34125cbdc5a146ae94803')
WORKER = 'native/twobyte-document.exe'


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def checked(path, expected):
    require(path.resolve(strict=True) == path and sha(path) == expected, f'Input changed: {path}')
    return path


def fixture(home, worker):
    """Run only in a dedicated process. Never save the preflight Q to the delivered fixture."""
    import unified_sandbox
    require(home.resolve() == home and (home.parent == DRIVER or (
            home.parent.parent.parent == BASE and home.parent.name == 'tmp' and home.name == 'fixture')),
            'Fixture must be private')
    require(not home.exists(), 'Reused fixture root')
    unified_sandbox.BASE = home.parent
    unified_sandbox.install(home)
    os.environ.update(TWOBYTE_DOCUMENT_EXE=str(worker), TWOBYTE_UNIFIED_STUDIO='1',
                      TUBAI_JOURNAL_MODE='native', QT_QPA_PLATFORM='offscreen')
    from tests.writer_desk import Desk
    from twobyteasr.studio.native_intent import NativeCursor
    checked(FIXTURE, '8620ecb9d9149ef9463d654f8b45cd05931eaafef3a0c38bb59dda10882c69b8')
    checked(MOVIE, 'ea2d09db941fd624b21462c58a45e145db13b0c1373e959ef326ee037b25d7fa')
    movie = home / 'movie.mp4'
    shutil.copyfile(MOVIE, movie)
    raw = json.loads(FIXTURE.read_bytes())
    require(len(raw['cues']) == 50 and raw['media']['path'] == str(MOVIE), 'Unexpected fixture')
    raw['media']['path'] = raw['media_pool'][0]['canonical_source'] = str(movie)
    raw['edit_sequence']['source_path'] = str(movie)
    for segment in raw['edit_sequence']['segments']:
        segment['source_path'] = str(movie)
    require(json.dumps(str(MOVIE)) not in json.dumps(raw), 'Unmapped media')
    (home / 'old.2byteproj').write_bytes(encoded(raw))
    path = home / 'new.2byteproj'
    desk = Desk(raw, path, rust=True)
    try:
        desk.save()
        initial = path.read_bytes()
        require(initial.startswith(b'2BYTES01'), 'Not a checkpoint')
        desk.reopen()
        source = lambda: desk.session.client.request('get', id='video:v0')['source']
        require(source() == 0 and len(desk.fields()['cues']) == 50, 'Already cut')
        index = desk.stack.index()
        desk.key('ripple_start', 1000)
        require(desk.stack.index() == index + 1 and isinstance(desk.stack.command(index), NativeCursor)
                and source() == 1000, 'Native Q not admitted')
        desk.stack.undo()
        require(source() == 0, 'Q undo failed')
    finally:
        desk.close()
    require(path.read_bytes() == initial and sha(movie) == sha(MOVIE), 'Fixture modified by probe')
    print(json.dumps(dict(fixture=str(path), sha256=sha(path), worker=sha(worker), v0=0, q=1000, cues=50)))


def environment(out, root, case):
    # Allowlist instead of inheriting a trial, developer profile, provider key or alternate app path.
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'PROCESSOR_ARCHITECTURE',
                                     'NUMBER_OF_PROCESSORS', 'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432')
           if k in os.environ}
    win = Path(env['SYSTEMROOT'])
    # Missing SystemDrive makes Windows cache files land under mpv's cwd
    # in a literal %SystemDrive% directory. Keep the full package immutable.
    require(win.is_absolute() and win.drive, 'Missing Windows system drive')
    env['SYSTEMDRIVE'] = win.drive
    env['PATH'] = os.pathsep.join(map(str, (win / 'System32', win, win / 'System32/Wbem')))
    for key, directory in dict(LOCALAPPDATA='local', APPDATA='roaming', USERPROFILE='user', HOME='user',
                               TEMP='temp', TMP='temp', HF_HOME='hf', TORCH_HOME='torch', CUDA_CACHE_PATH='cuda',
                               XDG_CACHE_HOME='cache', QT_SHADER_CACHE_DIR='qt-shader').items():
        (out / directory).mkdir(exist_ok=True)
        env[key] = str(out / directory)
    env['2BYTEASR_USER_DATA_ROOT'] = env['LOCALAPPDATA']
    drive, tail = os.path.splitdrive(env['USERPROFILE'])
    env.update(HOMEDRIVE=drive, HOMEPATH=tail, TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_INVOKER_CWD=str(root), TWOBYTEASR_DISABLE_UPDATE_CHECK='1',
               TWOBYTEASR_STARTUP_RAISE='1', TWOBYTEASR_STARTUP_PROJECT=str(out / 'case.2byteproj'),
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='studio-candidate',
               TWOBYTEASR_RC_CASE=case, TWOBYTEASR_RC_START=str(time.time()), QT_QPA_PLATFORM='windows',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9', ALL_PROXY='http://127.0.0.1:9',
               NO_PROXY='127.0.0.1,localhost,::1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
               PIP_NO_INDEX='1', PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    require_own_data(env)
    return env


def main_window_pid(report, restored):
    """Several player subprocesses use the exact same frozen image as the main window."""
    matches = set()
    for window in report['visible_windows']:
        child, title = window['pid'], window['title']
        if (Path(report['processes'][child]) == Path(report['image'])
                and report['parents'][child] == report['launcher_pid']
                and '2ByteASR' in title and ('2.0.0-dev' in title) != restored
                and not any(label in title for label in ('隔离', '试用', 'RC1'))):
            matches.add(child)
    require(len(matches) == 1, f'Expected one visible daily GUI from launcher, got {sorted(matches)}')
    return matches.pop()


def observe(run, route):
    """Stay alive on the hidden desktop after BAT and the EXE launcher hand off to the GUI."""
    import win32api
    import win32con
    import win32gui
    import win32job
    import win32process
    import pywintypes

    root = run.root
    out = safe(root / 'tmp' / route)
    require(safe(root / '.rehearsal').read_text('ascii') == run.token, 'Invalid rehearsal marker')
    desktop = json.loads((out / 'process/desktop.json').read_bytes())
    # A Windows venv starts a redirector, then a python.exe child. Prove
    # both the parent and the actual desktop rather than trusting a PID alone.
    import ctypes as ct
    user = ct.WinDLL("user32", use_last_error=True)
    user.GetThreadDesktop.restype = ct.c_void_p
    handle = user.GetThreadDesktop(win32api.GetCurrentThreadId())
    name = ct.create_unicode_buffer(256)
    length = ct.c_ulong()
    require(handle and user.GetUserObjectInformationW(ct.c_void_p(handle), 2, name, ct.sizeof(name),
                                                     ct.byref(length)), 'Cannot identify observer desktop')
    redirector = (desktop['pid'] == os.getppid() and
                  Path(psutil.Process(os.getppid()).exe()).samefile(sys.executable))
    require((desktop['pid'] == os.getpid() or redirector) and desktop['switched'] is False
            and desktop['desktop'] == name.value and desktop['desktop'].startswith('2ByteASR-verification-')
            and desktop['command'][-3:] == ['--observe', run.token, route], 'Not the owned desktop')
    info = json.loads(safe(run.release / 'identity.json').read_bytes())
    restored = route == 'restored'
    key = 'bat' if route == 'bat' else 'exe'
    entry, image = run.paths[key], run.paths['live'] / GUI
    expected = ('2c2161924213ab0b36c7d8a24a38aa08b7e0b25950a0c2764c53ffba40040ae6'
                if restored else info['gui'])
    checked(safe(image), expected)
    checked(entry, PINS[key])
    env = environment(out, root, 'daily-home' if restored else 'unified-work')
    command = ([env['COMSPEC'], '/d', '/c', BAT] if key == 'bat' else [str(entry)])
    job = win32job.CreateJobObject(None, '')
    option = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, option)
    limits['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, option, limits)
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = desktop['desktop']
    flags = win32con.CREATE_SUSPENDED | win32con.CREATE_NO_WINDOW | win32con.CREATE_UNICODE_ENVIRONMENT
    records, handles, parents = {}, {}, {}
    report = dict(entry=str(entry), image=str(image), sha256=expected, processes=records, completed=False,
                  parents=parents, visible_windows=[], command=command, entry_sha256=sha(entry),
                  build=json.loads(safe(image.parent / BUILD).read_bytes()))

    def windows(hwnd, _):
        try:
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if pid in records and Path(records[pid]) == image and win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                row = dict(hwnd=hwnd, pid=pid, title=title, width=right-left, height=bottom-top)
                if ('2ByteASR' in title and right-left >= 480 and bottom-top >= 270
                        and row not in report['visible_windows']):
                    report['visible_windows'].append(row)
        except pywintypes.error:
            pass
        return True  # keep enumerating even when a window disappeared

    try:
        launcher, thread, pid, _ = win32process.CreateProcess(
            command[0], subprocess.list2cmdline(command), None, None, False, flags, env, str(root), startup)
        try:
            win32job.AssignProcessToJobObject(job, launcher)
        except BaseException:
            win32process.TerminateProcess(launcher, 91)
            raise
        report.update(launcher_pid=pid, launcher_image=psutil.Process(pid).exe())
        require(Path(report['launcher_image']) == Path(command[0]), 'Unexpected launcher')
        win32process.ResumeThread(thread)
        thread.Close()
        deadline = time.monotonic() + 105
        enum_failures = 0
        while True:
            active = win32job.QueryInformationJobObject(job, win32job.JobObjectBasicProcessIdList)
            if not active:
                break
            require(time.monotonic() < deadline, 'Owned launcher, GUI or child did not exit')
            for child in active:
                try:
                    proc = psutil.Process(child)
                    if child not in handles:
                        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, child)
                        require(win32job.IsProcessInJob(handle, job), 'PID escaped job')
                        parents[child] = proc.ppid()
                        records[child] = str(Path(proc.exe()).resolve())
                        handles[child] = handle
                    if Path(records[child]) == image:
                        for connection in proc.net_connections(kind='inet'):
                            if connection.raddr:
                                require(ipaddress.ip_address(connection.raddr.ip).is_loopback, 'External connection')
                except (psutil.NoSuchProcess, pywintypes.error):
                    continue  # a short-lived probe may exit before inspection
            # A short-lived child can close its HWND while the private
            # desktop is enumerated. Do not inherit stale last-error values
            # from the process queries. Never infer GUI success from an
            # enumeration failure: main_window_pid still requires evidence.
            win32api.SetLastError(0)
            try:
                win32gui.EnumWindows(windows, None)
            except pywintypes.error as exc:
                if exc.winerror not in (6, 1400) or enum_failures >= 2:
                    raise
                enum_failures += 1
                report.setdefault('enumeration_retries', []).append(exc.winerror)
            else:
                enum_failures = 0
            time.sleep(.08)
        report['remaining'] = list(win32job.QueryInformationJobObject(job, win32job.JobObjectBasicProcessIdList))
        require(not report['remaining'], 'Children still running')
        report['launcher_exit'] = win32process.GetExitCodeProcess(launcher)
        report['exit_codes'] = {child: win32process.GetExitCodeProcess(handle) for child, handle in handles.items()}
        require(report['launcher_exit'] == 0, 'Launcher failed')
        gui = main_window_pid(report, restored)
        report.update(pid=gui, exit_code=report['exit_codes'][gui])
        require(report['exit_code'] == 0 and sha(image) == expected, 'Wrong image or abnormal GUI exit')
        report['completed'] = True
    finally:
        job.Close()
        (out / 'observed.json').write_bytes(encoded(report))


def probe(run, route):
    old = route == 'restored'
    case = 'daily-home' if old else 'unified-work'
    out = safe(run.root / 'tmp' / route)
    out.mkdir()
    src = run.root / 'tmp/fixture' / ('old.2byteproj' if old else 'new.2byteproj')
    project = out / 'case.2byteproj'
    shutil.copyfile(src, project)
    before = sha(src)
    print('Starting isolated', route, case, flush=True)
    result = run_on_desktop([sys.executable, '-I', '-B', '-X', 'utf8', SCRIPT, '--observe', run.token, route],
                            cwd=run.root, env=environment(out, run.root, case), output=out / 'process', timeout=125)
    require(result == 0 and before == sha(src), f'{route} failed, see {out}/process/stderr.log')
    seen = json.loads((out / 'observed.json').read_bytes())
    actions = json.loads((out / 'results.json').read_bytes())
    home = actions[0]
    by_name = {row['action']: row for row in actions}
    require(seen['completed'] and home['action'] == 'home' and home['frozen']
            and Path(home['exe']) == Path(seen['image']) and Path(home['profile']) == out / 'local'
            and actions[-1]['action'] == 'closing' and actions[-1]['ok'] is True
            and not any(row.get('ok') is False for row in actions)
            and not {'modal', 'isolation', 'fatal'}.intersection(by_name), 'Incomplete acceptance')
    for action in (('settings', 'blank') if old else ('native_cut', 'reopen_accepted')):
        require(by_name[action]['ok'] is True, action)
    if not old:
        worker = run.paths['live'] / WORKER
        pid = by_name['rust_owner']['pid']
        require(Path(seen['processes'][str(pid)]) == worker and seen['parents'][str(pid)] == seen['pid'],
                'Rust worker was not a child of the observed GUI')
        journal = out / 'local/2ByteASR/StudioWriter/rust-transactions.jsonl'
        rows = [json.loads(row) for row in journal.read_bytes().splitlines()]
        head = by_name['accepted_revision']['head']
        require(by_name['open']['rows'] == 50 and 'durable_checkpoint' in by_name
                and any(r['op'] == 'studio_native' and r['head'] == head and r.get('pid') == pid for r in rows)
                and any(r['op'] == 'studio_freeze' and r['head'] == head for r in rows)
                and sha(project) != before and project.read_bytes().startswith(b'2BYTES01'), 'Checkpoint not proven')
        seen.update(edit_save_reopen=True, head=head, worker_sha256=sha(worker))
    return seen


def inventory(folder, expected):
    """Validate paths before any copy. The controller checks all copied contents against these digests."""
    require(folder.resolve(strict=True) == folder, 'Linked package root')
    rows = []

    def walk(directory):
        for path in directory.iterdir():
            info = path.lstat()
            require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, f'Linked package file: {path}')
            if stat.S_ISDIR(info.st_mode):
                walk(path)
            else:
                key = path.relative_to(folder).as_posix()
                require(stat.S_ISREG(info.st_mode) and key in expected, f'Unexpected package file: {key}')
                rows.append(dict(path=key, bytes=info.st_size, sha256=expected[key]))

    walk(folder)
    require(len(rows) == len(expected), 'Missing package files')
    data = encoded(sorted(rows, key=lambda r: r['path'].lower())).replace(b'\n', b'\r\n')
    return hashlib.sha256(data).hexdigest(), sum(r['bytes'] for r in rows)


def stage(run, tag, commit):
    require(re.fullmatch(r'[a-zA-Z0-9_-]{1,48}', tag) and re.fullmatch(r'[a-f0-9]{40}', commit),
            'Provide a frozen candidate tag and full git commit')
    folder = ROOT / 'artifacts/rust-studio-2-dev' / tag
    package = folder / '2ByteASR'
    require(folder.resolve(strict=True) == folder, 'Linked candidate folder')
    bundle = json.loads((folder / 'candidate.json').read_bytes())
    info = bundle['identity']
    require(bundle['tag'] == tag and Path(bundle['root']) == ROOT and bundle['frozen'] is True
            and bundle['entry'] == '2ByteASR/2ByteASR.exe' and info['git_sha'] == commit
            and info['build_channel'] == 'studio-2-daily-rc' and info['git_dirty'] is False
            and info == json.loads((package / BUILD).read_bytes()), 'Unexpected candidate build')
    expected = {path[len('2ByteASR/'):]: digest for path, digest in bundle['files'].items()
                if path.startswith('2ByteASR/')}
    require(all(expected[rel] == digest for rel, digest in info['studio_core'].items())
            and info['studio_core'][WORKER] == bundle['native']['twobyte-document.exe'], 'Worker records differ')
    pins = dict(PINS)
    pins['new'], new_size = inventory(package, expected)
    original = ROOT / 'dist/2ByteASR'
    old_files = json.loads(checked(OLD / 'daily-files.json', pins['old']).read_bytes())
    old, old_size = inventory(original, {row['path']: row['sha256'] for row in old_files})
    require(old == pins['old'], 'Daily inventory differs from previous release')
    require(shutil.disk_usage(run.root).free > 2 * old_size + new_size + (1 << 30), 'Not enough disk space')
    paths = run.paths
    for key, name in [('exe', GUI), ('bat', BAT), ('current', 'sources/CURRENT.json')]:
        shutil.copyfile(checked(ROOT / name, pins[key]), paths[key])
    require(json.loads(paths['current'].read_bytes())['head'] == OLD_COMMIT, 'Daily commit changed')
    origin = 'sources/' + SCRIPT.parents[1].name
    pointer = dict(schema_version=1, head=commit, product_build_commit=commit, repository_relative=origin,
                   accepted_source=dict(kind='git_commit', head=commit, repository_relative=origin),
                   build_channel=info['build_channel'], source_sha256=info['source_sha256'],
                   source_file_count=info['source_file_count'], rehearsal=True)
    paths['candidate'].write_bytes(encoded(pointer))
    pins['candidate'] = sha(paths['candidate'])
    (run.release / 'frozen-inputs.json').write_bytes(encoded(dict(
        pins=pins, tag=tag, commit=commit, gui=expected[GUI], candidate_json=sha(folder / 'candidate.json'))))
    for src, dest in ((original, paths['live']), (package, paths['stage'])):
        print('Copying into isolated checkout', dest, flush=True)
        shutil.copytree(src, dest, symlinks=True)
    checked(safe(paths['stage'] / WORKER), expected[WORKER])
    return pins


def run_full(tag, commit):
    run = Rehearsal.new()
    print('Rehearsal root', run.root, flush=True)
    report = dict(root=str(run.root), tag=tag, commit=commit, passed=False)
    try:
        pins = stage(run, tag, commit)
        with (run.release / 'fixture.log').open('wb') as log:
            subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', SCRIPT, '--prepare', run.token],
                           cwd=run.root, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=45)
        print('Verifying package manifests and exercising both entries', flush=True)
        seal = run.run(lambda entry, image: probe(run, 'bat' if entry.name == BAT else 'exe'), pins)
        report['identity_sha256'] = seal
        checked(run.paths['current'], pins['candidate'])
        print('Running isolated rollback.cmd', flush=True)
        with (run.release / 'rollback.log').open('wb') as log:
            subprocess.run([os.environ['COMSPEC'], '/d', '/c', 'rollback.cmd'], cwd=run.release,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=240)
        with run.locked():
            require(json.loads((run.release / 'phase.json').read_bytes())['phase'] == 'restored', 'Not restored')
            run._verify(seal)
            checked(run.paths['current'], pins['current'])
            report['restored_home'] = probe(run, 'restored')
            run._check(run.paths['live'], pins['old'])
            for key in ('exe', 'bat', 'current'):
                checked(run.paths[key], pins[key])
            checked(run.root / 'tmp/fixture/movie.mp4', sha(MOVIE))
        report['passed'] = True
    except BaseException:
        report['error'] = traceback.format_exc()
        raise
    finally:
        (run.release / 'rehearsal.json').write_bytes(encoded(report))
    print('Verified independent checkout. Receipt:', run.release / 'rehearsal.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--fixture-check', action='store_true')
    mode.add_argument('--run', action='store_true')
    mode.add_argument('--prepare', help=argparse.SUPPRESS)
    mode.add_argument('--observe', nargs=2, help=argparse.SUPPRESS)
    parser.add_argument('--tag')
    parser.add_argument('--commit')
    args = parser.parse_args()
    if args.fixture_check:
        fixture(DRIVER / uuid4().hex, ROOT / 'tmp/studio2-r2/worker/release/twobyte-document.exe')
    elif args.prepare:
        run = Rehearsal(args.prepare)
        require(safe(run.root / '.rehearsal').read_text('ascii') == run.token, 'Invalid rehearsal')
        fixture(safe(run.root / 'tmp/fixture'), safe(run.paths['stage'] / WORKER))
    elif args.observe:
        token, route = args.observe
        require(route in ('exe', 'bat', 'restored'), 'Invalid entry')
        observe(Rehearsal(token), route)
    else:
        if not args.tag or not args.commit:
            parser.error('--run requires --tag and --commit')
        run_full(args.tag, args.commit)


if __name__ == '__main__':
    main()
