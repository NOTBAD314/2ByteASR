"""The steps of ``puppet_edit_transaction``: each changes a puppet's document and its clip's record, both as new objects.

``Edit`` holds one puppet while steps are applied to it; nothing of the project is touched, the caller writes the result
(``production_puppet.py``) or drops it. A step is ``{"op": <name in OPS>, ...its arguments}``; ``"@2"`` in an argument is
the id that step 2 made. Ids are written with their kind (``part:p3``, ``bone:b0``, ``pin:q1``, ``chain:c0``,
``param:head_x``); a bare id is taken where only one kind fits. Places are canvas pixels at rest, turns are degrees
clockwise on screen, times are timeline seconds inside the clip.

A step that cannot be done raises ``BridgeError``. Nothing of ``twobyteasr.puppet`` is imported before a step runs.
"""
from __future__ import annotations

import importlib
import math
import re

from .mcp_bridge import BridgeError

MOST_STEPS = 64
MOST_KEYS = 20000                       # in one set_keys step
BONE_FIELDS = ('rotation', 'x', 'y', 'scale_x', 'scale_y')
PIN_FIELDS = ('x', 'y', 'rotation', 'scale')
FORM_FIELDS = ('x', 'y', 'rotation', 'scale_x', 'scale_y', 'opacity')
PARAM_FIELDS = ('name', 'min', 'max', 'default', 'group', 'auto')
FEEL = ('soft', 'bounce', 'wind', 'wind_left', 'depth', 'period')
_STEP_REF = re.compile(r'@(\d+)')


def bad(message):
    return BridgeError('bad_params', message)


def module(name: str):
    """A module of ``twobyteasr.puppet``, imported now; one this build does not have is said in words."""
    try:
        return importlib.import_module(f'twobyteasr.puppet.{name}')
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith('twobyteasr.'):
            raise BridgeError('configuration_required', f'这个版本的兔白字幕还没有木偶的「{name}」功能，请更新程序') from None
        raise BridgeError('configuration_required', f'木偶的「{name}」功能缺少运行依赖 {exc.name}，请修复安装') from None


def number(value, name, low=-math.inf, high=math.inf) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise bad(f'{name} 必须是数字')
    value = float(value)
    if not (math.isfinite(value) and low <= value <= high):
        raise bad(f'{name} 须在 {low:g} 至 {high:g} 之间' if math.isfinite(low) or math.isfinite(high) else f'{name} 须是有限数')
    return value


def place(value, name) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise bad(f'{name} 须是 [x, y]（画布像素）')
    return number(value[0], name), number(value[1], name)


def text(value, name, longest=80) -> str:
    if not isinstance(value, str) or not value.strip():
        raise bad(f'{name} 须是非空文字')
    return value.strip()[:longest]


def refusals() -> dict:
    """What ``RigError``'s codes mean, in the words the person sees in the app."""
    from ..studio.puppet_session import REFUSALS
    return REFUSALS


class Edit:
    """One puppet under change. ``document`` and ``record`` are replaced by each step, never changed in place.

    ``timing``: the clip (``project_to_source`` takes it). ``alphas()`` -> {part id: its texture's alpha}: asked for
    only when a step needs to know where the picture is visible."""

    def __init__(self, document, record, timing, alphas):
        self.document, self.record, self.timing, self._alphas = document, record, timing, alphas
        self.done = []
        self.touched = []               # targets ('part:p1', ...) whose bounds are worth telling

    def step(self, step) -> dict:
        """Apply one step; its result is also kept in ``done``."""
        from ..puppet.document import PuppetDocumentError
        from ..puppet.rig import RigError
        if not isinstance(step, dict) or not isinstance(step.get('op'), str):
            raise bad('每一步须是 {"op": 操作名, ...参数}')
        name = step['op']
        if name not in OPS:
            raise bad(f'没有操作 {name}；可用：{", ".join(OPS)}')
        args = {key: self._resolved(value) for key, value in step.items() if key != 'op'}
        try:
            result = getattr(self, name)(**args)
        except TypeError as error:
            raise bad(str(error).replace('Edit.', '')) from None
        except RigError as error:
            raise BridgeError('refused', refusals().get(error.code, error.code)) from None
        except PuppetDocumentError as error:
            raise BridgeError('refused', str(error)) from None
        except BridgeError:
            raise
        except (ValueError, KeyError) as error:
            raise BridgeError('refused', str(error.args[0]) if error.args else '这一步做不了') from None
        result = {'op': name, **(result or {})}
        self.done.append(result)
        return result

    def _resolved(self, value):
        if isinstance(value, list):
            return [self._resolved(item) for item in value]
        found = _STEP_REF.fullmatch(value) if isinstance(value, str) else None
        if not found:
            return value
        at = int(found[1])
        if not 1 <= at <= len(self.done):
            raise bad(f'{value} 指向的步骤还没有执行')
        if 'id' not in self.done[at-1]:
            raise bad(f'第 {at} 步没有新建东西，不能用 {value}')
        return self.done[at-1]['id']

    # ---------------------------------------------------------------- finding things
    def _item(self, section, kind, value, words):
        """(the bare id, the item of the document) of 'kind:id' or a bare id."""
        if not isinstance(value, str) or not value:
            raise bad(f'缺少{words}的 id')
        name = value.removeprefix(kind+':')
        for item in self.document.get(section) or ():
            if item['id'] == name:
                return name, item
        raise BridgeError('not_found', f'没有{words} {value}；请先用 puppet_get_structure 读取结构')

    def _with(self, section, name, /, **fields):
        """The document with these fields of one item set, or taken away when None."""
        def changed(item):
            if item['id'] != name:
                return item
            out = {key: value for key, value in item.items() if key not in fields}
            return {**out, **{key: value for key, value in fields.items() if value is not None}}
        self.document = dict(self.document, **{section: [changed(item) for item in self.document.get(section) or ()]})

    def _swaying(self, value):
        """The id ('chain:c0' or 'pin:q1') of a chain or a pin of its own."""
        from ..puppet import rig
        for part in rig.parts(self.document, self.record):
            if part.id == value or part.id.partition(':')[2] == value and part.kind not in ('bone', 'param'):
                return part
        raise BridgeError('not_found', f'没有图钉或摆动链 {value}；请先用 puppet_get_structure 读取结构')

    def _free_id(self, section, letter) -> str:
        taken = {item['id'] for item in self.document.get(section) or ()}
        return next(f'{letter}{n}' for n in range(len(taken)+1) if f'{letter}{n}' not in taken)

    def _touch(self, target):
        if target not in self.touched:
            self.touched.append(target)

    def ms(self, at_s, name='at_s') -> int:
        """The source time a key at this timeline second gets: that of the puppet's frame drawn then."""
        from ..puppet import rig
        from ..timeline.clip_time_mapper import project_to_source
        clip = self.timing
        at = round(number(at_s, name, 0, 86400)*1000)
        if at == int(clip.timeline_out_ms):
            at -= 1
        source = project_to_source(clip, at)
        if source is None:
            raise bad(f'{name} 不在这个片段里（{clip.timeline_in_ms/1000:g}–{clip.timeline_out_ms/1000:g} 秒）')
        return max(rig.frame_time(self.record, source), int(clip.source_in_ms))

    def alpha(self, part):
        return self._alphas()[part]

    def _first_alpha(self):
        """The alpha the pins' functions go by: the first part's."""
        return self.alpha(self.document['parts'][0]['id'])

    def channel(self, name) -> str:
        """A channel that can be keyed on this puppet, or an error that says what is wrong with it."""
        from ..puppet.document import channel_parts
        found = channel_parts(name)
        if found is None or found[0] == 'shape':
            raise bad(f'没有通道 {name}；可用 root.x/.y/.rotation/.scale、pin:<id>.x/.y/.rotation/.scale、'
                      'bone:<id>.rotation/.x/.y/.scale_x/.scale_y、param:<id>、part:<id>.opacity')
        kind, item, _field = found
        sections = {'pin': ('pins', '图钉'), 'bone': ('bones', '骨骼'), 'part': ('parts', '零件'), 'param': ('parameters', '参数')}
        if kind in sections:
            self._item(sections[kind][0], kind, item, sections[kind][1])
            if kind == 'pin':
                from ..puppet import physics
                baked = set(physics.baked(self.record))
                if any(item in chain.get('nodes', ())[1:] for chain in self.document['chains'] if chain['id'] in baked):
                    raise BridgeError('refused', refusals()['baked'])
        return name

    # ---------------------------------------------------------------- names, tags, order
    def rename(self, target, name):
        name, kind = text(name, 'name'), str(target).partition(':')[0]
        sections = {'part': 'parts', 'bone': 'bones', 'param': 'parameters', 'expression': 'expressions', 'animation': 'animations'}
        if kind in sections:
            item, _found = self._item(sections[kind], kind, target, '东西')
            self._with(sections[kind], item, name=name)
        elif kind == 'puppet':
            self.document = dict(self.document, name=name)
        else:
            from ..puppet import rig
            self.document = rig.renamed(self.document, self._swaying(target).id, name)
        return dict(target=target, name=name)

    def set_tags(self, target, tags):
        if not isinstance(tags, list) or not all(isinstance(tag, str) and tag.strip() for tag in tags):
            raise bad('tags 须是文字列表')
        kind, tags = str(target).partition(':')[0], list(dict.fromkeys(tag.strip() for tag in tags))
        if kind not in ('part', 'bone'):
            raise bad('只有零件（part:…）和骨骼（bone:…）有标签')
        section, words = ('parts', '零件') if kind == 'part' else ('bones', '骨骼')
        name, item = self._item(section, kind, target, words)
        groups = [tag for tag in item.get('tags') or () if tag.startswith('group:') and tag not in tags]
        self._with(section, name, tags=tags+groups)
        return dict(target=f'{kind}:{name}', tags=tags+groups)

    def set_visibility(self, target, visible):
        if not isinstance(visible, bool):
            raise bad('visible 须是 true 或 false')
        if str(target).partition(':')[0] == 'part':
            name, _item = self._item('parts', 'part', target, '零件')
            self._with('parts', name, visible=visible)
        else:
            from ..puppet import rig
            self.document = rig.switched(self.document, self._swaying(target).id, not visible)
        return dict(target=target, visible=visible)

    def set_order(self, part, order):
        name, _item = self._item('parts', 'part', part, '零件')
        self._with('parts', name, order=number(order, 'order', -1e6, 1e6))
        return dict(target=f'part:{name}', order=order)

    def set_opacity(self, part, opacity):
        name, _item = self._item('parts', 'part', part, '零件')
        self._with('parts', name, opacity=number(opacity, 'opacity', 0, 1))
        return dict(target=f'part:{name}', opacity=opacity)

    # ---------------------------------------------------------------- bones
    def add_bone(self, head, tail, name='', parent=None, tags=None):
        skeleton = module('skeleton')
        if parent is not None:
            parent, _item = self._item('bones', 'bone', parent, '骨骼')
        self.document, made = skeleton.add_bone(self.document, place(head, 'head'), place(tail, 'tail'), parent=parent,
                                                name=str(name or '').strip()[:80])
        made = made.removeprefix('bone:')
        if not str(name or '').strip():
            self._with('bones', made, name=made)
        if tags:
            self.set_tags('bone:'+made, tags)
        self._touch('bone:'+made)
        return dict(id='bone:'+made, parent=parent)

    def move_bone(self, bone, head=None, tail=None):
        skeleton = module('skeleton')
        name, _item = self._item('bones', 'bone', bone, '骨骼')
        if head is None and tail is None:
            raise bad('要给 head 或 tail')
        self.document = skeleton.bone_moved(self.document, name, head=None if head is None else place(head, 'head'),
                                            tail=None if tail is None else place(tail, 'tail'))
        self._touch('bone:'+name)
        return dict(target='bone:'+name)

    def remove_bone(self, bone):
        skeleton = module('skeleton')
        name, _item = self._item('bones', 'bone', bone, '骨骼')
        self.document, self.record = skeleton.remove_bone(self.document, self.record, name)
        return dict(removed='bone:'+name)

    def parent_bone(self, bone, parent=None):
        skeleton = module('skeleton')
        name, _item = self._item('bones', 'bone', bone, '骨骼')
        if parent is not None:
            parent, _item = self._item('bones', 'bone', parent, '骨骼')
        self.document = skeleton.bone_parented(self.document, name, parent)
        return dict(target='bone:'+name, parent=parent)

    def attach_part(self, part, bone=None):
        skeleton = module('skeleton')
        name, _item = self._item('parts', 'part', part, '零件')
        if bone is not None:
            bone, _item = self._item('bones', 'bone', bone, '骨骼')
        self.document = skeleton.attached(self.document, name, bone)
        self._touch('part:'+name)
        return dict(target='part:'+name, bone=bone)

    def auto_weights(self, part, bones):
        weights = module('weights')
        name, _item = self._item('parts', 'part', part, '零件')
        if not isinstance(bones, list) or not bones:
            raise bad('bones 须是骨骼 id 的列表')
        names = [self._item('bones', 'bone', bone, '骨骼')[0] for bone in bones]
        self.document = weights.auto_weights(self.document, name, names, self.alpha(name))
        self._touch('part:'+name)
        mesh = next((mesh for mesh in self.document['meshes'] if mesh['part'] == name), None)
        return dict(target='part:'+name, bones=names, vertices=len(mesh['vertices'])//2 if mesh else 0)

    # ---------------------------------------------------------------- pins and sway chains
    def add_pin(self, kind, at, name='', part=None):
        from ..puppet import rig
        if kind not in ('fixed', 'position', 'bend'):
            raise bad('kind 须是 fixed / position / bend')
        self.document, made = rig.add_pin(self.document, kind, place(at, 'at'), name=str(name or '').strip()[:80],
                                          **self._on(part))
        self._touch(made)
        return dict(id=made, kind=kind)

    def add_chain(self, stroke, name='', preset='breeze', part=None, **feel):
        from ..puppet import rig
        if not isinstance(stroke, list) or len(stroke) < 2:
            raise bad('stroke 须是至少两个 [x, y] 的列表，第一个是不动的根')
        self.document, made = rig.add_chain(self.document, [place(at, 'stroke') for at in stroke],
                                            name=str(name or '').strip()[:80], preset=_preset(preset),
                                            **self._on(part))
        if feel:
            self.document = rig.with_feel(self.document, made, **_feel(feel))
        self._touch(made)
        return dict(id=made, preset=preset)

    def _on(self, part) -> dict:
        """The part a pin goes on, the first when none is named, and its alpha, for ``rig``'s functions."""
        name = self.document['parts'][0]['id'] if part is None else self._item('parts', 'part', part, '零件')[0]
        return dict(alpha=self.alpha(name), layer=name)

    def move_pin(self, pin, to):
        """A pin's place at rest; its position keys move along, so it goes on moving as it did."""
        from ..puppet import rig
        name, item = self._item('pins', 'pin', pin, '图钉')
        others = dict(self.document, pins=[other for other in self.document['pins'] if other['id'] != name], chains=[])
        mesh = next(mesh for mesh in self.document['meshes'] if mesh['id'] == item['mesh'])
        spot = rig.check_spot(others, item['kind'], place(to, 'to'), **self._on(mesh['part']))
        by = spot[0]-item['position'][0], spot[1]-item['position'][1]
        self._with('pins', name, position=list(spot))
        keys = dict(self.record.get('keys') or {})
        for field, shift in zip('xy', by):
            if keys.get(f'pin:{name}.{field}'):
                keys[f'pin:{name}.{field}'] = [[row[0], row[1]+shift, *row[2:]] for row in keys[f'pin:{name}.{field}']]
        self._keyed(keys)
        self._touch('pin:'+name)
        return dict(target='pin:'+name, at=list(spot))

    def remove_pin(self, pin):
        """A pin, or a whole sway chain."""
        from ..puppet import rig
        found = self._swaying(pin)
        self.document, self.record = rig.remove(self.document, self.record, found.id)
        return dict(removed=found.id)

    def follow(self, target, follows=None):
        from ..puppet import rig
        self.document = rig.following(self.document, self._swaying(target).id,
                                      None if follows is None else self._swaying(follows).id)
        return dict(target=target, follows=follows)

    def set_physics(self, chain, preset=None, **feel):
        from ..puppet import rig
        found = self._swaying(chain)
        if found.kind != 'chain':
            raise bad('只有摆动链（chain:…）能设摆法')
        if preset is None and not feel:
            raise bad('要给 preset 或手感（'+'、'.join(FEEL)+'）')
        if preset is not None:
            self.document = rig.with_preset(self.document, found.id, _preset(preset))
        if feel:
            self.document = rig.with_feel(self.document, found.id, **_feel(feel))
        return dict(target=found.id, feel={key: round(value, 3) if isinstance(value, float) else value
                                           for key, value in rig.feel(self.document, found.id).items()})

    # ---------------------------------------------------------------- parameters, keyforms, expressions
    def add_parameter(self, param, name='', min=0., max=1., default=None, group='', auto=None):    # noqa: A002 - their names
        bare = text(param, 'param').removeprefix('param:')
        if not re.fullmatch(r'[A-Za-z0-9_\-]{1,64}', bare):
            raise bad('参数 id 只能用英文字母、数字、下划线和减号')
        if any(item['id'] == bare for item in self.document.get('parameters') or ()):
            raise bad(f'参数 {bare} 已经有了；改它用 set_parameter')
        low, high = number(min, 'min'), number(max, 'max')
        item = dict(id=bare, name=str(name or '').strip()[:80] or bare, min=low, max=high,
                    default=number(default, 'default', low, high) if default is not None else low if low >= 0 or high <= 0 else 0.,
                    group=str(group or ''), auto=_auto(auto))
        self.document = dict(self.document, parameters=[*(self.document.get('parameters') or ()), item])
        return dict(id='param:'+bare, parameter=item)

    def set_parameter(self, param, **fields):
        bare, item = self._item('parameters', 'param', param, '参数')
        if unknown := set(fields)-set(PARAM_FIELDS):
            raise bad(f'参数没有 {", ".join(sorted(unknown))}；可改 {", ".join(PARAM_FIELDS)}')
        changed = {key: _auto(value) if key == 'auto' else str(value) if key in ('name', 'group') else number(value, key)
                   for key, value in fields.items()}
        items = [{**other, **changed} if other is item else other for other in self.document['parameters']]
        self.document = dict(self.document, parameters=items)
        return dict(target='param:'+bare, parameter={**item, **changed})

    def remove_parameter(self, param):
        bare, _item = self._item('parameters', 'param', param, '参数')
        out = dict(self.document, parameters=[item for item in self.document['parameters'] if item['id'] != bare])
        if 'keyforms' in out:
            out['keyforms'] = [form for form in out['keyforms'] if form['param'] != bare]
        if 'expressions' in out:
            out['expressions'] = [{**item, 'params': {key: value for key, value in item['params'].items() if key != bare}}
                                  for item in out['expressions']]
        self.document = out
        self._keyed({key: rows for key, rows in (self.record.get('keys') or {}).items() if key != 'param:'+bare})
        return dict(removed='param:'+bare)

    def set_keyform(self, param, target, value, remove=False, warp=None, **fields):
        """How a part or a bone looks at one value of a parameter."""
        bare, item = self._item('parameters', 'param', param, '参数')
        kind = str(target).partition(':')[0]
        if kind not in ('part', 'bone'):
            raise bad('target 须是 part:<id> 或 bone:<id>')
        name, _found = self._item(kind+'s', kind, target, '零件' if kind == 'part' else '骨骼')
        target, value = f'{kind}:{name}', number(value, 'value', item['min'], item['max'])
        forms = list(self.document.get('keyforms') or ())
        at = next((k for k, form in enumerate(forms) if form['param'] == bare and form['target'] == target), None)
        steps = list(forms[at]['at']) if at is not None else []
        steps, said = [step for step in steps if step['value'] != value], {}
        if not remove:
            if unknown := set(fields)-set(FORM_FIELDS):
                raise bad(f'关键形状没有 {", ".join(sorted(unknown))}；可用 {", ".join(FORM_FIELDS)}、warp')
            step = dict(value=value, **{key: number(given, key) for key, given in fields.items()})
            if warp is not None:
                if not isinstance(warp, list):
                    raise bad('warp 须是 [dx, dy, …]：每个格点的位移，先行后列')
                step['warp'] = [number(given, 'warp') for given in warp]
            if not steps and value != item['default']:
                steps, said = [dict(value=float(item['default']))], dict(note='默认值那一档还没有，已补上「不变」')
            steps = sorted([*steps, step], key=lambda step: step['value'])
        form = dict(param=bare, target=target, at=steps)
        forms = forms[:max(at, 0)]+([form] if steps else [])+forms[at+1:] if at is not None else forms+([form] if steps else [])
        self.document = dict(self.document, keyforms=forms)
        self._touch(target)
        return dict(target=target, param=bare, values=[step['value'] for step in steps], **said)

    def set_expression(self, name='', params=None, expression=None, remove=False):
        items = list(self.document.get('expressions') or ())
        if expression is not None:
            bare, item = self._item('expressions', 'expression', expression, '表情')
        else:
            bare, item = self._free_id('expressions', 'e'), None
        if remove:
            if item is None:
                raise bad('要给 expression')
            self.document = dict(self.document, expressions=[other for other in items if other is not item])
            return dict(removed='expression:'+bare)
        made = dict(id=bare, name=text(name, 'name') if name or item is None else item['name'],
                    params=self._params(params) if params is not None or item is None else item['params'])
        items = [made if other is item else other for other in items] if item is not None else [*items, made]
        self.document = dict(self.document, expressions=items)
        return dict(id='expression:'+bare, params=made['params'])

    def _params(self, params) -> dict:
        if not isinstance(params, dict) or not params:
            raise bad('params 须是 {参数 id: 值}')
        out = {}
        for key, value in params.items():
            bare, item = self._item('parameters', 'param', key, '参数')
            out[bare] = number(value, key, item['min'], item['max'])
        return out

    def apply_expression(self, expression, at_s, until_s=None):
        """With ``until_s`` an act: the face is there between the two and goes by itself. Without it keys, which stay."""
        parameters = module('parameters')
        bare, _item = self._item('expressions', 'expression', expression, '表情')
        if until_s is not None:
            acts, start, end = module('acts'), self.ms(at_s), self.ms(until_s, 'until_s')
            if end <= start:
                raise bad('until_s 要在 at_s 之后')
            if any(act['start_ms'] < end and act['end_ms'] > start for act in acts.listed(self.record)):
                raise bad('这段时间里已经有一段表演，先用 remove_act 拿掉它或换个时间')
            self.record, act = acts.placed(self.record, start, end, expression=bare)
            self.record = acts.timed(self.record, act, start, end, start, end)
            return dict(act='act:'+act, expression='expression:'+bare, at_s=at_s, until_s=until_s)
        self.record = parameters.expression_applied(self.document, self.record, bare, self.ms(at_s))
        return dict(expression='expression:'+bare, at_s=at_s)

    def remove_act(self, act):
        acts, bare = module('acts'), str(act).removeprefix('act:')
        if acts.act_of(self.record, bare) is None:
            raise bad(f'没有 {act} 这段表演')
        self.record = acts.removed(self.record, bare)
        return dict(removed='act:'+bare)

    # ---------------------------------------------------------------- keys on the clip
    def _keyed(self, keys):
        record = {key: value for key, value in self.record.items() if key != 'keys'}
        self.record = {**record, 'keys': keys} if keys else record

    def set_keys(self, channel, keys, replace=False):
        """``keys``: [[timeline second, value, curve?], ...]; the curve belongs to the stretch that leaves the key."""
        from ..timeline import easing
        channel = self.channel(channel)
        if not isinstance(keys, list) or not keys or len(keys) > MOST_KEYS:
            raise bad(f'keys 须是 [[秒, 值], …] 或 [[秒, 值, 曲线], …]，最多 {MOST_KEYS} 个')
        low, high = -math.inf, math.inf
        if channel.startswith('param:'):
            _bare, item = self._item('parameters', 'param', channel, '参数')
            low, high = item['min'], item['max']
        elif channel.endswith('.opacity'):
            low, high = 0., 1.
        elif channel.endswith('.scale') or channel.startswith('root.scale'):
            low = .01
        rows = {}
        for row in keys:
            if not isinstance(row, list) or len(row) not in (2, 3):
                raise bad('每个关键帧须是 [秒, 值] 或 [秒, 值, 曲线]')
            curve = row[2] if len(row) == 3 else 'linear'
            if not easing.is_valid(curve):
                raise bad(f'没有曲线 {curve}；可用 linear、ease-in、ease-out、ease-in-out、hold、bezier:x1,y1,x2,y2')
            ms = self.ms(row[0], '关键帧的时间')
            rows[ms] = [ms, number(row[1], channel, low, high), curve]
        channels = dict(self.record.get('keys') or {})
        if not replace:
            rows = {**{row[0]: row for row in channels.get(channel) or ()}, **rows}
        channels[channel] = [rows[ms] for ms in sorted(rows)]
        self._keyed(channels)
        return dict(channel=channel, keys=len(channels[channel]))

    def remove_keys(self, target, from_s=None, to_s=None):
        """``target``: a channel, or a whole 'bone:b1', 'param:x', 'pin:q1', 'chain:c0', 'part:p1' or 'root'; without
        times all its keys, else those from ``from_s`` to ``to_s``."""
        from ..puppet import rig
        from ..puppet.document import channel_parts
        channels = dict(self.record.get('keys') or {})
        if from_s is None and to_s is None and str(target).partition(':')[0] in ('pin', 'chain') and channel_parts(target) is None:
            before, found = sum(map(len, channels.values())), self._swaying(target)
            self.record = rig.cleared(self.document, self.record, found.id)
            return dict(target=found.id, removed_keys=before-sum(map(len, (self.record.get('keys') or {}).values())))
        if target in channels:
            names = [target]
        elif target == 'root':
            names = [name for name in channels if name.startswith('root.')]
        elif str(target).startswith('chain:'):
            found = self._swaying(target)
            names = [name for name in channels if any(name.startswith(f'pin:{pin}.') for pin in found.pins)]
        else:
            names = [name for name in channels if name.startswith(f'{target}.')]
        low = -math.inf if from_s is None else self.ms(from_s, 'from_s')
        high = math.inf if to_s is None else self.ms(to_s, 'to_s')
        removed = 0
        for name in names:
            self.channel(name)
            kept = [row for row in channels[name] if not low <= row[0] <= high]
            removed += len(channels[name])-len(kept)
            channels[name] = kept
            if not kept:
                del channels[name]
        self._keyed(channels)
        return dict(target=target, removed_keys=removed)

    def set_animation(self, animation=None, start_s=None, speed=None, loop=None):
        """Which of the document's animations the clip plays; None: none."""
        parameters = module('parameters')
        options = {}
        if animation is not None:
            animation, _item = self._item('animations', 'animation', animation, '动画')
            if start_s is not None:
                options['start_ms'] = self.ms(start_s, 'start_s')
            if speed is not None:
                options['speed'] = number(speed, 'speed', .05, 20)
            if loop is not None:
                options['loop'] = bool(loop)
        self.record = parameters.with_animation(self.record, animation, **options)
        return dict(animation=self.record.get('animation'))


OPS = ('rename', 'set_tags', 'set_visibility', 'set_order', 'set_opacity', 'add_bone', 'move_bone', 'remove_bone',
       'parent_bone', 'attach_part', 'auto_weights', 'add_pin', 'move_pin', 'remove_pin', 'add_chain', 'set_physics', 'follow',
       'add_parameter', 'set_parameter', 'remove_parameter', 'set_keyform', 'set_expression', 'apply_expression', 'remove_act',
       'set_keys', 'remove_keys', 'set_animation')


def _preset(value) -> str:
    from ..puppet.rig import PRESETS
    if value not in PRESETS:
        raise bad(f'没有摆法 {value}；可用：{", ".join(PRESETS)}')
    return value


def _feel(values) -> dict:
    if unknown := set(values)-set(FEEL):
        raise bad(f'不认识的手感 {", ".join(sorted(unknown))}；可用 {", ".join(FEEL)}')
    return {key: bool(value) if key == 'wind_left' else number(value, key, 0, 60 if key == 'period' else 1)
            for key, value in values.items()}


def _auto(value):
    """A parameter's own motion: None, 'breath' | 'blink' | 'sway', or the whole object."""
    if value is None:
        return None
    periods = module('parameters').PERIODS
    value = dict(kind=value) if isinstance(value, str) else value
    if not isinstance(value, dict) or value.get('kind') not in periods:
        raise bad(f'auto 须是 null、{" / ".join(periods)} 或 {{"kind", "period_s", "amount", "seed"}}')
    return dict(kind=value['kind'], period_s=number(value.get('period_s', periods[value['kind']]), 'period_s', .1, 600),
                amount=number(value.get('amount', 1.), 'amount'), seed=int(number(value.get('seed', 0), 'seed', -1e9, 1e9)))
