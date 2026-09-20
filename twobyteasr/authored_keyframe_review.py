"""Optional same-provider observations on real frames, never an aesthetic gate."""
import base64
import json
from pathlib import Path


def frame_review_prompt(proof):
    return ('检查这些真实渲染的字幕打样图，不要脑补未出现的图形。全幅按实际尺寸看，细节图仅查字面。'
        '只输出具体观察和可执行改法：第一眼落在哪个形体/字组；哪处空白无作用；图形与文字在哪里脱节；'
        '哪种材质只在说明中；哪一时刻影响阅读；下一版应改的结构。没有问题可明确说明。'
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
