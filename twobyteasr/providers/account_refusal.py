"""Which refusals end the work, and which only end one request.

A service that says "this key is wrong" or "there is no money left" says it about the account: the
next request, the next piece and the next file get the same answer. 2026-12-12: each route had its
own list of error words, so a run kept asking after the balance was gone. The words live here once.
"""
from __future__ import annotations

import re

BALANCE = 'balance'
KEY = 'key'

BALANCE_CATEGORIES = frozenset({'balance', 'insufficient_credits', 'insufficient_quota', 'quota_exhausted',
                                'quota_exceeded', 'payment_required', 'free_tier_only'})
KEY_CATEGORIES = frozenset({'auth_error', 'auth_config', 'auth_failed', 'authentication',
                            'authentication_required'})

# Words providers (and our own explanations of them) use for "out of money". Deliberately no bare
# "402": a log line may say "402 条" or carry a timestamp.
BALANCE_TEXT = re.compile(
    r'Arrearage|欠费|欠費|余额不足|餘額不足|积分不足|積分不足|额度不足|額度不足|免费额度已用完|免費額度已用完'
    r'|insufficient[ _-]?(?:balance|credits?|quota|funds)|billing_error|good standing|FreeTierOnly'
    r'|HTTP\s*402|\b402\s+Payment|Payment Required', re.IGNORECASE)
KEY_TEXT = re.compile(
    r'HTTP\s*401\b|invalid[ _-]?api[ _-]?key|incorrect api key|(?:缺少|拒绝了这个|不认这把)\s*API[ -]?Key'
    r'|API[ -]?Key\s*(?:无效|不对|不正确|错误|已失效|已过期)',
    re.IGNORECASE)
# The service read this one text or recording and would not answer it; the others are fine.
CONTENT_TEXT = re.compile(r'data_?inspection|content[ _-]?(?:filter|policy|management)|inappropriate|moderation'
                           r'|flagged|sensitive|内容安全|敏感', re.IGNORECASE)


def account_refusal(text, category: str = '') -> str:
    """BALANCE, KEY or '' for one failure (an exception or its message)."""
    category = str(category or getattr(text, 'category', '') or '')
    text = str(text or '')
    if category in BALANCE_CATEGORIES or BALANCE_TEXT.search(text):
        return BALANCE
    if category in KEY_CATEGORIES or KEY_TEXT.search(text):
        return KEY
    return ''


def http_status(error):
    """The status the service answered with, whichever adapter raised the error."""
    status = getattr(getattr(error, 'response', None), 'status_code', None)
    return getattr(error, 'status_code', None) if status is None else status


def refuses_whole_task(error) -> bool:
    """A refusal every other batch of this step would get as well."""
    status = http_status(error)
    if status in {400, 403}:
        return not CONTENT_TEXT.search(str(error))
    return status in {401, 402, 404}


def stopped_by_refusal(category, abort_event, cancelled) -> bool:
    """A waiting request was told to stop because another batch of its step was refused.

    The transport reports it like the user pressing cancel, which ends the whole recording.
    """
    return category == 'cancelled' and abort_event is not None and abort_event.is_set() and not cancelled


def stopped_message(kind: str, done: int, total: int, reason) -> str:
    """Said for the recording that met the refusal. Its finished pieces are already stored."""
    head = ('识别服务的账户余额不足' if kind == BALANCE else 'API Key 不对或已经失效')
    then = '充值' if kind == BALANCE else '换好 Key'
    kept = f'已经识别好的 {done}/{total} 段存好了，' if done else ''
    return f'{head}，后面的请求没有再发。{kept}{then}后重试，只补没做完的。服务商的原话：{reason}'


def waiting_message(kind: str) -> str:
    """Said for the files behind it, which were never started."""
    head, then = (('前面的文件因为余额不足停下了', '充值') if kind == BALANCE
                  else ('前面的文件因为 API Key 不对停下了', '换好 Key'))
    return f'{head}，这个还没有开始，也没有发出请求。{then}后在识别记录点「重试未完成部分」，会接着做。'


__all__ = ['BALANCE', 'KEY', 'BALANCE_CATEGORIES', 'BALANCE_TEXT', 'KEY_CATEGORIES', 'account_refusal',
           'http_status', 'refuses_whole_task', 'stopped_by_refusal', 'stopped_message', 'waiting_message']
