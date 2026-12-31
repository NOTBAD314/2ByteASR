"""Only the acoustic/model replies are fixtures; use the product queue and writer."""
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

from scripts.verify_document_matched import fixture
from twobyteasr.acceptance.synthetic_queue import FakeLegacy, FakePipeline
from twobyteasr.projects.studio_project import StudioCue, SubtitleProject, save_project
from twobyteasr.recognition import cache
from twobyteasr.recognition.recognition_input import attach_timeline_result
from twobyteasr.recognition.recognition_result import stamp_result, committed_result_reference
from twobyteasr.recognition.service import RunOptions
from tests.test_ready_shard_pipeline import Legacy, create, result


def material(home):
    movie = home/'silent.mp4'
    subprocess.run([os.environ['TWOBYTEASR_FFMPEG'],'-nostdin','-v','error','-n','-f','lavfi',
                    '-i','color=c=teal:size=320x180:rate=25:duration=8','-f','lavfi','-i',
                    'anullsrc=d=8:r=48000:cl=stereo','-c:v','libx264','-threads','2','-preset',
                    'ultrafast','-g','25','-c:a','aac',str(movie)],timeout=15,check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    data = fixture(str(movie),1,2)
    data['cues'] = []
    data['media']['duration_ms'] = data['media_pool'][0]['duration_ms'] = 8000
    data['edit_sequence']['source_duration_ms'] = 8000
    return movie,Path(save_project(SubtitleProject.from_dict(data),home/'live.2byteproj'))


class LocalRecognizer(FakeLegacy,Legacy):
    run_event_observer = staticmethod(cache.run_event_observer)
    record_run_event = staticmethod(cache.record_run_event)

    def __init__(self,home):
        super().__init__(home)
        self.CACHE_ROOT = home/'cache'
        self.CACHE_ROOT.mkdir(exist_ok=True)


def options(snapshot):
    config = dict(models=dict(primary_asr_backend='crisp_asr',firered_asr_backend='off',
                              qwen_asr_backend='off'),switches=dict(enable_ai_polish=False,use_ai_grouping=False))
    return RunOptions(recognition_language='zh',studio_project_path=snapshot['project_path'],
                      recognition_snapshot_json=json.dumps(snapshot),settings_snapshot_json=json.dumps(config))


class Shards(FakePipeline):
    def __init__(self, wait=lambda i:None):
        super().__init__()
        self.wait = wait
        self.calls = []

    def process_media(self,media_path,file_index,file_total,legacy,runtime_context):
        ctx = runtime_context
        def process(graph,index,version,primary,local):
            self.calls.append(index)
            part = result(index,version,primary)
            part.cues[0].start = primary[0]['start']
            part.cues[0].end = primary[0]['end']
            part.translation = {}
            return part
        graph = create(legacy.CACHE_ROOT,ctx,legacy,process)
        ctx.long_pipeline = graph
        try:
            for i in (1,2,0):
                row = dict(start=i*2+.2,end=i*2+1.6,speaker='S00',text=['第一段','中段剪輯','第三段'][i])
                graph.accept(dict(request_index=i,request_total=3,rows=[row]))
                for future in graph.futures.values():
                    future.result(timeout=8)
                self.wait(i)
            cues,_ = graph.collect()
        finally:
            graph.close()
            ctx.long_pipeline = None
        project = SubtitleProject.from_dict(ctx.recognition_snapshot['project'])
        project.cues = [StudioCue(str(c.cue_id),round(c.start*1000),round(c.end*1000),c.text) for c in cues]
        final = attach_timeline_result(project,ctx.recognition_snapshot)
        target = Path(ctx.studio_project_path)
        target.parent.mkdir(parents=True,exist_ok=True)
        stamp_result(final,target,job_id=ctx.job_id,media_identity=ctx.media_identity)
        save_project(final,target)
        ctx.committed_result_ref.update(committed_result_reference(final,target))
        return super().process_media(media_path,file_index,file_total,legacy)

