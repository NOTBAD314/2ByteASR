"""Which library words these captions really use, which have no name in the target language yet,
and which names are in no library at all (2026-12-12, the 词库 window).

Read-only and free of Qt: one scan for every library at once, so turning a library on or off only
redraws. Matching is the translation's own (``translation_terms``): the confirmed name and its
aliases, longest match first, so what is shown here is what the request will carry.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .translation_terms import _literal_pattern, language, match_text

# Everyday loanwords: frequent in any Japanese talk, never a name worth a library entry.
COMMON_KATAKANA = frozenset('''
アップ アナウンス アニメ アプリ アルバム アンケート イベント イメージ イラスト インターネット ウイルス エネルギー エピソード エラー
オープニング オープン オススメ オンライン カード カッコ カット カメラ カレー キャラ キャラクター キロ ギリギリ クイズ クラス クリア
クリスマス クリック グッズ グラフィック グループ ケーキ ゲーム ゲスト コース コーナー コーヒー コメント コラボ コンビニ ゴール サービス
サイト サイン サポート シーズン シーン システム ショート シリーズ スイッチ スーパー スキル スクショ スケジュール スター スタート
スタイル スタッフ ストーリー ストレス スピード スペース スマホ セール セリフ センス ゼロ ソフト タイトル タイプ タイミング タイム
ターン ダメ ダメージ ダウンロード チーム チェック チャット チャレンジ チャンス チャンネル ツイート ツイッター テーマ テスト テレビ テンション
データ デザイン トイレ トップ トーク ドア ドラマ ドリンク ニュース ネタ ネット ノート ハード バージョン バイト バグ バス バタバタ
バッグ バトル バランス パーティー パソコン パターン パンツ ビックリ ビデオ ピンク ファン フォロー ブロック プレイ プレイヤー プレゼント
プロ プロフィール ヘッドホン ベース ベッド ページ ペース ホーム ホテル ホラー ボイス ボール ボス ボタン ポイント ポスト マイク マシ マップ
マジ ママ マンガ ミス ミッション ミュージック メイン メッセージ メニュー メンバー メール モード モニター ヤバ ヤバイ ユーザー ユーチューブ
ライバー ライブ ラスト ランキング ランダム リアクション リアル リクエスト リスナー リスト リハーサル リーダー ルート ルール レッスン
レベル ロゴ ワクワク ワンピース ライン ラーメン エンディング オリジナル キッチン ショック シャワー ジャンル スタンプ セット トレーニング
ドキドキ ニコニコ ハイ バカ パパ パワー フル ベスト マネージャー メンバーシップ モチベーション レジェンド アイス アイデア アイドル アドバイス
アーカイブ ギャグ クール ケース コツ コピー コンテンツ サブスク サムネ シーク スクリーン ストップ スポーツ タップ チケット ツッコミ
テキスト ドット ハイライト バック パス ピース フェス フレーズ フレーム プラス マイナス ミニ メモ ラジオ リンク レア ログイン ロード
'''.split())
COMMON_LATIN = frozenset('''the and for you are but not this that with from they have what when where which there then your yeah okay
monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december
english japanese chinese korean youtube twitter discord live game pv bgm op ed url http https www com lol omg'''.split())
KATAKANA = re.compile(r'[ァ-ヺー]{3,}(?:[・･][ァ-ヺー]{2,})*')
LATIN_NAME = re.compile(r"(?<![A-Za-z0-9'’])[A-Z][A-Za-z0-9'’-]{2,}(?: [A-Z][A-Za-z0-9'’-]+)*")
SUGGESTIONS = 30


@dataclass
class Word:
    library_id: str
    concept_id: str
    source: str
    target: str = ''          # the confirmed name in the target language; '' = none yet
    proposal: str = ''        # a name waiting for confirmation, if there is one
    note: str = ''
    count: int = 0


@dataclass
class Library:
    id: str
    name: str
    total: int = 0            # concepts in it
    usable: int = 0           # … with a confirmed name in both languages
    words: list = field(default_factory=list)      # the ones these captions contain, most frequent first


@dataclass
class Suggestion:
    source: str
    target: str = ''
    origin: str = ''          # 'official' (an installed official dictionary) or 'repeated'
    count: int = 0


@dataclass
class Usage:
    source: str
    target: str
    libraries: list = field(default_factory=list)
    marks: dict = field(default_factory=dict)       # cue id -> [(start, end, surface)]
    words: dict = field(default_factory=dict)       # surface -> [Word]
    suggestions: list = field(default_factory=list)


def _concepts(entry, key):
    """``concepts_from_entry`` without its copies: a library of ten thousand names is only read here."""
    from .multilingual_terms import legacy_concept, legacy_id
    rows = entry.get('concepts') or []
    yield from rows
    owned = {tuple(pair) for row in rows for pair in row.get('legacy_keys', ())}
    grouped = {}
    for row in entry.get('mappings', ()):
        if isinstance(row, dict) and row.get('from') and row.get('to') and (row['from'], row['to']) not in owned:
            grouped.setdefault(str(row['to']), []).append(row)
    for target, group in grouped.items():
        yield legacy_concept(legacy_id(key, target), target, group)


def source_code_of(names, code):
    """The name that stands for this source language. An unspecified one counts for Chinese, as in proofreading."""
    if code in names:
        return code
    return 'und' if language(code) == 'zh' and 'und' in names else ''


def _spans(text, pattern):
    """(start, end, surface) of every hit, in the caption's own characters."""
    folded = match_text(text)
    hits = [(hit.start(), hit.end(), hit.group()) for hit in pattern.finditer(folded)]
    if not hits or len(folded) == len(text):
        return hits
    spans, position, lowered = [], 0, text.casefold()     # widths changed while folding: find the words again
    for _start, _end, surface in hits:
        at = lowered.find(surface, position) if len(lowered) == len(text) else -1
        spans.append((at, at + len(surface), surface) if at >= 0 else (-1, -1, surface))
        position = max(position, at + len(surface)) if at >= 0 else position
    return spans


def scan(legacy, catalog, lines, source, target, *, cancelled=lambda: False):
    """``lines`` are ``(cue_id, text)``; ``catalog`` is ``glossary_catalog()``.

    An empty ``source`` (the language is still to be recognised) counts names in any other language.
    Without captions ``words`` holds only the names that more than one library has.
    """
    from .multilingual_terms import is_confirmed, library_entry, locale, words as as_words
    source_code, target_code = locale(source), locale(target)
    result = Usage(source_code, target_code)
    payload = legacy._learned_term_payload_view()
    surfaces = {}
    for row in catalog:
        if cancelled():
            return None
        key, entry = library_entry(legacy, row['id'], payload)
        library = Library(str(row['id']), str(row['name']))
        result.libraries.append(library)
        for concept in _concepts(entry, key) if key else ():
            names = concept.get('names', {})
            library.total += 1
            wanted = names.get(target_code)
            named = source_code_of(names, source_code) if source else next(
                (code for code, value in names.items() if code not in (target_code, 'und') and is_confirmed(value)), '')
            ready = bool(wanted and is_confirmed(wanted))
            if not named or not is_confirmed(names[named]):
                continue
            # The translation needs the language written down: an unspecified name is not sent yet.
            ready = ready and (named == source_code or not source)
            library.usable += ready
            record = names[named]
            proposal = '' if ready else (wanted or (concept.get('candidates', {}).get(target_code) or [{}])[0]).get('name', '')
            word = Word(library.id, concept['id'], record['name'], wanted['name'] if ready else '', proposal,
                        str(concept.get('description') or ''))
            for surface in (record['name'], *as_words(record.get('aliases', ()))):
                folded = match_text(surface)
                if folded:
                    surfaces.setdefault(folded, []).append(word)
    if not lines:
        result.words = {surface: group for surface, group in surfaces.items() if len({word.library_id for word in group}) > 1}
    elif surfaces:
        boundary = r'[A-Za-z0-9_]' if language(source_code) in {'ja', 'zh', 'ko'} else r'[\w]'
        pattern = _literal_pattern(surfaces, boundary)
        for number, (cue_id, text) in enumerate(lines):
            if number % 500 == 0 and cancelled():
                return None
            spans = _spans(str(text or ''), pattern)
            if not spans:
                continue
            result.marks[cue_id] = spans
            for _start, _end, surface in spans:
                for word in {id(word): word for word in surfaces[surface]}.values():
                    word.count += 1
                result.words.setdefault(surface, surfaces[surface])
        by_library = {library.id: library for library in result.libraries}
        for word in {id(w): w for group in result.words.values() for w in group}.values():
            by_library[word.library_id].words.append(word)
        for library in result.libraries:
            library.words.sort(key=lambda word: (-word.count, word.source))
    return result


def _unmarked(text, spans):
    """The caption without the words a library already has: a piece of a known name is not another name."""
    for start, end, _surface in reversed(spans):
        if start >= 0:
            text = text[:start] + ' ' * (end - start) + text[end:]
    return text


def _repeated(texts, source_code, known):
    """Names said again and again that no library knows: katakana runs, and capitalised words inside a line."""
    counts = Counter()
    for text in texts:
        if language(source_code) == 'ja':
            counts.update(name for name in KATAKANA.findall(text) if name not in COMMON_KATAKANA)
        for hit in LATIN_NAME.finditer(text):
            # In a Latin-script language the first word of a sentence is capitalised anyway.
            name, before = hit.group(), text[:hit.start()].rstrip()
            if language(source_code) not in {'ja', 'zh', 'ko'} and (not before or before[-1] in '.!?…"“'):
                name = name.partition(' ')[2]
            if len(name) > 2 and name.casefold() not in COMMON_LATIN:
                counts[name] += 1
    return [Suggestion(name, '', 'repeated', count) for name, count in counts.most_common()
            if count >= 2 and match_text(name) not in known]


def _official(texts, source_code, target_code, games, known, cancelled):
    """Names the installed official dictionaries know, with the name used most in the target language."""
    from . import official_dictionary as od
    recall = od.translation_recall(source_code, target_code, game_names=games)
    if recall is None:
        return []
    found = {}
    for start in range(0, len(texts), 100):
        if cancelled():
            return []
        try:
            hits = od.recall(texts[start:start + 100], source_lang=recall.source_lang, dictionaries=recall.dictionaries,
                             k=40, phonetic=False)
        except (od.sqlite3.Error, OSError):
            return []
        for hit in hits:
            targets = hit.forms(recall.target_lang)
            if hit.lang == recall.source_lang and targets and match_text(hit.matched) not in known:
                found.setdefault(hit.matched, targets[0][0])
    folded = match_text('\n'.join(texts))
    rows = [Suggestion(source, target, 'official', folded.count(match_text(source))) for source, target in found.items()]
    return sorted((row for row in rows if row.count), key=lambda row: -row.count)


def suggest(usage, lines, games=(), *, cancelled=lambda: False):
    """Names worth adding: none of the libraries has them. Nothing is sent anywhere."""
    texts = list(dict.fromkeys(str(text or '') for _cue_id, text in lines if text))
    known = set(usage.words)
    official = _official(texts, usage.source, usage.target, games, known, cancelled)
    known |= {match_text(row.source) for row in official}
    rows = official + _repeated([_unmarked(str(text or ''), usage.marks.get(cue_id, ())) for cue_id, text in lines],
                                usage.source, known)
    # A repeated word inside a known or longer name is not another name.
    rows = [row for row in rows if not any(row is not other and match_text(row.source) in match_text(other.source)
                                           and row.count <= other.count for other in rows)]
    return rows[:SUGGESTIONS]


def add_name(legacy, library_id, source_code, source, target_code, target):
    """Write one name with its translation into a shared library; returns a function that takes it back.

    An entry that already has this source name gets the translation; anything else becomes a new entry.
    """
    from . import multilingual_terms as m
    source_code, target_code = m.locale(source_code), m.locale(target_code)
    wanted, row, named = match_text(source), None, ''
    for candidate in m.read_concepts(legacy, library_id):
        code = source_code_of(candidate['names'], source_code)
        if code and match_text(candidate['names'][code]['name']) == wanted:
            row, named = candidate, code
            break
    if row is None:
        saved = m.save_concept(legacy, library_id, dict(m.concept(source, source_code), names={
            source_code: m.name_record(source, user_modified=True), target_code: m.name_record(target, user_modified=True)}))
        return saved['id'], lambda: m.delete_concepts(legacy, library_id, [saved['id']])
    import copy
    before = copy.deepcopy(row)
    if named != source_code:      # the user has just said which language this name is in
        row['names'] = {source_code if code == named else code: value for code, value in row['names'].items()}
    old = row['names'].get(target_code)
    row['names'][target_code] = m.name_record(target, user_modified=True, aliases=(old or {}).get('aliases', ()),
                                              mistranslations=(old or {}).get('mistranslations', ()))
    # An unconfirmed source name never took part either.
    row['names'][source_code] = {**row['names'][source_code], 'confirmed': True, 'status': 'confirmed'}
    m.save_concept(legacy, library_id, row)
    return row['id'], lambda: m.save_concept(legacy, library_id, before)
