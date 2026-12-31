"""Which model does which job: one set of three, its names, and the short lists people choose from (2026-12-20).

A ``ModelSet`` is what the home strip, the three model cards and the pairing book (搭配本) compare and change.
It is read from the saved ``models`` settings or from a saved profile's ``asr_config``; both use the same keys.
No Qt here. The recommended sets themselves are ``recognition/recognition_plans.RECOGNITION_PLANS``.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace

from ..recognition.recognition_plans import CLOUD_MODELS, RecognitionPlan

ROLES = ("primary", "timeline", "review")
CONFIG_KEYS = {"primary": "primary_asr_backend", "timeline": "firered_asr_backend", "review": "qwen_asr_backend"}

NAMES = {
    "primary": {
        "moss": "MOSS", "firered": "FireRedASR2-AED", "firered_llm": "FireRedASR2-LLM", "qwen_local": "Qwen3-ASR",
        "whisper_turbo": "Whisper", "sensevoice": "SenseVoice", "paraformer": "Paraformer", "funasr_nano": "Fun-ASR Nano",
        "haas_ja": "Haas-ja", "cohere_transcribe": "Cohere Transcribe 2", "cohere_transcribe_nano": "Cohere 2 Nano",
        "glm_asr_nano": "GLM-ASR Nano", "canary_qwen": "Canary-Qwen", "mlx_qwen3_asr": "Qwen3-ASR 0.6B",
        "mlx_qwen3_asr_1_7b": "Qwen3-ASR 1.7B", "none": "未选择"},
    "timeline": {
        "local": "FireRedASR2-AED", "qwen_aligner": "Qwen3 对齐 Ultra", "qwen_ultra_aligner": "Qwen3 对齐 Ultra",
        "qwen_ultra_head": "Qwen3 对齐 Ultra", "mlx_qwen_aligner": "Qwen3 对齐（MLX）", "paraformer": "Paraformer",
        "whisper_turbo": "Whisper", "mfa_aligner": "MFA", "cohere_aligner": "Cohere Transcribe 2 对齐",
        "cohere_aligner_nano": "Cohere 2 Nano 对齐", "haas_native": "Haas 原生时间", "off": "不用时间轴"},
    "review": {
        "local": "Qwen3-ASR", "firered": "FireRedASR2-AED", "firered_llm": "FireRedASR2-LLM", "whisper_turbo": "Whisper",
        "sensevoice": "SenseVoice", "funasr_nano": "Fun-ASR Nano", "haas_ja": "Haas-ja",
        "cohere_transcribe": "Cohere Transcribe 2", "cohere_transcribe_nano": "Cohere 2 Nano", "off": "不复核"},
}

# What the short list says about a model in a role.
LINES = {
    ("primary", "moss"): "50+ 种语言，转写并区分说话人",
    ("primary", "cloud:mai"): "多语言，能分说话人，转得快",
    ("primary", "cloud:qwen_audio_4"): "分得清谁在说话，能直接读词库",
    ("primary", "cloud:qwen_audio"): "适合长录音，能直接读词库，最省钱",
    ("primary", "cohere_transcribe"): "日语转写，自带字词时间",
    ("timeline", "local"): "中英和 20+ 种方言口音，识别并给出字词时间",
    ("timeline", "qwen_aligner"): "11 种语言，给已有原文配字词时间",
    ("timeline", "paraformer"): "中文快速时间轴",
    ("timeline", "cohere_aligner"): "只用于日语",
    ("timeline", "haas_native"): "配 Haas-ja 用，不用再跑一个模型",
    ("timeline", "off"): "用主力转写自己给的时间",
    ("review", "local"): "30 种语言，独立听一遍挑错词",
    ("review", "whisper_turbo"): "多语言通用",
    ("review", "cohere_transcribe"): "只用于日语",
    ("review", "off"): "只转写一遍，更快，也省显存",
}

# The models worth trying first, by the language spoken (bunny_pairings gives the whole pairs).
SHORT_LISTS = {
    "zh": {"primary": ("moss", "cloud:mai", "cloud:qwen_audio_4"), "timeline": ("local", "qwen_aligner", "paraformer"),
           "review": ("local", "whisper_turbo", "off")},
    "ja": {"primary": ("moss", "cloud:mai", "cohere_transcribe"), "timeline": ("qwen_aligner", "cohere_aligner"),
           "review": ("local", "cohere_transcribe", "off")},
    "other": {"primary": ("cloud:mai", "moss", "cloud:qwen_audio_4"), "timeline": ("qwen_aligner",),
              "review": ("local", "whisper_turbo", "off")},
}


def language_group(language: str, plan: RecognitionPlan | None = None) -> str:
    """zh, ja or other: the spoken language, else what the plan in use is for."""
    language = str(language or "auto").split("-")[0]
    if language == "auto":
        return {"japanese": "ja", "japanese_solo": "ja", "english": "other", "foreign_local": "other"}.get(plan.key if plan else "", "zh")
    return language if language in ("zh", "ja") else "other"


@dataclass(frozen=True)
class ModelSet:
    primary: str = "none"
    timeline: str = "off"
    review: str = "off"
    provider: str = ""          # the cloud service, its model and address; they matter where a role says "api"
    model: str = ""
    url: str = ""

    @classmethod
    def of_settings(cls, models: dict | None) -> ModelSet:
        """From the saved ``models`` settings, or from a profile's ``asr_config``."""
        models = models or {}
        return cls(*(str(models.get(CONFIG_KEYS[role]) or ("none" if role == "primary" else "off")) for role in ROLES),
                   provider=str(models.get("qwen_asr_api_provider") or ""), model=str(models.get("qwen_asr_api_model") or ""),
                   url=str(models.get("qwen_asr_api_url") or ""))

    @classmethod
    def of_plan(cls, plan: RecognitionPlan, language: str = "", host=None) -> ModelSet:
        """``provider`` stays the plan's first service; ``PairingDesk.service_for`` finds the one with a key."""
        primary, timeline, review = plan.backends(language, host)
        cloud = plan.cloud_model
        return cls(primary, timeline, review, cloud.providers[0] if cloud else "", cloud.model_id if cloud else "")

    def cloud(self) -> str:
        """The CLOUD_MODELS key of the selected service and model ("" = another one)."""
        return next((key for key, cloud in CLOUD_MODELS.items() if cloud.is_it(self.provider, self.model)), "")

    def value(self, role: str) -> str:
        """What the role runs: a backend, ``cloud:<CLOUD_MODELS key>`` or ``api`` (another cloud service)."""
        backend = getattr(self, role)
        if backend == "api" and self.cloud():
            return f"cloud:{self.cloud()}"
        return backend

    def changed(self, other: ModelSet) -> tuple[str, ...]:
        """The roles that run something else than in ``other``."""
        return tuple(role for role in ROLES if self.value(role) != other.value(role))

    def with_role(self, role: str, value: str) -> ModelSet:
        if value.startswith("cloud:"):
            cloud = CLOUD_MODELS[value.partition(":")[2]]
            if cloud.is_it(self.provider, self.model):
                return replace(self, **{role: "api"})
            return replace(self, **{role: "api"}, provider=cloud.providers[0], model=cloud.model_id, url="")
        return replace(self, **{role: value})


def name_of(role: str, value: str, models: ModelSet | None = None) -> str:
    """The model's short name (Chinese source words where it has any)."""
    if value.startswith("cloud:"):
        return CLOUD_MODELS[value.partition(":")[2]].name
    if value == "qwen_aligner" and sys.platform == "darwin":
        return "Qwen3 对齐"           # Ultra is not offered there
    if value == "api":
        if models is not None and models.cloud():
            return CLOUD_MODELS[models.cloud()].name
        from .ui import ASR_API_PRESETS
        return str((ASR_API_PRESETS.get(models.provider if models else "") or {}).get("short") or "在线 API")
    return NAMES[role].get(value, value)


def line_of(role: str, value: str) -> str:
    line = LINES.get((role, value))
    if line is None:
        from ..local_models.model_picker_copy import picker_copy
        model = catalog_model(role, value)
        line = picker_copy(model.key, role).line if model is not None else ""
    return line.rstrip("。")


def catalog_model(role: str, value: str, provider: str = ""):
    """The workshop's entry (logo, languages) of what a role runs; None for off and unknown ones."""
    from ..local_models.model_workshop import model_for_backend
    if value.startswith("cloud:"):
        return model_for_backend(role, "api", CLOUD_MODELS[value.partition(":")[2]].providers[0])
    return model_for_backend(role, value, provider)


def every_value(role: str, host) -> list[str]:
    """Every model for the role that exists for this kind of computer, the ones worth trying first in front."""
    from ..recognition.recognition_choices import unavailable_on_host
    from .ui import PRIMARY_MODEL_CHOICES, REVIEW_MODEL_CHOICES, TIMELINE_MODEL_CHOICES
    choices = {"primary": PRIMARY_MODEL_CHOICES, "timeline": TIMELINE_MODEL_CHOICES, "review": REVIEW_MODEL_CHOICES}[role]
    found = [key for _label, key, _files in choices
             if unavailable_on_host(role, key, host) in ("", "需要 NVIDIA 显卡")]
    if role == "primary":
        return [*(f"cloud:{key}" for key in CLOUD_MODELS), *found]
    return [*found, "off"]


# ---- sets in a file ----------------------------------------------------------------------
SHARE_FORMAT = "2byteasr-pairings"


def to_share(entries) -> str:
    """The file text of (name, note, ModelSet) entries: models by name only, no address and no key."""
    sets = [{"name": name, "note": note, **{role: models.value(role) for role in ROLES}} for name, note, models in entries]
    return json.dumps({"format": SHARE_FORMAT, "version": 1, "sets": sets}, ensure_ascii=False, indent=2) + "\n"


def from_share(text: str) -> list[tuple[str, str, ModelSet]]:
    """What a shared file holds. ValueError when it is not one; a set with an unknown model is left out."""
    payload = json.loads(text)
    if not isinstance(payload, dict) or payload.get("format") != SHARE_FORMAT or not isinstance(payload.get("sets"), list):
        raise ValueError("not a 2ByteASR pairing file")
    found = []
    for entry in payload["sets"][:100]:
        if not isinstance(entry, dict) or not str(entry.get("name") or "").strip():
            continue
        values = {role: str(entry.get(role) or "") for role in ROLES}
        if not all(value in NAMES[role] or role == "primary" and value in (f"cloud:{key}" for key in CLOUD_MODELS)
                   for role, value in values.items()):
            continue
        models = ModelSet()
        for role, value in values.items():
            models = models.with_role(role, value)
        found.append((str(entry["name"]).strip()[:60], str(entry.get("note") or "").strip()[:200], models))
    return found


def short_list(role: str, group: str, current: str) -> list[str]:
    """The models offered at once; the one in use is always among them."""
    values = list(SHORT_LISTS[group][role])
    return values if current in values or current == "none" else [current, *values]


__all__ = ["CONFIG_KEYS", "ModelSet", "ROLES", "SHORT_LISTS", "catalog_model", "every_value", "from_share",
           "language_group", "line_of", "name_of", "short_list", "to_share"]
