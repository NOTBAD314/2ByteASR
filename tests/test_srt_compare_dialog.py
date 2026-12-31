"""The local SRT comparison never enters the support ZIP or the summary."""
import pytest
from PySide6.QtWidgets import QFileDialog
from twobyteasr.projects.srt_diagnostics import compare_srt, comparison_summary
from twobyteasr.diagnostics.support_dialog import open_support_dialog
from tests.test_support_dialog_lifecycle import environment, pump_until


def pair(tmp_path, shifts):
    def write(name, offsets):
        file = tmp_path / name
        file.write_text(''.join(
            f'{n}\n00:00:0{n},{d:03d} --> 00:00:0{n},{d+100:03d}\nprivate {n}\n\n'
            for n, d in enumerate(offsets, 1)), 'utf8')
        return file
    return write('private-a.srt', [0]*4), write('private-b.srt', shifts)


@pytest.mark.parametrize('shifts,pattern,first', [
    ([0]*4, 'same', None), ([100]*4, 'fixed', 1), ([0, 0, 120, 0], 'local', 3),
    ([0, 1, 2, 3], 'possible_drift', 2), ([1, 2], 'unaligned', 1)])
def test_patterns(tmp_path, shifts, pattern, first):
    result = compare_srt(*pair(tmp_path, shifts))
    assert result['pattern'] == pattern
    assert result['first_time_difference'] == first
    assert result['by_row_changes'][-1]['through_row'] == len(shifts)
    assert 'private' not in str(result) + comparison_summary(result)


def test_local_comparison(environment, tmp_path, monkeypatch):
    app, owner, _ = environment
    paths = iter(pair(tmp_path, [0, 2, 2, 0]))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(next(paths)), ''))
    dialog = open_support_dialog(owner)
    try:
        dialog.compare_action.trigger()
        pump_until(lambda: '局部偏移' in dialog.srt_comparison.toPlainText())
        assert '首处时间差异在第 2 条' in dialog.srt_comparison.toPlainText()
        assert 'private' not in dialog.srt_comparison.toPlainText()
        assert '局部偏移' not in dialog.summary.toPlainText()
    finally:
        dialog.close()
