"""工程的處理紀錄：畫面說得出名字的每一種工作、結果與來源，記下之後都要看得到。

紀錄端和畫面端各有一份名單；少一個，那種工作就無聲地從歷史頁消失。
"""
import pytest

from twobyteasr import runtime_paths
from twobyteasr.app import project_stage_summary as page
from twobyteasr.storage import project_stage_history as history


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "not there yet"))
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", str(tmp_path / "not there yet" / "2ByteASR"))
    monkeypatch.setattr(runtime_paths, "_CACHE", None)
    return tmp_path


def shown(project, limit=16):
    """歷史頁上每一列的（處理階段、狀態、來源、結果數量），新的在前。"""
    rows, _more = history.stage_page(project, limit=limit).result(20)
    model = page._ReceiptsModel(None)
    model.replace(rows)
    return [tuple(model.data(model.index(row, column)) for column in range(1, 5)) for row in range(model.rowCount())]


def record(*args, **kwargs):
    written = history.record_stage(*args, **kwargs)
    if written is not None:
        written.result(20)
    return written is not None


@pytest.mark.parametrize("stage", sorted(page._LABELS))
def test_every_kind_of_work_can_be_found_in_the_history(home, stage):
    assert record("p", stage, "completed", cues=3)
    assert shown("p") == [(page._LABELS[stage], "完成", "—", "字幕 3")]
    assert [row["stage"] for row in history.latest_stages("p").result(20)] == [stage]


@pytest.mark.parametrize("outcome", sorted(page._OUTCOMES))
def test_every_outcome_is_shown_as_it_was(home, outcome):
    assert record("p", "translation", outcome)
    assert shown("p") == [("翻译", page._OUTCOMES[outcome], "—", "")]


@pytest.mark.parametrize("source", sorted(page._SOURCES))
def test_every_source_is_named(home, source):
    assert record("p", "recognition", "completed", source=source)
    assert shown("p")[0][2] == page._SOURCES[source]


@pytest.mark.parametrize("project, stage, outcome", [("", "export", "completed"), (None, "export", "completed"),
                                                    ("p", "export", "fine"), ("p", "cooking", "completed")])
def test_what_nobody_could_read_is_not_recorded(home, project, stage, outcome):
    assert not record(project, stage, outcome)
    assert shown("p") == [] and history.recent_stages("p").result(20) == []


def test_only_plain_counts_and_known_sources_are_kept(home):
    """紀錄不含內容：文字、路徑、奇怪的來源都不會寫進去。"""
    assert record("p", "export", "partial", source="D:/video.mp4", cues=2, tracks=0, title="秘密", failed=-1, media=1.5, clips=True,
                  **{"字幕 path": 4})
    assert record("p", "export", "partial", source=["youtube"], cues=2)
    first, second = history.recent_stages("p").result(20)
    assert first == {"stage": "export", "outcome": "partial", "counts": {"cues": 2}}
    assert second == {"stage": "export", "outcome": "partial", "counts": {"cues": 2, "tracks": 0}}


def test_pages_follow_on_without_a_gap_or_a_repeat(home):
    for number in range(1, 8):
        record("p", "export", "completed", cues=number)
        record("other project", "export", "failed", cues=99)
    seen, before = [], None
    while True:
        rows, before = history.stage_page("p", before, limit=3).result(20)
        seen.append([row["counts"]["cues"] for row in rows])
        if before is None:
            break
    assert seen == [[7, 6, 5], [4, 3, 2], [1]]
    full, more = history.stage_page("p", limit=7).result(20)
    assert len(full) == 7 and more is None, "剛好一頁時沒有下一頁"


def test_the_first_look_at_a_new_computer_is_empty_and_leaves_nothing(home):
    assert shown("p") == [] and history.latest_stages("p").result(20) == [] and not list(home.iterdir())


@pytest.mark.parametrize("asked, given", [(0, 1), (1, 1), (2, 2), (64, 64), (1000, 64)])
def test_a_page_has_a_sensible_size(home, asked, given):
    for number in range(66):
        history.record_stage("p", "export", "completed", cues=number)
    assert len(shown("p", asked)) == given and len(history.recent_stages("p", asked).result(20)) == given


ROUTES = {"qwen_local": "qwen_local", "qwen3-asr": "qwen_local", "qwen_ultra_aligner": "qwen_ultra_aligner",
          "qwen_aligner": "qwen_aligner", "qwen3-aligner": "qwen_aligner", "mfa_aligner": "mfa_aligner", "moss": "moss",
          "firered_aed": "firered_aed", "paraformer": "paraformer", "whisper_turbo": "whisper", "api": "cloud_asr"}


@pytest.mark.parametrize("model, name", ROUTES.items())
@pytest.mark.parametrize("field", ["backend", "model_id"])
def test_the_model_that_really_ran_is_named(model, name, field):
    ran = {"role": "asr", "completed": 3, field: model}
    assert history.model_execution_receipt({"a": ran}, "asr") == ("completed", name)
    assert name in page._SOURCES


@pytest.mark.parametrize("rows, expected", [
    ({}, ("", "")), (None, ("", "")),
    ({"a": "not a row"}, ("", "")),
    ({"a": {"role": "asr", "backend": "moss"}}, ("", "")),
    ({"a": {"role": "aligner", "completed": 1, "backend": "moss"}}, ("", "")),
    ({"a": {"role": "asr", "failed": 1, "backend": "moss"}}, ("failed", "moss")),
    ({"a": {"role": "asr", "failed": 1, "completed": 2, "backend": "moss"}}, ("partial", "moss")),
    ({"a": {"role": "asr", "failed": 1, "backend": "moss"}, "b": {"role": "asr", "completed": 1, "backend": "api"}}, ("partial", "cloud_asr")),
    ({"a": {"role": "asr", "completed": 1, "backend": "moss"}, "b": {"role": "asr", "completed": 1, "backend": "api"}}, ("completed", "multiple_backends")),
    ({"a": {"role": "asr", "completed": 1, "backend": "moss"}, "b": {"role": "asr", "completed": 1, "backend": "someone's own"}}, ("completed", "")),
    ({"a": {"role": "asr", "completed": 1}}, ("completed", "")),
])
def test_what_ran_is_told_without_guessing(rows, expected):
    assert history.model_execution_receipt(rows, "asr") == expected
