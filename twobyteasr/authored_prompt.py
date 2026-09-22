"""Assemble each authoring step from current contracts, never an old prompt."""
from __future__ import annotations
import hashlib
import json
import math

VERSION = 'authored-assembly-20260922.1'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def authoring_source(theme):
    """Historical free-form notes are provenance, never active instructions."""
    import copy
    source=copy.deepcopy(theme)
    source['notes']=''
    return source


def compose(parts, *, schema=None):
    """An inspectable, lossless partition of exactly the assembled prompt."""
    parts={key:value if isinstance(value,str) else canonical(value) for key,value in parts.items()}
    if schema is not None:parts['schema']=canonical(schema)
    message='\n\n'.join(f'[{name}]\n{value}' for name,value in parts.items())
    breakdown={name:dict(characters=len(value),utf8_bytes=len(value.encode('utf8')),
        token_estimate=math.ceil(len(value.encode('utf8'))/3),
        sha256=hashlib.sha256(value.encode('utf8')).hexdigest()) for name,value in parts.items()}
    return message,dict(version=VERSION,components=breakdown,
        token_method='ceil(UTF8 bytes/3), conservative estimate, not billing',
        message_utf8_bytes=len(message.encode('utf8')),
        labels_and_separators_utf8_bytes=len(message.encode('utf8'))-sum(x['utf8_bytes'] for x in breakdown.values()))


def assemble(ledger, *, direction=None, schema=None):
    from .design_guidance import load_design_guidance
    from .caption_material_direction import MOTION_DELIVERY, TEXT_EMPHASIS_DELIVERY, MATERIAL_DIRECTION
    from .authored_theme_contract import AUTHORED_TECHNICAL_DELIVERY
    raw = ledger.value['raw_user_prompt']
    context = ledger.value.get('creative_context', {})
    context = dict(context)
    if 'references' in context:
        context['references']=[{k:r.get(k) for k in ('role','sha256','exists')}
                               for r in context['references']]
    guidance, receipt = load_design_guidance(raw)
    # Both packaged skills deliberately share paragraphs. Preserve the complete
    # unique guidance, not a character slice or a provider-dependent summary.
    paragraphs = list(dict.fromkeys(p.strip() for p in guidance.split('\n\n') if p.strip()))
    parts = {
        'user_requirement': raw,
        'caption_and_resources': canonical({k: context[k] for k in (
            'subtitle_text', 'project_context', 'font_policy', 'bundled_fonts',
            'installed_font_names', 'references', 'accepted_positive_references',
            'current_feedback', 'user_locks') if k in context}),
        'step_contract': (
            '只实现下方一个已保存方向，返回一个完整WebTheme JSON对象。不要重新构思方向，不复述说明，'
            '不回传共享字体、GSAP库或宿主时钟。保留完整设计意图、正文、时间和用户锁。'
            '图层共用局部定位容器，静态定位与动作层分开；MaterialContract选择器与实际节点一致。'
            if direction is not None else
            '只构思A/B/C三个不同方向，返回精简设计说明JSON，不生成源码。'
            '各方向说明完整框体、字面/框面材质、实际正文布局、入场落点、稳定阅读与退出因果。'),
        'design_direction': canonical({k: v for k, v in direction.items()
            if k not in ('generated_source', 'generated_source_hash')}) if direction is not None else canonical(MATERIAL_DIRECTION),
        'design_skills': '\n\n'.join(paragraphs),
    }
    if direction is not None:
        parts.update(motion_contract=MOTION_DELIVERY, text_capability=TEXT_EMPHASIS_DELIVERY,
                     implementation_contract=AUTHORED_TECHNICAL_DELIVERY)
    # Exactly one inline schema: HTTP JSON mode does not transmit a native
    # schema; CLI adapters may move this identical value into their argument.
    message,assembly=compose(parts,schema=schema)
    ledger.value['design_skills'] = receipt
    assembly.update(skills=receipt,preserved_user_sha256=hashlib.sha256(raw.encode('utf8')).hexdigest())
    return message,assembly
