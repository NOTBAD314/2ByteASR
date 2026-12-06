from fractions import Fraction

import av
import numpy as np

from twobyteasr.playback.cut_preview import CutRun, PrimaryCutPreview
from twobyteasr.playback.rolling_prefetch import DecoderPair, Graph, Schedule


def test_first_changed_sample_accounts_for_asset_audio_gain_and_cut():
    left = CutRun("source", 0, 500, 0, 0.)
    right = CutRun("source", 750, 1250, 0, 0.)
    def plan(runs, ids):
        return Schedule(Graph("project", 4, PrimaryCutPreview("V", tuple(runs), 1000), tuple(ids)))
    a = plan([left, right], ["a", "a"])
    b = plan([left, CutRun("source", 750, 1250, 1, 0.)], ["a", "a"])
    assert a.first_difference(b, 123, 48000) == 24000
    assert a.first_difference(b, 0, 24000) is None
    assert a.first_difference(plan([left, right], ["b", "a"]), 123, 48000) == 123
    split = plan([CutRun("source", 0, 250, 0, 0.), CutRun("source", 250, 500, 0, 0.), right], ["a"]*3)
    assert a.first_difference(split, 17, 48000) is None


def test_repeated_identical_source_run_rewinds_and_preserves_raw_pts(tmp_path):
    path = tmp_path/"source.mov"
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libx264", rate=30)
        stream.width, stream.height, stream.pix_fmt = 80, 60, "yuv420p"
        for i in range(30):
            frame = av.VideoFrame.from_ndarray(np.full((60, 80, 3), i*6, np.uint8), format="rgb24")
            out.mux(stream.encode(frame))
        out.mux(stream.encode())
    run = CutRun(str(path), 0, 500, None, 0.)
    schedule = Schedule(Graph("p", 7, PrimaryCutPreview("v", (run, run), 1000), ("a", "a")))
    pair = DecoderPair(80, 60, 800)
    try:
        for i in range(60):
            block = pair.block(schedule, i*800, lambda:False)
            v = block.picture
            assert (v.project_id, v.revision, v.media_id, v.stream_id) == ("p", 7, "a", 0)
            assert v.source_pts*v.time_base == Fraction((i%30)//2, 30)
            assert sum(a.count for a in block.audio) == 800
            assert all(a.revision == 7 and a.sample_index == i*800 for a in block.audio)
    finally:
        pair.close()


def test_raw_matroska_preserves_bt709_colour_and_exact_samples(tmp_path):
    from twobyteasr.playback.rolling_prefetch import Picture, Sound, Quantum
    from twobyteasr.playback.rolling_raw import RawMux
    color = np.array([199, 78, 49], np.uint8)
    pixels = np.empty((90, 160, 3), np.uint8)
    pixels[:] = color
    f = av.VideoFrame.from_ndarray(pixels, format="rgb24").reformat(format="yuv420p", dst_colorspace="ITU709", dst_color_range="MPEG")
    sound = np.arange(1600, dtype="<f4").reshape(2, 800)/1600
    output = tmp_path/"raw.mkv"
    with av.open(str(output), "w", format="matroska", options={"live":"1", "cluster_time_limit":"1"}) as out:
        mux = RawMux(out, 160, 90, 60, True)
        for i in range(3):
            p = Picture("project", 2, "asset", 0, 11, Fraction(1, 30), 800*i, f)
            block = Quantum(p, (Sound(2, i*800, 123+i*800, 800, sound),), (i+1)*800)
            mux.picture(p, i*800, 800)
            mux.sound(block, i*800)
    with av.open(str(output)) as container:
        frames = list(container.decode(video=0))
        assert len(frames) == 3 and container.streams.video[0].codec_context.name == "rawvideo"
        for frame in frames:
            assert (frame.colorspace, frame.color_range, frame.color_primaries, frame.color_trc) == (1, 1, 1, 1)
            rgb = frame.to_ndarray(format="rgb24")[30, 60].astype(int)
            assert np.max(np.abs(rgb-color)) <= 5
    with av.open(str(output)) as container:
        got = b"".join(frame.to_ndarray().tobytes() for frame in container.decode(audio=0))
    assert got == np.ascontiguousarray(sound.T).tobytes()*3


def test_each_live_cluster_is_decodable_before_the_next_picture():
    import io
    from twobyteasr.playback.rolling_prefetch import Picture
    from twobyteasr.playback.rolling_raw import RawMux
    target=io.BytesIO()
    mux=RawMux.live_video(target,64,48,60)
    for i in range(2):
        data=np.zeros((48,64,3),np.uint8);data[:,:,i]=205
        frame=av.VideoFrame.from_ndarray(data,format="rgb24").reformat(format="yuv420p",dst_colorspace="ITU709")
        picture=Picture("project",9,"asset",0,i,Fraction(1,30),i*1600,frame)
        assert mux.picture(picture,i*1600,800,repeat=False)
        end=target.tell()
        assert not mux.picture(picture,i*1600+800,800,repeat=False)
        assert target.tell()==end
        with av.open(io.BytesIO(target.getvalue())) as output:
            frames=list(output.decode(video=0))
        assert len(frames)==i+1
        assert frames[-1].colorspace==frames[-1].color_range==1
        assert abs(float(frames[-1].pts*frames[-1].time_base)-i/30)<.001
        assert np.max(np.abs(frames[-1].to_ndarray(format="rgb24")[15,10].astype(int)-data[15,10]))<6
