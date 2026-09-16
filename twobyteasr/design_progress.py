"""Public artifact progress only; activity never stands in for completed work."""
import json
import re
import time


class PublicProgress:
    """Shared progress for generation children, repairs and explicit resumes."""
    def __init__(self,request_id,label,seconds,*,event_callback=None,stage_callback=None,path=None):
        self.event_callback,self.stage_callback,self.path=event_callback,stage_callback,path
        self.last_emit=0.;self.parts=[]
        self.phase=dict(name='design_child',label=label,request_id=request_id,status='running',
            started_monotonic=time.monotonic(),last_output_monotonic=None,last_response_monotonic=None,
            timeout_seconds=seconds,output_chars=0,completed_candidates=0,warning_seconds=120,provider_state='starting')
        self.emit()
    def emit(self):
        self.last_emit=time.monotonic()
        if self.event_callback:self.event_callback(dict(self.phase))
        elif self.stage_callback:self.stage_callback(self.phase['label']+' · '+status_text(self.phase,self.last_emit))
        if self.path and self.parts:self.path.write_bytes(''.join(self.parts).encode('utf8'))
    def stream(self,kind,detail):
        now=time.monotonic();update_phase(self.phase,kind,detail,now)
        if kind=='delta':self.parts.append(str(detail))
        if now-self.last_emit>=1 or kind=='final':self.emit()
    def finish(self,status):
        self.phase.update(status=status,finished_monotonic=time.monotonic());self.emit()


def complete_candidate_prefix(body):
    match = re.match(r'\s*(?:```json\s*)?\{\s*"candidates"\s*:\s*\[',body)
    if not match:return []
    decoder=json.JSONDecoder();position=match.end();rows=[]
    while len(rows)<3:
        while position<len(body) and body[position] in ' \r\n\t,':position+=1
        try:row,position=decoder.raw_decode(body,position)
        except json.JSONDecodeError:break
        if not isinstance(row,dict) or not row.get('id') or not isinstance(row.get('generated_source'),dict):break
        if any(peer['id']==row['id'] for peer in rows):break
        rows.append(row)
    return rows


def update_phase(phase,kind,detail,now):
    phase['last_activity_monotonic']=now
    phase['provider_state']={'thinking':'provider_activity','thinking_end':'awaiting_body',
        'delta':'streaming','final':'complete','stderr':'diagnostic','heartbeat':'heartbeat',
        'process_alive':'process_alive'}.get(kind,'provider_activity')
    # An alive process is weaker evidence than a provider packet.
    if kind!='process_alive':phase['last_response_monotonic']=now
    if kind=='delta' and detail:
        phase['last_output_monotonic']=now
        phase['output_chars']+=len(str(detail))


def status_text(phase,now):
    output=phase.get('last_output_monotonic')
    response=phase.get('last_response_monotonic')
    body=f'最近正文 {max(0.,now-output):.0f}s前' if output else '尚未收到作品正文'
    transport=f'最近服务响应 {max(0.,now-response):.0f}s前' if response else '等待服务响应'
    state={'streaming':'接收作品正文','complete':'正文已返回','diagnostic':'收到诊断信息',
           'heartbeat':'收到心跳','process_alive':'本地进程仍存在',
           'provider_activity':'收到服务状态','awaiting_body':'等待作品正文','starting':'请求中'}.get(phase.get('provider_state'),'等待响应')
    recent=output or phase.get('started_monotonic',now)
    warning=' · 暂无作品进展，可继续等待或安全取消' if now-recent>=phase.get('warning_seconds',120) else ''
    return f'{state} · {transport} · {body} · 已完整接收候选 {phase.get("completed_candidates",0)}/3（待校验）{warning}'
