"""User-confirmed highlight proposals. Keep frames and the exact editable plan in RAM."""
from __future__ import annotations

import base64
import copy
import math

from .mcp_bridge import BridgeError


def render(project, plan, provider, progress, cancel, previous, settings):
    from ..app import bunny_permissions, bunny_vision
    from ..caption_design import huazi_preview
    if not plan['items']:
        return plan, {}
    vision = bool(bunny_permissions.load().get('see_screen') and bunny_vision.support(settings)[0])

    def stopped():
        return cancel() or (vision and not bunny_permissions.load().get('see_screen'))

    return huazi_preview.render(project, plan, provider, progress, stopped, previous, vision=vision)


def screen_allowed():
    from ..app import bunny_permissions
    if not bunny_permissions.load().get('see_screen'):
        raise BridgeError('not_permitted', '请先在兔白权限中允许截图看画面。')


class HuaziOperations:
    _huazi = None

    def _selection(self, plan_id, *, review=False):
        self.require_access('allow_edits')
        self.bridge._expire()
        record = self._huazi
        entry = self.bridge.plans.get(str(plan_id))
        if not record or entry is None or entry.id != record['id'] or entry.status not in (
                'previewed', 'awaiting_approval'):
            raise BridgeError('unknown_plan', '花字方案已过期、已替换或不存在。')
        page, project = self.check_snapshot(record['snapshot'])
        if review:
            screen_allowed()
            if not entry.changes or any(item['id'] not in record['seen'] for item in entry.changes):
                raise BridgeError('unreviewed', '请先逐句取得所有花字预览。')
        return page, project, record

    def op_get_huazi_preview(self, plan_id, number):
        from .mcp_common import MAX_LINE_BYTES
        _, _, record = self._selection(plan_id)
        screen_allowed()
        if type(number) is not int or not any(row['id'] == number for row in record['plan']['items']):
            raise BridgeError('bad_params', '请使用方案列出的字幕编号。')
        data = record['pictures'].get(number)
        if not data or not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise BridgeError('missing_preview', '花字预览尚未生成。')
        if len(data)*4//3 > MAX_LINE_BYTES-1024:
            from io import BytesIO
            from PIL import Image
            out = BytesIO()
            with Image.open(BytesIO(data)) as image:
                image.thumbnail((960, 960))
                image.save(out, format='PNG')
            data = out.getvalue()
        screen_allowed()
        record['seen'].add(number)
        return dict(number=number, data=base64.b64encode(data).decode('ascii'))

    def op_plan_huazi(self, project_id, revision, prompt, scope=None, density=None):
        page, project = self.require_project(project_id, revision)
        if scope is not None and (not isinstance(scope, list) or not scope or any(
                type(n) is not int or not 1 <= n <= len(project.cues) for n in scope)):
            raise BridgeError('bad_params', '范围请用字幕编号列表。')
        if density is not None and (type(density) not in (int, float) or not math.isfinite(density)
                                    or not 0 < density <= 10):
            raise BridgeError('bad_params', '请给出每分钟的花字条数，最多 10 条。')
        return self._pick(page, project, prompt, scope=scope, density=density)

    def op_revise_huazi(self, plan_id, prompt):
        self.require_idle()
        page, project, record = self._selection(plan_id)
        return self._pick(page, project, prompt, previous=(record['plan'], record['pictures']))

    def _pick(self, page, project, prompt, previous=None, **options):
        from ..caption_design import huazi, huazi_styles
        from ..providers.ai_providers import provider_for_stage
        from .production_text import _settings
        if not isinstance(prompt, str) or not prompt.strip():
            raise BridgeError('bad_params', '请说明要做的花字。')
        settings = _settings('polish')
        snapshot = self.snapshot(page, project)
        source = copy.deepcopy(project)

        def work(token, progress):
            def cancel():
                return token.is_cancelled

            progress('读字幕')
            rows = huazi_styles.rows(source)
            provider = provider_for_stage(settings, 'polish')
            progress('挑句子')
            if previous is None:
                plan = huazi.plan(provider, rows, prompt, cancel=cancel, **options)
            else:
                plan = huazi.revise(provider, rows, previous[0], prompt, cancel=cancel)
            token.raise_if_cancelled()
            return render(source, plan, provider, progress, cancel, previous, settings)

        def publish(result, job):
            self.require_access('allow_edits')
            plan, pictures = result
            changes = plan['items']
            self._huazi = None
            if not changes:
                return dict(count=0, applied=False, message='没有选中适合做花字的字幕。')
            public = self.bridge._new_plan('huazi', project, dict(looks=plan['looks'], palette=plan['palette']),
                                           f'套用 {len(changes)} 句花字，只换外观', copy.deepcopy(changes))
            self._huazi = dict(id=public['plan_id'], snapshot=snapshot, plan=plan, pictures=pictures, seen=set())
            return dict(plan_id=public['plan_id'], cue_numbers=[item['id'] for item in changes],
                        count=len(changes), applied=False)

        return self.run_job('revise_huazi' if previous else 'plan_huazi', snapshot, work, publish,
                            summarize_cancelled=lambda *_: {})

    def apply_huazi(self, plan, page):
        from ..timeline.huazi_commands import command
        current, project, record = self._selection(plan.id, review=True)
        if page is not current or plan.changes != record['plan']['items']:
            raise BridgeError('stale', '花字已变化，请重新预览。')
        self.require_idle()
        page.undo_stack.push(command(project, record['plan'], changed=getattr(page, '_changed', None)))
        self._huazi = None
