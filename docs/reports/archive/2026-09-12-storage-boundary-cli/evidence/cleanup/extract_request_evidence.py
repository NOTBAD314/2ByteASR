"""Read authorized requests, persist only safe provenance/size diagnostics; no API."""
import base64,hashlib,io,json,sys,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]; OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from PIL import Image
from twobyteasr.ai_providers import GrokCLIProvider
sha=lambda b:hashlib.sha256(b).hexdigest()
logs=Path.home()/'AppData/Local/2ByteASR/SubtitleStudioPreview/logs/theme-drafts'
folder=logs/'df50dee3b9534e348cdfb5949401ec12'; ledger=json.loads((folder/'creative/ledger.json').read_text('utf8'));request=json.loads((folder/'request.json').read_text('utf8'))
raw=(folder/'creative/provider-prompt.txt').read_bytes();prompt=raw.decode('utf8')
images=[];messages=[{'type':'text','text':prompt}]
for ref in ledger['reference_files']:
 if ref['role']!='current-media':continue
 p=Path(ref['path']); data=p.read_bytes()
 with Image.open(io.BytesIO(data)) as im:images.append(dict(path=str(p),bytes=len(data),base64_bytes=4*((len(data)+2)//3),size=list(im.size),format=im.format,sha256=sha(data),matches_ledger=sha(data)==ref['sha256']))
 messages.append({'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(data).decode()}})
client=GrokCLIProvider(model='grok-4.6')
adapted,blocks=client._image_prompt([{'role':'user','content':messages}])
command=client._request_command(adapted,ledger['technical_delivery']['schema'],stream=False)
idx=command.index('-p');command[idx:idx+2]=['--prompt-json',json.dumps(blocks,ensure_ascii=False,separators=(',',':'))]
compressed=[]
for block in blocks:
 if block['type']!='image':continue
 data=base64.b64decode(block['data'])
 with Image.open(io.BytesIO(data)) as im:compressed.append(dict(bytes=len(data),base64_bytes=len(block['data']),size=list(im.size),format=im.format,sha256=sha(data)))
def size(text):return dict(utf8_bytes=len(text.encode('utf8')),utf16_units=len(text.encode('utf-16-le'))//2,characters=len(text),estimated_tokens_upper=(len(text.encode('utf8'))+2)//3)
markers=['\n创意上下文：','\n交付形状：','\n技术交付附录：','\n作者源码与实际验收契约：','\n字段类型硬约束：','\ngenerated_source.name']
parts={};positions=[(prompt.find(mark),mark) for mark in markers if mark in prompt];positions.sort()
parts['instruction']=size(prompt[:positions[0][0]])
for i,(pos,mark) in enumerate(positions):parts[mark.strip()]=size(prompt[pos:positions[i+1][0] if i+1<len(positions) else len(prompt)])
schema=json.dumps(ledger['technical_delivery']['schema'],ensure_ascii=False,separators=(',',':'))
result=dict(request_id=request['request_id'],provider=request['provider'],model=request['model'],transport='GrokCLIProvider --prompt-json argv',operation='initial_full_three_candidate_generation',original_error=request['error'],elapsed_seconds=request['events'][1]['at']-request['events'][0]['at'],historical_child_process_started=False,network_request_started=False,original_prompt=size(prompt),original_prompt_sha256=sha(raw),prompt_components=parts,adapted_prompt=size(adapted),schema_arg=size(schema),images_before=images,images_after_old_compression=compressed,command_argument_count=len(command),application_command_budget_units=sum(len(part.encode('utf-16-le'))//2+3 for part in command),application_limit=31500,windows_quoted_command_utf16_units=len(subprocess.list2cmdline(command).encode('utf-16-le'))//2+1,command_utf8_bytes=sum(len(s.encode('utf8')) for s in command),payload_json=size(command[idx+1]),output_requested_tokens=14000,source_scope='No authored candidate source: new generation; full schema duplicated in prompt and --json-schema',three_candidate_sources_sent=False,fifteen_previews_sent=False,history_inlined_source=False,full_subtitle_project_sent=False,original_ledger_sha256=sha((folder/'creative/ledger.json').read_bytes()),failure_stack=ledger['failure_diagnostics']['stack'],numeric_estimate_note='Text token estimate is conservative UTF8 bytes/3; exact remote tokenizer/image token count unavailable; no model request occurred')
(OUT/'df50-budget-before.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
history=[]
for rid in ('cfd03cec2bc546fe9dd13dd5acd1589a','fbbc674ba397498e8d0d0c91ba017d81'):
 f=logs/rid/'creative/provider-original.txt';history.append(dict(request_id=rid,path=str(f),exists=f.is_file(),bytes=f.stat().st_size if f.is_file() else None,sha256=sha(f.read_bytes()) if f.is_file() else None,archived_summary='docs/reports/archive/2026-09-12-motion-selection/evidence/history-offline/result.json'))
(OUT/'history-preservation.json').write_text(json.dumps(history,ensure_ascii=False,indent=2),'utf8')
print(json.dumps(result,ensure_ascii=False),flush=True)
