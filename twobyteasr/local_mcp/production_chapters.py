"""MCP chapter operations: read and propose freely, mutate through Studio undo only."""
from .mcp_bridge import BridgeError

CHAPTER_OPERATIONS = frozenset({'get_chapter_bar', 'propose_chapters', 'design_chapter_bar_look',
                                'apply_chapters', 'apply_chapter_bar_look'})


def _checked(action, *args):
    try:
        return action(*args)
    except ValueError as exc:
        raise BridgeError('bad_params', str(exc)) from None


class ChapterOperations:
    def op_get_chapter_bar(self, project_id, revision):
        from ..studio.chapter_actions import get_chapter_bar
        _, project = self.require_project(project_id, revision, permission=None, idle=False)
        return dict(project_id=project_id, revision=revision, **get_chapter_bar(project))

    def op_propose_chapters(self, project_id, revision, chapters=None, count=0, use_ai=False, instruction=''):
        from ..studio.chapter_actions import propose_chapters
        if type(use_ai) is not bool or not isinstance(instruction, str) or len(instruction) > 500:
            raise BridgeError('bad_params', 'use_ai 应为布尔值，instruction 最多 500 字')
        if use_ai:
            from copy import deepcopy
            from ..providers.ai_providers import provider_for_stage
            from ..studio import chapter_plan_ai
            from ..timeline.studio_edit_sequence import projected_cues, timeline_duration_ms
            from .production_text import _settings
            if chapters is not None or type(count) is not int or not 0 <= count <= 100:
                raise BridgeError('bad_params', 'AI 分章请省略 chapters，count 范围为 0–100')
            page, project = self.require_project(project_id, revision)
            duration = int(timeline_duration_ms(project))
            cues = deepcopy(chapter_plan_ai.spoken(projected_cues(project, domain='timeline')))
            if not cues or duration <= 0:
                raise BridgeError('bad_params', '请先添加字幕并确认工程时长')
            settings = _settings('polish')

            def work(token, progress):
                result = chapter_plan_ai.plan_chapters(
                    cues, provider_for_stage(settings, 'polish'), duration_ms=duration,
                    target=f'{count}-{count}' if count else 'auto', extra=instruction,
                    cancel_check=lambda: token.is_cancelled, timeout=90.)
                return dict(chapters=result.chapters, problems=result.problems, applied=False)

            return self.run_job('propose_chapters', self.snapshot(page, project), work,
                                apply=lambda result, job: result)
        if instruction:
            raise BridgeError('bad_params', 'instruction 仅用于 AI 分章')
        _, project = self.require_project(project_id, revision, permission=None, idle=False)
        return dict(project_id=project_id, revision=revision,
                    chapters=_checked(propose_chapters, project, chapters, count))

    def op_design_chapter_bar_look(self, project_id, revision, look=None):
        from ..studio.chapter_actions import design_chapter_bar_look
        _, project = self.require_project(project_id, revision, permission=None, idle=False)
        return dict(project_id=project_id, revision=revision,
                    look=_checked(design_chapter_bar_look, project, look))

    def _chapter_change(self, project_id, revision, action, *args):
        from ..playback.chapter_progress_bar import of_project
        from ..studio.chapter_bar_ui import ChapterBarCommand
        page, project = self.require_project(project_id, revision)
        after = _checked(action, project, *args)
        changed = after != of_project(project)
        if changed:
            page.undo_stack.push(ChapterBarCommand(page, after))
        return dict(self.op_get_chapter_bar(project_id, self.bridge.revision), applied=changed, undoable=changed)

    def op_apply_chapters(self, project_id, revision, chapters, look=None):
        from ..studio.chapter_actions import apply_chapters
        return self._chapter_change(project_id, revision, apply_chapters, chapters, look)

    def op_apply_chapter_bar_look(self, project_id, revision, look=None, colors=None):
        from ..studio.chapter_actions import apply_chapter_bar_look
        return self._chapter_change(project_id, revision, apply_chapter_bar_look, look, colors)
