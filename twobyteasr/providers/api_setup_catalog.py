"""What each cloud provider needs, in the form the setup dialog shows (2026-10-13).

The step-by-step text of every guide lives in ``docs/api-setup/<file>`` (one
source for the repository docs and the in-app guide). This module holds the
structured parts: what the service does in 兔白, official links with the date
they were last checked, the fields to fill, capability limits and cost basis.
Links that need a login to verify are marked ``needs_login``; their exact
console layout is not described anywhere in the app.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

CHECKED = '2026-10-14'
MAI_CHECKED = '2026-12-04'


@dataclass(frozen=True)
class Link:
    label: str
    url: str
    checked: str = CHECKED
    needs_login: bool = False


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    help: str
    example: str = ''
    secret: bool = False
    required: bool = True
    prefilled: str = ''
    advanced: bool = False
    choices: tuple = ()       # ((value, label), ...): shown as a choice instead of a text box
    show_when: tuple = ()     # (field_key, value): only shown and used when that field has that value
    hint: str = ''            # one short line under the field; ``help`` is the full text (tooltip)

    @property
    def short_help(self) -> str:
        return self.hint or self.help


@dataclass(frozen=True)
class ModelChoice:
    model: str
    label: str
    summary: str
    speakers: bool
    timestamps: str          # 'word' | 'segment'
    hotwords: bool


@dataclass(frozen=True)
class Shot:
    """A screenshot of the official site (``assets/api-setup/<file>``), 2026-10-18.

    ``ring`` is the button to press as (x, y, width, height) fractions of the
    picture; the dialog draws it in the theme's accent, so one picture serves
    every theme. Pages change: ``source`` and ``captured`` say what was shot
    and when (scripts/capture_api_setup_shots.mjs takes the public ones again).
    """
    file: str
    ring: tuple
    source: str
    captured: str

    def path(self, root=None) -> Path:
        from ..runtime_paths import detect_install_root
        base = Path(root) if root is not None else detect_install_root()
        return base / 'assets' / 'api-setup' / self.file


@dataclass(frozen=True)
class StepText:
    """What one step of a provider's walkthrough says (overrides the defaults).

    ``lines`` are broken by hand at natural pauses, one short phrase each, and
    translated one by one: wrapping a long sentence in a narrow column broke
    it in odd places (user, 2026-10-18).
    """
    role: str                  # account | topup | key | storage
    title: str = ''
    label: str = ''            # the word under its progress segment
    lines: tuple = ()
    note: str = ''
    note_kind: str = ''        # 'free' | 'warn' | ''
    action: str = ''
    shot: Shot | None = None


@dataclass(frozen=True)
class WalkStep:
    role: str                  # account | topup | key | storage | paste | fill
    label: str
    title: str
    lines: tuple = ()
    note: str = ''
    note_kind: str = ''
    url: str = ''
    action: str = ''
    shot: Shot | None = None


@dataclass(frozen=True)
class ProviderGuide:
    key: str
    kind: str                # 'asr' or 'text'
    title: str
    role: str
    guide_file: str
    links: tuple = ()
    fields: tuple = ()
    models: tuple = ()
    uploads: str = ''
    cost: str = ''
    needs_storage: bool = False      # can use the user's own OSS (see uses_own_storage)
    status_note: str = ''
    advanced_only: bool = False
    account_note: str = ''           # which account/key this entry needs and what it cannot share
    # 2026-10-18 walkthrough: a short name and where it lives, honest facts in
    # a few words (about how long, what it costs first), a tag for the
    # provider menu, and per-step texts. ``free_trial``: no top-up step, the
    # service gives free credit to try with first.
    short_title: str = ''
    site: str = ''
    minutes: int = 0
    money: str = ''
    tag: str = ''
    free_trial: bool = False
    after_note: str = ''
    walk: tuple = ()
    # 2026-10-25: 'cn' / 'intl' for the entry offered on two official sites
    # (千问AI平台 / Qwen Cloud); the setup dialog switches between them.
    site_variant: str = ''
    visual_models: tuple = ()
    # 2026-12-04: one of the three MAI-Transcribe channels (OpenRouter, Azure
    # Speech, Vercel AI Gateway); the setup dialog switches between them.
    mai_channel: bool = False
    # 2026-12-31: why to think twice before applying here; a red frame above every step.
    caution: str = ''

    @property
    def name(self) -> str:
        return self.short_title or self.title

    def guide_path(self, root=None) -> Path:
        from ..runtime_paths import detect_install_root
        base = Path(root) if root is not None else detect_install_root()
        return base / 'docs' / 'api-setup' / self.guide_file

    def guide_text(self, root=None, language: str | None = None) -> str:
        path = self.guide_path(root)
        if language is None:
            try:
                from ..i18n import current_language
                language = current_language()
            except Exception:
                language = 'zh'
        if language == 'zh-Hant':
            # Generated by scripts/make_zh_hant.py (2026-10-14).
            hant = path.with_name(path.name.replace('.zh-CN.md', '.zh-Hant.md'))
            if hant.is_file():
                path = hant
        try:
            return path.read_text(encoding='utf-8')
        except OSError:
            return f'（找不到教程文件 docs/api-setup/{self.guide_file}；请在文档目录里查看。）'


from .mai_transcribe import AZURE_REGIONS as MAI_AZURE_REGIONS  # noqa: E402

_KEY_HELP = '只填你自己账户里创建的 Key。兔白把它加密保存在本机，不写进工程、日志或导出文件。'

# How 录音文件识别 audio reaches the provider (settings ``models.filetrans_upload``).
#
# 2026-10-28 (ADR 2026-10-28-filetrans-temporary-space-by-default, revises
# decisions 1-2 of ADR 0112; the user's call):
# the provider's own temporary space is the default, so the guide needs one key
# and no OSS. Its official limits stay in plain words beside the choice
# (objects expire after 48 hours; the upload-credential API is capped at
# 100 QPS and the docs advise against it for production and high concurrency;
# a desktop app uploads one file per task). The user's own private OSS bucket
# stays an explicit choice, and a setup that already has one (bucket and
# AccessKey) keeps using it. A bucket saved without its AccessKey still stops
# the run before anything is uploaded: that user meant to use OSS.
UPLOAD_PROVIDER = 'provider_temporary'
UPLOAD_OWN_OSS = 'own_oss'
UPLOAD_MISSING = 'missing'
UPLOAD_CHOICES = ((UPLOAD_PROVIDER, '服务商临时空间（默认，不用建 OSS）'),
                  (UPLOAD_OWN_OSS, '我自己的阿里云 OSS 私有存储'))
_OWN_OSS = ('filetrans_upload', UPLOAD_OWN_OSS)
TEMPORARY_UPLOAD_SOURCE = 'https://help.aliyun.com/zh/model-studio/get-temporary-file-url'
TEMPORARY_UPLOAD_NOTE = ('音频先传到服务商自己的临时空间，48 小时后由服务商自动删除。官方说明临时空间不适合生产环境和'
                         '高并发（上传凭证接口限 100 次/秒）；经常大量识别、或想自己保管音频，可以改选自己的 OSS。')
OWN_OSS_STEP_LINK = '还没建 OSS？看“建 OSS”这一步'
MISSING_UPLOAD_MESSAGE = ('OSS 设置不完整：填了 Bucket，但没有保存 AccessKey，录音文件识别没法把音频交给服务商。'
                          '请在“申请与设置 API”补全 AccessKey，或把“音频交给服务商的方式”改成“服务商临时空间”（不用 OSS）。')
_UPLOAD_HINT = '默认不用建 OSS；改选自己的 OSS 时多一步。'
_UPLOAD_HELP = ('录音文件识别不收本地文件，只收服务商能读到的音频地址。默认用服务商临时空间：' + TEMPORARY_UPLOAD_NOTE
                + '选自己的 OSS 私有存储时，兔白上传本次音频、生成限时签名链接交给服务商读取，取得结果后删除'
                  '（要先建私有 Bucket 和只授权它的 AccessKey）。')


def _oss_fields(region_example: str, *, international: bool = False) -> tuple:
    console = '阿里云国际站 OSS 控制台' if international else 'OSS 控制台'
    return (
        Field('oss_region', 'OSS 地域', f'创建 Bucket 时选的地域，例如 {region_example}。在 {console}的 Bucket 概览页可以看到。',
              region_example, show_when=_OWN_OSS, hint='创建 Bucket 时选的地域。'),
        Field('oss_bucket', 'OSS Bucket 名称', '你新建的私有 Bucket 名称（读写权限保持“私有”，不要改成公共读）。', '2byte-asr-temp',
              show_when=_OWN_OSS, hint='私有 Bucket 的名称（保持私有，不要设成公共读）。'),
        Field('oss_prefix', '临时目录', '已预填。只用于存放待识别的临时音频，识别完成后自动删除。', 'asr-temp/',
              prefilled='asr-temp/', advanced=True, show_when=_OWN_OSS, hint='已预填，一般不用改。'),
        Field('oss_access_key_id', 'AccessKey ID', '在 RAM 访问控制里为一个只授权这个 Bucket 临时目录的子用户创建；'
              '不要用主账号 AccessKey。API Key 不能代替它。', 'LTAI…', secret=True, show_when=_OWN_OSS,
              hint='只授权这个 Bucket 的 RAM 子用户的 AccessKey（不要用主账号）。'),
        Field('oss_access_key_secret', 'AccessKey Secret', '与 AccessKey ID 同时生成，只显示一次。', '', secret=True,
              show_when=_OWN_OSS, hint='与 AccessKey ID 一起生成，只显示一次。'))

# 百炼's API Key page (北京), shared by 录音文件识别 and 文字 AI; captured signed in, keys and the
# workspace address blocked out (2026-10-18).
BAILIAN_KEY_SHOT = Shot('bailian-api-keys.jpg', (0.840, 0.386, 0.130, 0.068),
                        'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key', '2026-10-18')
BAILIAN_ACCOUNT = StepText('account', lines=('用手机号注册阿里云账号，', '已有账号点“前往登录”。'),
                           shot=Shot('bailian-1-register.jpg', (0.418, 0.311, 0.513, 0.411),
                                     'https://account.aliyun.com/register/qr_register.htm', '2026-10-18'))

from .recording_catalog import SERVICES as RECORDING_SERVICES

def recording_fields(key, service):
    common = (Field('api_key', 'API Key', service.summary, 'API Key', secret=True),)
    if key == 'scribe_v3':
        return common + (
            Field('scribe_secondary', '辅助语言', '需指定主语言。用逗号分隔语种代码。', 'en,ja', required=False),
            Field('scribe_numbers', '数字格式', '指定服务商的数字格式。', required=False,
                  choices=(('', '服务商默认'), ('digits', '阿拉伯数字'), ('words', '拼写数字'))))
    context = Field(key + '_context', '识别上下文', '仅发送本栏文字。Seed 需选择中文。', required=False)
    if key == 'seed_standard':
        # 2026-12-31: an Access Token of the old console was pasted as an API Key and refused with HTTP 401.
        return (Field('api_key', 'API Key', '新版语音控制台（Speech Console）API Keys 页的 Key。不是 ModelArk 的 Key，也不是账号的 AccessKey。'
                      '用旧版控制台时填 Access Token，并在“更多设置”填 App ID。', 'API Key', secret=True,
                      hint='新版 Speech Console 的 API Key（不是 ModelArk 的 Key）。'),
                context,
                Field('seed_standard_app_id', 'App ID（仅旧版控制台）', '只有旧版语音控制台需要：填 App ID，并把 Access Token 填到 API Key 栏。'
                      '新版控制台的 API Key 请留空。', required=False, advanced=True, hint='用新版控制台的 API Key 时留空。'))
    return common + (context,)


RECORDING_CHECKED = '2026-12-31'
# Where to sign up, where the key is, and only then the interface pages: the first two steps of a guide open
# the first two. Until 2026-12-31 both opened the interface page.
RECORDING_LINKS = {
    'seed_standard': (
        Link('BytePlus 注册 / 登录', 'https://console.byteplus.com/auth/signup', RECORDING_CHECKED),
        Link('API Keys 页面（Speech Console）', 'https://console.byteplus.com/voice/new/setting/apikeys?projectName=default',
             RECORDING_CHECKED, needs_login=True),
        Link('开通服务与账单（Speech Console）', 'https://console.byteplus.com/voice/new/overview?projectName=default',
             RECORDING_CHECKED, needs_login=True),
        Link('旧版控制台（App ID 与 Access Token）', 'https://console.byteplus.com/voice/app', RECORDING_CHECKED, needs_login=True),
        Link('控制台操作说明', 'https://docs.byteplus.com/en/docs/byteplusvoice/Speech_Console_Guide', RECORDING_CHECKED),
        Link('接口文档', RECORDING_SERVICES['seed_standard'].docs, RECORDING_CHECKED)),
    'fun_flash': (
        Link('注册阿里云账号', 'https://account.aliyun.com/register/qr_register.htm', RECORDING_CHECKED),
        Link('百炼 API Key 页面（北京）', 'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key',
             RECORDING_CHECKED, needs_login=True),
        Link('接口文档', RECORDING_SERVICES['fun_flash'].docs, RECORDING_CHECKED)),
    'scribe_v3': (
        Link('ElevenLabs 注册 / 登录', 'https://elevenlabs.io/app/sign-up', RECORDING_CHECKED),
        Link('API Keys 页面', 'https://elevenlabs.io/app/developers/api-keys', RECORDING_CHECKED, needs_login=True),
        Link('接口文档', RECORDING_SERVICES['scribe_v3'].docs, RECORDING_CHECKED)),
}
RECORDING_WALK = {
    'seed_standard': (
        StepText('account', lines=('用邮箱注册 BytePlus 账号，', '已有账号直接登录。')),
        StepText('topup', title='开通语音服务', label='开通服务', lines=('先为账号绑定信用卡，', '再点“Service Activation”开通。'),
                 note='没开通服务时不能识别', note_kind='warn', action='打开语音控制台'),
        StepText('key', lines=('在 Speech Console 的 API Keys 页', '新建一把，复制完整的 Key。'),
                 note='不要用 ModelArk 的 Key', note_kind='warn')),
    'fun_flash': (BAILIAN_ACCOUNT, StepText('key', note='完整 Key 只显示这一次', note_kind='warn', shot=BAILIAN_KEY_SHOT)),
    'scribe_v3': (
        StepText('account', lines=('打开 ElevenLabs，', '注册一个账号并登录。')),
        StepText('key', lines=('在 API Keys 页新建一把，', '权限里打开 Speech to Text。'))),
}

ASR_GUIDES = (
    *(ProviderGuide(k, 'asr', v.title, v.summary, k + '.zh-CN.md',
                    fields=recording_fields(k, v),
                    models=(ModelChoice(v.model, v.title, v.summary, v.speakers, 'word', True),),
                    links=RECORDING_LINKS[k], short_title=v.title, site=v.title,
                    uploads=v.summary, cost=v.rate, money=v.rate,
                    minutes=5, tag='ASR', caution=v.caution,
                    walk=RECORDING_WALK[k])
      for k, v in RECORDING_SERVICES.items()),
    ProviderGuide(
        'qwen_audio_flash', 'asr', '阿里云百炼 · Qwen Audio Flash',
        '通过百炼 HTTP 接口把音频片段转成文字。',
        'qwen-audio-flash.zh-CN.md',
        links=(Link('开通百炼并创建 API Key', 'https://help.aliyun.com/zh/model-studio/get-api-key', '2026-11-28'),
               Link('Qwen Audio Flash 模型与计费', 'https://help.aliyun.com/zh/model-studio/qwen-audio-3-1-asr-flash', '2026-11-28'),
               Link('Qwen Audio ASR HTTP 接口', 'https://help.aliyun.com/en/model-studio/qwen-audio-asr-http-api', '2026-11-28')),
        fields=(Field('api_key', 'API Key', _KEY_HELP, secret=True),
                Field('url', '服务地址', '已预填百炼的北京地域 HTTP 接口。Key 与地址应属于同一地域。',
                      prefilled='https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation',
                      advanced=True)),
        uploads='将音频片段随 HTTPS 请求发送给百炼。',
        cost='以模型页和百炼账单为准。',
        short_title='百炼 Qwen Audio Flash', site='阿里云百炼',
        minutes=5, money='按用量计费', tag='短音频',
    ),
    ProviderGuide(
        'qwen_cloud_filetrans', 'asr', 'Qwen Cloud（Qwen 官方国际站）· 录音文件识别',
        '云端识别：文字与字/词级时间（Qwen-Audio-3.1 另有说话人），不需要显卡。'
        '音频默认交给服务商临时空间，不用建 OSS；也可以改用自己的 OSS（阿里云国际站）。',
        'qwen-cloud-filetrans.zh-CN.md',
        links=(Link('Qwen Cloud 控制台（注册 / 登录）', 'https://home.qwencloud.com/'),
               Link('API Key 页面', 'https://home.qwencloud.com/api-keys', needs_login=True),
               Link('账单：补全付款信息', 'https://home.qwencloud.com/billing/overview?target=payment', needs_login=True),
               Link('免费额度 / 仅用免费额度开关', 'https://home.qwencloud.com/benefits', needs_login=True),
               Link('获取 API Key（官方说明）', 'https://docs.qwencloud.com/api-reference/preparation/api-key'),
               Link('语音识别模型、限制与价格', 'https://docs.qwencloud.com/developer-guides/speech/speech-to-text-models'),
               Link('录音文件识别 API', 'https://docs.qwencloud.com/api-reference/speech-recognition/fun-asr-recording/restful-api'),
               Link('错误码说明', 'https://docs.qwencloud.com/api-reference/preparation/error-messages'),
               Link('国际站 OSS 控制台', 'https://oss.console.alibabacloud.com/', needs_login=True),
               Link('国际站 RAM 访问控制（创建 AccessKey）', 'https://ram.console.alibabacloud.com/', needs_login=True),
               Link('临时上传的官方限制', TEMPORARY_UPLOAD_SOURCE)),
        fields=(Field('api_key', 'API Key', _KEY_HELP + '在 Qwen Cloud 的 API Key 页面点“Create API key”生成，官方文档写作 sk-xxxxx'
                      '（控制台可能显示为 sk-ws- 开头）；完整密钥只显示一次。不要用 Token Plan 订阅专用 Key（sk-sp- 开头），'
                      '它不能做录音文件识别。', 'sk-ws-…', secret=True,
                      hint='在 Qwen Cloud 的 API Key 页面创建，只显示一次（不要用 sk-sp- 开头的 Token Plan Key）。'),
                Field('url', '服务地址', '已预填 Qwen Cloud 官方地址（新加坡），一般不用改。'
                      '官方命令行工具使用的 dashscope-intl.aliyuncs.com 也可以。',
                      'https://maas.qwencloudapi.com', prefilled='https://maas.qwencloudapi.com', advanced=True,
                      hint='已预填官方地址（新加坡），一般不用改。'),
                Field('filetrans_upload', '音频交给服务商的方式', _UPLOAD_HELP, choices=UPLOAD_CHOICES,
                      prefilled=UPLOAD_PROVIDER, hint=_UPLOAD_HINT))
        + _oss_fields('ap-southeast-1（新加坡，与 Qwen Cloud 服务同地）', international=True),
        models=(ModelChoice('qwen-audio-3.1-asr-flash-filetrans', 'Qwen-Audio-3.1-ASR-Flash 录音文件识别',
                            '字/词级时间与说话人，支持热词与上下文；超过 2 小时自动分段识别',
                            speakers=True, timestamps='word', hotwords=True),
                ModelChoice('qwen3-asr-flash-filetrans', 'Qwen3-ASR-Flash 录音文件识别',
                            '字/词级时间（开启 enable_words），不区分说话人，不支持热词；超过 12 小时自动分段识别',
                            speakers=False, timestamps='word', hotwords=False)),
        uploads='识别时把本次任务的音频（16 kHz 单声道 WAV，只有声音，不含画面）交给 Qwen Cloud：默认先传到服务商临时空间，'
                '48 小时后由服务商自动删除；选了自己的 OSS 时，先传到你的私有 Bucket，生成限时签名链接交给服务商读取，'
                '取得结果后删除。',
        cost='按音频用量计费，以 Qwen Cloud 账单为准；新账号补全付款信息后，每个模型有 90 天免费额度。'
             '单价见官方模型页（2026-10-13 核对）。用自己的 OSS 时另有很少的存储与流量费用（按阿里云国际站 OSS 价格）。',
        needs_storage=True,
        account_note='需要 Qwen Cloud 账号（home.qwencloud.com，用阿里云国际账号登录）；选自己的 OSS 时另需同一国际账号下的 OSS。'
                     'Qwen Cloud 的 Key 与千问AI平台（中国站）、阿里云百炼的 Key 都不能互换；'
                     'Qwen 官网 qwen.ai 的聊天登录也不能用来调用识别接口。',
        status_note='代码与离线测试已完成；本机没有 Qwen Cloud 账号，真实服务尚未验证。',
        short_title='Qwen Cloud 录音文件识别', site='Qwen 官方 API', minutes=10, money='补全付款信息后有免费额度',
        tag='不用建 OSS', site_variant='intl',
        walk=(StepText('account', lines=('点右上角“Get Started”，', '用阿里云国际账号登录。'),
                       shot=Shot('qwencloud-1-home.jpg', (0.855, 0.028, 0.124, 0.075), 'https://home.qwencloud.com/',
                                 '2026-10-18')),
              StepText('topup', title='补全付款信息', label='付款信息',
                       lines=('在账单页补全付款信息，', '新账号每个模型有 90 天免费额度。'), action='打开账单页'),
              StepText('key', lines=('打开 API Key 页面，', '点“Create API key”新建一把。'),
                       note='不要用 sk-sp- 开头的 Token Plan Key', note_kind='warn'),
              StepText('storage', lines=('在国际站 OSS 建一个私有 Bucket，', '再为它建一把 AccessKey。')))),
    ProviderGuide(
        'mosi_moss_pro', 'asr', 'MOSS-Transcribe-Diarize Pro 云端（MOSI 平台）',
        '云端多人转写：文字、句段时间与说话人，不需要显卡。只要一把 API Key，直接上传本地音频。'
        '没有逐字时间；要按字剪辑可再配本地对齐。',
        'mosi-moss-pro.zh-CN.md',
        links=(Link('MOSI 平台', 'https://platform.mosi.cn/'),
               Link('API Key 页面', 'https://platform.mosi.cn/app/api-keys/', needs_login=True),
               Link('在线体验', 'https://platform.mosi.cn/app/playground/', needs_login=True),
               Link('价格', 'https://platform.mosi.cn/app/pricing/'),
               Link('转写 API 文档', 'https://platform.mosi.cn/docs/reference/transcriptions/'),
               Link('多人转写教程', 'https://platform.mosi.cn/docs/scenarios/transcribe-diarization/')),
        fields=(Field('api_key', 'API Key', _KEY_HELP + '在 MOSI 控制台的 API Key 页面创建；完整密钥只显示一次。',
                      'sk-…', secret=True, hint='在 MOSI 的 API Key 页面创建，只显示一次。'),
                Field('url', 'API Base URL', '已预填，一般不用改。不要填网站地址 platform.mosi.cn。',
                      'https://api.mosi.cn/v1', prefilled='https://api.mosi.cn/v1', advanced=True,
                      hint='已预填官方地址，一般不用改。')),
        models=(ModelChoice('moss-transcribe-diarize-pro', 'moss-transcribe-diarize-pro',
                            '多人转写，单次最长 60 分钟（更长会自动分段）；热词最多 20 个',
                            speakers=True, timestamps='segment', hotwords=True),),
        visual_models=('nex-n2.6',),
        uploads='转写只传音频。工作台 Nex-N2.6 独立支持文本、图片及 MP4/WebM 短视频，仅在确认后发送所选画面。',
        cost='MOSI 转写 ¥2.00 / 小时音频（40 积分 / 小时）。Nex-N2.6 每百万 Token：未命中输入 ¥0.48、命中 ¥0.138、输出 ¥1.68（2026-12-02 优惠费率，以积分账单为准）。',
        status_note='代码与离线测试已完成；尚未用真实密钥实测。',
        # 2026-10-18 (user): MOSI gives free credit, so trying needs no top-up.
        # Its home page offers 50 credits a day on login (valid that day);
        # diarized transcription costs 40 credits an hour (pricing page).
        short_title='MOSS 云端识别', site='MOSI 平台', minutes=5, money='每天送免费积分，可先试',
        tag='只要一把 Key', free_trial=True, after_note='免费积分用完再充值：¥2 一小时音频。',
        walk=(StepText('account', lines=('点「立即登录领取」，', '用 Mossland 账号登录。'),
                       note='每天登录送 50 积分，约够 1 小时音频', note_kind='free', action='打开 MOSI 网站',
                       shot=Shot('mosi-1-login.jpg', (0.572, 0.84, 0.39, 0.116), 'https://platform.mosi.cn/',
                                 '2026-10-18')),
              # Signed-in pages: captured in the user's own session, keys blocked out (2026-10-18).
              StepText('key', lines=('登录后点「创建 API Key」，', '新建一把，马上复制下来。'),
                       note='完整 Key 只显示这一次', note_kind='warn',
                       shot=Shot('mosi-2-api-keys.jpg', (0.777, 0.079, 0.184, 0.071),
                                 'https://platform.mosi.cn/app/api-keys/', '2026-10-18')))),
    ProviderGuide(
        'qwen31_filetrans', 'asr', '阿里云百炼 · 录音文件识别（Qwen3-ASR / Qwen-Audio-3.1）',
        '云端识别长录音：文字与字/词级时间（Qwen-Audio-3.1 另有说话人），不需要显卡。'
        '音频默认交给百炼临时空间，不用建 OSS；也可以改用自己的阿里云 OSS。',
        'bailian-filetrans.zh-CN.md',
        links=(Link('百炼 API Key 页面（北京）', 'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key',
                    needs_login=True),
               Link('注册阿里云账号', 'https://account.aliyun.com/register/qr_register.htm'),
               Link('百炼控制台', 'https://bailian.console.aliyun.com/', needs_login=True),
               Link('获取 API Key（官方教程）', 'https://help.aliyun.com/zh/model-studio/get-api-key'),
               Link('地域与 API Host', 'https://help.aliyun.com/zh/model-studio/regions'),
               Link('Qwen-ASR API 文档', 'https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference'),
               Link('录音文件识别说明', 'https://help.aliyun.com/zh/model-studio/non-realtime-speech-recognition-user-guide'),
               Link('语音识别模型与能力', 'https://help.aliyun.com/zh/model-studio/asr-model'),
               Link('OSS 控制台', 'https://oss.console.aliyun.com/', needs_login=True),
               Link('RAM 访问控制（创建 AccessKey）', 'https://ram.console.aliyun.com/', needs_login=True),
               Link('临时上传的官方限制', TEMPORARY_UPLOAD_SOURCE)),
        fields=(Field('api_host', 'API Host', '百炼控制台创建 API Key 后弹窗里的“API Host”，或“业务空间管理”页的 API Host 列；'
                      '直接贴进来，兔白会生成正确的请求地址。贴成整段网址（含 https://、/api/v1，'
                      '甚至聊天用的 /compatible-mode/v1）也可以，会自动换算。',
                      'llm-xxxxxxxx.cn-beijing.maas.aliyuncs.com',
                      hint='贴控制台里的 API Host（整段网址也行），兔白自动换算。'),
                Field('api_key', 'API Key', _KEY_HELP + '密钥与 API Host 必须是同一地域创建的。', 'sk-…', secret=True,
                      hint='与 API Host 同一地域创建的 Key，只显示一次。'),
                Field('filetrans_upload', '音频交给百炼的方式', _UPLOAD_HELP, choices=UPLOAD_CHOICES,
                      prefilled=UPLOAD_PROVIDER, hint=_UPLOAD_HINT))
        + _oss_fields('cn-hangzhou（华东1 杭州）'),
        models=(ModelChoice('qwen3-asr-flash-filetrans', 'Qwen3-ASR-Flash 录音文件识别',
                            '字/词级时间戳（开启 enable_words），不区分说话人，不支持热词；超过 12 小时自动分段识别',
                            speakers=False, timestamps='word', hotwords=False),
                ModelChoice('qwen-audio-3.1-asr-flash-filetrans', 'Qwen-Audio-3.1-ASR-Flash 录音文件识别',
                            '字/词级时间戳与说话人，支持热词与上下文；超过 2 小时自动分段识别',
                            speakers=True, timestamps='word', hotwords=True)),
        uploads='识别时把本次任务音频（16 kHz 单声道 WAV，只有声音，不含画面）交给百炼：默认先传到百炼临时空间，'
                '48 小时后由百炼自动删除；选了自己的 OSS 时，先传到你的私有 Bucket，生成限时签名链接交给百炼读取，'
                '取得结果后删除。',
        cost='百炼按音频时长计费（测试时兔白会从官方模型列表接口读取当前单价）；用自己的 OSS 时另有很少的存储与流量费用。',
        needs_storage=True,
        account_note='需要阿里云账号与百炼服务；密钥、API Host 与模型按地域区分、不能混用，'
                     '也不能和 Qwen Cloud 的 Key 互换。',
        status_note='Qwen-Audio-3.1 路线 2026-10-04 有真实识别记录；Qwen3-ASR 路线代码与离线测试已完成，尚未用真实密钥实测。',
        short_title='阿里云百炼 录音文件识别', site='阿里云', minutes=10, money='按音频时长计费', tag='不用建 OSS',
        walk=(BAILIAN_ACCOUNT,
              StepText('key', lines=('在百炼创建 API Key，', '复制 Key 和弹窗里的 API Host。'),
                       note='Key 与 API Host 要同一地域', note_kind='warn', shot=BAILIAN_KEY_SHOT))),
    ProviderGuide(
        'spark_asr_v2', 'asr', '讯飞 Spark-ASR 2.0',
        '讯飞大模型语音识别（中英）：每约 55 秒一段的文字，没有逐字时间与说话人；按实时速度发送，识别时间约等于音频时长。',
        'iflytek-spark.zh-CN.md',
        links=(Link('服务页：AppID / APIKey / APISecret', 'https://console.xfyun.cn/services/iat_zh_cn_mandarin_spark_asr_v2',
                    needs_login=True),
               Link('讯飞开放平台', 'https://www.xfyun.cn/'),
               Link('快速指引（注册、创建应用）', 'https://www.xfyun.cn/doc/platform/quickguide.html'),
               Link('实名认证说明', 'https://www.xfyun.cn/doc/authentication/authentication.html'),
               Link('产品页：领免费额度 / 购买', 'https://www.xfyun.cn/services/spark_asr_zh_en_v2.0'),
               Link('控制台：我的应用', 'https://console.xfyun.cn/app/myapp', needs_login=True),
               Link('V2.0 接口文档', 'https://www.xfyun.cn/doc/spark/spark_zh_iat_new.html'),
               Link('错误码查询', 'https://www.xfyun.cn/document/error-code')),
        fields=(Field('app_id', 'AppID', '讯飞控制台中“语音听写大模型（中英）V2.0”服务页上的 AppID；三项必须来自同一个应用。', '',
                      hint='服务页上的 AppID（三项来自同一个应用）。'),
                Field('api_key', 'APIKey', '同一服务页上的 APIKey（32 位字符串）。', '32 位字符串', secret=True),
                Field('api_secret', 'APISecret', '同一服务页上的 APISecret（32 位字符串）；只在本机计算签名，不会原样发送。',
                      '32 位字符串', secret=True)),
        uploads='识别时把整段音频（含静音）按约 55 秒一块、以实时速度经 WebSocket 发送到讯飞（iat.cn-huabei-1.xf-yun.com）；'
                '不附文件名或词库。',
        cost='先在产品页领免费额度或购买套餐；价格与额度页面需登录查看，2026-10-14 未能读到具体数字（待核实）。',
        account_note='需要讯飞开放平台账号并完成个人实名认证，在“我的应用”建应用并开通语音听写大模型（中英）V2.0。',
        status_note='已有接入；本轮未用真实密钥重新实测。',
        short_title='讯飞 Spark-ASR 2.0', site='讯飞开放平台', minutes=10, money='先领免费额度', tag='需实名认证',
        walk=(StepText('account', lines=('注册讯飞开放平台账号，', '完成个人实名认证。'),
                       shot=Shot('spark-1-quickguide.jpg', (0.033, 0.455, 0.885, 0.225),
                                 'https://www.xfyun.cn/doc/platform/quickguide.html', '2026-10-18')),
              StepText('topup', title='领免费额度', label='领额度', lines=('在产品页领免费额度，', '或购买套餐。'),
                       action='打开产品页',
                       shot=Shot('spark-2-product.jpg', (0.077, 0.44, 0.184, 0.118),
                                 'https://www.xfyun.cn/services/spark_asr_zh_en_v2.0', '2026-10-18')),
              StepText('key', title='创建应用，复制三项', label='创建应用',
                       lines=('在“我的应用”里建一个应用，', '复制 AppID、APIKey、APISecret。'),
                       note='三项要来自同一个应用', note_kind='warn',
                       shot=Shot('spark-credentials.jpg', (0.0625, 0.236, 0.844, 0.308),
                                 'https://console.xfyun.cn/services/iat_zh_cn_mandarin_spark_asr_v2', '2026-10-18')))),
    ProviderGuide(
        'groq', 'asr', 'Groq Whisper', 'OpenAI 兼容的 Whisper 云端转写：句段时间，没有逐字时间与说话人。', 'groq.zh-CN.md',
        links=(Link('Groq API Key 页面', 'https://console.groq.com/keys', needs_login=True),
               Link('Groq 控制台（注册 / 登录）', 'https://console.groq.com/'),
               Link('你的用量限制', 'https://console.groq.com/settings/limits', needs_login=True),
               Link('语音转文字说明', 'https://console.groq.com/docs/speech-to-text'),
               Link('模型与价格', 'https://console.groq.com/docs/models'),
               Link('速率限制', 'https://console.groq.com/docs/rate-limits'),
               Link('错误码', 'https://console.groq.com/docs/errors')),
        fields=(Field('api_key', 'API Key', _KEY_HELP + '在 console.groq.com/keys 点 Create API Key 创建。', 'gsk_…',
                      secret=True, hint='在 Groq 的 Keys 页面点 Create API Key 创建。'),),
        uploads='识别时把音频分段和提示文字（字幕场景、素材文件名、专名写法）上传到 Groq（api.groq.com）。',
        cost='whisper-large-v3-turbo $0.04/小时音频，每次请求最少按 10 秒计（兔白每段不超过 10 秒，所以约等于段数 × 10 秒）；'
             '有免费档（Groq 模型页，2026-10-14 核对）。',
        account_note='需要 Groq 账号；免费档不需付款方式。中国大陆网络能否直连，兔白未实测。',
        status_note='已有接入；本轮未用真实密钥重新实测。',
        short_title='Groq Whisper', site='GroqCloud', minutes=5, money='有免费档', tag='有免费档',
        walk=(StepText('account', lines=('用 Google、GitHub 或邮箱', '注册并登录 GroqCloud。'),
                       shot=Shot('groq-1-login.jpg', (0.057, 0.087, 0.535, 0.824), 'https://console.groq.com/', '2026-10-18')),)),
    ProviderGuide(
        'openai', 'asr', 'OpenAI 转写',
        'OpenAI 的音频转写接口。默认 gpt-transcribe 只回文字（每段一个时间范围）；要句段时间请改用 whisper-1。',
        'openai-transcribe.zh-CN.md',
        links=(Link('OpenAI API Key 页面', 'https://platform.openai.com/settings/organization/api-keys', needs_login=True),
               Link('快速开始（创建 Key、加值）', 'https://developers.openai.com/api/docs/quickstart'),
               Link('语音转文字说明', 'https://developers.openai.com/api/docs/guides/speech-to-text'),
               Link('价格', 'https://developers.openai.com/api/docs/pricing'),
               Link('支持的国家和地区', 'https://developers.openai.com/api/docs/supported-countries'),
               Link('错误码', 'https://developers.openai.com/api/docs/guides/error-codes')),
        fields=(Field('api_key', 'API Key', _KEY_HELP, 'sk-…', secret=True, hint='在 OpenAI 的 API Key 页面创建。'),
                Field('model', '模型', '留空就用 gpt-transcribe（OpenAI 当前推荐的录音转写模型，2026-10-14 核对），'
                      '它不回时间戳；要句段时间请改填 whisper-1。', 'gpt-transcribe', required=False,
                      hint='留空用 gpt-transcribe（无时间戳）；要句段时间填 whisper-1。')),
        uploads='识别时把音频分段和提示文字（字幕场景、素材文件名、专名写法）上传到 OpenAI（api.openai.com）。',
        cost='预付额度；gpt-transcribe 约 $0.0045/分钟，whisper-1 $0.006/分钟（OpenAI 价格页，2026-10-14 核对）。',
        account_note='需要 OpenAI 开发者平台账号并加值；中国大陆、香港、澳门不在官方支持地区。',
        status_note='已有接入；本轮未用真实密钥重新实测。',
        short_title='OpenAI 转写', site='OpenAI 开发者平台', minutes=5, money='需先加值', tag='不支持中国大陆',
        walk=(StepText('account', lines=('点官方快速开始页的', '「Create an API Key」登录。'),
                       shot=Shot('openai-1-quickstart.jpg', (0.028, 0.227, 0.34, 0.146),
                                 'https://developers.openai.com/api/docs/quickstart', '2026-10-18')),)),
    ProviderGuide(
        # 2026-10-14: there is no "MAI 2.1" transcription model (mai-voice-2.1
        # is text-to-speech). 2026-10-25: MAI-Transcribe 2 is accepted again
        # and preset; one real call returned word times and two speakers.
        # 2026-12-04: MAI-Transcribe-2.5 (released 2026-12-03) is the preset;
        # one of three MAI channels (mai_channel), no longer advanced-only.
        'openrouter_word', 'asr', 'OpenRouter 语音转文字',
        '经 OpenRouter 调用微软 MAI-Transcribe 2.5：字级时间、区分说话人、词库专名。也可以填其他转写模型 ID（兔白未实测）。',
        'openrouter.zh-CN.md',
        links=(Link('OpenRouter API Key 页面', 'https://openrouter.ai/keys', needs_login=True),
               Link('OpenRouter 官网（注册 / 登录）', 'https://openrouter.ai/'),
               Link('充值（Credits）', 'https://openrouter.ai/settings/credits', needs_login=True),
               Link('MAI-Transcribe 2.5 模型页与单价', 'https://openrouter.ai/microsoft/mai-transcribe-2.5', MAI_CHECKED),
               Link('方案与平台费', 'https://openrouter.ai/pricing'),
               Link('语音转文字说明', 'https://openrouter.ai/docs/guides/overview/multimodal/stt'),
               Link('错误码', 'https://openrouter.ai/docs/api_reference/errors-and-debugging')),
        fields=(Field('api_key', 'API Key', _KEY_HELP + '在 openrouter.ai/keys 创建，建议设额度上限。', '（整串贴上）',
                      secret=True, hint='在 OpenRouter 的 Keys 页面创建，建议设额度上限。'),
                Field('model', '模型 ID', '已预填 microsoft/mai-transcribe-2.5（MAI-Transcribe 2.5），一般不用改；'
                      '想用上一版填 microsoft/mai-transcribe-2。也可以从 OpenRouter 语音转文字模型列表复制其他“厂商/模型”格式的 ID'
                      '（兔白未实测）；microsoft/mai-transcribe-1.5 拿不到时间。',
                      'microsoft/mai-transcribe-2.5', prefilled='microsoft/mai-transcribe-2.5',
                      hint='已预填 MAI-Transcribe 2.5，一般不用改。')),
        uploads='识别时把音频分段上传到 OpenRouter（openrouter.ai），再由它转给微软 Azure；同时发送已确认的词库专名（短语列表）。',
        cost='MAI-Transcribe 2.5 $0.10/小时音频（OpenRouter 模型页，2026-12-04 核对）；买额度另收 5.5% 平台费，以账单为准。',
        account_note='需要 OpenRouter 账号并先充值（转写模型没有免费额度）；Key 可设额度上限。',
        status_note='MAI-Transcribe 2 在 2026-10-25 用真实 Key 实测过字级时间与两位说话人；2.5 走同一请求，兔白还没有用真实 Key 试过。',
        site='OpenRouter', minutes=5, money='需先充值', tag='字级时间与说话人', mai_channel=True,
        walk=(StepText('account', shot=Shot('openrouter-1-home.jpg', (0.888, 0.011, 0.079, 0.06), 'https://openrouter.ai/',
                                            '2026-10-18')),)),
    ProviderGuide(
        # 2026-12-04: MAI-Transcribe straight from Azure Speech (fast transcription).
        'azure_speech_mai', 'asr', 'Azure Speech（微软官方）',
        '直接调用你 Azure 语音资源里的 MAI-Transcribe 2.5（快速转写接口）：字级时间、区分说话人、词库专名。',
        'azure-speech-mai.zh-CN.md',
        links=(Link('Azure 门户：Key 与 Endpoint', 'https://portal.azure.com/', MAI_CHECKED, needs_login=True),
               Link('注册 Azure（免费账户）', 'https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account'),
               Link('创建 Foundry / 语音资源（官方教程）',
                    'https://learn.microsoft.com/en-us/azure/ai-services/multi-service-resource', MAI_CHECKED),
               Link('MAI-Transcribe 说明（区域、参数）',
                    'https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe', MAI_CHECKED),
               Link('快速转写接口参考',
                    'https://learn.microsoft.com/en-us/rest/api/speechtotext/transcriptions/transcribe', MAI_CHECKED),
               Link('语音服务价格', 'https://azure.microsoft.com/en-us/pricing/details/speech/', MAI_CHECKED)),
        fields=(Field('url', '资源 Endpoint', '资源概览页或“Keys and Endpoint”页里的 Endpoint，整串贴上，例如 '
                      'https://<资源名>.cognitiveservices.azure.com/；兔白自己补 /speechtotext/transcriptions:transcribe'
                      '?api-version=2025-10-15。只填区域名（如 eastus）也可以。资源要建在支持 MAI 的区域：' +
                      '、'.join(MAI_AZURE_REGIONS) + '。',
                      'https://myspeech.cognitiveservices.azure.com/', hint='资源的 Endpoint，整串贴上；兔白自己补路径。'),
                Field('api_key', 'API Key', _KEY_HELP + 'Azure 门户 → 资源 → Keys and Endpoint 的 KEY1 或 KEY2。', '',
                      secret=True, hint='资源的 Keys and Endpoint 页里的 KEY1 或 KEY2。'),
                Field('model', '模型', '已预填 MAI-Transcribe-2.5；想用上一版填 MAI-Transcribe-2。',
                      'MAI-Transcribe-2.5', prefilled='MAI-Transcribe-2.5', hint='已预填 MAI-Transcribe-2.5，一般不用改。',
                      advanced=True)),
        uploads='识别时把音频分段和已确认的词库专名（短语列表）上传到你的 Azure 语音资源。',
        cost='微软公布 MAI-Transcribe 2.5 $0.10/小时音频（公开预览，2026-12-04）；Azure 价格页的表格当天未列出 2.5，以 Azure 账单为准。',
        account_note='需要 Azure 订阅，以及一个建在支持区域的 Foundry 或语音资源（Azure OpenAI 资源不行）。',
        status_note='兔白按微软文档接入，用本机模拟服务检查过请求与回应；还没有用真实 Azure Key 试过。',
        site='Azure', minutes=15, money='按用量计费（Azure 账单）', tag='字级时间与说话人', mai_channel=True,
        walk=(StepText('account', shot=Shot('azure-1-account.jpg', (0.255, 0.547, 0.207, 0.109),
                                            'https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account', '2026-10-18')),
              StepText('key', title='建资源并找到 Key 与 Endpoint', label='找 Key',
                       lines=('区域选支持 MAI 的，', '建一个 Foundry 资源，', '到「Keys and Endpoint」复制。'),
                       action='打开 Azure 门户'))),
    ProviderGuide(
        # 2026-12-04: MAI-Transcribe through the Vercel AI Gateway transcription route.
        'vercel_ai_gateway', 'asr', 'Vercel AI Gateway',
        '经 Vercel AI Gateway 调用微软 MAI-Transcribe 2.5：字级时间、区分说话人、词库专名；按服务商原价计费，不另收平台费。',
        'vercel-ai-gateway.zh-CN.md',
        links=(Link('AI Gateway API Key 页面',
                    'https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai-gateway%2Fapi-keys&title=AI+Gateway+API+Keys',
                    MAI_CHECKED, needs_login=True),
               Link('Vercel 注册 / 登录', 'https://vercel.com/signup', MAI_CHECKED),
               Link('创建 API Key（官方说明）',
                    'https://vercel.com/docs/ai-gateway/authentication-and-byok/api-keys', MAI_CHECKED),
               Link('额度与价格（Credits）', 'https://vercel.com/docs/ai-gateway/pricing', MAI_CHECKED),
               Link('MAI-Transcribe 2.5 模型页',
                    'https://vercel.com/ai-gateway/models/microsoft/mai-transcribe-2.5', MAI_CHECKED),
               Link('语音转文字说明', 'https://vercel.com/docs/ai-gateway/modalities/speech-to-text', MAI_CHECKED)),
        fields=(Field('api_key', 'API Key', _KEY_HELP + '在 Vercel 的 AI Gateway → API Keys 页面创建。', '（整串贴上）',
                      secret=True, hint='在 Vercel 的 AI Gateway API Keys 页面创建。'),
                Field('model', '模型 ID', '已预填 microsoft/mai-transcribe-2.5；想用上一版填 microsoft/mai-transcribe-2。',
                      'microsoft/mai-transcribe-2.5', prefilled='microsoft/mai-transcribe-2.5',
                      hint='已预填 MAI-Transcribe 2.5，一般不用改。', advanced=True)),
        uploads='识别时把音频分段和已确认的词库专名（短语列表）上传到 Vercel（ai-gateway.vercel.sh），再由它转给微软 Azure。',
        cost='按微软原价（MAI-Transcribe 2.5 $0.10/小时音频）扣 AI Gateway 额度，Vercel 不另收平台费（2026-12-04 核对）；'
             '每个团队有免费额度，用量以 Vercel 账单为准。',
        account_note='需要 Vercel 账号；官方说明使用免费额度也要先绑定付款方式，买额度后不再有每月免费额度。',
        status_note='兔白按 Vercel 文档与 AI SDK 的请求格式接入，用本机模拟服务检查过；还没有用真实 Key 试过。',
        site='Vercel', minutes=5, money='有免费额度，之后预付', tag='字级时间与说话人', mai_channel=True, free_trial=True,
        walk=(StepText('key', title='创建 AI Gateway API Key', label='创建 Key',
                       lines=('登录 Vercel，打开 AI Gateway 的', 'API Keys 页面，点 Create key。'),
                       action='打开 API Key 页面'),)),
    ProviderGuide(
        'azure', 'asr', 'Azure OpenAI 部署式转写（进阶）',
        '调用你在 Azure OpenAI 资源里部署的转写模型（例如 whisper）：句段时间、无说话人。'
        'MAI-Transcribe 走 Azure Speech 的另一种接口，这一项不能用。', 'azure.zh-CN.md',
        links=(Link('Key 与 Endpoint 位置（官方快速入门）',
                    'https://learn.microsoft.com/en-us/azure/foundry/openai/whisper-quickstart'),
               Link('注册 Azure（免费账户）', 'https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account'),
               Link('Azure 门户', 'https://portal.azure.com/', needs_login=True),
               Link('Microsoft Foundry 门户（部署模型）', 'https://ai.azure.com/', needs_login=True),
               Link('建资源与部署模型（官方教程）',
                    'https://learn.microsoft.com/en-us/azure/foundry-classic/openai/how-to/create-resource'),
               Link('转写接口说明', 'https://learn.microsoft.com/en-us/azure/foundry/openai/reference'),
               Link('价格', 'https://azure.microsoft.com/en-us/pricing/details/azure-openai/')),
        fields=(Field('url', '部署地址', '资源 Endpoint + openai/deployments/<部署名称>/audio/transcriptions?api-version='
                      '2024-10-21，整串贴上；兔白不补路径。',
                      'https://myres.openai.azure.com/openai/deployments/my-whisper/audio/transcriptions?api-version=2024-10-21',
                      hint='整串贴上部署的转写地址（含 api-version）。'),
                Field('api_key', 'API Key', _KEY_HELP + 'Azure 门户 → 资源 → Keys & Endpoint 的 KEY1 或 KEY2。', '',
                      secret=True, hint='资源的 Keys & Endpoint 页里的 KEY1 或 KEY2。'),
                Field('model', '部署名称', '部署模型时自己取的 Deployment name（区分大小写），应与部署地址里 /deployments/ '
                      '后面那一段相同。兔白只用它显示名称；实际调用哪个部署只看部署地址。', 'my-whisper',
                      hint='与部署地址里 /deployments/ 后面那一段相同。')),
        uploads='识别时把音频分段和提示文字（字幕场景、素材文件名、专名写法）上传到你的 Azure 资源。',
        cost='按部署的模型计费；2026-10-14 Azure OpenAI 价格页的转写单价显示为“$-”，未能确定，以 Azure 账单为准。',
        account_note='需要 Azure 订阅、一个 Azure OpenAI 资源和一个转写模型部署（建议 whisper）。',
        status_note='兔白未用真实密钥实测；属于进阶设置。', advanced_only=True,
        site='Azure', minutes=20, money='按部署的模型计费',
        walk=(StepText('account', shot=Shot('azure-1-account.jpg', (0.255, 0.547, 0.207, 0.109),
                                            'https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account', '2026-10-18')),
              StepText('key', title='找到 Key 与 Endpoint', label='找 Key', lines=('官方快速入门写了', 'Key 与 Endpoint 在哪里。'),
                       action='打开快速入门',
                       shot=Shot('azure-2-whisper.jpg', (0.763, 0.433, 0.192, 0.044),
                                 'https://learn.microsoft.com/en-us/azure/foundry/openai/whisper-quickstart', '2026-10-18')))),
    ProviderGuide(
        'custom', 'asr', '自定义 OpenAI 兼容转写', '你自己架设或其他服务商的 OpenAI 兼容 /audio/transcriptions 接口。',
        'custom-asr.zh-CN.md',
        links=(Link('OpenAI 转写接口格式（参考）',
                    'https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create'),),
        fields=(Field('url', '完整请求 Endpoint', '原样使用：兔白不会补 /v1 或 /audio/transcriptions；只能 https，不能带 ?参数。',
                      'https://example.com/v1/audio/transcriptions', hint='完整请求地址，原样使用（不会自动补 /v1）。'),
                Field('model', '模型', '放进请求的 model 名称，不能空；照服务说明或它的 /models 列表填写。', 'whisper-1'),
                Field('api_key', 'API Key', _KEY_HELP + '服务不检查 Key 时也要随便填一串（例如 local）——兔白要求不能空。', '',
                      secret=True, hint='服务不检查 Key 时也要随便填一串（例如 local）。')),
        uploads='识别时把音频分段（16 kHz 单声道 WAV）和提示文字（字幕场景、素材文件名、专名写法）上传到你填写的地址。',
        cost='由你使用的服务决定，兔白无法估算。',
        status_note='进阶设置；一般使用者不需要。', advanced_only=True),
)

TEXT_GUIDES = (
    # Links checked 2026-10-14 (official pages; login pages marked).
    ProviderGuide('deepseek', 'text', 'DeepSeek', '文字 AI：AI 断句、字幕校对、翻译。只发送字幕文字，不发送音频。',
                  'deepseek.zh-CN.md', uploads='发送字幕文字到 DeepSeek（api.deepseek.com）。',
                  links=(Link('DeepSeek API Keys 页面', 'https://platform.deepseek.com/api_keys', needs_login=True),
                         Link('注册 / 登录', 'https://platform.deepseek.com/sign_in'),
                         Link('充值', 'https://platform.deepseek.com/top_up', needs_login=True),
                         Link('模型与价格', 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing'),
                         Link('错误码', 'https://api-docs.deepseek.com/zh-cn/quick_start/error_codes')),
                  site='DeepSeek 开放平台', minutes=5, money='先充 10 元',
                  walk=(StepText('account', lines=('用手机号收验证码登录，', '没注册过会自动注册。'),
                                 shot=Shot('deepseek-1-signin.jpg', (0.076, 0.300, 0.479, 0.612),
                                           'https://platform.deepseek.com/sign_in', '2026-10-18')),
                        StepText('topup', title='先充值 10 元', lines=('10 元就够先用一阵，', '用多少扣多少。'),
                                 shot=Shot('deepseek-2-topup.jpg', (0.038, 0.286, 0.072, 0.078),
                                           'https://platform.deepseek.com/top_up', '2026-10-18')),
                        StepText('key', note='完整 Key 只显示这一次', note_kind='warn',
                                 shot=Shot('deepseek-3-api-keys.jpg', (0.806, 0.290, 0.132, 0.070),
                                           'https://platform.deepseek.com/api_keys', '2026-10-18')))),
    ProviderGuide('bailian', 'text', '阿里云百炼（通义千问）', '文字 AI：AI 断句、字幕校对、翻译。可与语音识别共用同一地域的 API Key。',
                  'bailian-text.zh-CN.md', uploads='发送字幕文字到百炼。',
                  links=(Link('百炼 API Key 页面（北京）', 'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key',
                              needs_login=True),
                         Link('注册阿里云账号', 'https://account.aliyun.com/register/qr_register.htm'),
                         Link('地域与接入域名', 'https://help.aliyun.com/zh/model-studio/regions'),
                         Link('OpenAI 兼容说明', 'https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope'),
                         Link('模型价格', 'https://help.aliyun.com/zh/model-studio/model-pricing'),
                         Link('错误码', 'https://help.aliyun.com/zh/model-studio/error-code')),
                  site='阿里云', minutes=5, money='按用量计费',
                  walk=(BAILIAN_ACCOUNT,
                        StepText('key', note='完整 Key 只显示这一次', note_kind='warn', shot=BAILIAN_KEY_SHOT))),
    ProviderGuide('openai', 'text', 'OpenAI', '文字 AI：AI 断句、字幕校对、翻译。', 'openai-text.zh-CN.md',
                  uploads='发送字幕文字到 OpenAI。',
                  links=(Link('OpenAI API Key 页面', 'https://platform.openai.com/settings/organization/api-keys',
                              needs_login=True),
                         Link('注册 / 登录（OpenAI 平台）', 'https://platform.openai.com/', needs_login=True),
                         Link('账单', 'https://platform.openai.com/settings/organization/billing', needs_login=True),
                         Link('支持的国家和地区', 'https://developers.openai.com/api/docs/supported-countries'),
                         Link('价格', 'https://developers.openai.com/api/docs/pricing'),
                         Link('错误码', 'https://developers.openai.com/api/docs/guides/error-codes')),
                  site='OpenAI 开发者平台', minutes=5, money='需先加值',
                  walk=(StepText('topup', title='先加值', label='加值', lines=('在账单页加值，', '用多少扣多少。'),
                                 action='打开账单页'),)),
    # 2026-10-18: Claude through the Anthropic Messages API; links checked that day.
    ProviderGuide('claude', 'text', 'Anthropic Claude', '文字 AI：AI 断句、字幕校对、翻译、AI 特效字幕。', 'claude.zh-CN.md',
                  uploads='发送字幕文字到 Anthropic（api.anthropic.com）；AI 特效字幕可能附带画面截图。',
                  links=(Link('Claude Console API Keys 页面', 'https://platform.claude.com/settings/keys',
                              checked='2026-10-18', needs_login=True),
                         Link('注册 / 登录（Claude Console）', 'https://platform.claude.com/', checked='2026-10-18'),
                         Link('账单与充值', 'https://platform.claude.com/settings/billing', checked='2026-10-18',
                              needs_login=True),
                         Link('获取 API Key 说明', 'https://platform.claude.com/docs/en/get-api-key', checked='2026-10-18'),
                         Link('支持的国家和地区', 'https://www.anthropic.com/supported-countries', checked='2026-10-18'),
                         Link('价格', 'https://platform.claude.com/docs/en/about-claude/pricing', checked='2026-10-18'),
                         Link('错误码', 'https://platform.claude.com/docs/en/api/errors', checked='2026-10-18')),
                  site='Claude Console', minutes=5, money='需先充值',
                  walk=(StepText('account', lines=('用 Google 或电子邮箱', '注册并登录 Claude Console。'),
                                 shot=Shot('claude-1-login.jpg', (0.233, 0.364, 0.534, 0.406),
                                           'https://platform.claude.com/', '2026-10-18')),)),
    ProviderGuide('gemini', 'text', 'Google Gemini', '文字 AI：AI 断句、字幕校对、翻译（OpenAI 兼容接口）。', 'gemini.zh-CN.md',
                  uploads='发送字幕文字到 Google。',
                  links=(Link('Google AI Studio API Key 页面', 'https://aistudio.google.com/apikey', needs_login=True),
                         Link('API Key 说明', 'https://ai.google.dev/gemini-api/docs/api-key'),
                         Link('可用地区', 'https://ai.google.dev/gemini-api/docs/available-regions'),
                         Link('价格', 'https://ai.google.dev/gemini-api/docs/pricing'),
                         Link('错误码', 'https://ai.google.dev/gemini-api/docs/api-errors')),
                  site='Google AI Studio', minutes=5, money='按用量计费',
                  walk=(StepText('account', lines=('用 Google 账号登录，', '没有就点“创建账号”。'),
                                 shot=Shot('gemini-1-google.jpg', (0.704, 0.66, 0.228, 0.083),
                                           'https://aistudio.google.com/apikey', '2026-10-18')),)),
    ProviderGuide('xai', 'text', 'xAI Grok API', '文字 AI：AI 断句、字幕校对、翻译。', 'xai.zh-CN.md', uploads='发送字幕文字到 xAI。',
                  links=(Link('xAI API Keys 页面', 'https://console.x.ai/team/default/api-keys', needs_login=True),
                         Link('xAI 控制台（注册 / 登录）', 'https://console.x.ai/'),
                         Link('入门', 'https://docs.x.ai/docs/tutorial'),
                         Link('模型与价格', 'https://docs.x.ai/docs/models'),
                         Link('错误码', 'https://docs.x.ai/docs/key-information/debugging')),
                  site='xAI 控制台', minutes=5, money='按用量计费',
                  walk=(StepText('account', lines=('点“Create an account”注册，', '已有账号点“Sign in”。'),
                                 shot=Shot('xai-1-console.jpg', (0.039, 0.446, 0.472, 0.107), 'https://console.x.ai/',
                                           '2026-10-18')),)),
    ProviderGuide('custom', 'text', '自定义 OpenAI 兼容服务', '你自己架设或其他服务商的 OpenAI 兼容聊天接口。', 'custom-text.zh-CN.md',
                  uploads='发送字幕文字到你填写的地址。', advanced_only=True),
    ProviderGuide('cli_accounts', 'text', '账号登录类（Grok / Codex / Antigravity CLI）',
                  '用你已登录的命令行工具账号调用文字 AI，不需要 API Key。', 'cli-accounts.zh-CN.md',
                  uploads='发送字幕文字到对应账号的服务。', advanced_only=True,
                  links=(Link('Grok Build 入门', 'https://docs.x.ai/build/overview'),
                         Link('Codex CLI', 'https://learn.chatgpt.com/docs/codex/cli'),
                         Link('Antigravity CLI 入门', 'https://antigravity.google/docs/getting-started?tab=cli'))),
)

# List order in the dialog (2026-10-14, ADR 0112): the one-key route first,
# then the 录音文件识别 entries (2026-10-28: one key too, by default; own OSS is optional).
# 2026-12-04: MAI-Transcribe 2.5 (three channels) leads, as in the model workshop.
_FIRST = ('openrouter_word', 'azure_speech_mai', 'vercel_ai_gateway',
          'mosi_moss_pro', 'qwen_audio_4', 'qwen_cloud_filetrans', 'qwen31_filetrans')

# 2026-12-31: Qwen-Audio-4-ASR. One entry for the three places that sell it; each has its own account and keys.
QWEN4_CHECKED = '2026-12-31'
_QWEN4_ROLE = ('云端识别：多语言与方言，默认区分说话人（只有句子时间）；关掉区分就带字级时间。'
               '音频分段直接发送，不用建 OSS，不需要显卡。')
_QWEN4_CONTEXT = Field('qwen_audio_4_context', '识别上下文', '选填，最多 400 字：这场录像在说什么、有哪些人和专名。'
                       '会随每段音频发给服务商，不另收费。启用的词库会自动作为热词发送，不用重复填。', required=False,
                       hint='选填：这场录像在说什么。最多 400 字。')
_QWEN4_CHOICE = ModelChoice('qwen-audio-4-asr', 'Qwen-Audio-4-ASR', '默认区分说话人（只有句子时间），关掉后带字级时间；支持热词与上下文',
                            speakers=True, timestamps='word', hotwords=True)
_QWEN4_KEY_SHARED = '已经填过这家的 Key 就不用再填，兔白会直接沿用。'


def _qwen4_guide(site, *, title, key_help, key_hint, url, url_hint, links, uploads, cost, account_note, place, money, walk):
    return ProviderGuide(
        'qwen_audio_4', 'asr', title, _QWEN4_ROLE, 'qwen-audio-4.zh-CN.md', links=links,
        fields=(Field('api_key', 'API Key', _KEY_HELP + key_help, 'sk-…', secret=True, hint=key_hint),
                Field('url', '服务地址', '已预填官方地址，一般不用改。模型只在北京、新加坡和法兰克福提供，Key 与地址要属于同一地域。',
                      url, prefilled=url, advanced=True, hint=url_hint),
                _QWEN4_CONTEXT),
        models=(_QWEN4_CHOICE,), uploads=uploads, cost=cost, account_note=account_note,
        status_note='接口按 2026-12-31 的官方文档接入。', short_title='Qwen Audio 4', site=place, minutes=5, money=money,
        tag='不用建 OSS', site_variant=site, walk=walk)


_QWEN4_DOCS = Link('接口文档', 'https://help.aliyun.com/zh/model-studio/qwen-audio-4-asr', QWEN4_CHECKED)
_QWEN4_CNY = '¥0.0002/秒（¥0.72/小时），按发送的音频时长计费，静音也算；热词与上下文不另收费。2026-12-31 核对，以账单为准。'
QWEN4_GUIDES = {
    'cn': _qwen4_guide(
        'cn', title='千问AI平台（Qwen 官方中国站）· Qwen-Audio-4-ASR',
        key_help='在千问AI平台的 API Key 页面创建，完整密钥只显示一次。' + _QWEN4_KEY_SHARED,
        key_hint='在千问AI平台的 API Key 页面创建（不要用 sk-sp- 开头的 Token Plan Key）。',
        url='https://cn-beijing.maas.qianwenaiapi.com', url_hint='已预填官方地址（北京），一般不用改。',
        links=(Link('千问AI平台控制台（注册 / 登录）', 'https://platform.qianwenai.com/home', QWEN4_CHECKED),
               Link('API Key 页面', 'https://platform.qianwenai.com/home/api-keys', QWEN4_CHECKED, needs_login=True),
               Link('账单：实名认证与充值', 'https://platform.qianwenai.com/home/billing/overview', QWEN4_CHECKED, needs_login=True),
               Link('接口文档', 'https://platform.qianwenai.com/docs/api-reference/speech-recognition/qwen-audio-asr/http-api',
                    QWEN4_CHECKED)),
        uploads='识别时把本次任务的声音分段（每段不超过 5 分钟）随 HTTPS 请求发送给千问AI平台，不经过 OSS。',
        cost=_QWEN4_CNY,
        account_note='需要千问AI平台账号。它的 Key 与 Qwen Cloud（国际站）、阿里云百炼的 Key 都不能互换。',
        place='Qwen 官方 API', money='0.72 元 / 小时',
        walk=(StepText('account', lines=('点右上角“登录”，', '用手机号或阿里云账号登录。'),
                       shot=Shot('qianwen-1-home.jpg', (0.855, 0.024, 0.124, 0.08), 'https://platform.qianwenai.com/home',
                                 '2026-10-25')),
              StepText('topup', title='认证与充值', label='充值',
                       lines=('新用户先有体验额度；', '用完后完成实名认证并充值。'), action='打开账单页'),
              StepText('key', lines=('打开 API Key 页面，', '点“创建 API Key”新建一把。'),
                       note='不要用 sk-sp- 开头的 Token Plan Key', note_kind='warn'))),
    'intl': _qwen4_guide(
        'intl', title='Qwen Cloud（Qwen 官方国际站）· Qwen-Audio-4-ASR',
        key_help='在 Qwen Cloud 的 API Key 页面创建，完整密钥只显示一次。' + _QWEN4_KEY_SHARED,
        key_hint='在 Qwen Cloud 的 API Key 页面创建（不要用 sk-sp- 开头的 Token Plan Key）。',
        url='https://ap-southeast-1.maas.qwencloudapi.com', url_hint='已预填官方地址（新加坡），一般不用改。',
        links=(Link('Qwen Cloud 控制台（注册 / 登录）', 'https://home.qwencloud.com/', QWEN4_CHECKED),
               Link('API Key 页面', 'https://home.qwencloud.com/api-keys', QWEN4_CHECKED, needs_login=True),
               Link('账单：补全付款信息', 'https://home.qwencloud.com/billing/overview?target=payment', QWEN4_CHECKED,
                    needs_login=True), _QWEN4_DOCS),
        uploads='识别时把本次任务的声音分段（每段不超过 5 分钟）随 HTTPS 请求发送给 Qwen Cloud，不经过 OSS。',
        cost='新加坡与法兰克福为 ¥0.000219/秒（约 ¥0.79/小时），按发送的音频时长计费，静音也算；热词与上下文不另收费。'
             '2026-12-31 核对，以账单为准。',
        account_note='需要 Qwen Cloud 账号（用阿里云国际账号登录）。它的 Key 与千问AI平台（中国站）、阿里云百炼的 Key 都不能互换。',
        place='Qwen 官方 API', money='约 0.79 元 / 小时',
        walk=(StepText('account', lines=('点右上角“Get Started”，', '用阿里云国际账号登录。'),
                       shot=Shot('qwencloud-1-home.jpg', (0.855, 0.028, 0.124, 0.075), 'https://home.qwencloud.com/',
                                 '2026-10-18')),
              StepText('topup', title='补全付款信息', label='付款信息',
                       lines=('在账单页补全付款信息，', '新账号每个模型有 90 天免费额度。'), action='打开账单页'),
              StepText('key', lines=('打开 API Key 页面，', '点“Create API key”新建一把。'),
                       note='不要用 sk-sp- 开头的 Token Plan Key', note_kind='warn'))),
    'bailian': _qwen4_guide(
        'bailian', title='阿里云百炼 · Qwen-Audio-4-ASR',
        key_help='在百炼控制台的 API Key 页面创建，完整密钥只显示一次。' + _QWEN4_KEY_SHARED,
        key_hint='百炼北京地域的按量付费 Key（不要用 sk-sp- 开头的 Token Plan Key）。',
        url='https://dashscope.aliyuncs.com',
        url_hint='已预填百炼北京的共用地址；也可以改填控制台“API Host”里的工作空间专属域名。',
        links=(Link('注册阿里云账号', 'https://account.aliyun.com/register/qr_register.htm', QWEN4_CHECKED),
               Link('百炼 API Key 页面（北京）', 'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key',
                    QWEN4_CHECKED, needs_login=True),
               _QWEN4_DOCS,
               Link('模型价格', 'https://help.aliyun.com/zh/model-studio/model-pricing', QWEN4_CHECKED)),
        uploads='识别时把本次任务的声音分段（每段不超过 5 分钟）随 HTTPS 请求发送给阿里云百炼，不经过 OSS。',
        cost=_QWEN4_CNY,
        account_note='需要阿里云百炼账号。它的 Key 与千问AI平台、Qwen Cloud 的 Key 都不能互换。',
        place='阿里云百炼', money='0.72 元 / 小时',
        walk=(BAILIAN_ACCOUNT, StepText('key', note='完整 Key 只显示这一次', note_kind='warn', shot=BAILIAN_KEY_SHOT))),
}
ASR_GUIDES = tuple(sorted(ASR_GUIDES + (QWEN4_GUIDES['cn'],),
                          key=lambda g: _FIRST.index(g.key) if g.key in _FIRST else len(_FIRST)))
ALL_GUIDES = ASR_GUIDES + TEXT_GUIDES
# 录音文件识别 entries: audio is handed over by URL (official temporary upload or own OSS).
FILETRANS_GUIDES = frozenset({'qwen_cloud_filetrans', 'qwen31_filetrans'})

# 2026-10-25: the official Qwen API on its mainland site, 千问AI平台. It is the
# same entry as Qwen Cloud (same key, models and protocol, different host,
# account and keys): the setup dialog switches between the two, the saved
# address says which one is in use, and the Simplified Chinese interface starts
# here. Not in ALL_GUIDES, so the provider list keeps one row for both.
# Sources (checked 2026-10-25): https://platform.qianwenai.com/docs/api-reference/preparation/api-key ,
# .../speech-recognition/fun-asr-recording/restful-api , .../preparation/error-messages ,
# https://platform.qianwenai.com/docs/developer-guides/speech/speech-to-text-models
_QWEN_CLOUD = next(g for g in ASR_GUIDES if g.key == 'qwen_cloud_filetrans')
QIANWEN_CHECKED = '2026-10-25'
QIANWEN_FILETRANS_GUIDE = ProviderGuide(
    'qwen_cloud_filetrans', 'asr', '千问AI平台（Qwen 官方中国站）· 录音文件识别',
    '云端识别：文字与字/词级时间（Qwen-Audio-3.1 另有说话人），不需要显卡。'
    '音频默认交给服务商临时空间，不用建 OSS；也可以改用自己的阿里云 OSS。',
    'qianwen-filetrans.zh-CN.md',
    links=(Link('千问AI平台控制台（注册 / 登录）', 'https://platform.qianwenai.com/home', checked=QIANWEN_CHECKED),
           Link('API Key 页面', 'https://platform.qianwenai.com/home/api-keys', needs_login=True, checked=QIANWEN_CHECKED),
           Link('账单：实名认证与充值', 'https://platform.qianwenai.com/home/billing/overview', needs_login=True,
                checked=QIANWEN_CHECKED),
           Link('新用户体验额度', 'https://www.qianwenai.com/benefits', checked=QIANWEN_CHECKED),
           Link('获取 API Key（官方说明）', 'https://platform.qianwenai.com/docs/api-reference/preparation/api-key',
                checked=QIANWEN_CHECKED),
           Link('语音识别模型与限制', 'https://platform.qianwenai.com/docs/developer-guides/speech/speech-to-text-models',
                checked=QIANWEN_CHECKED),
           Link('模型价格', 'https://platform.qianwenai.com/pricing/api', checked=QIANWEN_CHECKED),
           Link('录音文件识别 API',
                'https://platform.qianwenai.com/docs/api-reference/speech-recognition/fun-asr-recording/restful-api',
                checked=QIANWEN_CHECKED),
           Link('错误码说明', 'https://platform.qianwenai.com/docs/api-reference/preparation/error-messages',
                checked=QIANWEN_CHECKED),
           Link('OSS 控制台', 'https://oss.console.aliyun.com/', needs_login=True, checked=QIANWEN_CHECKED),
           Link('RAM 访问控制（创建 AccessKey）', 'https://ram.console.aliyun.com/', needs_login=True, checked=QIANWEN_CHECKED),
           Link('临时上传的官方限制', TEMPORARY_UPLOAD_SOURCE, checked=QIANWEN_CHECKED)),
    fields=(Field('api_key', 'API Key', _KEY_HELP + '在千问AI平台的 API Key 页面点“创建 API Key”生成，sk-ws- 开头'
                  '（早期创建的是 sk- 开头）；完整密钥只显示一次。不要用 Token Plan 订阅专用 Key（sk-sp- 开头），'
                  '它不能做录音文件识别。', 'sk-ws-…', secret=True,
                  hint='在千问AI平台的 API Key 页面创建，只显示一次（不要用 sk-sp- 开头的 Token Plan Key）。'),
            Field('url', '服务地址', '已预填千问AI平台官方地址（北京），一般不用改。',
                  'https://maas.qianwenaiapi.com', prefilled='https://maas.qianwenaiapi.com', advanced=True,
                  hint='已预填官方地址（北京），一般不用改。'),
            Field('filetrans_upload', '音频交给服务商的方式', _UPLOAD_HELP, choices=UPLOAD_CHOICES,
                  prefilled=UPLOAD_PROVIDER, hint=_UPLOAD_HINT))
    + _oss_fields('cn-beijing（华北2 北京，与千问AI平台服务同地）'),
    models=_QWEN_CLOUD.models,
    uploads='识别时把本次任务的音频（16 kHz 单声道 WAV，只有声音，不含画面）交给千问AI平台：默认先传到服务商临时空间，'
            '48 小时后由服务商自动删除；选了自己的 OSS 时，先传到你的私有 Bucket，生成限时签名链接交给服务商读取，'
            '取得结果后删除。',
    cost='按音频用量计费，以千问AI平台账单为准；新用户注册有体验额度（哪些模型可用以控制台为准）。'
         '单价见官方定价页。用自己的 OSS 时另有很少的存储与流量费用。',
    needs_storage=True,
    account_note='需要千问AI平台账号（platform.qianwenai.com，用阿里云账号或手机号登录）；选自己的 OSS 时另需阿里云 OSS。'
                 '千问AI平台的 Key 与 Qwen Cloud（国际站）、阿里云百炼的 Key 都不能互换；'
                 '千问 App 的聊天登录也不能用来调用识别接口。',
    status_note='接口与 Qwen Cloud 相同，代码与离线测试已完成；本机没有千问AI平台账号，真实服务尚未验证。',
    short_title='千问AI平台 录音文件识别', site='Qwen 官方 API', minutes=10, money='新用户有体验额度',
    tag='不用建 OSS', site_variant='cn',
    walk=(StepText('account', lines=('点右上角“登录”，', '用手机号或阿里云账号登录。'),
                   shot=Shot('qianwen-1-home.jpg', (0.855, 0.024, 0.124, 0.08), 'https://platform.qianwenai.com/home',
                             '2026-10-25')),
          StepText('topup', title='认证与充值', label='充值',
                   lines=('新用户先有体验额度；', '用完后完成实名认证并充值。'), action='打开账单页'),
          StepText('key', lines=('打开 API Key 页面，', '点“创建 API Key”新建一把。'),
                   note='不要用 sk-sp- 开头的 Token Plan Key', note_kind='warn'),
          StepText('storage', lines=('在阿里云 OSS 建一个私有 Bucket，', '再为它建一把 AccessKey。'))))
QWEN_SITE_GUIDES = {'cn': QIANWEN_FILETRANS_GUIDE, 'intl': _QWEN_CLOUD}
QWEN_SITES = (('cn', '中国站（千问AI平台）'), ('intl', '国际站（Qwen Cloud）'))
QWEN4_SITES = QWEN_SITES + (('bailian', '阿里云百炼'),)
# Entries sold on several official sites: the guides of each, and the names in the switch.
SITE_GUIDES = {'qwen_cloud_filetrans': QWEN_SITE_GUIDES, 'qwen_audio_4': QWEN4_GUIDES}
SITE_NAMES = {'qwen_cloud_filetrans': QWEN_SITES, 'qwen_audio_4': QWEN4_SITES}
# 2026-12-04: the MAI-Transcribe channels offered in the setup dialog's switch.
MAI_CHANNELS = (('openrouter_word', 'OpenRouter'), ('azure_speech_mai', 'Azure Speech'),
                ('vercel_ai_gateway', 'Vercel AI Gateway'))


def qwen_site_for(url: str = '', language: str | None = None) -> str:
    """'cn' or 'intl' for the Qwen entry: a saved address decides, otherwise
    the interface language (Simplified Chinese starts on 千问AI平台)."""
    if str(url or '').strip():
        from .api_endpoints import EndpointInputError, parse_dashscope_address
        try:
            address = parse_dashscope_address(url)
        except EndpointInputError:
            address = None
        if address is not None and address.qwen_site:
            return address.qwen_site
        if address is not None and address.host == 'dashscope-intl.aliyuncs.com':
            return 'intl'
    if language is None:
        try:
            from ..i18n import current_language
            language = current_language()
        except Exception:
            language = 'zh'
    return 'cn' if language == 'zh' else 'intl'


def site_for(key: str, url: str = '', language: str | None = None) -> str:
    """The site of an entry in ``SITE_GUIDES`` that ``url`` belongs to."""
    if key == 'qwen_audio_4' and str(url or '').strip():
        from .api_endpoints import EndpointInputError, parse_dashscope_address
        try:
            address = parse_dashscope_address(url)
        except EndpointInputError:
            address = None
        if address is not None and not address.qwen_site and address.host != 'dashscope-intl.aliyuncs.com':
            return 'bailian'
    return qwen_site_for(url, language)


def guide_for(key: str, kind: str = 'asr', *, url: str = '') -> ProviderGuide | None:
    """The guide of one entry; ``url`` (a saved address) picks the Qwen site."""
    if kind == 'text' and key in {'grok_account', 'codex_cli', 'antigravity',
                                  'claude_code_cli', 'gemini_cli', 'codebuddy_cli'}:
        key = 'cli_accounts'
    if kind == 'asr' and key in SITE_GUIDES and url:
        return SITE_GUIDES[key][site_for(key, url, language='')]
    return next((g for g in ALL_GUIDES if g.key == key and g.kind == kind), None)


# Default step texts of the walkthrough; a guide's ``walk`` overrides them.
TOPUP_WORDS = ('充值', '账单', 'Credits', '积分', '领免费额度')
_STEP_DEFAULTS = {
    'account': StepText('account', title='注册并登录', label='注册登录', lines=('打开官网，', '注册一个账号并登录。'),
                        action='打开官网'),
    'topup': StepText('topup', title='先充值', label='充值', lines=('登录后先充值一点，', '用多少扣多少。'),
                      action='打开充值页'),
    'key': StepText('key', title='创建 API Key', label='创建 Key', lines=('在 API Key 页面新建一把，', '马上复制下来。'),
                    action='打开 API Key 页面'),
    'storage': StepText('storage', title='建私有 OSS 与 AccessKey', label='建 OSS',
                        lines=('建一个私有 Bucket，', '再为它建一把 AccessKey。'),
                        note='只授权这个 Bucket，不要用主账号', note_kind='warn', action='打开 OSS 控制台'),
}
FILL_TITLE = '贴到“AI 智能断句设置”并测试'
FILL_LINES = ('到“AI 智能断句设置”里', '贴上密钥，按“测试连接”。')
FILL_NOTE = '文字 AI 只发送字幕文字'
FILL_ACTION = '去填写这家服务的密钥'


def paste_title(guide: ProviderGuide, *, own_storage: bool = False) -> str:
    if guide.key == 'spark_asr_v2':
        return '把三项贴到这里'
    if guide.needs_storage and own_storage:
        return '贴上 Key 和存储信息'
    if guide.key in {'custom', 'azure', 'azure_speech_mai'}:
        return '填写接口信息'
    return '把 Key 贴到这里'


def walkthrough(guide: ProviderGuide | None, *, can_fill: bool = False, own_storage: bool = False) -> list[WalkStep]:
    """The steps a first-time user follows, in order (2026-10-18 redesign).

    注册登录 › (先充值, unless the service gives free credit to try) › 创建 Key
    › (录音文件识别 with the user's own OSS chosen: 建 OSS) › 贴上检查 (语音识别)
    or 去填写 (文字 AI, whose key is entered in “AI 智能断句设置”). Each web step
    opens the official page from ``links``. Services without official links
    (自定义、账号登录类) have no walkthrough: the dialog shows their form or
    notes directly. 2026-10-28: 录音文件识别 uses the provider's temporary space
    by default, so the OSS step is only there when ``own_storage`` is chosen.
    """
    if guide is None or not guide.links or guide.key in {'custom', 'cli_accounts'}:
        return []
    links = list(guide.links)
    if guide.kind == 'asr':
        key_link = next((item for item in links if 'key' in item.label.lower() or 'AppID' in item.label), links[0])
        signup = next((item for item in links if '注册' in item.label),
                      next((item for item in links if not item.needs_login and item is not key_link), key_link))
    else:
        key_link = next((item for item in links if 'key' in item.label.lower()), links[0])
        signup = next((item for item in links if '注册' in item.label), key_link)
    plan = [('account', signup.url)]
    topup = None if guide.free_trial else next(
        (item for item in links if any(word in item.label for word in TOPUP_WORDS)), None)
    if topup is not None:
        plan.append(('topup', topup.url))
    plan.append(('key', key_link.url))
    if guide.kind == 'asr' and guide.needs_storage and own_storage:
        oss = next((item for item in links if 'OSS 控制台' in item.label), None)
        if oss is not None:
            plan.append(('storage', oss.url))
    overrides = {text.role: text for text in guide.walk}
    steps = []
    for role, url in plan:
        base, own = _STEP_DEFAULTS[role], overrides.get(role)
        if own is None:
            steps.append(WalkStep(role, base.label, base.title, base.lines, base.note, base.note_kind, url, base.action))
            continue
        note, kind = (own.note, own.note_kind) if own.note else (base.note, base.note_kind)
        steps.append(WalkStep(role, own.label or base.label, own.title or base.title, own.lines or base.lines,
                              note, kind, url, own.action or base.action, own.shot))
    if guide.kind == 'asr':
        steps.append(WalkStep('paste', '贴上检查', paste_title(guide, own_storage=own_storage)))
    else:
        steps.append(WalkStep('fill', '去填写', FILL_TITLE, FILL_LINES, FILL_NOTE, '',
                              action=FILL_ACTION if can_fill else ''))
    return steps


def model_choice(guide: ProviderGuide, model: str) -> ModelChoice | None:
    return next((m for m in guide.models if m.model == model), None)


def visible_field(spec: Field, values: dict) -> bool:
    if not spec.show_when:
        return True
    key, wanted = spec.show_when
    return str(values.get(key) or '') == wanted


def resolve_upload_mode(models: dict, provider: str = '', *, has_oss_credentials: bool | None = None) -> str:
    """``own_oss``, ``provider_temporary`` or ``missing`` for a 录音文件识别 run.

    An explicit choice is kept. ``auto`` (never chosen in the guide) uses a
    complete OSS setup (bucket and AccessKey saved), the provider's temporary
    space when no bucket is saved (2026-10-28: the default), and reports
    ``missing`` for a bucket whose AccessKey is gone: that user meant to use
    their own OSS, so the run stops and says so instead of uploading elsewhere.
    Bailian, 千问AI平台 and Qwen Cloud share the same rule.
    """
    models = models or {}
    choice = str(models.get('filetrans_upload') or 'auto')
    if choice in {UPLOAD_PROVIDER, UPLOAD_OWN_OSS}:
        return choice
    if not str(models.get('oss_bucket') or '').strip():
        return UPLOAD_PROVIDER
    if has_oss_credentials is None:
        try:
            from .llm_config import read_oss_credentials
            has_oss_credentials = all(read_oss_credentials())
        except Exception:
            has_oss_credentials = False
    return UPLOAD_OWN_OSS if has_oss_credentials else UPLOAD_MISSING


def upload_mode_label(mode: str) -> str:
    """Plain words for the pre-run summary and diagnostics."""
    return {UPLOAD_OWN_OSS: '你自己的 OSS 私有存储',
            UPLOAD_PROVIDER: '服务商临时空间（48 小时后由服务商自动删除）',
            UPLOAD_MISSING: 'OSS 设置不完整（识别前会停下说明）'}.get(str(mode), str(mode))


def uses_own_storage(guide: ProviderGuide | None, values: dict) -> bool:
    return bool(guide is not None and guide.needs_storage
                and str(values.get('filetrans_upload') or '') == UPLOAD_OWN_OSS)


def oss_endpoint_for_region(region: str) -> str:
    region = str(region or '').strip()
    return f'https://oss-{region}.aliyuncs.com' if region else ''
