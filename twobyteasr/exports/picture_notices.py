"""Small, path-free picture warnings shared by the completion page and export queue."""
from ..i18n import tr
from .hdr_notice import warning_text


def frame_count(value):
    try:
        return max(0, int(value or 0))
    except (ValueError, TypeError, OverflowError):
        return 0


def progress_fields(receipt):
    fields = {}
    if receipt.get('actual_encoder'):
        fields['encoder'] = str(receipt['actual_encoder'])
    if receipt.get('delta'):
        delta = receipt['delta']
        fields['delta_summary'] = delta['summary']
        if 'encoded' in delta:
            total = len(delta['encoded']) + len(delta['reused'])
            fields.update(total_segments=str(total), completed_segments=str(total), checkpoint_percent='100',
                          encoded_segments=str(len(delta['encoded'])), reused_segments=str(len(delta['reused'])))
        else:
            fields['recovery_reason'] = delta['reason']
    count = frame_count(receipt.get('picture_fallback_frames'))
    if count:
        fields['picture_fallback_frames'] = str(count)
    puppet = frame_count(receipt.get('puppet_fallback_frames'))
    if puppet:
        fields['puppet_fallback_frames'] = str(puppet)
    if receipt.get('hdr_sources'):
        fields['hdr_8bit'] = '1'
    return fields


def warning_lines(count, hdr, puppet=0):
    """``puppet``: frames in which a puppet the core pack should have drawn shows its plain picture."""
    lines = []
    if puppet:
        lines.append(tr('木偶有 {count} 帧没画出来，用了原图。重新导出一次通常就好。', count=puppet))
    if count:
        lines.append(tr('有 {count} 帧使用了替代画面，请检查这些画面的效果。', count=count))
    if hdr:
        lines.append(warning_text())
    return lines
