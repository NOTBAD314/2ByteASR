"""Optional same-provider observations on real frames, never an aesthetic gate."""
import base64
import json
from pathlib import Path


def frame_review_prompt(proof):
    return ('检查这些真实渲染的字幕打样图，不要脑补未出现的图形。全幅按实际尺寸看，细节图查框、角色、字面和连接关系。'
        '默认要求保留有实际承托的主题框、角色辨识和已认可动作；用户明确无框才例外。'
        '只输出具体观察和可执行改法：原框体与角色是否保留；框面、边缘和新增材质是否可辨；'
        '图文装饰是否更协调且丰富清楚；哪个时点暴露动作对象丢失；下一版应增强哪处材质和层次。'
        '去框、变小、开放排字、文字占比高、实涂面积低或持续动作少都不是改善依据。失败新稿仅为反例。'
        '不打审美分、不数图层/粒子、不声称已看完整动画，不声称用户已认可。此处仅为少量关键帧。'
        '\n样例与时间：'+json.dumps({k:proof[k] for k in ('sample_text','viewport','frames')},ensure_ascii=False))


def same_provider_reviewer(client,selection,*,cancel_check=None):
    capabilities=getattr(client,'capabilities',lambda:None)()
    if not getattr(capabilities,'vision',False):return None
    def review(proof):
        paths=[f['path'] for f in proof['frames'] if f['label'] in {'entrance','focal','hold','game','detail'}]
        content=[dict(type='text',text=frame_review_prompt(proof))]
        content.extend(dict(type='image_url',image_url=dict(url='data:image/png;base64,'+
            base64.b64encode(Path(path).read_bytes()).decode('ascii'))) for path in paths)
        result=client.complete([dict(role='user',content=content)],max_tokens=2400,timeout=75,
            operation_kind='visual_feedback',input_scope=dict(kind='actual_keyframes'),cancel_check=cancel_check)
        return dict(status='reviewed',provider=selection.provider,model=selection.model,observations=str(result),blocking=False)
    return review
