from .test_ready_shard_pipeline import Legacy,create,payload,result
from twobyteasr.recognition.run_context import RuntimeContext,activate_runtime_context

def test_empty_request_completes_beside_speech_and_reopens(tmp_path):
    for attempt in range(2):
        legacy=Legacy()
        with activate_runtime_context(RuntimeContext(requested_language='ja')) as context:
            def process(self,index,version,primary,local):
                assert primary and index==1, "a native empty result is a silent request"
                return result(index,version,primary)
            pipe=create(tmp_path,context,legacy,process)
            try:
                pipe.accept(dict(request_index=0,request_total=2,rows=[]))
                pipe.accept(payload(1))
                assert [r['text'] for r in pipe.ensure_primary({'references':payload(1)['rows']})['references']]==['はい']
                pipe.collect()
                assert pipe.results[0].cues==[] and not pipe.results[0].error
            finally:
                pipe.close()
        if attempt:
            assert any(name=='ready_shard_cache_hit' for name,_,_ in legacy.events)
