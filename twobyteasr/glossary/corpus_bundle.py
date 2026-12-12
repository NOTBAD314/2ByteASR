"""Read ``gtd-bundle/1`` game corpus packs (a .zip of multilingual JSONL tables).

A pack is a zip file. ``manifest.json`` (or ``bundle.json``) names the format
and the game; the tables are members named ``terms_*``, ``pronouns_*`` and
``quests_*`` ending in ``.jsonl`` or ``.jsonl.zst`` (zstd, decoded by
``zstd_decode``). Packs come from many exporters, so rows are read tolerantly:

* multilingual rows: ``{"id", "category"|"type", "names"|"text"|"values"|"strings"|"i18n":
  {lang: str | [str] | {text: count}}, "aliases": {lang: [str]}, "readings": {lang: str},
  "translations": {lang: {text: count} | [{"text", "count"}]}, "count"|"freq"}``;
* per-language rows: ``{"id", "lang"|"language"|"locale", "text"|"value"|"name", "count"}``,
  grouped by ``id``; a file named ``terms_ja.jsonl`` supplies ``ja`` when a row has no language;
* quest rows: ``{"quest"|"quest_id"|"chapter", "title"|"quest_title", "order"|"index"|"seq",
  "speaker", "text", "lang"}`` where speaker / text / title may be ``{lang: str}``.

Nothing here writes user data; ``official_dictionary`` turns the parsed pack
into a read-only local index. The repository ships no game text: packs are
files the user already has.
"""
from __future__ import annotations

import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

FORMAT = 'gtd-bundle/1'
TABLE_KINDS = ('terms', 'pronouns', 'quests')
MAX_MEMBER_BYTES = 512 * 1024 * 1024   # decoded size of one table
MAX_ROWS = 3_000_000

_LANGUAGE_ALIASES = {
    'zh': 'zh-Hans', 'zh-cn': 'zh-Hans', 'zh_cn': 'zh-Hans', 'zh-hans': 'zh-Hans', 'chs': 'zh-Hans',
    'zh-sg': 'zh-Hans', 'sc': 'zh-Hans', 'cn': 'zh-Hans',
    'zh-tw': 'zh-Hant', 'zh_tw': 'zh-Hant', 'zh-hant': 'zh-Hant', 'zh-hk': 'zh-Hant', 'cht': 'zh-Hant',
    'tc': 'zh-Hant', 'tw': 'zh-Hant',
    'en': 'en', 'en-us': 'en', 'en_us': 'en', 'en-gb': 'en', 'en_gb': 'en',
    'ja': 'ja', 'ja-jp': 'ja', 'ja_jp': 'ja', 'jp': 'ja',
    'ko': 'ko', 'ko-kr': 'ko', 'ko_kr': 'ko', 'kr': 'ko',
}


class BundleError(ValueError):
    """The file is not a readable gtd-bundle/1 pack."""


def language_code(value) -> str:
    text = str(value or '').strip()
    if not text:
        return ''
    key = text.replace(' ', '').casefold()
    if key in _LANGUAGE_ALIASES:
        return _LANGUAGE_ALIASES[key]
    base = re.split(r'[-_]', key)[0]
    return _LANGUAGE_ALIASES.get(base, base)


def normalize_term(text: str) -> str:
    """Lookup key: NFKC, case-folded, without spaces and punctuation."""
    value = unicodedata.normalize('NFKC', str(text or '')).casefold()
    return ''.join(ch for ch in value if not (ch.isspace() or unicodedata.category(ch)[0] in 'PSZC'))


@dataclass
class Concept:
    key: str
    kind: str                     # 'terms' | 'pronouns'
    category: str = ''
    names: dict[str, dict[str, int]] = field(default_factory=dict)   # lang -> {text: count}
    readings: dict[str, str] = field(default_factory=dict)
    primary: dict[str, str] = field(default_factory=dict)            # lang -> first-listed name

    def add(self, lang: str, text: str, count: int = 1, *, primary: bool = False) -> None:
        text = str(text or '').strip()
        if not lang or not text or len(text) > 120:
            return
        bucket = self.names.setdefault(lang, {})
        bucket[text] = max(bucket.get(text, 0), int(count or 0)) if text in bucket else int(count or 0)
        if primary and lang not in self.primary:
            self.primary[lang] = text


@dataclass
class DialogueLine:
    quest: str
    title: str
    seq: int
    lang: str
    speaker: str
    text: str


@dataclass
class BundleManifest:
    format: str
    bundle_id: str
    title: str
    game_names: tuple[str, ...]
    version: str = ''
    languages: tuple[str, ...] = ()
    source: str = ''
    license: str = ''
    raw: dict = field(default_factory=dict)


@dataclass
class ParsedBundle:
    manifest: BundleManifest
    concepts: dict[str, Concept]
    dialogue: list[DialogueLine]
    tables: dict[str, int]                 # member name -> rows read
    skipped_rows: int = 0
    empty_values: int = 0


# ------------------------------------------------------------ manifest
def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        out = []
        for item in value.values():
            out.extend(_strings(item))
        return out
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_strings(item))
        return out
    return []


def read_manifest(archive: zipfile.ZipFile, fallback_name: str) -> BundleManifest:
    names = {info.filename.rsplit('/', 1)[-1].casefold(): info.filename for info in archive.infolist()}
    member = names.get('manifest.json') or names.get('bundle.json')
    raw: dict = {}
    if member:
        try:
            raw = json.loads(archive.read(member).decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError) as exc:
            raise BundleError(f'清单 manifest.json 读不出：{exc}') from exc
        if not isinstance(raw, dict):
            raise BundleError('清单 manifest.json 不是对象')
    fmt = str(raw.get('format') or raw.get('schema') or '')
    if fmt and fmt != FORMAT:
        raise BundleError(f'不认识的语料包格式：{fmt}（只支持 {FORMAT}）')
    game = raw.get('game')
    game_names = []
    if isinstance(game, dict):
        game_names = _strings(game.get('names') or {}) + _strings(game.get('name')) + _strings(game.get('id'))
    else:
        game_names = _strings(game)
    game_names += _strings(raw.get('game_names') or raw.get('aliases') or [])
    game_names = list(dict.fromkeys(name.strip() for name in game_names if name.strip()))
    title = str(raw.get('title') or raw.get('name') or (game_names[0] if game_names else fallback_name)).strip()
    bundle_id = str(raw.get('id') or raw.get('bundle_id') or '').strip()
    if not bundle_id:
        bundle_id = re.sub(r'[^0-9A-Za-z._-]+', '-', (game_names[0] if game_names else fallback_name)).strip('-') or 'bundle'
    languages = tuple(dict.fromkeys(filter(None, (language_code(x) for x in raw.get('languages') or ()))))
    return BundleManifest(format=fmt or FORMAT, bundle_id=bundle_id[:80], title=title[:120],
                          game_names=tuple(game_names[:24]), version=str(raw.get('version') or '')[:40],
                          languages=languages, source=str(raw.get('source') or '')[:300],
                          license=str(raw.get('license') or '')[:300], raw=raw)


# ------------------------------------------------------------ tables
_MEMBER = re.compile(r'(?:^|/)(terms|pronouns|quests)(?:_([^/]*?))?\.jsonl(\.zst|\.zstd)?$', re.IGNORECASE)


def table_members(archive: zipfile.ZipFile) -> list[tuple[str, str, str]]:
    """(member, kind, language hinted by the file name) for every table."""
    found = []
    for info in archive.infolist():
        if info.is_dir():
            continue
        match = _MEMBER.search(info.filename)
        if match:
            suffix = match.group(2) or ''
            found.append((info.filename, match.group(1).lower(), language_code(suffix) if _looks_like_language(suffix) else ''))
    return sorted(found)


def _looks_like_language(suffix: str) -> bool:
    key = suffix.replace(' ', '').casefold()
    return key in _LANGUAGE_ALIASES or bool(re.fullmatch(r'[a-z]{2,3}([-_][a-z0-9]{2,4})?', key))


def _member_bytes(archive: zipfile.ZipFile, member: str) -> bytes:
    info = archive.getinfo(member)
    if info.file_size > MAX_MEMBER_BYTES:
        raise BundleError(f'{member} 太大')
    data = archive.read(member)
    if member.lower().endswith(('.zst', '.zstd')):
        from .zstd_decode import ZstdError, decompress
        try:
            data = decompress(data, max_output=MAX_MEMBER_BYTES)
        except ZstdError as exc:
            raise BundleError(f'{member} 解压失败：{exc}') from exc
    return data


def _rows(data: bytes) -> Iterator[dict | None]:
    for line in io.BytesIO(data):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line.decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError):
            yield None
            continue
        yield row if isinstance(row, dict) else None


_NAME_FIELDS = ('names', 'text', 'values', 'strings', 'i18n', 'name', 'value', 'term')
_LANG_FIELDS = ('lang', 'language', 'locale')


def _counted(value) -> list[tuple[str, int]]:
    """str | [str] | {text: count} | [{"text", "count"}] -> [(text, count)]."""
    if isinstance(value, str):
        return [(value, 0)]
    if isinstance(value, dict):
        if 'text' in value and isinstance(value.get('text'), str):
            return [(value['text'], _int(value.get('count', value.get('freq', 0))))]
        return [(str(k), _int(v)) for k, v in value.items() if isinstance(k, str)]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_counted(item))
        return out
    return []


def _int(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _row_key(row: dict) -> str:
    for name in ('id', 'key', 'registry_key', 'term_id', 'uid'):
        value = row.get(name)
        if value not in (None, ''):
            return str(value)
    return ''


def parse_bundle(path: str | Path, *, cancel_check=None, progress=None) -> ParsedBundle:
    path = Path(path)
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise BundleError(f'不是可读的 zip 语料包：{exc}') from exc
    with archive:
        manifest = read_manifest(archive, path.stem)
        members = table_members(archive)
        if not members:
            raise BundleError('语料包里没有 terms_* / pronouns_* / quests_* 表')
        concepts: dict[str, Concept] = {}
        dialogue: list[DialogueLine] = []
        tables: dict[str, int] = {}
        skipped = empty = rows_total = 0
        for index, (member, kind, hinted) in enumerate(members):
            if cancel_check and cancel_check():
                raise BundleError('已取消')
            if progress:
                progress(index, len(members), member)
            count = 0
            for row in _rows(_member_bytes(archive, member)):
                rows_total += 1
                if rows_total > MAX_ROWS:
                    raise BundleError('语料包行数超过上限')
                if row is None:
                    skipped += 1
                    continue
                if kind == 'quests':
                    lines = _quest_lines(row, hinted, count)
                    if not lines:
                        skipped += 1
                    dialogue.extend(lines)
                else:
                    outcome = _concept_row(row, kind, hinted, concepts)
                    if outcome == 'empty':
                        empty += 1
                    elif outcome == 'skip':
                        skipped += 1
                count += 1
            tables[member] = count
        if progress:
            progress(len(members), len(members), '')
    return ParsedBundle(manifest, concepts, dialogue, tables, skipped, empty)


def _concept_row(row: dict, kind: str, hinted: str, concepts: dict[str, Concept]) -> str:
    key = _row_key(row)
    lang = language_code(next((row[f] for f in _LANG_FIELDS if row.get(f)), '')) or hinted
    category = str(row.get('category') or row.get('type') or row.get('kind') or ('pronoun' if kind == 'pronouns' else ''))[:40]
    payload = next((row[f] for f in _NAME_FIELDS if f in row), None)
    added = 0
    if not key:
        key = f'{kind}:{normalize_term(json.dumps(payload, ensure_ascii=False, sort_keys=True))[:80]}'
    concept = concepts.get(f'{kind}:{key}')
    if concept is None:
        concept = Concept(key=key, kind=kind, category=category)
    elif category and not concept.category:
        concept.category = category
    base_count = _int(row.get('count', row.get('freq', 0)))
    if isinstance(payload, dict) and not ('text' in payload and isinstance(payload.get('text'), str)):
        for raw_lang, value in payload.items():
            code = language_code(raw_lang)
            for position, (text, count) in enumerate(_counted(value)):
                if str(text).strip():
                    concept.add(code, text, count or base_count, primary=position == 0)
                    added += 1
    elif payload is not None and lang:
        for position, (text, count) in enumerate(_counted(payload)):
            if str(text).strip():
                concept.add(lang, text, count or base_count, primary=position == 0)
                added += 1
    for field_name in ('aliases', 'translations', 'variants'):
        extra = row.get(field_name)
        if isinstance(extra, dict):
            for raw_lang, value in extra.items():
                code = language_code(raw_lang)
                for text, count in _counted(value):
                    if str(text).strip():
                        concept.add(code, text, count)
                        added += 1
        elif isinstance(extra, (list, tuple)) and lang:
            for text, count in _counted(extra):
                if str(text).strip():
                    concept.add(lang, text, count)
                    added += 1
    readings = row.get('readings') or row.get('reading')
    if isinstance(readings, dict):
        for raw_lang, value in readings.items():
            if isinstance(value, str) and value.strip():
                concept.readings[language_code(raw_lang)] = value.strip()
    elif isinstance(readings, str) and readings.strip() and lang:
        concept.readings[lang] = readings.strip()
    if not added:
        if payload is None:
            return 'skip'
        return 'empty'
    concepts[f'{kind}:{key}'] = concept
    return 'ok'


def _localized(value, lang: str) -> dict[str, str]:
    if isinstance(value, dict):
        return {language_code(k): str(v).strip() for k, v in value.items() if isinstance(v, str) and str(v).strip()}
    if isinstance(value, str) and value.strip():
        return {lang: value.strip()}
    return {}


def _quest_lines(row: dict, hinted: str, position: int) -> list[DialogueLine]:
    lang = language_code(next((row[f] for f in _LANG_FIELDS if row.get(f)), '')) or hinted or 'und'
    quest = str(row.get('quest') or row.get('quest_id') or row.get('chapter') or row.get('scene') or '').strip()
    seq = row.get('order', row.get('index', row.get('seq', position)))
    try:
        seq = int(seq)
    except (TypeError, ValueError):
        seq = position
    titles = _localized(row.get('title') or row.get('quest_title') or '', lang)
    speakers = _localized(row.get('speaker') or row.get('talker') or '', lang)
    texts = _localized(row.get('text') or row.get('line') or row.get('content') or '', lang)
    return [DialogueLine(quest=quest[:120] or '(未命名)', title=(titles.get(code) or titles.get(lang) or '')[:160],
                         seq=seq, lang=code, speaker=(speakers.get(code) or '')[:80], text=text[:2000])
            for code, text in texts.items()]


def iter_names(concepts: Iterable[Concept]) -> Iterator[tuple[Concept, str, str, int, bool]]:
    for concept in concepts:
        for lang, bucket in concept.names.items():
            primary = concept.primary.get(lang)
            for text, count in bucket.items():
                yield concept, lang, text, count, text == primary
