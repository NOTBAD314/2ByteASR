from types import SimpleNamespace as NS

from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin


class CountedLane(list):
    scans = 0

    def __iter__(self):
        self.scans += 1
        return super().__iter__()


def test_selected_clip_always_reads_the_current_lane():
    page = StudioVideoFlowMixin()
    clips = CountedLane(NS(id=str(i)) for i in range(5000))
    track = NS(id="V1", clips=clips)
    page.project = NS(video_tracks=[track])
    page.timeline = NS(selected_video_track_id="V1", selected_video_clip_id="")
    assert page._selected_video_clip() == (track, None)
    assert clips.scans == 0
    page.timeline.selected_video_clip_id = "4999"
    for _ in range(28):
        assert page._selected_video_clip()[1] is clips[-1]
    assert clips.scans == 1
    clips[-1] = NS(id="4999", effects={"changed": True})
    assert page._selected_video_clip()[1] is clips[-1]
    clips.pop(0)
    assert page._selected_video_clip()[1] is clips[-1]
    item = clips.pop()
    assert page._selected_video_clip() == (track, None)
    clips.insert(0, item)
    assert page._selected_video_clip()[1] is item
    page.project = NS(video_tracks=[NS(id="V1", clips=[NS(id="4999")])])
    assert page._selected_video_clip()[1] is page.project.video_tracks[0].clips[0]
    page.timeline.selected_video_track_id = "V2"
    assert page._selected_video_clip() == (None, None)
