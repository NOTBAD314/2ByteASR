import hashlib
import json
import sys
from types import SimpleNamespace

import numpy as np

from twobyteasr.recognition.resident_protocol import Weights
from twobyteasr.recognition.worker_pcm import firered_samples, request_windows, with_task_pcm


def test_mapped_task_ranges_are_proved_and_do_not_survive_the_call(tmp_path):
    import wave
    audio = np.linspace(-1,1,800,dtype="<f4")
    np.save(tmp_path/"all.npy",audio)
    task = np.load(tmp_path/"all.npy",mmap_mode="r")[120:720]
    clip = task[160:320]
    manifest = tmp_path/"manifest.json"
    sha = hashlib.sha256(memoryview(clip)).hexdigest()
    def qwen(digest):
        manifest.write_text(json.dumps({"jobs":[dict(segment_id=1,start=.01,samples=len(clip),pcm_sha256=digest)]}))
        return request_windows(manifest,"qwen")
    assert with_task_pcm(task,qwen,sha)["1"]["sample_offset"]==280
    assert not qwen(sha) and not with_task_pcm(task,qwen,"wrong")
    expected = np.rint(clip*32767).astype("<i2")
    path = tmp_path/"old.wav"
    def wav(value):
        with wave.open(str(path),"wb") as f:
            f.setparams((1,2,16000,0,"NONE","NONE"));f.writeframes(value.tobytes())
    wav(expected)
    job = dict(segment_id=1,offset=.01,path=str(path))
    manifest.write_text(json.dumps({"jobs":[job]}))
    overlay = with_task_pcm(task,request_windows,manifest,"firered")["1"]
    rate,samples = firered_samples(dict(job,**overlay))
    assert rate==16000 and not samples.flags.writeable and np.array_equal(samples,expected)
    wav(-expected)
    assert not with_task_pcm(task,request_windows,manifest,"firered")
    assert not with_task_pcm(task[::2],qwen,sha)


def test_real_qwen_worker_reuses_weights_and_restores_task_controls(tmp_path,monkeypatch):
    import qwen_asr_worker as worker
    from twobyteasr import model_integrity, read_only_weights
    from twobyteasr.recognition import qwen_runtime_compat
    torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda:True,is_bf16_supported=lambda:False,empty_cache=lambda:None),
                            float16="fp16",__version__="fixture")
    monkeypatch.setitem(sys.modules,"torch",torch)
    monkeypatch.setattr(qwen_runtime_compat,"prepare_qwen_import",lambda:None)
    monkeypatch.setattr(model_integrity,"verify_model_files",lambda *a,**kw:None)
    monkeypatch.setattr(read_only_weights,"load",lambda torch,load,*args,**kw:(load(),"fixture"))
    contexts=[]
    class Model:
        def __init__(self):
            self.max_new_tokens=512
            self.model=SimpleNamespace(dtype="fp16")
        def transcribe(self, *, audio, context, language, return_time_stamps):
            assert not audio[0][0].flags.writeable
            contexts.append((context[0],len(audio[0][0]),language[0]))
            return [SimpleNamespace(text=context[0],language=language[0])]
    loads=[]
    def load(*a,**kw):
        model=Model();loads.append(model);return model
    monkeypatch.setitem(sys.modules,"qwen_asr",SimpleNamespace(Qwen3ASRModel=SimpleNamespace(from_pretrained=load)))
    pcm=np.linspace(0,1,1000,dtype="<f4")
    source=tmp_path/"all.npy";np.save(source,pcm)
    cache=Weights()
    for i,context in enumerate(("第一位说话人","another")):
        start=i*300
        job=dict(segment_id=i,context=context,sample_offset=start,samples=300,path=str(source),
                 start=0,end=300/16000,pcm_sha256=hashlib.sha256(memoryview(pcm[start:start+300])).hexdigest())
        manifest=tmp_path/"in.json";out=tmp_path/f"out-{i}.json"
        policy=dict(version="qwen-worker-shared-float32-v1",audio_format="float32-mono-npy-v1",
                    batch_size=1,max_new_tokens=512,sample_rate=16000,language="Chinese")
        manifest.write_text(json.dumps(dict(jobs=[job],policy=policy)),"utf8")
        monkeypatch.setattr(sys,"argv",["qwen_asr_worker.py","--manifest",str(manifest),"--output",str(out),"--model-dir",str(tmp_path)])
        worker.main(cache)
        assert json.loads(out.read_text("utf8"))["results"][0]["text"]==context
        assert loads[0].max_new_tokens==512
    assert len(loads)==1 and contexts==[("第一位说话人",300,"Chinese"),("another",300,"Chinese")]


def test_real_moss_task_wrapper_releases_hooks_and_speaker_context(tmp_path,monkeypatch):
    import moss_worker as worker
    class Registry:
        _global_mapping = {"sdpa":"original"}
        @classmethod
        def register(cls,name,value):
            cls._global_mapping[name]=value
    class Encoder:
        def forward(self):
            return "original"
    encoder = Encoder()
    config=SimpleNamespace(_attn_implementation="sdpa")
    model=SimpleNamespace(model=SimpleNamespace(whisper_encoder=encoder),
                          config=SimpleNamespace(_attn_implementation="sdpa",text_config=config,audio_config=config))
    processor=SimpleNamespace(feature_extractor=SimpleNamespace(sampling_rate=16000))
    sdpa=SimpleNamespace(use_gqa_in_sdpa="original")
    monkeypatch.setitem(sys.modules,"transformers",SimpleNamespace(AttentionInterface=Registry,__version__="fixture",
        AutoProcessor=SimpleNamespace(from_pretrained=lambda *a,**kw:processor)))
    monkeypatch.setitem(sys.modules,"transformers.integrations",SimpleNamespace(sdpa_attention=sdpa))
    monkeypatch.setitem(sys.modules,"torch",SimpleNamespace(__version__="fixture"))
    monkeypatch.setitem(sys.modules,"moss_transcribe_diarize",SimpleNamespace(parse_transcript=lambda t:t))
    monkeypatch.setitem(sys.modules,"moss_transcribe_diarize.inference_utils",SimpleNamespace(
        build_transcription_messages=lambda path,prompt:[prompt],load_audio_item=lambda *a,**kw:None))
    monkeypatch.setenv("HF_MODULES_CACHE",str(tmp_path))
    monkeypatch.setattr(worker,"resolve_device",lambda *a:("cpu","cpu","fp32"))
    monkeypatch.setattr(worker,"DeviceOps",lambda *a:SimpleNamespace(empty_cache=lambda:None,reset_peak=lambda:None,
        cuda=False,peak_gb=lambda:0,memory_fields=lambda:{}))
    monkeypatch.setattr(worker,"resolve_model",lambda requested,root:requested)
    monkeypatch.setattr(worker,"_vendored_verify_model_files",lambda *a,**kw:None)
    loads=[]
    def load(*args):
        loads.append(1)
        return model,"stub"
    monkeypatch.setattr(worker,"load_model",load)
    def prefill(*args):
        assert sdpa.use_gqa_in_sdpa=="original"
        sdpa.use_gqa_in_sdpa="new"
    def decode(*args):
        assert Registry._global_mapping["sdpa"]=="original"
        Registry.register("sdpa","new")
        return {}
    monkeypatch.setattr(worker,"install_prefill_attention_policy",prefill)
    monkeypatch.setattr(worker,"install_decode_attention",decode)
    def windows(model,processor,audio,messages,device,dtype,progress,receipt,payload,parse,out):
        assert not audio.flags.writeable and not payload["chunks"] and not receipt["retries"]
        assert encoder.forward()=="original" and not hasattr(encoder,"_twobyteasr_original_forward")
        encoder.forward=lambda:payload["title"]
        encoder._twobyteasr_original_forward=encoder.forward
        payload["chunks"].append({"speaker":payload["title"]})
        receipt["complete"]=True
    monkeypatch.setattr(worker,"run_windows",windows)
    array=np.arange(600,dtype="<f4")
    path=tmp_path/"task.npy";np.save(path,array)
    weights=Weights()
    for i in range(2):
        out=tmp_path/f"result-{i}.json";title=f"S{i}"
        monkeypatch.setattr(sys,"argv",["moss_worker.py","--audio",str(path),"--model","fixture","--title",title,
            "--device","cpu","--output",str(out),"--sample-offset",str(100*i),"--sample-count","100"])
        worker.main(weights)
        value=json.loads(out.read_text("utf8"))
        assert value["chunks"]==[{"speaker":title}]
        assert value["execution"]["task_audio_fingerprint"]==worker.audio_fingerprint(array[100*i:100*i+100],16000)
        assert Registry._global_mapping["sdpa"]==sdpa.use_gqa_in_sdpa=="original"
        assert encoder.forward()=="original" and not hasattr(encoder,"_twobyteasr_original_forward")
    assert len(loads)==1


def test_real_firered_handler_separates_receipts_and_unhooks_model(tmp_path,monkeypatch):
    import firered_aed_worker as worker
    from twobyteasr import model_integrity, read_only_weights
    from twobyteasr.recognition import native_tokenizer_paths
    torch=SimpleNamespace(cuda=SimpleNamespace(is_available=lambda:False,is_bf16_supported=lambda:False,
                                              OutOfMemoryError=MemoryError),backends=SimpleNamespace())
    monkeypatch.setitem(sys.modules,"torch",torch)
    monkeypatch.setitem(sys.modules,"kaldiio",SimpleNamespace(load_mat=lambda path:None))
    monkeypatch.setattr(native_tokenizer_paths,"prepare_sentencepiece_unicode_paths",lambda:None)
    monkeypatch.setattr(model_integrity,"verify_model_files",lambda *a,**kw:None)
    monkeypatch.setattr(worker,"_install_forced_align_dtype_probe",lambda torch:None)
    monkeypatch.setattr(read_only_weights,"load",lambda torch,make,*a,**kw:(make(),"fixture"))
    loads=[]
    class Model:
        @classmethod
        def from_pretrained(cls,*a):
            model=cls();loads.append(model);return model
        def __init__(self):
            self.model=SimpleNamespace(encoder=SimpleNamespace(forward=lambda *a:None),
                decoder=SimpleNamespace(batch_beam_search=lambda *a:None),get_token_timestamp_torchaudio=lambda *a:None,
                parameters=lambda:iter([SimpleNamespace(dtype="fp32",device="cpu")]))
            self.feat_extractor=lambda samples,ids:(ids,samples)
            self.original_extractor=self.feat_extractor
        def _get_and_fix_timestamp(self,hyp,ids,duration):
            return [("字",0,duration)]
        def transcribe_features(self,prepared):
            ids,samples=prepared
            rate,pcm=samples[0]
            assert rate==16000 and not pcm.flags.writeable
            ts=self._get_and_fix_timestamp({"timestamp_geometry":"validated","timestamp":([0],[.01])},[1],.01)
            return [dict(uttid=ids[0],text=str(pcm[0]),timestamp=ts,confidence=1.)]
    monkeypatch.setitem(sys.modules,"fireredasr2s.fireredasr2",SimpleNamespace(FireRedAsr2=Model,FireRedAsr2Config=SimpleNamespace))
    pcm=np.linspace(-1,1,600,dtype="<f4");path=tmp_path/"all.npy";np.save(path,pcm)
    weights=Weights()
    for i in range(2):
        piece=pcm[100*i:100*i+100];out=tmp_path/f"out{i}.json";manifest=tmp_path/"in.json"
        job=dict(segment_id=i,offset=i,duration=len(piece)/16000,path=str(path),sample_offset=i*100,samples=100,
                 sample_rate=16000,pcm_sha256=hashlib.sha256(memoryview(piece)).hexdigest())
        manifest.write_text(json.dumps({"jobs":[job]}),"utf8")
        monkeypatch.setattr(sys,"argv",["firered_aed_worker.py","--manifest",str(manifest),"--output",str(out),
                                      "--model-dir",str(tmp_path),"--device","cpu"])
        from contextlib import nullcontext
        torch.inference_mode=nullcontext
        worker.main(weights)
        value=json.loads(out.read_text("utf8"))["results"]
        assert len(value)==1 and value[0]["segment_id"]==i and value[0]["timestamp_reliability"]=="measured"
        assert value[0]["text"]==str(np.rint(piece[0]*32767).astype("<i2"))
        assert loads[0].feat_extractor is loads[0].original_extractor and loads[0]._get_and_fix_timestamp.__func__ is Model._get_and_fix_timestamp
    assert len(loads)==1
