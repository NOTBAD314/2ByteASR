"""Fixed entry for the daily audit's isolated Python workers.

-I ignores PYTHONPATH, so it cannot load the profile's sitecustomize.
Only the shipped, hash-checked worker corresponding to the requested name may run.
"""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys


NAMES = frozenset("""asr_api_worker canary_asr_worker cohere_asr_worker firered_aed_worker
firered_llm_worker firered_vad_worker glm_asr_worker mfa_aligner_worker moss_worker
qwen_aligner_worker qwen_asr_worker sensevoice_worker speaker_embed_worker
register_host_voiceprint extract_target_speaker environment_probe""".split())


def worker_source(stage, name):
    # The spec places this single package file next to the executable.
    if name not in NAMES:
        raise ValueError("Unregistered audit worker")
    root = stage / "twobyteasr" if name == "environment_probe" else stage
    path = root / (name + ".py")
    if path.resolve() != path or not path.is_file():
        raise ValueError("Missing or redirected worker source")
    return path


def target(app, path, info):
    if (not path.is_absolute() or path.parent not in (app, app / "workers")
            or (path.stem == "environment_probe" and path.parent != app)
            or path.suffix != ".py" or path.stem not in NAMES or path.resolve() != path):
        raise ValueError("Unregistered audit worker")
    if hashlib.sha256(path.read_bytes()).hexdigest() != info["studio_core"].get(path.name):
        raise ValueError("Wrong worker identity")
    return path


def main():
    app = Path(__file__).resolve().parents[1]
    if not sys.flags.isolated or not os.environ.get("TWOBYTEASR_RC1_AUDIT_ROOT"):
        raise RuntimeError("Private audit only")
    sys.dont_write_bytecode = True
    info = json.loads((app / "2byteasr_build.json").read_bytes())
    script = target(app, Path(sys.argv[1]), info)
    # A 3.12 role must not see the GUI's 3.10 extensions, even while
    # importing the guard. Resolve just its two packages from the bundle.
    from importlib.machinery import PathFinder

    class AuditPackages:
        @staticmethod
        def find_spec(fullname, path=None, target=None):
            if fullname in ("scripts", "twobyteasr"):
                return PathFinder.find_spec(fullname, [str(app)])

    sys.meta_path.insert(0, AuditPackages)
    from scripts.studio_daily_entry import install_worker
    install_worker(app, isolated_role=True)
    sys.argv.pop(0)
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
