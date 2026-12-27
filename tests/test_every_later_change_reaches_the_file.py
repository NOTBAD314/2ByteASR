"""打開工程後一路改、一路存：每一次存出來的檔案，都要有到那一刻為止的每一項修改，不多也不少。

正式的工作室為了快，只重存「看起來改過」的部分。這裡同一串操作同時套在另一份普通工程上（每次都整份重存），
兩邊的檔案必須相同。操作包括：正式命令、復原、直接改欄位，以及「先拿到物件、存檔之後才改它」。
"""
import copy
import json
import random
import re
from types import SimpleNamespace

import pytest

from tests.test_every_project_field_survives_saving import full_project, lost, project_fields
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import (StudioCue, SubtitleProject, load_project, save_autosave_revision, save_project,
                                                save_project_revision)
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import (add_cue_command, delete_cues_command, merge_cues_command,
                                                 set_cues_timing_offset_command)
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_track_gain import gain_command


@pytest.fixture
def original(tmp_path):
    """什麼都有的工程，再加上二十句字幕。"""
    project = full_project()
    project.cues += [StudioCue(f"line-{n}", 2400 + n * 120, 2500 + n * 120, f"第 {n} 句", "guest", "loud", evidence_refs=["e1"]) for n in range(20)]
    for track in (*project.video_tracks, *project.audio_tracks):
        track.locked = False
    sequence_of(project).video_track_locked = False
    project.studio_state.update(locked_speakers=[], panel=dict(tabs=["文字", "聲音"], width=300))
    project.validate()
    # 第一次打開會把舊格式換成現在的格式；先換好，兩邊才從同一份開始。
    return Studio(save_project(project, tmp_path / "original.2byteproj")).save(tmp_path)


class Studio:
    """像工作室一樣打開：有修訂紀錄，存檔只重存改過的部分。"""

    def __init__(self, path):
        self.project = load_project(path)
        bind_studio_reader(self.project)
        self.store = StudioRevisionStore(self.project)
        state_for(self.project).subscribe(self.store.consume)
        self.page = SimpleNamespace(_revision_store=self.store)
        self.held, self.undo, self.saves = {}, [], 0

    def save(self, folder):
        self.saves += 1
        path = folder / f"studio-{self.saves}.2byteproj"
        return save_project_revision(capture_manual_save(self.page, self.project, self.saves), path, compact=True)[0]

    def autosave(self, folder):
        self.saves += 1
        base = folder / f"recovery-{self.saves}"
        path, _ = save_autosave_revision(self.store.refresh_persistence(self.saves), folder / "studio.2byteproj", base=base)
        content = json.loads(path.read_text("utf-8"))
        recovered = folder / f"recovered-{self.saves}.2byteproj"
        recovered.write_text(json.dumps(content.get("project", content), ensure_ascii=False), "utf-8")
        return recovered


class Plain(Studio):
    """同一份內容，但每次都整份重存。"""

    def __init__(self, path):
        self.project = copy.deepcopy(load_project(path))
        assert type(self.project) is SubtitleProject
        self.held, self.undo, self.saves = {}, [], 0

    def save(self, folder):
        self.saves += 1
        return save_project(copy.deepcopy(self.project), folder / f"plain-{self.saves}.2byteproj")

    autosave = save


def command(make):
    def run(side, n):
        made = make(side.project, n)
        if made is not None:
            made.redo()
            side.undo.append(made)
    return run


def take_back(side, _n):
    if side.undo:
        side.undo.pop().undo()


def hold(name, find):
    """先拿到工程裡的一個物件，之後（可能已經存過檔）才改它。"""
    return lambda side, _n: side.held.__setitem__(name, find(side.project))


def change_held(name, change):
    return lambda side, n: change(side.held[name], n) if name in side.held else None


def line(project, n):
    return project.cues[n % len(project.cues)]


def joined(project, n):
    rows = sorted(project.cues, key=lambda cue: cue.start_ms)
    at = n % (len(rows) - 1)
    return merge_cues_command(project, (rows[at].id, rows[at + 1].id))


COMMANDS = {
    "新增一句": command(lambda p, n: add_cue_command(p, StudioCue(f"new-{n}", 100 + n, 160 + n, f"插入 {n}"))),
    "刪除一句": command(lambda p, n: delete_cues_command(p, (line(p, n).id,))),
    "合併兩句": command(joined),
    "移動一句": command(lambda p, n: set_cues_timing_offset_command(p, (line(p, n).id,), 7 + n % 5)),
    "切開": command(lambda p, n: playhead_edit_command(p, "split", 1200 + n)),
    "刪掉一段": command(lambda p, n: ripple_ranges_command(p, [(3000 + n, 3040 + n)])),
    "調整音量": command(lambda p, n: gain_command(p, p.audio_tracks[0].id, -(n % 20) - 1)),
    "復原": take_back,
}
DIRECT = {
    "render_settings": lambda s, n: s.project.render_settings.update(play_res_x=1000 + n),
    "effects": lambda s, n: s.project.effects.setdefault("fade", {}).update(duration=n),
    "style_recipes": lambda s, n: s.project.style_recipes.update(extra=dict(name=str(n))),
    "glossary_ids": lambda s, n: s.project.glossary_ids.append(f"glossary-{n}"),
    "edit_history": lambda s, n: s.project.edit_history.append(dict(operation="note", n=n)),
    "original_outputs": lambda s, n: s.project.original_outputs.update(txt=f"{n}.txt"),
    "report_path": lambda s, n: setattr(s.project, "report_path", f"{n}.json"),
    "asr_evidence": lambda s, n: s.project.asr_evidence.update({f"e{n}": dict(text=str(n))}),
    "studio_state": lambda s, n: s.project.studio_state.update(playhead_ms=n),
    "studio_state 內層": lambda s, n: s.project.studio_state["panel"]["tabs"].append(str(n)),
    "studio_state 刪除": lambda s, n: s.project.studio_state.pop("panel" if n % 3 == 0 else "nothing", None) and s.project.studio_state.update(panel=dict(tabs=[], width=n)),
    "generation_metadata": lambda s, n: s.project.generation_metadata["translations"].update({f"line-{n % 20}": f"line {n}"}),
    "speakers": lambda s, n: setattr(s.project.speakers[0], "name", f"來賓 {n}"),
    "styles": lambda s, n: setattr(s.project.styles[1], "font_size", 40.0 + n),
    "media": lambda s, n: setattr(s.project.media, "fingerprint", f"print-{n}"),
    "media_pool": lambda s, n: s.project.media_pool[0].audio_metadata.update(codec=str(n)),
    "video_tracks": lambda s, n: setattr(s.project.video_tracks[0].clips[0].transform, "scale_x", 1 + n / 1000),
    "audio_tracks": lambda s, n: setattr(s.project.audio_tracks[0], "name", f"人聲 {n}"),
    "cues": lambda s, n: setattr(line(s.project, n), "text", f"直接改 {n}"),
    "markers": lambda s, n: setattr(sequence_of(s.project).markers[0], "label", f"重點 {n}"),
}
HELD = {
    "字幕": (lambda p: p.cues[3], lambda cue, n: setattr(cue, "text", f"後來才改 {n}")),
    "樣式": (lambda p: p.styles[1], lambda style, n: setattr(style, "outline_width", n / 7)),
    "面板": (lambda p: p.studio_state["panel"], lambda panel, n: panel.update(width=n)),
    "片段": (lambda p: p.video_tracks[0].clips[0], lambda clip, n: clip.effects.update(note=n)),
    "辨識結果": (lambda p: p.asr_evidence["e1"], lambda row, n: row.update(text=f"辨識 {n}")),
    "翻譯": (lambda p: p.generation_metadata["translations"], lambda rows, n: rows.update({"cue-1": f"First {n}"})),
}
STEPS = {**COMMANDS, **{f"直接改 {name}": step for name, step in DIRECT.items()},
         **{f"先拿著 {name}": hold(name, find) for name, (find, _change) in HELD.items()},
         **{f"再改 {name}": change_held(name, change) for name, (_find, change) in HELD.items()}}


def both(sides, name, n):
    for side in sides:
        STEPS[name](side, n)


MADE_UP = re.compile(r"(?<=-)[0-9a-f]{12,40}\b")


def content(path):
    """檔案內容；切開時隨機產生的編號改成「第幾個出現」，兩份工程才能比。

    「哪一段從哪一段切出來」的紀錄沒有固定順序，還會提到已經不在的片段：只比還在的片段，不在的一律叫 gone。
    """
    fields = project_fields(load_project(path))
    lineage, names = fields["edit_sequence"].pop("segment_lineage", {}), {}
    text = json.dumps(fields, ensure_ascii=False)
    fields = json.loads(MADE_UP.sub(lambda found: names.setdefault(found[0], f"new{len(names)}"), text))
    known = lambda name: MADE_UP.sub(lambda found: names.get(found[0], "gone"), name)
    fields["lineage"] = {known(key): sorted(map(known, rows)) for key, rows in lineage.items() if not known(key).endswith("gone")}
    return fields


def assert_same_file(sides, folder, story, how="save"):
    studio, plain = (content(getattr(side, how)(folder)) for side in sides)
    assert lost(plain, studio) == [] and lost(studio, plain) == [], story


# 自動存檔只保證正式命令的修改；沒有經過命令的直接改動，由手動儲存負責整份比對（capture_manual_save 的說明）。
@pytest.mark.parametrize("name, how", [(name, "save") for name in STEPS] + [(name, "autosave") for name in COMMANDS])
def test_one_change_between_two_saves(original, tmp_path, name, how):
    sides = Studio(original), Plain(original)
    before = content(original)
    story = ["先拿著 " + name[3:]] if name.startswith("再改") else ["切開"] if name == "復原" else []
    for step in story:
        both(sides, step, 5)
    assert_same_file(sides, tmp_path, story, how)
    both(sides, name, 6)
    assert_same_file(sides, tmp_path, [*story, name], how)
    if not name.startswith("先拿著") and name != "復原":
        assert content(tmp_path / "plain-2.2byteproj") != before, "這一步要真的有改到東西"


@pytest.mark.parametrize("seed", range(12))
def test_a_long_session_with_saves_in_between(original, tmp_path, seed):
    pick, sides, story = random.Random(seed), (Studio(original), Plain(original)), []
    # 一半的工作階段只用正式命令：這時工作室從頭到尾都走最快的存檔路徑。
    names = [*COMMANDS] if seed % 2 else [*STEPS]
    for _ in range(25):
        name, n = pick.choice(names), pick.randrange(1, 900)
        story.append((name, n))
        both(sides, name, n)
        if pick.random() < .3:
            story.append("存檔")
            assert_same_file(sides, tmp_path, story, pick.choice(["save", "autosave"]) if seed % 2 else "save")
    assert_same_file(sides, tmp_path, story)
