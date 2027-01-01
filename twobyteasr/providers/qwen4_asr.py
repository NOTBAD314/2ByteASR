"""Qwen-Audio-4-ASR: what differs from the Qwen Audio 3.1 Flash request it shares a path and a chunk runner with.

https://help.aliyun.com/zh/model-studio/qwen-audio-4-asr
https://platform.qianwenai.com/docs/api-reference/speech-recognition/qwen-audio-asr/http-api.md (checked 2026-12-31)

The answer lies at the top of the reply (3.1: in ``output``), speakers are asked for with ``diarization_enabled``, and
``acoustic_scene`` says how far the microphone is. The service assumes a meeting room when it is not told; a streamer
speaks into a microphone, so the scene is always sent.

What the reference does not say, seen in all 44 real replies of 2026-12-31:
- ``sentence`` runs from the beginning of the sound to the end of the sentence it names, so a sentence is what a packet
  adds to the one before;
- with speakers on, the word times are the sentence's time divided by letters;
- without, they are measured, but 0.2 s late (against the first sound after silence and against 3.1, WAV and MP3 alike).
"""
from __future__ import annotations

from urllib.parse import urlsplit

from .qwen31_asr import QWEN4 as MODEL, TERMS_HEADING, ASRProtocolError, filetrans_hints

PROVIDER = 'qwen_audio_4'
PATH = '/services/aigc/multimodal-generation/generation'
SCENES = ('near_field', 'far_field')
# The documented addresses name their region; keys were saved under the older ones, which lead to the same account.
SITE_HOSTS = {'cn': 'cn-beijing.maas.qianwenaiapi.com', 'intl': 'ap-southeast-1.maas.qwencloudapi.com'}
REGIONS = ('cn-beijing', 'ap-southeast-1', 'eu-central-1')
CNY_PER_SECOND = {'cn-beijing': .0002, 'ap-southeast-1': .000219, 'eu-central-1': .000219}
PRICE_CHECKED = '2026-12-31'
# One request takes 5 minutes, or 10 MB of Base64. A WAV of 220 s is 9.4 MB.
SECONDS, SECONDS_AS_WAV = 295, 220
MAX_SOUND_BYTES = 7_400_000
CONTEXT_CHARS = 400
HOTWORD_WEIGHT = 4      # what the service recommends to start from
WORDS_TO_JUDGE = 4      # fewer words can be equally long by chance
LATE_MS = 200
NOTHING_SAID = ('ASR_RESPONSE_HAVE_NO_WORDS', 'NO_VALID_FRAGMENT')


def address(url):
    """The official address in ``url`` that offers this model; anything else is an error the window can show."""
    from .api_endpoints import EndpointInputError, parse_dashscope_address
    found = parse_dashscope_address(url)
    if found.region not in REGIONS:
        raise EndpointInputError(f'Qwen-Audio-4-ASR 只在北京、新加坡和法兰克福提供，{found.region_label}没有。')
    return found


def endpoint_url(url):
    return address(url).base_url + PATH


def starting_url(current):
    """The same company the user already uses, else its mainland site."""
    from .api_endpoints import EndpointInputError
    try:
        found = address(current)
    except EndpointInputError:
        found = address(SITE_HOSTS['cn'])
    if found.qwen_site and found.host.startswith('maas.'):
        found = address(SITE_HOSTS[found.qwen_site])
    return found.base_url + PATH


def key_scopes(url):
    """(service, host) under which a key for ``url`` may be saved: its own first, then this company's other entries.

    A key belongs to one company and one region. Nothing is copied; a site's old and new name for the same region count
    as one place.
    """
    from .api_endpoints import QWEN_SITE_HOSTS, EndpointInputError
    try:
        found = address(url)
    except EndpointInputError:
        return []
    names = [found.host]
    if found.qwen_site:
        same = SITE_HOSTS[found.qwen_site], QWEN_SITE_HOSTS[found.qwen_site]
        if found.host in same:
            names += [host for host in same if host != found.host]
    return [(service, host) for service in (PROVIDER, 'qwen_cloud_filetrans', 'qwen31_filetrans', 'qwen_audio_flash', 'fun_flash')
            for host in names]


def options(models):
    """The settings of this model that go out with a request."""
    models = models or {}
    scene = str(models.get('qwen_audio_4_scene') or '')
    return dict(acoustic_scene=scene if scene in SCENES else SCENES[0],
                recording_context=str(models.get('qwen_audio_4_context') or '').strip()[:CONTEXT_CHARS])


def request_hints(endpoint, terms):
    """The glossary as hot words of this request, and once more as a line of context; what did not fit is counted."""
    hints = filetrans_hints(terms)
    hints['vocabulary'] = dict.fromkeys(hints['vocabulary'], HOTWORD_WEIGHT)
    hints['hint_counts']['weight'] = HOTWORD_WEIGHT
    own = str(endpoint.get('recording_context') or '').strip()[:CONTEXT_CHARS]
    if own:
        hints['filetrans_context'].insert(0, {'role': 'user', 'content': [{'type': 'input_text', 'text': own}]})
    return hints


def own_context(endpoint):
    """The lines of context the app wrote itself: a caption that only repeats one was never said.

    The user's own line is not among them. It describes the recording, so somebody may well say it.
    """
    return [part['text'] for message in endpoint.get('filetrans_context') or () for part in message['content']
            if part['text'].startswith(TERMS_HEADING)] if endpoint.get('model') == MODEL else []


def body(endpoint, parameters, sound, kind):
    import base64
    if len(sound) > MAX_SOUND_BYTES:
        raise ASRProtocolError('这一段声音压缩后仍超过服务的 10 MB 上限，没有上传。', 'input_limit')
    data = f'data:audio/{"mpeg" if kind == "mp3" else kind};base64,' + base64.b64encode(sound).decode('ascii')
    parameters = dict(parameters, format=kind)
    if endpoint.get('vocabulary'):
        parameters['vocabulary'] = endpoint['vocabulary']
    messages = [*(endpoint.get('filetrans_context') or ()),
                {'role': 'user', 'content': [{'type': 'input_audio', 'input_audio': {'data': data}}]}]
    return dict(model=MODEL, input={'messages': messages}, parameters=parameters)


def unanswered(error):
    """What a refused stretch leaves behind when asking again cannot help: silence, or the service's content review."""
    if getattr(error, 'http_status', None) not in (None, 400, 422):
        return None  # rate limits and uncertain server errors must keep their retry/ownership semantics
    code = str(getattr(error, 'code', '') or getattr(error, 'category', '') or '')
    if 'datainspection' in code.casefold().replace('_', ''):
        return {'content_blocked': str(error)[:300]}
    # Only a positive service refusal is evidence of silence. Arbitrary error text
    # can quote the same code (for example, a rejected configuration).
    marks = (*NOTHING_SAID, 'SUCCESS_WITH_NO_VALID_FRAGMENT')
    message = getattr(error, 'provider_message', str(error)).strip()
    if code in marks or (code in ('', 'CLIENT_ERROR') and message in marks):
        return {'no_words': NOTHING_SAID[0]}
    return None


def cost(url, seconds):
    try:
        rate = CNY_PER_SECOND[address(url).region]
    except (ValueError, KeyError):
        return {'known': False}
    return dict(known=True, currency='CNY', low=round(rate * seconds, 6), high=round(rate * seconds, 6))


def ranges(audio):
    """Requests in a row without a gap, cut in the quietest second near each border."""
    from . import upload_sound
    from .audio_request_ranges import plan_ranges
    longest = SECONDS if upload_sound.encoder() else SECONDS_AS_WAV
    return plan_ranges(audio, single_seconds=longest, max_seconds=longest - 25, search_seconds=25)


def _letters(text):
    return ''.join(c for c in str(text or '') if c.isalnum()).casefold()


def _after(pieces, count):
    """How many pieces hold the first ``count`` letters, or None when the border lies inside one."""
    for index, piece in enumerate(pieces):
        if count <= 0:
            return index
        count -= len(_letters(piece))
    return len(pieces) if count == 0 else None


def _continues(row, before):
    return (row.get('begin_time') == before.get('begin_time') and row.get('channel_id') == before.get('channel_id')
            and _letters(row.get('text')).startswith(_letters(before.get('text'))))


def _added(row, before):
    """The part of a running sentence that ``before`` did not have yet."""
    text, count = str(row['text']), len(_letters(before['text']))
    if text.startswith(str(before['text'])):
        text = text[len(str(before['text'])):]
    else:
        # Its punctuation changed on the way.
        text = text[_after(text, count):]
        text = text[next((i for i, c in enumerate(text) if c.isalnum()), len(text)):]
    words = row.get('words') or []
    start = _after([word.get('text') for word in words], count)
    words = words[start:] if start is not None else []
    begin = words[0].get('begin_time') if words else before.get('end_time')
    return dict(row, text=text, words=words, begin_time=begin)


def measured(sentences, *, speakers=False):
    """False when the word times are only the sentence's time divided by letters.

    Neighbours then take equally long for each letter: 0.89 to 1.00 of them in real replies with speakers, 0.08 to 0.23
    without. Too few words to tell count as the kind the request asked for.
    """
    equal = pairs = 0
    for row in sentences:
        rates = [(word['end_time'] - word['begin_time']) / max(1, len(str(word.get('text') or '')) + len(str(word.get('punctuation') or '')))
                 for word in row.get('words') or ()
                 if type(word.get('begin_time')) in (int, float) and type(word.get('end_time')) in (int, float)]
        equal += sum(abs(one - two) <= 2 for one, two in zip(rates, rates[1:]))
        pairs += max(0, len(rates) - 1)
    return not speakers if pairs < WORDS_TO_JUDGE - 1 else equal * 2 < pairs


def _on_time(row):
    """Take the lateness out of a sentence whose words were measured; nothing starts before the sound does."""
    at = 0
    for word in row['words']:
        word['begin_time'] = max(at, word['begin_time'] - LATE_MS)
        at = word['end_time'] = max(word['begin_time'] + 10, word['end_time'] - LATE_MS)
    row['begin_time'] = row['words'][0]['begin_time']
    row['end_time'] = max(at, row['end_time'] - LATE_MS)


class Transcript:
    """The sentences of one reply, whether it came whole or as a stream."""

    def __init__(self):
        self.heard = {}
        self.listed = None
        self.text = ''
        self.replies = 0

    def consume(self, packet):
        if not isinstance(packet, dict):
            raise ASRProtocolError('Qwen-Audio-4-ASR 响应不是对象')
        if packet.get('code') not in (None, '', '200', 200):
            raise ASRProtocolError(str(packet.get('message') or packet['code']), str(packet['code']))
        reply = packet
        inner = packet.get('output')
        if isinstance(inner, dict) and not {'sentence', 'sentences', 'text'} & packet.keys():
            reply = inner
        if not {'sentence', 'sentences', 'text'} & reply.keys():
            return
        self.replies += 1
        if _letters(reply.get('text')):
            self.text = str(reply['text'])
        listed = reply.get('sentences')
        if isinstance(listed, list) and listed and all(isinstance(row, dict) for row in listed):
            self.listed = listed
        row = reply.get('sentence')
        if isinstance(row, dict) and _letters(row.get('text')):
            key = row.get('channel_id') or 0, row.get('sentence_id')
            earlier = self.heard.pop(key, None)
            self.heard[key] = earlier if earlier and earlier.get('sentence_end') and row.get('sentence_end') is False else row

    def _sentences(self):
        heard, before = [], None
        rows = list(self.heard.values())
        for row, later in zip(rows, [*rows[1:], None]):
            if later is not None and row.get('sentence_end') is False and _continues(later, row):
                continue  # a draft; the next one has all of it
            part = _added(row, before) if before is not None and _continues(row, before) else row
            before = row
            if _letters(part['text']):
                heard.append(part)
        if self.listed is None:
            return heard
        rows = []
        for row in self.listed:
            twin = next((other for other in heard if _letters(other.get('text')) == _letters(row.get('text'))
                         and other.get('end_time') == row.get('end_time')), None)
            rows.append(dict(row, words=twin.get('words')) if twin and not row.get('words') else row)
        return rows

    def result(self, duration, *, native=False):
        from .filetrans_result import validate_filetrans_result
        if not self.replies:
            raise ASRProtocolError('Qwen-Audio-4-ASR 没有返回识别结果')
        sentences = [dict(row) for row in self._sentences()]
        if any(row.get('sentence_end') is False for row in sentences):
            raise ASRProtocolError('连接已结束，但仍有未完成的句子', 'incomplete_result')
        whole = int(duration * 1000)
        for row in sentences:
            # The compressed sound is a few hundredths of a second longer than the recording.
            if type(row.get('end_time')) in (int, float) and whole < row['end_time'] <= whole + 500:
                row['end_time'] = max(whole, row.get('begin_time') or 0)
        sentences.sort(key=lambda row: (row.get('begin_time') or 0, row.get('end_time') or 0))
        transcript = dict(sentences=sentences, text=self.text)
        repairs = validate_filetrans_result(dict(transcripts=[transcript]), duration)
        segments, words = [], []
        true_times = measured(transcript['sentences'], speakers=native)
        for number, row in enumerate(transcript['sentences']):
            doubt = ('spread_words' if not true_times else
                     'unsettled_words' if any(word.get('fixed') is False for word in row['words']) else '')
            if doubt and row['words']:
                # Not measured: the sentence keeps its own time and a timeline model may do the rest.
                repairs[doubt] = repairs.get(doubt, 0) + len(row['words'])
                row['words'] = []
            elif row['words']:
                _on_time(row)
            part = dict(start=row['begin_time'] / 1000, end=row['end_time'] / 1000, text=row['text'], sentence_id=number,
                        channel_id=0, timestamp_source='qwen4_native_sentence')
            speaker = {} if row.get('speaker_id') is None else dict(speaker=row['speaker_id'])
            segments.append(dict(part, **speaker))
            words += [dict(start=word['begin_time'] / 1000, end=word['end_time'] / 1000,
                           word=word['text'] + word['punctuation'], sentence_id=number, channel_id=0,
                           timestamp_source='qwen4_native_word',
                           **(speaker if word.get('speaker_id') is None else dict(speaker=word['speaker_id'])))
                      for word in row['words']]
        if not segments and not _letters(self.text):
            return {'no_words': NOTHING_SAID[0]}
        text = ''.join(part['text'] for part in segments)
        if _letters(self.text) and len(_letters(text)) < len(_letters(self.text)):
            segments += self._untimed(segments, duration)
            segments.sort(key=lambda part: part['start'])
            repairs['untimed_letters'] = len(_letters(self.text)) - len(_letters(text))
            text = self.text
        return dict(text=text, segments=segments, words=words, protocol='qwen4', timestamp_source='qwen4_native',
                    timing_granularity='word' if words else 'sentence', native_diarization=native,
                    repairs={name: count for name, count in repairs.items() if count})

    def _untimed(self, segments, duration):
        """Text of the reply that no sentence has, in the free time where it stands; it was paid for and is kept."""
        found, at = [], 0
        for part in segments:
            place = self.text.find(part['text'], at)
            if place < 0:
                continue
            found.append((at, place, part))
            at = place + len(part['text'])
        found.append((at, len(self.text), None))
        extra, clock = [], 0.
        for start, stop, part in found:
            text = self.text[start:stop].strip()
            until = part['start'] if part else duration
            if _letters(text) and until - clock >= .1:
                extra.append(dict(start=clock, end=until, text=text, timestamp_source='request_bounds_coarse',
                                  sentence_id=len(segments) + len(extra), channel_id=0))
            elif _letters(text):
                neighbour = part or (segments[-1] if segments else None)
                if neighbour is not None:
                    neighbour['text'] = text + neighbour['text'] if part else neighbour['text'] + text
            clock = part['end'] if part else clock
        return extra
