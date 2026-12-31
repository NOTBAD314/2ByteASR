"""Walk the listen-check trial through its own batch file, with real keys, on a private desktop.

    python -X utf8 scripts/verify_listen_trial_headed.py <made trial folder> <work folder> <pictures folder>

``<made trial folder>`` must be a PRACTICE trial (scripts/build_listen_trial.py --practice); it is copied, never
opened itself. The walk double-clicks the copy's batch file, plays, answers with A / S / D / X / U / F, closes
the window, opens it again, exports, and loads the exported file into a second copy. Keys and clicks are posted
to the trial's own window; the user's desktop, mouse and keyboard are never touched. The sound plays at 2 %.
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes as W
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
KEYDOWN, KEYUP, CLOSE, SETTEXT, COMMAND = 0x0100, 0x0101, 0x0010, 0x000C, 0x0111
SPACE, ENTER, BACK = 0x20, 0x0D, 0x08


def api():
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    user.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, ctypes.c_wchar_p, W.UINT, W.UINT, ctypes.c_void_p]
    user.GetParent.argtypes, user.GetParent.restype = [W.HWND], W.HWND
    user.GetDlgCtrlID.argtypes = [W.HWND]
    user.GetDlgItem.argtypes, user.GetDlgItem.restype = [W.HWND, ctypes.c_int], W.HWND
    user.PrintWindow.argtypes = [W.HWND, W.HDC, W.UINT]
    return user


def windows(user, parent=None):
    found = []
    kind = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    def visit(hwnd, _l):
        title, name, pid, rect = ctypes.create_unicode_buffer(400), ctypes.create_unicode_buffer(200), W.DWORD(), W.RECT()
        user.GetWindowTextW(hwnd, title, 400)
        user.GetClassNameW(hwnd, name, 200)
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        user.GetWindowRect(hwnd, ctypes.byref(rect))
        found.append(dict(hwnd=hwnd, title=title.value, kind=name.value, pid=pid.value, visible=bool(user.IsWindowVisible(hwnd)),
                          rect=(rect.left, rect.top, rect.right, rect.bottom)))
        return True
    (user.EnumChildWindows(parent, kind(visit), 0) if parent else user.EnumWindows(kind(visit), 0))
    return found


class Walk:
    def __init__(self, made, work, pictures):
        self.made, self.work, self.pictures, self.user, self.notes = Path(made), Path(work), Path(pictures), api(), []
        self.pictures.mkdir(parents=True, exist_ok=True)
        self.hwnd = self.pid = None

    def note(self, what, ok, **facts):
        self.notes.append(dict(check=what, ok=bool(ok), **facts))
        print('OK ' if ok else 'BAD', what, facts, flush=True)

    # ---- the program
    def copy(self, name):
        target = self.work / name
        shutil.copytree(self.made, target)
        from hashlib import sha256
        import importlib
        bar = importlib.import_module('twobyteasr.studio.preview_foot_bar')
        identity = '2ByteASR/2ByteASR'
        store = target / 'data/local/2ByteASR/qsettings' / f'2ByteASR_2ByteASR-{sha256(identity.encode()).hexdigest()[:10]}.ini'
        store.parent.mkdir(parents=True)
        key = bar.VOLUME_KEY
        section, name = key.split('/', 1) if '/' in key else ('General', key)
        store.write_text(f'[{section}]\n{name}=2\n', 'ascii')
        return target

    def start(self, folder):
        bat = next(folder.glob('*.bat'))
        subprocess.run(f'cmd /d /c ""{bat}""', cwd=str(self.work), timeout=60, creationflags=0x08000000)
        for _ in range(900):
            for row in windows(self.user):
                if row['visible'] and ('試用' in row['title'] or '试用' in row['title']) and row['rect'][2]-row['rect'][0] > 700:
                    self.hwnd, self.pid = row['hwnd'], row['pid']
                    return row
            time.sleep(.1)
        raise RuntimeError('the trial window did not come up: ' + json.dumps([w for w in windows(self.user) if w['visible']], ensure_ascii=False))

    def ready(self, folder, seconds=90):
        """The program's own trace says the project is open; the mode comes right after."""
        trace, end = folder / 'data/local/2ByteASR/logs/startup-trace.jsonl', time.monotonic()+seconds
        while time.monotonic() < end:
            rows = [json.loads(line) for line in trace.read_text('utf-8').splitlines()] if trace.exists() else []
            if any(row['pid'] == self.pid and row['stage'] == 'STARTUP_PROJECT_READY' for row in rows):
                time.sleep(3)
                return
            time.sleep(.3)
        raise RuntimeError('the project did not open')

    def shot(self, name, hwnd=None):
        from capture_process_window import print_window
        hwnd = hwnd or self.hwnd
        rect = W.RECT()
        self.user.GetWindowRect(hwnd, ctypes.byref(rect))
        image = print_window(hwnd, (rect.left, rect.top, rect.right, rect.bottom))
        path = self.pictures / f'{name}.png'
        image.save(path)
        return path

    def key(self, code, pause=.25, hwnd=None):
        scan = self.user.MapVirtualKeyW(code, 0)
        self.user.PostMessageW(hwnd or self.hwnd, KEYDOWN, code, 1 | scan << 16)
        time.sleep(.03)
        self.user.PostMessageW(hwnd or self.hwnd, KEYUP, code, 1 | scan << 16 | 0xC0000000)
        time.sleep(pause)

    def click(self, x, y, pause=.4):
        where = (int(y) << 16) | int(x)
        for message, state in ((0x0200, 0), (0x0201, 1), (0x0202, 0)):
            self.user.PostMessageW(self.hwnd, message, state, where)
            time.sleep(.05)
        time.sleep(pause)

    def close(self):
        self.user.PostMessageW(self.hwnd, CLOSE, 0, 0)
        import psutil
        started = time.monotonic()
        while psutil.pid_exists(self.pid) and time.monotonic()-started < 40:
            time.sleep(.1)
        gone = not psutil.pid_exists(self.pid)
        if not gone:
            self.shot('t4-close-stuck')
        return gone, round(time.monotonic()-started, 1)

    def native(self, text):
        """Answer the file dialog that came up."""
        for _ in range(150):
            found = [w for w in windows(self.user) if w['visible'] and w['kind'] == '#32770' and w['pid'] == self.pid]
            if found:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('no file dialog')
        time.sleep(2.5)
        edits = [w for w in windows(self.user, found[0]['hwnd']) if w['kind'] == 'Edit' and w['visible']]
        edits.sort(key=lambda w: w['rect'][1])              # the file name stands above the file type
        print('file dialog', found[0]['title'], [(w['title'], w['rect']) for w in edits], flush=True)
        self.user.SendMessageTimeoutW(edits[0]['hwnd'], SETTEXT, 0, str(text), 0, 5000, None)
        time.sleep(.3)
        self.shot('t4-file-dialog', found[0]['hwnd'])
        # The box's own notice that its text changed, then a press of the dialog's first button.
        edit = edits[0]['hwnd']
        self.user.PostMessageW(self.user.GetParent(edit), COMMAND, (0x0300 << 16) | (self.user.GetDlgCtrlID(edit) & 0xFFFF), edit)
        time.sleep(.3)
        self.user.PostMessageW(self.user.GetDlgItem(found[0]['hwnd'], 1), 0x00F5, 0, 0)
        time.sleep(1.5)
        left = [w['title'] for w in windows(self.user) if w['visible'] and w['kind'] == '#32770' and w['pid'] == self.pid]
        if left:
            raise RuntimeError(f'the file dialog is still open: {left}')

    def dialogs(self):
        return [w for w in windows(self.user) if w['visible'] and w['pid'] == self.pid and w['hwnd'] != self.hwnd and w['title']]

    def confirm(self, name):
        """The program's own box in front: a picture of it, then Enter."""
        for _ in range(100):
            found = [w for w in self.dialogs() if w['rect'][2]-w['rect'][0] > 150]
            if found:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('no box')
        time.sleep(.8)
        self.shot(name, found[0]['hwnd'])
        self.key(ENTER, 1., found[0]['hwnd'])

    @staticmethod
    def labels(folder):
        path = folder / 'labels/listen-labels.json'
        return json.loads(path.read_text('utf-8')) if path.exists() else None

    def rows(self, folder):
        data = self.labels(folder)
        return {row['case_id']: row for row in data['labels']} if data else {}

    def answered(self, folder, count, seconds=6):
        end = time.monotonic()+seconds
        while time.monotonic() < end and len(self.rows(folder)) < count:
            time.sleep(.1)
        return len(self.rows(folder)) == count

    # ---- the walk
    def run(self):
        order = [case['id'] for case in self.cases()]
        first = self.copy('練習 第一份')
        row = self.start(first)
        self.note('the window says it is the trial', '用' in row['title'], title=row['title'])
        self.ready(first)
        self.shot('t4-01-opened')
        # A until it is taken: the mode is on once a key answers the first case.
        self.key(SPACE, .8)
        self.shot('t4-02-playing')
        time.sleep(3.2)
        for number, (code, answer, wait) in enumerate(((0x41, 'extra', 4), (0x53, 'spoken', 4), (0x44, 'corrected', 4),
                                                       (0x58, 'editing_need', 1), (0x55, 'not_sure', 4), (0x46, 'moved_left', 2))):
            self.key(code, .5)
            if answer == 'corrected':
                self.key(0x35, .4)                           # the doubtful word is selected in the box: 5 replaces it
                self.shot('t4-03-correcting')
                self.key(ENTER, .4)
            good = self.answered(first, number+1)
            got = self.rows(first).get(order[number], {})
            self.note(f'{order[number]} answered with {chr(code)}', good and got.get('decision') == answer, heard=got.get('heard'),
                      before=got.get('line_before'), after=got.get('line_after'))
            time.sleep(wait)
        self.shot('t4-04-six-answers')
        gone, seconds = self.close()
        self.note('the window closes without a question', gone, seconds=seconds)
        self.start(first)
        self.ready(first)
        self.shot('t4-05-opened-again')
        self.key(0x53, .5)
        self.note('it goes on at the next open case', self.answered(first, 7) and order[6] in self.rows(first), case=order[6])
        return first, order

    def cases(self):
        from twobyteasr.projects.studio_project import load_project
        from twobyteasr.subtitle_rules import listen_label_set
        found = listen_label_set.info(load_project(next((self.made / 'label-set').glob('*.2byteproj'))))
        if not found['practice']:
            raise SystemExit('this is the real label set: the walk only runs on a practice one')
        return found['cases']

    def export_and_reload(self, first, export_at, load_at):
        target = self.work / '匯出 標註.json'
        self.click(*export_at, 1.)
        self.confirm('t4-06-export-says-what')
        self.native(target)
        for _ in range(50):
            if target.exists():
                break
            time.sleep(.1)
        self.note('the export is a file', target.exists())
        gone, _s = self.close()
        second = self.copy('練習 第二份')
        self.start(second)
        self.ready(second)
        self.click(*load_at, 1.)
        self.native(target)
        self.confirm('t4-07-loaded')
        self.answered(second, 7)
        self.shot('t4-08-after-loading')
        exported = json.loads(target.read_text('utf-8'))
        again = self.labels(second)
        keep = ('case_id', 'word', 'decision', 'line_before', 'line_after', 'heard', 'made_at', 'made_by', 'corrected_text', 'practice')
        same = [[{k: r.get(k) for k in keep} for r in data['labels']] for data in (exported, again)]
        self.note('the second copy has the same answers', same[0] == same[1] and len(same[0]) == 7, count=len(same[1]))
        before = json.dumps(again['labels'], sort_keys=True)
        self.click(*load_at, 1.)
        self.native(target)
        self.confirm('t4-09-loaded-twice')
        time.sleep(1.5)
        self.note('loading it twice changes nothing', json.dumps(self.labels(second)['labels'], sort_keys=True) == before)
        gone, _s = self.close()
        self.note('the second copy closes', gone)


def inner(made, work, pictures, places):
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
    walk = Walk(made, work, pictures)
    code = 1
    try:
        first, _order = walk.run()
        if places:
            walk.export_and_reload(first, places[0], places[1])
        else:
            walk.close()
        code = 0 if all(row['ok'] for row in walk.notes) else 1
    except BaseException as exc:
        import traceback
        traceback.print_exc()
        walk.note('the walk ran to its end', False, error=repr(exc))
        for number, row in enumerate(w for w in windows(walk.user) if w['visible'] and w['title']):
            print(row, flush=True)
            try:
                walk.shot(f't4-stuck-{number}', row['hwnd'])
            except Exception:
                pass
    finally:
        # Only what this walk started: programs whose command line names its own work folder.
        import psutil
        for process in psutil.process_iter(['cmdline']):
            line = process.info['cmdline'] or []
            if '--listen-trial' in line and any(str(work) in part for part in line):
                for child in (*process.children(recursive=True), process):
                    try:
                        child.kill()
                    except psutil.Error:
                        pass
    (Path(work) / 'walk.json').write_text(json.dumps(walk.notes, ensure_ascii=False, indent=1), 'utf-8')
    return code


def main():
    if sys.argv[1] == '--inner':
        made, work, pictures, places = sys.argv[2:6]
        return inner(made, work, pictures, json.loads(places))
    made, work, pictures = (str(Path(value).resolve()) for value in sys.argv[1:4])
    places = json.loads(sys.argv[4]) if len(sys.argv) > 4 else None
    if Path(work).exists():
        raise SystemExit(f'{work} exists; give a new work folder')
    Path(work).mkdir(parents=True)
    from isolated_windows_desktop import run_on_desktop
    return run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--inner', made, work, pictures, json.dumps(places)],
                          cwd=str(ROOT), env=dict(os.environ), output=work, timeout=420)


if __name__ == '__main__':
    raise SystemExit(main())
