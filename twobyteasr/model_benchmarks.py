"""Verified same-protocol benchmark groups and relative scoring for the Model Workshop.

数据与评分规则（P0）：

- 一个比较组（comparison group）只能来自**同一来源、同一协议**的一张评测表；
  不同数据集 / 指标 / 硬件 / 归一化流程的数字绝不合并成一个组。
- 组内相对分：错误率类（CER/WER/AAS，越低越好）
  ``score = round(100 * sqrt(组内最佳 / 当前值))``；
  吞吐类（RTFx，越高越好）``score = round(100 * sqrt(当前值 / 组内最佳))``。
  分数是 2ByteASR 的相对指数：100 = 该基准组相对最佳，不是识别正确率。
- “组内最佳”取全表（含未注册的外部系统，如 Doubao/GPT-4o/闭源模型），
  保证“100 = 同表最佳”语义成立；未注册系统仅在技术说明里作参考行。
- 缺失、非法、跨协议记录不计分；组内只有本模型一行且无外部参照时不显示分数
  （避免“只有一行数据也拿 100”的误导）。
- 评分绑定：比较场景 + 基准组 + 参照集合 + 公式版本（SCORE_FORMULA_VERSION）。
  搜索 / 筛选 / 只看已安装不改变任何分数。
- 本模块是纯数据 + 纯函数，无 Qt、无网络；评测快照随包内置，断网可用。

全部数字于 2026-09-18 联网核对，来源见各组的 source_name / source_url。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

SCORE_FORMULA_VERSION = "rel-sqrt-v1"
VERIFIED_DATE = "2026-09-18"


@dataclass(frozen=True)
class ReferenceRow:
    """同表外部系统（未在工坊注册）的成绩行，只作展示参照。"""

    label: str
    value: float


@dataclass(frozen=True)
class ComparisonGroup:
    group_id: str
    scene: str
    kind: str  # "accuracy" | "speed"
    label: str
    label_en: str
    metric: str
    unit: str
    direction: str  # "lower" | "higher"
    protocol: str
    source_name: str
    source_url: str
    source_type: str  # official_same_table | official_card | independent_leaderboard | paper
    verified: str
    entries: dict[str, float] = field(default_factory=dict)
    reference_rows: tuple[ReferenceRow, ...] = ()
    notes: str = ""
    # 每个（场景 × 指标）只允许一个 card_score 主组上卡片；同场景其它组只在
    # 技术说明里展示原始值，避免不同评测管线的数字被读成一张排行榜。
    card_score: bool = False


SCENES: dict[str, tuple[str, str]] = {
    "zh": ("中文通用识别", "Chinese general transcription"),
    "zh_long": ("中文长音频 / 多人", "Long-form Chinese / multi-speaker"),
    "zh_dialect": ("中文方言 / 口音", "Chinese dialects and accents"),
    "en": ("英语", "English"),
    "align": ("字幕时间轴 / 强制对齐", "Subtitle timing / forced alignment"),
}
DEFAULT_SCENE = "zh"

_FIRERED_URL = "https://github.com/FireRedTeam/FireRedASR2S#fireredasr2"
_QWEN_URL = "https://github.com/QwenLM/Qwen3-ASR#evaluation"
_MOSS_URL = "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize#evaluation"

GROUPS: tuple[ComparisonGroup, ...] = (
    # ── 中文通用（zh）────────────────────────────────────────────
    ComparisonGroup(
        group_id="zh_mandarin4_firered",
        scene="zh",
        kind="accuracy",
        label="中文普通话 4 集均值（AISHELL-1/2 + WenetSpeech net/meeting）",
        label_en="Mandarin 4-set average (AISHELL-1/2 + WenetSpeech net/meeting)",
        metric="CER",
        unit="%",
        direction="lower",
        protocol="FireRedASR2 官方 README 同表评测（各模型同一评测管线）",
        source_name="FireRedASR2S README",
        source_url=_FIRERED_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"firered_llm": 2.89, "firered": 3.05, "qwen_local": 3.76},
        reference_rows=(
            ReferenceRow("Doubao-ASR（API，未接入）", 3.69),
            ReferenceRow("Fun-ASR 7.7B（闭源，未开放）", 4.16),
        ),
        card_score=True,
    ),
    ComparisonGroup(
        group_id="zh_ws_net_qwen",
        scene="zh",
        kind="accuracy",
        label="WenetSpeech test_net（网络视频口语）",
        label_en="WenetSpeech test_net",
        metric="WER",
        unit="%",
        direction="lower",
        protocol="Qwen3-ASR 官方 README 同表评测（vLLM/bfloat16/greedy，不指定语言）",
        source_name="Qwen3-ASR README",
        source_url=_QWEN_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"qwen_local": 4.97, "funasr_nano": 6.35},
        reference_rows=(
            ReferenceRow("Qwen3-ASR-0.6B", 5.97),
            ReferenceRow("Whisper-large-v3（非本工程 turbo checkpoint）", 9.86),
            ReferenceRow("Gemini-2.5-Pro（API）", 14.43),
            ReferenceRow("GPT-4o-Transcribe（API）", 15.30),
        ),
    ),
    ComparisonGroup(
        group_id="zh_ws_meeting_qwen",
        scene="zh",
        kind="accuracy",
        label="WenetSpeech test_meeting（会议多人）",
        label_en="WenetSpeech test_meeting",
        metric="WER",
        unit="%",
        direction="lower",
        protocol="Qwen3-ASR 官方 README 同表评测（vLLM/bfloat16/greedy，不指定语言）",
        source_name="Qwen3-ASR README",
        source_url=_QWEN_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"qwen_local": 5.88},
        reference_rows=(
            ReferenceRow("Gemini-2.5-Pro（API）", 13.47),
            ReferenceRow("Whisper-large-v3（非本工程 turbo checkpoint）", 19.11),
            ReferenceRow("GPT-4o-Transcribe（API）", 32.27),
        ),
    ),
    ComparisonGroup(
        group_id="zh_fleurs_zh_qwen",
        scene="zh",
        kind="accuracy",
        label="FLEURS 中文（zh）",
        label_en="FLEURS Chinese",
        metric="WER",
        unit="%",
        direction="lower",
        protocol="Qwen3-ASR 官方 README 同表评测；funasr_nano 取该表复测值 3.51"
        "（Fun 自报 2.56 属另一协议，见技术说明）",
        source_name="Qwen3-ASR README",
        source_url=_QWEN_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"qwen_local": 2.41, "funasr_nano": 3.51},
        reference_rows=(
            ReferenceRow("GPT-4o-Transcribe（API）", 2.44),
            ReferenceRow("Gemini-2.5-Pro（API）", 2.71),
            ReferenceRow("Doubao-ASR（API，未接入）", 2.69),
            ReferenceRow("Whisper-large-v3（非本工程 turbo checkpoint）", 4.09),
        ),
    ),
    # 单模型来源组：同表没有本工程其它注册模型，也不显示分数，仅保留原始值。
    ComparisonGroup(
        group_id="zh_aishell1_sensevoice_paper",
        scene="zh",
        kind="accuracy",
        label="AISHELL-1 test（SenseVoice 技术报告）",
        label_en="AISHELL-1 test (SenseVoice report)",
        metric="CER",
        unit="%",
        direction="lower",
        protocol="FunAudioLLM SenseVoice 技术报告 Table 6；同表对照为 Whisper-Small/Large-v3",
        source_name="SenseVoice 论文 arXiv 2407.04051",
        source_url="https://arxiv.org/html/2407.04051v3",
        source_type="paper",
        verified=VERIFIED_DATE,
        entries={"sensevoice": 2.96},
        reference_rows=(
            ReferenceRow("Whisper-Small（对照）", 10.04),
            ReferenceRow("Whisper-Large-v3（对照，非本工程 turbo checkpoint）", 5.14),
        ),
        notes="solo_source",
    ),
    ComparisonGroup(
        group_id="zh_aishell1_paraformer_card",
        scene="zh",
        kind="accuracy",
        label="AISHELL-1 test（Paraformer 官方卡）",
        label_en="AISHELL-1 test (Paraformer model card)",
        metric="CER",
        unit="%",
        direction="lower",
        protocol="ModelScope 官方模型卡 w/o LM 解码；同表对照为 Espnet/WeNet 等学术系统",
        source_name="Paraformer-large ModelScope 模型卡",
        source_url="https://modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch/summary",
        source_type="official_card",
        verified=VERIFIED_DATE,
        entries={"paraformer": 1.95},
        reference_rows=(
            ReferenceRow("Wenet（对照，w/ LM 4.36）", 4.61),
        ),
        notes="solo_source",
    ),
    ComparisonGroup(
        group_id="zh_aishell1_funasr_card",
        scene="zh",
        kind="accuracy",
        label="AISHELL-1（Fun-ASR-Nano 官方卡）",
        label_en="AISHELL-1 (Fun-ASR-Nano model card)",
        metric="CER",
        unit="%",
        direction="lower",
        protocol="Fun-ASR-Nano-2512 HF 模型卡自报",
        source_name="Fun-ASR-Nano-2512 模型卡",
        source_url="https://huggingface.co/FunAudioLLM/Fun-ASR-Nano-2512",
        source_type="official_card",
        verified=VERIFIED_DATE,
        entries={"funasr_nano": 1.80},
        reference_rows=(
            ReferenceRow("Fun-ASR 7.7B（闭源，对照）", 1.22),
        ),
        notes="solo_source",
    ),
    # ── 中文长音频 / 多人（zh_long）──────────────────────────────
    ComparisonGroup(
        group_id="zh_long_aishell4_moss",
        scene="zh_long",
        kind="accuracy",
        label="AISHELL-4（长音频多说话人）",
        label_en="AISHELL-4 (long-form multi-speaker)",
        metric="CER",
        unit="%",
        direction="lower",
        protocol="MOSS-Transcribe-Diarize 官方 README 同表客观评测（含说话人归属的联合转写）",
        source_name="MOSS-Transcribe-Diarize README",
        source_url=_MOSS_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"moss": 14.84},
        reference_rows=(
            ReferenceRow("Gemini 3 Pro（API）", 22.75),
            ReferenceRow("VIBEVOICE ASR", 21.40),
            ReferenceRow("Doubao-ASR（API）", 18.18),
            ReferenceRow("ElevenLabs Scribe（API）", 19.58),
            ReferenceRow("Gemini 2.5 Pro（API）", 42.70),
        ),
        card_score=True,
    ),
    ComparisonGroup(
        group_id="zh_long_alimeeting_moss",
        scene="zh_long",
        kind="accuracy",
        label="Alimeeting（会议多说话人）",
        label_en="Alimeeting (multi-speaker meetings)",
        metric="CER",
        unit="%",
        direction="lower",
        protocol="MOSS-Transcribe-Diarize 官方 README 同表客观评测",
        source_name="MOSS-Transcribe-Diarize README",
        source_url=_MOSS_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"moss": 24.86},
        reference_rows=(
            ReferenceRow("Doubao-ASR（API）", 25.25),
            ReferenceRow("ElevenLabs Scribe（API）", 25.70),
            ReferenceRow("Gemini 3 Pro（API）", 26.75),
            ReferenceRow("VIBEVOICE ASR", 27.40),
            ReferenceRow("Gemini 2.5 Pro（API）", 27.43),
        ),
    ),
    # ── 中文方言 / 口音（zh_dialect）────────────────────────────
    ComparisonGroup(
        group_id="zh_dialect19_firered",
        scene="zh_dialect",
        kind="accuracy",
        label="中文方言 / 口音 19 集均值",
        label_en="Chinese dialects / accents, 19-set average",
        metric="CER",
        unit="%",
        direction="lower",
        protocol="FireRedASR2 官方 README 同表评测（粤语/四川/上海/吴语/闽南等 19 个公开集）",
        source_name="FireRedASR2S README",
        source_url=_FIRERED_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"firered_llm": 11.55, "firered": 11.67, "qwen_local": 11.85},
        reference_rows=(
            ReferenceRow("Fun-ASR 7.7B（闭源，未开放）", 12.76),
            ReferenceRow("Doubao-ASR（API，未接入）", 15.39),
        ),
        card_score=True,
    ),
    # ── 英语（en）──────────────────────────────────────────────
    ComparisonGroup(
        group_id="en_librispeech_clean_qwen",
        scene="en",
        kind="accuracy",
        label="LibriSpeech test-clean",
        label_en="LibriSpeech test-clean",
        metric="WER",
        unit="%",
        direction="lower",
        protocol="Qwen3-ASR 官方 README 同表评测（英语 WER，不代表中文 CER）",
        source_name="Qwen3-ASR README",
        source_url=_QWEN_URL,
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"qwen_local": 1.63, "funasr_nano": 1.68},
        reference_rows=(
            ReferenceRow("GPT-4o-Transcribe（API）", 1.39),
            ReferenceRow("Whisper-large-v3（非本工程 turbo checkpoint）", 1.51),
            ReferenceRow("Doubao-ASR（API，未接入）", 2.78),
            ReferenceRow("Gemini-2.5-Pro（API）", 2.89),
        ),
    ),
    ComparisonGroup(
        group_id="en_openasr_wer",
        scene="en",
        kind="accuracy",
        label="HF OpenASR 榜单 8 集均值（英语）",
        label_en="HF OpenASR leaderboard mean (English)",
        metric="WER",
        unit="%",
        direction="lower",
        protocol="Hugging Face OpenASR 榜单口径（8 个英语集，whisper-normalizer）；"
        "数值为各官方模型卡自报的同榜结果",
        source_name="官方模型卡所载 OpenASR 结果（canary / GLM / whisper-turbo）",
        source_url="https://huggingface.co/spaces/hf-audio/open_asr_leaderboard",
        source_type="independent_leaderboard",
        verified=VERIFIED_DATE,
        entries={"canary_qwen": 5.63, "glm_asr_nano": 7.03, "whisper": 7.83, "groq_api": 7.83},
        reference_rows=(),
        notes="groq_api 与 whisper 共用同一 large-v3-turbo checkpoint，准确度随模型转移；"
        "托管侧服务速度另计，不互推。",
        card_score=True,
    ),
    ComparisonGroup(
        group_id="en_openasr_rtfx",
        scene="en",
        kind="speed",
        label="HF OpenASR 榜单 RTFx（英语）",
        label_en="HF OpenASR leaderboard RTFx (English)",
        metric="RTFx",
        unit="×实时",
        direction="higher",
        protocol="HF OpenASR 榜单统一评测环境；RTFx=1/RTF，越高越快",
        source_name="官方模型卡所载 OpenASR 结果（canary / GLM / whisper-turbo）",
        source_url="https://huggingface.co/spaces/hf-audio/open_asr_leaderboard",
        source_type="independent_leaderboard",
        verified=VERIFIED_DATE,
        entries={"canary_qwen": 418.0, "glm_asr_nano": 145.28, "whisper": 200.19},
        notes="榜单统一环境（A100 级）的参考吞吐，不代表本机速度；本机速度以“待本机实测”为准。",
        card_score=True,
    ),
    # ── 字幕时间轴 / 强制对齐（align）───────────────────────────
    ComparisonGroup(
        group_id="align_aas_zh_qwen",
        scene="align",
        kind="accuracy",
        label="强制对齐平均偏差 AAS · 中文（MFA Raw 标注）",
        label_en="Forced alignment AAS, Chinese (MFA Raw labels)",
        metric="AAS",
        unit="ms",
        direction="lower",
        protocol="Qwen3-ForcedAligner 官方 README 对齐评测；AAS 只衡量给定文本的对齐，"
        "不代表从零转写准确率，不与 CER/WER 混算",
        source_name="Qwen3-ASR README",
        source_url="https://github.com/QwenLM/Qwen3-ASR#qwen3-forcedaligner",
        source_type="official_same_table",
        verified=VERIFIED_DATE,
        entries={"qwen_aligner": 33.1},
        reference_rows=(
            ReferenceRow("NFA（对照）", 109.8),
            ReferenceRow("Monotonic-Aligner / MFA（对照）", 161.1),
        ),
        notes="WhisperX 在该表中文列无数值（默认对齐模型不含中文）。",
        card_score=True,
    ),
)


def _valid(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) >= 0
    )


def _ratio_score(value: float, best: float, direction: str) -> float | None:
    """Unrounded 1..100 relative score; None when the pair cannot be scored."""
    if direction == "lower":
        if value <= 0 and best <= 0:
            return 100.0
        if best <= 0:
            # 最佳错误率为 0：其它模型没有可解释的比值 → 退到下限并保持单调。
            return 100.0 if value <= 0 else 1.0
        if value <= 0:
            return 100.0
        ratio = best / value
    else:
        if best <= 0:
            return None
        ratio = value / best
    if ratio <= 0:
        return None
    return max(1.0, min(100.0, 100.0 * math.sqrt(ratio)))


def score_in_group(group: ComparisonGroup, model_key: str) -> dict | None:
    """Score one model inside one group, or None when it must not be scored."""
    value = group.entries.get(model_key)
    if not _valid(value):
        return None
    solo = len([v for v in group.entries.values() if _valid(v)]) == 1 and not group.reference_rows
    values = [
        float(v)
        for v in list(group.entries.values()) + [row.value for row in group.reference_rows]
        if _valid(v)
    ]
    if not values:
        return None
    best = min(values) if group.direction == "lower" else max(values)
    exact = _ratio_score(float(value), best, group.direction)
    if exact is None:
        return None
    return {
        "score": int(round(exact)),
        "exact": exact,
        "value": float(value),
        "solo": solo,
        "group": group,
        "formula": SCORE_FORMULA_VERSION,
    }


def groups_for(scene: str, kind: str | None = None) -> list[ComparisonGroup]:
    return [
        group
        for group in GROUPS
        if group.scene == scene and (kind is None or group.kind == kind)
    ]


def groups_for_model(model_key: str) -> list[ComparisonGroup]:
    return [group for group in GROUPS if model_key in group.entries]


def best_score(model_key: str, kind: str, scene: str) -> dict | None:
    """Card score for the model in this scene.

    Only the scene's single primary (card_score) group is eligible, so one
    scene never mixes scores from different evaluation harnesses on cards.
    """
    for group in groups_for(scene, kind):
        if not group.card_score:
            continue
        result = score_in_group(group, model_key)
        if result is not None and not result["solo"]:
            return result
    return None


def secondary_record(model_key: str, kind: str, scene: str) -> ComparisonGroup | None:
    """First non-primary group holding a raw value for this model in the scene.

    Used as a display hint（“另有 … 同表数据”）; never scored on cards.
    """
    for group in groups_for(scene, kind):
        if group.card_score:
            continue
        if model_key in group.entries and _valid(group.entries[model_key]):
            return group
    return None


def assert_primary_groups_unique() -> None:
    """Invariant: at most one card_score group per (scene, kind)."""
    seen: set[tuple[str, str]] = set()
    for group in GROUPS:
        if not group.card_score:
            continue
        key = (group.scene, group.kind)
        if key in seen:
            raise ValueError(f"duplicate card_score group for {key}: {group.group_id}")
        seen.add(key)


def scene_label(scene: str, language: str = "zh") -> str:
    pair = SCENES.get(scene)
    if pair is None:
        return scene
    return pair[1] if language == "en" else pair[0]


SOURCE_TYPE_LABELS = {
    "official_same_table": ("官方同表评测", "Official same-table evaluation"),
    "official_card": ("官方模型卡自报", "Official model card"),
    "independent_leaderboard": ("独立评测（榜单口径，官方卡自报）", "Independent leaderboard (self-reported)"),
    "paper": ("官方技术报告", "Official technical report"),
}


def source_type_label(source_type: str, language: str = "zh") -> str:
    pair = SOURCE_TYPE_LABELS.get(source_type, (source_type, source_type))
    return pair[1] if language == "en" else pair[0]


__all__ = [
    "ComparisonGroup",
    "GROUPS",
    "SCENES",
    "DEFAULT_SCENE",
    "SCORE_FORMULA_VERSION",
    "ReferenceRow",
    "VERIFIED_DATE",
    "assert_primary_groups_unique",
    "best_score",
    "groups_for",
    "groups_for_model",
    "scene_label",
    "score_in_group",
    "secondary_record",
    "source_type_label",
]
