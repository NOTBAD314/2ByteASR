"""Rebuild the local acceptance ledger from immutable measurement receipts."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import tempfile
from functools import lru_cache


GATES = {
    "edit_common_ms": 50, "edit_long_ms": 100, "play_gui_p95_ms": 16.7,
    "play_gui_p99_ms": 33.3, "mascot_overhead_pct": 10, "mascot_frame_ms": 20,
    "mascot_warm_frame_ms": 150, "mascot_cold_stall_ms": 100,
    "av_sync_ms": 20, "cold_start_ms": 4000, "warm_start_ms": 3000,
}
CHECKS = ("ime_translation", "p6_lock", "clip_skill_discovery", "native_stability",
          "short_edit_integrity", "stable_output", "mascot_motion", "main_window_visibility",
          "mascot_interaction_60fps", "pose_integrity",
          "resource_growth", "first_visible_layout", "dpi_sleep_resume",
          "data_integrity", "deferred_work_settled", "playback_2x_4x",
          "aac_continuity", "retired_output", "multitrack_speed_transitions",
          "external_drive", "installed_upgrade_rollback", "packaged_regression")

RETIRED = frozenset({"six_hour_endurance", "mascot_two_hours", "twenty_minute_integrated",
                     "mixed_edits_500", "mixed_edits_100", "mascot_fifteen_minutes",
                     "main_window_visibility_100"})
SAFETY_SOURCE = frozenset({"native_stability", "short_edit_integrity", "stable_output",
                           "data_integrity", "main_window_visibility"})
SAFETY_INSTALLED = frozenset({"installed_upgrade_rollback", "packaged_regression"})
SAFETY = SAFETY_SOURCE | SAFETY_INSTALLED | {"ime_translation", "p6_lock", "pose_integrity",
                                           "first_visible_layout", "deferred_work_settled", "retired_output"}

# Limit automatic reuse to dependency scopes we can actually defend. Other
# checks require the exact build. Frozen-package checks always require the
# actual artifact and performance requires an unchanged executable path.
REUSE_PATHS = {
    "p6_lock": ("twobyteasr/app", "twobyteasr/local_models", "twobyteasr/recognition",
                "twobyteasr/providers", "twobyteasr/storage", "tests", "quick_start.py",
                "subtitle_core.py", "moss_firered_pipeline.py", "dependencies.lock.json",
                "requirements-main.lock", "assets", "packaging"),
    "clip_skill_discovery": ("twobyteasr", "tests", "quick_start.py", "assets",
                             "dependencies.lock.json", "requirements-main.lock"),
    "aac_continuity": ("twobyteasr/playback/rolling_audio_cache.py",
                       "twobyteasr/playback/cut_preview.py", "twobyteasr/playback/rolling_preview.py",
                       "twobyteasr/playback/rolling_preview_worker.py", "twobyteasr/playback/audio_graph.py",
                       "twobyteasr/playback/playback_plan.py", "twobyteasr/system/processes.py",
                       "twobyteasr/system/platform_media.py", "twobyteasr/runtime_paths.py",
                       "twobyteasr/projects", "twobyteasr/timeline", "assets", "dependencies.lock.json",
                       "requirements-main.lock"),
}
RUNTIME_PATHS = ("twobyteasr", "*.py", "*.bat", "requirements-*.lock", "packaging",
                 "launcher", "installer", "assets", "renderer", "lexicons",
                 "third_party", "dependencies.lock.json", "2byteasr_version.json")
EMPTY_PATCH = hashlib.sha256(b"").hexdigest()

MATRIX = {
    f"edit_{scope}_ms": {f"{size}/{action}/hot" for action in ("split", "delete", "undo", "redo")}
    for scope, size in (("common", "30m"), ("long", "6h"))
}
METRIC = {gate: "p95" for gate in GATES}
METRIC.update(play_gui_p99_ms="p99", mascot_cold_stall_ms="max")


def check_observations(gate, item):
    """Short, risk-based coverage for the corresponding product behavior."""
    if gate in RETIRED or item.get("error"):
        return False
    if gate == "short_edit_integrity":
        return (item.get("normal_exit") is True and item.get("save_reopen_checks", 0) >= 1
                and item.get("switches", 0) >= 1
                and {"split", "delete", "undo", "redo"} <= set(item.get("operations", ()))
                and {"start", "middle", "end", "dense"} <= set(item.get("positions", ())))
    if gate == "mascot_motion":
        return item.get("nonfinite") == 0 and {"pause_resume", "late_tick", "action_switch", "layer_order"} <= set(item.get("observations", ()))
    if gate == "main_window_visibility":
        return item.get("layout_stable") is True and {"startup", "hide_show", "restore"} <= set(item.get("observations", ()))
    return True


def stats(samples):
    if not samples or any(not math.isfinite(v) or v < 0 for v in samples):
        raise ValueError("Expected finite nonnegative measurements")
    ordered = sorted(samples)
    return {"n": len(samples), "max": ordered[-1], **{
        f"p{p}": ordered[math.ceil(len(ordered) * p / 100) - 1] for p in (50, 95, 99)}}


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as stream:
        json.dump(document, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def build(receipts, candidate, *, repo=None):
    gates = {k: {"status": "UNVERIFIED", "limit": v} for k, v in GATES.items()}
    gates.update({k: {"status": "UNVERIFIED"} for k in CHECKS})
    runs = []
    groups = {}
    repo = repo or Path(__file__).resolve().parents[1]

    @lru_cache(maxsize=None)
    def compatible(commit, paths):
        result = subprocess.run(["git", "-C", str(repo), "diff", "--quiet", commit, candidate, "--", *paths],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result.returncode == 0

    def evidence_scope(item):
        commit = item["commit"]
        patch = item.get("runtime_patch")
        build_info = item.get("diagnostic_build") or ()
        if isinstance(build_info, dict):
            build_info = (build_info,)
        if (len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit)
                or patch not in (None, EMPTY_PATCH)
                or any(row.get("dirty") for row in build_info if isinstance(row, dict))
                or item.get("acceptance_eligible") is False):
            return "historical"
        if commit == candidate:
            return "exact"
        gate = item["gate"]
        paths = RUNTIME_PATHS if gate in GATES and item.get("identity_confirmed") is True else REUSE_PATHS.get(gate)
        if paths and item.get("complete") and compatible(commit, paths):
            return "unchanged_dependencies"
        return "historical"

    for path in sorted(receipts.glob("*.json")):
        raw = path.read_bytes()
        item = json.loads(raw)
        original = Path(item["raw_file"])
        if not original.is_absolute():
            original = receipts / original
        if hashlib.sha256(original.read_bytes()).hexdigest() != item["raw_sha256"]:
            raise ValueError(f"Raw measurement no longer matches {path}")
        gate = item["gate"]
        if gate not in gates and gate not in RETIRED:
            raise ValueError(f"Unknown gate in {path}")
        scope = "retired" if gate in RETIRED else evidence_scope(item)
        result = {**item, "receipt": path.name, "sha256": hashlib.sha256(raw).hexdigest(), "candidate_scope": scope}
        runs.append(result)
        if gate in RETIRED:
            continue
        if gate not in GATES:
            if scope != "historical":
                gates[gate].setdefault("evidence", []).append(result["receipt"])
                if item.get("failure"):
                    gates[gate]["status"] = "FAIL"
                elif (item.get("complete") and item.get("satisfied") is True and item.get("default_features")
                      and check_observations(gate, item)
                      and gates[gate]["status"] != "FAIL"):
                    gates[gate]["status"] = "PASS"
                elif gate == "external_drive" and item.get("hardware_unavailable"):
                    gates[gate].update(status="HARDWARE_UNAVAILABLE", reason=item.get("scope_note"))
                elif item.get("blocked_reason") and gates[gate]["status"] == "UNVERIFIED":
                    gates[gate].update(status="BLOCKED", reason=item["blocked_reason"])
            continue
        if item["metric"] != METRIC[gate]:
            raise ValueError(f"Unexpected measurement for {gate}")
        samples = item["samples"]
        result["statistics"] = stats(samples) if samples else None
        comparison_scope = json.dumps({k: item.get(k) for k in (
            "host", "dpi", "project", "media", "position_ms", "rate", "cache", "mascot",
            "diagnostic", "definition", "build_kind", "contention", "runtime_patch",
            "identity_confirmed", "acceptance_eligible")}, sort_keys=True, ensure_ascii=False)
        key = (gate, item["commit"], item["conditions"], item["metric"], comparison_scope, scope)
        groups.setdefault(key, []).append(item)
    comparisons = []
    for (gate, commit, conditions, metric, scope, candidate_scope), items in groups.items():
        values = [v for i in items for v in i["samples"]]
        summary = stats(values) if values else None
        sessions = len({item["session"] for item in items})
        eligible = all(i.get("acceptance_eligible",True) for i in items)
        sufficient = (eligible and summary and sessions >= (3 if gate in {"cold_start_ms","warm_start_ms"} else 1) and
                      (not gate.startswith("edit_") or summary["n"] >= 3)
                      and all(i.get("complete") and i.get("default_features") for i in items))
        status = "UNVERIFIED"
        if eligible and (any(i.get("failure") for i in items) or summary and summary[metric] > GATES[gate]):
            status = "FAIL"
        elif sufficient:
            status = "PASS"
        comparisons.append(dict(gate=gate, commit=commit, conditions=conditions, metric=metric, scope=scope,
                                sessions=sessions, sufficient=bool(sufficient), statistics=summary, status=status,
                                candidate_scope=candidate_scope,
                                gap=(summary[metric]-GATES[gate]) if summary else None))
        # A single passing location cannot certify the complete required matrix.
        if candidate_scope != "historical" and status == "FAIL" and conditions in MATRIX.get(gate, {"default"}):
            gates[gate]["status"] = "FAIL"
    for gate in GATES:
        current = [row for row in comparisons if row["gate"] == gate and row["candidate_scope"] != "historical"]
        required = MATRIX.get(gate, {"default"})
        gates[gate]["required_conditions"] = sorted(required)
        if (current and gates[gate]["status"] != "FAIL" and
                required <= {row["conditions"] for row in current if row["status"] == "PASS"}):
            gates[gate]["status"] = "PASS"
    for row in comparisons:
        comparable = [r for r in comparisons if r["gate"] == row["gate"]
                      and r["conditions"] == row["conditions"] and r["scope"] == row["scope"]
                      and r["sufficient"]]
        best = min(comparable, key=lambda r: r["statistics"][r["metric"]], default=None)
        row["best_reliable"] = {"commit": best["commit"], "value": best["statistics"][best["metric"]]} if best else None
    for gate, result in gates.items():
        result["category"] = "B" if gate in GATES else "A" if gate in SAFETY else "C"
    def passes(required):
        return all(gates[k]["status"] == "PASS" for k in required)

    return {"candidate": candidate, "host": platform.node(), "platform": platform.platform(),
            "quantiles": "nearest rank, all observations", "gates": gates,
            "series": comparisons, "runs": runs,
            "retired_checks": sorted(RETIRED),
            "isolated_candidate_eligible": passes(SAFETY_SOURCE),
            "daily_eligible": passes(SAFETY_SOURCE | SAFETY_INSTALLED),
            "release_eligible": passes(SAFETY | set(GATES))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", required=True)
    args = parser.parse_args()
    write_json(args.output, build(args.receipts, args.candidate))
