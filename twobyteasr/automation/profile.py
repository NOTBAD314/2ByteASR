"""Portable references only. Never serialize settings, API credentials or voice vectors."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
import hashlib
import json
import math
from pathlib import Path
import re
from string import Formatter

from ..recognition.recognition_plans import recognition_plan
from ..runtime_paths import user_data_root
from ..storage.atomic_files import write_text_atomic
from ..subtitle_rules.language_rules import SUPPORTED_REQUESTS
from ..subtitle_rules.subtitle_translation import TARGETS

VERSION = 1
FORMATS = ("srt", "ass", "jianying", "video")
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SERIES = re.compile(r"[\w-]{1,128}")


def automation_root() -> Path:
    return user_data_root() / "automation"


def _strings(value, key):
    if not isinstance(value, (list, tuple)) or any(
            not isinstance(v, str) or not v.strip() for v in value):
        raise ValueError(f"{key} 需要非空字符串组成的列表")
    return tuple(dict.fromkeys(v.strip() for v in value))


def _check_template(template):
    if _INVALID.search(template.replace("{index:02d}", "").replace("{index:03d}", "")):
        raise ValueError("命名模板只能是文件名，不能含路径或特殊字符")
    for _, key, spec, conversion in Formatter().parse(template):
        if key is None:
            continue
        if key not in ("stem", "series", "index", "hash") or conversion or (
                spec and (key != "index" or spec not in ("02d", "03d"))):
            raise ValueError("命名模板仅支持 {stem}、{series}、{index}、{index:02d}、{index:03d}、{hash}")


@dataclass(frozen=True)
class AutomationProfile:
    schema_version: int = VERSION
    name: str = "本机字幕"
    recognition_plan: str = "quality"
    recognition_profile_id: str = ""
    language: str = "auto"
    expected_speakers: int = 0
    dialogue_coverage_mode: str = "all_dialogue"
    glossary_ids: tuple[str, ...] = ()
    series_id: str = ""
    use_series_glossaries: bool = True
    host_voiceprint_ids: tuple[str, ...] = ()
    translation: str = "off"
    translation_target: str = "zh-Hans"
    pause_mode: str = "off"
    minimum_pause_s: float = 1.0
    padding_s: float = 0.2
    style_preset: str = ""
    exports: tuple[str, ...] = ("srt",)
    render_preset: str = "recommended"
    output_dir: str = ""
    naming_template: str = "{stem}"
    retries: int = 0
    skip_processed: bool = True
    max_concurrency: int = 1

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(field.default, tuple):
                object.__setattr__(self, field.name, _strings(value, field.name))
            elif isinstance(field.default, float):
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError(f"{field.name} 需要有限数值")
            elif type(value) is not type(field.default):
                raise ValueError(f"配方字段类型不正确 {field.name}")
            elif isinstance(value, str) and ("\x00" in value or len(value) > 4096):
                raise ValueError(f"配方字段无效 {field.name}")
        if self.schema_version != VERSION:
            raise ValueError(f"不支持配方版本 {self.schema_version}")
        if not self.name.strip() or not self.naming_template.strip():
            raise ValueError("配方名称和命名模板不能为空")
        if self.series_id and not _SERIES.fullmatch(self.series_id):
            raise ValueError("系列 ID 无效")
        if any(not ident.startswith("registry:") for ident in self.host_voiceprint_ids) and not self.series_id:
            raise ValueError("请先选择主播声纹所属的系列")
        if recognition_plan(self.recognition_plan).key == "custom" and not (
                self.recognition_plan == "custom" and self.recognition_profile_id):
            raise ValueError("请选择已有识别方案或指定 recognition_profile_id")
        if self.language not in SUPPORTED_REQUESTS or self.translation_target not in TARGETS:
            raise ValueError("不支持所选识别语言或翻译目标语言")
        if not 0 <= self.expected_speakers <= 6 or self.dialogue_coverage_mode not in (
                "all_dialogue", "host_priority", "host_only"):
            raise ValueError("请检查说话人数（0–6）和对话范围")
        if self.translation not in ("off", "hy-mt3", "text-ai"):
            raise ValueError("翻译可选 off、hy-mt3 或 text-ai")
        if self.pause_mode not in ("off", "silence", "smart") or not (
                .5 <= self.minimum_pause_s <= 3600 and 0 <= self.padding_s <= 60):
            raise ValueError("请检查粗剪模式、最短停顿和保留时间")
        if not self.exports or not set(self.exports) <= set(FORMATS):
            raise ValueError("请至少选择一项导出，支持 srt、ass、jianying、video")
        if not self.render_preset.strip() or not 0 <= self.retries <= 10 or not 1 <= self.max_concurrency <= 4:
            raise ValueError("请检查成片预设、重试次数（0–10）和并发数（1–4）")
        _check_template(self.naming_template)
        self.output_stem(Path("sample.mp4"), 1, "0" * 64)

    def output_stem(self, source: Path, index: int, digest: str, series_name: str = "") -> str:
        text = self.naming_template.format(stem=source.stem, series=series_name or self.name,
                                           index=index, hash=digest[:12])
        text = _INVALID.sub("_", text).strip().rstrip(". ")
        if not text or text in (".", "..") or len(text) > 180 or Path(text).is_reserved():
            raise ValueError("输出文件名为空、过长或包含系统保留名称")
        return text

    def to_dict(self) -> dict:
        return {key: list(v) if isinstance(v, tuple) else v for key, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, data) -> AutomationProfile:
        if not isinstance(data, dict) or "schema_version" not in data:
            raise ValueError("配方必须是带 schema_version 的 JSON 对象")
        unknown = set(data) - {field.name for field in fields(cls)}
        if unknown:
            raise ValueError(f"未知配方字段 {', '.join(sorted(unknown))}")
        return cls(**data)

    @classmethod
    def load(cls, path) -> AutomationProfile:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8-sig")))

    def save(self, path) -> Path:
        if Path(path).suffix.lower() != ".json":
            raise ValueError("配方文件扩展名应为 .json")
        return write_text_atomic(path, json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n")

    def fingerprint(self) -> str:
        settings = self.to_dict()
        for key in ("retries", "skip_processed", "max_concurrency"):
            settings.pop(key)
        return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()


def _binding_path(series_id: str) -> Path:
    if not _SERIES.fullmatch(series_id):
        raise ValueError("系列 ID 无效")
    return automation_root() / "series" / f"{series_id}.json"


def series_record(series_id: str):
    from ..projects.series_store import SeriesStore
    series = SeriesStore().get(series_id)
    if series is None or series.id != series_id:
        raise ValueError(f"找不到系列文件夹 {series_id}，请重新绑定")
    return series


def bind_series(series_id: str, profile: AutomationProfile) -> AutomationProfile:
    """Keep a copy of the recipe beside the queues, independent of SeriesStore migrations."""
    bound = replace(profile, series_id=series_id)
    resolve_series(bound)
    bound.save(_binding_path(series_id))
    return bound


def series_profile(series_id: str) -> AutomationProfile:
    path = _binding_path(series_id)
    series = series_record(series_id)
    if not path.exists():
        language = series.language if series.language in SUPPORTED_REQUESTS else "auto"
        return AutomationProfile(name=series.name, series_id=series_id, language=language)
    profile = AutomationProfile.load(path)
    if profile.series_id != series_id:
        raise ValueError("配方与系列文件夹不匹配")
    return profile


def resolve_series(profile: AutomationProfile):
    """Resolve the folder's own library first, then its shared and explicitly selected libraries."""
    if not profile.series_id:
        return profile, None
    from ..projects.series_store import SeriesStore
    from ..studio.series_folder_flow import own_glossary
    series = series_record(profile.series_id)
    local_ids = {key for key in profile.host_voiceprint_ids if not key.startswith("registry:")}
    if local_ids:
        bank = SeriesStore().load_voiceprints(series.id)
        available = {member.cast_id for member in series.cast if member.cast_id in bank}
        if local_ids - available:
            raise ValueError("系列缺少指定的主播声纹，请先在本机登记")
    own = own_glossary(series)
    ids = (own, *series.glossary_ids[1:]) if profile.use_series_glossaries and own else ()
    return replace(profile, glossary_ids=(*ids, *profile.glossary_ids)), series
