"""Bounded packet export on the first real join of a saved Studio recording copy."""
from pathlib import Path
import argparse
import json
import shutil
import sys
import time


def main(path, out):
    import av
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.precise_export import picture_parts, inspect_plan
    assert "tmp" in path.parts and "tmp" in out.parts
    out.mkdir(parents=True)
    project = load_project(path, defer_caption_index=True)
    graph = capture_video_graph(project)
    join = project.video_tracks[0].clips[1].timeline_in_ms
    start = join - 3250
    target = out/"join.mp4"
    job = RenderJob(str(project.media.path),"",str(target),RenderSettings(encoder="h264_nvenc"),
                    start_seconds=start/1000, duration_seconds=7.,video_graph=graph,
                    export_context={"delivery_mode":"auto", "parallel_segments":1})
    ffmpeg = shutil.which("ffmpeg")
    parts = picture_parts(job,graph)
    assert len(parts)==2 and abs(sum(b-a for _,a,b in parts)-7)<.001
    info = {"start_ms":start,"seam_ms":join, "spans":[[a,b] for _,a,b in parts]}
    from twobyteasr.exports.precise_export import probe_streams
    streams, container, _ = probe_streams(ffmpeg, parts[0][0], lambda: False)
    info["source"] = {k:streams[0].get(k) for k in ("codec_name","pix_fmt","avg_frame_rate","r_frame_rate","start_time")}
    try:
        info["plan"]=inspect_plan(ffmpeg,job,graph)
    except ValueError as exc:
        # Keep the original decision. Never label an incompatible source as smart.
        info["plan"]={"strategy":"FULL_RENDER","reason":str(exc)}
    print(info,flush=True)
    (out/"render.json").write_text(json.dumps(info,default=str))
    tick=time.perf_counter()
    run_render_job(ffmpeg,job)
    info["wall_s"]=time.perf_counter()-tick
    info["actual"]=job.completion_metadata.get("packet_export",{})
    with av.open(str(target)) as f:
        probe=f.streams.video[0]
        pictures=[float(frame.pts*frame.time_base) for frame in f.decode(video=0)]
        info.update(frames=len(pictures),duration=f.duration/av.time_base,
                    audio=len(f.streams.audio),max_gap=max(b-a for a,b in zip(pictures,pictures[1:])))
    (out/"render.json").write_text(json.dumps(info,default=str))
    print(json.dumps(info,default=str),flush=True)
    assert abs(info["duration"]-7)<.12 and info["audio"]>0
    assert pictures[0]<.05 and pictures[-1]>6.9 and info["max_gap"]<.06
    if info["plan"]["strategy"]=="SMART_RENDER":
        assert info["actual"].get("strategy")=="SMART_RENDER"


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("project",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    main(args.project.resolve(),args.output.resolve())
