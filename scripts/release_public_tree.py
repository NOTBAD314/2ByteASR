# SPDX-License-Identifier: GPL-3.0-only
"""Build the public release commit from a frozen build snapshot.

The commit's parent is the curated public line (``origin/main``), never the
private development history.  Only program-source paths are updated from the
snapshot that was actually built; README, product docs, images and other
curated files of the public line are left as they are.  Large prebuilt inputs
(wheels, tools, renderer/node_modules) stay in the Source attachment, not Git.

    python -B scripts/release_public_tree.py --stage tmp/release-065/build-r1/source \
        --base origin/main --branch release/v0.6.5 --message "2ByteASR 0.6.5 [skip ci]"

Nothing is pushed.  The working tree and index are not touched (a temporary
index is used).  A scan report lists every added/changed blob checked for
credentials, private keys, personal paths and media.  ``--repo`` names the
clone that holds ``--base`` (the public clone) when this script runs from the
development checkout; ``--dry-run`` writes only the report: no objects enter
that repository and no commit or branch is made.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# docs/api-setup/: the in-app 「申请与设置 API」 guides are read at runtime (2026-10-13).
# assets/: both packaging specs install the folder whole, so a build from the public commit
# (macOS CI) needs all of it.  Until 1.3.2 only assets/onboarding/ and the icons were taken and
# 44 later files stayed out (brushes, the bunny's sound bank and atlases, model logos, the
# browser helper...); the Mac Studio then stopped while building its paint card (2026-12-19).
# puppet/: the GPL source of the separately downloaded puppet core pack; tests/ builds and runs it (2026-12-10).
# native/twobyte_engine/: the Rust source of the 3D engine module inside the installer (2026-12-12, 1.3.0).
# rust-document/, rust-render/, rust-subtitles/ and native/: the Rust source of the 2.0 programs (2027-01-01).
SCOPED_PREFIXES = ("rust-proxy/", "rust-timeline/", "rust-cut-plan/", "native/tb_playback/", "native/tb_timeline_canvas/",
                    "native/tb_caption_fx/", "native/tb_hwencode/", "native/tb_media_runtime/", "twobyteasr/", "scripts/", "packaging/", "installer/", "launcher/", "lexicons/",
                   "licenses/", ".github/workflows/", "docs/releases/", "docs/api-setup/", "renderer/", "tests/",
                   "assets/", "puppet/", "native/twobyte_engine/", "native/tubai_core/",
                   "native/subtitle_search/", "native/tb_tempo/", "rust-document/", "rust-render/", "rust-subtitles/")
# The build snapshot admits only vetted audio under assets/ (build_release.PUBLIC_DIAGNOSTIC_AUDIO);
# its .zip files are the bunny's own sound and atlas packs.
ASSET_MEDIA_SUFFIXES = {".wav", ".zip"}
# New non-Python test data needs a person's review first; these were reviewed.
# package_layering_baseline.json: module pairs test_package_layout.py reads, no task data.
TEST_INPUT_FILES = {"tests/package_layering_baseline.json"}
# Trees the build snapshot holds whole: a base file under one of them that the snapshot lacks
# was deleted from the source.  Licences are append-only, docs/releases/ keeps every
# release's notes and pictures, and puppet/ and root files are not in the snapshot.
SNAPSHOT_TREES = ("rust-proxy/", "rust-timeline/", "rust-cut-plan/", "native/tb_playback/", "native/tb_timeline_canvas/",
                    "native/tb_caption_fx/", "native/tb_hwencode/", "native/tb_media_runtime/", "twobyteasr/", "scripts/", "packaging/", "installer/", "launcher/", "lexicons/", "renderer/",
                  ".github/workflows/", "docs/api-setup/", "tests/", "assets/", "native/twobyte_engine/", "native/tubai_core/",
                  "native/subtitle_search/", "native/tb_tempo/", "rust-document/", "rust-render/", "rust-subtitles/")
ROOT_FILES = {"LICENSE", "THIRD_PARTY_NOTICES.md", "PROJECT_LICENSE.md", "SOURCE_DELIVERY.md",
              "BUILD_FROM_SOURCE.md", "CHANGELOG.md", "CONTRIBUTING.md", "UPDATING.md", "RELEASING.md",
              "2byteasr_version.json", "dependencies.lock.json", "game_profiles.json", "glossary.txt",
              "requirements-main.txt"}
EXCLUDED_PREFIXES = ("native/tubai_core/target/", "native/tubai_core/artifacts/", "native/twobyte_engine/artifacts/",
                     "native/subtitle_search/artifacts/", "native/subtitle_search/target/", "native/tb_tempo/artifacts/",
                     "rust-document/target/", "rust-render/target/", "rust-subtitles/target/",
                     "renderer/node_modules/", "renderer/public/", "renderer/prebuilt-export/",
                     "renderer/tmp/", "wheels/", "tools/", "tests/data/")
MEDIA_SUFFIXES = {".wav", ".mp3", ".mp4", ".flv", ".mov", ".mkv", ".m4a", ".aac", ".log", ".2byteproj",
                  ".2byteasr", ".safetensors", ".ckpt", ".pt", ".pth", ".exe", ".dll", ".pyd", ".zip", ".whl"}
PATTERNS = {
    "credential": re.compile(rb"\b(?:sk-[A-Za-z0-9_-]{32,}|hf_[A-Za-z0-9]{30,}|gh[pousr]_[A-Za-z0-9]{32,}"
                             rb"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abp]-[A-Za-z0-9-]{20,})"),
    "private_key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    "signing_key_record": re.compile(rb'"dpapi"\s*:\s*"[A-Za-z0-9+/=]{40,}'),
    "developer_home": re.compile(rb"(?i)[a-z]:[\\/]+users[\\/]+12[\\/]"),
    "email": re.compile(rb"[A-Za-z0-9._%+-]+@(?:gmail|qq|163|126|outlook|hotmail|foxmail)\.com"),
}


# Findings a person has looked at; anything else blocks the commit.
REVIEWED = {
    ("tests/test_export_target_audit.py", "developer_home"):
        "synthetic test path containing the local Windows account name; no personal data",
    ("website/review-20261009/plan.html", "developer_home"):
        "internal website plan naming the local account path; only reachable in the private --full provenance commit",
    ("native/subtitle_search/crates/ss-core/data/NOTICE.md", "email"):
        "address of an upstream author inside the notice of the pinyin data",
    ("tests/test_recording_number_boundaries.py", "email"):
        "made-up number in a sentence about where numbers end; nobody's address",
}


REPO = ROOT


def git(*args, env=None, input_bytes=None) -> str:
    result = subprocess.run(["git", *args], cwd=REPO, env=env, input=input_bytes, capture_output=True, check=True)
    return result.stdout.decode("utf-8", errors="replace").strip()


PUBLIC_BASE_FILES: set[str] = set()


def in_scope(rel: str) -> bool:
    if rel in TEST_INPUT_FILES:
        return True
    suffix = Path(rel).suffix.lower()
    if rel.startswith(EXCLUDED_PREFIXES):
        return False
    if suffix in MEDIA_SUFFIXES and not (rel.startswith("assets/") and suffix in ASSET_MEDIA_SUFFIXES):
        return False
    if "/" not in rel:
        return rel in ROOT_FILES or (rel.endswith(".py") and not rel.startswith("tmp_"))
    if rel.startswith("tests/") and not (rel.endswith(".py") or rel in PUBLIC_BASE_FILES):
        return False  # new test data (possibly from real tasks) needs its own review before publication
    return rel.startswith(SCOPED_PREFIXES)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--branch")
    parser.add_argument("--message")
    parser.add_argument("--extra", nargs="*", default=[], help="Repository files to add after the build (docs/releases)")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=ROOT, help="Clone that holds --base (default: this checkout)")
    parser.add_argument("--dry-run", action="store_true", help="Report only: no objects, commit or branch")
    parser.add_argument("--full", action="store_true",
                        help="Private provenance commit: every non-ignored snapshot file (base usually HEAD); never push")
    args = parser.parse_args()
    if not args.dry_run and not (args.branch and args.message):
        parser.error("--branch and --message are required unless --dry-run")
    global REPO
    REPO = args.repo.resolve()
    stage = args.stage.resolve()
    base = git("rev-parse", args.base)
    if not args.dry_run and git("branch", "--list", args.branch):
        raise SystemExit(f"Local branch {args.branch} exists; choose a new name")
    base_files = set(git("ls-tree", "-r", "--name-only", base).splitlines())
    PUBLIC_BASE_FILES.update(base_files)
    stage_files = {p.relative_to(stage).as_posix(): p for p in stage.rglob("*")
                   if p.is_file() and ".git" not in p.relative_to(stage).parts and "__pycache__" not in p.parts}
    for extra in args.extra:
        stage_files[Path(extra).as_posix()] = ROOT / extra
    scope = in_scope
    # Every file of the build's runtime source fingerprint belongs to the release
    # commit, even outside the usual public prefixes (theme/design JSON, notes).
    paths_file = stage.parent / "evidence" / "source-paths.z"
    runtime_paths = {p for p in paths_file.read_bytes().decode("utf-8").split("\0") if p}         if paths_file.is_file() else set()
    if runtime_paths:
        scope = lambda rel, _base=in_scope: _base(rel) or rel in runtime_paths  # noqa: E731
    if args.full:
        listed = "".join(rel + "\n" for rel in sorted(stage_files))
        result = subprocess.run(["git", "check-ignore", "--stdin"], cwd=ROOT, input=listed.encode("utf-8"),
                                capture_output=True)
        ignored = set(result.stdout.decode("utf-8", "replace").splitlines())

        def scope(rel: str) -> bool:
            if rel.startswith(EXCLUDED_PREFIXES) or rel in ignored:
                return False
            return Path(rel).suffix.lower() not in MEDIA_SUFFIXES or rel in base_files
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(folder) / "index"))
        if args.dry_run:
            # New blobs and the tree go to a throwaway object store; the repository is only read.
            objects = REPO / git("rev-parse", "--git-path", "objects")
            (Path(folder) / "objects").mkdir()
            env.update(GIT_OBJECT_DIRECTORY=str(Path(folder) / "objects"),
                       GIT_ALTERNATE_OBJECT_DIRECTORIES=str(objects.resolve()))
        git("read-tree", base, env=env)
        changed, added, removed, findings, reviewed = [], [], [], [], []
        for rel, source in sorted(stage_files.items()):
            if not scope(rel):
                continue
            # Exact bytes: the development checkout's .gitattributes must not normalize
            # line endings (the public line stores files unconverted, `* -text`), or a
            # checkout of the release commit no longer reproduces the build fingerprint.
            blob = git("hash-object", "-w", "--no-filters", str(source), env=env)
            current = git("ls-files", "-s", "--", rel, env=env)
            if current and current.split()[1] == blob:
                continue
            data = source.read_bytes()
            for name, pattern in PATTERNS.items():
                if pattern.search(data):
                    item = {"path": rel, "category": name}
                    reason = REVIEWED.get((rel, name)) or (
                        "third-party author address inside an upstream licence/notice"
                        if name == "email" and rel.startswith("licenses/") else None)
                    (reviewed if reason else findings).append({**item, "reviewed": reason} if reason else item)
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}", env=env)
            (changed if current else added).append(rel)
        # Only the snapshot says what the source still has.  Asking whether the file existed
        # beside this script removed nothing when it ran in the public clone, where the base
        # is checked out (1.3.2 still had tests/test_tutorial_path.py, deleted 2026-11-27).
        carried = tuple(prefix for prefix in SNAPSHOT_TREES if any(rel.startswith(prefix) for rel in stage_files))
        for rel in sorted(base_files):
            # Licence/notice material is append-only on the public line.
            if not scope(rel) or rel in stage_files or rel.startswith("licenses/"):
                continue
            if (not (ROOT / rel).exists()) if args.full else rel.startswith(carried):
                git("update-index", "--force-remove", "--", rel, env=env)
                removed.append(rel)
        tree = git("write-tree", env=env)
    report = {"base": base, "tree": tree, "added": added, "changed": changed, "removed": removed,
              "findings": findings, "reviewed_findings": reviewed, "scope": {"prefixes": SCOPED_PREFIXES, "root_files": sorted(ROOT_FILES),
                                              "excluded": EXCLUDED_PREFIXES}}
    if findings or args.dry_run:
        args.report.write_text(json.dumps({**report, "dry_run": args.dry_run}, ensure_ascii=False, indent=1), "utf-8")
    if findings:
        raise SystemExit(f"Scan findings in {len(findings)} files; see {args.report}. No commit created.")
    if args.dry_run:
        print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items() if k != "scope"}))
        return
    commit = git("commit-tree", tree, "-p", base, "-m", args.message)
    git("branch", args.branch, commit)
    report["commit"] = commit
    report["branch"] = args.branch
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items() if k != "scope"}))


if __name__ == "__main__":
    main()
