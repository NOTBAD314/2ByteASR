"""RC1 only. PyInstaller runs this before application imports and before spawn dispatch."""
import os
from pathlib import Path
import sys


def _start_portable():
    app = Path(sys.executable).resolve().parent
    data = app / "RC1-Data"
    # An opt-in acceptance session owns its directory. The same short-lived
    # profile is inherited by worker processes even if GUI flags are cleared.
    audit = os.environ.get("TWOBYTEASR_RC1_AUDIT_ROOT")
    if audit:
        test = Path(audit).resolve()
        if (not Path(audit).is_absolute() or "tmp" not in (s.lower() for s in test.parts)
                or not (test / ".rc1-verification").is_file()):
            raise RuntimeError("Unexpected RC1 verification directory")
        data = test
    else:
        os.environ.update(TWOBYTEASR_BUNNY_RESIDENT="1", TWOBYTEASR_LAUNCH_PICTURE="1")
        for key in ("TWOBYTEASR_ACCEPTANCE_DIR", "TWOBYTEASR_ACCEPTANCE_SCENARIO",
                    "TWOBYTEASR_ACCEPTANCE_PROFILE_DIR", "TWOBYTEASR_STARTUP_PROJECT",
                    "TWOBYTEASR_INVOKER_CWD", "TWOBYTEASR_CHILD_PROCESS_LOG"):
            os.environ.pop(key, None)
    for key in tuple(os.environ):
        if (key.startswith(("TWOBYTEASR_UPDATE_", "2BYTEASR_UPDATE_"))
                or key.startswith("2BYTEASR_") and key.endswith("_DIR")):
            os.environ.pop(key, None)
    for suffix in ("STARTUP_TRACE", "SEEK_CACHE_ROOT", "EXPORT_LOG_ROOT", "CACHE_STAGE_LOG",
                   "LAUNCH_MOTION_LOG", "INTERACTION_LATENCY_PATH", "NAVIGATION_TRACE_FILE",
                   "CHILD_PROCESS_LOG", "SETTINGS_PATH", "MODEL_ROOT", "PROFILE_ROOT",
                   "AUDIT_TOP_LEVELS", "AUDIT_TOP_LEVEL_PATH", "DEBUG_STUDIO", "UPGRADE_DATA_PROBE"):
        os.environ.pop("TWOBYTEASR_" + suffix, None)
    for key in ("HUGGINGFACE_HUB_TOKEN", "2BYTEASR_HF_TOKEN", "2BYTEASR_RUNTIME_ROOT", "2BYTEASR_MODEL_ROOT", "2BYTEASR_INSTALL_ROOT",
                "PYTHONPATH", "PYTHONHOME", "TWOBYTEASR_MPV", "TWOBYTEASR_MAIN_PYTHON",
                "TWOBYTEASR_MOSS_PYTHON", "TWOBYTEASR_DEVELOPER_RUNTIMES", "TUBAI_JOURNAL_MODE"):
        os.environ.pop(key, None)
    if data.resolve() != data:
        raise RuntimeError("RC1 data directory cannot be redirected")
    # Fail closed on a moved / read-only bundle. Never fall back to the
    # operator's profile or use a public temp directory for persistent data.
    data.mkdir(parents=True, exist_ok=True)
    for leaf in ("local", "roaming", "temp", "config", "qsettings", "profile", "models",
                 "hf-cache", "modelscope-cache", "torch-cache", "xdg-cache"):
        if (data / leaf).resolve() != data / leaf:
            raise RuntimeError("RC1 profile subdirectory cannot be redirected")
    os.environ.update(TWOBYTEASR_PORTABLE_RC1="1", TWOBYTEASR_TEST_ROOT=str(data),
                      TWOBYTEASR_DISABLE_UPDATE_CHECK="1", TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1",
                      TWOBYTEASR_MANAGED_RUNTIME_ONLY="1", TWOBYTEASR_KEEP_OFFICIAL_ALIGNER="1",
                      PYTHONDONTWRITEBYTECODE="1",
                      PYTHONNOUSERSITE="1", PIP_CACHE_DIR=str(data/"pip-cache"),
                      UV_CACHE_DIR=str(data/"uv-cache"), CUDA_CACHE_PATH=str(data/"cuda-cache"),
                      QT_SHADER_CACHE_DIR=str(data/"shader-cache"), MPLCONFIGDIR=str(data/"mpl"))
    # __init__ installs the same full isolation used by source QA, including
    # paths for external Python roles and the lazy QSettings override.
    from twobyteasr.test_isolation import isolation_root
    if isolation_root() != data or Path(os.environ["2BYTEASR_USER_DATA_ROOT"]) != data/"local":
        raise RuntimeError("RC1 data boundary not installed")


if getattr(sys, "frozen", False):
    _start_portable()
