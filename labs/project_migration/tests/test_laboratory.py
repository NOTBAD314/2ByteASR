"""Can the laboratory be believed? Every check here breaks something on purpose, or holds one part against another."""
import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from pmlab import digest, faults, generate, matrix, own_copy, repro, runner, sources, stages, strategy
from pmlab.sources import LAB, Source

NEWEST = matrix.NEWEST


@pytest.fixture(scope="module")
def bench():
    import shutil
    table = matrix.Bench()
    yield table
    shutil.rmtree(table.folder, ignore_errors=True)


# --------------------------------------------------------------------------------- the comparison sees everything

def _whole():
    """One project with something in every part: several cases laid over each other."""
    whole = generate.ai_records()
    for case in (generate.animation, generate.new_effects, generate.tracks, generate.old_history, generate.glossary,
                 generate.styles):
        part = case()
        more = {row["id"]: row for row in part["cues"]}         # captions with groups, transforms, their own look
        whole["cues"] = [dict(more.pop(row["id"], {}), **row) for row in whole["cues"]] + list(more.values())
        whole.setdefault("edit_history", []).extend(part.get("edit_history") or ())
        for key in ("studio_state", "generation_metadata"):
            whole[key].update(part[key])
        for key in ("video_tracks", "audio_tracks", "av_track_groups", "media_pool", "glossary_ids", "styles"):
            if part.get(key):
                whole[key] = part[key]
    whole["generation_metadata"]["translations"] = {"cue-0000": "譯文", "cue-0001": "第二句譯文"}
    return json.loads(json.dumps(whole))


def _leaves(value, path=()):
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _leaves(item, (*path, key))
    elif isinstance(value, list) and value:
        for at, item in enumerate(value):
            yield from _leaves(item, (*path, at))
    else:
        yield path, value


def _set(payload, path, value):
    for part in path[:-1]:
        payload = payload[part]
    payload[path[-1]] = value


def test_every_single_value_is_watched():
    """Each value of a full project changed alone, by as little as its type allows: one difference has to be left open."""
    whole = _whole()
    first, missed, seen = digest.flatten(whole), [], 0
    for path, value in list(_leaves(whole)):
        if path == ("updated_at",):
            continue
        other = (not value if isinstance(value, bool) else value + 1 if isinstance(value, int) else
                 value * (1 + 2 ** -50) + 2 ** -60 if isinstance(value, float) else value + "\u200b" if isinstance(value, str)
                 else "不再是空的")
        changed = copy.deepcopy(whole)
        _set(changed, path, other)
        rows, _ = digest.explain(digest.compare(first, digest.flatten(changed)), matrix.ADDED)
        seen += 1
        if not rows:
            missed.append(path)
    assert seen > 400 and not missed


def test_every_single_value_is_missed_when_it_is_gone():
    whole = _whole()
    first, missed = digest.flatten(whole), []
    for path, value in list(_leaves(whole)):
        if path == ("updated_at",) or digest.empty(value):
            continue
        changed = copy.deepcopy(whole)
        owner = changed
        for part in path[:-1]:
            owner = owner[part]
        del owner[path[-1]]
        rows, _ = digest.explain(digest.compare(first, digest.flatten(changed)), matrix.ADDED)
        if not digest.losses(rows):
            missed.append(path)
    assert not missed


def test_no_rule_explains_the_loss_of_something_the_edits_did_not_touch():
    whole = _whole()
    whole["cues"] += [dict(whole["cues"][0], id="cue-0005", text="不該有人碰的一句")]
    whole["generation_metadata"]["translations"]["cue-0005"] = "不該有人碰的譯文"
    for change in (lambda p: p["cues"][-1].update(text="別的"), lambda p: p["cues"][-1].update(end_ms=1),
                   lambda p: p["generation_metadata"]["translations"].update({"cue-0005": "別的"}),
                   lambda p: p["speakers"][1].update(name="別人"), lambda p: p["cues"].pop()):
        after = copy.deepcopy(whole)
        change(after)
        assert matrix.judge(whole, after, matrix.EDIT_RECORDS)["outcome"] == "遺失或改變"


# ------------------------------------------------------------------------- a version that really loses something

def _faults():
    spec = importlib.util.spec_from_file_location("saboteur_names", Path(__file__).with_name("saboteur.py"))
    text = Path(spec.origin).read_text(encoding="utf-8")
    return [line.split("(")[0][5:] for line in text.splitlines() if line.startswith("def _")]


def test_every_sabotaged_version_is_caught(bench):
    names = _faults()
    assert len(names) == 14
    cases = ("tracks", "ai_records", "old_history", "bilingual")
    bench.make((NEWEST,), cases)
    root = sources.select([NEWEST])[0].root

    def work(name):
        source = Source(f"sabotage-{name}", root, adapter=str(Path(__file__).with_name("saboteur.py")),
                        env=dict(PMLAB_SABOTAGE=name))
        found = []
        with runner.Worker(source, bench.folder) as version:
            for case in cases:
                path = bench.copy(NEWEST, case, "sabotage", name, case)
                before = digest.read(path)
                answer = version("run", path=str(path), save=str(path), home=str(path.parent / ".home"))
                if answer["ok"]:            # a case without translations has none to lose
                    found.append(matrix.judge(before, digest.read(path))["outcome"])
        return name, found
    assert [name for name, found in runner.each(names, work) if "遺失或改變" not in found] == []


def test_the_same_version_without_sabotage_is_clean(bench):
    cases = ("tracks", "ai_records", "old_history", "bilingual")
    bench.make((NEWEST,), cases)
    assert {row["outcome"] for row in matrix.spread(bench, (NEWEST,), None, cases)} == {"一致"}


# ---------------------------------------------------------------------------------- the projects are what they say

LABELS = {"NEMO_0": "S00", "MOSS-1": "S01", "SPEAKER_00": "S02", "说话人 2": "S04", "UNASSIGNED": "待确认"}


def _as_first_saved(spec, version):
    """What the description turns into when any version saves it for the first time, each rule with its exact result."""
    spec = json.loads(json.dumps(spec))
    main = next(row for row in spec["media_pool"] if row["asset_id"] == spec["video_tracks"][0]["clips"][0]["asset_id"])
    spec["media"]["duration_ms"] = main["duration_ms"]              # ``media`` repeats the main asset of the pool
    for speaker in spec["speakers"]:                    # machine labels get readable names, the ids stay
        speaker["name"] = LABELS.get(speaker["name"], speaker["name"]) if speaker["id"] == speaker["name"] else speaker["name"]
    # What this version has no field for is left out. The names and the versions are those ``strategy`` works with.
    by = {(place, row_id): row for place, row_id, row in strategy.records(spec)}
    for item in strategy.features(spec):
        if strategy.number(item["since"]) > strategy.number(version) and item["key"] != "effects.blendMode":
            by[item["place"], item["id"]].pop(item["key"], None)
    return spec


@pytest.mark.parametrize("version", ["v0.6.5", "v0.8.8", "v1.2.3", NEWEST])
def test_a_generated_project_holds_what_its_description_says(bench, version):
    """Held against the description and not against the version's own reader. Cases with edits differ by those edits."""
    cases = [name for name in generate.CASES if name != "never_opened" and not generate.CASES[name][2]]
    bench.make((version,), cases)
    wrong = []
    for case in cases:
        spec, saved = _as_first_saved(generate.spec_for(case, version)[0], version), digest.read(bench.made[version, case])
        clips = {clip["id"] for track in saved["video_tracks"] for clip in track["clips"]}
        for cue in saved["cues"]:                       # a caption bound to a clip is called ``<id>#<clip>`` from then on
            name, _, clip = cue["id"].partition("#")
            if clip in clips and case in ("tracks", "animation", "new_effects", "extremes"):
                cue["id"] = name
        rows, _ = digest.explain(digest.compare(digest.flatten(spec), digest.flatten(saved)))
        wrong += [(case, row["path"], matrix.short(row["before"]), matrix.short(row["after"])) for row in digest.losses(rows)]
    assert wrong == []


# ------------------------------------------------------------------------------------------- nothing gets outside

def test_a_version_is_refused_every_path_outside_the_folder(bench, tmp_path):
    bench.make((NEWEST,), ("single",))
    path, outside = bench.copy(NEWEST, "single", "outside"), tmp_path / "somebody.2byteproj"
    with runner.Worker(sources.select([NEWEST])[0], bench.folder) as version:
        answer = version("run", path=str(path), save=str(outside), home=str(path.parent / ".home"))
        assert not answer["ok"] and not outside.exists()
        outside.write_bytes(path.read_bytes())
        assert not version("run", path=str(outside), home=str(path.parent / ".home"))["ok"]


def test_your_own_copy_is_only_read_and_the_report_names_no_content(bench, tmp_path):
    bench.make((NEWEST,), ("ai_records",))
    mine = tmp_path / "很私人的名字.2byteproj"
    mine.write_bytes(bench.made[NEWEST, "ai_records"].read_bytes())
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    raw, rows = own_copy.examine(mine, ["v0.8.3", "v1.3.1", NEWEST])
    text = own_copy.report(raw, rows)
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before
    assert [row["outcome"] for row in rows] == ["拒絕開啟", "拒絕開啟", "一致"]
    secrets = {value for _, value in _leaves(raw) if isinstance(value, str) and len(value) > 3 and not value.isascii()}
    assert secrets and not [value for value in secrets if value in text] and "很私人" not in text


# ------------------------------------------------------------------------------------------------ the strategies

def test_the_forecast_was_right_in_every_measured_trial():
    groups = json.loads((LAB / "evidence" / "pairs.json").read_text(encoding="utf-8"))["groups"]
    assert sum(group["trials"] for group in groups) > 4000
    assert [(group["case"], group["foretold"], group["outcome"]) for group in groups if group["foretold"] is not True] == []


def test_lowering_and_restoring_gives_the_same_project():
    whole = _whole()
    whole["styles"][0]["latin_font_family"] = "Arial"
    whole["speakers"][0].update(name_bold=True, name_color="#FFFFFF")
    whole["video_tracks"][0]["clips"][0]["effects"] = dict(blendMode="colorDodge")
    whole["studio_state"][digest.JOURNAL] = dict(head="n", nodes=dict(n=dict(parent="root")))
    for version in ("v0.6.5", "v0.8.4", "v1.1.3", "v1.2.3", "v1.3.1"):
        lowered = strategy.lower(whole, version)
        assert strategy.forecast(lowered, version) != "拒絕開啟"
        back, told = strategy.restore(json.loads(json.dumps(lowered)))
        assert back == whole and not told


def test_restoring_never_overrules_the_older_version_and_says_so():
    whole = _whole()
    whole["styles"][0]["latin_font_family"] = "Arial"
    whole["speakers"][0]["name_bold"] = True
    whole["video_tracks"][0]["clips"][0]["effects"] = dict(blendMode="colorDodge")
    whole["studio_state"][digest.JOURNAL] = dict(head="n", nodes=dict(n=dict(parent="root")))
    lowered = strategy.lower(whole, "v1.0.2")
    del lowered["speakers"][0]
    lowered["video_tracks"][0]["clips"][0]["effects"]["blendMode"] = "screen"
    back, told = strategy.restore(lowered)
    assert back["video_tracks"][0]["clips"][0]["effects"]["blendMode"] == "screen"
    assert back["styles"][0]["latin_font_family"] == "Arial"
    assert digest.JOURNAL not in back["studio_state"] and back["studio_state"][strategy.CARRIED]["history"]["head"] == "n"
    assert len(told) == 3


# --------------------------------------------------------------------------------------- what was found, still there

@pytest.mark.parametrize("name", list(repro.CASES))
def test_the_reproduction_still_reproduces(name):
    row = repro.carry_out(name)
    assert row["again"], row


def test_all_stages_left_their_evidence():
    for name in stages.STAGES:
        found = json.loads((LAB / "evidence" / f"{name}.json").read_text(encoding="utf-8"))
        assert found["trials"] and found["stage"] == name and "/home/" not in json.dumps(found)
