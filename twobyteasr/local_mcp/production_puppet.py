"""MCP tools for puppet clips (2026-12-12): look at a puppet, change it, bring one in (docs/PUPPET_AGENT_WORKFLOW.md).

Reading needs only that MCP is on. Writing goes through ``ProductionCore.require_project`` like every production write,
and is one undo step 「AI 木偶：<label>」 of the same kind the app's own tools push. Every write has ``action``:
``preview`` works the change out on copies and tells what it would do, ``apply`` works it out again and writes it. A
change names the puppet's revision it was made for (``puppet_revision``, of its document and the clip's record: keys,
speech, acts); another one by now is ``stale_puppet``. What takes long (reading a file, a model, the sound) is a job (``get_job``): its preview keeps the
result here, and ``apply`` with the ``job_id`` alone uses it.

Pictures are the real engine's, drawn by ``puppet_observer`` on a thread of its own. The answer carries a ``ticket`` at
once; the stdio process asks for it (``puppet_observe_snapshot(ticket=...)``) and reads the file, so a picture never
passes the pipe nor holds the GUI. For a preview the changed document is filed in the puppet library, where nothing
refers to it and ``store.prune`` removes it; the project is not touched.

Nothing of ``twobyteasr.puppet`` is imported before one of these tools is called.
"""
from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from pathlib import Path

from .mcp_bridge import BridgeError
from .puppet_steps import MOST_STEPS, Edit, bad as _bad, module as _module, number as _number

READS = frozenset({'puppet_list_layers', 'puppet_get_structure', 'puppet_get_bounds', 'puppet_observe_snapshot',
                   'puppet_render_preview_strip'})
WRITES = frozenset({'puppet_import_asset', 'puppet_decompose_image', 'puppet_auto_rig', 'puppet_apply_physics_preset',
                    'puppet_setup_parameter_rig', 'puppet_bind_speech_animation', 'puppet_edit_transaction'})
PUPPET_OPERATIONS = READS | WRITES
SECTIONS = ('canvas', 'parts', 'meshes', 'pins', 'chains', 'bones', 'ik', 'parameters', 'keyforms', 'expressions', 'animations',
            'keys')
FULL_KEYS = 4000                        # in one answer of puppet_get_structure
MOST_FRAMES, MOST_CELLS, MOST_SWEEP = 24, 25, 7
VIDEO_S, VIDEO_FPS = 20, 15             # the longest moving preview, its frame rate at most
DOCUMENTS, ALPHAS, PREPARED = 6, 24, 3  # kept: documents by sha, alphas by texture, results of previewed jobs
PICTURES = ('.png', '.webp', '.jpg', '.jpeg', '.bmp')


@dataclass(frozen=True)
class Subject:
    """What a tool is about: a puppet on a clip, or (``clip`` None) one a job has made and not placed yet."""
    document: dict
    record: dict
    timing: object
    track: object = None
    clip: object = None

    @property
    def revision(self) -> str:
        return puppet_revision(self.record)


@dataclass(frozen=True)
class Change:
    """What a job has worked out for a puppet on a clip."""
    clip_id: str
    before: dict                        # the clip's record it was worked out from
    document: dict
    record: dict                        # its 'doc' may still be the old one


@dataclass(frozen=True)
class Placing:
    """A character a job has filed (``puppet_import.Filed``), and where it goes."""
    made: object
    name: str
    track_id: str
    at_ms: int
    document: dict = field(repr=False, default_factory=dict)
    length_ms: int | None = None        # of the clip; None: as long as a picture comes in


def puppet_revision(record) -> str:
    """``puppet_revision``: 16 hex digits of the document, the frame rate and the rest of the clip's record (keys, speech,
    acts, physics ...), so that a write which changes only the record gives a new one too. The same content, the same
    revision (an undo gives the old one back)."""
    from ..puppet.clip_binding import performance_digest
    basis = json.dumps([record['doc'], record.get('fps'), performance_digest(record)], default=str)
    return hashlib.sha256(basis.encode('ascii')).hexdigest()[:16]


# ---------------------------------------------------------------- reading the project

def _bound(clip):
    from ..puppet.clip_binding import binding
    return binding(clip.effects)


def _puppets(project):
    """(track, clip, record) of every puppet clip."""
    for track in project.video_tracks:
        for clip in track.clips:
            record = _bound(clip)
            if record is not None:
                yield track, clip, record


def _on_main(project, track) -> bool:
    from ..timeline.studio_media_pool import primary_video_track_id
    return track.id == primary_video_track_id(project) and 'nestedEditor' not in (project.studio_state or {})


def _seconds(ms):
    return round(ms/1000, 3)


def _timeline_s(timing, source_ms):
    return _seconds(timing.timeline_in_ms+(float(source_ms)-timing.source_in_ms)/(float(timing.playback_rate or 1.) or 1.))


def _rounded(value):
    return round(value, 4) if isinstance(value, float) else value


def structure(subject, sections=None) -> dict:
    """The document as an agent needs it: every id that can be named, no vertex lists."""
    from ..puppet import rig
    wanted = list(sections or [name for name in SECTIONS if name != 'keys'])
    if unknown := [name for name in wanted if name not in SECTIONS]:
        raise _bad(f'没有 {", ".join(map(str, unknown))} 这一节；可用 {", ".join(SECTIONS)}')
    document, record, timing = subject.document, subject.record, subject.timing
    found = {part.id: part for part in rig.parts(document, record)}
    out = {}
    if 'canvas' in wanted:
        out.update(canvas=document['canvas'], stage=document['stage'])
    if 'parts' in wanted:
        out['parts'] = [dict(id='part:'+part['id'], name=part['name'], tags=part['tags'], order=part['order'], visible=part['visible'],
                             rect=[_rounded(value) for value in part['rect']], opacity=part.get('opacity', 1),
                             bone='bone:'+part['bone'] if part.get('bone') else None)
                        for part in sorted(document['parts'], key=lambda part: part['order'])]
    if 'meshes' in wanted:
        out['meshes'] = [dict(id=mesh['id'], part='part:'+mesh['part'], vertices=len(mesh['vertices'])//2 or 'made by the engine',
                              triangles=len(mesh['triangles'])//3,
                              weight_bones=['bone:'+bone for bone in (mesh.get('weights') or {}).get('bones', ())])
                         for mesh in document['meshes']]
    if 'pins' in wanted:
        parts = {mesh['id']: mesh['part'] for mesh in document['meshes']}
        on_chain = {node for chain in document['chains'] for node in chain.get('nodes') or ()}
        out['pins'] = [dict(id='pin:'+pin['id'], kind=pin['kind'], name=pin.get('name') or '', at=pin['position'],
                            part='part:'+parts[pin['mesh']], off=pin.get('off') is True, follows=getattr(found.get('pin:'+pin['id']), 'follow', None))
                       for pin in document['pins'] if pin['id'] not in on_chain]
    if 'chains' in wanted:
        places = {pin['id']: pin['position'] for pin in document['pins']}
        out['chains'] = [dict(id=part.id, name=part.name, preset=part.preset, off=part.off, baked=part.baked, follows=part.follow,
                              feel={key: _rounded(value) for key, value in rig.feel(document, part.id).items()},
                              nodes=[dict(pin='pin:'+pin, at=places[pin]) for pin in part.pins])
                         for part in found.values() if part.kind == 'chain']
        out['physics_presets'] = list(rig.PRESETS)
    if 'bones' in wanted:
        out['bones'] = [dict(id='bone:'+bone['id'], name=bone['name'], parent='bone:'+bone['parent'] if bone.get('parent') else None,
                             head=bone['head'], tail=bone['tail'], tags=bone.get('tags') or [])
                        for bone in document.get('bones') or ()]
    if 'ik' in wanted:
        out['ik'] = list(document.get('ik') or ())
    if 'parameters' in wanted:
        out['parameters'] = [dict(item, id='param:'+item['id']) for item in document.get('parameters') or ()]
    if 'keyforms' in wanted:
        out['keyforms'] = [dict(param='param:'+form['param'], target=form['target'],
                                at=[{key: 'grid' if key == 'warp' else value for key, value in step.items()} for step in form['at']])
                           for form in document.get('keyforms') or ()]
    if 'expressions' in wanted:
        out['expressions'] = [dict(id='expression:'+item['id'], name=item['name'], params=item['params'])
                              for item in document.get('expressions') or ()]
    if 'animations' in wanted:
        out['animations'] = [dict(id='animation:'+item['id'], name=item['name'], duration_s=_seconds(item['duration_ms']),
                                  channels=len(item['tracks'])) for item in document.get('animations') or ()]
        out['playing'] = record.get('animation')
    keys = {name: rows for name, rows in (record.get('keys') or {}).items() if rows}
    out['keyed_channels'] = {name: dict(keys=len(rows), from_s=_timeline_s(timing, rows[0][0]), to_s=_timeline_s(timing, rows[-1][0]))
                             for name, rows in keys.items()}
    if 'keys' in wanted:
        left, out['keys'] = FULL_KEYS, {}
        for name, rows in keys.items():
            if len(rows) <= left:
                left -= len(rows)
                out['keys'][name] = [[_timeline_s(timing, row[0]), _rounded(row[1]), *row[2:]] for row in rows]
        if len(out['keys']) < len(keys):
            out['keys_left_out'] = [name for name in keys if name not in out['keys']]
    if record.get('acts'):
        from ..puppet import acts
        out['acts'] = [dict(id='act:'+act['id'], name=acts.title(document, act), from_s=_timeline_s(timing, act['start_ms']),
                            to_s=_timeline_s(timing, act['end_ms']), strength=act['strength'],
                            expression='expression:'+act['expression'] if act.get('expression') else None, values=act['values'])
                       for act in acts.listed(record)]
    speech = record.get('speech')
    if isinstance(speech, dict):
        out['speech'] = dict(speaker=speech.get('speaker'), settings=speech.get('settings'))
    return out


def counts(document, record) -> dict:
    """What a change is told by: how many there are of each thing."""
    out = {name: len(document.get(name) or ()) for name in ('parts', 'bones', 'parameters', 'keyforms', 'expressions', 'animations')}
    out['sway_chains'] = len(document['chains'])
    on_chain = {node for chain in document['chains'] for node in chain.get('nodes') or ()}
    out['pins'] = sum(pin['id'] not in on_chain for pin in document['pins'])
    out['weighted_meshes'] = sum(bool(mesh.get('weights')) for mesh in document['meshes'])
    out['keys'] = sum(len(rows) for rows in (record.get('keys') or {}).values())
    return out


def bounds(document, record, ms, targets=None) -> list:
    """Boxes in canvas pixels of the targets at source time ``ms``; what is not there is said, not raised."""
    import numpy as np
    from . import puppet_observer as observer
    where = observer.layout(document, record, ms)
    visible = [part['id'] for part in document['parts'] if part['visible'] and where['parts'][part['id']]['opacity'] > 0]
    nodes = {'chain:'+chain['id']: chain.get('nodes') or () for chain in document['chains']}
    meshes = {'mesh:'+mesh['id']: mesh['part'] for mesh in document['meshes']}

    def of_parts(names):
        shown = [where['parts'][name] for name in names]
        return dict(observer.box(np.concatenate([state['points'] for state in shown])),
                    **(dict(approximate=True) if any(state['approximate'] for state in shown) else {}))
    out = []
    for target in targets or ['all', *('part:'+name for name in visible)]:
        target, found = str(target), None
        kind, _colon, name = target.partition(':')
        if target == 'all' and visible:
            found = of_parts(visible)
        elif kind == 'part' and name in where['parts']:
            found = of_parts([name])
        elif target in meshes:
            found = of_parts([meshes[target]])
        elif kind == 'tag':
            tagged = [part['id'] for part in document['parts'] if name in part['tags']]
            found = of_parts(tagged) if tagged else None
        elif kind == 'bone' and name in where['bones']:
            head, tail = where['bones'][name]
            found = dict(observer.box(np.array([head, tail])), head=[round(v, 1) for v in head], tail=[round(v, 1) for v in tail])
        elif kind == 'pin' and name in where['pins']:
            found = dict(at=[round(v, 1) for v in where['pins'][name]])
        elif target in nodes and all(node in where['pins'] for node in nodes[target]):
            places = [where['pins'][node] for node in nodes[target]]
            found = dict(observer.box(np.array(places)), nodes=[[round(v, 1) for v in at] for at in places])
        out.append(dict(target=target, **(found or dict(missing=True))))
    return out


def with_params(subject, params) -> dict:
    """The record with these parameters held at these values."""
    if not params:
        return subject.record
    if not isinstance(params, dict):
        raise _bad('params 须是 {参数 id: 值}')
    known, keys = {item['id']: item for item in subject.document.get('parameters') or ()}, dict(subject.record.get('keys') or {})
    for name, value in params.items():
        bare = str(name).removeprefix('param:')
        if bare not in known:
            raise BridgeError('not_found', f'没有参数 {name}；有：{", ".join(known) or "（无）"}')
        keys['param:'+bare] = [[0, _number(value, name, known[bare]['min'], known[bare]['max']), 'linear']]
    return {**subject.record, 'keys': keys}


class _Alphas:
    """{part id: the alpha of its texture}, each read when it is asked for."""

    def __init__(self, document, kept):
        self._kept = kept
        shas = {texture['id']: texture['sha256'] for texture in document['textures']}
        self._shas = {part['id']: shas[part['texture']] for part in document['parts']}

    def __getitem__(self, part):
        import numpy as np
        from PIL import Image
        from ..puppet import store
        sha = self._shas[part]
        if sha not in self._kept:
            with Image.open(store.texture_path(sha)) as picture:
                self._kept[sha] = np.array(picture.convert('RGBA').getchannel('A'))
            while len(self._kept) > ALPHAS:
                self._kept.popitem(last=False)
        self._kept.move_to_end(sha)
        return self._kept[sha]


def _action(action) -> bool:
    """Whether it is to be applied."""
    if action not in ('preview', 'apply'):
        raise _bad('action 只能是 preview 或 apply')
    return action == 'apply'


# ---------------------------------------------------------------- the tools

class PuppetOperations:
    """Mixed into the production service before ``ProductionCore``."""
    _puppet_observer = None

    def stop(self, reason=''):
        super().stop(reason)
        observer, self._puppet_observer = self._puppet_observer, None
        if observer is not None:
            observer.close()

    # ---------------------------------------------------------------- finding
    def _memory(self, name) -> OrderedDict:
        kept = self.__dict__.get(name)
        if kept is None:
            kept = self.__dict__[name] = OrderedDict()
        return kept

    def _puppet_document(self, sha) -> dict:
        """The document, not to be changed."""
        from ..puppet import document as documents, store
        kept = self._memory('_puppet_documents')
        if sha not in kept:
            try:
                kept[sha] = store.get_document(sha)
            except (store.PuppetStoreError, documents.PuppetDocumentError, OSError) as error:
                raise BridgeError('not_found', f'这个木偶的文件读不出来：{error}') from None
            while len(kept) > DOCUMENTS:
                kept.popitem(last=False)
        kept.move_to_end(sha)
        return kept[sha]

    def _puppet_at(self, project, puppet_id, clip_id='') -> Subject:
        found = [(track, clip, record) for track, clip, record in _puppets(project)
                 if record['id'] == str(puppet_id) and (not clip_id or clip.id == str(clip_id))]
        if not found:
            raise BridgeError('not_found', '找不到这个木偶；请用 puppet_list_layers 读取 puppet_id')
        if len(found) > 1:
            raise _bad('有几个片段用着这个木偶，请加上 clip_id：'+'、'.join(clip.id for _track, clip, _record in found[:20]))
        track, clip, record = found[0]
        return Subject(self._puppet_document(record['doc']), record, clip, track, clip)

    def _puppet_seen(self, puppet_id='', clip_id='', job_id='') -> Subject:
        """For the tools that only read: a puppet of the project, or what a previewed job would give."""
        self.require_access()
        page, project = self.bridge._project()
        if not job_id:
            return self._puppet_at(project, puppet_id, clip_id)
        result = self._prepared(job_id)
        if isinstance(result, Change):
            subject = self._clip_of(project, result.clip_id)
            return replace(subject, document=result.document, record=result.record)
        from ..timeline.clip_time_mapper import ClipTiming
        record = {'id': result.made.puppet_id, 'doc': result.made.document}
        if result.made.animation is not None:
            record['animation'] = {'id': result.made.animation, 'start_ms': 0, 'speed': 1, 'loop': True}
        return Subject(result.document, record, ClipTiming(0, 10000, 0, 10000))

    def _clip_of(self, project, clip_id) -> Subject:
        for track, clip, record in _puppets(project):
            if clip.id == clip_id:
                return Subject(self._puppet_document(record['doc']), record, clip, track, clip)
        raise BridgeError('stale_puppet', '这个木偶的片段已经不在了，请重新读取')

    def _source_ms(self, subject, at_s=None) -> int:
        """Source time of the puppet's frame at a timeline second; without one at the playhead, held inside the clip."""
        from ..puppet import rig
        from ..timeline.clip_time_mapper import project_to_source
        timing = subject.timing
        first, last = int(timing.timeline_in_ms), int(timing.timeline_out_ms)-1
        if at_s is None:
            page = self.bridge._page()
            at = int(getattr(getattr(page, 'timeline', None), 'playhead_ms', 0) or 0) if subject.clip is not None else 0
            at = min(max(at, first), last)
        else:
            at = round(_number(at_s, 'at_s', 0, 86400)*1000)
            if at == last+1:
                at = last
            if not first <= at <= last:
                raise _bad(f'at_s 不在这个片段里（{_seconds(first)}–{_seconds(last+1)} 秒）')
        source = project_to_source(timing, at)
        return max(rig.frame_time(subject.record, source), int(timing.source_in_ms))

    # ---------------------------------------------------------------- reading
    def op_puppet_list_layers(self):
        self.require_access()
        from ..local_models import optional_components
        from ..timeline.studio_clip_edit import video_track_locked
        page, project = self.bridge._project()
        rows = []
        for track, clip, record in _puppets(project):
            locked = bool(video_track_locked(project, track))
            row = dict(puppet_id=record['id'], puppet_revision=puppet_revision(record), clip_id=clip.id, track_id=track.id,
                       start_s=_seconds(clip.timeline_in_ms), end_s=_seconds(clip.timeline_out_ms), enabled=bool(clip.enabled),
                       locked=locked, editable=not locked and not _on_main(project, track))
            try:
                document = self._puppet_document(record['doc'])
                row.update(name=document['name'], canvas=document['canvas'], counts=counts(document, record))
            except BridgeError as error:
                row.update(unreadable=str(error))
            rows.append(row)
        components = {}
        for name in optional_components.COMPONENT_IDS:
            try:
                components[name] = optional_components.status(name)
            except Exception as error:  # noqa: BLE001 - one broken entry does not hide the puppets
                components[name] = f'unreadable: {type(error).__name__}'
        return {**self.snapshot(page, project), 'puppets': rows, 'components': components,
                'components_note': 'puppet-core-pack draws puppets (pictures and playback). The person installs components in '
                                   '模型工坊 → 扩展组件; these tools never download anything.'}

    def op_puppet_get_structure(self, puppet_id='', clip_id='', job_id='', sections=None):
        subject = self._puppet_seen(puppet_id, clip_id, job_id)
        return dict(puppet_id=subject.record['id'], puppet_revision=subject.revision, name=subject.document['name'],
                    clip_id=subject.clip.id if subject.clip is not None else None, project_revision=self.bridge.revision,
                    **structure(subject, sections))

    def op_puppet_get_bounds(self, puppet_id='', clip_id='', job_id='', targets=None, at_s=None, params=None):
        subject = self._puppet_seen(puppet_id, clip_id, job_id)
        if targets is not None and (not isinstance(targets, list) or len(targets) > 500):
            raise _bad('targets 须是 id 的列表')
        ms = self._source_ms(subject, at_s)
        return dict(puppet_id=subject.record['id'], puppet_revision=subject.revision, at_s=_timeline_s(subject.timing, ms),
                    unit='canvas pixels, y down', canvas=subject.document['canvas'],
                    bounds=bounds(subject.document, with_params(subject, params), ms, targets))

    def op_puppet_observe_snapshot(self, puppet_id='', clip_id='', job_id='', ticket='', **view):
        if ticket:                                      # the stdio process asks whether a picture is ready
            self.require_access()
            state = self._puppet_observer.state(ticket) if self._puppet_observer is not None else None
            if state is None:
                raise BridgeError('not_found', '没有这张图片，请重新请求')
            if state['status'] == 'failed':
                raise BridgeError(*state['error'])
            return state
        subject = self._puppet_seen(puppet_id, clip_id, job_id)
        return dict(puppet_id=subject.record['id'], puppet_revision=subject.revision, **self._observe(subject, view))

    def _observe(self, subject, view) -> dict:
        """The ticket of one picture of ``subject``, whose document is in the library. ``view``: the arguments of
        ``puppet_observe_snapshot``."""
        from . import puppet_observer as observer
        view = dict(view or {})
        given = {name: view.pop(name, None) for name in ('at_s', 'params', 'roi', 'overlays', 'bone', 'sweep', 'max_side')}
        if view:
            raise _bad(f'没有参数 {", ".join(view)}')
        overlays, side = self._overlays(given['overlays']), self._side(given['max_side'], 1024)
        ms, record = self._source_ms(subject, given['at_s']), with_params(subject, given['params'])
        moments, columns = [(record, ms, '')], 1
        if given['sweep']:
            moments, columns = self._sweep(subject, given['sweep'], given['params'], ms)
        bone = str(given['bone'] or '').removeprefix('bone:')
        if bone and all(item['id'] != bone for item in subject.document.get('bones') or ()):
            raise BridgeError('not_found', f'没有骨骼 {bone}')
        ticket = self._picture(observer.snapshot(subject.document, moments, columns=columns, overlays=overlays, bone=bone, side=side,
                                                 roi=self._roi(subject, given['roi'], record, ms)))
        return dict(ticket=ticket, at_s=_timeline_s(subject.timing, ms))

    @staticmethod
    def _overlays(value) -> list:
        from .puppet_observer import OVERLAYS
        value = [] if value is None else [value] if isinstance(value, str) else value
        if not isinstance(value, list) or any(name not in OVERLAYS for name in value):
            raise _bad(f'overlays 只能是 {", ".join(OVERLAYS)}')
        return value

    @staticmethod
    def _side(value, otherwise) -> int:
        from .puppet_observer import SIDES
        return otherwise if value is None else round(_number(value, 'max_side', *SIDES))

    @staticmethod
    def _roi(subject, roi, record, ms):
        """(x, y, width, height) in canvas pixels of [x, y, w, h] or of a target ('part:p3', 'tag:head') with air round it."""
        if roi is None or roi == []:
            return None
        if isinstance(roi, str):
            found = bounds(subject.document, record, ms, [roi])[0]
            if 'width' not in found:
                raise BridgeError('not_found', f'没有 {roi}，或它没有大小；请给 [x, y, 宽, 高]')
            air = .12*max(found['width'], found['height'], 8)
            roi = [found['x']-air, found['y']-air, found['width']+2*air, found['height']+2*air]
        if not isinstance(roi, list) or len(roi) != 4:
            raise _bad('roi 须是 [x, y, 宽, 高]（画布像素），或一个 id 如 part:p3')
        x, y, width, height = (_number(value, 'roi', -1e5, 1e5) for value in roi)
        if width < 4 or height < 4 or max(width, height) > 40*min(width, height):
            raise _bad('roi 太小或太窄')
        stage = subject.document['stage']
        if x >= stage['x']+stage['width'] or y >= stage['y']+stage['height'] or x+width <= stage['x'] or y+height <= stage['y']:
            raise _bad('roi 在画面外')
        return x, y, width, height

    def _sweep(self, subject, sweep, params, ms):
        """One cell for each pair of values: the first parameter across, the second down."""
        if not isinstance(sweep, dict) or not 1 <= len(sweep) <= 2:
            raise _bad('sweep 须是 {参数 id: [值, …]}，一个或两个参数')
        axes = []
        for name, values in sweep.items():
            if not isinstance(values, list) or not 1 <= len(values) <= MOST_SWEEP:
                raise _bad(f'sweep 里 {name} 要给 1 到 {MOST_SWEEP} 个值')
            axes.append((str(name).removeprefix('param:'), values))
        if len(axes) == 1:
            axes.append((None, [None]))
        (across, columns), (down, rows) = axes
        if len(columns)*len(rows) > MOST_CELLS:
            raise _bad(f'sweep 最多 {MOST_CELLS} 格')
        moments = []
        for low in rows:
            for left in columns:
                held = {**(params or {}), across: left, **({down: low} if down is not None else {})}
                moments.append((with_params(subject, held), ms, f'{across}={left:g}'+(f' {down}={low:g}' if down is not None else '')))
        return moments, len(columns)

    def _picture(self, draw, suffix='.png') -> str:
        from . import puppet_observer as observer
        from ..puppet import picture
        if picture.renderer_identity() == 'none':       # no need to start a thread to learn that
            raise BridgeError('configuration_required', observer.unavailable('not_installed'))
        if self._puppet_observer is None:
            self._puppet_observer = observer.Observer()
        return self._puppet_observer.submit(draw, suffix)

    def op_puppet_render_preview_strip(self, puppet_id='', start_s=None, end_s=None, clip_id='', frames=8, overlays=None, roi=None,
                                       max_side=None, as_video=False):
        from . import puppet_observer as observer
        subject = self._puppet_seen(puppet_id, clip_id)
        timing = subject.timing
        start = _seconds(timing.timeline_in_ms) if start_s is None else _number(start_s, 'start_s', 0, 86400)
        end = min(start+4, _seconds(timing.timeline_out_ms)) if end_s is None else _number(end_s, 'end_s', 0, 86400)
        if not start < end:
            raise _bad('end_s 要在 start_s 之后')
        overlays, record = self._overlays(overlays), subject.record
        self._source_ms(subject, start), self._source_ms(subject, end)      # both inside the clip
        if as_video:
            return self._film(subject, start, end, roi, self._side(max_side, 512))
        if isinstance(frames, bool) or not isinstance(frames, int) or not 2 <= frames <= MOST_FRAMES:
            raise _bad(f'frames 须是 2 至 {MOST_FRAMES} 的整数')
        times = [start+(end-start)*k/(frames-1) for k in range(frames)]
        moments = [(record, self._source_ms(subject, at), f'{at:.2f}s') for at in times]
        view = self._roi(subject, roi, record, moments[0][1])
        columns = observer.columns_for(frames, view) if view else None     # framed by what is drawn: worked out there
        ticket = self._picture(observer.snapshot(subject.document, moments, columns=columns, overlays=overlays, roi=view,
                                                 side=self._side(max_side, 1280)))
        return dict(puppet_id=record['id'], puppet_revision=subject.revision, ticket=ticket, start_s=start, end_s=end, frames=frames)

    def _film(self, subject, start, end, roi, side):
        from . import puppet_observer as observer
        from ..puppet.clip_binding import frame_rate
        if end-start > VIDEO_S:
            raise _bad(f'动态预览最长 {VIDEO_S} 秒')
        page, project = self.bridge._project()
        fps = min(VIDEO_FPS, frame_rate(subject.record))
        moments = [(subject.record, self._source_ms(subject, start+k/fps)) for k in range(max(2, int((end-start)*fps)))]
        view, document = self._roi(subject, roi, subject.record, moments[0][1]), subject.document
        self.require_idle()

        def work(token, progress):
            ticket = self._picture(observer.film(document, moments, fps=fps, roi=view, side=side, progress=progress,
                                                 cancelled=lambda: token.is_cancelled), '.webp')
            try:
                state = self._puppet_observer.wait(ticket, lambda: token.is_cancelled)
            except InterruptedError:
                token.raise_if_cancelled()
                raise BridgeError('cancelled', '已取消') from None
            if state['status'] == 'failed':
                raise BridgeError(*state['error'])
            state.pop('status')
            return dict(path=str(observer.folder()/state.pop('file')), format='animated WebP', **state,
                        note=f'kept for {observer.DAYS} days at most')
        return self.run_job('puppet_preview_video', self.snapshot(page, project), work, check_before_apply=False)

    # ---------------------------------------------------------------- writing a puppet that is there
    def _puppet_to_change(self, project_id, revision, puppet_id, puppet_revision, clip_id):
        page, project = self.require_project(project_id, revision)
        subject = self._puppet_at(project, puppet_id, clip_id)
        if str(puppet_revision) != subject.revision:
            raise BridgeError('stale_puppet', '木偶在你读取之后改过，请重新读取 puppet_revision 和结构')
        self._check_editable(project, subject.track)
        return page, project, subject

    @staticmethod
    def _check_editable(project, track):
        from ..studio.puppet_session import ON_MAIN
        from ..timeline.studio_clip_edit import video_track_locked
        if video_track_locked(project, track):
            raise BridgeError('locked', '轨道已锁定，请先在 Studio 里解锁')
        if _on_main(project, track):
            raise BridgeError('refused', ON_MAIN)

    @staticmethod
    def _label(label, otherwise) -> str:
        from ..i18n import tr
        return tr('AI 木偶：{label}', label=str(label or '').strip()[:60] or tr(otherwise))

    def _stepped(self, subject, steps, numbered=True) -> Edit:
        """All the steps on copies, or ``plan_failed`` naming the one that did not go."""
        from ..puppet import document as documents

        def run(checked):
            edit = Edit(subject.document, subject.record, subject.timing,
                        lambda: _Alphas(subject.document, self._memory('_puppet_alphas')))
            for place, step in enumerate(steps, 1):
                before = edit.document
                try:
                    edit.step(step)
                    if checked and edit.document is not before:
                        documents.validate(edit.document)
                except (BridgeError, documents.PuppetDocumentError) as error:
                    if not numbered:
                        raise error if isinstance(error, BridgeError) else BridgeError('refused', str(error)) from None
                    name = step.get('op') if isinstance(step, dict) else step
                    raise BridgeError('plan_failed', f'第 {place} 步（{name}）没有通过：{error}。整批都没有应用。') from None
            return edit
        edit = run(False)
        if edit.document is not subject.document:
            try:
                edit.document = documents.validate(edit.document)
            except documents.PuppetDocumentError as error:
                run(True)                               # which step it was
                raise BridgeError('plan_failed', f'做完之后的木偶不成立：{error}。整批都没有应用。') from None
        return edit

    def _written(self, page, project, subject, document, record, label):
        """The change as one undo step; what is on the clip now."""
        from ..puppet import store
        from ..studio.puppet_commands import set_puppet_command
        if document is not subject.document:
            try:
                record = {**record, 'doc': store.put_document(document)}
            except OSError as error:
                raise BridgeError('execution_failed', f'木偶没能存到硬盘上：{error.strerror or error}') from None
        if record == subject.record:
            raise BridgeError('refused', '没有需要修改的地方')
        page.undo_stack.push(set_puppet_command(project, subject.track.id, subject.clip.id, record, label))
        if hasattr(page, '_sync_video_compositor'):
            page._sync_video_compositor(int(getattr(getattr(page, 'timeline', None), 'playhead_ms', 0) or 0))
        return replace(subject, document=document, record=record)

    def _changed(self, page, project, subject, edit, action, label, observe, **said):
        """The answer of a write that is worked out at once."""
        after, apply = Subject(edit.document, edit.record, subject.timing, subject.track, subject.clip), _action(action)
        if edit.document is subject.document and edit.record == subject.record:
            raise BridgeError('refused', '没有需要修改的地方')
        if apply:
            after = self._written(page, project, subject, edit.document, edit.record, label)
        at_s = (observe or {}).get('at_s') if isinstance(observe, dict) else None
        ms = self._source_ms(after, at_s)
        answer = dict(self.snapshot(page, project), action=action, applied=apply, puppet_id=subject.record['id'],
                      clip_id=subject.clip.id, puppet_revision=after.revision if apply else subject.revision, steps=edit.done,
                      counts=dict(before=counts(subject.document, subject.record), after=counts(after.document, after.record)),
                      bounds=bounds(after.document, after.record, ms, ['all', *edit.touched[:40]]), bounds_at_s=_timeline_s(subject.timing, ms), **said)
        if apply:
            answer['undoable'] = True
        if observe is not None and observe is not False:
            try:
                answer.update(self._observe(self._filed(after), observe if isinstance(observe, dict) else {}))
            except BridgeError as error:                # the change itself went well
                answer['picture_error'] = f'[{error.code}] {error}'
        return answer

    @staticmethod
    def _filed(subject) -> Subject:
        """The same with its document in the library, where the engine reads it."""
        from ..puppet import store
        return replace(subject, record={**subject.record, 'doc': store.put_document(subject.document)})

    def op_puppet_edit_transaction(self, project_id, revision, puppet_id, puppet_revision, steps, label='', action='preview', clip_id='',
                                   observe=None):
        if not isinstance(steps, list) or not steps:
            raise _bad('steps 须是非空列表：[{"op": "add_bone", "head": [x, y], "tail": [x, y]}, …]')
        if len(steps) > MOST_STEPS:
            raise _bad(f'一次最多 {MOST_STEPS} 步')
        _action(action)
        page, project, subject = self._puppet_to_change(project_id, revision, puppet_id, puppet_revision, clip_id)
        return self._changed(page, project, subject, self._stepped(subject, steps), action, self._label(label, '修改木偶'), observe)

    # ---------------------------------------------------------------- jobs
    def _prepared(self, job_id, kind=None):
        job = self.get_owned_job(job_id, kind)
        if job.get('status') != 'completed':
            raise BridgeError('job_not_ready', '这个任务还没有可用的结果；请先用 get_job 查询')
        found = self._memory('_puppet_prepared').get(str(job_id))
        if found is None:
            raise BridgeError('job_not_ready', '这次预览的结果已不在（已采用、程序重启过，或之后又预览了几次），请重新预览')
        return found

    def _start(self, kind, page, project, work, action, label, told):
        """A job whose ``work(token, progress)`` gives a ``Change`` or a ``Placing``; ``told(result)`` what to say of it."""
        apply = _action(action)

        def finished(result, job):
            said = dict(told(result))
            if apply:
                return {**said, **self._use(result, label)}
            kept = self._memory('_puppet_prepared')
            kept[job['job_id']] = result
            while len(kept) > PREPARED:
                kept.popitem(last=False)
            return {**said, 'applied': False,
                    'next': 'Look at it with puppet_observe_snapshot(job_id=...) or puppet_get_structure(job_id=...), '
                            f'then call {kind} again with action="apply" and this job_id.'}
        return self.run_job(kind, self.snapshot(page, project), work, finished, check_before_apply=apply)

    def _adopt(self, kind, project_id, revision, job_id, label):
        """``apply`` with a previewed job's id alone."""
        page, project = self.require_project(project_id, revision)
        result = self._prepared(job_id, kind)
        answer = self._use(result, label)
        self._memory('_puppet_prepared').pop(str(job_id), None)
        page, project = self.bridge._project()
        return {**self.snapshot(page, project), 'job_id': job_id, **answer}

    def _use(self, result, label) -> dict:
        self.require_access('allow_edits')
        page, project = self.bridge._project()
        if isinstance(result, Change):
            subject = self._clip_of(project, result.clip_id)
            if subject.record != result.before:
                raise BridgeError('stale_puppet', '木偶在这次预览之后改过，请重新预览')
            self._check_editable(project, subject.track)
            after = self._written(page, project, subject, result.document, result.record, label)
            return dict(applied=True, undoable=True, puppet_id=after.record['id'], clip_id=after.clip.id, puppet_revision=after.revision)
        from ..studio.puppet_import import placed_command
        command = placed_command(project, result.made, result.name, result.track_id, result.at_ms, result.length_ms)
        command.setText(label)
        page.undo_stack.push(command)
        if command.made_track and hasattr(page, '_ensure_timeline_lane_space'):
            page._ensure_timeline_lane_space()
        for refresh in ('_sync_video_empty_state', '_refresh_edit_playback_state'):
            if hasattr(page, refresh):
                getattr(page, refresh)()
        if hasattr(page, 'timeline'):
            page.timeline.refresh_media_graph()
        page, project = self.bridge._project()
        placed = next(record for _track, clip, record in _puppets(project) if clip.id == command.clip_id)
        return dict(applied=True, undoable=True, puppet_id=result.made.puppet_id, clip_id=command.clip_id, track_id=command.track_id,
                    puppet_revision=puppet_revision(placed))

    def _place(self, page, project, track_id, at_s) -> tuple[str, int]:
        if track_id and all(track.id != str(track_id) for track in project.video_tracks):
            raise BridgeError('not_found', f'没有视频轨道 {track_id}')
        if at_s is None:
            return str(track_id or ''), int(getattr(getattr(page, 'timeline', None), 'playhead_ms', 0) or 0)
        return str(track_id or ''), round(_number(at_s, 'at_s', 0, 86400)*1000)

    @staticmethod
    def _file_character(imported, name, track_id, at_ms, token, rig, length_ms=None) -> Placing:
        """In the job's thread: the character filed, rigged when ``rig``."""
        from ..puppet import store
        from ..studio.puppet_import import filed
        try:
            made = filed(imported, lambda: token.is_cancelled, rig)
        except InterruptedError:
            token.raise_if_cancelled()
            raise
        if made.rigged is not None:                     # one undo step here, not two
            made = replace(made, document=made.rigged, rigged=None)
        return Placing(made, name, track_id, at_ms, store.get_document(made.document), length_ms)

    @staticmethod
    def _about(result) -> dict:
        """What a previewed job says of the puppet it made."""
        document = result.document
        record = result.record if isinstance(result, Change) else {}
        said = dict(name=document['name'], canvas=document['canvas'], counts=counts(document, record),
                    parts=[dict(id='part:'+part['id'], name=part['name'], tags=part['tags'], visible=part['visible'])
                           for part in document['parts'][:200]],
                    parameters=['param:'+item['id'] for item in document.get('parameters') or ()],
                    animations=[item['name'] for item in document.get('animations') or ()])
        if isinstance(result, Placing):
            said.update(puppet_id=result.made.puppet_id, notes=list(result.made.notes), at_s=_seconds(result.at_ms))
            if result.length_ms is not None:
                said['end_s'] = _seconds(result.at_ms+result.length_ms)
        return said

    def op_puppet_import_asset(self, project_id, revision, path='', job_id='', action='preview', name='', track_id='', at_s=None, rig=True,
                               label='', end_s=None):
        label = self._label(label, '导入角色')
        if job_id:
            if not _action(action) or path or end_s is not None:
                raise _bad('用 job_id 时只给 action="apply"，不再给 path 和 end_s')
            return self._adopt('puppet_import_asset', project_id, revision, job_id, label)
        from .production_media import _path
        _action(action)
        page, project = self.require_project(project_id, revision)
        source = _path(str(path))
        (track_id, at_ms), name = self._place(page, project, track_id, at_s), str(name or '').strip()[:80]
        length = None
        if end_s is not None:
            length = round(_number(end_s, 'end_s', 0, 86400)*1000)-at_ms
            if length <= 0:
                raise _bad(f'end_s 要在片段开始（{_seconds(at_ms)} 秒）之后')

        def work(token, progress):
            from ..puppet.layers import CannotImport
            progress({'message': '正在读取文件'})
            try:
                if source.suffix.lower() in PICTURES:
                    imported, wants = _single_picture(source), False
                else:
                    from ..studio.puppet_import import read
                    imported, wants = read(source)
            except CannotImport as error:
                raise BridgeError('invalid_media', str(error)) from None
            token.raise_if_cancelled()
            progress({'message': '正在保存贴图和自动绑骨' if wants and rig else '正在保存贴图'})
            return self._file_character(imported, name or imported.name or source.stem, track_id, at_ms, token, bool(wants and rig),
                                        length)
        return self._start('puppet_import_asset', page, project, work, action, label, self._about)

    def op_puppet_bind_speech_animation(self, project_id, revision, puppet_id='', puppet_revision='', speaker='', strength=None, mouth=None,
                                        head=None, body=None, head_part='', remove=False, job_id='', action='preview', clip_id='',
                                        label=''):
        label = self._label(label, '跟着说话')
        if job_id:
            if not _action(action) or puppet_id:
                raise _bad('用 job_id 时只给 action="apply"，不再给 puppet_id')
            return self._adopt('puppet_bind_speech_animation', project_id, revision, job_id, label)
        motion = _module('speech_motion')
        page, project, subject = self._puppet_to_change(project_id, revision, puppet_id, puppet_revision, clip_id)
        if remove:
            edit = Edit(subject.document, motion.without_speech(subject.record, subject.clip), subject.timing, None)
            return self._changed(page, project, subject, edit, action, label, None)
        speakers = {found: (shown, spoken) for found, shown, spoken in motion.speakers(project, subject.clip)}
        wanted = next((found for found, (shown, _n) in speakers.items() if speaker and speaker in (found, shown)), speaker)
        if wanted and wanted not in speakers:
            raise BridgeError('not_found', f'没有说话人 {speaker}；有：'+'、'.join(f'{found}（{shown}，{n} 条）' for found, (shown, n) in speakers.items()))
        if head_part:
            head_part = self._head_part(subject.document, head_part)
        chosen = {**motion.DEFAULTS, **{key: value for key, value in dict(mouth=mouth, head=head, body=body).items() if value is not None},
                  'head_part': head_part}
        if strength is not None:
            chosen['strength'] = _number(strength, 'strength', 0, 1)

        def said(error):
            return BridgeError('refused', motion.WHY.get(getattr(error, 'code', ''), str(error)))
        try:
            heard = motion.snapshot(project, subject.clip, wanted)
        except motion.SpeechError as error:
            raise said(error) from None

        def work(token, progress):
            progress({'message': '正在听声音的大小'})
            try:
                loud = motion.loudness(heard, lambda: token.is_cancelled)
                token.raise_if_cancelled()
                keys = motion.speech_keys(heard.words, loud, subject.document, {**chosen, 'rate': heard.rate})
                record = motion.with_speech(subject.record, heard, keys, chosen)
            except motion.SpeechError as error:
                raise said(error) from None
            return Change(subject.clip.id, subject.record, subject.document, record)

        def told(change):
            channels = change.record['speech']['channels']
            return dict(puppet_id=subject.record['id'], speaker=wanted or 'everybody', words=len(heard.words), settings=chosen,
                        channels={name: len(change.record['keys'][name]) for name in channels},
                        note='An estimate from the subtitles and the loudness, not exact lip reading.')
        return self._start('puppet_bind_speech_animation', page, project, work, action, label, told)

    @staticmethod
    def _head_part(document, value) -> str:
        kind, _colon, name = str(value).partition(':')
        section = {'pin': 'pins', 'bone': 'bones'}.get(kind)
        if section is None or all(item['id'] != name for item in document.get(section) or ()):
            raise BridgeError('not_found', 'head_part 须是一根骨骼（bone:<id>）或一个弯曲钉（pin:<id>）')
        return str(value)

    # ---------------------------------------------------------------- whole setups out of one call
    def op_puppet_apply_physics_preset(self, project_id, revision, puppet_id, puppet_revision, targets, preset='breeze', soft=None,
                                       bounce=None, wind=None, wind_left=None, depth=None, period=None, action='preview', clip_id='',
                                       observe=None, label=''):
        page, project, subject = self._puppet_to_change(project_id, revision, puppet_id, puppet_revision, clip_id)
        feel = {key: value for key, value in dict(soft=soft, bounce=bounce, wind=wind, wind_left=wind_left, depth=depth, period=period).items()
                if value is not None}
        if not isinstance(targets, list) or not 1 <= len(targets) <= MOST_STEPS:
            raise _bad(f'targets 须是 1 至 {MOST_STEPS} 项的列表')
        steps, alphas = [], _Alphas(subject.document, self._memory('_puppet_alphas'))
        for target in targets:
            target = dict(chain=target) if isinstance(target, str) and target.startswith('chain:') else \
                dict(part=target) if isinstance(target, str) else dict(stroke=target) if isinstance(target, list) else target
            if not isinstance(target, dict) or set(target)-{'chain', 'part', 'stroke', 'name'}:
                raise _bad('targets 的每一项：摆动链 id、零件 id / 名字 / 标签、一串 [x, y]，或 {"part", "stroke", "name"}')
            if target.get('chain'):
                steps.append(dict(op='set_physics', chain=target['chain'], preset=preset, **feel))
                continue
            named = _parts_named(subject.document, target['part']) if target.get('part') else [None]
            for part in named:
                stroke = target.get('stroke') or _stroke(subject.document, part, alphas[part])
                steps.append(dict(op='add_chain', stroke=stroke, preset=preset, name=target.get('name') or _name_of(subject.document, part),
                                  **({'part': 'part:'+part} if part else {}), **feel))
        if len(steps) > MOST_STEPS:
            raise _bad(f'一次最多 {MOST_STEPS} 条摆动链')
        return self._changed(page, project, subject, self._stepped(subject, steps), action, self._label(label, '加摆动'), observe)


    def op_puppet_setup_parameter_rig(self, project_id, revision, puppet_id, puppet_revision, parameters=None, keyforms=None,
                                      expressions=None, action='preview', clip_id='', observe=None, label=''):
        page, project, subject = self._puppet_to_change(project_id, revision, puppet_id, puppet_revision, clip_id)
        known, steps = {item['id'] for item in subject.document.get('parameters') or ()}, []
        for words, rows in (('parameters', parameters), ('keyforms', keyforms), ('expressions', expressions)):
            if rows is not None and (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)):
                raise _bad(f'{words} 须是对象的列表')
        for row in parameters or ():
            there = str(row.get('param', '')).removeprefix('param:') in known
            steps.append(dict(row, op='set_parameter' if there else 'add_parameter'))
        steps += [dict(row, op='set_keyform') for row in keyforms or ()]
        steps += [dict(row, op='set_expression') for row in expressions or ()]
        if not 1 <= len(steps) <= MOST_STEPS:
            raise _bad(f'parameters、keyforms、expressions 一共 1 至 {MOST_STEPS} 项')
        return self._changed(page, project, subject, self._stepped(subject, steps), action, self._label(label, '设置参数'), observe)

    def op_puppet_auto_rig(self, project_id, revision, puppet_id='', puppet_revision='', mode='geometric_psd', joints=None, job_id='',
                           action='preview', clip_id='', label=''):
        label = self._label(label, '自动绑定骨骼')
        if job_id:
            if not _action(action) or puppet_id:
                raise _bad('用 job_id 时只给 action="apply"，不再给 puppet_id')
            return self._adopt('puppet_auto_rig', project_id, revision, job_id, label)
        if mode not in ('geometric_psd', 'single_image_pins', 'ai_pose_rig'):
            raise _bad('mode 只能是 geometric_psd、single_image_pins 或 ai_pose_rig')
        page, project, subject = self._puppet_to_change(project_id, revision, puppet_id, puppet_revision, clip_id)
        document = subject.document
        _module('auto_rig' if mode == 'geometric_psd' else 'ai_pose')
        if joints is not None:
            joints = _joints(joints, document)
        if mode == 'single_image_pins' and (len(document['parts']) > 1 or document['pins']):
            raise BridgeError('refused', '图钉模式只用于还没有图钉的单张图；分层的角色请用 geometric_psd')

        def work(token, progress):
            from ..puppet import document as documents, layers
            progress({'message': '正在看图'})
            alphas = layers.alphas(document, layers.stored_textures(document))
            token.raise_if_cancelled()
            progress({'message': '正在绑定'})
            try:
                if mode == 'geometric_psd':
                    made = _module('auto_rig').rigged(document, alphas)
                elif mode == 'ai_pose_rig':
                    found = joints or _asked_joints(document, lambda: token.is_cancelled)
                    made = _module('ai_pose').pose_bones(document, found, alphas)
                else:
                    made = _pinned(document, joints, alphas)
            except InterruptedError:
                token.raise_if_cancelled()
                raise
            except _module('ai_pose').PoseUnavailable as error:
                raise BridgeError('refused', str(error)) from None
            return Change(subject.clip.id, subject.record, documents.validate(made), subject.record)
        return self._start('puppet_auto_rig', page, project, work, action, label, lambda result: dict(self._about(result), mode=mode, bones=[
            dict(id='bone:'+bone['id'], name=bone['name'], parent=bone.get('parent')) for bone in result.document.get('bones') or ()]))

    def op_puppet_decompose_image(self, project_id, revision, path='', clip_id='', job_id='', action='preview', layers=None, rig=True, name='',
                                  track_id='', at_s=None, label=''):
        label = self._label(label, '拆层导入')
        if job_id:
            if not _action(action) or path or clip_id:
                raise _bad('用 job_id 时只给 action="apply"，不再给 path 或 clip_id')
            return self._adopt('puppet_decompose_image', project_id, revision, job_id, label)
        from .production_media import _path
        _action(action)
        page, project = self.require_project(project_id, revision)
        splitter = _module('ai_layers')
        if bool(path) == bool(clip_id):
            raise _bad('给 path 或 clip_id 其中一个')
        source = _path(str(path)) if path else self._picture_of(project, str(clip_id))
        if source.suffix.lower() not in PICTURES:
            raise _bad('只能拆一张图片（'+'、'.join(PICTURES)+'）；分层的 PSD 请直接用 puppet_import_asset')
        pieces = None if layers is None else _pieces(layers, splitter)
        state = splitter.model_state()
        if state != 'ready':
            raise BridgeError('configuration_required', f'{splitter.ModelMissing(state)}。MCP 不会代为下载。')
        (track_id, at_ms), name = self._place(page, project, track_id, at_s), str(name or '').strip()[:80]
        if clip_id and at_s is None:
            at_ms = next(int(clip.timeline_in_ms) for track in project.video_tracks for clip in track.clips if clip.id == str(clip_id))

        def work(token, progress):
            import numpy as np
            from PIL import Image, ImageOps
            from ..puppet.layers import CannotImport, document_from
            progress({'message': '正在读取图片'})
            try:
                with Image.open(source) as opened:
                    rgba = np.array(ImageOps.exif_transpose(opened).convert('RGBA'))
                made = splitter.decompose(rgba, pieces if pieces is not None else splitter.proposals(rgba),
                                          progress=lambda share, words: progress({'message': words, 'share': round(share, 2)}),
                                          stopped=lambda: token.is_cancelled)
                imported = document_from(made, name or source.stem, (rgba.shape[1], rgba.shape[0]), source='ai_layers', notes=made.notes)
            except InterruptedError:
                token.raise_if_cancelled()
                raise
            except splitter.ModelMissing as error:
                raise BridgeError('configuration_required', f'{error}。MCP 不会代为下载。') from None
            except (splitter.CannotDecompose, CannotImport) as error:
                raise BridgeError('refused', str(error)) from None
            return self._file_character(imported, name or source.stem, track_id, at_ms, token, rig)
        return self._start('puppet_decompose_image', page, project, work, action, label, self._about)

    def _picture_of(self, project, clip_id) -> Path:
        """The picture a clip shows, or the one a single-picture puppet is made of."""
        from ..puppet import store
        for track in project.video_tracks:
            for clip in track.clips:
                if clip.id == clip_id:
                    record = _bound(clip)
                    if record is not None:
                        document = self._puppet_document(record['doc'])
                        if len(document['parts']) != 1:
                            raise BridgeError('refused', '这个木偶已经分层了')
                        return Path(store.texture_path(document['textures'][0]['sha256']))
                    asset = next((asset for asset in project.media_pool if asset.asset_id == clip.asset_id), None)
                    source = Path(asset.canonical_source) if asset is not None else None
                    if source is None or not source.is_file():
                        raise BridgeError('not_found', '这个片段的图片文件找不到')
                    return source
        raise BridgeError('not_found', f'找不到片段 {clip_id}')


# ---------------------------------------------------------------- helpers of the whole setups

JOINTS = ('head_top', 'head', 'nose', 'chin', 'neck', 'hip', *(f'{name}_{side}' for side in 'lr' for name in (
    'shoulder', 'elbow', 'wrist', 'hand', 'hip', 'knee', 'ankle', 'toe')))


def _joints(value, document) -> dict:
    """The agent's joints as ``ai_pose`` takes them: {name: [x, y, 1]} in canvas pixels."""
    if not isinstance(value, dict) or not value:
        raise _bad('joints 须是 {关节: [x, y]}，画布像素')
    if unknown := [name for name in value if name not in JOINTS]:
        raise _bad(f'不认识的关节 {", ".join(map(str, unknown))}；可用 {", ".join(JOINTS)}')
    if not {'neck', 'chin', 'head'} & set(value):
        raise _bad('至少要给 neck 或 chin')
    wide, high = document['canvas']['width'], document['canvas']['height']
    out = {}
    for name, at in value.items():
        if not isinstance(at, (list, tuple)) or len(at) not in (2, 3):
            raise _bad(f'{name} 须是 [x, y]')
        out[name] = [_number(at[0], name, -.25*wide, 1.25*wide), _number(at[1], name, -.25*high, 1.25*high), 1.]
    return out


def _flat(document):
    """The character at rest, RGBA, one pixel for each of the canvas's up to 2048, and how many that is."""
    from ..puppet import layers
    stage = document['stage']
    share = min(1., 2048/max(stage['width'], stage['height']))
    size = max(1, round(stage['width']*share)), max(1, round(stage['height']*share))
    return layers.flattened(document, layers.stored_textures(document), size), share


def _asked_joints(document, stopped) -> dict:
    """The joints the pose model sees, in canvas pixels."""
    pose = _module('ai_pose')
    if not pose.installed():
        raise BridgeError('configuration_required', '找关节的模型（DWPose）还没装，MCP 不会代为下载。可以自己看图给 joints（先用 '
                          'puppet_observe_snapshot 叠 grid 量坐标），或者请用户在木偶的自动绑骨里下载。')
    rgba, share = _flat(document)
    stage = document['stage']
    found, _seen = pose.trusted(pose.joints(rgba, stopped=stopped), pose.template_joints(rgba))
    return {name: [x/share+stage['x'], y/share+stage['y'], sure] for name, (x, y, sure) in found.items()}


def _pinned(document, joints, alphas) -> dict:
    """A single picture held at its feet or its hip and bent at the neck; what stands up from the head sways."""
    import numpy as np
    from ..puppet import rig
    pose, part = _module('ai_pose'), document['parts'][0]
    alpha, (left, top, width, height) = alphas[part['id']], part['rect']
    kx, ky = width/alpha.shape[1], height/alpha.shape[0]
    if joints:
        found = joints
    else:
        rgba, share = _flat(document)
        stage = document['stage']
        found = {name: [x/share+stage['x'], y/share+stage['y'], sure] for name, (x, y, sure) in pose.template_joints(rgba).items()}
    box = pose.figure_box(alpha)
    neck = found.get('neck') or found.get('chin')
    if neck is None or box is None:
        raise BridgeError('refused', '没看出头在哪里，请给 joints（至少 neck 和 hip）')
    made, high = document, box[3]-box[1]
    held = [found[name] for name in ('ankle_l', 'ankle_r', 'hip') if name in found]
    if not held:                                        # a bust: held at the bottom, where the picture is widest there
        row = int(box[3]-1-.02*high)
        columns = np.flatnonzero(alpha[row] > 128)
        if len(columns):
            held = [[left+columns[np.abs(columns-columns.mean()).argmin()]*kx, top+row*ky, 1]]
        # A head fills nearly all of it then: it turns above its chin, so that there is something between the two.
        neck = [neck[0], min(neck[1], top+(box[3]-.3*high)*ky)]
    from ..i18n import tr
    put = 0
    for at in held:
        try:
            made, _pin = rig.add_pin(made, 'fixed', at[:2], name=tr('固定'), alpha=alpha)
            put += 1
        except rig.RigError:                            # two feet side by side: one pin holds both
            pass
    if not put:
        raise BridgeError('refused', '没有地方能放固定钉，请给 joints（至少 neck 和 hip）')
    try:
        made, _pin = rig.add_pin(made, 'bend', neck[:2], name=tr('头'), alpha=alpha)
    except rig.RigError as error:
        from .puppet_steps import refusals
        raise BridgeError('refused', refusals().get(error.code, error.code)) from None
    local = {name: [(at[0]-left)/kx, (at[1]-top)/ky, at[2]] for name, at in found.items()}
    for ear in pose.ears_on_top(alpha, local) if 'chin' in local else ():
        if ear is not None:
            # From the middle of what is at its foot, on the side of the head, to the middle of its tip: ears lean.
            x0, y0, x1, y1 = (max(0, int(value)) for value in ear)
            seen, half, band = alpha[y0:y1, x0:x1] > 128, (x1-x0)//2, max(1, (y1-y0)//6)
            foot = seen[-band:, half:] if x0+x1 < box[0]+box[2] else seen[-band:, :half]
            tip = np.flatnonzero(seen[:band+band//2].any(0))
            base = np.flatnonzero(foot.any(0))
            if not len(tip) or not len(base):
                continue
            start = x0+(half if x0+x1 < box[0]+box[2] else 0)+base.mean(), y1-band/2
            stroke = [(left+x*kx, top+y*ky) for x, y in (start, (x0+tip.mean(), y0+band))]
            try:
                made, _chain = rig.add_chain(made, stroke, name=tr('耳朵'), preset='inertia', alpha=alpha)
            except rig.RigError:                        # it sways with the head then
                pass
    return made


def _pieces(value, splitter) -> list:
    """The agent's layers as ``ai_layers.decompose`` takes them."""
    if not isinstance(value, list) or not 1 <= len(value) <= 40:
        raise _bad('layers 须是 1 至 40 项的列表')
    pieces = []
    for row in value:
        if not isinstance(row, dict) or not (row.get('points') or row.get('box')):
            raise _bad('layers 的每一项要有 points 或 box')
        if unknown := set(row)-{'name', 'tag', 'points', 'exclude', 'box'}:
            raise _bad(f'layers 里没有 {", ".join(sorted(unknown))}')
        points = []
        for key, mark in (('points', 1), ('exclude', 0)):
            for at in row.get(key) or ():
                if not isinstance(at, (list, tuple)) or len(at) not in (2, 3):
                    raise _bad(f'{key} 须是 [[x, y], …]')
                points.append([_number(at[0], key), _number(at[1], key), mark if len(at) == 2 else int(bool(at[2]))])
        box = row.get('box')
        if box is not None and (not isinstance(box, list) or len(box) != 4):
            raise _bad('box 须是 [左, 上, 右, 下]')
        pieces.append(splitter.piece(dict(name=str(row.get('name') or ''), tag=str(row.get('tag') or ''), points=points or None, box=box)))
    return splitter.in_order(pieces)


def _single_picture(source: Path):
    """One picture as a character of one part, as 「做成木偶」 makes it."""
    import hashlib
    import io
    import uuid
    from PIL import Image, ImageOps
    from ..i18n import tr
    from ..puppet import document as documents
    from ..puppet.layers import CannotImport, Imported
    try:
        with Image.open(source) as opened:
            if opened.width*opened.height > 100_000_000:
                raise CannotImport(tr('图片太大，请先缩小一些'))
            image = ImageOps.exif_transpose(opened).convert('RGBA')
    except CannotImport:
        raise
    except Exception as error:
        raise CannotImport(tr('这张图片读不出来，文件可能移动过或已损坏')) from error
    if max(image.size) > 4096:
        image.thumbnail((4096, 4096), Image.Resampling.HAMMING)
    encoded = io.BytesIO()
    image.save(encoded, 'PNG', compress_level=1)
    png = encoded.getvalue()
    document = documents.new_document(puppet_id=uuid.uuid4().hex, name=source.stem, width=image.width, height=image.height,
                                      texture_sha=hashlib.sha256(png).hexdigest())
    return Imported(document, {document['textures'][0]['id']: png}, source.stem, [])


def _parts_named(document, value) -> list[str]:
    """Part ids for an id, a name or a tag."""
    bare = str(value).removeprefix('part:').removeprefix('tag:')
    found = [part['id'] for part in document['parts'] if part['id'] == bare and not str(value).startswith('tag:')]
    found = found or [part['id'] for part in document['parts'] if part['name'] == bare or bare in part['tags']]
    if not found:
        raise BridgeError('not_found', f'没有零件 {value}（按 id、名字、标签都没找到）')
    return found


def _name_of(document, part) -> str:
    return next((item['name'] for item in document['parts'] if item['id'] == part), '')


def _stroke(document, part, alpha) -> list:
    """A line down the middle of what a part shows, in canvas pixels: from its top, or for one wider than high from the
    end nearer to the middle of the canvas."""
    import numpy as np
    x, y, width, height = next(item['rect'] for item in document['parts'] if item['id'] == part)
    if part == document['parts'][0]['id'] and len(document['parts']) == 1:
        raise _bad('单张图要给 stroke：从不动的根到会摆的梢，一串 [x, y]')
    seen = alpha > 32
    rows, columns = np.flatnonzero(seen.any(1)), np.flatnonzero(seen.any(0))
    if not len(rows):
        raise BridgeError('refused', '这个零件是空的')
    kx, ky = width/alpha.shape[1], height/alpha.shape[0]
    tall = (rows[-1]-rows[0])*ky >= (columns[-1]-columns[0])*kx
    lines, points = rows if tall else columns, []
    for share in (.05, .28, .51, .74, .95):
        line = int(lines[0]+(lines[-1]-lines[0])*share)
        across = np.flatnonzero(seen[line] if tall else seen[:, line])
        if len(across):
            middle = float(across[np.argmin(np.abs(across-np.median(across)))])
            points.append((x+(middle+.5)*kx, y+(line+.5)*ky) if tall else (x+(line+.5)*kx, y+(middle+.5)*ky))
    if not tall and abs(points[-1][0]-document['canvas']['width']/2) < abs(points[0][0]-document['canvas']['width']/2):
        points.reverse()
    return [[round(px, 1), round(py, 1)] for px, py in points]
