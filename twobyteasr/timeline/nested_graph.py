"""Edges of the existing v1 nested-sequence graph, including older picture-only hosts."""
from __future__ import annotations

from . import nested_sequences as nests


def edges(project, overrides=None):
    records = {**nests.records(project), **(overrides or {})}
    assets = {a.asset_id: (a.video_metadata or {}).get(nests.CLIP_KEY) for a in project.media_pool}
    graph = {}
    for sid, row in records.items():
        children = set()
        if isinstance(row, dict):
            for lane in row.get('video_tracks', ()):
                for clip in lane.get('clips', ()):
                    # A missing or inconsistent clip marker must not hide a cycle.
                    children.update(filter(None, (nests.nest_id(clip.get('effects')), assets.get(clip.get('asset_id')))))
        graph[sid] = children
    return graph


def check(project, sid, *, overrides=None, forbidden=()):
    graph = edges(project, overrides)
    current = set(forbidden)
    done = set()

    def visit(key):
        if key in current:
            raise ValueError('不能循环引用自己或上层序列')
        if key in done:
            return
        if key not in graph:
            raise ValueError('嵌套序列的依赖已丢失，未更改')
        if len(current) >= 64:
            raise ValueError('嵌套层级过深，无法安全修改')
        current.add(key)
        for child in graph[key]:
            visit(child)
        current.remove(key)
        done.add(key)

    visit(sid)


def parents(project, children):
    """Transitive ancestors for redraw and lock checks, without recursion."""
    graph = edges(project)
    found = set(children)
    while True:
        more = {parent for parent, refs in graph.items() if refs & found} - found
        if not more:
            return found - set(children)
        found.update(more)


def placement(project, asset, target):
    """Re-using a nested pool asset places another live instance, not a flattened file."""
    sid = (asset.video_metadata or {}).get(nests.CLIP_KEY)
    if not sid:
        return {}
    from .studio_media_pool import primary_video_track_id
    if not nests.record_of(project, sid):
        raise ValueError('找不到嵌套序列内容，不能只插入缓存画面')
    editor = project.studio_state.get('nestedEditor') or {}
    check(project, sid, forbidden=(*editor.get('ancestors', ()), editor.get('sequence_id')))
    if not editor and target == primary_video_track_id(project):
        raise ValueError('主录像轨决定字幕时间，请将嵌套放到其他视频轨')
    return {nests.CLIP_KEY: {'id': sid}}


def inner_assets(project):
    return {clip['asset_id'] for row in nests.records(project).values() if isinstance(row, dict)
            for lane in row.get('video_tracks', ()) for clip in lane.get('clips', ()) if clip.get('asset_id')}
