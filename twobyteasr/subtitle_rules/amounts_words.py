"""English and Korean amounts, and the digits, months and weekdays of six European languages (see ``amounts``)."""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction as F
import re

from .amounts import Page, clock_values, decimal_value, page_period, piece, shared_formats, span, version

HOUR, DAY = 3600, 86400
ONES = dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen'
                ' sixteen seventeen eighteen nineteen'.split(), range(20)))
TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))
SMALL = {**ONES, **TENS}
SCALES = {'hundred': 100, 'thousand': 1000, 'grand': 1000, 'million': 10**6, 'billion': 10**9, 'trillion': 10**12}
ORDINALS = dict(zip('first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth'.split(), range(1, 13)))
_WORD = '|'.join((*sorted(SMALL, key=len, reverse=True), 'hundred', 'thousand', 'million', 'billion', 'trillion'))
WORD_NUMBER = re.compile(rf'\b(?:(?:a|an)[ -](?=hundred|thousand|million|billion|trillion))?(?:{_WORD})(?:[ -]+(?:and[ -]+)?(?:{_WORD}))*\b', re.I)
DIGIT = re.compile(r'(?<![A-Za-z\u00c0-\u052f0-9_.])\d+(?:[.,\u2060]\d+)*')

UNITS = {
    'en': (('dur', HOUR, r'hours?|hrs?|h'), ('dur', 60, r'minutes?|mins?'), ('dur', 1, r'seconds?|secs?|s'), ('dur', DAY, r'days?'),
           ('dur', 7 * DAY, r'weeks?'), ('months', 1, r'months?'), ('months', 12, r'years?|yrs?'), ('months', 120, r'decades?'),
           ('months', 1200, r'centur(?:y|ies)')),
    'it': (('dur', HOUR, r'or[ae]'), ('dur', 60, r'minut[oi]'), ('dur', 1, r'second[oi]'), ('dur', DAY, r'giorn[oi]'), ('dur', 7 * DAY, r'settiman[ae]'),
           ('months', 1, r'mes[ei]'), ('months', 12, r'ann[oi]')),
    'es': (('dur', HOUR, r'horas?'), ('dur', 60, r'minutos?'), ('dur', 1, r'segundos?'), ('dur', DAY, r'días?'), ('dur', 7 * DAY, r'semanas?'),
           ('months', 1, r'mes(?:es)?'), ('months', 12, r'años?')),
    'pt': (('dur', HOUR, r'horas?'), ('dur', 60, r'minutos?'), ('dur', 1, r'segundos?'), ('dur', DAY, r'dias?'), ('dur', 7 * DAY, r'semanas?'),
           ('months', 1, r'mês|meses'), ('months', 12, r'anos?')),
    'fr': (('dur', HOUR, r'heures?'), ('dur', 60, r'minutes?'), ('dur', 1, r'secondes?'), ('dur', DAY, r'jours?'), ('dur', 7 * DAY, r'semaines?'),
           ('months', 1, r'mois'), ('months', 12, r'ans?|années?')),
    'de': (('dur', HOUR, r'Stunden?'), ('dur', 60, r'Minuten?'), ('dur', 1, r'Sekunden?'), ('dur', DAY, r'Tag(?:en?)?'), ('dur', 7 * DAY, r'Wochen?'),
           ('months', 1, r'Monat(?:en?)?'), ('months', 12, r'Jahr(?:en?)?')),
    'ru': (('dur', HOUR, r'час(?:а|ов)?'), ('dur', 60, r'минут[аы]?'), ('dur', 1, r'секунд[аы]?'), ('dur', DAY, r'день|дня|дней'),
           ('dur', 7 * DAY, r'недел[юяиь]'), ('months', 1, r'месяц(?:а|ев)?'), ('months', 12, r'год[а]?|лет')),
}
MONTHS = {
    'en': 'january february march april may june july august september october november december',
    'it': 'gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre',
    'es': 'enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre',
    'pt': 'janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro',
    'fr': 'janvier février mars avril mai juin juillet août septembre octobre novembre décembre',
    'de': 'januar februar märz april mai juni juli august september oktober november dezember',
    'ru': 'январ[ьяе] феврал[ьяе] март[ае]? апрел[ьяе] ма[йяе] июн[ьяе] июл[ьяе] август[ае]? сентябр[ьяе] октябр[ьяе] ноябр[ьяе] декабр[ьяе]',
}
WEEKDAYS = {
    'en': 'monday tuesday wednesday thursday friday saturday sunday', 'it': 'lunedì martedì mercoledì giovedì venerdì sabato domenica',
    'es': 'lunes martes miércoles jueves viernes sábado domingo', 'pt': 'segunda-feira terça-feira quarta-feira quinta-feira sexta-feira sábado domingo',
    'fr': 'lundi mardi mercredi jeudi vendredi samedi dimanche', 'de': 'montag dienstag mittwoch donnerstag freitag samstag sonntag',
    'ru': 'понедельник вторник сред[ау] четверг пятниц[ау] суббот[ау] воскресенье',
}
PERCENT = re.compile(r'\s?(?:%|percent\b|per cent\b|per cento\b|prozent\b|pour ?cents?\b|por ?cientos?\b|por ?centos?\b|процент\w*|퍼센트|프로(?![가-힣]))\s?(?P<off>off\b|discount\b)?', re.I)
CURRENCY = (('USD', r'US\$|\$|USD|(?:US )?dollars?|bucks|dollari|dollaro|d[oó]lares?|dólar|Dollar|доллар\w*|달러'),
            ('EUR', r'€|EUR|euros?|евро|유로'), ('GBP', r'£|GBP|(?:British )?pounds?|sterline|libras?|livres?|Pfund|фунт\w*|파운드'),
            ('JPY', r'JPY|yens?|ienes?|иен\w*|엔'), ('CNY', r'CNY|RMB|yuan(?:e?s)?|renminbi|юан\w*|위안'), ('KRW', r'₩|KRW|won|вон|원'),
            ('HKD', r'HK\$|HKD'), ('TWD', r'NT\$|TWD'), ('CAD', r'CA\$|CAD'), ('AUD', r'AU\$|AUD'), ('RUB', r'₽|RUB|rubles?|рубл\w*|루블'), ('?', r'¥'))
# "Bucks" may be any dollar; a translation writes 块.
LOOSE_MONEY = re.compile(r'\s?bucks\b', re.I)
_MONEY = '|'.join(f'(?P<{code if code != "?" else "ANY"}>{pattern})' for code, pattern in sorted(
    CURRENCY, key=lambda row: row[0] not in ('HKD', 'TWD', 'CAD', 'AUD')))
MONEY_AFTER = re.compile(rf'[ \t]?(?:{_MONEY})(?![A-Za-zА-я])', re.I)
MONEY_BEFORE = re.compile(rf'(?P<s>-)?(?<![^\W\d_])(?:{_MONEY})\s?$', re.I)
SCALE_WORDS = {
    'en': ((r'hundred', 100), (r'thousand|grand', 1000), (r'million|mil\b|mn', 10**6), (r'billion|bn', 10**9), (r'trillion', 10**12)),
    'it': ((r'mila', 1000), (r'milion[ei]', 10**6), (r'miliard[oi]', 10**9)), 'es': ((r'mil', 1000), (r'mill[oó]n(?:es)?', 10**6)),
    'pt': ((r'mil', 1000), (r'milh(?:ão|ões)', 10**6), (r'bilh(?:ão|ões)', 10**9)),
    'fr': ((r'mille', 1000), (r'millions?', 10**6), (r'milliards?', 10**9)),
    'de': ((r'tausend', 1000), (r'million(?:en)?|mio\.?', 10**6), (r'milliarden?|mrd\.?', 10**9)),
    'ru': ((r'тысяч[аи]?|тыс\.?', 1000), (r'миллион(?:а|ов)?|млн\.?', 10**6), (r'миллиард(?:а|ов)?|млрд\.?', 10**9)),
}
# "20 pounds" is money or a weight; the words around it often say which. After "lost" it may be a bet.
_POUNDS = re.compile(r'\s?pounds?\b', re.I)
_WEIGHT_BEFORE = re.compile(r"\b(?:weigh(?:s|ed|ing)?|lift(?:s|ed|ing)?|bench(?:ed|ing)?|deadlift(?:s|ed|ing)?)\b[^.,!?]{0,20}$", re.I)
_BODY_BEFORE = re.compile(r"\b(?:los[et]|losing|gain(?:ed|ing)?|dropped|shed|put on)\b[^.,!?]{0,20}$", re.I)
_WEIGHT_AFTER = re.compile(r'\s?(?:of\b|heav(?:y|ier)|overweight|lighter|bags?\b|weights?\b|dumbbells?\b|fish\b|dog\b|cat\b|baby\b|hammer\b)', re.I)
_PAID = re.compile(r"\b(?:cost|costs|paid|pay|pays|worth|price[ds]?|spen[dt]|donat\w+|charge[ds]?|owe[ds]?|bet|won|earn(?:ed|s)?|quid)\b", re.I)
LATIN_SCALE = re.compile(r'(?P<unit>[kKMBT])(?![A-Za-z0-9]| (?:run|race)\b)')          # a 5k run is five kilometres
MEASURE = (('m~', F('1609.344'), r'miles?'), ('m~', F('0.3048'), r'feet|foot|ft'), ('m~', F('0.0254'), r'inch(?:es)?'), ('kg~', F('0.4536'), r'lbs?'),
           ('m', 1000, r'km|kilomet(?:er|re)s?|kilometri|kilómetros?'), ('m', F(1, 100), r'cm|centimet(?:er|re)s?'), ('m', 1, r'm|met(?:er|re)s?|metri|metros?'),
           ('kg', 1, r'kg|kilos?|kilograms?'), ('kg', F(1, 1000), r'g|grams?'), ('kg', 1000, r't|tons?|tonnes?'))


_VALUES = (*range(2, 13), 15, 20, 30, 40, 50, 100, 1000)
WORDS = {language: tuple(zip(_VALUES, words.split())) for language, words in {
    'it': 'due tre quattro cinque sei sette otto nove dieci undici dodici quindici venti trenta quaranta cinquanta cento mille',
    'es': 'dos tres cuatro cinco seis siete ocho nueve diez once doce quince veinte treinta cuarenta cincuenta cien mil',
    'pt': 'dois|duas três quatro cinco seis sete oito nove dez onze doze quinze vinte trinta quarenta cinquenta cem mil',
    'fr': 'deux trois quatre cinq six sept huit neuf dix onze douze quinze vingt trente quarante cinquante cent mille',
    'de': 'zwei drei vier fünf sechs sieben acht neun zehn elf zwölf fünfzehn zwanzig dreißig vierzig fünfzig hundert tausend',
    'ru': 'дв[аеу]\\w* тр(?:и|ёх|ех) четыре\\w* пят[ьи] шест[ьи] сем[ьи] восемь девят[ьи] десят[ьи] одиннадцать двенадцать пятнадцать'
          ' двадцать тридцать сорок пятьдесят сто тысяча',
}.items()}


def _set(*rows):
    return tuple((re.compile(pattern, re.I), frozenset((kind, F(value)) for kind, value in readings), cls)
                 for pattern, readings, cls in rows)


EN_WORDS = _set(
    (r'\bhigh[- ]five\b|\bgive me five\b|\btake five\b|\btwo birds(?: with)? one stone\b|\btwo cents\b|\bsecond (?:thought|to none|nature|hand)\b', [], ''),
    (r'\bone in a million\b', [('ratio', F(1, 10**6))], ''), (r'\bthanks a million\b|\ba thousand (?:apologies|thanks)\b', [], ''),
    (r'\bhalloween\b', [('month', 10), ('day', 31)], ''),
    (r'\baround the clock\b|\bday and night\b|\btwenty[- ]four[- ]seven\b', [('always', 1)], ''),
    (r'\bfifty[- ]fifty\b', [('ratio', F(1, 2))], ''),
    (r'\bone more time\b|\bonce more\b|\bonce again\b|\bone last time\b', [('n', 1)], 'times'),
    (r'\bonce\b|\bone time\b', [('n', 1)], 'times'), (r'\bone another\b|\bno one\b|\banyone\b|\bsomeone\b|\beveryone\b|\bone of a kind\b|\bone day\b(?! after)', [], ''),
    (r'\bnumber one\b|\bno\. ?1\b|\bchampions?\b|\bwinner\b|\bfirst place\b|\bfirst\b(?! \d)|\b1st\b', [('ord', 1), ('n', 1)], ''),
    (r'\brunner[- ]up\b|\banother\b|\bthe other\b', [('ord', 2)], ''),
    (r'\balone\b|\bsolo\b|\bby (?:my|your|him|her)self\b|\bsingle\b|\bone-on-one\b', [('n', 1)], ''),
    (r'\bboth\b|\bpair\b|\bcouple\b(?! (?:of )?(?:days|hours|weeks|months|years|minutes))|\bduo\b', [('n', 2)], ''), (r'\btrio\b', [('n', 3)], ''), (r'\bdouble\b', [('ratio', 2), ('n', 2)], ''),
    (r'\bcompletely\b|\btotally\b|\babsolutely\b|\bdefinitely\b|\bentirely\b', [('ratio', 1)], ''),
    (r'\b(?:all|whole|entire) day\b(?: long)?', [('dur', DAY)], ''), (r'\ball year(?: round)?\b', [('months', 12)], ''),
    (r'\bnew year\'?s day\b', [('month', 1), ('day', 1)], ''), (r'\bchristmas eve\b', [('month', 12), ('day', 24)], ''),
    (r'\bchristmas\b', [('month', 12), ('day', 25)], ''), (r'\bnew year\'?s eve\b', [('month', 12), ('day', 31)], ''),
    (r'\bnoon\b|\bmidday\b', [('clock', 720)], ''), (r'\bmidnight\b', [('clock', 0)], ''),
    (r'\b(?:a|per|every|each) day\b(?! and a half)|\bdaily\b', [('dur', DAY)], ''), (r'\b(?:a|per|every|each) week\b(?! and a half)|\bweekly\b', [('dur', 7 * DAY)], ''),
    (r'\b(?:a|per|every|each) month\b(?! and a half)|\bmonthly\b', [('months', 1)], ''), (r'\b(?:a|per|every|each) year\b(?! and a half)|\byearly\b', [('months', 12)], ''),
    (r'\b(?:an|per|every|each) hour\b(?! and a half)', [('dur', HOUR)], ''), (r'\b(?:a|per|every|each) minute\b(?! and a half)', [('dur', 60)], ''),
    (r'\bbest of three\b', [('best of', 3), ('n', 3)], ''), (r'\bbest of five\b', [('best of', 5), ('n', 5)], ''),
    (r'\ba (?:hour|day|week|month|year|minute|second|moment)\b(?! and a half)|\ban hour\b(?! and a half)', [], ''),
    (r'\bhalf[- ](?:decent|way|time|hearted|baked)\b|\bone\'s\b|\bthis one\b|\bthat one\b|\bwhich one\b|\bthe one\b', [], ''),
)
KO_WORDS = _set(
    (r'24시간 ?(?:내내|풀가동|영업)|연중무휴', [('always', 1)], ''), (r'반반|오십 ?대 ?오십', [('ratio', F(1, 2))], ''),
    (r'절반|반값', [('ratio', F(1, 2)), ('pay', F(1, 2))], ''), (r'한 ?번 ?더|다시 ?한 ?번|또 ?한 ?번', [('n', 1)], 'times'),
    (r'혼자|홀로|솔로', [('n', 1)], 'person'), (r'둘이|단둘|커플|콤비', [('n', 2)], 'person'), (r'양쪽|양손|둘 ?다', [('n', 2)], ''), (r'(?<!\d)1위(?!안|원)|일등|우승', [('ord', 1), ('n', 1)], ''),
    (r'하루 ?종일|온종일|종일', [('dur', DAY)], ''), (r'정오', [('clock', 720)], ''), (r'자정', [('clock', 0)], ''),
    (r'설날', [('month', 1), ('day', 1)], ''), (r'크리스마스 ?이브', [('month', 12), ('day', 24)], ''), (r'크리스마스|성탄절', [('month', 12), ('day', 25)], ''),
    (r'완전히?|전부|무조건|확실히', [('ratio', 1)], ''), (r'두 ?배|더블', [('ratio', 2)], ''), (r'한잔|한참|한편|한마디|한동안|한꺼번에|일단|일부|이번|저번|요번|첫|처음', [], ''),
)
KO_PERIODS = {**dict.fromkeys(('오전', '아침', '새벽'), 'am'), **dict.fromkeys(('오후', '저녁'), 'pm'), '낮': 'noon', '점심': 'noon', **dict.fromkeys(('밤', '한밤중', '심야'), 'night')}
KO_PERIOD_BEFORE = re.compile('(?P<p>' + '|'.join(sorted(KO_PERIODS, key=len, reverse=True)) + r')(?:에|쯤|,|\s){0,2}$')
KO_NATIVE = {'하나': 1, '한': 1, '둘': 2, '두': 2, '셋': 3, '세': 3, '넷': 4, '네': 4, '다섯': 5, '여섯': 6, '일곱': 7, '여덟': 8, '아홉': 9}
KO_TENS = {'열': 10, '스물': 20, '스무': 20, '서른': 30, '마흔': 40, '쉰': 50, '예순': 60, '일흔': 70, '여든': 80, '아흔': 90}
KO_DIGITS = dict(zip('영공일이삼사오육칠팔구', (0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9)))
KO_UNITS = {'십': 10, '백': 100, '천': 1000, '만': 10**4, '억': 10**8, '조': 10**12}
_KO_NATIVE = '|'.join(sorted(KO_NATIVE, key=len, reverse=True))
_KO_TENS = '|'.join(sorted(KO_TENS, key=len, reverse=True))
KO_AFTER = (r'\s?(?:글자|단어|문장|마디|번째|번|명|사람|분(?=이|만|의|께|\s)|개월|개|시간|시|살|마리|달|주|잔|병|권|장|대|판|층|가지|곳|군데|배|줄|켤레|벌|송이|그루|채|척|자루|통|팀|쌍|발|방|점|등|위|라운드|바퀴|세트|연차|뽑)')
KO_NUMBER = re.compile(rf'(?<![가-힣])(?:(?:{_KO_TENS})\s?(?:{_KO_NATIVE})?|(?:{_KO_NATIVE}))(?={KO_AFTER}|\s*$|[,.!?~\s])')
KO_SINO = re.compile(r'(?<![가-힣])(?:[일이삼사오육칠팔구]?[십백천만억조][일이삼사오육칠팔구십백천만억조]*|[영공일이삼사오육칠팔구])(?=\s?(?:월|년|일(?![가-힣])|분|초|원|달러|엔|위안|퍼센트|프로|할|개월|주|층|번|점|회|인분|명|개|킬로|미터|세(?![가-힣])|위|등|배|만|억))')
KO_LONG = re.compile(r'(?<![가-힣])[일이삼사오육칠팔구]?[십백천만억조][일이삼사오육칠팔구십백천만억조]{2,}')
KO_TAIL = re.compile(r'(?![가-힣])|이(?=네|야|에|다|고|지|라|나|\s|$)|인|입니다|은|을|의|정도|쯤|까지|부터|보다|도|\s?(?:월|년|일|분|초|원|달러|엔|위안|퍼센트|프로|명|개|번|점|회|층|킬로|미터|등|위|배)')
KO_COUNTERS = (('person', r'명|사람|인(?!분|간|기|생)'), ('times', r'번(?!째)|회(?!의|사)'), ('age', r'살|세(?![가-힣])'), ('floor', r'층'), ('', r'개|마리|권|장|대|판|잔|병|점|가지|곳|군데|줄|벌|통|팀|쌍|발|방|라운드|세트|연차|뽑'))


def _western(raw: str) -> list[F]:
    """Word numerals; "one two three" lists numbers, "nineteen ninety-eight" is a year."""
    words = [word for word in re.split(r'[ -]+', raw.lower()) if word != 'and']
    if words[0] in ('a', 'an'):
        words[0] = 'one'
    groups, current = [], []
    for word in words:                                      # split where a number cannot go on
        last = current[-1] if current else None
        if last is not None and word in SMALL and last in SMALL and not (last in TENS and 0 < SMALL[word] < 10):
            groups.append(current)
            current = []
        current.append(word)
    groups.append(current)
    values = []
    for group in groups:
        total = part = 0
        for word in group:
            if word in SMALL:
                part += SMALL[word]
            elif word == 'hundred':
                part = (part or 1) * 100
            else:
                total += (part or 1) * SCALES[word]
                part = 0
        values.append(F(total + part))
    if len(values) == 2 and values[0] in range(11, 22) and 10 <= values[1] <= 99:
        return [values[0] * 100 + values[1]]
    return values


def _tail(page: Page, text: str, at: int, value: F, *, weight=2, start=0, code=(), year=False) -> int:
    """Classify a number whose numeral ends at ``at``; returns the end of the amount."""
    language, face = page.language, (value,)

    minus = re.compile(r'(?:\b(?:minus|negative)\s|(?<![\w)\]%.])-)$', re.I).search(text, max(0, start - 24), start)

    def put(until, readings, **rest):
        at, own = start, {'weight': weight, 'face': face, **rest}
        if minus and not own.get('parts') and all(kind in ('n', 'ratio', 'm', 'kg') or kind.startswith('money') for kind, _ in readings):
            at, readings = minus.start(), {(kind, -value) for kind, value in readings}
            own['face'] = tuple(-value for value in own['face'])
        page.add(at, until, readings, **own)
        return until

    half = re.compile(r'\s(?:and a half|e mezz[oa]|y medi[oa]|e mei[oa]|et demie?|einhalb|с половиной)\b', re.I).match(text, at)
    if half:
        value, at = value + F(1, 2), half.end()
    if hit := PERCENT.match(text, at):
        readings = {('ratio', value / 100)}
        if hit['off']:
            readings.add(('pay', 1 - value / 100))
        return put(hit.end(), readings)
    before, after = MONEY_BEFORE.search(text, max(0, start - 24), start), MONEY_AFTER.match(text, at)
    if before or after:
        codes = []
        for hit in (before, after):
            if hit:
                codes.append(next(key for key, found in hit.groupdict().items() if found and key != 's'))
        sign = -1 if before and before['s'] else 1
        kinds = {'money:' + ('?' if code == 'ANY' else code) for code in codes}
        if codes == ['ANY'] and not after:                          # ¥ is yen or yuan
            return put(at, {(kind, value) for kind in ('money:JPY', 'money:CNY', 'money:?')}, weight=2)
        if before:
            start = before.start()
        end = after.end() if after else at
        if codes == ['GBP'] and not before and _POUNDS.match(text, at):
            near, weight_of = text[max(0, start - 40):start], ('kg~', value * F('0.4536'))
            if _WEIGHT_BEFORE.search(near) or _WEIGHT_AFTER.match(text, end):
                return put(end, {weight_of}, weight=2)
            if not _PAID.search(text):
                return put(end, {weight_of, ('money:?' if _BODY_BEFORE.search(near) else 'money:GBP', value)}, weight=2)
        if after and LOOSE_MONEY.match(text, at):
            return put(end, {('money:USD', value), ('money:?', value)}, weight=2)
        return put(end, {(kind, value * sign) for kind in kinds} if len(kinds) == 1 else {('money:conflict', value)}, weight=2)
    if language == 'en' and value.denominator == 1 and 0 <= value <= 12:
        if hit := re.compile(r"\s?o'?clock\b", re.I).match(text, at):
            period, _, end = page_period(page, start, hit.end())
            return put(end, clock_values(int(value), 0, period), weight=2)
        period, _, end = page_period(page, start, at)
        if period and end > at:
            return put(end, clock_values(int(value), 0, period), weight=2)
    if hit := re.compile(r'\s?×').match(text, at):
        return put(hit.end(), {('ratio', value), ('n', value)})
    if language == 'en' and (hit := re.compile(r'[- ]?(?:times|x|fold)\b(?=[ -]\w+er\b|\s(?:more|as|the|less)\b)|x\b|×|-?fold\b', re.I).match(text, at)):
        return put(hit.end(), {('ratio', value), ('n', value)})
    if language == 'en' and (hit := re.compile(r'(?:st|nd|rd|th)\b', re.I).match(text, at)):
        return put(hit.end(), {('ord', value)} | ({('day', value)} if 1 <= value <= 31 else set()))
    if hit := re.compile(r'[- ]?(?:years?|yrs?)[- ]old\b', re.I).match(text, at) if language == 'en' else None:
        return put(hit.end(), {('n', value)}, cls='age')
    for kind, size, pattern in (*UNITS.get(language, ()), ('dur', 1, 's|sec|с'), ('dur', 60, 'min'), ('dur', HOUR, 'h')):
        if hit := re.compile(rf'[- ]?(?:{pattern})\b', re.I).match(text, at):
            end, total, parts = hit.end(), value * size, [piece(kind, value * size)]
            if language == 'en' and (more := re.compile(r'\sand a half\b', re.I).match(text, end)):
                total, end = total + F(size, 2), more.end()
            follow = re.compile(r'\s(?:and\s|e\s|y\s|et\s|und\s|и\s)?(\d+|[a-z]+)[- ]?([^\W\d]+)', re.I).match(text, end) if size > 1 else None
            if follow and (follow[1].isdecimal() or follow[1].casefold() in SMALL and language == 'en'):
                number = F(int(follow[1])) if follow[1].isdecimal() else F(SMALL[follow[1].casefold()])
                for kind2, size2, pattern2 in UNITS[language]:
                    if kind2 == kind and size2 < size and re.fullmatch(pattern2, follow[2], re.I):
                        parts.append(piece(kind, number * size2))
                        total, end = total + number * size2, follow.end()
                        break
            return put(end, {(kind, total)}, parts=tuple(parts) if len(parts) > 1 else (), face=face if len(parts) == 1 else (),
                       weight=min(weight, 0) if value == 1 and total == size and weight < 2 else 2)
    if language == 'en' and (hit := re.compile(r'\s?nights?\b', re.I).match(text, at)):
        return put(hit.end(), {('n', value), span(value * DAY)}, cls='night')
    for kind, size, pattern in MEASURE:
        if hit := re.compile(rf'\s?(?:{pattern})\b').match(text, at):
            return put(hit.end(), {(kind, value * size)})
    if language == 'en' and value >= 50 and (hit := re.compile(r'\s?degrees\b(?! celsius| centigrade)', re.I).match(text, at)):
        return put(hit.end(), {('n', value), ('n', F(round((value - 32) * 5 / 9)))})
    if language == 'en' and (hit := re.compile(r'\s(?:(wins?|victor(?:y|ies))|(?:loss(?:es)?|defeats?))\b', re.I).match(text, at)):
        return put(hit.end(), {('n', value)}, cls='win' if hit[1] else 'loss')
    cls = ''
    if hit := re.compile(r'\s(?:more |other |of (?:us|them|you)\b)?(?:(people|persons?|guys|players?|men|women|kids|friends|girls|boys)|(times?)|(floors?))?\b', re.I).match(text, at) if language == 'en' else None:
        cls = 'person' if hit[1] or 'of' in hit.group() else 'times' if hit[2] else 'floor' if hit[3] else ''
        at = hit.end() if cls else at
    if name := re.compile(r'[A-Za-z]+[A-Za-z0-9]*').match(text, at):                             # 60fps, 3D, 2ByteASR
        return put(name.end(), {('n', value), ('code', text[start:name.end()].casefold())}, weight=min(weight, 1), bare=True)
    readings = {('n', value), *code}
    if year and value.denominator == 1 and 1000 <= value <= 2999:
        readings.add(('year', value))
    return put(at, readings, cls=cls, bare=not cls)


def _digits(page: Page) -> None:
    text, language = page.text, page.language
    for hit in DIGIT.finditer(text):
        start, end, raw = *hit.span(), hit.group()
        if not page.free(start, end):
            continue
        rest = ''
        if ',' in raw and language in ('en', 'ko') and not re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?', raw):
            raw, rest = raw.split(',', 1)
            end = start + len(raw)
        value = decimal_value(raw, language)
        if value is None:
            continue
        code, grouped = version(text, start, end, raw), ',' in raw or '.' in raw
        if language == 'en' and (grand := re.compile(r'\s?grand\b(?! (?!less)\w+s\b)', re.I).match(text, end)):
            _grand(page, start, grand.end(), value)
            continue
        for pattern, size in SCALE_WORDS.get(language, ()):
            if scale := re.compile(rf'[ -]?(?:{pattern})(?![^\W\d_])', re.I).match(text, end):
                value, end, grouped = value * size, scale.end(), True
                break
        else:
            if language == 'ko':
                value, end = _korean_scale(page, value, end)
                if name := re.compile(r'[A-Za-z]+[A-Za-z0-9]*').match(text, end):              # 1.5B, 60fps, 3D
                    if not re.fullmatch(r'k?m|cm|k?g|(?i:won|usd|krw|jpy)', name.group()):
                        scale = {'k': 1000, 'm': 10**6, 'b': 10**9, 't': 10**12}.get(name.group().casefold(), 1)
                        page.add(start, name.end(), {('n', value), ('n', value * scale), ('code', text[start:name.end()].casefold())}, weight=1, face=(value,), bare=True)
                        continue
            elif scale := LATIN_SCALE.match(text, end):
                code = (('code', (raw + scale['unit']).casefold()),)
                value, end, grouped = value * {'k': 1000, 'm': 10**6, 'b': 10**9, 't': 10**12}[scale['unit'].casefold()], scale.end(), True
        if language == 'ko':
            _korean_unit(page, start, end, value)
        else:
            _tail(page, text, end, value, start=start, code=code, year=not grouped)
        while rest:
            start, (raw, _, rest) = end + 1, rest.partition(',')
            end = start + len(raw)
            page.add(start, end, {('n', F(raw))}, face=(F(raw),), bare=True)


def _grand(page: Page, start: int, end: int, value: F) -> None:
    """Five grand: five thousand, nearly always dollars."""
    page.add(start, end, {(kind, value * 1000) for kind in ('money:USD', 'money:?', 'n')}, face=(value * 1000,))


def _korean_scale(page, value, end):
    while hit := re.compile(r'\s?([십백천]?[만억조]|[백천])(?!\w*째)').match(page.text, end):
        size = 1
        for char in hit[1]:
            size *= KO_UNITS[char]
        value, end = value * size, hit.end()
        more = re.compile(r'\s?(\d+)([백천]?[만억]?)').match(page.text, end)
        low = int(more[1]) if more else 0
        for char in more[2] if more else '':
            low *= KO_UNITS[char]
        if not more or low >= size:
            break
        value, end = value + low, more.end()
        break
    return value, end


def _korean_unit(page: Page, start: int, end: int, value: F, *, weight=2) -> None:
    text, face = page.text, (value,)

    def at(pattern):
        return re.compile(r'\s?(?:' + pattern + ')').match(text, end)

    minus = re.compile(r'(?:(?:영하|마이너스)\s?|(?<![\w)\]%.])-)$').search(text, max(0, start - 24), start)

    def put(until, readings, **rest):
        begin = start
        if minus and not rest.get('parts') and all(kind in ('n', 'ratio', 'm', 'kg') for kind, _ in readings):
            begin, readings = minus.start(), {(kind, -found) for kind, found in readings}
            rest['face'] = tuple(-found for found in rest.get('face', face))
        page.add(begin, until, readings, **{'weight': weight, 'face': face, **rest})

    off = re.compile(r'\s?(?:할인|세일|디씨|DC|오프)', re.I)
    if hit := PERCENT.match(text, end):
        return put(hit.end(), {('ratio', value / 100), *([('pay', 1 - value / 100)] if hit['off'] or off.match(text, hit.end()) else [])})
    if re.search(r'제\s?$', text[max(0, start - 24):start]):
        hit = at(r'장|화|회|부|막|편|권|차|기|번')
        return put(hit.end() if hit else end, {('ord', value)}, weight=2, cls='times' if hit and hit.group().strip() in '회차번' else '')
    if hit := at(r'할(?!\w)(?P<off>\s?할인)?|할(?=인|이|을|의|\s)'):
        return put(hit.end(), {('ratio', value / 10), *([('pay', 1 - value / 10)] if hit['off'] or off.match(text, hit.end()) else [])})
    if hit := at(r'분의\s?(\d+|[일이삼사오육칠팔구십])'):
        part = F(int(hit[1])) if hit[1].isdecimal() else F(KO_DIGITS.get(hit[1], 10))
        if value:
            return put(hit.end(), {('ratio', part / value)}, face=(value, part), parts=(piece('n', value), piece('n', part)))
    before, after = MONEY_BEFORE.search(text, max(0, start - 24), start), re.compile(rf'\s?(?:{_MONEY})(?!래|인(?!\s|데|지|가|$)|숭|드)', re.I).match(text, end)
    if before or after:
        hit = after or before
        code = next(key for key, found in hit.groupdict().items() if found and key != 's')
        page.add(before.start() if before else start, after.end() if after else end, {('money:' + ('?' if code == 'ANY' else code), value)}, face=face)
        return None
    if (hit := at(r'시(?!간|대|즌|작|도|리)')) and value.denominator == 1 and value <= 29:
        until, minute = hit.end(), 0
        if more := re.compile(r'\s?(?:(\d{1,2}|[일이삼사오육칠팔구십]+)분|(반))').match(text, until):
            minute = 30 if more[2] else int(more[1]) if more[1].isdecimal() else int(_sino(more[1]) or 0)
            until = more.end()
        period, begin, until = page_period(page, start, until)
        page.add(begin, until, clock_values(int(value), minute % 60, period), face=(value, F(minute)) if minute else face,
                 parts=(piece('n', value), piece('n', minute)) if minute else ())
        return None
    for kind, size, pattern in (('dur', HOUR, r'시간(?!표|대)'), ('dur', 60, r'분(?!\w*째|의|홍)'), ('dur', 1, r'초(?!등|반)'), ('dur', 7 * DAY, r'주(?:간|일)?(?!인|문|년)'),
                                ('months', 1, r'(?:개월|달(?!러))'), ('months', 12, r'년(?!생|대|차|째)')):
        if hit := at(pattern):
            if kind == 'months' and size == 12 and value.denominator == 1 and value >= 1000:
                return put(hit.end(), {('year', value)})
            total, until, parts = value * size, hit.end(), [piece(kind, value * size)]
            if half := re.compile(r'\s?반(?=[^가-힣]|$|이|인|입|에|을|은|만|동|정|쯤|까|부|걸|짜)').match(text, until):
                total, until = total + F(size, 2), half.end()
            elif kind == 'dur' and size > 1 and (more := re.compile(r'\s?(\d+)(분|초)').match(text, until)):
                parts.append(piece(kind, int(more[1]) * (60 if more[2] == '분' else 1)))
                total, until = total + parts[-1].face[0], more.end()
            return put(until, {(kind, total)}, parts=tuple(parts) if len(parts) > 1 else (), face=face if len(parts) == 1 else (),
                       weight=0 if weight < 2 and value == 1 and total == size else 2)
    if (hit := at(r'월(?!급|요)')) and 1 <= value <= 12:
        return put(hit.end(), {('month', value)}, weight=2)
    if (hit := at(r'일(?!\w*째|반|단|등|본)(?:간)?')) and value <= 366:
        return put(hit.end(), {span(value * DAY)} if hit.group().endswith('간') or value > 31 else {('day', value), span(value * DAY)}, weight=2)
    if hit := at(r'번째|째|위(?![가-힣]*치)|등(?!장|록|급)|회차|화(?![가-힣])|장(?=에|은|을|이|\s|$)|부(?=작|에)'):
        return put(hit.end(), {('ord', value), *([] if '째' in hit.group() else [('n', value)])})
    if hit := at(r'배(?![가-힣]*[송달경])'):
        return put(hit.end(), {('ratio', value)})
    if hit := at(r'점'):
        return put(hit.end(), {('n', value), ('point', value)})
    for cls, pattern in KO_COUNTERS:
        if hit := at(pattern):
            return put(hit.end(), {('n', value)}, cls=cls)
    for kind, size, pattern in (('m', 1000, r'킬로미터|km'), ('m', F(1, 100), r'센티(?:미터)?|cm'), ('m', 1, r'미터|m\b'), ('kg', 1, r'킬로(?:그램)?|kg'), ('kg', F(1, 1000), r'그램|g\b')):
        if hit := at(pattern):
            return put(hit.end(), {(kind, value * size)})
    return put(end, {('n', value)}, bare=True)


def _sino(run: str) -> F | None:
    from .amounts import han_values
    values = han_values(run.translate(str.maketrans('영공일이삼사오육칠팔구십백천만억조', '零〇一二三四五六七八九十百千万亿兆')))
    return values[0] if len(values) == 1 else None


def _korean(page: Page) -> None:
    text = page.text
    page.words(KO_WORDS)
    for hit in re.finditer(r'(유|시)월(?!\w)', text):
        page.add(*hit.span(), {('month', F(6 if hit[1] == '유' else 10))}, weight=1, face=())
    for hit in re.finditer(r'월\s?([일이삼사오육칠팔구십]{1,3})일(?![가-힣])', text):
        if (day := _sino(hit[1])) and day <= 31:
            page.add(hit.start(1), hit.end(), {('day', day)}, face=(day,))
    for hit in re.finditer(r'(한두|두세|서너|너댓|네댓|대여섯)(?=' + KO_AFTER + ')', text):
        low = ('한두', '두세', '서너', '너댓', '대여섯').index(hit[1].replace('네댓', '너댓')) + 1
        page.groups += 1
        for value in (low, low + 1):
            page.add(*hit.span(), {('n', F(value))}, face=(F(value),), group=page.groups, claim=False, bare=True)
        page.claim(*hit.span())
    for hit in re.finditer(r'([월화수목금토일])요일', text):
        page.add(*hit.span(), {('weekday', F('월화수목금토일'.index(hit[1]) + 1))}, weight=1)
    for hit in re.finditer(r'반\s?(시간|년|달|나절)', text):
        if page.free(*hit.span()) and not re.search(r'[\d한두세네]\s?(?:시간|년|달)\s?$', text[max(0, hit.start() - 24):hit.start()]):
            page.add(*hit.span(), {span(HOUR // 2)} if hit[1] == '시간' else {('months', F(6))} if hit[1] == '년' else {span(15 * DAY)} if hit[1] == '달' else {span(DAY // 4)},
                     face=(F(1, 2),))
    for hit in re.finditer(r'(수십|수백|수천|수만|몇십|몇백|몇천|몇만)', text):
        page.add(*hit.span(), {('some', F(KO_UNITS[hit[1][1]]))}, weight=1)
    _digits(page)
    for hit in KO_NUMBER.finditer(text):
        if not page.free(*hit.span()):
            continue
        run = hit.group().replace(' ', '')
        tens = next((word for word in sorted(KO_TENS, key=len, reverse=True) if run.startswith(word)), '')
        value = F(KO_TENS.get(tens, 0) + KO_NATIVE.get(run[len(tens):], 0))
        counted = re.compile(KO_AFTER).match(text, hit.end())
        alone = not text[max(0, hit.start() - 24):hit.start()].strip(' ,.!?~') and not text[hit.end():].strip(' ,.!?~')
        if not counted and not alone:
            if value > 1:
                page.add(*hit.span(), {('n', value)}, weight=1 if len(run) > 1 else 0, face=(value,), bare=True)
            continue
        _korean_unit(page, *hit.span(), value, weight=0 if value == 1 else 2)
    for hit in KO_LONG.finditer(text):               # 삼만사천이네요: the last 이 may already be "is"
        for end in range(hit.end(), hit.start() + 2, -1):
            if page.free(hit.start(), end) and KO_TAIL.match(text, end) and (value := _sino(text[hit.start():end])):
                _korean_unit(page, hit.start(), end, value)
                break
    for hit in KO_SINO.finditer(text):
        value = _sino(hit.group())
        if value is None or not page.free(*hit.span()):
            continue
        if hit.group() in ('조', '억', '이', '구', '사', '오'):
            continue                                                     # 조회, 이미: far more often part of a word
        lone = value == 1 or hit.group() in ('백', '천', '만')
        _korean_unit(page, *hit.span(), value, weight=0 if lone else 2)
    text_groups(page, r'\s?(?:~|-|\u2013|에서|부터|내지)\s?')


def _english(page: Page) -> None:
    text = page.text
    number = rf'(?:\d+|{"|".join(sorted(SMALL, key=len, reverse=True))})'

    def value_of(raw):
        return F(int(raw)) if raw.isdecimal() else F(SMALL[raw.casefold()])

    def share(hit, part, whole):
        if whole and part <= whole:
            page.add(*hit.span(), {('ratio', part / whole)}, face=(whole, part), parts=(piece('n', whole), piece('n', part)))

    def each(pattern):
        for hit in re.finditer(pattern, text, re.I):
            if page.free(*hit.span()):
                yield hit

    for hit in each(rf'\b({number}) (?:out of|in every|in)(?: the| every)? ({number})\b(?! (?:minutes?|hours?|days?|seconds?|weeks?|months?|years?))'):
        share(hit, value_of(hit[1]), value_of(hit[2]))
    for hit in each(rf'\b(an?|{number})[ -]half (?:an? )?|\bhalf an? (hour|day|year|month|minute|second|dozen|century)\b|\bhalf[- ](hour|day|year|month)\b'):
        word = (hit[2] or hit[3] or '').casefold()
        kind, size = {'hour': ('dur', HOUR), 'day': ('dur', DAY), 'year': ('months', 12), 'month': ('dur', 30 * DAY), 'minute': ('dur', 60),
                      'second': ('dur', 1), 'dozen': ('n', 12), 'century': ('months', 1200)}.get(word, ('', 0))
        if kind:
            page.add(*hit.span(), {(kind, F(size, 2))}, face=(F(1, 2),))
    for hit in each(r'\ban? (hour|day|week|month|year|minute|mile) and a half\b|\b(?:one|1) and a half (hours|days|weeks|months|years|minutes)\b'):
        word = (hit[1] or hit[2]).casefold().rstrip('s')
        for kind, size, pattern in UNITS['en']:
            if re.fullmatch(pattern, word):
                page.add(*hit.span(), {(kind, F(size * 3, 2))}, face=(F(3, 2),))
                break
    for hit in each(r'\b(half|quarter) (past|to|after) (\d{1,2}|[a-z]+)\b'):
        raw = hit[3].casefold()
        if raw.isdecimal() or raw in SMALL:
            hour, minute = int(value_of(raw)), 30 if hit[1].casefold() == 'half' else 15
            if hit[2].casefold() == 'to':
                hour, minute = (hour - 1) % 12, 60 - minute
            period, _, end = page_period(page, *hit.span())
            page.add(hit.start(), end, clock_values(hour, minute, period), face=(F(hour), F(minute)))
    for hit in each(rf'(?<!and )\b(an?|one|two|three|\d) (third|quarter|fifth|tenth|half)s?(?!-)(?= of\b|\b(?! (?:time|place|one|round|of the way)))'):
        top = 1 if hit[1].casefold() in ('a', 'an') else value_of(hit[1])
        under = {'third': 3, 'quarter': 4, 'fifth': 5, 'tenth': 10, 'half': 2}[hit[2].casefold()]
        page.add(*hit.span(), {('ratio', F(top, under)), *([span(top * 15 * 60)] if under == 4 else []), *([('ord', F(under))] if top == 1 and under not in (2, 4) else [])}, weight=1 if under in (2, 4) else 2,
                 face=(F(under), F(top)))
    for hit in each(r'(?<![\d/])(\d{1,3})/(\d{1,3})(?![\d/])'):
        share(hit, F(int(hit[1])), F(int(hit[2])))
    for hit in each(r'(?<!and a )(?<!and )\bhalf\b(?!-)'):
        page.add(*hit.span(), {('ratio', F(1, 2)), ('pay', F(1, 2))}, weight=1, face=(F(1, 2),))
    for hit in each(r'\b(?:(several|a few|a couple(?: of)?) )?(dozens|tens|hundreds?|thousands?|millions?|billions?)(?: of (tens|hundreds|thousands|millions))?\b'):
        if not hit[1] and not hit[2].casefold().endswith('s'):
            continue
        size = {'dozen': 10, 'ten': 10, **SCALES}[hit[2].casefold().rstrip('s')] * ({'tens': 10, **{k + 's': v for k, v in SCALES.items()}}.get((hit[3] or '').casefold(), 1))
        page.add(*hit.span(), {('some', F(size))}, weight=1)
    for hit in each(r'\b(?:the )?(twent|thirt|fort|fift|sixt|sevent|eight|ninet)ies\b'):
        decade = F(TENS[hit[1].casefold() + 'y'])
        page.add(*hit.span(), {('decade', decade), ('n', decade)}, weight=1, face=(decade,))
    page.words(EN_WORDS)
    for hit in each(r'\b(?:a )?couple (?:of )?(?=days|hours|weeks|months|years|minutes)'):
        _tail(page, text, hit.end(), F(2), start=hit.start(), weight=0)
        page.found[-1] = replace(page.found[-1], weight=0)
    for hit in each(r'\b(five|ten|twenty|5|10|20|25) (?:minutes )?(to|past) (\d{1,2}|' + '|'.join(list(ONES)[1:13]) + r')\b(?! ?(?:%|people|percent|times|of))'):
        short, hour = int(value_of(hit[1])), int(value_of(hit[3]))
        if hit[2].casefold() == 'to' and hour > short or hour > 12:
            continue                                                  # five to ten: more likely a range
        reading = clock_values((hour - 1) or 12, 60 - short) if hit[2].casefold() == 'to' else clock_values(hour, short)
        page.add(*hit.span(), reading, face=(F(hour), F(short)), parts=(piece('n', hour), piece('n', short)))
    for hit in each(rf'\b(?:({number}) |a |half a )?dozen\b'):
        page.add(*hit.span(), {('n', (value_of(hit[1]) if hit[1] else F(1)) * 12)}, weight=1, face=(F(12),))
    for hit in each(r'\b(twice|thrice)\b|\b(triple|quadruple)\b'):
        value = F({'twice': 2, 'thrice': 3, 'triple': 3, 'quadruple': 4}[hit.group().casefold()])
        page.add(*hit.span(), {('n', value), ('ratio', value)}, weight=1, face=(value,), cls='times' if hit[1] else '')
    _calendar(page)
    for hit in each(r'\b(?:(\d{1,2})(?:st|nd|rd|th)|(' + '|'.join(ORDINALS) + r')) grade\b'):
        value = F(int(hit[1])) if hit[1] else F(ORDINALS[hit[2].casefold()])
        page.add(*hit.span(), {('ord', value), ('n', value), ('grade', value)}, face=(value,))
    for hit in each(r'(?<=the )second\b|\bsecond(?= [a-z]+)(?! (?:of|to|later|ago|and|or|more|before|after|i|we|you|please)\b)|\b(?:' + '|'.join(list(ORDINALS)[2:]) + r')\b'):
        value = F(ORDINALS[hit.group().casefold()])
        page.add(*hit.span(), {('ord', value), ('day', value)}, weight=0 if hit.end() - hit.start() == 6 and value == 2 and not re.match(' (?:time|place|round|floor|season|part|day|stage)', text[hit.end():]) else 1, face=(value,))
    for hit in each(r"(?:\b((?:19|20)\d)0|(?<!\d)'?([1-9])0)s\b"):
        decade = F(int((hit[1] or hit[2]) + '0'))
        page.add(*hit.span(), {('decade', decade % 100), ('n', decade)}, weight=1, face=(decade % 100, decade))
    _digits(page)
    for hit in WORD_NUMBER.finditer(text):
        if not page.free(*hit.span()):
            continue
        values = _western(hit.group())
        if len(values) == 1:
            value = values[0]
            single = value == 1 or value == 0
            if scale := re.compile(r'[ -]?(?:(k)\b(?! (?:run|race)\b)|grand\b(?! (?!less)\w+s\b))', re.I).match(text, hit.end()):
                if scale[1]:
                    page.add(hit.start(), scale.end(), {('n', value * 1000)}, face=(value * 1000,), bare=True)
                else:
                    _grand(page, hit.start(), scale.end(), value)
                continue
            _tail(page, text, hit.end(), value, start=hit.start(), weight=0 if single else 2, year=value >= 1000)
        else:
            for value in values:
                page.add(*hit.span(), {('n', value)}, face=(value,), claim=False, bare=True)
            page.claim(*hit.span())
    for hit in re.finditer(r'(?<![A-Za-z])(?=[IVX]{2,}\b)X{0,2}(?:IX|IV|V?I{0,3})(?![A-Za-z])', text):
        if hit.group() and page.free(*hit.span()):
            value = sum({'I': 1, 'V': 5, 'X': 10}[char] for char in hit.group().replace('IV', 'IIII').replace('IX', 'VIIII'))
            page.add(*hit.span(), {('n', F(value)), ('ord', F(value))}, weight=0, face=(F(value),))
    text_groups(page, r'\s?(?:~|-|\u2013|to|through|or|and)\s?')


def text_groups(page: Page, link: str) -> None:
    """1 to 3 people, 2-3시간: the unit belongs to both ends."""
    found = sorted(page.found, key=lambda amount: amount.start)
    pattern = re.compile(link, re.I)
    for first, second in zip(found, found[1:]):
        between = page.text[first.end:second.start]
        if first.end > second.start or not pattern.fullmatch(between) or not first.face or not second.face or not first.bare or second.group or 'code' in second.kinds:
            continue
        low, high = first.face[0], second.face[0]
        joined = re.search(r'or|and', between, re.I)
        if low >= high or joined and high != low + 1:
            continue
        page.groups += 1
        readings = {(kind, low * (value / high)) for kind, value in second.numbers} if high and not second.bare else first.readings
        page.found[page.found.index(first)] = replace(first, readings=frozenset(readings), cls=second.cls, bare=second.bare, group=page.groups, weight=2)
        page.found[page.found.index(second)] = replace(second, group=page.groups, weight=2)


def _calendar(page: Page) -> None:
    text, language = page.text, page.language
    names = MONTHS.get(language, '').split()
    if not names:
        return
    table = [(value, name) for value, name in enumerate(names, 1)]
    for value, name in table:
        short = rf'|{name[:3]}\.?(?=\s\d)' if language == 'en' and name != 'may' else ''
        for hit in re.finditer(rf'(?<!\w)(?:{name}{short})(?!\w)', text, re.I):
            if not page.free(*hit.span()):
                continue
            day = re.compile(r'\s?(?:the )?(3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?(?![\d:%.,]\d|\d|\s?(?:%|years?|people|times))', re.I).match(text, hit.end())
            lead = re.compile(r'(?<![\d.:])(3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?\.?(?: of| de| di)? $', re.I).search(text, max(0, hit.start() - 24), hit.start())
            dated = bool(day or lead or re.search(r'\b(?:in|last|next|this|since|until|till|by|early|late|mid|every|of|from|to|before|after|on)[ -]$', text[max(0, hit.start() - 24):hit.start()], re.I)
                         or re.match(r',? (?:19|20)\d\d', text[hit.end():]))
            common = language == 'en' and name in ('may', 'march')      # they may, a march: a month only beside a date
            if common and not hit.group()[0].isupper():
                continue
            page.add(*hit.span(), {('month', F(value))}, face=(F(value),), weight=0 if common and not dated else 2 if language == 'en' else 1)
            found = day or lead
            if found and page.free(*found.span(1)):
                page.add(found.start(1), found.end(), {('day', F(int(found[1])))}, face=(F(int(found[1])),))
    for value, name in enumerate(WEEKDAYS.get(language, '').split(), 1):
        for hit in re.finditer(rf'(?<!\w)(?:{name})s?(?!\w)', text, re.I):
            page.add(*hit.span(), {('weekday', F(value))}, weight=1)


def read_page(page: Page) -> None:
    shared_formats(page)
    if page.language == 'ko':
        _korean(page)
    elif page.language == 'en':
        _english(page)
    else:
        _calendar(page)
        _digits(page)
        # No reader for number words: the plain ones can only confirm an amount, never contradict it.
        for value, word in WORDS[page.language]:
            for hit in re.finditer(rf'(?<!\w)(?:{word})(?!\w)', page.text, re.I):
                if page.free(*hit.span()):
                    _tail(page, page.text, hit.end(), F(value), start=hit.start(), weight=0)
                    page.found[-1] = replace(page.found[-1], weight=0)
        text_groups(page, r'\s?(?:~|-|\u2013|a|à|bis|до)\s?')
