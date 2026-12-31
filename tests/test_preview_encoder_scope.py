"""A preview is a second output. Check the producer and both stored streams."""
from pathlib import Path

import av
from PySide6.QtWidgets import QApplication

from tests.test_delta_export import decoded, make_job, sample
from twobyteasr.exports import delta_export, export_preview
from twobyteasr.exports.smart_render import render_studio_job
from twobyteasr.exports.studio_render import run_render_job
from twobyteasr.system.platform_media import ffmpeg_tool


def test_preview_mp4_scope(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    project, _ = sample(tmp_path)

    class Observer:
        def consume(self, frame):
            pass

    observer = Observer()

    def encode(label, visible):
        target = tmp_path / (label + ".mp4")
        preview = tmp_path / (label + ".nut")
        job = make_job(project, target, "B")
        observer._export_preview_visible = visible
        job.preview_callback = observer.consume
        commands = {}

        class LocalNUT:
            # Replace only the TCP destination, leaving FFmpeg's real split,
            # rawvideo encoder, muxer and first segment intact.
            def __init__(self, callback, *args, **kwargs):
                assert callback == observer.consume
                self.url = str(preview)

            def close(self):
                pass

        def capture(event, detail):
            if event == "parallel_video_command":
                commands[detail["segment"]] = detail["command"]

        monkeypatch.setattr(export_preview, "ExportPreview", LocalNUT)
        render_studio_job(ffmpeg_tool(), job, run_render_job, trace=capture)
        assert preview.exists() == (visible and 0 in commands)
        if preview.exists():
            with av.open(str(preview)) as stream:
                frames = list(stream.decode(video=0))
                assert frames and all(f.format.name == "bgra" for f in frames)
                print("NUT frames", len(frames), frames[0].width, frames[0].height)
        for i, cmd in sorted(commands.items()):
            dest = next(j for j, s in enumerate(cmd) if Path(s).name == f"segment-{i:03}.mp4")
            pos = cmd.index("-x264-params")
            print(label, i, cmd[cmd.index("-c:v"):], flush=True)
            assert cmd.count("-x264-params") == 1 and cmd[pos + 1] == "cpu-independent=1"
            assert cmd.index("libx264") < pos < dest
            assert cmd[cmd.index("-crf") + 1] == "19"
            assert cmd[cmd.index("-g") + 1] == "60"
            if visible and i == 0:
                assert dest < cmd.index("rawvideo") and cmd[-1] == str(preview)
            else:
                assert dest == len(cmd) - 1
        return commands, job.completion_metadata["delta"], decoded(target)

    first, _, pixels = encode("visible", True)
    assert set(first) == {0, 1, 2}
    hit, receipt, again = encode("hidden-hit", False)
    assert not hit and len(receipt["reused"]) == 3 and again == pixels
    with monkeypatch.context() as previous:
        previous.setattr(delta_export, "_X264_OUTPUT_SCOPE", None)
        cold, _, hidden = encode("legacy-key", False)
        assert set(cold) == {0, 1, 2} and hidden == pixels
    restored, receipt, final = encode("visible-rebuild", True)
    assert set(restored) == {0, 1, 2} and not receipt["reused"]
    assert receipt["audio"] == "复用音轨" and final == pixels
