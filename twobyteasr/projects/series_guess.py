"""Is a newly opened project the next episode of a saved scheme? (2026-12-10, series folder)

User picked draft 2 on 12-10: when a project of a known series opens, the subtitle list asks
「这像是『<方案名>』的新一集，要套用吗？」. The guess uses only the project's title and the folder its
video sits in, against each scheme's name and the episodes it was used for
(``provenance`` rows of kind ``episode_bound`` / ``episode_settle``). Qt-free.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any, Iterable

_MEDIA_SUFFIXES = frozenset({".mp4", ".mkv", ".mov", ".flv", ".avi", ".webm", ".ts", ".m4v", ".wmv",
                             ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".2byteproj", ".2byteasr"})
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_EPISODE = re.compile(
    r"第\s*(?P<cn>[0-9零〇一二两三四五六七八九十百]+)\s*[集期话話回章篇弹彈]"
    r"|\bS\d{1,2}\s*E(?P<se>\d{1,4})\b"
    r"|\bEP?\.?\s*(?P<ep>\d{1,4})\b"
    r"|#\s*(?P<hash>\d{1,4})"
    r"|[（(【\[]\s*(?P<paren>\d{1,3})\s*[)）】\]]"
    r"|(?:^|(?<=[\s_\-—·.]))(?P<tail>\d{1,3})\s*$",
    re.IGNORECASE)
_NOISE = re.compile(r"[\s\W_]+", re.UNICODE)
_DIGITS = re.compile(r"\d+")


def title_stem(title: str) -> str:
    """The title without a video, audio or project file extension (「洛克王国 第1集.mp4」 → 「洛克王国 第1集」)."""
    clean = str(title or "").strip()
    if PurePath(clean).suffix.lower() in _MEDIA_SUFFIXES:
        clean = PurePath(clean).stem.strip() or clean
    return clean


def _cn_number(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    total, current = 0, 0
    for char in text:
        if char == "百":
            total += (current or 1) * 100
            current = 0
        elif char == "十":
            total += (current or 1) * 10
            current = 0
        elif char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        else:
            return None
    return total + current or None


def episode_number(title: str) -> int | None:
    """「洛克王国 第7集」 / 「EP07」 / 「#7」 / 「（7）」 / a trailing 7 → 7; None when the title says nothing."""
    for match in _EPISODE.finditer(title_stem(title)):
        for name in ("cn", "se", "ep", "hash", "paren", "tail"):
            value = match.group(name)
            if value:
                number = _cn_number(value)
                if number:
                    return number
    return None


def series_key(title: str) -> str:
    """The title without its extension, episode marks, digits, spaces and punctuation, case-folded."""
    text = _EPISODE.sub(" ", title_stem(title))
    text = _DIGITS.sub(" ", text)
    return _NOISE.sub("", text).casefold()


def series_title(title: str) -> str:
    """A readable series name from an episode title: 「洛克王国 第7集.mp4」 → 「洛克王国」 (kept as is when nothing is left)."""
    stem = title_stem(title)
    clean = " ".join(_EPISODE.sub(" ", stem).split()).strip(" -_·—|｜:：,，")
    return clean or stem


def media_folder(path: str) -> str:
    """The folder a video sits in, normalised for comparison ('' without a path)."""
    raw = str(path or "").strip()
    if not raw:
        return ""
    return os.path.normcase(os.path.normpath(str(PurePath(raw).parent)))


def _common_prefix(a: str, b: str) -> int:
    size = 0
    for left, right in zip(a, b):
        if left != right:
            break
        size += 1
    return size


@dataclass(frozen=True)
class SeriesGuess:
    series_id: str
    name: str
    reason: str
    score: int


def known_episodes(record: Any) -> list[dict[str, str]]:
    """The episodes a scheme was bound to or settled from: ``{"episode", "folder"}``."""
    rows = []
    for row in getattr(record, "provenance", ()) or ():
        if not isinstance(row, dict) or row.get("kind") not in ("episode_bound", "episode_settle"):
            continue
        rows.append({"episode": str(row.get("episode") or ""), "folder": str(row.get("folder") or "")})
    return rows


def guess_series(title: str, media_path: str, records: Iterable[Any]) -> SeriesGuess | None:
    """The saved scheme this project most likely continues, or None.

    Same folder as an earlier episode, or the scheme's name inside the title, or the same title once
    the episode marks are removed, each count; one sign is enough. Ties go to the scheme used last."""
    key = series_key(title)
    folder = media_folder(media_path)
    best: tuple[int, str, SeriesGuess] | None = None
    for record in records:
        score, reason = 0, ""
        episodes = known_episodes(record)
        if folder and any(row["folder"] and os.path.normcase(row["folder"]) == folder for row in episodes):
            score, reason = score + 2, "folder"
        name_key = series_key(getattr(record, "name", ""))
        if key and len(name_key) >= 2 and name_key in key:
            score, reason = score + 2, reason or "name"
        for row in episodes:
            other = series_key(row["episode"])
            if not key or len(other) < 2:
                continue
            if other == key:
                score, reason = score + 2, reason or "title"
                break
            if _common_prefix(other, key) >= 4:
                score, reason = score + 1, reason or "title"
                break
        if score < 2:
            continue
        guess = SeriesGuess(str(getattr(record, "id", "")), str(getattr(record, "name", "")), reason, score)
        rank = (score, str(getattr(record, "last_used_at", "") or getattr(record, "updated_at", "") or ""), guess)
        if best is None or rank[:2] > best[:2]:
            best = rank
    return best[2] if best else None


def episode_label(record: Any, title: str) -> int:
    """The number the card shows as 「第 N 集」: from the title, else one past the episodes seen."""
    number = episode_number(title)
    if number:
        return number
    # Episodes are stored as titled (「直播回放.mp4」); the card is given the title without its extension.
    seen = {title_stem(row["episode"]) for row in known_episodes(record) if row["episode"]}
    return len(seen) + (title_stem(title) not in seen)


__all__ = ["SeriesGuess", "episode_label", "episode_number", "guess_series", "known_episodes", "media_folder",
           "series_key", "series_title", "title_stem"]
