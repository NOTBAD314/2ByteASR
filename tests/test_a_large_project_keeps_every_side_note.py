"""大工程只在需要時才解開附帶資料（譯文、檢查結果、設定…）。對使用者和存檔來說，它必須和一般工程一模一樣。"""
import copy
import json
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import StudioState, read_fields, read_selected
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline import studio_commands as commands

HEAVY = {"studio_state": ("caption_timeline", "term_word_overrides", "cue_statuses"), "generation_metadata": ("translations", "translation_records")}


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    project = recognised(3, 80)
    project.studio_state.update({"notes": {"a": [1, {"b": "字"}], "c": []}, "layout": [1, 2, 3], "count": 7, "cue_statuses": {"c3": "reviewed", "c5": "todo"},
                                 "term_word_overrides": {"c3": {"text": "一句", "words": []}, "c7": {"text": "兩句", "words": []}}})
    project.generation_metadata.update({"language": {"code": "zh"}, "tags": ["x", {"y": None}]})
    return save_project(project, tmp_path_factory.mktemp("saved") / "work.2byteproj")


@pytest.fixture
def pair(saved):
    """同一份工程：一份只在需要時才解開，一份全部解開（一般做法）。"""
    return opened(saved), opened(saved, managed=False)


def content(project):
    owner = vars(project).get("_formal_owner")
    payload = owner.pin(project).to_payload() if owner is not None and owner.snapshot is not None and not owner.legacy else project.to_dict()
    payload = json.loads(json.dumps(payload))
    payload["generation_metadata"].pop("speaker_names", None)          # 名稱登記表：存檔時才整理，下面用存檔再打開的結果比
    return {name: payload[name] for name in ("cues", "studio_state", "generation_metadata", "styles", "speakers", "media", "render_settings", "asr_evidence")}


def light(project, name):
    return sorted(key for key in getattr(project, name) if key not in HEAVY[name] and key != "speaker_names")


def act(pick, quick, plain):
    """一個隨機動作，同時做在兩邊；結果要一樣。"""
    name = pick.choice(sorted(HEAVY))
    left, right = getattr(quick, name), getattr(plain, name)
    keys = light(plain, name) + ["never"]
    key, fresh = pick.choice(keys), {"新": [pick.randrange(9)], "n": pick.random()}
    kind = pick.randrange(11)

    def both(work):
        found = []
        for side in (left, right):
            try:
                found.append(copy.deepcopy(work(side)))
            except KeyError:
                found.append(KeyError)
        assert found[0] == found[1], (name, key, kind)
    if kind == 0:
        both(lambda side: side.__setitem__(f"k{pick.randrange(1)}", copy.deepcopy(fresh)))
    elif kind == 1:
        both(lambda side: side.__delitem__(key))
    elif kind == 2:
        both(lambda side: side.pop(key, "none"))
    elif kind == 3:
        both(lambda side: side.pop(key))
    elif kind == 4:
        both(lambda side: side.setdefault(key, copy.deepcopy(fresh)))
    elif kind == 5:
        both(lambda side: side.update({"u": copy.deepcopy(fresh), "count": 8}))
    elif kind == 6:
        both(lambda side: (side.get(key), side.get("never", 5), key in side, "never" in side, len(side)))
    elif kind == 7:                                                    # 拿出來之後直接改裡面
        both(lambda side: side[key].update(copy.deepcopy(fresh)) if isinstance(side.get(key), dict) else side[key].append(4) if isinstance(side.get(key), list) else None)
    elif kind == 8:
        both(lambda side: sorted(side.keys(), key=str) == sorted(side, key=str))
    elif kind == 9:
        cue = plain.cues[pick.randrange(len(plain.cues))].id
        for project in (quick, plain):
            commands.SetCueFieldsCommand(project, cue, {"text": f"改成{fresh['新'][0]}"}, "字幕").redo()
    else:
        cue = plain.cues[pick.randrange(len(plain.cues))].id
        for project in (quick, plain):
            commands.delete_cues_command(project, {cue}).redo()


@pytest.mark.parametrize("seed", range(12))
def test_side_notes_behave_like_an_ordinary_dictionary(pair, seed):
    pick = random.Random(seed)
    for step in range(25):
        act(pick, *pair)
        if step % 5 == 4:
            assert not differences(*map(content, pair))
    assert not differences(*map(content, pair))


def without_clock(value):
    return {key: item for key, item in value.items() if key != "updated_at"}


@pytest.mark.parametrize("name, key", [(name, key) for name, keys in HEAVY.items() for key in keys])
@pytest.mark.parametrize("change", ["read", "write inside", "replace", "remove"])
def test_the_heavy_parts_can_be_changed_too(pair, tmp_path, name, key, change):
    for number, project in enumerate(pair):
        bank = getattr(project, name)
        if change == "read":
            assert bank[key] and list(bank.values()) and dict(bank.items())[key] == bank[key]
        elif change == "write inside":
            bank[key]["c3" if key in ("translations", "cue_statuses") else "extra"] = "改過"
        elif change == "replace":
            bank[key] = {"version": 1, "instances": {}} if key == "caption_timeline" else {}
        else:
            del bank[key]
            assert key not in bank and bank.get(key) is None
    assert not differences(*map(content, pair))
    again = [json.loads(json.dumps(load_project(save_project(project, tmp_path / f"{n}.2byteproj")).to_dict())) for n, project in enumerate(pair)]
    assert not differences(*map(without_clock, again))


def test_a_copy_is_complete_and_separate(pair):
    quick, plain = pair
    for name in HEAVY:
        whole = copy.deepcopy(getattr(quick, name))
        assert whole == getattr(plain, name)
        assert type(whole) is (StudioState if name == "studio_state" else dict)         # 只有這一份另有自己的型別：剪輯歷史留在壓縮的樣子
    whole = copy.deepcopy(quick)
    whole.studio_state["notes"]["a"].append("只改這份")
    whole.cues[0].text = "只改這份"
    assert not differences(content(quick), content(plain))


def test_reading_for_display_never_changes_or_lends_the_document(pair):
    quick, plain = pair
    for name, keys in HEAVY.items():
        shown = read_fields(quick, name)
        assert sorted(shown) == sorted(getattr(plain, name))
        for key in keys:
            left, right = shown[key], getattr(plain, name)[key]
            assert len(left) == len(right) and bool(left) is bool(right)
            inner = {"caption_timeline": "instances", "translation_records": "records"}.get(key)
            left, right = (left[inner], right[inner]) if inner else (left, right)
            assert len(left) == len(right) and dict(left.items()) == right and left.copy() == right == copy.deepcopy(left)
            assert left.get("never", 5) == 5 and "never" not in left
            with pytest.raises(KeyError):
                left["never"]
            one = next(iter(right))
            assert one in left and left[one] == right[one]
    assert not vars(quick)["_formal_owner"].legacy
    chosen = ["c40", "c3", "gone", "c3", "c12"]
    assert [vars(cue) for cue in read_selected(quick, chosen)] == [vars(cue) for cue in read_selected(plain, chosen)]
    assert [cue.id for cue in read_selected(quick, chosen)] == ["c3", "c12", "c40"]


@pytest.mark.parametrize("name, change", [
    ("media", lambda p: setattr(p.media, "fps", 23.5)), ("styles", lambda p: setattr(p.styles[0], "font_size", 77)), ("speakers", lambda p: setattr(p.speakers[0], "name", "改名")),
    ("render_settings", lambda p: p.render_settings.update(extra=[1])), ("asr_evidence", lambda p: p.asr_evidence["segment:1"].update(text="改過")),
    ("speakers", lambda p: p.speakers.pop()), ("asr_evidence", lambda p: p.asr_evidence.pop("segment:2"))])
def test_a_direct_change_reaches_the_next_save(pair, tmp_path, name, change):
    quick, plain = pair
    content(quick)
    change(quick)
    change(plain)
    assert not differences(content(quick), content(plain))
    path = save_project(quick, tmp_path / "again.2byteproj")
    assert not differences(json.loads(json.dumps(load_project(path).to_dict()))[name], content(plain)[name])
