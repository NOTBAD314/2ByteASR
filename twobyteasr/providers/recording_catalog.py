"""Pinned cloud products. An endpoint cannot silently switch protocol or region."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Recording:
    title: str
    model: str
    url: str
    docs: str
    summary: str
    rate: str
    speakers: bool
    field: str
    logo: str              # assets/model_logos, its source in SOURCES.md there
    caution: str = ''      # shown in a red frame wherever the service can be chosen

    def preset(self, key):
        return dict(short=self.title, label=self.title, protocol=key, model=self.model, url=self.url)


SERVICES = {
    'seed_standard': Recording(
        'BytePlus Seed ASR 2.5', 'volc.seedasr.auc',
        'https://voice.ap-southeast-1.bytepluses.com/api/v3/auc/bigmodel/submit',
        'https://docs.byteplus.com/en/docs/byteplusvoice/asraudiofilesubmittask',
        '海外标准版，需私有 OSS。自动语种不发送术语。', '0.12 USD/h', True, 'language', 'byteplus.png',
        # 2026-12-31 (user in Taiwan): the console refuses 'Activate' without enterprise certification.
        '目前谨慎使用，很难注册。海外版需要企业认证，部分地区（如台湾）开通不了。'),
    'fun_flash': Recording(
        'Fun-ASR-Flash', 'fun-asr-flash-2026-06-15',
        'https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation',
        'https://help.aliyun.com/zh/model-studio/fun-asr-flash',
        '百炼北京，分段直传，无原生说话人分离。', '0.792 CNY/h', False, 'language_hints', 'alibaba-cloud.png'),
    'scribe_v3': Recording(
        'ElevenLabs Scribe v3', 'scribe_v3', 'https://api.elevenlabs.io/v1/speech-to-text',
        'https://elevenlabs.io/docs/api-reference/speech-to-text/convert',
        '音频事件单独保存。术语加收 20%，不保证逐字转写。', '0.20 USD/h', True, 'language_code', 'elevenlabs.png'),
}
MODELS = {service.model for service in SERVICES.values()}


def validate(endpoint):
    provider = endpoint.get('provider')
    if provider in SERVICES or endpoint.get('protocol') in SERVICES or endpoint.get('model') in MODELS:
        service = SERVICES.get(provider)
        if not service or any(endpoint.get(k) != v for k, v in service.preset(provider).items()
                              if k in ('model', 'protocol', 'url')):
            raise RuntimeError('云端识别服务、版本或官方地址不匹配。')

def options(provider, values):
    """Only options owned by this product can leave the local settings."""
    if provider == 'qwen_audio_4':
        from .qwen4_asr import options as qwen4_options
        return qwen4_options(values)
    if provider == 'scribe_v3':
        codes = str(values.get('scribe_secondary') or '').replace('，', ',').split(',')
        return dict(numbers_format=values.get('scribe_numbers') or None,
                    secondary_language_codes=[c.strip().lower() for c in codes if c.strip()])
    if provider in ('seed_standard', 'fun_flash'):
        app_id = str(values.get(provider + '_app_id') or '').strip()
        # Only when filled in: this dict is part of what tells paid results apart.
        return dict(recording_context=str(values.get(provider + '_context') or '').strip(),
                    **(dict(recording_app_id=app_id) if app_id else {}))
    return {}
