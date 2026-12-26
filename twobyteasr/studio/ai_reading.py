"""「让 AI 看一遍」: what would be sent, to whom and for how much, and the reading once somebody agreed.

``quote`` sends nothing. ``read`` takes the quote that was agreed to and stays inside it: its requests are counted
where they leave the program (``usage_ledger.watched``), repeated ones included, and the tokens are the ones the
service reports. What was paid for is kept in one file of this computer: the replies, so that the same captions are
never paid for twice, and the reading itself, so that it is there again with the project.

Plain data in and out, no Qt. ``quote``, ``read`` and ``load`` may run off the GUI thread; ``Reading.of`` belongs on
the thread that owns the project.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_UP, Decimal
import itertools
from pathlib import Path
import re
from typing import Mapping
from urllib.parse import urlsplit
import uuid

from ..media.understanding import llm, rough_cut, strategies
from ..media.understanding.cache import Cache
from ..media.understanding.contract import ContractError, Source, Understanding
from ..timeline.studio_edit_sequence import source_cue_id_of
from .rough_cut_guard import Reminder

STRATEGY = 'segmented'              # asks again only about the parts that changed; finds goals as well as any other
SPARE_REQUESTS = 2                  # a service that does not know a field is asked again without it
THINKING_LIMIT = 10_000             # tokens of one reply where thinking cannot be switched off and counts as well
TIMEOUT = 180
STALE = .2                          # with more than this share of the captions changed, a reading is about another film
LONGEST = timedelta(minutes=30)     # a price can change while a reading runs


class NoService(RuntimeError):
    """The text AI of this computer cannot be asked. The message is written for people."""


@dataclass(frozen=True)
class Service:
    """Who would be asked: the text AI of the settings, as they were when the quote was made."""
    label: str
    model: str
    host: str
    kind: str                       # 'api': billed by use.  'account': a signed-in CLI.  'local': this computer
    thinks: bool                    # thinking cannot be switched off
    address: str = field(repr=False)
    settings: Mapping = field(repr=False, compare=False)

    @property
    def name(self) -> str:
        """What its replies are stored under."""
        return f'{self.host or self.label}/{self.model}'


def service_of(settings) -> Service:
    from ..providers import llm_config, reasoning_adapter
    from ..providers.ai_providers import AITransport, transport_for_stage
    settings = copy.deepcopy(dict(settings or {}))
    if llm_config.text_ai_key_missing(settings, 'polish'):
        raise NoService('未配置文字 AI 密钥，请先在设置中填写。')
    # Read the way the provider reads it, so that what is shown is what is asked.
    transport, endpoint = transport_for_stage(settings, 'polish'), llm_config.endpoint_from_settings(settings, 'polish')
    label = str(llm_config.AI_SERVICE_SPECS.get(llm_config.get_active_service(settings), {}).get('label') or endpoint.get('provider') or '')
    model = str(endpoint.get('model') or '')
    if transport is not AITransport.OPENAI_COMPATIBLE:
        return Service(label, model, '', 'account', True, '', settings)
    try:
        llm_config.validate_endpoint(endpoint, '文字 AI')
    except RuntimeError as exc:
        raise NoService(str(exc)) from exc
    address = str(endpoint.get('url') or endpoint.get('base_url') or '')
    host = urlsplit(address).hostname or ''
    off = reasoning_adapter.wire_identity({**endpoint, 'enable_thinking': False, 'reasoning_profile': ''})['capability']
    return Service(label, model, host, 'local' if llm_config._is_loopback_host(host) else 'api',
                   off in ('disable_not_supported', 'disable_mapped_to_low_effort'), address, settings)


def provider_of(service: Service):
    from ..providers.ai_providers import provider_for_stage
    return provider_for_stage(service.settings, 'polish')


@dataclass(frozen=True)
class Price:
    likely: Decimal | None          # None: how much this model writes cannot be told beforehand
    most: Decimal
    currency: str
    checked: str                    # the day somebody looked the tariff up


@dataclass(frozen=True)
class Quote:
    service: Service
    source: Source = field(repr=False)
    key: tuple = field(repr=False)          # ``Captions.key`` of the captions it is about
    requests: tuple[llm.Request, ...] = field(repr=False)
    parts: int                              # how many parts the whole film has
    captions: int                           # different captions in ``requests``
    likely_requests: int
    most_requests: int
    likely_tokens: int | None
    most_tokens: int
    price: Price | None                     # None: nobody checked a price for this model
    ready: 'Reading | None' = field(default=None, repr=False)     # everything was paid for before: nothing to agree to

    @property
    def asked_before(self) -> int:
        """Parts whose replies are kept from an earlier reading."""
        return self.parts - sum(request.stage not in strategies.FOLLOW_UPS for request in self.requests)


def store_path() -> Path:
    from ..runtime_paths import get_runtime_paths
    return get_runtime_paths().user_data_root / 'content-readings.sqlite3'


def quote(source: Source, key: tuple, service: Service, path=None) -> Quote:
    """What reading these captions would take now. Sends nothing."""
    limit = THINKING_LIMIT if service.thinks else llm.REPLY_LIMIT
    with Cache(path or store_path()) as cache:
        requests, reserve, outcome = strategies.rehearse(STRATEGY, source, service.name, cache=cache)
        parts = len(strategies.plan(STRATEGY, source, cache=cache))
        if not requests:
            reading = Reading(outcome.result, service.label, parts)
            reading.keep(cache)
            return Quote(service, source, key, (), parts, 0, 0, 0, 0, 0, None, reading)
    count, most = llm.most_of(requests, reserve, limit)
    reads = sum(request.tokens for request in requests) + reserve
    writes = None if service.thinks else count * llm.REPLY_TOKENS
    captions = len({number for request in requests if request.stage not in strategies.FOLLOW_UPS
                    for number in re.findall(r'^(\d+)\|', request.user, re.M)})
    return Quote(service, source, key, tuple(requests), parts, captions, count, count + SPARE_REQUESTS,
                 None if writes is None else reads + writes, most,
                 _price(service, reads, writes, most, min(most, (count + SPARE_REQUESTS) * limit)))


def _price(service, reads, writes, most, most_written) -> Price | None:
    from ..providers.usage_ledger import price_snapshot
    if service.kind != 'api':
        return None
    now = datetime.now(timezone.utc)
    first, last = (price_snapshot(service.address, service.model, at.isoformat()) for at in (now, now + LONGEST))
    if not (first.get('known') and last.get('known')):
        return None

    def cost(rates, read, written):
        _cached, asked, answered = (Decimal(rate) for rate in rates)
        return (read * asked + written * answered) / 1_000_000
    return Price(None if writes is None else cost(first['rates_high'], reads, writes),
                 max(cost(tariff['rates_high'], most - most_written, most_written) for tariff in (first, last)),
                 first['currency'], first['verified_at'])


def money(amount: Decimal, currency: str) -> str:
    """Rounded up to a cent, so that a limit is never shown smaller than it is."""
    symbol = {'USD': 'US$', 'CNY': '¥'}.get(currency, f'{currency} ')
    return f'{symbol}{amount.quantize(Decimal("0.01"), ROUND_UP)}'


# ---------------------------------------------------------------- the reading

@dataclass
class Spent:
    requests: int
    tokens: int
    cost: Decimal | None            # None: not everything it took has a known price
    currency: str = ''


@dataclass
class Reading:
    """An AI reading, and what it still says after the captions were cut or corrected.

    Captions are recognised by the caption they come from: the first cut on the timeline gives every one of them
    another id. A caption that is gone counts as cut.
    """
    result: Understanding
    label: str                      # the service that read it
    parts: int
    unread: int = 0                 # parts without a usable reply: there it is the rules' reading
    joined: bool = True             # False: the last request failed, so a goal told in two parts may count as two
    stopped: str = ''               # why it ended early
    spent: Spent | None = None

    @property
    def whole(self) -> bool:
        return self.joined and not self.unread

    def keep(self, cache: Cache) -> None:
        cache.put('reading', self.result.project_id, {
            'result': self.result.to_dict(), 'label': self.label, 'parts': self.parts, 'unread': self.unread, 'joined': self.joined})

    def changed(self, captions) -> int:
        """How many of the captions are new or say something else since."""
        seen = {source_cue_id_of(cue.id): _words(cue.text) for cue in self.result.cues}
        return sum(seen.get(source_cue_id_of(cue.id)) != _words(cue.text) for cue in captions.cues)

    def usable(self, captions) -> bool:
        return self.changed(captions) <= len(captions.cues) * STALE

    def reminders(self, captions, marked) -> list[Reminder]:
        now: dict[str, list] = {}
        for cue in captions.cues:
            now.setdefault(source_cue_id_of(cue.id), []).append(cue)
        marked = set(marked)
        gone = [cue.id for cue in self.result.cues
                if all(piece.id in marked for piece in now.get(source_cue_id_of(cue.id), ()))]
        rows = []
        for row in rough_cut.reminders(self.result, gone):
            pieces = {piece.id: piece for cue_id in row.cue_ids for piece in now.get(source_cue_id_of(cue_id), ())}
            because = now.get(source_cue_id_of(row.because), ()) if row.because else ()
            if pieces and bool(row.because) == bool(because):
                rows.append(Reminder(min(piece.start_ms for piece in pieces.values()), tuple(pieces), tuple(_words(piece.text) for piece in pieces.values()),
                                     row.kind, because[0].start_ms if because else -1))
        return sorted(rows, key=lambda row: row.ms)


def _words(text) -> str:
    return ' '.join(str(text).split())


def read(agreed: Quote, cancelled=lambda: False, report=lambda _number: None, path=None) -> Reading:
    """The reading somebody agreed to. ``report`` gets the number of each request before it is sent."""
    from ..providers.usage_ledger import usage_scope, watched
    service, source, numbers = agreed.service, agreed.source, itertools.count(1)
    permit = llm.Permit('用户', agreed.most_requests, agreed.most_tokens)
    with (Cache(path or store_path()) as cache, watched(permit.max_requests) as sent,
          usage_scope(project_id=source.project_id, task_id=uuid.uuid4().hex, task_label=source.title)):
        model = llm.Model(provider_of(service), service.name, timeout=TIMEOUT, cancel_check=cancelled, sent=sent,
                          reply_limit=THINKING_LIMIT if service.thinks else llm.REPLY_LIMIT, on_request=lambda _request: report(next(numbers)))
        outcome = strategies.run(STRATEGY, source, cache=cache, model=model, permit=permit)
        bill = outcome.bill
        costs = [row['cost'] for row in sent]
        known = bool(costs) and all(cost.get('known') for cost in costs)
        unread = sum(stage not in strategies.FOLLOW_UPS for stage in bill.unanswered)
        reading = Reading(outcome.result, service.label, agreed.parts, unread, unread == len(bill.unanswered), bill.stopped, Spent(
            bill.requests, bill.tokens, sum(Decimal(cost['high']) for cost in costs) if known else None, costs[0]['currency'] if known else ''))
        if not cancelled() and unread < agreed.parts:
            reading.keep(cache)
    return reading


def load(project_id: str, path=None) -> Reading | None:
    """The last reading of this project, if this computer has one."""
    path = Path(path or store_path())
    if not path.is_file():
        return None
    with Cache(path) as cache:
        kept = cache.get('reading', project_id)
    try:
        return Reading(Understanding.from_dict(kept['result']), kept['label'], kept['parts'], kept['unread'], kept['joined']) if kept else None
    except (ContractError, KeyError, TypeError):
        return None                     # written by another version: read again rather than guess
