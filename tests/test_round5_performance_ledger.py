import hashlib
import json

from scripts import round5_performance_ledger as ledger


def test_short_sample_checks_actual_edit_and_display_coverage():
    run = dict(normal_exit=True, save_reopen_checks=1, switches=1,
               operations=["split", "delete", "undo", "redo"],
               positions=["start", "middle", "end", "dense"])
    assert ledger.check_observations("short_edit_integrity", run)
    assert not ledger.check_observations("short_edit_integrity", dict(run, positions=["start"]))
    for retired in ledger.RETIRED:
        assert not ledger.check_observations(retired, dict(run, wall_seconds=21600))


def test_scoped_evidence_and_release_gate_independence(tmp_path, monkeypatch):
    candidate, old = "a" * 40, "b" * 40
    raw = tmp_path / "raw"
    raw.write_bytes(b"test observation")
    run = ledger.subprocess.run
    monkeypatch.setattr(ledger.subprocess, "run", lambda command, **opts:
                        type("Result", (), {"returncode": 0})() if command[0] == "git" else run(command, **opts))

    def receipt(gate, commit=candidate, **fields):
        data = dict(gate=gate, commit=commit, session=gate, conditions="default",
                    complete=True, satisfied=True, default_features=True,
                    raw_file=raw.name, raw_sha256=hashlib.sha256(raw.read_bytes()).hexdigest())
        (tmp_path / (gate + ".json")).write_text(json.dumps(data | fields))

    for gate in ledger.SAFETY_SOURCE:
        receipt(gate, normal_exit=True, save_reopen_checks=1, switches=1, layout_stable=True,
                positions=["start", "middle", "end", "dense"], operations=["split", "delete", "undo", "redo"],
                observations=["startup", "hide_show", "restore"])
    receipt("external_drive", hardware_unavailable=True, satisfied=False)
    receipt("p6_lock", old)
    receipt("clip_skill_discovery", old, runtime_patch="uncommitted")
    receipt("six_hour_endurance")
    result = ledger.build(tmp_path, candidate)
    assert result["gates"]["p6_lock"]["status"] == "PASS"
    assert result["gates"]["clip_skill_discovery"]["status"] == "UNVERIFIED"
    assert result["gates"]["external_drive"]["status"] == "HARDWARE_UNAVAILABLE"
    assert "six_hour_endurance" not in result["gates"]
    assert result["isolated_candidate_eligible"] and not result["daily_eligible"]
    for gate in ledger.SAFETY_INSTALLED:
        receipt(gate)
    assert ledger.build(tmp_path, candidate)["daily_eligible"]
    assert not ledger.build(tmp_path, candidate)["release_eligible"]
