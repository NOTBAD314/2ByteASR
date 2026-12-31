import os
if os.environ.get("TWOBYTE_UNIFIED_HOME") or os.environ.get("TWOBYTEASR_RC1_AUDIT_ROOT"):
    try:
        import sys
        from pathlib import Path
        app = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(app))
        from scripts.studio_daily_entry import install_worker
        install_worker(app)
    except BaseException:
        os._exit(79)
