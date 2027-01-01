"""Shared pipeline limits and cache versions. No settings or stage initialization."""

import re

PIPELINE_BUILD_ID = "2026.08.10-v7.18-asr-result-schema-v2"
STARTUP_SELF_TEST_ID = "startup-self-test-v6.9"

AUDIO_SAMPLE_RATE = 16000

# 纯音频无法得知剪辑时间轴帧率，用 60 fps 作为兜底；直接选视频时自动探测。
TIMELINE_FPS = 60.0

FIRERED_CHUNK_SECONDS = 38.0

FIRERED_CHUNK_STEP_SECONDS = 36.0

FIRERED_NORMAL_TOKEN_SECONDS = 0.80

FIRERED_LONG_TOKEN_TAIL_SECONDS = 0.24

FIRERED_TEXT_ALIGNMENT_PAD_SECONDS = 0.35

# FireRed 的病态长 token 只可作为邻近文字证据；有效字头已经落到 MOSS
# 段外时不能再把该 token 的尾点夹回段尾，否则会制造 0.4-2 秒假尾巴。
FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS = 0.08

QWEN_ASR_CHUNK_SECONDS = 25.0

# 三十六轮：API 主力转写的切块上限。MAI-Transcribe-2 等转写 API 的
# segment 粒度是"大停顿"级（连续语流整段共享一个时间戳），块越短，
# 无字级时间戳时匀速兜底的误差上界越小；短上下文也显著改善数字串烧
# 等文本质量（"120130140" 用户实录）。本地模型保持 25s 不变。
QWEN_ASR_API_CHUNK_SECONDS = 10.0

QWEN_ASR_AUDIO_PAD_SECONDS = 0.20

QWEN_ASR_MAX_NEW_TOKENS = 160

QWEN_ASR_TEXT_ALIGNMENT_PAD_SECONDS = 0.50

QWEN_ASR_ALTERNATE_MIN_SIMILARITY = 0.38

# 这是内容类型提示，不是热词表，也不会触发本地强制替换。
CONTENT_DOMAIN_HINT = (
    "中文二次元游戏/二游实况与展会视频，可能出现游戏名、角色名、技能、机制、"
    "地图、厂商、展台以及玩家口头梗。陌生词可能是专名，不要擅自普通词化。"
)

# 仅删除独立感叹词，不能截掉正常词语或覆盖识别证据。
SUBTITLE_SUPPRESSED_PHRASES = (
    "我操", "卧槽", "我艹", "卧艹", "我草", "卧草", "窝草", "沃草", "握草",
)

SUBTITLE_INTERJECTION = re.compile(
    r"(?<!\w)(?:" + "|".join(map(re.escape, SUBTITLE_SUPPRESSED_PHRASES)) +
    r")(?!\s+[作控心纵縱练練持办辦劳勞盘盤拟擬稿率绳繩药藥])"
    r"(?=$|\W|这也|這也|这怎|這怎|怎么|怎麼|居然|竟然|太[厉厲强強猛离離好快难難]|好[厉厲强強猛快难難]|不会吧|不會吧)[，,]?"
)

HARD_GAP_SECONDS = 1.2

INTERNAL_HARD_GAP_SECONDS = 3.0

# 约 0.8 秒已经是剪辑上清晰可感知的停顿。只要边界不落在词中、也不是
# 明显未完成成分，就保留 MOSS 的原始段界，避免把停顿后的两字回应重新吞回前句。
PROTECTED_SOURCE_GAP_SECONDS = 0.75

TWO_CHARACTER_MERGE_MAX_GAP_SECONDS = 0.75

PROTECTED_SOURCE_SHORT_CHARS = 3

# 单字语气词只在近乎连读时并入相邻字幕；更远的语气词由成片规则省略，
# 不能为了消灭单字轨而让上一句横跨整段空白。
SINGLE_CHARACTER_MERGE_MAX_GAP_SECONDS = 0.35

MAX_SUBTITLE_SECONDS = 5.0

# 人工样本的自然中位数约 10 字。长度只用于舒适度排序，不能为了凑 8 字
# 把“终末地的单肩包”“捶背的毛绒锤”或完整主谓宾机械腰斩。
PREFERRED_MAX_SUBTITLE_CHARS = 10

MAX_SUBTITLE_CHARS = 16

# 人工修订样本最长 14-15 字；最终成片不再为“完整短语”放宽到 17-20 字。
# 达到 16 字附近且包含两个语义动作时，应优先在自然气口拆分。
COMPLETE_PHRASE_SOFT_MAX_CHARS = 16

MAX_RAW_SEGMENT_CHARS = 24

REAL_PAUSE_HINT_SECONDS = 0.18

# 只修正“字幕句首明确落在 VAD 静音区”的保守场景。小于 180ms 可能只是
# 起音检测误差，大于 650ms 更可能是漏句或说话人归属问题，只提示复核。
VAD_ONSET_SNAP_MIN_LEAD_SECONDS = 0.18

VAD_ONSET_SNAP_MAX_LEAD_SECONDS = 0.65

VAD_ONSET_CONTAINMENT_PAD_SECONDS = 0.03

MIN_SUBTITLE_SECONDS = 0.35

PHONETIC_MAX_DISTANCE = 0.70

# 人声起音只用来修正相邻字幕交界，不参与文字识别。
BOUNDARY_VAD_THRESHOLD = 0.50

BOUNDARY_VAD_MIN_SPEECH_MS = 80

BOUNDARY_VAD_MIN_SILENCE_MS = 160

BOUNDARY_VAD_MIN_GAP_SECONDS = 0.15

BOUNDARY_VAD_LOOKBACK_SECONDS = 0.30

BOUNDARY_VAD_SHORT_GAP_ONSET_LEAD_SECONDS = 0.07

MAX_CUE_HOLD_GAP_SECONDS = 0.20

MAX_HELD_SUBTITLE_SECONDS = 4.00

# 与下一条之间有足够空白的独立字幕，在识别尾音后多保留 200ms，避免突兀消失。
from twobyteasr.subtitle_rules.display_continuity import MICRO_GAP_MS, MAX_GAP_MS
ISOLATED_CUE_TAIL_SECONDS = 0.2

# 默认尾帧仍只增加 200ms；如果所有轨道在相邻字幕间仍剩不足 500ms 的空白，
# 再让当前可见字幕保持到下一条开始，避免剪映画面出现短促闪轴。
SHORT_DISPLAY_GAP_BRIDGE_SECONDS = MAX_GAP_MS / 1000

EDITORIAL_OMITTABLE_SINGLE_CHARACTERS = frozenset(
    (
        "嗯", "啊", "哦", "呃", "哎", "诶", "唉", "呀", "哈",
        "喔", "恩", "噢", "唔", "欸", "吶", "呵", "嘿", "嘻", "哼", "欸",
    )
)

INTERNAL_BOUNDARY_MAX_SHIFT_SECONDS = 0.45

INTERNAL_BOUNDARY_MIN_VAD_SILENCE_RATIO = 0.45

# FireRed is allowed to correct the position of characters inside a MOSS segment,
# but must not pull an entire segment far outside MOSS's speaker boundary.
FIRERED_TIMELINE_MAX_START_SHIFT_SECONDS = 0.45

FIRERED_TIMELINE_MAX_END_SHIFT_SECONDS = 0.65

CACHE_SCHEMA_VERSION = 3

CACHE_MAX_AGE_DAYS = 14

CACHE_STAGE_VERSIONS = {
    "audio": 1,
    "qwen": 4,
    "firered": 6,
    "polished": 28,
    "grouped": 55,
    "grouped_local": 1,
    # 2026-11-22: AI pause spaces inside Chinese source sentences, before grouping.
    "pause_marks": 1,
    "moss": 6,
    "firered_vad": 1,
    "lightweight_vad": 1,
    # Every non-MOSS primary backend shares this cache schema.  The concrete
    # backend and its speech regions are already included in extra_signature.
    "primary_backend": 1,
    # 11: 主稿入口新增同说话人部分覆盖去重（2026-09-03 重复段/0.35s 阶梯串修复）。
    # 12: 部分词没有时间的一行，保留其余词的实测时间，不再整行平均分配（2026-12-31 字幕压在静音上）。
    "firered_primary": 12,
    "firered_llm": 2,
    "final_timing": 11,
}

# API 阶段只依赖各自逻辑版本，不再散列整个 6800 行模块。以后修改时间轴、
# 输出或日志不会无故让全文校对和全文断句缓存失效。
POLISH_LOGIC_VERSION = "polish-v33-second-opinion-term-edits"
GROUP_LOGIC_VERSION = "group-v68-japanese-ai-provenance-retention"
# v11: Japanese short lines join (10-18); v12: lines of one Japanese sentence join within two lines (10-21).
TIMING_LOGIC_VERSION = "timing-v27-owned-word-clocks-mixed-reading"

# 复核清单只打印在运行窗口，不增加第三个输出文件。
REVIEW_MAX_ITEMS = 24

REVIEW_LOW_CONFIDENCE = 0.45

REVIEW_FAST_CHARS_PER_SECOND = 9.0

REVIEW_TIMING_DIFFERENCE_SECONDS = 0.30

TARGET_RAW_SEGMENT_CHARS = 8

MIN_BALANCED_SEGMENT_CHARS = 4

API_BATCH_MAX_CHARS = 5000

API_BATCH_MAX_CUES = 20

# 字幕校对比全文断句包含更多文字修改与安全审计，单个大批次容易成为
# 云端长尾。32 条左右的短素材拆成 3 个批次，可让现有 3 路并发真正生效；
# 断句仍保留 20 条上限，避免无意义地增加云端请求数。
POLISH_BATCH_MAX_CUES = 16

# One initial request plus one targeted retry for malformed/empty structured output.
API_RETRIES = 2

# 全文断句只提供边界建议，失败时已有逐字守恒的本地分段兜底。云端模型在
# temperature=0 下重复提交同一批次通常仍会撞上相同安全护栏，过去最多
# 白等 90 秒；一次未通过即本地回退，不影响已完成的校对正文。
GROUPING_API_RETRIES = 2

# CLI 账号会话传输（grok_cli 等）的单批延迟与 polish 同级：2026-09-03 实测
# 同传输的 polish 批次最长 136s 仍成功，而断句 45s 上限把正常长尾判成超时，
# 3 次即连锁熔断（当单 9/13 批次回退）。与 API_TIMEOUT_SECONDS 对齐。
GROUPING_API_TIMEOUT_SECONDS = 120

# 断句批次独立上限：indexed_content 会把每个字编号后随请求发送，5000 字
# 批次的 CLI 载荷与响应时长都是超时主因。1800 字/10 条让单批回到 20~40s
# 区间，配合云端并发总墙钟时间不升反降。
GROUP_API_BATCH_MAX_CHARS = 1800

GROUP_API_BATCH_MAX_CUES = 10

# 词中切点“挪字修复”（不合并两条）允许跨过的最大间隙：换气级。跨长静音
# 或说话人重叠锁定段不挪，防止破坏时间冻结契约。
MID_WORD_MOVE_MAX_GAP_SECONDS = 2.0

# 本地回退（云端断句不可用/关闭）时保留 MOSS 原句的舒适长度上限：
# 13-16 字的段走词感知 DP 重切到 ~8-12 字，避免单行放不下被播放器折行。
# 云端模型自己返回的 13-16 字完整成分不受此限制（语义优先）。
FALLBACK_COMFORT_MAX_CHARS = 12

# normalize 推挤同说话人碰撞时，单条字幕的最短可读时长按字数放宽：
# 8 字条不再被压到 0.35s（0.35s 阶梯串 = 23~43 字/秒闪现的根因兜底）。
NORMALIZE_MAX_CHARS_PER_SECOND = 12.0

# 首轮云端模型已收到全文、气口和强制边界，随后还有完整的本地词法/语义护栏。
# 再请求一次云端校验会把每个断句批次的延迟近乎翻倍，且仍需本地裁决；
# 默认关闭，保留函数供诊断或未来配置化使用。
SECOND_PASS_GROUP_VALIDATION = False

API_TIMEOUT_SECONDS = 120

LEGITIMATE_REPEATED_VOCALS = set("哈啊嗯哦嘿呵呜啦哎呀")
