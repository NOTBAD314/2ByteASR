"""Model and role labels shared by Home and the workshop, without its widgets."""
from __future__ import annotations

from dataclasses import dataclass
import sys

from ..i18n import current_language, tr, translate
from ..providers.recording_catalog import SERVICES as RECORDING_SERVICES


@dataclass(frozen=True)
class WorkshopModel:
    key: str
    role: str
    name: str
    monogram: str
    summary: str
    mode: str
    size: str
    proof: str
    description: str
    capabilities: tuple[tuple[str, int], ...]
    extra_roles: tuple[str, ...] = ()
    install_keys: tuple[str, ...] = ()
    download_key: str | None = None
    available: bool = True
    runtime_available: bool = True
    runtime_roles: tuple[str, ...] = ()
    api_preset: str | None = None
    # 2026-12-04: further presets that run the same model (MAI-Transcribe on
    # Azure Speech and the Vercel AI Gateway besides OpenRouter). Any of them
    # in use counts as this card in use.
    api_channels: tuple[str, ...] = ()
    logo_asset: str | None = None
    icon_name: str = "fa5s.wave-square"
    icon_color: str = "#577d4d"
    icon_background: str = "#e4ebdd"
    variants: tuple[str, ...] = ()
    # P1-10: explicit supported languages for badges (concise, user-facing)
    languages: tuple[str, ...] = ()  # e.g. ("中文",) or ("多语言", "中文", "English")
    # P1-11: soft "recommended for role" marker (subtle green border + small tag)
    recommended: bool = False
    # Model capability describes what trustworthy evidence the checkpoint can
    # produce. Adapter bindings separately describe what this build has
    # actually verified and wired into each pipeline role.
    asr_capabilities: tuple[str, ...] = ()
    adapter_bindings: tuple[tuple[str, str], ...] = ()
    # Optional override for future pure diarization / review / translation models.
    # Existing models derive their task from actual checkpoint capabilities.
    model_type: str = ""
    # Models a pipeline step uses automatically once installed (no role to
    # select): the installed state shows this text instead of "接入中".
    auto_stage: str = ""
    # Host platforms the model can run on ("darwin-arm64"); empty = the
    # existing per-platform rules apply.
    platforms: tuple[str, ...] = ()


MODELS = (
    WorkshopModel(
        'haas_ja', 'primary', 'Haas-ja-v1.0', 'HA',
        '日语专用本机语音识别', 'Windows · CPU / NVIDIA CUDA', '368 MiB–1.15 GiB',
        '固定 GGUF 权重与 CrispASR 0.8.55',
        '适合日语影片、游戏直播及文字复核。使用时请指定日语。说话人请另选分离模型，精确打轴可配 Qwen3 对齐。', (),
        logo_asset='third-intelligence.png', icon_name='fa5s.language',
        extra_roles=('review', 'timeline'), install_keys=('haas_ja_q8_0',), download_key='haas_ja_q8_0',
        runtime_roles=('primary', 'review', 'timeline'), languages=('日语',), platforms=('win32-x86_64',),
        asr_capabilities=('ASR_TEXT', 'TIMESTAMP'),
        adapter_bindings=(('primary', 'haas_ja'), ('review', 'haas_ja'), ('timeline', 'haas_native')),
    ),
    # 2026-12-08: Cohere Transcribe 2 (Apache-2.0, released 2026-12-07), offered for
    # Japanese only: primary, review, and a timeline aligner with the model's own
    # alignment heads (recognition/cohere_backend.py; Python 3.12 + Transformers 5.27 runtime).
    WorkshopModel(
        'cohere_transcribe', 'primary', 'Cohere Transcribe 2', 'CT',
        '日语语音识别 · 自带字词时间', 'Windows · NVIDIA CUDA / CPU · 独立运行库', '预计下载 4.00 GiB',
        '2B 参数 · Apache-2.0 官方权重',
        'Cohere 在 2026 年 12 月发布的语音识别模型。这里目前只用于日语：可以做主力转写、文字复核，'
        '也可以只给已有文字配字词时间（字幕时间轴）。使用时请指定日语。没有说话人区分，不支持热词。'
        '本机实测显存峰值约 4.8 GB。首次下载会准备独立的 Python 3.12 与 Transformers 5 运行库。', (),
        logo_asset='cohere.png', icon_name='fa5s.microphone',
        extra_roles=('review', 'timeline'), install_keys=('cohere_transcribe',), download_key='cohere_transcribe',
        runtime_roles=('primary', 'review', 'timeline'), languages=('日语',), platforms=('win32-x86_64',),
        asr_capabilities=('ASR_TEXT', 'TIMESTAMP', 'ALIGNMENT'),
        recommended=True,  # 2026-12-08 (user): Cohere Transcribe 2（2B）标为推荐；Nano 不标
        adapter_bindings=(('primary', 'cohere_transcribe'), ('review', 'cohere_transcribe'),
                          ('timeline', 'cohere_aligner')),
    ),
    WorkshopModel(
        'cohere_transcribe_nano', 'primary', 'Cohere Transcribe 2 Nano', 'CN',
        '日语语音识别 · 轻量 · 自带字词时间', 'Windows · NVIDIA CUDA / CPU · 独立运行库', '预计下载 0.85 GiB',
        '0.45B 参数 · Apache-2.0 官方权重',
        'Cohere Transcribe 2 的轻量版：下载小、速度快，官方日语测试的错字率高于 2B 版。这里目前只用于日语：'
        '可以做主力转写、文字复核，也可以只给已有文字配字词时间（字幕时间轴）。使用时请指定日语。'
        '本机实测显存峰值约 1.6 GB。与 2B 版共用同一个独立运行库。', (),
        logo_asset='cohere.png', icon_name='fa5s.microphone',
        extra_roles=('review', 'timeline'), install_keys=('cohere_transcribe_nano',),
        download_key='cohere_transcribe_nano',
        runtime_roles=('primary', 'review', 'timeline'), languages=('日语',), platforms=('win32-x86_64',),
        asr_capabilities=('ASR_TEXT', 'TIMESTAMP', 'ALIGNMENT'),
        adapter_bindings=(('primary', 'cohere_transcribe_nano'), ('review', 'cohere_transcribe_nano'),
                          ('timeline', 'cohere_aligner_nano')),
    ),
    WorkshopModel('spark_asr_v2','api','Spark-ASR-2.0','S2',
        '讯飞原生 WSS · 中英听写 V2','在线 · AppID + APIKey + APISecret','不占本地空间',
        '协议接入；真实服务验证待完成',
        '单会话不超过 60 秒，长音频连续切块，动态修订替换。没有原生说话人能力；时间证据不足时由所选对齐模型补充。可保留已有字幕的说话人标签。',(),
        logo_asset='iflytek-spark.png', icon_name='mdi6.creation',
        api_preset='spark_asr_v2',asr_capabilities=('ASR_TEXT',),adapter_bindings=(('primary','api'),('review','api'))),
    # 2026-10-13: Qwen Cloud, the official international Qwen API (no workspace
    # host). 2026-10-28: audio goes to the provider's temporary space by default;
    # the user's own OSS is an explicit choice (it was required 2026-10-14..28, ADR 0112).
    # 2026-10-25: one card for both official sites, 千问AI平台 (中国站) and Qwen Cloud (国际站).
    WorkshopModel('qwen_cloud_filetrans','api','Qwen Audio 3.1','QC',
        '云端长文件 · 字级时间 · 0.1 元/小时','在线 · 千问AI平台或 Qwen Cloud 的 API Key','不占本地空间',
        '不需要显卡与本地模型；默认不用建 OSS',
        'Qwen 官方 API 的录音文件识别，分中国站千问AI平台（platform.qianwenai.com，服务在北京）与国际站 Qwen Cloud（home.qwencloud.com，服务在新加坡），在设置窗口顶部切换。Qwen-Audio-3.1 返回字/词级时间与说话人，Qwen3-ASR 返回字/词级时间（无说话人）。音频默认先传到服务商临时空间（48 小时后自动删除），不用建 OSS；也可以改用你自己的 OSS 私有存储（限时签名链接交给服务商，结果保存后删除）。长录音自动分段识别（区分说话人时每段不超过 2 小时，否则 12 小时）。两站的 Key 不能互换，也不能与阿里云百炼的互换。超时不会自动重新付费提交。',(),
        logo_asset='qwen.png',api_preset='qwen_cloud_filetrans',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),('review','api'))),
    WorkshopModel('qwen_audio_4','api','Qwen Audio 4','Q4',
        '云端 · 说话人或字级时间 · 0.72 元/小时','在线 · 千问AI平台、Qwen Cloud 或百炼的 API Key','不占本地空间',
        '不需要显卡与本地模型；不用建 OSS',
        'Qwen-Audio-4-ASR（qwen-audio-4-asr）：声音按安静处分段直接发送，每段不超过 5 分钟，多段同时识别后按原时间接回。支持语言指定、热词与上下文。默认区分说话人，这时服务商只给句子时间；关掉“区分说话人”就返回字级时间，但只记离麦克风近的人声，游戏角色台词和较远的人可能漏掉，要留下它们请打开“远距离收音”。千问AI平台、Qwen Cloud 和阿里云百炼的 Key 不能互换，已经填过的会直接沿用。',(),
        logo_asset='qwen.png',api_preset='qwen_audio_4',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),('review','api')),
        recommended=True),  # 2026-12-31 (user): in the place of Qwen Audio 3.1
    WorkshopModel('qwen31_filetrans','api','阿里云百炼｜录音文件识别','QF',
        '长文件异步 · Qwen3-ASR 或 Qwen-Audio-3.1','在线 · 百炼 Key + API Host','不占本地空间',
        '不需要显卡；默认不用建 OSS',
        '同一个百炼 Key 下两个模型：Qwen3-ASR-Flash（字/词级时间，无说话人，不支持热词）与 Qwen-Audio-3.1（字/词级时间与说话人，支持热词）。长录音自动分段识别（区分说话人时每段不超过 2 小时，否则 12 小时）。音频默认先传到百炼临时空间（48 小时后自动删除），不用建 OSS；也可以改用你自己的 OSS 私有存储（限时签名链接交给百炼，结果成功保存后删除）。超时不会自动重新付费提交。',(),
        logo_asset='qwen.png',api_preset='qwen31_filetrans',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),('review','api'))),
    # 2026-10-13: cloud MOSS on the MOSI platform; independent of the local
    # "moss" card (no shared settings, key or job state).
    *(WorkshopModel(k, 'api', v.title, v.title[:2], v.summary, v.rate, '不占本地空间',
                    '不需要显卡', v.summary, (), api_preset=k, logo_asset=v.logo,
                    asr_capabilities=('ASR_TEXT', 'TIMESTAMP') + (('DIARIZATION',) if v.speakers else ()),
                    adapter_bindings=(('primary', 'api'),)) for k, v in RECORDING_SERVICES.items()),
    WorkshopModel('mosi_moss_pro','api','MOSS Pro','MP',
        '云端多说话人 · 2 元/小时','在线 · 只需 MOSI API Key','不占本地空间',
        '不需要显卡与本地模型；句段级时间',
        'MOSI 平台的 moss-transcribe-diarize-pro：上传本次音频，返回文字、句段起止时间与说话人。单次最长 60 分钟，更长自动分段且各段说话人不合并。只有句段时间；需要按字剪辑时可再配本地对齐模型。按音频时长计费（官方价格页 ¥2.00/小时，2026-10-13 核对）。',(),
        logo_asset='openmoss.png',api_preset='mosi_moss_pro',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),),
        recommended=True),  # 2026-11-10: 主力转写首选推荐（免安装、不占显卡）
    WorkshopModel(
        "moss",
        "primary",
        "MOSS-Transcribe-Diarize",
        "MO",
        "中文长音频 · 说话人区分",
        "本地 · NVIDIA CUDA",
        "约 1.7 GB",
        "相对参考（官方未提供统一跨模型基准）：准确度优先",
        "适合中文长视频与多人内容，作为第一遍骨架保留完整语义，并提供稳定的说话人区分。",
        (("中文长音频", 88), ("多人区分", 82), ("运行速度", 61)),
        (),
        ("moss", "firered_vad", "speaker_embedding"),
        "moss",
        logo_asset="openmoss.png",
        icon_name="fa5s.wave-square",
        icon_color="#ffffff",
        icon_background="#6f8f63",
        languages=("中文",),
        recommended=True,  # 主力转写推荐
        asr_capabilities=("ASR_TEXT", "DIARIZATION"),
        adapter_bindings=(("primary", "moss"),),
    ),
    WorkshopModel(
        "firered",
        "timeline",
        "FireRedASR2-AED",
        "Fi",
        "中文与方言 · 可独立生成字幕",
        "本地 · NVIDIA CUDA",
        "约 4.4 GB",
        "相对参考（官方未提供统一跨模型基准）：时间轴优秀",
        "负责字级首尾边界，也可以单独生成中文与方言字幕。与 MOSS 组合时能明显改善时间轴。",
        (("字级时间轴", 93), ("中文方言", 85), ("运行速度", 69)),
        (),
        ("firered_aed",),
        "firered_aed",
        logo_asset="firered.png",
        icon_name="fa5s.fire",
        icon_color="#ffffff",
        icon_background="#e86659",
        languages=("中文", "方言"),
        recommended=True,  # 时间轴推荐
        asr_capabilities=("ASR_TEXT", "TIMESTAMP"),
        adapter_bindings=(("primary", "firered"), ("timeline", "local"), ("review", "firered")),
    ),
    # remaining models get languages too (see below)
    WorkshopModel(
        "qwen_local",
        "review",
        "Qwen3-ASR 1.7B",
        "Qw",
        "多语言 · 词汇与文字复核参考",
        "本地 · NVIDIA CUDA",
        "约 4.7 GB",
        "相对参考（官方未提供统一跨模型基准）：文字精度高",
        "多语言语音转写模型，可独立识别字幕；在组合流程中重新听音频，为每个片段提供独立文字与词汇证据。",
        (("文字精度", 92), ("多语言", 82), ("运行速度", 58)),
        (),
        ("qwen_asr",),
        "qwen_asr",
        logo_asset="qwen.png",
        icon_name="fa5s.magic",
        icon_color="#ffffff",
        icon_background="#7967d8",
        languages=("多语言",),
        recommended=True,  # 文字复核推荐（本地）
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "qwen_local"), ("review", "local")),
    ),
    WorkshopModel(
        "firered_llm",
        "primary",
        "FireRedASR2-LLM",
        "FL",
        "中文普通话 / 方言 / English · 高精度 LLM ASR",
        "本地 · 独立 FireRed LLM Runtime",
        "预计下载 17.57 GiB",
        "官方中文与方言精度突出 · 单段最多 40 秒",
        "8B+ Encoder-Adapter-LLM 模型。独立 Runtime 已通过 Windows CUDA 双 fixture 验证，可作为主力或文字复核。",
        (("准确度", 100), ("方言", 94), ("运行速度", 70)),
        (),
        ("firered_llm",),
        "firered_llm",
        runtime_available=True,
        runtime_roles=("primary", "review"),
        logo_asset="firered.png",
        icon_name="fa5s.fire",
        icon_color="#ffffff",
        icon_background="#b75f55",
        languages=("中文", "方言", "English"),
        asr_capabilities=("ASR_TEXT",),
        adapter_bindings=(("primary", "firered_llm"), ("review", "firered_llm")),
    ),
    WorkshopModel(
        "glm_asr_nano",
        "primary",
        "GLM-ASR-Nano-2512",
        "GL",
        "中文 / English / 粤语与方言 · 低音量鲁棒",
        "本地 · 独立 GLM Runtime",
        "预计下载 4.21 GiB",
        "1.5B 官方架构 · OpenASR 评测另列",
        "GLM 的轻量语音识别模型。使用独立 Python 3.12 与 Transformers 5 运行库，支持本地中文、粤语与英文转写。",
        (("准确度", 95), ("多语言", 88), ("运行速度", 90)),
        (),
        ("glm_asr_nano",),
        "glm_asr_nano",
        runtime_available=True,
        runtime_roles=('primary',),
        adapter_bindings=(('primary','glm_asr_nano'),),
        logo_asset="zai.png",
        icon_name="fa5s.wave-square",
        icon_color="#ffffff",
        icon_background="#477f72",
        languages=("中文", "粤语", "English", "17种语言"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
    ),
    WorkshopModel(
        "canary_qwen",
        "primary",
        "Canary-Qwen-2.5B",
        "NQ",
        "English ASR · 标点与大小写",
        "本地 · 独立 NVIDIA NeMo Runtime",
        "预计下载 4.77 GiB",
        "英语 OpenASR 榜单同表最佳（Mean WER 5.63% / RTFx 418）",
        "FastConformer + Qwen 的英文语音模型。自动准备独立 NeMo 运行库、模型和 tokenizer，并通过真实样本任务验证；不支持中文。",
        (("英文准确度", 97), ("英文速度", 100), ("多语言", 12)),
        (),
        ("canary_qwen", "canary_qwen_tokenizer"),
        "canary_qwen",
        runtime_available=True,
        runtime_roles=('primary',),
        adapter_bindings=(('primary','canary_qwen'),),
        logo_asset="nvidia.png",
        icon_name="fa5s.microchip",
        icon_color="#ffffff",
        icon_background="#6b8e3f",
        languages=("English",),
        asr_capabilities=("ASR_TEXT",),
    ),
    WorkshopModel(
        "omni_asr_llm_7b",
        "primary",
        "Omnilingual ASR LLM 7B",
        "Om",
        "1600+ 语言 · 高显存",
        "仅权重 · 原生 Windows 推理不支持",
        "预计下载 29.06 GiB",
        "超广语言覆盖 · 约 17 GiB BF16 显存",
        "Meta 的 7.8B 多语言 ASR。权重可校验下载，但上游 fairseq2 不支持原生 Windows，因此当前 Windows 版不能加载或推理。下载完成不会加入识别方案。",
        (("语言覆盖", 100), ("参考准确度", 92), ("运行速度", 25)),
        (),
        ("omni_asr_llm_7b",),
        "omni_asr_llm_7b",
        runtime_available=False,
        runtime_roles=(),
        logo_asset="meta.png",
        icon_name="fa5s.globe",
        icon_color="#ffffff",
        icon_background="#596f7c",
        languages=("1600+ 语言",),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
    ),
    WorkshopModel(
        "groq_api",
        "api",
        "Groq Whisper API",
        "Gq",
        "Whisper 云端加速 · OpenAI 转写协议",
        "在线 · 需 Groq API Key",
        "不占本地空间",
        "速度优先 · 支持短块复核",
        "使用 Groq 的 Whisper large-v3-turbo 转写接口，适合境外网络或已有 Groq 额度的用户。",
        (("运行速度", 96), ("多语言", 89), ("国内可达", 42)),
        api_preset="groq",
        logo_asset="groq.png",
        icon_name="fa5s.bolt",
        icon_color="#ffffff",
        icon_background="#d0774e",
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        "openai_api",
        "api",
        "OpenAI Transcribe API",
        "OA",
        "通用多语言 · 支持上下文提示",
        "在线 · 需 OpenAI API Key",
        "不占本地空间",
        "通用能力强 · 境外服务",
        "使用 OpenAI 音频转写接口作为独立文字复核来源，适合已有 OpenAI API 的用户。",
        (("多语言", 93), ("文字精度", 89), ("国内可达", 35)),
        api_preset="openai",
        logo_asset="openai.png",
        icon_name="fa5s.microphone",
        icon_color="#ffffff",
        icon_background="#3f6f65",
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        # 三十七轮：OpenRouter JSON input_audio + timestamp_granularities(word)
        # 字级时间戳通道（三十八轮起是 OpenRouter 唯一通道，旧 multipart 已删）。
        # 2026-10-25: there is no "MAI 2.1" (OpenRouter lists MAI-Transcribe 2
        # and 1.5); the card is MAI-Transcribe 2 again, configurable.
        # 2026-12-04 (user): MAI-Transcribe 2.5 (released 2026-12-03) is the
        # recommended 主力转写 and leads it; OpenRouter, Azure Speech and the
        # Vercel AI Gateway all run it (twobyteasr.providers.mai_transcribe).
        "mai_latest",
        "api",
        "MAI-Transcribe 2.5",
        "MA",
        "OpenRouter / Azure / Vercel · $0.10/小时",
        "在线 · OpenRouter、Azure Speech 或 Vercel AI Gateway 的 Key",
        "不占本地空间",
        "不需要显卡；字级时间、说话人分离",
        "微软 2026-12-03 发布的 MAI-Transcribe 2.5：65 种语言，自动识别语言并处理中英混说，返回字级时间并区分说话人，"
        "词库专名作为短语列表交给它。微软公布 FLEURS 64 种语言平均词错误率 4.5%（榜首）、中文会议转写与说话人联合评测第一，"
        "1 小时音频约 6 秒转完，$0.10 / 小时音频（公开预览）。可经 OpenRouter、Azure Speech（微软官方）或 Vercel AI Gateway 调用，"
        "在设置窗口顶部切换。",
        (),
        api_preset="openrouter_word",
        api_channels=("azure_speech_mai", "vercel_ai_gateway"),
        logo_asset="microsoft.png",
        icon_name="fa5b.microsoft",
        languages=("多语言",),
        recommended=True,  # 2026-12-04 (user): 主力转写首选推荐
        asr_capabilities=("ASR_TEXT", "TIMESTAMP", "DIARIZATION", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        "custom_asr_api",
        "api",
        "OpenAI 兼容 ASR",
        "API",
        "自定义模型、地址与密钥",
        "在线或自托管 · OpenAI 音频协议",
        "取决于服务商",
        "兼容入口 · 用户自定义",
        "可连接实现 /v1/audio/transcriptions 的第三方或自托管服务；模型名、URL 与 Key 均可配置。",
        (("灵活性", 96), ("兼容性", 82), ("易用性", 68)),
        api_preset="custom",
        icon_name="fa5s.code",
        languages=("多语言",),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        "sensevoice",
        "primary",
        "SenseVoice Small",
        "SV",
        "中文/粤语/英语/日语/韩语 · CPU 也可运行",
        "本地 · ModelScope / FunASR",
        "约 0.9 GB",
        "文字复核已接入 · 主力骨架待接入",
        "非自回归多语言模型，支持情感与音频事件识别；现在可作为本地文字复核证据。作为独立主力时暂不提供 MOSS 的多人区分。",
        (("运行速度", 96), ("中文粤语", 88), ("硬件友好", 91)),
        ("review",),
        ("sensevoice",),
        "sensevoice",
        runtime_available=True,
        runtime_roles=("review",),
        logo_asset="modelscope.png",
        icon_name="fa5s.volume-up",
        icon_color="#ffffff",
        icon_background="#7566ce",
        languages=("中文", "粤语", "English", "日本語", "한국어"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "sensevoice"), ("review", "sensevoice")),
    ),
    WorkshopModel(
        "paraformer",
        "primary",
        "Paraformer Large",
        "Pa",
        "中文长音频 · 支持热词",
        "本地 · ModelScope / Hugging Face",
        "约 1.0 GB",
        "中文时间轴已接入 · 主力骨架待接入",
        "FunASR 中文非自回归模型，可组合 VAD、标点和热词；现在可替换 FireRed 提供中文时间戳。独立主力转写仍在适配。",
        (("中文识别", 88), ("运行速度", 91), ("热词支持", 94)),
        ("timeline",),
        ("paraformer",),
        "paraformer",
        runtime_available=True,
        runtime_roles=("timeline",),
        logo_asset="modelscope.png",
        icon_name="fa5s.align-left",
        icon_color="#ffffff",
        icon_background="#438c9c",
        languages=("中文",),
        asr_capabilities=("ASR_TEXT", "TIMESTAMP"),
        adapter_bindings=(("primary", "paraformer"), ("timeline", "paraformer")),
    ),
    WorkshopModel(
        "whisper",
        "primary",
        "Whisper large-v3-turbo",
        "Wh",
        "多语言 · 通用内容",
        "本地",
        "约 1.6 GB",
        "多语种复核已接入 · 主力骨架待接入",
        "通用多语言模型，现在可替换 Qwen 提供独立文字复核证据；作为主力转写时暂不提供 MOSS 的多人说话人骨架。",
        (("多语言", 91), ("兼容性", 88), ("运行速度", 73)),
        ("timeline", "review"),
        ("whisper_turbo",),
        "whisper_turbo",
        runtime_available=True,
        runtime_roles=("timeline", "review"),
        logo_asset="openai.png",
        icon_name="fa5s.microphone",
        icon_color="#ffffff",
        icon_background="#3d4549",
        languages=("多语言",),
        asr_capabilities=("ASR_TEXT", "TIMESTAMP", "LANGUAGE_ID"),
        adapter_bindings=(
            ("primary", "whisper_turbo"),
            ("timeline", "whisper_turbo"),
            ("review", "whisper_turbo"),
        ),
    ),
    WorkshopModel(
        "qwen_aligner",
        "timeline",
        "Qwen3 对齐 · Ultra",
        "Qa",
        "11 种语言 · 字/词级强制对齐",
        "本地 · NVIDIA CUDA 或 CPU（较慢）",
        "约 1.8 GB",
        "本地字词时间戳 · 已接入",
        "根据识别后的原文测量字词时间，支持多语言字幕。Ultra 为 Qwen 对齐入口的基础实现；模型验证通过后才升级，旧工程不会自动改写。",
        (),
        (),
        ("qwen_ultra_aligner",),
        "qwen_ultra_aligner",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.magic",
        icon_color="#ffffff",
        icon_background="#8a78df",
        languages=("多语言", "11种"),
        recommended=True,  # 2026-11-11 (user): Qwen3 0.6B 对齐也是时间轴推荐
        asr_capabilities=("ALIGNMENT",),
        adapter_bindings=(("timeline", "qwen_aligner"),),
    ),
    # 2026-10-19: Montreal Forced Aligner, an experimental 字幕时间轴 for Chinese
    # and Japanese (recognition/mfa_aligner.py; own conda runtime, Windows only).
    WorkshopModel(
        "mfa_aligner",
        "timeline",
        "Montreal Forced Aligner（实验）",
        "MF",
        "中文 / 日语 · 字词级强制对齐 · 实验",
        "本地 · CPU · 独立运行环境",
        "约 2.2 GB",
        "实验选项 · 已接入",
        "经典的 Kaldi 强制对齐工具（MFA 3.4.3 与官方 2026-10 新模型），按已有文字给中文逐字、日语逐词的时间。"
        "在中文游戏解说上与 Qwen3 对齐器结果几乎一致；日语动画里两者各有对错，遇到词典外的人名、拟声词容易放错位置。"
        "只用 CPU，英语等其他语言仍由 Qwen3 对齐。首次下载会准备独立的 MFA 运行环境（约 340 MB 下载，安装后约 1.9 GB）。",
        (("字词对齐", 80), ("中文", 86), ("运行速度", 70)),
        (),
        ("mfa_aligner", "mfa_aligner_ja"),
        "mfa_aligner",
        runtime_available=True,
        logo_asset="mfa.svg",
        icon_name="fa5s.align-left",
        icon_color="#ffffff",
        icon_background="#4f7f6f",
        languages=("中文", "日本語"),
        asr_capabilities=("ALIGNMENT",),
        adapter_bindings=(("timeline", "mfa_aligner"),),
        platforms=("win32-x86_64",),
    ),
    WorkshopModel(
        "mlx_qwen3_asr_0_6b",
        "primary",
        "Qwen3-ASR 0.6B（Apple Silicon）",
        "Qm",
        "M 系列芯片 Mac 本地识别 · 不需要 NVIDIA",
        "本地 · Apple Silicon（MLX）",
        "约 1.0 GB",
        "社区 MLX 移植 · 兔白尚未在真 Mac 上验收",
        "Qwen3-ASR 0.6B 的 MLX 8-bit 版本（mlx-community），在 M 系列芯片的 Mac 上本地识别，不上传音频。它按语音段给出文字，不给字词时间，也不区分说话人；需要字词时间时，请同时安装“Qwen3 对齐模型（Apple Silicon）”。",
        (("运行速度", 86), ("文字精度", 74), ("硬件友好", 92)),
        (),
        ("mlx_qwen3_asr_0_6b",),
        "mlx_qwen3_asr_0_6b",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.microchip",
        icon_color="#ffffff",
        icon_background="#6f63c9",
        languages=("多语言", "中文", "日本語"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "mlx_qwen3_asr"),),
        platforms=("darwin-arm64",),
    ),
    WorkshopModel(
        "mlx_qwen3_asr_1_7b",
        "primary",
        "Qwen3-ASR 1.7B（Apple Silicon）",
        "QM",
        "M 系列芯片 Mac 本地识别 · 更准、更慢",
        "本地 · Apple Silicon（MLX）",
        "约 2.5 GB",
        "社区 MLX 移植 · 兔白尚未在真 Mac 上验收",
        "Qwen3-ASR 1.7B 的 MLX 8-bit 版本（mlx-community），比 0.6B 更准但更慢、占用更多内存。只按语音段给文字，不给字词时间，不区分说话人。",
        (("运行速度", 70), ("文字精度", 84), ("硬件友好", 80)),
        (),
        ("mlx_qwen3_asr_1_7b",),
        "mlx_qwen3_asr_1_7b",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.microchip",
        icon_color="#ffffff",
        icon_background="#5a4fb8",
        languages=("多语言", "中文", "日本語"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "mlx_qwen3_asr_1_7b"),),
        platforms=("darwin-arm64",),
    ),
    WorkshopModel(
        "mlx_qwen_aligner",
        "timeline",
        "Qwen3 对齐模型（Apple Silicon）",
        "Qa",
        "字/词级强制对齐 · 不是语音识别模型",
        "本地 · Apple Silicon（MLX）",
        "约 1.3 GB",
        "回执与 CUDA/CPU 版相同 · 尚未在真 Mac 上验收",
        "Qwen3-ForcedAligner 0.6B 的 MLX 8-bit 版本：只给已有文字（本地或云端识别的结果）配上字/词时间，它本身不会把语音转成文字。对齐在本机进行，不上传音频。",
        (("字词对齐", 92), ("多语言", 76), ("硬件友好", 90)),
        (),
        ("mlx_qwen_aligner",),
        "mlx_qwen_aligner",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.magic",
        icon_color="#ffffff",
        icon_background="#8a78df",
        languages=("多语言", "11种"),
        recommended=True,  # 2026-11-11 (user): Qwen3 0.6B 对齐也是时间轴推荐
        asr_capabilities=("ALIGNMENT",),
        adapter_bindings=(("timeline", "mlx_qwen_aligner"),),
        platforms=("darwin-arm64",),
    ),
    WorkshopModel(
        "funasr_nano",
        "primary",
        "Fun-ASR Nano 2512",
        "Fu",
        "多语言与中文方言 · LLM 驱动",
        "本地 · ModelScope / Hugging Face",
        "约 2.4 GB",
        "中文方言复核已接入 · 主力骨架待接入",
        "FunAudioLLM 的多语言识别模型，覆盖中文方言与多语种；现在可作为独立文字复核证据，主力多人骨架仍在适配。",
        (("中文方言", 92), ("多语言", 86), ("运行速度", 68)),
        ("review",),
        ("funasr_nano",),
        "funasr_nano",
        runtime_available=True,
        runtime_roles=("review",),
        logo_asset="modelscope.png",
        icon_name="fa5s.wave-square",
        icon_color="#ffffff",
        icon_background="#4c9a8c",
        languages=("多语言", "中文方言"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "funasr_nano"), ("review", "funasr_nano")),
    ),
)


def _adapter_backend(model: WorkshopModel, role: str) -> str | None:
    return dict(model.adapter_bindings).get(role)


def model_for_backend(role: str, backend: str, provider: str = "") -> WorkshopModel | None:
    """The catalog model a saved role backend runs (``api``: the provider's card)."""
    if role=='timeline':
        from ..recognition.qwen_family import canonical_backend
        backend=canonical_backend(backend)
    for candidate in MODELS:
        if _adapter_backend(candidate, role) != backend:
            continue
        if backend == "api" and provider not in api_presets_of(candidate):
            continue
        return candidate
    return None


def model_role_line(model: WorkshopModel, role: str):
    """The home card line under the model name (2026-10-18).

    Its languages and what it does in this role, from the catalog: the card
    used to say "中文多人转写与说话人区分" whatever was chosen, although MOSS,
    for one, transcribes 50+ languages.
    """
    from .model_languages import language_support
    capabilities = set(model.asr_capabilities)
    if role == "timeline":
        task = "字/词级对齐" if "ALIGNMENT" in capabilities else "识别并给出字词时间"
    elif role == "review":
        task = "独立复核错词"
    else:
        task = "转写并区分说话人" if "DIARIZATION" in capabilities else "语音转写"
    summary = (language_support(model.key) or {}).get("summary")
    return tr("{languages} · {task}", languages=tr(summary), task=tr(task)) if summary else tr(task)


MLX_DOWNLOAD_KEYS = frozenset({"mlx_qwen3_asr_0_6b", "mlx_qwen3_asr_1_7b", "mlx_qwen_aligner"})
# MOSS / FireRed on the Apple GPU (2026-10-14): prepared by
# macos_model_prepare.prepare_local; an Intel Mac has no Apple GPU.
MAC_GPU_DOWNLOAD_KEYS = frozenset({"moss", "firered_aed"})
MAC_GPU_INSTALL_KEYS = frozenset({"moss", "firered_vad", "speaker_embedding", "firered_aed"})
MAC_GPU_MODE = "本地 · Apple 芯片 GPU（MPS）· 建议 16 GB 以上内存"


def host_platform_tag(system: str) -> str:
    import platform
    machine = platform.machine().lower()
    return f"{system}-{ {'aarch64': 'arm64', 'amd64': 'x86_64'}.get(machine, machine) }"


def model_platform_available(model: WorkshopModel, *, system=None, platform_tag=None) -> bool:
    """Keep platform-only builds out of the host's model choices."""
    system = system or sys.platform
    if system == 'darwin' and model.download_key in (MLX_DOWNLOAD_KEYS | MAC_GPU_INSTALL_KEYS | {'sensevoice'}):
        from ..system.macos_compatibility import compatibility_problem
        role = 'mlx' if model.download_key in MLX_DOWNLOAD_KEYS else 'moss' if model.download_key == 'moss' else 'main'
        if compatibility_problem(role, system=system):
            return False
    return not model.platforms or (platform_tag or host_platform_tag(system)) in model.platforms


def api_presets_of(model) -> tuple[str, ...]:
    """Every ASR preset that runs this card's model (its own first)."""
    if not getattr(model, "api_preset", None):
        return ()
    return tuple(dict.fromkeys((model.api_preset, *getattr(model, "api_channels", ()))))


def _api_combo_label(models: dict) -> tuple[str, bool]:
    """当前 API 组合标签：服务商 · 模型（三十三轮：在线 API 要能看出当前用的谁）。"""

    from ..app.ui import ASR_API_PRESETS
    from ..providers.llm_config import read_asr_api_key

    provider = str(models.get("qwen_asr_api_provider", "qwen31_filetrans") or "qwen31_filetrans")
    model_id = str(models.get("qwen_asr_api_model", "") or "")
    preset = ASR_API_PRESETS.get(provider, {})
    # 组合卡窄列：短服务商名 + 模型 id 最后一段（microsoft/mai-transcribe-2 →
    # OpenRouter · mai-transcribe-2），完整形态在 api tab 副标题显示。
    label = translate(str(preset.get("short") or preset.get("label") or provider), current_language())
    ready = bool(read_asr_api_key(provider, str(models.get("qwen_asr_api_url", "") or ""))[0])
    short_model = model_id.rsplit("/", 1)[-1]
    text = f"{label} · {short_model}" if short_model else label
    return (text[:30] + "…") if len(text) > 32 else text, ready
