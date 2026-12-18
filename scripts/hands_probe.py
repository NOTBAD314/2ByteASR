"""Probe real streaming shape without retaining content, reasoning, arguments or credentials."""
import json
import requests
import hands_meter as meter
from twobyteasr.providers.llm_config import endpoint_from_settings

if __name__=='__main__':
    print('Estimate 2k input 2k output < USD .004')
    settings=meter.settings()
    ep=endpoint_from_settings(settings,'polish')
    meter.meter('stream_probe')
    data=dict(model=meter.MODEL,stream=True,stream_options=dict(include_usage=True),
              messages=[dict(role='user',content='请调用 select_cue 选中第 4 句。')],
              tools=[dict(type='function',function=dict(name='select_cue',description='选中指定编号的测试字幕',
                         parameters=dict(type='object',properties=dict(number=dict(type='integer')),required=['number'])))],
              max_tokens=2048,thinking=dict(type='enabled'))
    with requests.post(ep['url'],json=data,headers={'Authorization':'Bearer '+ep['api_key']},
                       stream=True,allow_redirects=False,timeout=(10,50)) as response:
        evidence=dict(status=response.status_code,parts=[],usage=False)
        for line in response.iter_lines():
            if not line.startswith(b'data:') or b'[DONE]' in line:
                continue
            chunk=json.loads(line[5:])
            evidence['usage'] |= bool(chunk.get('usage'))
            for choice in chunk.get('choices',[]):
                if choice.get('finish_reason'):
                    evidence['finish']=choice['finish_reason']
                for call in choice['delta'].get('tool_calls',[]):
                    fn=call.get('function',{})
                    evidence['parts'].append(dict(index=call.get('index'),id=bool(call.get('id')),
                                                   name=fn.get('name'),length=len(fn.get('arguments',''))))
        print(evidence,meter.total())
        (meter.OUT/'stream_probe.json').write_text(json.dumps(evidence),'utf8')

