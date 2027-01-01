"""What the memory learns from each real edit, and which last words it protects. No model, no network."""
import ast
import copy
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace as NS

import pytest
import subtitle_core  # noqa: F401  (loads the package in the program's order)

from twobyteasr.glossary import adaptive_acoustics as acoustic, adaptive_policy as policy, adaptive_service
from twobyteasr.glossary.adaptive_intent import classify
from twobyteasr.glossary.adaptive_memory import Store
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline import studio_commands as edits
from twobyteasr.timeline.studio_commands import MutationOrigin as By

MODELS = dict(primary_asr_backend="api", qwen_asr_api_model="qwen-x", qwen_asr_api_provider="cloud-a")
LINES = [("a", 1000, 3000, "一定很漂亮这"), ("b", 9500, 11000, "我们先去吃饭了再说"),
         ("c", 11500, 13000, "打个异色血买"), ("d", 14000, 16000, "我要杀了你啊"),
         ("e", 17000, 19000, "这太好啦"), ("f", 20000, 22000, "看左边然后继续向右"),
         ("g", 23000, 25000, "保密协议"), ("h", 26000, 27000, "啊这")]


def listed(start, text, action="review"):
    return dict(start=start, end=start+.2, text=text, suffix=text[-1], action=action)


# As recognition leaves it: 这 kept but doubted (a, h), 我 already taken away (g).
FOUND = [listed(2.7, "一定很漂亮这"), listed(26.7, "啊这"), listed(25.1, "保密协议我", "remove")]


def document(n, found=FOUND, models=MODELS, stream=0):
    p = SubtitleProject(project_id=f"p{n}", media=StudioMedia(path=f"C:/v{n}.mp4", duration_ms=60000))
    p.cues = [StudioCue(id=key, speaker_id="S00", start_ms=a, end_ms=b, text=text, original_text=text)
              for key, a, b, text in LINES]
    p.validate()
    p.generation_metadata.update(language="zh", models=models, speech_coverage=dict(final_words=copy.deepcopy(found)),
                                 media_identity=dict(sha256=str(n)*64, selection=dict(audio_stream=stream)))
    return p


def runtime(n, stream=0, models=MODELS, **fields):
    return NS(task_language="zh", requested_language="zh", speech_coverage={}, recognition_purpose="final",
              job_id=f"task-{n}", asr_settings_snapshot=dict(models=models),
              media_identity=dict(sha256=str(n)*64, selection=dict(audio_stream=stream)), **fields)


class Desk:
    """The real history stack and the real storage thread on a temporary database."""
    def __init__(self, path, monkeypatch):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.worker = adaptive_service.Engine(path)
        monkeypatch.setattr(adaptive_service, "_instance", self.worker)
        monkeypatch.setattr(policy, "path_for_memory", lambda: path)
        self.worker.ready.result(3)
        self.settings(mode="auto", streamer="S", game="G")
        self.owners = []

    def settings(self, **values):
        self.worker.submit("configure", values).result(3)

    def open(self, project, streamer="S", game="G"):
        from PySide6.QtWidgets import QWidget
        from twobyteasr.studio.history_drawer_ui import HistoryStack
        owner = QWidget()
        self.owners.append(owner)
        owner.project = project
        bound = self.worker.submit("settings").result(3)
        self.worker.submit("bind", project.project_id, dict(streamer=streamer, game=game), expected=bound).result(3)
        return HistoryStack(owner)

    def rules(self):
        return {(r["kind"], r["source"], r["target"]): (r["positive"], r["negative"])
                for r in self.worker.submit("page").result(3)[0]}

    def ask(self, n=8, **fields):
        return acoustic.for_recording(runtime(n, **fields))

    def close(self):
        self.worker.close()
        for owner in self.owners:
            owner.close()


@pytest.fixture
def desk(tmp_path, monkeypatch):
    value = Desk(tmp_path/"memory.sqlite3", monkeypatch)
    yield value
    value.close()


def text(p, key, value, by=By.USER_EDIT):
    return edits.SetCueFieldsCommand(p, key, {"text": value}, "改字", None, by)


def pieces(p, key, at):
    row = next(c for c in p.cues if c.id == key)
    left, right = copy.deepcopy(row), copy.deepcopy(row)
    left.text, right.text, right.id = row.text[:at], row.text[at:], key+"2"
    left.end_ms = right.start_ms = (row.start_ms+row.end_ms)//2
    return next(i for i, c in enumerate(p.cues) if c.id == key), left, right


def ai_split(p, by):
    index, left, right = pieces(p, "f", 5)
    return edits.SpliceCuesCommand(p, index, 1, (left, right), "断句", None, **({"origin": by} if by else {}))


def tidy(p, stack):
    from twobyteasr.timeline.caption_tidy import TidyPlan, TidySplice, apply_caption_tidy
    index, left, right = pieces(p, "f", 5)
    apply_caption_tidy(stack, p, TidyPlan(splices=[TidySplice(index, [p.cues[index]], [left, right])]))


def by_hand(operation):
    def run(p, stack):
        from unittest.mock import MagicMock
        from twobyteasr.studio.studio_cue_controller import StudioCueController as Controller
        # Keep the controller's real lock checks and merge dispatch. A bare MagicMock returns
        # truthy values for keeps_whole() and swallows merge_captions() instead of editing.
        class HeadlessController(Controller):
            def model_changed(self, *args, **kwargs):
                pass  # no table to refresh in this fixture

        host = HeadlessController(MagicMock(timeline=None), NS(project=p, undo_stack=stack))
        if operation == "split":
            f = next(c for c in p.cues if c.id == "f")
            host.commit_text_split("f", NS(kind="cut", position=5, split_ms=(f.start_ms+f.end_ms)//2,
                                           left_text=f.text[:5], right_text=f.text[5:]))
        else:
            host.merge_pair("b", "c")
    return run


def proofread(operation, key, value):
    def run(p, stack):
        from twobyteasr.studio.subtitle_text_targets import text_entries
        from twobyteasr.studio.text_edit_submission import submit_text_changes
        entry = next(e for e in text_entries(p, mode="original") if e.target.cue_id == key)
        page = NS(session=NS(project=p, undo_stack=stack), _changed=None)
        assert submit_text_changes(page, {entry.key: value}, {entry.key: entry}, label="校对", operation=operation).changed
    return run


def script(p, stack):
    from twobyteasr.studio.studio_script_match import apply_reference_fixes, ReferenceFix
    fix = ReferenceFix("c", (4, 6), "血买", "血脉", 1.)
    assert apply_reference_fixes(NS(project=p, undo_stack=stack), [fix]) is not None


def cut_out(p, stack):
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    for track in p.video_tracks:
        track.locked = False
    sequence_of(p).video_track_locked = False
    stack.push(ripple_ranges_command(p, [(2500, 9000)], label="剪掉多余的"))


TAIL = {("tail", "一定很漂亮这", "一定很漂亮"): (1, 0)}
CASES = {
    # name: (the edit, the rules it may leave behind)
    "a doubted last word cut by hand": (lambda p: text(p, "a", "一定很漂亮"), TAIL),
    "a doubted last word of a short line": (lambda p: text(p, "h", "啊"), {("tail", "啊这", "啊"): (1, 0)}),
    "a doubted last word cut on the proofreading page": (proofread("manual_edit", "a", "一定很漂亮"), TAIL),
    "a wrong name typed right": (lambda p: text(p, "c", "打个异色血脉"),
                                 {("homophone", "打个异色血买", "打个异色血脉"): (1, 0)}),
    "a line split by hand": (by_hand("split"), {("boundary", "split", ""): (1, 0)}),
    "two lines merged by hand": (by_hand("merge"), {("boundary", "merge", ""): (1, 0)}),
    "shortened by hand": (lambda p: text(p, "b", "我们先去吃饭了再"), {}),
    "wording for effect": (lambda p: text(p, "f", "神中神"), {}),
    "filler word removed": (lambda p: text(p, "e", "这太好"), {}),
    "sensitive word written around": (lambda p: text(p, "d", "我要鲨了你啊"), {}),
    "cut out with its picture (剪掉多余的, AI rough cut, ripple delete)": (cut_out, {}),
    "whole line deleted": (lambda p: edits.delete_cues_command(p, ["a"], None), {}),
    "AI line breaking": (lambda p: ai_split(p, By.LLM), {}),
    "a split that names no author": (lambda p: ai_split(p, None), {}),
    "automatic tidy-up": (tidy, {}),
    "AI corrects a word": (lambda p: text(p, "c", "打个异色血脉", By.LLM), {}),
    "AI shortens a line": (lambda p: text(p, "f", "看左边然后继续向", By.LLM), {}),
    "a safe automatic fix": (lambda p: text(p, "f", "看左边然后继续向", By.SAFE_FIX), {}),
    "an AI proofreading suggestion adopted": (proofread("adopt", "c", "打个异色血脉"), {}),
    "all AI suggestions adopted": (proofread("adopt_all", "a", "一定很漂亮"), {}),
    "an adopted suggestion taken back": (proofread("revert", "c", "打个异色血脉"), {}),
    "script corrections": (script, {}),
    "a review candidate adopted": (lambda p: edits.AdoptReviewCandidateCommand(p, "c", "打个异色血脉", "now"), {}),
    "last word removed by search and replace": (lambda p: edits.BatchReplaceTextCommand(p, {"a": "一定很漂亮"}), {}),
    "translation": (lambda p: edits.SetCueTranslationCommand(p, "a", "very pretty"), {}),
    "position and style": (lambda p: edits.SetCueFieldsCommand(p, "a", {"transform": {"x": .2}}, "位置", None), {}),
    "timing": (lambda p: edits.EditCueIntervalsCommand(p, {"a": NS(start_ms=1000, end_ms=2800, speaker_id="S00")}), None),
}


@pytest.mark.parametrize("name", CASES)
def test_only_trustworthy_corrections_leave_a_rule(desk, name):
    make, expected = CASES[name]
    project = document(1)
    stack = desk.open(project)
    if make.__code__.co_argcount == 2:
        make(project, stack)
    else:
        stack.push(make(project))
        assert stack.index() == 1
    if expected is not None:
        assert desk.rules() == expected
    plan = policy.for_task(runtime(8))
    # Only a split or a merge says how long the person likes a line.
    assert bool(plan.profile["length"]) == bool(expected and any(r[0] == "boundary" for r in expected))
    said = desk.ask().word_history("这") if desk.ask() else dict(removed=0, restored=0)
    assert said == dict(removed=int(name.startswith("a doubted")), restored=0)


def test_every_automatic_splitter_names_itself():
    root = Path(policy.__file__).parents[1]
    for name in ("studio/studio_sentence_refine_ui.py", "local_mcp/production_text.py", "timeline/caption_tidy.py"):
        calls = [n for n in ast.walk(ast.parse((root/name).read_text("utf8"))) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", "") == "SpliceCuesCommand"]
        assert calls and all(any(k.arg == "origin" for k in call.keywords) for call in calls), name


def test_ai_splits_do_not_change_the_paid_grouping_key(desk):
    from twobyteasr.glossary.adaptive_delivery import input_signature
    first = input_signature("grouped", runtime(9))
    for n in range(3):
        project = document(n)
        desk.open(project).push(ai_split(project, None))
    desk.worker.submit("summary").result(3)
    assert input_signature("grouped", runtime(9)) == first


def cut(desk, n, key="a", value="一定很漂亮", **options):
    bound = {k: options.pop(k) for k in ("streamer", "game") if k in options}
    project = document(n, **options)
    stack = desk.open(project, **bound)
    stack.push(text(project, key, value))
    desk.worker.submit("summary").result(3)
    return project, stack


def test_the_same_invented_word_counts_once_for_each_recording_in_its_own_scope(desk):
    cut(desk, 1)
    cut(desk, 2, "h", "啊")
    project = document(3)
    twice = desk.open(project)
    twice.push(text(project, "a", "一定很漂亮"))
    twice.push(text(project, "h", "啊"))
    cut(desk, 4, streamer="other")
    cut(desk, 5, game="other")
    cut(desk, 6, models=dict(MODELS, qwen_asr_api_model="qwen-y"))
    cut(desk, 7, models=dict(MODELS, qwen_asr_api_provider="cloud-b"))
    assert desk.ask().word_history("这") == dict(removed=3, restored=0)
    assert desk.ask().word_history("我") == dict(removed=0, restored=0)
    for mode in ("observe", "suggest"):
        desk.settings(mode=mode)
        assert desk.ask() is None  # nothing on this recording to protect, and no habits outside the automatic mode


def test_undo_redo_and_reopen_follow_the_last_word(desk, tmp_path):
    project, stack = cut(desk, 1)
    count = lambda: desk.ask().word_history("这")["removed"] if desk.ask() else 0
    assert count() == 1
    stack.undo()
    desk.worker.submit("summary").result(3)
    assert count() == 0
    stack.redo()
    desk.worker.submit("summary").result(3)
    assert count() == 1
    desk.worker.close()
    with Store(tmp_path/"memory.sqlite3") as db:
        assert db.summary()["evidence"] == 1
        assert count() == 1
        db.clear()
    assert desk.ask() is None


@pytest.mark.parametrize("mode", ["observe", "suggest", "auto"])
def test_a_word_put_back_is_protected_in_every_mode_and_on_resume(desk, mode):
    project = document(1)
    stack = desk.open(project)
    desk.settings(mode=mode)
    stack.push(text(project, "g", "保密协议我"))
    desk.worker.submit("summary").result(3)
    for options in ({}, {"resume": True}):
        found = desk.ask(1, **options)
        assert found.protects_word(25.1, 25.3, "我")
        assert found.protect(dict(kind="unsupported_tail", start=25.1, end=25.3, suffix="我"), None)
        assert not found.protects_word(25.1, 25.3, "你")
        assert not found.protects_word(5.1, 5.3, "我")
    assert desk.ask(2) is None or not desk.ask(2).protects_word(25.1, 25.3, "我")
    other = desk.ask(1, stream=1)
    assert other is None or not other.protects_word(25.1, 25.3, "我")
    if mode == "auto":
        assert desk.ask(2).word_history("我") == dict(removed=0, restored=1)
        assert desk.ask(1, resume=True).word_history("我") == dict(removed=0, restored=0)
    stack.undo()
    desk.worker.submit("summary").result(3)
    assert desk.ask(1) is None or not desk.ask(1).protects_word(25.1, 25.3, "我")


@pytest.mark.parametrize("size", ["inside the project file", "in an evidence file of its own"])
def test_a_saved_project_lends_its_list_without_opening_it(desk, tmp_path, size):
    from tests.test_managed_recognition_project_20261207 import opened, recognised
    from twobyteasr.projects.document_read import _read_bank
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.studio.adaptive_capture import _final_words
    source = recognised(3)
    line = next(c for c in source.cues if c.id == "c12")
    gaps = [dict(note=f"{i:06}"*20) for i in range(1500)] if size.startswith("in an") else []
    source.generation_metadata.update(language="zh", models=MODELS, media_identity=dict(sha256="1"*64), speech_coverage=dict(
        gaps=gaps, final_words=[listed(line.end_ms/1000-.3, line.text)]))
    project = opened(save_project(source, tmp_path/"saved.2byteproj"))
    stack = desk.open(project)
    owner, edit = vars(project)["_formal_owner"], text(project, "c12", line.text[:-1])
    assert not isinstance(_final_words(project, "c12"), (list, type(None)))
    assert stack.memory_observer.prepare(project, edit)[0][0]["before"] == line.text
    with owner.reading():
        bank = _read_bank(project, "generation_metadata")
        assert "speech_coverage" not in bank.live and "speech_coverage" not in bank.read_cache
    assert not owner.legacy
    stack.push(edit)
    split = edits.split_cue_command(project, "c20", next(c for c in source.cues if c.id == "c20").start_ms+600, "今天我们", "来看这个游戏真的")
    assert type(split).__name__ == "CaptionSplitCommand"
    stack.push(edits.made_by(split))
    stack.push(edits.made_by(edits.merge_cues_command(project, ["c30", "c31"]), By.LLM))
    assert desk.rules() == {("tail", line.text, line.text[:-1]): (1, 0), ("boundary", "split", ""): (1, 0)}
    for _ in range(3):
        stack.undo()
    assert not any(positive for positive, _ in desk.rules().values())


def test_putting_a_word_back_counts_against_the_rule_that_took_it(desk):
    rule = ("tail", "保密协议我", "保密协议")
    project = document(1)
    project.cues[6].text = "保密协议我"
    desk.open(project).push(text(project, "g", "保密协议"))
    assert desk.rules() == {rule: (1, 0)}
    project = document(2)
    desk.open(project).push(text(project, "g", "保密协议我"))
    assert desk.rules() == {rule: (1, 1)}


def test_a_candidate_that_brings_the_word_back_protects_it(desk):
    project = document(1)
    desk.open(project).push(edits.AdoptReviewCandidateCommand(project, "g", "保密协议我", "now"))
    assert not [r for r in desk.rules().values() if r[0]]
    assert desk.ask(1).protects_word(25.1, 25.3, "我")


def test_confirming_the_doubted_line_protects_its_last_word(desk):
    from twobyteasr.studio.caption_editor import IssueDecisionsCommand
    project = document(1)
    stack = desk.open(project)
    stack.push(IssueDecisionsCommand(project, {"reviewed:b": dict(input_version="1", status="resolved")}))
    desk.worker.submit("summary").result(3)
    assert not desk.ask(1).protects_word(10.7, 10.9, "说")  # this line was never in doubt
    stack.push(IssueDecisionsCommand(project, {"reviewed:a": dict(input_version="1", status="resolved")}))
    desk.worker.submit("summary").result(3)
    assert desk.ask(1).protects_word(2.7, 2.9, "这")
    assert not desk.rules()


@pytest.mark.parametrize("mode", ["observe", "suggest", "auto"])
def test_a_voice_mark_holds_in_every_mode_and_on_resume(desk, mode):
    mark = dict(media=policy.audio_key(dict(sha256="5"*64)), project="p5", cue="c", node="m", origin="explicit",
                action="sound-speech", kind="speech", before="保密协议我", after="", start_ms=10000, end_ms=11300,
                language="zh", audio_stream=0)
    # No profile was chosen for this project: the mark is stored under the project alone.
    assert desk.worker.submit("record", [mark]).result(3) == 1
    desk.settings(mode=mode)
    word = dict(kind="unsupported_tail", start=10.85, end=11.25, suffix="我")
    for options in ({}, {"resume": True}):
        found = desk.ask(5, **options)
        assert found.protect(word, None) and found.protects_word(10.85, 11.25, "我")
        assert not found.protects_word(12., 12.2, "我")
    assert acoustic.for_recording(runtime(5, shard_id=1)) is None
    desk.settings(mode="off")
    assert desk.ask(5) is None


def test_an_edit_during_the_task_keeps_the_protection_and_drops_the_habits(desk):
    project = document(1)
    desk.open(project).push(text(project, "g", "保密协议我"))
    desk.worker.submit("summary").result(3)
    second = document(2)
    stack, task = desk.open(second), runtime(1)
    frozen = policy.for_task(task)
    before = acoustic.for_recording(task)
    stack.push(text(second, "a", "一定很漂亮"))
    desk.worker.submit("summary").result(3)
    assert before.plan.valid() and not frozen.valid()
    found = acoustic.for_recording(task)
    assert found.protects_word(25.1, 25.3, "我") and found.word_history("这") == dict(removed=0, restored=0)
    assert policy.for_task(task) is frozen
    desk.settings(mode="off")
    assert not before.plan.valid()


def test_a_busy_database_is_asked_again_and_words_stay_meanwhile(desk, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("twobyteasr.diagnostics.event_log.emit", lambda name, **fields: seen.append(name))
    project = document(1)
    desk.open(project).push(text(project, "g", "保密协议我"))
    desk.worker.submit("summary").result(3)
    desk.worker.close()
    real, calls = policy.Store, []

    def busy(path):
        calls.append(path)
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(policy, "Store", busy)
    task = runtime(1)
    found = acoustic.for_recording(task)
    assert not found.readable and found.plan.valid()
    assert found.protects_word(1., 1.2, "这") and found.word_history("这") == dict(removed=0, restored=0)
    assert found.protect(dict(kind="unsupported_tail", start=1., end=1.2, suffix="这"), None)
    assert not found.protect(dict(kind="background_candidate", start=1., end=2.), None)
    assert seen and len(calls) == 2
    monkeypatch.setattr(policy, "Store", real)
    assert policy.for_task(task) is not None
    found = acoustic.for_recording(task)
    assert found.readable and found.protects_word(25.1, 25.3, "我") and not found.protects_word(1., 1.2, "这")
    # A database that never answers is not asked again for every line.
    monkeypatch.setattr(policy, "Store", busy)
    task, calls[:] = runtime(1), []
    for _ in range(5):
        assert policy.for_task(task) is None
    assert len(calls) == 2


def test_an_older_database_opens_unchanged_and_its_unsigned_habits_do_not_count(tmp_path, monkeypatch):
    path = tmp_path/"memory.sqlite3"
    with Store(path) as db:
        db.configure(dict(mode="auto", streamer="S", game="G"))
        base = dict(origin="user_edit", language="zh", streamer="S", game="G", start_ms=1000, end_ms=3000)
        for n in range(3):
            db.record([dict(base, media=f"m{n}", project=f"p{n}", node="s", cue="f", action="split", chars=10, edge="边然")])
            db.record([dict(base, media=f"m{n}", project=f"p{n}", node="t", cue="a", action="text",
                            origin="explicit", kind="tail", before="一定很漂亮这", after="一定很漂亮")])
        # As the last version wrote them: no word, no author.
        for eid, details in db.db.execute("SELECT id,details FROM events").fetchall():
            kept = {k: v for k, v in json.loads(details).items() if k in
                    ("language", "model", "before", "after", "chars", "edge", "duration_ms", "version")}
            db.db.execute("UPDATE events SET details=? WHERE id=?", (json.dumps(kept), eid))
    def dump():
        with sqlite3.connect(path) as raw:
            return list(raw.iterdump())
    before = dump()
    monkeypatch.setattr(policy, "path_for_memory", lambda: path)
    plan = policy.for_task(runtime(8))
    assert plan.profile["length"] == {} and plan.profile["edges"] == {}
    assert plan.tail["这"][0]["positive"] == 3  # the exact phrase is still remembered
    found = acoustic.for_recording(runtime(8))
    assert found.word_history("这") == dict(removed=0, restored=0)
    assert dump() == before


@pytest.mark.parametrize("before,after,kind", [
    ("我要杀了你啊", "我要鲨了你啊", "sensitive"), ("他想自杀吗", "他想自鲨吗", "sensitive"),
    ("他昨天就死了", "他昨天就四了", "sensitive"), ("这个要花很多钱", "这个要花很多米", "sensitive"),
    ("我操这也行", "我草这也行", "sensitive"), ("我要杀了你啊", "我要*了你啊", "sensitive"),
    ("他想自杀吗", "他想zs吗", "sensitive"), ("这个批图很好", "这个P图很好", "correction"),
    ("我要鲨了你啊", "我要杀了你啊", "homophone"), ("放在杀发上面", "放在沙发上面", "homophone"),
    ("放在钱面一点", "放在前面一点", "homophone"), ("异色血买", "异色血脉", "homophone"),
])
def test_spellings_that_avoid_a_word_filter_are_no_recognition_mistake(before, after, kind):
    assert classify(before, after) == kind


def test_the_programs_own_suppressed_words_are_never_learned():
    for phrase in subtitle_core.SUBTITLE_SUPPRESSED_PHRASES:
        assert classify(phrase+"这也行", "我靠这也行") == classify("我去这也行", phrase+"这也行") == "sensitive"


def test_an_edit_of_the_proofreading_page_is_a_step_of_the_history(desk):
    """The page applied the words before pushing them, so the version history and the memory saw no change."""
    from twobyteasr.studio.subtitle_text_targets import text_entries
    from twobyteasr.studio.text_edit_submission import submit_text_changes
    p = document(1)
    stack = desk.open(p)
    entry = next(e for e in text_entries(p, mode="original") if e.target.cue_id == "g")
    page = NS(session=NS(project=p, undo_stack=stack), _changed=None)
    nodes = set(stack.graph["nodes"]) if stack.bound is not None else set()
    assert submit_text_changes(page, {entry.key: "保密协定"}, {entry.key: entry}, label="校对", operation="manual_edit").changed
    assert len(set(stack.graph["nodes"])-nodes) >= 1 and stack.count() == 1
    text = lambda: next(c.text for c in p.cues if c.id == "g")
    stack.undo()
    assert text() == "保密协议"
    stack.redo()
    assert text() == "保密协定"
    # A write that fails leaves no step behind and is reported.
    entry = next(e for e in text_entries(p, mode="original") if e.target.cue_id == "g")
    failing = edits.BatchReplaceTextCommand._apply
    try:
        edits.BatchReplaceTextCommand._apply = lambda self, values: (_ for _ in ()).throw(RuntimeError("disk"))
        result = submit_text_changes(page, {entry.key: "保密"}, {entry.key: entry}, label="校对", operation="manual_edit")
    finally:
        edits.BatchReplaceTextCommand._apply = failing
    assert result.error == "disk" and not result.changed and stack.count() == 1 and text() == "保密协定"
