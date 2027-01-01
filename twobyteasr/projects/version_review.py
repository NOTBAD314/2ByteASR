"""Carry verified issue decisions across a version restore's new project ID."""
from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import replace


def rebind_decisions(data, source, cue_id=None, *, base_id):
    """Rekey only decisions that still apply to the merged content.

    The selected cue takes its decisions from the chosen version, never the
    newer base. Whole-cue marks are already merged by the version restorer.
    Unmatched historical entries remain intact under their original keys.
    """
    from ..subtitle_rules.current_issues import DECISIONS, current_issue_view, digest
    from ..subtitle_rules.studio_review import store_review_risks
    from .studio_project import SubtitleProject

    state = data.get("studio_state", {})
    base = state.get(DECISIONS, {})
    selected = source.get("studio_state", {}).get(DECISIONS, {})
    if not base_id or not data.get("project_id") or data["project_id"] == base_id:
        return
    if not isinstance(base, dict) or not isinstance(selected, dict):
        return
    if not any(isinstance(key, str) and ":" not in key for bank in (base, selected) for key in bank):
        return

    # Run local QC once. Both views use identical rule inputs and order, with
    # decisions removed so that an old choice cannot suppress a new finding.
    fork = SubtitleProject.from_dict(data)
    fork.studio_state.pop(DECISIONS, None)
    store_review_risks(fork)
    original = copy(fork)
    original.project_id = base_id
    original.studio_state = dict(fork.studio_state)
    old = current_issue_view(original).records
    new = current_issue_view(fork).records
    additions = {}
    no_evidence = digest([])
    for before, after in zip(old, new):
        if before.issue_id == after.issue_id or replace(before, issue_id=after.issue_id) != after:
            continue
        members = before.cue_ids or (before.cue_id,)
        if cue_id is not None and cue_id in members:
            # A single caption cannot grant approval for a whole group.
            if len(members) != 1 or source.get("project_id") != base_id:
                continue
            bank = selected
        else:
            bank = base
        decision = bank.get(before.issue_id)
        if not isinstance(decision, dict) or decision.get("status") not in ("ignored", "resolved"):
            continue
        if decision.get("input_version") != after.input_version:
            continue
        evidence = decision.get("evidence_version")
        if evidence != after.evidence_version and not (
                "evidence_version" not in decision and after.evidence_version in ("", no_evidence)):
            continue
        if after.issue_id not in base:
            additions[after.issue_id] = deepcopy(decision)
    if additions:
        data["studio_state"] = {**state, DECISIONS: {**base, **additions}}
