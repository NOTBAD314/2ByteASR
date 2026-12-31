"""Words a translation may keep in the source's own script: names, titles, interjections, terms.

``validate_translation`` counts scripts to find text that was not translated. A kept name is no such text,
so it is taken out of the answer first (``without_kept``); what is left decides.
"""
from __future__ import annotations

import re
import unicodedata

_KATAKANA = re.compile(r'[\u30a1-\u30fa\u30fc-\u30ff][\u30a1-\u30ff・=]*')
_HIRAGANA = re.compile(r'[\u3041-\u309f\u30fc]+')
_QUOTED = re.compile(r'「[^「」]*」|『[^『』]*』|《[^《》]*》|〈[^〈〉]*〉|“[^“”]*”|"[^"]*"|【[^【】]*】')
_HONORIFIC = r'(?:ちゃん|さん|くん|君|様|さま|先生|先輩|たん|きゅん|ちん|りん)'
_GONE = '\x00'
# 这个技能, 倒した: function words and inflected words are speech left in the sentence, not a name.
_NO_NAME = re.compile(r'[这這那我你您他她它们們是不有在的了吗嗎呢吧]|[\u3400-\u9fff][\u3041-\u309f]')
# Words said on their own that are ordinary speech, not somebody's name.
_SPEECH = re.compile(r'(?:ありがと|ごめん|すみません|すいません|すまん|おはよ|こんにちは|こんばんは|おやすみ|さよなら|さようなら|ただいま|おかえり|おめでと|'
                     r'よろしく|お願|おねがい|いただき|ごちそう|お疲れ|おつかれ|もしもし|いらっしゃ|どうぞ|どうも|はじめまし|'
                     r'やっぱ|やば|すご|まじ|ほんと|ちょっと|まって|たすけ|だめ|ダメ|いい|よし|よかった|うるさ|かわい|きれい|こわ|うま|つよ|むり|'
                     r'なに|なん|どう|どこ|だれ|いつ|なぜ|これ|それ|あれ|ここ|そこ|あそこ|こっち|そっち|あっち|わたし|あたし|ぼく|おれ|きみ|あなた|みんな|'
                     r'だから|だけど|でも|けど|しかし|そして|また|まだ|もう|じゃあ|では|ほら|ねえ|ねぇ|さあ|まあ|まぁ|えっと|あの|その|この|うん|はい|いいえ|いや|そう|'
                     r'です|ます|ない|した|して|する|から|まで|より|だよ|だね|だった|くれ|ください|たい|よう|くる|いく|いこう|おい|こら|ちがう|わか|しら|おもしろ|たのし|うれし)')
_INTERJECTION = re.compile(r'(?:[ぁ-おっんーはひふへほわゎァ-オッンハヒフヘホワー~]+|き[ゃや][ーあぁっ]*|ぎ[ゃや][ーあぁっ]*|ぐ[ふっぅーぬ]*|げっ|しー*っ?|ちっ|や+[ーぁあっ]+|おっ?と+|ふむ+|むむ+|う[んー]*む)')
_MEANING = frozenset('はい いい いえ いいえ うえ いう あう あい ほう はは おはは いいわ はいはい あお あおい おおい'.split())


def fold(text: str) -> str:
    """Letters and digits only, one width and one case: 「ＯＫ！」 and "ok" are the same answer."""
    return ''.join(char.casefold() for char in unicodedata.normalize('NFKC', str(text or ''))
                   if not char.isspace() and unicodedata.category(char)[0] not in 'PZS')


def interjection(text: str) -> bool:
    """あっ, え？, うわー, んー: a sound. はい and いい mean something and are translated."""
    said = re.sub(r'[\s、。,.!！?？…・~〜～]+', '', unicodedata.normalize('NFKC', str(text or '')))
    return bool(said) and len(said) <= 10 and said not in _MEANING and bool(_INTERJECTION.fullmatch(said))


# さん and ちゃん after these make no name: リスナーさん, おじさん, たくさん.
_ROLES = frozenset('プロ ゲーマー リスナー スタッフ マネージャー メンバー ファン ママ パパ ワン ネコ サポーター ドライバー プレイヤー オーナー '
                   'おじ おば おにい おねえ おじい おばあ おとう おかあ おとうと あか みな みんな たく おく だんな おきゃく'.split())
# Loanwords of games and streams that Chinese has a word for: left in an answer they are untranslated speech.
_LOANWORDS = re.compile('(?:' + '|'.join(sorted((
    'スキル ダメージ コメント リスナー ガチャ パターン ボス チャンネル ゲーム オーバー レア キャラ キャラクター アイテム グッド ボタン スーパー チャット '
    'レベル アップ ダウン プレイ プレイヤー ステージ クリア チーム メンバー ポイント ランク ランキング イベント クエスト ミッション ミス バトル モンスター '
    'エネミー ヒール バフ デバフ ターン セット スタート ストップ ゴール ラスト チャンス ピンチ タイム タイミング ルール メニュー コイン アカウント ログイン '
    'アップデート コラボ シーン ストーリー マップ ジャンプ キル デス ヘッドショット リロード エイム シールド フレンド ファン カメラ スマホ パソコン '
    'テスト ニュース サイト ページ データ メッセージ プレゼント').split(), key=len, reverse=True)) + ')+')
_CALLED = re.compile(rf'([\u30a1-\u30fa\u30fc-\u30ff][\u30a1-\u30ff・=]*){_HONORIFIC}|([\u3041-\u309f]+?){_HONORIFIC}(?!と)')      # もうちゃんと
_INTRODUCED = re.compile(r'(?:(?:私|僕|俺|わたし|あたし|ぼく|おれ|名前)(?:の名前)?(?:は|が)、?|(?:どうも|こんにちは|こんばんは|おはようございます|はじめまして)[、。!！\s]*)'
                         r'(?:([\u30a1-\u30ff・=]{2,})(?:と|って|です)|([\u3041-\u309fー]{2,8}?)(?:と(?:申し|言い|いい)|って(?:言い|いい))ます)|([\u30a1-\u30ff・=]{2,}|[\u3041-\u309fー]{2,8}?)と申し')
_I_AM = r'(?:我是|我叫|叫我|这里是|這裡是|我的名字是|我的名字叫|名字叫|名叫)[^,，。.!！?？\s]{0,12}'


def _plain_word(name: str) -> bool:
    return name in _ROLES or bool(_SPEECH.fullmatch(name) or _LOANWORDS.fullmatch(name))


def known_names(texts, speakers=()) -> frozenset:
    """Kana names the project itself shows: called with さん or ちゃん, introduced with と申します, or a speaker's name."""
    found = {part for name in speakers for part in re.findall(r'[\u30a1-\u30ff・=]{2,}|[\u3041-\u309fー]{2,}', unicodedata.normalize('NFKC', str(name or '')))}
    for text in texts:
        text = unicodedata.normalize('NFKC', str(text or ''))
        found.update(name for pattern in (_CALLED, _INTRODUCED) for hit in pattern.finditer(text) for name in hit.groups() if name)
    found.update([name[1:] for name in found if name[0] in 'のとはがもをにで'])      # 今日のさくらちゃん
    return frozenset(name for name in found if len(name) > 1 and not _plain_word(name))


def kept(source: str, output: str, terms=(), names=()) -> list[str]:
    """Runs of the output that are names, titles or terms of the source, longest first.

    A kana run is a name only when something says so: an honorific, quotes, the library, an introduction, or
    ``names`` (``known_names`` of the project). スキル and しんどい stand in both texts too and are just not translated.
    """
    source, output = (unicodedata.normalize('NFKC', str(value or '')) for value in (source, output))
    found = {str(surface) for row in terms for surface in (row.get('target'), *(row.get('target_aliases') or ())) if surface}
    found = {unicodedata.normalize('NFKC', surface) for surface in found}
    for quoted in _QUOTED.findall(output):                          # a title or the word being talked about
        if quoted[1:-1] and quoted[1:-1] in source and len(quoted) - 2 < len(fold(source)):
            found.add(quoted[1:-1])
    for run in (*_KATAKANA.findall(output), *_HIRAGANA.findall(output)):
        name = re.sub(_HONORIFIC + '$', '', run)
        if len(name) < 2 or name not in source:
            continue
        if _plain_word(name):
            continue
        called = re.search(re.escape(name) + _HONORIFIC + ('(?!と)' if _HIRAGANA.fullmatch(name) else ''), source)
        if called or name in names:
            found.update((run, called.group() if called else run))          # ミカちゃん, or ミカ alone
        elif (_KATAKANA.fullmatch(name) and fold(name) == fold(source)) or (re.search(rf'{re.escape(name)}(?:です|だよ|だ|と申し|と言い|といい|って言い|っていい)', source)
              and re.search(_I_AM + re.escape(name), output)):
            found.add(run)
    return sorted((run for run in found if run), key=len, reverse=True)


def untranslated_loanword(source: str, output: str, terms=(), names=()) -> bool:
    """谢谢リスナー大家: an ordinary word of the source still stands there in katakana."""
    rest = unicodedata.normalize('NFKC', str(output or ''))
    for run in kept(source, rest, terms, names):
        rest = rest.replace(run, _GONE)
    source = unicodedata.normalize('NFKC', str(source or ''))
    return any(run in source and _LOANWORDS.fullmatch(run) for run in _KATAKANA.findall(rest))


def without_kept(source: str, output: str, terms=(), names=()) -> str:
    """The output with those runs taken out; a particle left standing behind one (ドラゴンを打倒了) stays visible twice."""
    text = unicodedata.normalize('NFKC', str(output or ''))
    for run in kept(source, text, terms, names):
        text = text.replace(run, _GONE)
    return re.sub(f'{_GONE}([をがはにへでとも])', r'\1\1', text).replace(_GONE, ' ')


def kept_phrase(source: str, output: str) -> int:
    """How many Han, kana or Hangul letters of a Latin-script answer are one short name of the source."""
    source, output = (unicodedata.normalize('NFKC', str(value or '')) for value in (source, output))
    runs = re.findall(r'[\u3041-\u30ff\u3400-\u9fff\uac00-\ud7af]+', output)
    if len(runs) != 1 or len(runs[0]) > 4 or runs[0] not in source or runs[0] == fold(source):
        return 0
    return 0 if _NO_NAME.search(runs[0]) or _SPEECH.match(runs[0]) else len(runs[0])
