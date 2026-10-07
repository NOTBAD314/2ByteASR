# SPDX-License-Identifier: GPL-3.0-only
"""Read-only Workshop profiles for the pinned optional model family.

Official capability statements describe the cited upstream revisions. Project
validation describes the 2026-10-07 R3 engineering checks, never acoustic ground
truth or the state of the current installation. Reading this module does not
prepare a runtime, inspect user settings, load weights or grant license consent.
"""
from __future__ import annotations

_VIBE_KEYS = ("vibevoice_1_5b", "vibevoice_7b")
_DETAIL_REVISIONS = {
    "vibevoice_1_5b": "4262d23d8a539a6530cf64fbd0b1751ef9a30853",
    "vibevoice_7b": "60d858b518b4e19d404af3737f848fc185b30177",
    "diarizen": "027b3e221b9d81dce2be794084f1dbd3ba2da403",
    "diarizen_embedding": "837717ddb9ff5507820346191109dc79c958d614",
}
_CODE_REVISIONS = {
    "vibevoice": "1541f590c7099820f10ea012f48d2399282df69f",
    "diarizen": "844f5555b0a98acd0931511fc641a8c5b8ba92c7",
}
_R3_GPU_TOTAL_BYTES = 17_066_033_152
_R3_7B_BF16_MINIMUM_BYTES = 17_348_043_714
# Both pinned Streaming cards explicitly enumerate these ten languages.
_VIBE_LANGUAGES = (
    "中文", "英语", "法语", "德语", "意大利语", "日语", "韩语", "葡萄牙语", "俄语", "西班牙语",
)


def _metadata() -> dict:
    # The explicit installation root avoids model discovery and user settings.
    from .optional_models import metadata
    from .runtime_paths import detect_install_root

    return metadata(detect_install_root())


def _model_url(key: str, spec: dict, relative: str = "README.md") -> str:
    return f"https://huggingface.co/{spec['repository']}/blob/{_DETAIL_REVISIONS[key]}/{relative}"


def _code_url(family: str, meta: dict, relative: str = "README.md") -> str:
    repo = str(meta["sources"][family]["repository"]).removesuffix(".git")
    return f"{repo}/blob/{_CODE_REVISIONS[family]}/{relative}"


def _size_text(value: int) -> str:
    return f"{value / (1024 ** 3):.2f} GiB（{value:,} 字节）"


def _validation(key: str, meta: dict) -> dict:
    family = "diarizen" if key == "diarizen" else "vibevoice"
    relevant = (key, "diarizen_embedding") if key == "diarizen" else (key,)
    matches = all(meta["components"][item]["revision"] == _DETAIL_REVISIONS[item] for item in relevant)
    matches = matches and meta["sources"][family]["revision"] == _CODE_REVISIONS[family]
    value = {
        "evidence_date": "2026-10-07",
        "evidence_scope": "R3 Windows 工程验证；不是当前安装状态或官方 Benchmark",
        "model_revision": _DETAIL_REVISIONS[key],
        "quality_validated": False,
        "macos_validated": False,
    }
    if not matches:
        value.update(status="unvalidated", inference_validated=False,
                     summary="当前登记 revision 与本技术资料及 R3 工程证据不同；当前版本推理与声学质量待验证。")
    elif key == "vibevoice_7b":
        value.update(status="blocked", inference_validated=False,
                     bf16_parameter_minimum_bytes=_R3_7B_BF16_MINIMUM_BYTES,
                     gpu_total_bytes=_R3_GPU_TOTAL_BYTES,
                     summary="7B 固定下载文件已核验；R3 加载前资源检查 BLOCKED，加载 0 次、推理 0 次。"
                     "本机 BF16 张量最低量 17,348,043,714 字节超过总显存 17,066,033,152 字节；"
                     "量化、offload、CPU 与 Mac 推理未验证。")
    elif key == "vibevoice_1_5b":
        value.update(status="degraded_success", inference_validated=True,
                     tested_gpu_total_bytes=_R3_GPU_TOTAL_BYTES,
                     summary="1.5B 在 R3 Windows 源码与冻结候选中完成真实连续原生会话、尾部收口与工程保存；"
                     "任务状态 degraded_success。身份分离、漏词与声学准确率没有人工真值，尚未签收；"
                     "原生 Speaker0 标签与字幕数量不能证明识别质量。")
    else:
        value.update(status="degraded_success", inference_validated=True,
                     summary="DiariZen v2 在 R3 Windows 完整任务中完成真实说话人区间分析及下游工程保存；"
                     "任务状态 degraded_success。说话人身份与重叠质量仍缺人工真值，尚未签收。")
    return value


def _variant(key: str, meta: dict) -> dict:
    spec = meta["components"][key]
    label = "1.5B" if key == "vibevoice_1_5b" else "7B"
    conditions = (
        "独立 Python 3.12 VibeVoice Runtime；本集成使用 CUDA/BF16 与 SDPA。"
        "chunk/lookahead 取自各自检查点配置；需要权重之外的激活与 KV cache 显存。"
    )
    if key == "vibevoice_7b":
        conditions += "本机 7B 已在加载前因资源不足阻塞，不能沿用 1.5B 的推理验证结果。"
    else:
        conditions += "1.5B 的工程验证只覆盖记录的 Windows 配置，不承诺通用显存门槛或声学质量。"
    validation = _validation(key, meta)
    if validation["status"] == "unvalidated":
        short = "当前 revision 与 R3 不同\nR3 资源与推理证据不适用；当前版本未验证"
    elif key == "vibevoice_7b":
        minimum = validation["bf16_parameter_minimum_bytes"] / (1024 ** 3)
        total = validation["gpu_total_bytes"] / (1024 ** 3)
        short = f"R3 BF16 张量最低 {minimum:.2f} GiB > 本机 GPU {total:.2f} GiB\n资源阻塞；加载 / 推理未执行"
    else:
        total = validation["tested_gpu_total_bytes"] / (1024 ** 3)
        short = f"R3 本机 16GB GPU（{total:.2f} GiB）：工程推理通过\n任务 degraded_success；声学质量未验证"
    return {
        "key": key,
        "label": label,
        "parameters": f"{label}（官方版本名）",
        "parameter_scope": "官方检查点型号；模型卡未给出全流水线精确总参数，本面板不从文件体积反推。",
        "download_bytes": int(spec["expected_bytes"]),
        "download_files": tuple(spec["required_files"]),
        "repository": spec["repository"],
        "revision": spec["revision"],
        "path": spec["path"],
        "conditions": conditions,
        "conditions_short": short,
        "project_validation": validation,
    }


def _vibevoice(keys: tuple[str, ...], meta: dict) -> dict:
    variants = {key: _variant(key, meta) for key in keys}
    cards = [{"title": f"VibeVoice Streaming {variants[key]['label']} 官方模型卡",
              "url": _model_url(key, meta["components"][key])} for key in keys]
    language_sources = "\n".join(item["url"] for item in cards)
    params = " / ".join(variants[key]["label"] for key in keys) + "（官方版本名）"
    license_text = "VibeVoice 上游代码及两版固定 Streaming 权重为 MIT。自有适配代码保持 GPL-3.0-only；第三方许可分别保留。"
    profile = {
        "model_type": "ASR · 说话人",
        "official": {
            "developer": "Microsoft Research",
            "params": params,
            "languages": list(_VIBE_LANGUAGES),
            "language_summary": "中文、英语等 10 种语言（官方完整枚举）",
            "languages_fully_enumerated": True,
            "language_source": language_sources,
            "architecture": "统一流式语音识别与说话人归属；逐音频块输出文本",
            "dialects": "固定 Streaming 模型卡未单独枚举方言与口音能力。",
            "audio_type": "连续语音；支持随音频块到达输出转写与说话人标签。",
            "code_switching": "固定 Streaming 模型卡未单独声明混合语言切换质量。",
            "singing_support": "固定 Streaming 模型卡未单独声明歌唱识别能力。",
            "license": "上游代码 MIT；固定权重 MIT",
            "runtime": "官方仓库提供 PyTorch/CUDA、FFmpeg 与连续 streaming 推理示例。",
            "repo": _code_url("vibevoice", meta),
        },
        "responsibility": "可选主力转写：以一次完整原生流式会话产生正文、原生说话人标签与块范围。"
                          "真实 FireRed 字级证据仅在全文字词序一致时用于时间边界；未对齐项保留原生块与待审状态。",
        "capabilities": ["流式转写", "说话人归属", "自定义热词", "10 种语言"],
        "principles": "官方示例逐块输出 who/what，chunk 与 lookahead 由检查点 preprocessor_config.json 决定。"
                      "两个版本分别绑定目录、revision、下载清单与结果身份。",
        "strengths": "官方模型卡明确提供连续带说话人标签的转写、自定义人名术语热词及十种语言。",
        "limits": "上游能力声明不代表本地游戏实况准确率。原生标签和块范围不等于已验证声学身份或字级时间戳；"
                  "人工听审与重叠质量尚未签收。7B 的资源和推理状态须独立于 1.5B 查看。",
        "resources": "\n".join(f"{item['label']}：{_size_text(item['download_bytes'])}；{item['conditions']}" for item in variants.values()),
        "condition": "固定官方 Streaming 模型卡与仓库资料；官方评测图未在此转录为统一分数或本机准确率。",
        "benchmarks": [],
        "variants": variants,
        "sources": cards + [{"title": "VibeVoice 官方 Streaming 推理说明", "url": _code_url("vibevoice", meta, "docs/vibevoice-asr-streaming.md")}],
        "url": _code_url("vibevoice", meta, "docs/vibevoice-asr-streaming.md"),
        "hf": cards[0]["url"],
        "license_notice": license_text,
        "license_documents": [{"title": f"VibeVoice {variants[key]['label']} MIT 原文",
                               "path": f"licenses/optional-models/{key}/LICENSE"} for key in keys],
    }
    profile["sections"] = [
        {"heading": "版本与下载清单", "body": "\n\n".join(
            f"{item['label']}：{item['parameters']}。{item['parameter_scope']}\n"
            f"固定下载：{_size_text(item['download_bytes'])}，{len(item['download_files'])} 个清单文件；"
            "不含独立 Runtime、缓存或导出文件。\n"
            f"revision：{item['revision']}\n条件：{item['conditions']}" for item in variants.values())},
        {"heading": "2ByteASR 工程验证", "body": "\n\n".join(
            f"{item['label']}：{item['project_validation']['summary']}" for item in variants.values())},
        {"heading": "许可与限制", "body": license_text},
    ]
    return profile


def _diarizen(meta: dict) -> dict:
    spec = meta["components"]["diarizen"]
    embedding = meta["components"]["diarizen_embedding"]
    card = _model_url("diarizen", spec)
    total = int(spec["expected_bytes"]) + int(embedding["expected_bytes"])
    notice = (
        "DiariZen 代码 MIT，v2 模型权重 CC-BY-NC-4.0（非商用）；上游 MODEL_LICENSE 与 README "
        "另有研究/学术用途及 SA/NC 兼容性说明，应一起核对完整原文。"
        "WeSpeaker embedding 与 PLDA / xvec_transform 分别为 CC-BY-4.0，需保留署名与许可；"
        "辅助材料许可允许商业使用不会扩大 DiariZen v2 权重授权。"
        "本地确认、独立下载或独立进程不自动解决组合许可及正式再分发条件；本集成不授予额外商业权利。"
    )
    conditions = "独立 Python 3.12 DiariZen Runtime、固定官方 pyannote.audio 分支与 WeSpeaker/PLDA；本集成 CUDA 路径已做工程验证，CPU/Mac 推理未验证。"
    validation = _validation("diarizen", meta)
    return {
        "model_type": "说话人分析",
        "official": {
            "developer": "BUT Speech@FIT / Brno University of Technology",
            "params": "63.3M（剪枝 WavLM 主干）",
            "languages": ["说话人分析，不输出 ASR 文字；官方未枚举语言清单"],
            "language_summary": "说话人分析；无官方 ASR 语言清单",
            "languages_fully_enumerated": False,
            "language_source": card,
            "architecture": "80% 结构化剪枝 WavLM Large + Conformer EEND；WeSpeaker embedding + PLDA 聚类",
            "dialects": "官方未单列方言/口音分离能力；训练数据不等于完整语言或方言支持清单。",
            "audio_type": "官方模型卡训练范围为远场、单通道语音；v2 最多支持四名同时重叠说话人。",
            "code_switching": "说话人分析模型；官方未单独评测混合语言切换质量。",
            "singing_support": "官方未声明歌唱中的说话人分析质量。",
            "license": "上游代码 MIT；v2 权重 CC-BY-NC-4.0；embedding / PLDA CC-BY-4.0",
            "runtime": "官方 DiariZenPipeline 与其固定 pyannote.audio 分支；WeSpeaker embedding。",
            "repo": _code_url("diarizen", meta),
        },
        "responsibility": "默认关闭的可选全局说话人分析，为已有主转写提供真实区间、身份及重叠证据。"
                          "不替换 MOSS/其他主模型的正文；无可靠文字的活动仅保留证据和待审，不猜补词。",
        "capabilities": ["说话人区间", "全局身份证据", "重叠分析", "RTTM"],
        "principles": "v2 的 EEND 使用剪枝 WavLM Large 和 Conformer，结合 WeSpeaker embedding、PLDA 及聚类。"
                      "63.3M 是官方说明的剪枝 WavLM 主干参数，不含整个流水线及辅助模型的总参数。"
                      "四名重叠说话人是局部重叠容量，不等于整段素材只能有四个身份。",
        "strengths": "官方提供多数据集说话人 DER 评测、结构化剪枝与重叠说话人分析；"
                     "在本应用中可与主转写独立保留身份证据。",
        "limits": "官方 DER 与模型卡训练范围不能证明本地游戏实况身份分离准确。"
                  "人物姓名需用户确认；重叠、无可靠文字与不一致项保留待审。权重有非商用和上游研究用途限制。",
        "resources": f"主模型及 PLDA 清单：{_size_text(int(spec['expected_bytes']))}；"
                     f"WeSpeaker embedding：{_size_text(int(embedding['expected_bytes']))}；"
                     f"合计固定下载：{_size_text(total)}。{conditions}",
        "condition": "官方 DER：collar=0，无单独数据集领域适配，各数据集使用相同聚类超参数；"
                     "AISHELL-4 转单声道，NOTSOFAR-1 只评单通道。不是 ASR CER/WER 或本机质量结论。",
        "benchmarks": [],
        "project_validation": validation,
        "download_bytes": total,
        "download_components": {"diarizen": int(spec["expected_bytes"]), "diarizen_embedding": int(embedding["expected_bytes"])},
        "sources": [
            {"title": "DiariZen v2 官方模型卡", "url": card},
            {"title": "DiariZen 官方仓库及评测条件", "url": _code_url("diarizen", meta)},
            {"title": "DiariZen MODEL_LICENSE 全文", "url": _code_url("diarizen", meta, "MODEL_LICENSE")},
            {"title": "WeSpeaker embedding 官方模型卡", "url": _model_url("diarizen_embedding", embedding)},
            {"title": "PLDA / xvec_transform 官方许可说明", "url": _model_url("diarizen", spec, "plda/README.md")},
        ],
        "url": _code_url("diarizen", meta),
        "hf": card,
        "license_notice": notice,
        "license_documents": [
            {"title": "DiariZen MIT 代码许可", "path": "licenses/optional-models/diarizen/LICENSE"},
            {"title": "DiariZen MODEL_LICENSE 全文", "path": "licenses/optional-models/diarizen/MODEL_LICENSE"},
            {"title": "DiariZen 上游研究与兼容性说明", "path": "licenses/optional-models/diarizen/UPSTREAM_README.md"},
            {"title": "WeSpeaker embedding 许可说明", "path": "licenses/optional-models/diarizen_embedding/README.md"},
            {"title": "PLDA / xvec_transform CC-BY-4.0 原文", "path": "licenses/optional-models/diarizen/plda/LICENSE"},
        ],
        "sections": [
            {"heading": "固定下载与参数口径", "body": "63.3M 仅为官方剪枝 WavLM 主干参数；全流水线总参数未在模型卡中给出。"
             f"固定下载合计 {_size_text(total)}，包括 DiariZen 与独立 embedding；主模型清单已包含 PLDA 与 xvec_transform，不能重复计量。"},
            {"heading": "2ByteASR 工程验证", "body": validation["summary"]},
            {"heading": "许可与限制", "body": notice},
        ],
    }


def optional_model_technical_info(model_key: str, variant: str | None = None) -> dict:
    """Return a fresh profile; an unselected VibeVoice family shows both versions.

    Unknown non-optional keys return an empty dict for the caller's usual
    fallback. An invalid or conflicting version raises instead of silently
    substituting another checkpoint. No installation/selection state is read.
    """
    key = str(model_key)
    if key not in ("vibevoice", "diarizen", *_VIBE_KEYS):
        return {}
    if key == "diarizen":
        if variant not in (None, "diarizen"):
            raise ValueError(f"DiariZen has no variant {variant!r}")
        return _diarizen(_metadata())
    if variant is not None and variant not in _VIBE_KEYS:
        raise ValueError(f"Unknown VibeVoice Streaming variant: {variant!r}")
    if key in _VIBE_KEYS and variant not in (None, key):
        raise ValueError(f"Conflicting checkpoint {key!r} and variant {variant!r}")
    selected = variant or (key if key in _VIBE_KEYS else None)
    return _vibevoice((selected,) if selected else _VIBE_KEYS, _metadata())
