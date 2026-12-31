"""Which models go together, per spoken language (2026-12-11): what 兔白 recommends.

User (2026-12-11): 「讓兔白多建議些轉寫配合吧，比如主力轉寫建議用MOSS MAI2.5或Qwen3.1audio
字幕時間戳則根據語言有很多搭配等」. The 主力转写 she names first are the user's three; the
字幕时间轴 for each language follows what a run really uses (``recognition_choices
.language_timeline``; ``tests/test_bunny_pairings_20261211.py`` compares them).

2026-12-20: the order and the reasons are the user's own answers, the same as the recommended sets of
the home page (``recognition/recognition_plans.py``); here stand a few more to try. 2027-01-01 (user):
Qwen Audio 4 is recommended in the place of 3.1, which stays as the cheap one for long recordings.

One table feeds her knowledge entries (``bunny_troubleshoot``) and the lookup ``pairings``
(``advice``), which adds what this computer can run, what is downloaded and which services have a
key. It reads only: nothing is switched, downloaded or sent, and a key is never quoted. No Qt at import time.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..recognition.recognition_plans import CLOUD_MODELS


@dataclass(frozen=True)
class Model:
    name: str
    about: str
    files: tuple[str, ...] = ()      # local model keys, all needed
    services: tuple[str, ...] = ()   # cloud services that run it, any one with a key
    model_id: str = ''


@dataclass(frozen=True)
class Combo:
    primary: str
    timeline: str
    why: str


PRIMARIES = {
    'moss': Model('MOSS（本机）', '多人直播和长录像首选：能分说话人，音频不离开电脑；要 NVIDIA 显卡', files=('moss',)),
    'mai': Model('MAI 2.5（云端）', '多语言都行，又快，自带逐字时间和说话人；不用显卡，'
                 '要 OpenRouter、Azure Speech 或 Vercel 其中一家的 Key',
                 services=CLOUD_MODELS['mai'].providers, model_id=CLOUD_MODELS['mai'].model_id),
    'qwen_audio_4': Model('Qwen Audio 4（云端）', '分得清谁在说话，中文和方言都行，还能带热词；一小时约 0.72 元，不用显卡，'
                          '要千问AI平台、Qwen Cloud 或阿里云百炼其中一家的 Key',
                          services=CLOUD_MODELS['qwen_audio_4'].providers, model_id=CLOUD_MODELS['qwen_audio_4'].model_id),
    'qwen_audio': Model('Qwen-Audio 3.1（云端）', '最省钱，一小时约 0.1 元，适合很长的录音，还能带热词；不用显卡，'
                        '要阿里云百炼或 Qwen 官方 API 的 Key（录音文件识别里选 Qwen-Audio-3.1）',
                        services=CLOUD_MODELS['qwen_audio'].providers, model_id=CLOUD_MODELS['qwen_audio'].model_id),
    'haas_ja': Model('Haas-ja-v1.0（本机）', '只听日语，自带词级时间，没有 NVIDIA 显卡也能用 CPU 跑', files=('haas_ja_q8_0',)),
    'cohere_transcribe': Model('Cohere Transcribe 2（本机）', '只用于日语，自带字词时间，不分说话人',
                               files=('cohere_transcribe',)),
}
TIMELINES = {
    'local': Model('FireRedASR2-AED', '中文和方言的逐字时间；要 NVIDIA 显卡', files=('firered_aed',)),
    'qwen_aligner': Model('Qwen3 对齐 · Ultra', '按最终字幕的文字重新量时间，中文、日语、英语、韩语和欧洲语言都行；'
                          '没有 NVIDIA 显卡就用 CPU，慢一点', files=('qwen_ultra_aligner',)),
    'paraformer': Model('Paraformer', '中文快速时间轴', files=('paraformer',)),
    'cohere_aligner': Model('Cohere Transcribe 2 对齐', '只用于日语', files=('cohere_transcribe',)),
    'haas_native': Model('Haas-ja-v1.0 原生时间', '只能配 Haas-ja-v1.0 主力，不用再跑一个时间轴模型'),
}
# On an Apple Silicon Mac the aligner is the MLX one (Ultra has not been accepted there).
MAC_ALIGNER = Model('Qwen3 对齐（MLX）', 'Apple 芯片 Mac 用的对齐模型', files=('mlx_qwen_aligner',))

GROUP_LABELS = {'zh': '中文', 'ja': '日语', 'other': '英语、韩语和欧洲语言'}
COMBOS = {
    'zh': (
        Combo('moss', 'local', '有 NVIDIA 显卡先试这组：分得清谁在说话，中文有逐字时间，全在本机'),
        Combo('qwen_audio_4', 'qwen_aligner', '没有显卡时用；分得清谁在说话，专有名词多可以带热词'),
        Combo('mai', 'qwen_aligner', '没有显卡又想快一点'),
        Combo('qwen_audio_4', 'local', '粤语和方言用这组：云端出字，FireRed 听方言最准'),
        Combo('qwen_audio', 'qwen_aligner', '录音很长又想省钱时用'),
        Combo('mai', 'local', '云端出字和说话人，本机的 FireRed 补听漏掉的人声'),
        Combo('moss', 'paraformer', '想让时间轴跑快一点'),
    ),
    'ja': (
        Combo('moss', 'qwen_aligner', '多人对话、动画、影视先试这组，全在本机'),
        Combo('mai', 'qwen_aligner', '没有 NVIDIA 显卡也行，转得也快'),
        Combo('qwen_audio_4', 'qwen_aligner', '专有名词多时用，可以带热词；想省钱就换 Qwen-Audio 3.1'),
        Combo('cohere_transcribe', 'qwen_aligner', '只有一个人说话或唱歌时用，全在本机；唱歌很难认，要多检查'),
        Combo('haas_ja', 'haas_native', '纯日语、不想上传，又没有 NVIDIA 显卡；不分说话人'),
        Combo('cohere_transcribe', 'cohere_aligner', '只有一个人说话、想少下载一个模型时用；不分说话人'),
    ),
    'other': (
        Combo('mai', 'qwen_aligner', '支持的语言最多，几种语言夹着说也行，不用显卡'),
        Combo('moss', 'qwen_aligner', '有 NVIDIA 显卡、多人对话、不想上传'),
        Combo('qwen_audio_4', 'qwen_aligner', '专有名词多时用，可以带热词；想省钱就换 Qwen-Audio 3.1'),
    ),
}
PRIMARY_NAMES = 'MOSS、MAI 2.5 或 Qwen Audio 4'
# These two take the language chosen on the home page; MOSS, local or cloud, decides by itself.
LANGUAGE_PRIMARIES = 'MAI 2.5 或 Qwen Audio 4'


def group(language: str) -> str:
    language = str(language or '').split('-')[0]
    return language if language in ('zh', 'ja') else 'other'


def combos(language: str) -> tuple[Combo, ...]:
    return COMBOS[group(language)]


def combo_lines(key: str) -> list[str]:
    """The pairs of one language group, for her knowledge entries."""
    return [f'{number}. {PRIMARIES[row.primary].name} + {TIMELINES[row.timeline].name}：{row.why}。'
            for number, row in enumerate(COMBOS[key], 1)]


def plan_lines() -> list[str]:
    """The recommended sets of the home page, for her knowledge entries."""
    from ..recognition.recognition_plans import plan_options
    from .pairing_sets import ROLES, ModelSet, name_of
    needs = {('gpu',): '，要 NVIDIA 显卡', ('key',): '，要 API Key', ('key', 'gpu'): '，要 API Key 和 NVIDIA 显卡'}
    lines = ['「推荐搭配」按素材点一套就好，一次换好主力转写、字幕时间轴和文字复核三个模型：']
    for plan in plan_options():
        models = ModelSet.of_plan(plan)
        names = ' + '.join(name_of(role, models.value(role), models) for role in ROLES)
        lines.append(f'· {plan.label}：{names}{needs.get(plan.needs, "")}。{plan.description}。')
    return lines


_SAID = (('zh', '中文', r'中文|普通话|国语|汉语|方言'), ('ja', '日语', r'日语|日文|日本|日配'),
         ('en', '英语', r'英语|英文'), ('ko', '韩语', r'韩语|韩文|韩国'), ('fr', '法语', '法语'), ('de', '德语', '德语'),
         ('es', '西班牙语', '西班牙语|西语'), ('pt', '葡萄牙语', '葡萄牙语|葡语'), ('it', '意大利语', '意大利语|意语'),
         ('ru', '俄语', '俄语|俄文'))


def spoken(question: str, settings: dict | None = None) -> tuple[str, str]:
    """(code, name) of the language the question names, else the home page's, else ('auto', '')."""
    import re
    from ..recognition.recognition_choices import spoken_language
    from .bunny_lore import to_hans
    text = to_hans(question)
    for code, name, words in _SAID:
        if re.search(words, text):
            return code, name
    chosen = str(spoken_language(settings)).split('-')[0]
    return next(((code, name) for code, name, _words in _SAID if code == chosen), ('auto', ''))


def short_answer(question: str, settings: dict | None = None, host=None) -> tuple[list[str], list[str]]:
    """(what she says, the card's rows) without a text AI. Quick: nothing on disk is scanned, so it
    says what this computer cannot run but not what is downloaded."""
    import platform
    import shutil
    import sys
    from ..recognition.recognition_choices import HostProfile, unavailable_on_host
    host = host or HostProfile(sys.platform, platform.machine().lower(), bool(shutil.which('nvidia-smi')),
                               False, False, False)
    timelines = dict(TIMELINES, **({'qwen_aligner': MAC_ALIGNER} if host.system == 'darwin' else {}))

    def blocked(row: Combo) -> str:
        backend = 'mlx_qwen_aligner' if timelines[row.timeline] is MAC_ALIGNER else row.timeline
        first = '' if PRIMARIES[row.primary].services else _cannot_run('primary', row.primary, host, unavailable_on_host)
        return first or _cannot_run('timeline', backend, host, unavailable_on_host)

    def pair(row: Combo) -> str:
        return f'{PRIMARIES[row.primary].name} + {timelines[row.timeline].name}'

    def ranked(key: str) -> list[Combo]:
        return sorted(COMBOS[key], key=lambda row: bool(blocked(row)))

    code, name = spoken(question, settings)
    if code == 'auto':
        rows = [f'· {GROUP_LABELS[key]}：{pair(row)}——{row.why}' for key in COMBOS for row in ranked(key)[:2]]
        return [f'主力转写先推荐 **{PRIMARY_NAMES}**～', '「字幕时间轴」要看视频里说什么话，兔白列在下面啦。'], rows
    order = ranked(group(code))
    rows = [f'{number}. {pair(row)}：{row.why}' + (f'（这台电脑不能用：{blocked(row)}）' if blocked(row) else '')
            for number, row in enumerate(order, 1)]
    return [f'{name}视频，兔白先推荐 **{pair(order[0])}**～', '别的搭配在下面，哪组最合适，拿几分钟的片段比一比就知道。'], rows


def _cannot_run(role: str, backend: str, host, unavailable_on_host) -> str:
    if backend in ('haas_ja', 'haas_native') and host.system != 'win32':
        return '目前只能在 Windows 上运行'                 # its CrispASR runtime is a Windows program
    return unavailable_on_host(role, backend, host)


def saved_key(service: str, models: dict) -> bool:
    """Is a key saved for this cloud service? Keys are kept per service and address, so the service
    in use is looked up at its saved address and the others at their preset one (as the workshop does)."""
    from ..providers.llm_config import read_asr_api_key
    from .ui import ASR_API_PRESETS
    url = (models.get('qwen_asr_api_url') if models.get('qwen_asr_api_provider') == service
           else ASR_API_PRESETS.get(service, {}).get('url'))
    try:
        return bool(read_asr_api_key(service, str(url or ''))[0])
    except Exception:  # noqa: BLE001 - an unreadable store counts as "no key"
        return False


def advice(settings: dict | None = None, *, host=None, installed=None, has_key=None) -> str:
    """The recommended models with their state on this computer, then the pairs, ready ones first."""
    from ..recognition.recognition_choices import host_profile, spoken_language, unavailable_on_host
    host = host or host_profile()
    if installed is None:
        from ..local_models.model_registry import scan_model_registry
        installed = scan_model_registry().installed_keys()
    models = (settings or {}).get('models') or {}
    has_key = has_key or (lambda service: saved_key(service, models))
    mac = host.system == 'darwin'
    timelines = dict(TIMELINES, **({'qwen_aligner': MAC_ALIGNER} if mac else {}))

    def state(role: str, key: str, model: Model) -> tuple[int, str]:
        """(0 ready / 1 something to get first / 2 not on this computer, in words)."""
        if model.services:
            return (0, '已填 Key') if any(has_key(service) for service in model.services) else (1, '没找到填好的 Key')
        backend = 'mlx_qwen_aligner' if model is MAC_ALIGNER else key
        reason = _cannot_run(role, backend, host, unavailable_on_host)
        if reason:
            return 2, f'这台电脑不能用（{reason}）'
        if key == 'haas_ja':                       # any of its sizes will do
            return (0, '已下载') if any(str(item).startswith('haas_ja') for item in installed) else (1, '还没下载')
        if not model.files:
            return 0, '跟着主力一起出来'
        return (0, '已下载') if set(model.files) <= set(installed) else (1, '还没下载')

    primary = {key: state('primary', key, model) for key, model in PRIMARIES.items()}
    timeline = {key: state('timeline', key, model) for key, model in timelines.items()}
    chosen = spoken_language(settings)
    groups = list(COMBOS) if chosen == 'auto' else [group(chosen)]
    from .bunny_actions import LANGUAGES
    label = {'zh': '中文'}.get(chosen, LANGUAGES.get(chosen, chosen))
    shown_primary = [key for key in PRIMARIES if any(row.primary == key for name in groups for row in COMBOS[name])]
    shown_timeline = [key for key in timelines if any(row.timeline == key for name in groups for row in COMBOS[name])]
    lines = [f'首页选的视频里说的话：{label}', f'主力转写（先推荐 {PRIMARY_NAMES}）：']
    lines += [f'· {PRIMARIES[key].name}：{primary[key][1]}。{PRIMARIES[key].about}' for key in shown_primary]
    if primary['moss'][0] == 2:
        lines.append('· 想用 MOSS 又不能在本机跑：可以选云端的 MOSS Pro（'
                     + ('已填 Key' if has_key('mosi_moss_pro') else '没找到填好的 Key') + '；只有句段时间，不能指定语言）')
    lines.append('字幕时间轴（只能选本机模型）：')
    lines += [f'· {timelines[key].name}：{timeline[key][1]}。{timelines[key].about}' for key in shown_timeline]
    for name in groups:
        lines.append(f'搭配（{GROUP_LABELS[name]}，能用的排在前面）：')
        ranked = sorted(COMBOS[name], key=lambda row: max(primary[row.primary][0], timeline[row.timeline][0]))
        for number, row in enumerate(ranked, 1):
            wait = [f'{model.name}{words}' for model, (level, words) in
                    ((PRIMARIES[row.primary], primary[row.primary]), (timelines[row.timeline], timeline[row.timeline]))
                    if level]
            lines.append(f'{number}. {PRIMARIES[row.primary].name} + {timelines[row.timeline].name}：{row.why}'
                         f'（{"；".join(wait) or "都准备好了"}）')
    lines.append('换模型：首页点「主力转写」「字幕时间轴」两张卡片；下载和填 Key 在「模型工坊」。只影响下一次识别，'
                 '拿不准时先用几分钟的片段比一比。')
    return '\n'.join(lines)


__all__ = ['COMBOS', 'Combo', 'GROUP_LABELS', 'LANGUAGE_PRIMARIES', 'PRIMARIES', 'PRIMARY_NAMES', 'TIMELINES',
           'advice', 'combo_lines', 'combos', 'group', 'plan_lines', 'saved_key', 'short_answer', 'spoken']
