"""把一個行程（與它的子行程）實際執行到的函式寫到 HRM_COV_OUT。

每秒寫一次，測試卡住或當掉時仍留下已經看到的部分。Qt 自己建立的 C++ 執行緒不會被 Python 追蹤到。
"""
import os
import sys

_out = os.environ.get('HRM_COV_OUT')
if _out:
    import atexit
    import threading

    _seen = set()
    _root = os.path.abspath(os.environ['HRM_COV_ROOT']).replace('\\', '/') + '/'
    _places = {}
    _open, _replace, _isfile, _pid = open, os.replace, os.path.isfile, os.getpid      # 測試可能會換掉它們
    _add = _seen.add

    def _trace(frame, event, arg):
        _add(frame.f_code)
        return None

    def _place(name):
        """倉庫內的相對路徑；標準函式庫、套件與沒有檔案的程式碼都回傳空字串。"""
        if name not in _places:
            full = os.path.abspath(os.path.join(_root, name)).replace('\\', '/')
            _places[name] = full[len(_root):] if full.startswith(_root) and name[:1] != '<' and _isfile(full) else ''
        return _places[name]

    def _write():
        rows = set()
        for code in list(_seen):
            name = _place(code.co_filename)
            if name:
                rows.add(f'{name}\t{code.co_firstlineno}\t{code.co_name}')
        if rows:
            target = os.path.join(_out, f'{_pid()}.tsv')
            try:
                with _open(target + '.part', 'w') as handle:
                    handle.write('\n'.join(sorted(rows)))
                _replace(target + '.part', target)
            except OSError:
                pass

    def _keep(done):
        sys.settrace(None)
        while not done.wait(1):
            try:
                _write()
            except RuntimeError:       # 另一個執行緒正好加了一筆，下一輪再寫
                pass

    def _finish():
        sys.settrace(None)
        _done.set()
        _write()

    _done = threading.Event()
    threading.Thread(target=_keep, args=(_done,), daemon=True).start()
    atexit.register(_finish)
    threading.settrace(_trace)
    sys.settrace(_trace)
