"""A user's explicit style action, bound to one project, cue and text layer."""
from copy import deepcopy
from dataclasses import dataclass, field
from .scoped_style import merge_patch, style_patch_command
from .scoped_preset import preset_command


def context_key(page):
    return (id(page.project), str(page.selected_cue_id or ''), page.style_layer.currentData())


def _set(target, patch):
    target['fields'].update(deepcopy(patch.get('fields', {})))
    target['recipe'] = merge_patch(target['recipe'], patch.get('recipe', {}))
    if patch.get('preset') is not None:
        target['preset'] = deepcopy(patch['preset'])


@dataclass
class StyleApplication:
    """``preset``, ``fields`` and ``recipe`` are what another scope would get now.

    ``steps`` keeps what the user set in each step of the edit history; ``None`` holds what
    no caption has yet. An undone step leaves the action and a redone one comes back (F29)."""
    key: tuple
    preset: dict | None = None
    fields: dict = field(default_factory=dict)
    recipe: dict = field(default_factory=dict)
    applied: tuple | None = None
    replay: bool = True
    geometry_only: bool = False
    geometry_ops: list = field(default_factory=list)
    place: str | None = None  # the history step the captions stood on when last looked at
    steps: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.preset is not None or self.fields or self.recipe:
            self._step(None, dict(preset=self.preset, fields=self.fields, recipe=self.recipe))

    def _step(self, place, patch):
        _set(self.steps.setdefault(place, dict(preset=None, fields={}, recipe={})), patch)

    def extend(self, patch):
        self._step(None, patch)
        self.fields.update(deepcopy(patch.get('fields', {})))
        self.recipe = merge_patch(self.recipe, patch.get('recipe', {}))
        self.applied = None

    def written(self, place):
        """The captions have everything set so far, as of this step of the history."""
        if None in self.steps:
            self._step(place, self.steps.pop(None))

    def follow(self, history):
        """Keep only what the captions still have after an undo, a redo or a jump in the history."""
        here = history.here()
        if here == self.place:
            return
        held = history.held({*self.steps, self.place} - {None})
        if self.place is not None and self.place not in held:
            self.steps.pop(None, None)  # Never written, and the user went back past it.
        self.place = here
        now = dict(preset=None, fields={}, recipe={})
        for place, patch in self.steps.items():
            if place is None or place in held:
                _set(now, patch)
        self.preset, self.fields, self.recipe = now['preset'], now['fields'], now['recipe']

    @property
    def empty(self):
        return self.preset is None and not (self.fields or self.recipe or self.geometry_ops)

    def command(self, project, scope, *, geometry, changed, cancel_check=None):
        if self.preset is None:
            command=style_patch_command(project, scope.cue_ids, self.fields,
                recipe_patch=self.recipe, layer=scope.layer, changed=changed,cancel_check=cancel_check)
            if self.geometry_ops:
                from .style_plan_ops import augment
                command=augment(project,command,self.geometry_ops,layer=scope.layer,cancel_check=cancel_check)
            return command
        patch = deepcopy(self.preset)
        if not self.geometry_only:
            patch.update(deepcopy(self.fields))
            patch['recipe'] = merge_patch(patch.get('recipe', {}), self.recipe)
        command=preset_command(project, scope.cue_ids, patch, layer=scope.layer,
            apply_geometry=geometry, changed=changed,cancel_check=cancel_check,appearance=not self.geometry_only)
        if self.geometry_ops or self.geometry_only and (self.fields or self.recipe):
            from .style_plan_ops import augment
            command=augment(project,command,self.geometry_ops,
                fields=self.fields if self.geometry_only else None,recipe=self.recipe if self.geometry_only else None,
                layer=scope.layer,cancel_check=cancel_check)
        return command


def changed_count(command):
    if command is not None and hasattr(command,'changed_ids'):return len(command.changed_ids)
    if command is None:return 0
    count=sum(command.before[key] != value for key, value in command.after.items())
    return max(count,len(command.after) if getattr(command,'group_changed',False) else 0)
