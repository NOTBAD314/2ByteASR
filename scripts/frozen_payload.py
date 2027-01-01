"""Windows onedir policy. Keep the source attachment and its fingerprint intact."""
from __future__ import annotations


# Playback diagnostics load their collector by path and generate media through
# verify_visible_playback. The other scripts are dependencies of in-app audits.
_RUNTIME_CHECKS = {
    "verify_playback_cadence.py", "verify_visible_playback.py",
    "verify_subtitle_tasks_headed.py", "verify_chinese_complete_expression.py",
    "verify_handoff_ai_replay.py", "verify_review_reliability.py",
    "verify_cli_diagnostics_runtime.py",
}

# External Python helpers cannot import the executable's PYZ. Some audits also
# inspect their own source. Retain their loose copies even when compiled.
_LOOSE_AUDITS = {
    "blank_project_audit.py", "library_lifecycle_audit.py", "library_performance_audit.py",
    "proofread_audio_lexicon_batch_audit.py", "studio_acceptance_audit.py",
    "studio_interaction_audit.py", "studio_performance_audit.py",
    "studio_performance_profile_audit.py", "studio_surface_audit.py",
    "subtitle_rescue_audit.py", "visible_playback_audit.py",
}


def build_only(relative: str) -> bool:
    """Development drivers remain in the verified build inputs, outside onedir."""
    path = relative.replace("\\", "/")
    if path.startswith(("scripts/readme_showcase/", "scripts/performance_lab/")):
        return True
    parent, _, name = path.rpartition("/")
    return (parent == "scripts" and name.endswith(".py") and name not in _RUNTIME_CHECKS
            and name.startswith(("verify_", "benchmark_", "measure_", "profile_")))


def omit_data(relative: str, compiled: set[str]) -> bool:
    """Filter DATA only, after pinning. Never infer PYZ membership from a filename."""
    path = relative.replace("\\", "/")
    if path.startswith("renderer/node_modules/"):
        # Only the pinned Windows renderer's development artifacts. Keep JS,
        # native bindings, fonts, licenses and the prebuilt bundle untouched.
        return (path.endswith((".js.map", ".cjs.map", ".mjs.map", ".d.ts.map", ".d.cts.map",
                               ".d.mts.map", ".d.ts", ".d.mts", ".d.cts"))
                or path.startswith(("renderer/node_modules/minimist/test/",
                                    "renderer/node_modules/events/tests/",
                                    "renderer/node_modules/fast-uri/test/",
                                    "renderer/node_modules/gensync/test/",
                                    "renderer/node_modules/json-schema-traverse/spec/fixtures/"))
                or (path.startswith("renderer/node_modules/zod/src/") and "/tests/" in path
                    and path.endswith(".ts")))
    if path.startswith("twobyteasr/acceptance/") and path.endswith("_audit.py"):
        return (path.rsplit("/", 1)[1] not in _LOOSE_AUDITS
                and path[:-3].replace("/", ".") in compiled)
    return build_only(path)
