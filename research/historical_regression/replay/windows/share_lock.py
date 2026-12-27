"""主機重播：另一個程式正抓著目標檔時，各種存檔能不能等一下再成功（WinError 5 / 32）。

    python share_lock.py --source C:\\path\\to\\2ByteASR [--hold 150]

以真正的 CreateFileW 獨占開啟目標檔，再呼叫產品的寫入函式。只寫入暫存資料夾，不碰使用者資料。
"""
import argparse
import ctypes
import importlib
import os
import sys
import tempfile
import threading
import time
from pathlib import Path


def hold(path, seconds, ready):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)      # GENERIC_READ, 不分享, OPEN_EXISTING
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    ready.set()
    time.sleep(seconds)
    kernel.CloseHandle(ctypes.c_void_p(handle))


def attempt(name, target, write, seconds):
    target.write_text("old", "utf8")
    ready = threading.Event()
    holder = threading.Thread(target=hold, args=(target, seconds, ready), daemon=True)
    holder.start()
    ready.wait(5)
    try:
        write(target)
        outcome = "通過" if target.read_text("utf8") != "old" else "失敗：沒有寫入"
    except OSError as error:
        outcome = f"失敗：{type(error).__name__} winerror={getattr(error, 'winerror', None)}"
    holder.join()
    print(f"{outcome:<44} {name}")
    return outcome == "通過"


def main():
    if os.name != "nt":
        raise SystemExit("這個腳本需要 Windows；其他系統請用 cases/case_shared_file_writes.py")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True)
    parser.add_argument("--hold", type=int, default=150, help="抓住檔案的毫秒數")
    args = parser.parse_args()
    folder = Path(tempfile.mkdtemp(prefix="hrm-share-"))
    os.environ.update(LOCALAPPDATA=str(folder / "local"), APPDATA=str(folder / "roaming"))
    sys.path.insert(0, args.source)
    get = lambda module, name: getattr(importlib.import_module(module), name)
    jobs = [
        ("共用寫入（對照組，應通過）", "a.txt", lambda p: get("twobyteasr.storage.atomic_files", "write_text_atomic")(p, "new")),
        ("匯出字幕", "a.srt", lambda p: get("twobyteasr.exports.studio_subtitle_export", "_atomic_text_write")(p, "new")),
        ("詞庫學習紀錄", "learned.json", lambda p: get("twobyteasr.glossary.glossary_learning", "_atomic_write")(p, {"a": 1})),
        ("知識庫", "a.md", lambda p: get("twobyteasr.glossary.knowledge_base", "_atomic_write")(p, "new")),
        ("辨識歷史索引", "index.json", lambda p: get("twobyteasr.recognition.recognition_history", "RecognitionHistoryIndex").write(p, {"entries": {}})),
        ("Qwen 辨識結果", "answer.json", lambda p: get("qwen_asr_worker", "_atomic_write")(p, {"segments": []})),
        ("Qwen 對齊結果", "aligned.json", lambda p: get("qwen_aligner_worker", "_atomic_write")(p, {"segments": []})),
    ]
    good = [attempt(name, folder / file, write, args.hold / 1000) for name, file, write in jobs]
    raise SystemExit(0 if all(good) else 1)


if __name__ == "__main__":
    main()
