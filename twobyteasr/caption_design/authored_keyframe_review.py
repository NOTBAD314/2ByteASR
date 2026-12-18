"""Optional same-provider observations on real frames, never an aesthetic gate."""
import base64
import json
from pathlib import Path


def review_frame_paths(proof):
    """Bound image count without silently excluding departure evidence."""
    labels = {'motion_entry','motion_hold','motion_exit','game','detail'}
    if not any(row['label']=='motion_exit' for row in proof['frames']):
        labels = {'entrance','focal','hold','exit','end','game','detail'}
    return [row['path'] for row in proof['frames'] if row['label'] in labels]


def frame_review_prompt(proof):
    return ('检查这些真实渲染的字幕打样图，不要脑补未出现的图形。全幅按实际尺寸看，细节图查框、角色、字面和连接关系。'
        '仅保护用户认可或锁定的部分。字形、字距、留白、视觉焦点和动作是否呼应主题？'
        '在正常比例和短句长句中判断笔画能否读清，指出真正干扰阅读的遮挡和过密细节。'
        '无框、纯色、静止阅读均可成立，不能只因缺少实体或材质要求补画。'
        '指出具体时刻；离散帧无法排除局部闪烁或确认节奏，需同条件固定字区连续1.5/3/6秒正常播放，整帧MAE不能代替。'
        '仅恢复结构不算精修；没有旧稿同条件图就不能声称比旧稿更精致。下一版最值得改进的地方是什么。'
        '去框、变小、开放排字、文字占比高、实涂面积低或持续动作少都不是改善依据。失败新稿仅为反例。'
        '不打审美分、不数图层/粒子、不声称已看完整动画，不声称用户已认可。此处仅为少量关键帧。'
        '\n样例与时间：'+json.dumps({k:proof[k] for k in ('sample_text','viewport','frames')},ensure_ascii=False))


def same_provider_reviewer(client,selection,*,cancel_check=None):
    capabilities=getattr(client,'capabilities',lambda:None)()
    if not getattr(capabilities,'vision',False):return None
    def review(proof):
        paths=review_frame_paths(proof)
        content=[dict(type='text',text=frame_review_prompt(proof))]
        content.extend(dict(type='image_url',image_url=dict(url='data:image/png;base64,'+
            base64.b64encode(Path(path).read_bytes()).decode('ascii'))) for path in paths)
        result=client.complete([dict(role='user',content=content)],max_tokens=2400,timeout=75,
            operation_kind='visual_feedback',input_scope=dict(kind='actual_keyframes'),cancel_check=cancel_check)
        return dict(status='reviewed',provider=selection.provider,model=selection.model,observations=str(result),blocking=False)
    return review
