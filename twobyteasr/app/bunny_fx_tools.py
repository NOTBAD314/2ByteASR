"""Local, permission-gated Bunny tools for the Studio effects catalogue."""


def _open(window, args):
    from .bunny_tools import _studio
    from ..studio.effects_library_ui import open_library
    browser = open_library(_studio(window), str(args.get('query') or ''))
    return f'已打开效果与过渡，显示 {browser.cards.count()} 项。'


def _search(window, args):
    from ..playback.video_effects_catalog import search
    hits = search(str(args.get('query') or ''), args.get('kind') or None)
    return f'匹配 {len(hits)} 项：' + '、'.join(f'{preset.title} ({preset.id})' for preset in hits[:12])


def _apply(window, args):
    from .bunny_tools import _pushed, _studio, ToolError
    from ..studio.effects_library_ui import apply_preset, selected_target
    from ..playback.video_effects_catalog import resolve
    page = _studio(window)
    query = str(args.get('name') or args.get('query') or '')
    kind = args.get('kind') or ('transition' if any(word in query for word in ('转场', '过渡', '轉場', '過渡')) else None)
    before = page.undo_stack.index()
    try:
        preset = resolve(query, kind)
        destination = args.get('target', 'selected')
        if destination not in ('selected', 'adjustment'):
            raise ValueError('目标只接受 selected 或 adjustment')
        if destination == 'adjustment' and preset.kind == 'transition':
            raise ValueError('过渡需要剪接点')
        target = selected_target(page, preset.kind, destination == 'adjustment')
        identity = apply_preset(page, preset, target, args.get('params'))
    except (ValueError, TypeError, AttributeError) as error:
        raise ToolError(str(error)) from error
    return f'已应用 {preset.title} ({preset.id}) 到 {target.track}/{target.clip}，实例 {identity}', _pushed(page, before, preset.title)


def tools():
    from .bunny_tools import Tool
    return (
        Tool('open_fx_library', '{"query":""}', '打开工作台效果与过渡面板，可直接按名字筛选', _open, acts=True),
        Tool('search_video_fx', '{"query":"故障"}', '搜索效果/过渡、Film Impact、文字变形生长、JPEG Glitch、Jlitch、粒子、Furikake、竖屏虚化', _search),
        Tool('apply_video_fx', '{"name":"JPEG Glitch","target":"selected","params":{}}',
             '给当前片段或选中的调整图层挂上命名效果；Film Impact 过渡挂在选中剪接点。支持自然语言、文字生长、3D 物理粒子及 Furikake。一步可撤销', _apply, edit=True),
    )
