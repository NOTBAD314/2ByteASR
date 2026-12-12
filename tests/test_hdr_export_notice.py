from pathlib import Path
import subprocess

import pytest

from twobyteasr.exports.export_validation import record_completion
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.system.platform_media import ffmpeg_tool


@pytest.mark.parametrize('transfer,fmt,warn', [('smpte2084','yuv420p',True),('arib-std-b67','nv12',True),
                                              ('bt709','yuv420p',False),('smpte2084','yuv420p10le',False)])
def test_export_reports_hdr_to_eight_bit_without_changing_render(tmp_path, transfer, fmt, warn):
    ffmpeg=ffmpeg_tool()
    video=tmp_path/'tagged.mkv'
    subprocess.run([str(ffmpeg),'-loglevel','error','-f','lavfi','-i','color=white:s=64x64:r=25:d=0.2',
                   '-c:v','ffv1','-vf',f'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc','-y',str(video)],check=True,timeout=10)
    job=RenderJob(str(video),'',str(tmp_path/'out.mp4'),RenderSettings(pixel_format=fmt))
    messages=[]
    @record_completion
    def render(ffmpeg, job, progress):
        assert job.settings.pixel_format == fmt
        return 'unchanged'
    assert render(ffmpeg,job,progress=messages.append)=='unchanged'
    assert bool(job.completion_metadata.get('hdr_sources')) is warn
    assert any('HDR' in str(message.get('notice','')) for message in messages) is warn



def test_hdr_notice_visible_on_actual_export_completion(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.exports.studio_render import run_render_job
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.exports.export_timeline import write_export_ass
    ffmpeg=ffmpeg_tool()
    video=tmp_path/'hdr.mkv'
    subprocess.run([str(ffmpeg),'-loglevel','error','-f','lavfi','-i','color=gray:s=64x64:d=0.4',
                    '-c:v','ffv1','-vf','format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
                    '-y',str(video)],check=True,timeout=10)
    app=QApplication.instance() or QApplication([])
    p=SubtitleProject(StudioMedia(str(video),duration_ms=400,width=64,height=64))
    ass=tmp_path/'test.ass'
    write_export_ass(p,ass)
    target=tmp_path/'output.mp4'
    job=RenderJob(str(video),str(ass),str(target),RenderSettings(encoder='libx264',preset='ultrafast',fps=25,
                  width=64,height=64,audio_codec='aac'),duration_seconds=.4)
    messages=[]
    run_render_job(ffmpeg,job,progress=messages.append)
    assert target.is_file() and job.completion_metadata['hdr_sources']==[str(video)]
    w=StudioExportWorkspace(p,str(ass))
    try:
        w._last_job=job
        w.show()
        w._show_success(str(target))
        app.processEvents()
        assert 'HDR' in w.success_meta.text() and w.success_meta.isVisibleTo(w)
        assert w.grab().save(str(tmp_path/'hdr-complete.png'))
    finally:
        w.close()
