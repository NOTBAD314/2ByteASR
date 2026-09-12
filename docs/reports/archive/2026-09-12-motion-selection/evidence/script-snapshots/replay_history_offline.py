"""Local-only historical validator/patch replay. No provider or credentials."""
import copy,json,os,pathlib,sys,hashlib
root=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from twobyteasr.structured_output import response_object
from twobyteasr.theme_metadata import normalize_theme_input
from twobyteasr.theme_motion import validate_motion_spec,MotionRangeError
from twobyteasr.motion_spec_repair import collect_range_issues,apply_patches
from twobyteasr.caption_creative_pipeline import ThemeLedger,accept_authored_set
source=pathlib.Path(os.environ['LOCALAPPDATA'])/'2ByteASR/SubtitleStudioPreview/logs/theme-drafts'
out=pathlib.Path(__file__).parent/'history-offline';out.mkdir(exist_ok=False)
os.environ.update(LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'))
summary=[]
for rid in ('cfd03cec2bc546fe9dd13dd5acd1589a','fbbc674ba397498e8d0d0c91ba017d81'):
    original=source/rid/'creative/provider-original.txt';raw=original.read_bytes()
    data=response_object(raw.decode('utf8'))
    for row in data['candidates']:row['generated_source']=normalize_theme_input(row['generated_source'])
    ledger=ThemeLedger(out/rid,'historical-local-only')
    record=dict(parent_request_id=rid,source_sha256=hashlib.sha256(raw).hexdigest(),
                mode='offline validator/patch fixture',real_provider=False,applied_to_project=False)
    try:accept_authored_set(data,ledger,'historical-deepseek','deepseek-v4-pro')
    except Exception as exc:record['before_error']=str(exc)
    ledger.value['candidates']=[]
    if rid.startswith('cfd'):
        try:validate_motion_spec(data['candidates'][0]['generated_source']['motionSpec'])
        except MotionRangeError as exc:
            assert exc.path=='motionSpec.tracks[0].from.rotationY' and exc.repairable
            issues=[dict(candidate_index=0,path='candidates[0].generated_source.'+exc.path,original_value=exc.value,
                         original_type=type(exc.value).__name__,minimum=exc.low,maximum=exc.high)]
    else:issues,_=collect_range_issues(data)
    patch={'patches':[dict(candidate_index=i['candidate_index'],path=i['path'],value=70 if i['original_value']>0 else -70) for i in issues]}
    changed,diff=apply_patches(data,patch,issues)
    record.update(allowed_paths=[i['path'] for i in issues],changed_paths=diff,
                  patches=[dict(path=i['path'],before=i['original_value'],after=p['value']) for i,p in zip(issues,patch['patches'])])
    try:
        result=accept_authored_set(changed,ledger,'historical-deepseek','deepseek-v4-pro')
        record.update(status='full-contract-passed',candidate_count=len(result.concepts))
    except Exception as exc:record.update(status='full-contract-rejected',after_error=str(exc))
    record['original_unchanged']=original.read_bytes()==raw
    summary.append(record);print(json.dumps(record,ensure_ascii=False))
(out/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
