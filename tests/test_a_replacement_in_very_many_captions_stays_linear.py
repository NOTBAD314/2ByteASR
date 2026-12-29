"""「替換 N 處」數改了幾處時，已改的清單只整理一次。

以前每一處都重新整理一次：十萬句裡換六萬句要好幾分鐘，畫面停住不動。這裡數次數，不看時鐘。
"""
import pytest

from tests.test_results_that_come_late_leave_locked_captions_alone import page  # noqa: F401
from tests.test_history_returns_to_every_step import app  # noqa: F401  自動套用的
from twobyteasr.studio.studio_find_replace import TextReplaceBinding, apply_occurrences
from twobyteasr.studio.studio_text_tools import _compile_needle, match_text_entries
from twobyteasr.studio.subtitle_text_targets import text_entries
from twobyteasr.studio.text_edit_submission import TextEditResult


@pytest.mark.parametrize('copies', [1, 40])
def test_the_changed_captions_are_listed_as_often_for_many_places_as_for_one(page, monkeypatch, copies):
    listed = []
    real = TextEditResult.changed.fget
    monkeypatch.setattr(TextEditResult, 'changed', property(lambda self: listed.append(1) or real(self)))
    for cue in page.project.cues:
        cue.text = '今天' * copies
    captions = len(page.project.cues)
    hits = match_text_entries(text_entries(page.project, mode='original'),
                              _compile_needle('今天', case_sensitive=True, whole_word=False, regex=False), '明天')
    assert len(hits) == captions * copies
    told = apply_occurrences(page, hits, title='今天', binding=TextReplaceBinding.capture(page.project))
    assert told == (captions * copies, captions)
    assert {cue.text for cue in page.project.cues} == {'明天' * copies}
    assert len(listed) < 10
