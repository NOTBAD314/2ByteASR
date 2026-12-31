"""代理交接（2026-12-14）：外部代理用程式码做好的画面和字幕外观，不进工作台也能放进工程，放进去以后照样能改。

命令行（``timeline/cut_cli.py`` 的 ``--ai-cut new / style / overlay / lottie``）和 MCP（``local_mcp/production_handoff``）
只调这里的函数，两边做出来的工程一样：

* ``blank_project`` / ``new_project``：一个媒体文件建工程（它整段放在 V1，和工作台拖进第一个文件一样），
  可带字幕文件（应用自己的导入：SRT、VTT、ASS、LRC、2ByteASR 字幕 JSON）和外观。
* ``look_change``：字幕样式（``SubtitleStyle`` 的字段）和 Web 主题（``2byte.web-visual-theme`` v1，写进
  ``project.style_recipes[样式 id]['webTheme']``，由应用自带的 Remotion 渲染）。``apply_look`` 直接改（命令行），
  ``look_command`` 是一步撤销（MCP）。
* ``overlay_command``：一个视频或图片放到 V1 上方的「叠加」轨。FFV1（.mkv，bgra / yuva444p）和 ProRes 4444（.mov）
  的透明照样合成，嵌套序列的画面就是这样叠的；WebM（VP8/VP9）的透明内置解码器读不到，``warnings`` 里说。
* ``lottie_command``：Lottie（``.json`` / ``.lottie``）照工作台的导入变成一组图层（``lottie_import``）。

放进去的都是工作台自己的东西：样式在样式卡里改，Web 主题在主题面板里换，叠加片段和 Lottie 图层在变换卡里拖。
所有检查都在动工程之前做完，有问题时 ``HandoffError.problems`` 一次列出全部。
"""
from __future__ import annotations

import copy
import json
import math
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_STYLE = 'default'
OVERLAY_TRACK = '叠加'
FITS = ('contain', 'cover', 'stretch')
UNSET = object()                        # ``theme`` not mentioned: the style keeps the theme it has
_COLOR = re.compile(r'^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')
# SubtitleStyle field -> (kind, *limits). Positions are pixels of the picture; alignment is the numpad
# (1 bottom left, 2 bottom centre, 5 middle, 8 top centre ...), as in ASS.
STYLE_FIELDS = {
    'font_family': ('text', 120),
    'font_size': ('number', 4., 600.),
    'primary_color': ('color',), 'outline_color': ('color',), 'outline2_color': ('color',), 'back_color': ('color',),
    'outline_width': ('number', 0., 60.), 'outline2_width': ('number', 0., 60.), 'shadow': ('number', 0., 60.),
    'bold': ('bool',), 'italic': ('bool',), 'underline': ('bool',),
    'spacing': ('number', -50., 200.),
    'alignment': ('int', 1, 9),
    'border_style': ('choice', 1, 3),
    'margin_l': ('int', 0, 4000), 'margin_r': ('int', 0, 4000), 'margin_v': ('int', 0, 4000),
    'position_x': ('position', 0), 'position_y': ('position', 1),
    'scale_x': ('number', 1., 1000.), 'scale_y': ('number', 1., 1000.),
}
# What a web theme's native mirror may set on the style (the fallback for mpv and older builds).
_MIRRORED = ('primary_color', 'outline_color', 'outline_width', 'outline2_color', 'outline2_width', 'back_color',
             'font_size', 'font_family')
_CUE_OWN = {'text_marks', 'original', 'translation', 'translation_group', 'text_alignment'}


class HandoffError(ValueError):
    """Everything wrong with a request, in plain words (``problems``); raised before anything changes."""

    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(dict.fromkeys(str(item) for item in problems))
        super().__init__('；'.join(self.problems))


def read_json(value, what):
    """``value`` itself when it is an object, else the JSON file it names."""
    if isinstance(value, dict):
        return value
    path = Path(str(value))
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        raise HandoffError(f'{what}：找不到文件 {path}') from None
    except (OSError, ValueError) as error:
        raise HandoffError(f'{what}：{path.name} 不是能读的 JSON（{error}）') from None
    if not isinstance(data, dict):
        raise HandoffError(f'{what}：{path.name} 里要是一个 JSON 对象')
    return data


def canvas(project):
    return int(project.media.width or 0) or 1920, int(project.media.height or 0) or 1080


def _file(path, what):
    path = Path(str(path)).expanduser()
    if not path.is_file():
        raise HandoffError(f'{what}：找不到文件 {path}')
    return path.resolve()


def _number(value, name, low, high, problems, *, whole=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        problems.append(f'{name} 要是数字')
        return None
    if not low <= value <= high:
        problems.append(f'{name} 要在 {low:g} 到 {high:g} 之间')
        return None
    if whole and value != int(value):
        problems.append(f'{name} 要是整数')
        return None
    return int(value) if whole else float(value)


# ---------------------------------------------------------------- styles and web themes

def style_values(raw, size) -> dict:
    """Checked ``SubtitleStyle`` changes from ``raw`` ({field: value}); ``size`` is the picture (width, height)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise HandoffError('样式要是 {字段: 值} 的对象')
    problems, values = [], {}
    if unknown := sorted(set(raw) - set(STYLE_FIELDS)):
        problems.append(f'样式没有这些字段：{"、".join(unknown)}；能用的：{"、".join(STYLE_FIELDS)}')
    for name, value in raw.items():
        rule = STYLE_FIELDS.get(name)
        if rule is None:
            continue
        kind = rule[0]
        if kind == 'text':
            text = str(value or '').strip() if isinstance(value, str) else ''
            if not text or len(text) > rule[1]:
                problems.append(f'{name} 要是 1 到 {rule[1]} 个字的文字')
                continue
            values[name] = text
        elif kind == 'color':
            if not isinstance(value, str) or not _COLOR.match(value.strip()):
                problems.append(f'{name} 要写成 #RRGGBB 或 #AARRGGBB')
                continue
            values[name] = value.strip().upper()
        elif kind == 'bool':
            if not isinstance(value, bool):
                problems.append(f'{name} 要是 true 或 false')
                continue
            values[name] = value
        elif kind == 'choice':
            if value not in rule[1:] or isinstance(value, bool):
                problems.append(f'{name} 只能是 {" 或 ".join(map(str, rule[1:]))}')
                continue
            values[name] = int(value)
        elif kind == 'position':
            if value is None:
                values[name] = None                 # back to the alignment and margins
                continue
            checked = _number(value, name, 0, size[rule[1]], problems)
            if checked is not None:
                values[name] = int(round(checked))
        else:
            checked = _number(value, name, rule[1], rule[2], problems, whole=kind == 'int')
            if checked is not None:
                values[name] = checked
    if problems:
        raise HandoffError(problems)
    return values


def web_theme(raw) -> dict:
    """A checked web theme document (``2byte.web-visual-theme`` v1) from an object or a JSON file."""
    from ..caption_design.web_theme import WEB_THEME_SCHEMA, WEB_THEME_VERSION, WebThemeDocument, WebThemeValidationError
    data = read_json(raw, 'Web 主题')
    if data.get('schema', WEB_THEME_SCHEMA) != WEB_THEME_SCHEMA or data.get('version', WEB_THEME_VERSION) != WEB_THEME_VERSION:
        raise HandoffError(f'Web 主题要是 {WEB_THEME_SCHEMA} 第 {WEB_THEME_VERSION} 版')
    try:
        return WebThemeDocument.from_dict(data).to_dict()
    except (WebThemeValidationError, TypeError, ValueError) as error:
        raise HandoffError(f'Web 主题用不了：{error}') from None


_HOST_RULE = re.compile(r'(?:^|[},\s])\.wt-cue\s*(?:,[^{]*)?\{([^}]*)\}')
_PLACED = re.compile(r'(?:^|;)\s*(left|right|top|bottom|transform|translate|margin[a-z-]*)\s*:', re.I)


def theme_warnings(document) -> list:
    """What a theme does that the host undoes. The host's ``.wt-cue`` covers the whole picture and the host
    owns its placement, so a theme that moves ``.wt-cue`` itself ends up at the top of the picture."""
    css = str(document.get('cueCss') or '') + '\n' + str(document.get('stageCss') or '')
    moved = sorted({match.group(1).lower() for rule in _HOST_RULE.finditer(css)
                    for match in _PLACED.finditer(rule.group(1))})
    if not moved:
        return []
    return [f'主题直接给 .wt-cue 写了 {"、".join(moved)}。应用里的 .wt-cue 铺满整个画面、位置由应用管，这样写字幕会跑到'
            f'画面顶上。把字幕条包进主题自己的 class 再摆位置，例如 .wt-cue {{ position:absolute; inset:0; }} '
            f'.bar {{ position:absolute; left:50%; bottom:5%; transform:translateX(-50%); }}']


def preflight_theme(raw) -> dict:
    """Reject unsafe placement and silent field loss before applying generated themes."""
    if not isinstance(raw, dict):
        raise HandoffError('webTheme 必须为 JSON 对象')
    errors = []
    for key in ('palette', 'appearance', 'motionSpec'):
        if key in raw and not isinstance(raw[key], dict):
            errors.append(f'webTheme.{key} 必须为对象')
    for key in ('name', 'concept', 'cueHtml', 'cueCss', 'stageHtml', 'stageCss', 'notes'):
        if key in raw and not isinstance(raw[key], str):
            errors.append(f'webTheme.{key} 必须为字符串')
    if errors:
        raise HandoffError(errors)
    document = web_theme(raw)
    for key in raw.keys() - document.keys():
        if not (key in ('appearance', 'motionSpec') and not raw[key]):
            errors.append(f'webTheme.{key} 未知字段')
    for section in ('appearance', 'palette'):
        for key, value in raw.get(section, {}).items():
            clean = document.get(section, {}).get(key)
            if clean is None or (isinstance(clean, bool) != isinstance(value, bool)) or clean != value:
                errors.append(f'webTheme.{section}.{key} 不支持或超出范围，收到 {str(value)[:60]}')
    errors.extend('webTheme.cueCss/stageCss: ' + warning for warning in theme_warnings(document))
    if errors:
        raise HandoffError(errors)
    return document


def _font_warning(family):
    from ..caption_style.font_metadata import resolve_local_face
    try:
        _face, warning = resolve_local_face(family)
    except Exception:                                   # noqa: BLE001 -- a font scan fault only loses the warning
        return ''
    return warning


def _installed(family):
    return bool(family) and not _font_warning(family).startswith('缺失字体')


def _theme_recipe(style, document) -> dict:
    """The advanced recipe a web theme lives in, as the Studio's theme panel stores it."""
    from ..caption_style.style_recipe import StyleRecipe
    recipe = StyleRecipe(
        name=document['name'], engine='remotion',
        typography={'fontFamily': style.font_family, 'fontSize': float(style.font_size), 'bold': bool(style.bold)},
        colors={'fill': style.primary_color, 'outline': style.outline_color, 'background': style.back_color},
        outline={'color': style.outline_color, 'width': float(style.outline_width),
                 'layers': [{'color': style.outline_color, 'width': float(style.outline_width)},
                            {'color': style.outline2_color or '#000000', 'width': float(style.outline2_width)}]},
        web_theme=document)
    return recipe.to_dict()


def _synced_recipe(raw, style, values) -> dict:
    """An existing advanced recipe with the colours just set on the style (the style's font and size win anyway)."""
    from ..caption_style.style_recipe import StyleRecipe
    recipe = copy.deepcopy(raw)
    if 'primary_color' in values:
        recipe.setdefault('colors', {})['fill'] = style.primary_color
    if 'outline_color' in values or 'outline_width' in values:
        outline = recipe.setdefault('outline', {})
        outline.update(color=style.outline_color, width=float(style.outline_width))
        if isinstance(outline.get('layers'), list) and outline['layers'] and isinstance(outline['layers'][0], dict):
            outline['layers'][0].update(color=style.outline_color, width=float(style.outline_width))
        recipe.setdefault('colors', {})['outline'] = style.outline_color
    return StyleRecipe.from_dict(recipe).to_dict()


@dataclass
class Look:
    """A computed caption look change; nothing in the project has changed yet."""
    style_id: str
    styles: list
    style_recipes: dict
    changed: list = field(default_factory=list)
    cue_ids: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    theme: str = ''                         # the web theme's name, '' when the style has none afterwards

    def summary(self) -> dict:
        return {'style_id': self.style_id, 'changed': self.changed, 'cues': len(self.cue_ids),
                'web_theme': self.theme, 'warnings': self.warnings}


def look_change(project, *, style=None, theme=UNSET, style_id=DEFAULT_STYLE) -> Look:
    """The project's styles and recipes after setting ``style`` fields and/or a web ``theme`` on one style.

    ``theme``: a theme document or a JSON file; ``None`` takes the style's advanced recipe off (back to a plain
    caption); left out, the style keeps what it has and only its colours follow ``style``. A theme's own
    ``appearance`` wins over the style when it renders, as in the Studio; the style fills what it leaves open."""
    styles = copy.deepcopy(project.styles)
    target = next((item for item in styles if item.id == style_id), None)
    if target is None:
        raise HandoffError(f'工程里没有样式 {style_id}；有：{"、".join(item.id for item in styles)}')
    values = style_values(style, canvas(project))
    recipes = copy.deepcopy(project.style_recipes)
    changed, warnings = [], []
    document = web_theme(theme) if theme is not UNSET and theme is not None else None
    if document is not None:
        from ..caption_design.web_theme import WebThemeDocument
        mirror = WebThemeDocument.from_dict(document).native_mirror_style()
        for name in _MIRRORED:
            if name in mirror and name not in values and (name != 'font_family' or _installed(mirror[name])):
                values[name] = mirror[name]
    for name, value in values.items():
        if getattr(target, name) != value:
            setattr(target, name, value)
            changed.append(name)
    target.validate()
    if 'font_family' in values and (warning := _font_warning(target.font_family)):
        warnings.append(warning)
    if document is not None:
        recipes[style_id] = _theme_recipe(target, document)
        changed.append('webTheme')
        warnings.extend(theme_warnings(document))
    elif theme is None:
        if recipes.pop(style_id, None) is not None:
            changed.append('webTheme')
    elif style_id in recipes and values:
        recipes[style_id] = _synced_recipe(recipes[style_id], target, values)
    cue_ids = [cue.id for cue in project.cues if cue.style_id == style_id]
    own = sum(1 for cue in project.cues if cue.style_id == style_id and set(cue.appearance_override or {}) - _CUE_OWN)
    if own:
        warnings.append(f'{own} 条字幕在工作台里单独改过外观，那几条上的单独设置仍然优先')
    if not cue_ids and project.cues:
        warnings.append(f'现在没有字幕用样式 {style_id}')
    theme_name = str(((recipes.get(style_id) or {}).get('webTheme') or {}).get('name') or '')
    return Look(style_id, styles, recipes, changed, cue_ids, warnings, theme_name)


def apply_look(project, look: Look) -> None:
    """Make the change straight away (command line: no undo stack)."""
    project.styles = copy.deepcopy(look.styles)
    project.style_recipes = copy.deepcopy(look.style_recipes)
    for cue in project.cues:
        if cue.id in set(look.cue_ids):
            cue.appearance_generation = int(cue.appearance_generation) + 1


def look_command(project, look: Look, *, text='AI 字幕外观', changed=None):
    """The change as one undoable step: the Studio's own presentation command, so previews refresh."""
    from .studio_commands import SetCuesPresentationCommand
    if look.cue_ids:
        effects = {cue.id: cue.effect_id for cue in project.cues if cue.id in set(look.cue_ids)}
        return SetCuesPresentationCommand(project, look.cue_ids, style_id=look.style_id, effect_id='none',
                                          effect_ids=effects, styles=look.styles, style_recipes=look.style_recipes,
                                          merge_enabled=False, text=text, changed=changed)
    return _styles_command(project, look, text)


def _styles_command(project, look, text):
    """No caption uses the style yet: swap the definitions only."""
    from PySide6.QtGui import QUndoCommand

    class StylesCommand(QUndoCommand):
        def __init__(self):
            super().__init__(text)
            self.before = (copy.deepcopy(project.styles), copy.deepcopy(project.style_recipes))
            self.after = (copy.deepcopy(look.styles), copy.deepcopy(look.style_recipes))

        def redo(self):
            project.styles, project.style_recipes = copy.deepcopy(self.after[0]), copy.deepcopy(self.after[1])

        def undo(self):
            project.styles, project.style_recipes = copy.deepcopy(self.before[0]), copy.deepcopy(self.before[1])

    return StylesCommand()


# ---------------------------------------------------------------- projects

def blank_project(media_path, identity=None):
    """A new project for one media file, as the Studio makes it for the first file dropped in."""
    from ..media.media_service import GLOBAL_MEDIA_SERVICE
    from ..projects.studio_project import StudioMedia, SubtitleProject, hydrate_media_contract
    from .studio_edit_sequence import identity_sequence, store_sequence
    media = _file(media_path, '素材')
    if identity is None:
        try:
            identity = GLOBAL_MEDIA_SERVICE.metadata(media)
        except Exception as error:                      # noqa: BLE001 -- told to the agent in words
            raise HandoffError(f'读不出「{media.name}」：{error}') from None
    if identity.duration_ms <= 0:
        raise HandoffError(f'读不出「{media.name}」的时长，没有建工程')
    project = SubtitleProject(media=StudioMedia(str(media), display_name=media.name, duration_ms=identity.duration_ms,
                                                width=identity.width, height=identity.height,
                                                fingerprint=identity.fingerprint))
    hydrate_media_contract(project, identity.to_dict(), source_path=media)
    # the editable full-source sequence first, so validation makes the V1 lane from it
    store_sequence(project, identity_sequence(project.media))
    project.validate()
    return project


def import_subtitles(project, paths) -> dict:
    """Subtitle files as new caption tracks, through the Studio's own import."""
    from ..projects.subtitle_import import prepare_import
    from .subtitle_import_command import ImportSubtitlesCommand
    paths = [_file(path, '字幕') for path in ([paths] if isinstance(paths, (str, Path)) else paths)]
    plan = prepare_import(project, paths)
    if not plan.cues:
        raise HandoffError(plan.failures or ['字幕文件里没有读到字幕'])
    ImportSubtitlesCommand(project, plan).redo()
    return {'cues': len(plan.cues), 'tracks': [speaker.name for speaker in plan.speakers],
            'warnings': list(dict.fromkeys(plan.failures + plan.warnings))}


def new_project(media_path, *, subtitles=(), style=None, theme=UNSET, style_id=DEFAULT_STYLE, identity=None):
    """``(project, report)``: a project for ``media_path`` with its captions and look, not saved yet.
    ``identity``: the media probe when the caller already has it."""
    project = blank_project(media_path, identity)
    report = {'media': project.media.path, 'width': project.media.width, 'height': project.media.height,
              'duration_s': round(project.media.duration_ms / 1000, 3)}
    if subtitles:
        report['subtitles'] = import_subtitles(project, subtitles)
    if style or theme is not UNSET:
        look = look_change(project, style=style, theme=theme, style_id=style_id)
        apply_look(project, look)
        report['look'] = look.summary()
    project.validate()
    return project, report


# ---------------------------------------------------------------- pictures on top

def _pair(value, name, low, high, problems):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = (value, value)
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        problems.append(f'{name} 要写成 [x, y]')
        return None
    pair = [_number(item, name, low, high, problems) for item in value]
    return None if None in pair else tuple(pair)


def _free_track(working, name, start, end, sound=False):
    """The first track called ``name`` (then ``name 2`` ...) with nothing from start to end; a new one on top.
    ``sound``: the clip brings its own, so the track's sound may not be locked either."""
    from .studio_clip_edit import video_track_locked
    from .studio_media_pool import create_video_track, linked_sound_locked
    number = 1
    while True:
        wanted = name if number == 1 else f'{name} {number}'
        track = next((item for item in working.video_tracks if item.name == wanted), None)
        if track is None:
            return create_video_track(working, wanted, synchronize=False)
        if not video_track_locked(working, track) and not (sound and linked_sound_locked(working, track.id)) and not any(
                clip.timeline_in_ms < end and start < clip.timeline_out_ms for clip in track.clips):
            return track
        number += 1


def overlay_command(project, path, *, start_s=0., duration_s=None, in_s=0., position=(.5, .5), scale=1., opacity=1.,
                    fit='contain', audio=False, track=OVERLAY_TRACK, label='AI 叠加画面'):
    """``(command, info)``: one undoable step that puts a video or picture on the overlay track.

    ``position`` is the centre as canvas fractions (0.5 = middle), ``scale`` 1 = fitted to the canvas by ``fit``.
    Without ``duration_s`` a video plays from ``in_s`` to its end, a picture lasts as long as every new still
    (``still_length``: 3 s, a setting)."""
    from ..media.media_ingest import alpha_notice
    from ..media.media_service import GLOBAL_MEDIA_SERVICE
    from ..projects.studio_project import VideoClip, sync_linked_av_contract
    from .cut_compile import _metadata, is_still
    from .studio_media_commands import media_graph_command
    from .studio_media_pool import MediaAssetLookup, add_media_asset, validate_media_graph
    source = _file(path, '叠加素材')
    try:
        identity = GLOBAL_MEDIA_SERVICE.metadata(source)
    except Exception as error:                          # noqa: BLE001
        raise HandoffError(f'读不出「{source.name}」：{error}') from None
    if not identity.has_video:
        raise HandoffError(f'「{source.name}」没有画面：叠加要视频或图片')
    still = is_still(source)
    problems = []
    start = _number(start_s, 'start_s', 0., 86400., problems)
    source_in = _number(in_s, 'in_s', 0., 86400., problems)
    length = None if duration_s is None else _number(duration_s, 'duration_s', .001, 86400., problems)
    where = _pair(position, 'position', -4., 5., problems)
    size = _pair(scale, 'scale', .01, 20., problems)
    alpha = _number(opacity, 'opacity', 0., 1., problems)
    if fit not in FITS:
        problems.append(f'fit 只能是 {" / ".join(FITS)}')
    if not isinstance(track, str) or not track.strip():
        problems.append('track 要是轨道名')
    if problems:
        raise HandoffError(problems)
    start_ms, in_ms = round(start * 1000), (0 if still else round(source_in * 1000))
    duration_ms, video, audio_info = _metadata(source, identity.to_dict())
    if still:
        from .still_length import default_still_ms
        length_ms = round(length * 1000) if length else default_still_ms()
    else:
        if in_ms >= duration_ms:
            raise HandoffError(f'in_s 超过了「{source.name}」的长度（{duration_ms / 1000:g} 秒）')
        length_ms = round(length * 1000) if length else duration_ms - in_ms
        if in_ms + length_ms > duration_ms + 1:
            raise HandoffError(f'从 {in_ms / 1000:g} 秒起放 {length_ms / 1000:g} 秒超过了「{source.name}」的长度'
                               f'（{duration_ms / 1000:g} 秒）')
        length_ms = min(length_ms, duration_ms - in_ms)
    warnings = []
    if notice := alpha_notice(source.name, identity.alpha):
        warnings.append(notice)
    elif not still and identity.alpha != 'yes':
        warnings.append(f'「{source.name}」没有透明通道，会整块盖住下面的画面；要透明请导出 FFV1（.mkv，bgra 或 yuva444p）'
                        '或 ProRes 4444（.mov）')
    with_sound = bool(audio) and bool(audio_info.get('has_audio'))
    info = {}

    def mutate(working):
        asset = add_media_asset(working, source, fingerprint=str(identity.fingerprint or ''), duration_ms=duration_ms,
                                video_metadata=video, audio_metadata=audio_info, materialize_audio=False,
                                lookup=MediaAssetLookup(working.media_pool))
        lane = _free_track(working, track.strip(), start_ms, start_ms + length_ms, sound=with_sound)
        clip = VideoClip('clip-' + uuid.uuid4().hex[:12], asset.asset_id, in_ms, in_ms + length_ms, start_ms,
                         start_ms + length_ms, audio_enabled=with_sound)
        clip.transform.position_x, clip.transform.position_y = where
        clip.transform.scale_x, clip.transform.scale_y = size
        clip.transform.opacity = alpha
        clip.transform.fit_mode = fit
        clip.validate()
        lane.clips.append(clip)
        lane.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
        sync_linked_av_contract(working)
        validate_media_graph(working)
        info.update(track_id=lane.id, track=lane.name, clip_id=clip.id, asset_id=asset.asset_id)

    command = media_graph_command(project, label, mutate)
    info.update(start_s=start_ms / 1000, end_s=(start_ms + length_ms) / 1000, in_s=in_ms / 1000,
                alpha=identity.alpha or ('picture' if still else 'none'), pixel_format=identity.pixel_format,
                sound=with_sound, warnings=warnings)
    return command, info


def lottie_command(project, path, *, start_s=0., directory=None, measure=None, label=None):
    """``(command, info)``: a Lottie file as layers from ``start_s``, one undoable step (the Studio's import)."""
    from . import lottie_import as li
    source = _file(path, 'Lottie')
    if source.suffix.lower() not in li.SUFFIXES:
        raise HandoffError(f'Lottie 要是 {" 或 ".join(li.SUFFIXES)} 文件')
    problems = []
    start = _number(start_s, 'start_s', 0., 86400., problems)
    if problems:
        raise HandoffError(problems)
    try:
        plan = li.convert(li.load(source), canvas(project), measure)
        command, placed = li.import_command(project, plan, round(start * 1000), directory)
    except li.LottieError as error:
        raise HandoffError(f'读不了 Lottie「{source.name}」：{error}') from None
    if label:
        command.setText(label)
    said = lambda note: f'{note.layer}：{note.plain()}' if note.layer else note.plain()
    info = {'name': plan.name, 'layers': sum(layer.kind != 'null' for layer in plan.layers),
            'start_s': round(start, 3),
            'end_s': round(start + max((layer.end for layer in plan.layers), default=0) / 1000, 3),
            'clips': [{'track_id': track_id, 'clip_id': clip_id} for track_id, clip_id in placed],
            'left_out': [said(note) for note in plan.skipped],
            'done_otherwise': [said(note) for note in plan.changed if note.kind == 'changed']}
    return command, info
