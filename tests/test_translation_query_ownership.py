"""Summary, retry and preview paths must not borrow a writable document."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects import document_read as read
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.recognition import processing_recovery as recovery
from twobyteasr.subtitle_rules import subtitle_translation as st, translation_failures as failures


def _project(*, managed=True):
    data = fixture("missing.mp4", 96, 3)
    rows = {f"c{i}": dict(text=f"译文 {i}", source_text=f"Line {i}", source_sha=st.source_sha(f"Line {i}"),
                          target="zh-Hans", status=st.DONE, origin=st.ORIGIN_AI) for i in range(0, 96, 2)}
    metadata = data.setdefault("generation_metadata", {})
    metadata.update(translations={key: row["text"] for key, row in rows.items()},
                    translation_records=dict(version=st.RECORDS_VERSION, target="zh-Hans", records=rows, history=[]))
    metadata["job_id"] = "query-ownership"
    metadata["language"] = {"code": "en"}
    records = metadata["translation_records"]["records"]
    records["c2"].update(status=st.FAILED, error="provider_error:offline: fixture")
    records["c4"].update(terminology_version="source tested here")
    data["studio_state"]["locked_cue_ids"] = ["c3"]
    project = SubtitleProject.from_dict(data)
    if managed:
        own_loaded_project(project)
        bind_studio_reader(project)
    else:
        from twobyteasr.projects.project_open_preparation import prepare
        prepare(project)
    return project


def _source(project):
    value = st.translation_source(project)
    assert value.project_instance == id(project)
    return value.cues, value.records, value.references, value.locked_ids


def _preview(project):
    from twobyteasr.studio.studio_chinese_script import TRADITIONAL, plan_conversion
    return plan_conversion(project, TRADITIONAL, layer="translation")


def _retry(project):
    summary = recovery.failure_summary(project, {})
    failed = next(unit for unit in summary["units"] if unit["stage"] == "translation")
    assert failed["cue_ids"] == ["c2"] and recovery.input_matches(project, failed["input"])
    return failed["input"]["parts"], failed["input"]["translation_version"]


def _completion(project):
    evidence = {"display_payload": {"status": "success"}}
    recovery.refresh_completion_evidence(project, evidence)
    return evidence["stage_recovery"]["failed_tasks"]


def _manual_draft(project):
    before, after = st.set_manual(project, "c2", "保留", commit=False)
    assert before[st.RECORDS_KEY]["records"]["c2"]["text"] == "译文 2"
    assert after[st.RECORDS_KEY]["records"]["c2"]["text"] == "保留"
    return after[st.RENDER_KEY]


@pytest.mark.parametrize("operation", [
    st.statuses, st.status_counts, st.failed_translations, st.translation_view, st.translation_text_source,
    st.translation_context_source, st.split_merge_candidates, st.snapshot,
    failures.failure_rows, failures.review_rows, _retry, _completion, _preview, _source, _manual_draft,
])
def test_query_preserves_snapshot_and_data(operation):
    expected = operation(_project(managed=False))
    project = _project()
    owner = vars(project)["_formal_owner"]
    root = read.published_root(project)
    snapshot = owner.snapshot
    assert root is not None and snapshot is not None
    assert operation(project) == expected
    assert read.published_root(project) is root and owner.snapshot is snapshot
    assert "cues" not in vars(project) and not owner.legacy
    assert not {st.RECORDS_KEY, st.RENDER_KEY}.intersection(owner.banks["generation_metadata"].live)


def test_recovery_rechecks_only_the_requested_records_and_rejects_a_changed_translation():
    project = _project()
    rows = st.read_records(project)
    assert isinstance(rows, read.IndexedDictionary) and rows._all is None
    capture = recovery.capture_unit(project, {"capture_by_id": True, "cue_ids": ["c0", "c2"]})
    assert recovery.input_matches(project, capture)
    assert rows._all is None and read.published_root(project) is not None
    st.records_of(project)["c2"]["text"] = "改了译文"
    assert not recovery.input_matches(project, capture)
    assert st.read_records(project)["c2"]["text"] == "改了译文"


def test_detached_snapshot_and_explicit_restore_preserve_nested_data():
    project = _project()
    before = st.snapshot(project)
    edited = deepcopy(before)
    edited[st.RENDER_KEY]["c2"] = "人工编辑"
    edited[st.RECORDS_KEY]["records"]["c2"]["text"] = "人工编辑"
    assert st.read_records(project)["c2"]["text"] == "译文 2"
    assert read.published_root(project) is not None
    st.restore_snapshot(project, edited)
    assert st.snapshot(project) == edited
    st.restore_snapshot(project, before)
    assert st.snapshot(project) == before


def test_missing_metadata_is_not_initialized_by_a_lookup():
    empty = SimpleNamespace(cues=[], generation_metadata=None)
    assert st.read_records(empty) == {} and read.read_records(empty) == {}
    assert st.status_counts(empty) == dict.fromkeys(st.STATUSES, 0)
    assert empty.generation_metadata is None


def test_adding_the_first_translation_replaces_the_empty_published_bank():
    project = SubtitleProject.from_dict(fixture("missing.mp4", 96, 3))
    own_loaded_project(project)
    bind_studio_reader(project)
    assert read.published_root(project) is not None and not st.read_records(project)
    expected = st.snapshot(_project(managed=False))
    st.restore_snapshot(project, expected)
    assert st.snapshot(project) == expected
    root = read.published_root(project)
    assert root is None or root.translation_at("c2", record=True) == expected[st.RECORDS_KEY]["records"]["c2"]


def test_recovery_hint_finds_pending_cues_without_borrowing_paid_answers(monkeypatch):
    from twobyteasr.subtitle_rules import translation_jobs as jobs
    project = _project()
    root = read.published_root(project)
    rows = st.read_records(project)
    monkeypatch.setattr(jobs, "_files", lambda _key: ["fixture"])
    monkeypatch.setattr(jobs, "_left_for", lambda path, owner: ("zh-Hans", {
        "c1": (st.source_sha("Line 1"), "earlier"), "c2": (st.source_sha("Line 2"), "earlier"),
    }, {"c5": (st.source_sha("Line 5"), "unknown")}))
    assert jobs.recovery_items(project, "zh-Hans") == {"ready": ["c1"], "verify": [], "unknown": ["c5"]}
    assert rows._all is None and read.published_root(project) is root

def test_writable_translation_records_are_confined_to_document_edits():
    """Catch an accidental writable import even when a new summary has no integration test yet."""
    import ast
    from collections import Counter
    from pathlib import Path

    package = Path(__file__).resolve().parents[1] / 'twobyteasr'
    uses = Counter()
    for path in package.rglob('*.py'):
        name = path.relative_to(package)
        if name.parts[0] == 'acceptance':
            continue
        source = path.read_bytes()
        if b'records_of' not in source:
            continue
        tree = ast.parse(source.decode('utf-8-sig'))
        aliases = {'records_of'} | {
            imp.asname or imp.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
            for imp in node.names if imp.name == 'records_of'}
        def visit(node, owner=''):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                owner = f'{owner}.{node.name}' if owner else node.name
            if isinstance(node, ast.Call):
                target = node.func
                if ((isinstance(target, ast.Name) and target.id in aliases)
                        or (isinstance(target, ast.Attribute) and target.attr == 'records_of')):
                    uses[(name.as_posix(), owner, ast.unparse(node.args[0]))] += 1
            for child in ast.iter_child_nodes(node):
                visit(child, owner)
        visit(tree)
    assert uses == {
        ('studio/studio_chinese_script.py', 'ConvertChineseScriptCommand._mutate', 'self.project'): 1,
        ('subtitle_rules/subtitle_translation.py', 'restore_snapshot', 'project'): 2,
    }
