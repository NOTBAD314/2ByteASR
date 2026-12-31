"""ASS files are portable and should keep a representable cue boundary, even between video frames."""
from fractions import Fraction
import re

import pytest
from PySide6.QtWidgets import QApplication
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


def stamp(value):
    hours, minutes, seconds, decimals = re.split('[:,.]', value)
    return (3600*int(hours)+60*int(minutes)+int(seconds))*1000+int(decimals.ljust(3,'0'))


@pytest.mark.parametrize('fps', [Fraction(24000,1001), Fraction(30000,1001), Fraction(60), Fraction(36)])
@pytest.mark.parametrize('tag', ['', 'kf'])
def test_whole_events_keep_exact_subtitle_time_after_speed_and_reset(tmp_path, fps, tag):
    app = QApplication.instance() or QApplication([])
    intervals = [(1100,1900), (2200,3800), (4100,4900), (5013,5497)]
    project = SubtitleProject(StudioMedia(str(tmp_path/'media.mp4'), width=320, height=180, duration_ms=6006),
                              cues=[StudioCue('c'+str(i), a, b, '场景'+str(i)) for i,(a,b) in enumerate(intervals)])
    project.validate()
    project.media_pool[0].video_metadata['fps'] = float(fps)
    opts = SubtitleExportOptions(frozenset({'ass','srt'}), karaoke_tag=tag)
    export_subtitle_artifacts(project, tmp_path, 'side', opts)
    srt = (tmp_path/'side.srt').read_text('utf-8-sig')
    ass = (tmp_path/'side.ass').read_text('utf-8-sig')
    times = [(stamp(a),stamp(b)) for a,b in re.findall(r'(\d+:\d+:\d+,\d+) --> (\d+:\d+:\d+,\d+)',srt)]
    assert times == intervals
    lines = [row.split(',',9) for row in ass.splitlines() if row.startswith('Dialogue:')]
    assert len(lines) == len(times)
    for row,(start,end) in zip(lines,times):
        a,b = stamp(row[1]),stamp(row[2])
        if start%10 or end%10:
            assert a<=start<end<=b
            fade = re.search(r'\\fade\(255,0,255,(\d+),(\d+),(\d+),(\d+)\)',row[-1])
            assert fade is not None
            assert [a+int(t) for t in fade.groups()] == [start,start,end,end]
        else:
            assert (a,b)==(start,end)
    assert [(c.start_ms,c.end_ms) for c in project.cues] == times
    app.processEvents()
