"""Source-only shortcut target for the full Studio with a private Rust profile."""
import os
import runpy
import sys


def main():
    from unified_sandbox import ROOT, TREE, TRIAL, install

    home=install(TRIAL / 'desktop')
    worker = TRIAL.parent / "twobyte-document.exe"
    if not worker.is_file():
        raise FileNotFoundError(f"找不到 Rust 工程核心：{worker}")
    os.environ.update(TWOBYTE_DOCUMENT_EXE=str(worker),
                      TWOBYTEASR_MPV=str(ROOT / 'tools/mpv/mpv.exe'),
                      TWOBYTEASR_GPU_ENGINE=str(TRIAL.parent/'twobyte_gpu.cp310-win_amd64.pyd'),
                      TWOBYTE_UNIFIED_STUDIO="1",
                      TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1")
    from twobyteasr.studio.unified_open import editable_copy
    marker=home/'seed.txt'
    if len(sys.argv) == 1 and not marker.exists():
        project=editable_copy(ROOT / "artifacts/rust-document-stage4/S6-未編輯遷移副本.2byteproj",
                              register=True)
        marker.write_text(str(project),encoding='utf8')
    sys.argv[0]=str(TREE/'quick_start.py')
    runpy.run_path(str(TREE / "quick_start.py"), run_name="__main__")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if sys.platform == "win32" and sys.stderr is None:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc), "Rust Studio 试用启动失败", 0x10)
        raise
