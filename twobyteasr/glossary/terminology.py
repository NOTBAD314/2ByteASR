"""Task-owned terminology evidence and literal, deterministic canonicalization.

Canonical spelling is never a lookup key. Only confirmed aliases and safe case
variants execute; fuzzy/reference evidence remains available to review prompts.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from copy import deepcopy
from functools import cached_property, lru_cache
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable

from ..recognition.transcript_data import WordUnit
from .learning_review import AUTO_ORIGIN, requires_review


def _text(value: Any) -> str:
    return str(value or "").strip()


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()


def mapping_is_confirmed(mapping: dict[str, Any], *, inferred_manual: bool = False) -> bool:
    """Preserve legacy manual confirmation without promoting explicit false.

    Callers retain their existing provenance rules. Only records known to have
    manual authority may infer confirmation when the old field is absent.
    """
    return not requires_review(mapping) and bool(mapping.get("confirmed", inferred_manual))


@dataclass(frozen=True)
class TermEntry:
    canonical: str
    aliases: tuple[str, ...] = ()
    confirmed: bool = True
    provenance: str = "user_confirmed"
    category: str = "其他"
    origin: str = "手动"
    priority: int = 20
    correction_enabled: bool = True
    emphasis_enabled: bool = False
    language: str = ''
    concept_id: str = ''
    legal_aliases: tuple[str, ...] = ()

    def __post_init__(self):
        # Old frozen task/project snapshots can still carry the automatic marker.
        if self.origin == AUTO_ORIGIN:
            object.__setattr__(self, "confirmed", False)


# Hotword value (2026-10-17). Names are what recognizers miss; a recorded
# mishearing (alias that is not just a case variant) proves the need.
_NAME_CATEGORIES = frozenset(x.casefold() for x in (
    "角色", "人物", "选手 ID", "Boss", "怪物/Boss", "首领", "阵营", "地点", "地名", "生物", "精灵", "模型",
    "character", "person", "player_id", "enemy", "boss", "faction", "location", "region", "spirit"))
_ORDINARY_CATEGORIES = frozenset(x.casefold() for x in (
    "", "其他", "其它", "机制", "玩家用语", "常用词",
    "other", "common", "mechanic", "game_mechanic", "game_system"))


def _hotword_tier(term: TermEntry) -> int:
    """0 builtin (curated order kept), 1 misheard name, 2 name or misheard, 3 other, 4 ordinary."""
    if term.provenance == "builtin":
        return 0
    category = _text(term.category).casefold()
    name = category in _NAME_CATEGORIES
    misheard = any(alias.casefold() != term.canonical.casefold() for alias in term.aliases)
    if name and misheard:
        return 1
    if name or misheard:
        return 2
    return 4 if category in _ORDINARY_CATEGORIES else 3


_KANA_READING = re.compile(r"[ぁ-ゖァ-ヺーヽヾ]{2,}")


def recognition_hotword_readings(snapshot: Any, canonicals=None, *, per_term: int = 2) -> dict[str, tuple[str, ...]]:
    """Kana aliases of confirmed, correction-enabled names: how a written name is heard.

    Only names whose written form is not itself kana, and only whole-kana aliases (the
    user's 「常被聽錯成サメイ」), at most ``per_term`` each, in ``canonicals`` order.
    """
    wanted = list(canonicals) if canonicals is not None else list(recognition_hotwords(snapshot))
    found: dict[str, list[str]] = {}
    for library in getattr(snapshot, 'libraries', ()) or ():
        for term in library.terms:
            if not (term.confirmed and term.correction_enabled) or _KANA_READING.fullmatch(term.canonical):
                continue
            for alias in term.aliases:
                if _KANA_READING.fullmatch(alias) and alias != term.canonical:
                    rows = found.setdefault(term.canonical, [])
                    if alias not in rows and len(rows) < per_term:
                        rows.append(alias)
    return {name: tuple(found[name]) for name in wanted if found.get(name)}


def recognition_hotwords(snapshot: Any) -> tuple[str, ...]:
    """Ranked hotwords; objects that only carry canonical_terms keep their order."""
    ranked = getattr(snapshot, "hotword_terms", None)
    return tuple(ranked if ranked is not None else getattr(snapshot, "canonical_terms", ()) or ())


@dataclass(frozen=True)
class GlossaryLibrary:
    id: str
    name: str
    revision: str
    terms: tuple[TermEntry, ...] = ()
    reference_terms: tuple[str, ...] = ()
    found: bool = True
    profile_json: str = ""


@dataclass(frozen=True)
class GlossarySnapshot:
    libraries: tuple[GlossaryLibrary, ...] = ()

    @cached_property
    def review_names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(name for library in self.libraries
            for name in (*[t.canonical for t in library.terms if t.confirmed], *library.reference_terms) if name))

    @cached_property
    def canonical_terms(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(term.canonical for library in self.libraries
            for term in library.terms if term.confirmed and term.correction_enabled))

    @cached_property
    def numeral_names(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Confirmed names and aliases with a numeral: (never rewritten, stems such as 五条)."""
        from ..subtitle_rules.number_names import glossary_protection
        return glossary_protection(self.canonical_terms, [alias for library in self.libraries for term in library.terms
            if term.confirmed and term.correction_enabled for alias in (*term.aliases, *term.legal_aliases)])

    @property
    def hotword_terms(self) -> tuple[str, ...]:
        """``canonical_terms`` reordered for recognition hints, most useful first.

        ASR hint lists keep only their head (Qwen3-ASR 64 terms, MOSS cloud 20,
        Filetrans context 400 characters), and personal mappings are stored in
        (to, from) order, so file order would let Unicode order pick the names.
        Not part of to_dict: the digest and every other consumer are unchanged.
        """
        best: dict[str, tuple[int, int]] = {}
        terms = (term for library in self.libraries for term in library.terms if term.confirmed and term.correction_enabled)
        for index, term in enumerate(terms):
            rank = (_hotword_tier(term), index)
            if term.canonical not in best:
                best[term.canonical] = rank
            elif rank[0] < best[term.canonical][0]:
                best[term.canonical] = (rank[0], best[term.canonical][1])
        return tuple(sorted(best, key=best.__getitem__))

    @cached_property
    def digest(self) -> str:
        # Immutable value; computing it costs ~7 ms and it was recomputed per cue.
        return _digest(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        # Snapshot fields contain immutable scalars and tuples. Give callers
        # independent records without recursively copying every scalar.
        return {"version": 1, "libraries": [
            {**{k: getattr(lib, k) for k in GlossaryLibrary.__dataclass_fields__},
             "reference_terms": deepcopy(lib.reference_terms) if not isinstance(lib.reference_terms,tuple) else lib.reference_terms,
             "terms": type(lib.terms)(
                 {k:getattr(term,k) for k in TermEntry.__dataclass_fields__}
                 if isinstance(term.aliases,tuple) and isinstance(term.legal_aliases,tuple) else asdict(term)
                 for term in lib.terms)}
            for lib in self.libraries]}

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "GlossarySnapshot":
        return cls(tuple(GlossaryLibrary(id=str(x["id"]), name=str(x.get("name", x["id"])),
            revision=str(x.get("revision", "")), found=bool(x.get("found", True)),
            profile_json=str(x.get("profile_json", "")),
            reference_terms=tuple(x.get("reference_terms", ())),
            terms=tuple(TermEntry(**{**row, "aliases": tuple(row.get("aliases", ())), 'legal_aliases': tuple(row.get('legal_aliases', ()))})
                        for row in x.get("terms", ())))
            for x in payload.get("libraries", ())))

    def evidence(self) -> dict[str, Any]:
        spellings = TermResolver(self).canonical_spellings
        # Each pair once, in file order. Sets remember what is listed: looking every pair up in
        # the lists themselves took seconds per call on 10,000 aliases (2026-12-07; the proofread
        # page asks once per 160 captions, and its window crawled meanwhile).
        aliases, corrections, listed = [], [], set()
        for library in self.libraries:
            for term in library.terms:
                if not term.confirmed or not term.correction_enabled:
                    continue
                canonical = spellings.get(term.canonical.casefold(), term.canonical)
                for alias in term.aliases:
                    if alias != canonical:
                        if (alias, canonical) not in listed:
                            listed.add((alias, canonical))
                            aliases.append({"alias": alias, "canonical": canonical})
                        key = (alias, canonical, term.category, term.origin)
                        if key not in listed:
                            listed.add(key)
                            corrections.append({"wrong": alias, "correct": canonical,
                                "category": term.category, "origin": term.origin})
        return {"enabled_glossary_ids": [x.id for x in self.libraries],
            "game_or_content_names": [x.name for x in self.libraries],
            "canonical_terms": list(dict.fromkeys(
                spellings.get(name.casefold(), name) for name in self.canonical_terms)), "aliases": aliases,
            "wrong_to_correct_mappings": corrections,
            "snapshot_digest": self.digest,
            "library_revisions": {x.id: x.revision for x in self.libraries}}

    def summary(self) -> dict[str, Any]:
        resolver = TermResolver(self, _summary_only=True)
        return {"snapshot_digest": self.digest,
            "libraries": [{"id": x.id, "name": x.name, "revision": x.revision,
                "found": x.found, "confirmed_terms": len({t.canonical for t in x.terms if t.confirmed}),
                "reference_terms": len(x.reference_terms)} for x in self.libraries],
            "effective_terms": resolver.effective_term_count,
            "conflicts": [x.to_dict() for x in resolver.conflicts]}


def conflict_card_targets(libraries, conflicts, library_id):
    """Keep the actual claim owners, including conflicts spanning libraries."""
    by_source = {}
    for conflict in conflicts:
        if library_id in conflict.get('library_ids', ()):
            by_source.setdefault(conflict['key'], set()).update(
                str(target).casefold() for target in conflict.get('targets', ()))
    targets = set()
    for library in libraries:
        if library.id != library_id:
            continue
        for term in library.terms:
            if not term.confirmed or not term.correction_enabled:
                continue
            target = term.canonical.casefold()
            sources = (term.canonical, *term.aliases, symbol_free_spelling(term.canonical))
            if any(target in by_source.get(source.casefold(), ()) for source in sources if source):
                targets.add(target)
    return sorted(targets)


def snapshot_glossaries(legacy: Any, ids: Iterable[str]) -> GlossarySnapshot:
    """Read once, resolving stable IDs before labels; no live objects retained."""
    profiles = getattr(legacy, "load_game_profiles", lambda: {})() or {}
    payload = getattr(legacy, "load_learned_term_payload", lambda: {})() or {}
    games = payload.get("games", {})
    hidden_profiles = set(payload.get("hidden_profile_ids") or ())
    identity = getattr(legacy, "runtime_game_identity", lambda value: _text(value).casefold())
    resolve = getattr(legacy, "resolve_glossary_identity", lambda value: value)
    libraries = []
    seen = set()
    for selected in ids:
        selected = _text(selected)
        library_id = _text(resolve(selected) or selected)
        if not library_id or library_id in seen:
            continue
        seen.add(library_id)
        if library_id in hidden_profiles:
            # Deleted built-ins stay on disk for restoration. A stale selection
            # must behave like any other missing library in a new task.
            libraries.append(GlossaryLibrary(library_id, selected, '', found=False))
            continue
        entry = games.get(library_id, {})
        if not entry:
            entry = next((row for key, row in games.items() if isinstance(row, dict)
                and _text(row.get("library_id", key)) == library_id), {})
        profile_name, profile = next(((name, row) for name, row in profiles.items()
            if isinstance(row, dict) and str(identity(row.get("identity", name))) == library_id), ("", {}))
        # The term library page writes hidden_reference_terms; hidden_references
        # is the older key. A hidden builtin row is gone from runtime entirely.
        hidden = {_text(x) for key in ("hidden_reference_terms", "hidden_references")
                  for x in entry.get(key, ()) if _text(x)}
        terms = []
        for row in profile.get("terms", ()):
            if not isinstance(row, dict) or not _text(row.get("canonical")):
                continue
            user_verified = any(
                x in _text(row.get("source")) for x in ("user_manual", "user_verified", "manual_srt"))
            # Same rows the page lists as hideable references (builtin_reference_terms_for_game).
            if _text(row["canonical"]) in hidden:
                continue
            # Existing short/contextual aliases still require ASR evidence;
            # only explicitly global builtin aliases are deterministic here.
            explicitly_confirmed = bool(row.get("confirmed")) or user_verified
            aliases = tuple(_text(x) for x in row.get("aliases", ()) if _text(x)) if (
                row.get("replacement_mode") == "global" or explicitly_confirmed) else ()
            terms.append(TermEntry(_text(row["canonical"]), aliases,
                provenance="builtin", category=_text(row.get("category")), origin="官方", priority=10, correction_enabled=bool(row.get("correction_enabled", True)),
                emphasis_enabled=bool(row.get("emphasis_enabled", False))))
        concepts = entry.get('concepts', ())
        owned = {tuple(k) for c in concepts for k in c.get('legacy_keys', ())}
        for row in entry.get("mappings", ()):
            if not isinstance(row, dict) or not _text(row.get("to")):
                continue
            if (row.get('from'), row.get('to')) in owned:
                continue
            if requires_review(row):
                continue
            provenance = _text(row.get("provenance"))
            # Legacy manual records predate provenance; confirmed=False always
            # wins and candidates/AI records do not acquire manual authority.
            user = provenance == "user_confirmed" or (not provenance and
                (_text(row.get("verification")) == "user_manual" or
                 "user_manual" in row.get("sources", ()) or
                 _text(row.get("origin")) in {"手动", "批量导入", "用户确认"} or
                 (bool(row.get("confirmed")) and _text(row.get("verification")).startswith("user_"))))
            confirmed = mapping_is_confirmed(row, inferred_manual=user) and user
            if not confirmed:
                continue
            source = _text(row.get("from"))
            aliases = tuple(dict.fromkeys([source, *[_text(x) for x in row.get("aliases", ())]]))
            aliases = tuple(x for x in aliases if x)
            terms.append(TermEntry(_text(row["to"]), aliases, confirmed,
                provenance or ("user_confirmed" if user else "candidate"),
                _text(row.get("category")) or "其他", _text(row.get("origin")) or "手动", 20,
                bool(row.get("correction_enabled", True)), bool(row.get("emphasis_enabled", False))))
        from .multilingual_terms import is_confirmed
        for value in concepts:
            for code, record in value.get('names', {}).items():
                if not is_confirmed(record): continue
                errors = [name for name in record.get('mishearings', ()) if record.get('mishearing_enabled', {}).get(name, True)]
                if record.get('unify_aliases', False): errors.extend(record.get('aliases', ()))
                terms.append(TermEntry(record['name'], tuple(errors), True, 'user_confirmed',
                    value.get('category', '其他'), '手动', 20, bool(record.get('correction_enabled', True)),
                    bool(record.get('emphasis_enabled', False)), code, value['id'],
                    tuple(record.get('aliases', ()))))
        references = []
        paths = getattr(legacy, "_profile_lexicon_paths_for", lambda _profile: [])(profile)
        for path in paths:
            try:
                payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
                references.extend(_text(x.get("name")) for x in payload.get("entries", ())
                    if isinstance(x, dict) and _text(x.get("name")) and _text(x.get("name")) not in hidden)
            except (OSError, ValueError, TypeError):
                continue
        revision = _text(entry.get("revision")) or _digest({"profile": profile, "entry": entry, "references": references})
        metadata = dict(profile)
        # A library's persisted game field is its domain assignment. Freeze
        # it beside the existing profile, without changing the personal DB or
        # the snapshot's serialized field contract. Generic unlabeled test/
        # project libraries do not acquire a domain from their display title.
        assigned_domain = _text(entry.get('domain')) or _text(entry.get('game')) or profile_name
        if assigned_domain:
            metadata['_content_domain'] = {'id': library_id, 'name': assigned_domain,
                'source': 'saved_library_game'}
        # 2026-10-16 (ADR 0124): the user's own note to AI for this library.
        # Only libraries that have one change their profile_json (and digest).
        note = _text(entry.get('ai_note'))[:AI_NOTE_LIMIT]
        if note:
            metadata['_ai_note'] = note
        libraries.append(GlossaryLibrary(library_id, _text(entry.get("game")) or profile_name or selected,
            revision, tuple(terms), tuple(dict.fromkeys(references)), bool(entry or profile),
            json.dumps(metadata, ensure_ascii=False, sort_keys=True)))
    return GlossarySnapshot(tuple(libraries))


snapshot_enabled_glossaries = snapshot_glossaries

AI_NOTE_LIMIT = 1000


def library_ai_note(library: GlossaryLibrary) -> str:
    """The note the user wrote for AI in this library ('' when none)."""
    try:
        metadata = json.loads(library.profile_json or '{}')
    except (TypeError, ValueError):
        return ''
    return _text(metadata.get('_ai_note')) if isinstance(metadata, dict) else ''


def glossary_ai_notes(snapshot: GlossarySnapshot) -> list[tuple[str, str]]:
    """``(library name, note)`` for every library in the snapshot that has a note."""
    return [(library.name, note) for library in snapshot.libraries if (note := library_ai_note(library))]


def snapshot_from_pairs(pairs: Iterable[tuple[str, str]]) -> GlossarySnapshot:
    return GlossarySnapshot((GlossaryLibrary("explicit-pairs", "明确映射", "1",
        tuple(TermEntry(_text(target), (_text(source),)) for source, target in pairs
            if _text(source) and _text(target))),))


def symbol_free_spelling(canonical: str) -> str:
    """How the Chinese subtitle cleanup writes a term with symbols inside it, else ''.

    漂泊者·男 -> 漂泊者男, Re:Zero -> ReZero (2026-10-25). A symbol at either
    end (《鸣潮》, S.A.T.) gives '': reading every plain 鸣潮 as 《鸣潮》 would wrap
    ordinary mentions, so such spellings apply only through aliases.
    """
    canonical = _text(canonical)
    if canonical.isalnum():
        return ""
    from ..subtitle_rules.chinese_punctuation import clean
    plain = clean(canonical)
    if (plain == canonical or len(plain) < 2
            or plain[:1] != canonical[:1] or plain[-1:] != canonical[-1:]):
        return ""
    return plain


_SYMBOL_SPELLINGS: dict[int, tuple[GlossarySnapshot, re.Pattern | None]] = {}


def _regex_spellings(keys: Iterable[str]) -> re.Pattern | None:
    alternatives = []
    for key in sorted(keys, key=lambda value: (-len(value), value)):
        prefix = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[:1]) else ""
        suffix = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[-1:]) else ""
        alternatives.append(prefix + re.escape(key) + suffix)
    return re.compile("|".join(alternatives), re.I | re.ASCII) if alternatives else None


def symbol_spellings_pattern(snapshot: GlossarySnapshot) -> re.Pattern | None:
    """Confirmed spellings the Chinese cleanup would change, matched like the resolver.

    The cleanup keeps these as written (2026-10-25); None when there are none.
    Cached for the last snapshot: the cleanup runs for every subtitle line.
    """
    cached = _SYMBOL_SPELLINGS.get(id(snapshot))
    if cached is not None and cached[0] is snapshot:
        return cached[1]
    from ..subtitle_rules.chinese_punctuation import clean
    spellings = {term.canonical for library in snapshot.libraries for term in library.terms
                 if term.confirmed and term.correction_enabled and term.canonical
                 and clean(term.canonical) != term.canonical}
    pattern = _regex_spellings(spellings) if spellings else None
    _SYMBOL_SPELLINGS.clear()
    _SYMBOL_SPELLINGS[id(snapshot)] = (snapshot, pattern)
    return pattern


@dataclass(frozen=True)
class TermConflict:
    key: str
    targets: tuple[str, ...]
    library_ids: tuple[str, ...]
    reason: str = "ambiguous_mapping"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TermHit:
    start: int
    end: int
    source: str
    canonical: str
    library_ids: tuple[str, ...]
    reason: str

    @property
    def target(self) -> str:
        return self.canonical

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Resolution:
    text: str
    hits: tuple[TermHit, ...] = ()
    skipped: tuple[TermHit, ...] = ()
    conflicts: tuple[TermConflict, ...] = ()


@lru_cache(maxsize=8)
def prepared_resolver(snapshot, *, script=None):
    """Reuse immutable literal rules for the same library/text-script version."""
    return TermResolver(snapshot, script=script)


class TermResolver:
    """Single original-text scan; leftmost longest literal match, explicit conflicts.

    ``script`` (2026-10-19, ADR 0132) is given only for a 繁體 project's checks
    in the workbench: keys are compared with 简/繁 folded (``chinese_script.fold``,
    one character for one, so spans stay valid), targets are written in that
    script, and a spelling that differs from its target only by script is
    already canonical. Without it (recognition, 简体 projects) nothing changes.
    """

    def __init__(self, snapshot: GlossarySnapshot, *, script: str | None = None, _summary_only=False):
        from ..subtitle_rules import chinese_script
        self.snapshot = snapshot
        self._resolution_cache = {}
        self.script = script if script in chinese_script.SCRIPTS else None
        self._fold = chinese_script.fold if self.script else (lambda text: text)
        self._categories = {}
        claims: dict[str, list[tuple[str, str, int, TermEntry]]] = {}
        disabled = {}
        for library in snapshot.libraries:
            for term in library.terms:
                if not term.confirmed or not term.correction_enabled:
                    continue
                # Explicit language spellings are owned by the user, including
                # independently stored Hans/Hant. Script fallback is legacy only.
                target = term.canonical if term.language and term.language != 'und' else self._written(term.canonical)
                spellings = (term.canonical, *term.aliases)
                for source in dict.fromkeys(spellings) if _summary_only else spellings:
                    if source:
                        if not term.correction_enabled:
                            key=self._key(source)
                            disabled[key]=max(disabled.get(key,-1),term.priority)
                            claims.setdefault(key,[])
                            continue
                        key = self._key(source)
                        if not _summary_only:
                            self._categories.setdefault(key, []).append(term.category)
                        claims.setdefault(key, []).append((target, library.id, term.priority, term))
                # 2026-10-25: the Chinese cleanup writes 漂泊者·男 as 漂泊者男; that
                # spelling reads as the term again. Anything written out wins.
                plain = symbol_free_spelling(term.canonical)
                if plain and term.correction_enabled:
                    self._categories.setdefault(self._key(plain), []).append(term.category)
                    claims.setdefault(self._key(plain), []).append((target, library.id, term.priority - 1, term))
        self._rules: dict[str, tuple[str, tuple[str, ...]]] = {}
        self._claim_ids = {}
        conflicts = {}
        for key, rows in sorted(claims.items()):
            if _summary_only and len(rows) == 1 and key not in disabled:
                target, owner, _, _ = rows[0]
                self._rules[key] = (target, (owner,))
                continue
            priority = max((row[2] for row in rows),default=-1)
            if disabled.get(key,-1) >= priority and key in disabled:
                conflicts[key]=TermConflict(key,(),tuple(sorted({row[1] for row in rows})), 'disabled_correction')
                continue
            top = [row for row in rows if row[2] == priority]
            targets = tuple(sorted({row[0] for row in top}))
            library_ids = tuple(sorted({row[1] for row in top}))
            if len(targets) != 1:
                conflicts[key] = TermConflict(key, targets, library_ids)
            else:
                self._rules[key] = (targets[0], library_ids)
                # Legacy names derive their ID from library and original spelling.
                # Usually both are already in the hit; retain only the exceptions.
                if any(term.concept_id or term.canonical != target for target, _, _, term in top):
                    self._claim_ids[key] = tuple(sorted({
                        term.concept_id or self._legacy_concept_id(owner, term.canonical)
                        for _, owner, _, term in top
                    }))
        self._pattern = None if _summary_only else self._compile(claims)
        # Do not collapse A->B->C. Reject a rule whose target itself changes;
        # canonical conflicts remain unchanged, which is stable on repeat.
        invalid = []
        for key, (target, libraries) in tuple(self._rules.items()):
            # A literal covering the entire unchanged target wins the
            # leftmost-longest match. Aliases and script conversions still scan.
            if not self.script and (key == target or target in conflicts or
                                    target in self._rules and self._rules[target][0] == target):
                continue
            if _summary_only and self._pattern is None:
                self._pattern = self._compile(claims)
            if self._scan(target, conflicts).text != target:
                invalid.append((key, target, libraries))
        for key, target, libraries in invalid:
            del self._rules[key]
            conflicts[key] = TermConflict(key, (target,), libraries, "non_terminal_mapping")
        self._conflicts = conflicts
        self.conflicts = tuple(conflicts[x] for x in sorted(conflicts))
        self.effective_term_count = len({target for target, _ in self._rules.values()})

    def _key(self, text: str) -> str:
        return self._fold(text).casefold()

    def _written(self, canonical: str) -> str:
        if not self.script:
            return canonical
        from ..subtitle_rules.chinese_script import convert_text
        return convert_text(canonical, self.script)

    @property
    def canonical_spellings(self) -> dict[str, str]:
        """Unambiguous case spellings from the same resolved priority rules.

        Conflicts and aliases to a different identity are excluded. Consumers
        may merge case variants for recall without deciding authority again.
        """
        return {key: target for key, (target, _) in self._rules.items()
                if key == self._key(target)}

    def _compile(self, keys):
        from .literal_automaton import RULE_VERSION, compiled
        libraries = tuple((lib.id, lib.revision) for lib in self.snapshot.libraries)
        return compiled(RULE_VERSION, libraries, self.script, tuple(keys))

    def resolve_batch(self, texts, *, scene=None):
        return tuple(self.resolve(text, scene=scene) for text in texts)

    @staticmethod
    def _legacy_concept_id(library_id, spelling):
        from uuid import NAMESPACE_URL, uuid5
        return "concept:" + uuid5(NAMESPACE_URL, "2byte:" + library_id + ":" + spelling).hex

    def identified_hits(self, resolution):
        """Return IDs of the exact winning spelling claims in this snapshot."""
        records = []
        for hit in resolution.hits:
            ids = self._claim_ids.get(self._key(hit.source))
            if ids is None:
                ids = sorted(self._legacy_concept_id(owner, hit.canonical) for owner in hit.library_ids)
            records.append(dict(hit.to_dict(), term_ids=list(ids)))
        return tuple(records)

    def _scan(self, text: str, conflicts: dict[str, TermConflict], blocked=None, scene=None) -> Resolution:
        if self._pattern is None:
            return Resolution(text, conflicts=tuple(conflicts.values()))
        pieces, hits, skipped = [], [], []
        cursor = 0
        context = None
        quantities = None
        quantity = None
        for match in self._pattern.finditer(self._fold(text)):
            source = text[match.start():match.end()]
            key = self._key(source)
            pieces.append(text[cursor:match.start()])
            conflict = conflicts.get(key)
            rule = self._rules.get(key)
            reason = (blocked or {}).get(key, '')
            if rule and source != rule[0] and not reason:
                if quantities is None:
                    from .proposal_safety import quantity_spans
                    quantities = quantity_spans(text)
                    quantity = next(quantities,None)
                while quantity and quantity[1] <= match.start():
                    quantity = next(quantities,None)
                if quantity and quantity[0] < match.end():
                    reason = 'quantity_in_context'
            if scene is not None and rule and not reason:
                from ..recognition.content_scene import alias_context_conflict
                if self.script:
                    # The topic words of the guard are written in 简体: check a 简体 view (same indexes).
                    from ..subtitle_rules.chinese_script import to_simplified
                    context = context if context is not None else to_simplified(text)
                    reason = alias_context_conflict(context, context[match.start():match.end()],
                        to_simplified(rule[0]), category=' '.join(self._categories.get(key, ())), scene=scene,
                        span=match.span())
                else:
                    reason = alias_context_conflict(text, source, rule[0],
                        category=' '.join(self._categories.get(key, ())), scene=scene, span=match.span())
            if reason:
                pieces.append(source)
                skipped.append(TermHit(match.start(), match.end(), source, source,
                    rule[1] if rule else (), reason))
            elif conflict is not None:
                pieces.append(source)
                skipped.append(TermHit(match.start(), match.end(), source, source,
                    conflict.library_ids, conflict.reason))
            elif rule is not None:
                target, libraries = rule
                if self.script and source != target and self._fold(source) == self._fold(target):
                    target = source  # only the script differs: already canonical
                pieces.append(target)
                if source != target:
                    hits.append(TermHit(match.start(), match.end(), source, target, libraries,
                        "case_normalization" if source.casefold() == target.casefold() else "confirmed_alias"))
                else:
                    skipped.append(TermHit(match.start(), match.end(), source, target, libraries, "already_canonical"))
            else:
                pieces.append(source)
            cursor = match.end()
        pieces.append(text[cursor:])
        return Resolution("".join(pieces), tuple(hits), tuple(skipped), tuple(conflicts.values()))

    def domain_blocked_libraries(self, scene) -> list[dict]:
        """Libraries whose aliases a user-selected scene of another domain blocks (see resolve)."""
        if scene is None or getattr(scene, 'source', '') != 'user_selected':
            return []
        from ..recognition.content_scene import library_domain
        rows = []
        for library in self.snapshot.libraries:
            domain_id, domain_name = library_domain(library)
            if (domain_id and domain_id not in scene.domain_ids and domain_name != scene.domain
                    and any(term.aliases for term in library.terms)):
                rows.append({'library_id': library.id, 'library_name': library.name,
                             'domain_id': domain_id, 'domain_name': domain_name,
                             'aliases': {self._key(alias) for term in library.terms for alias in term.aliases}})
        return rows

    @lru_cache(maxsize=16)
    def _blocked_aliases(self, domain, ids):
        from ..recognition.content_scene import library_domain
        blocked = {}
        for library in self.snapshot.libraries:
            domain_id, name = library_domain(library)
            if domain_id and domain_id not in ids and name != domain:
                blocked.update((self._key(alias), 'alias_domain_conflict')
                               for term in library.terms for alias in term.aliases)
        return blocked

    def resolve(self, text: str, *, scene=None, context_text: str = "") -> Resolution:
        original = str(text)
        # Same frozen scene and exact body across the pre/post editorial passes.
        # Cache only immutable Resolution objects. A changed body gets a new scan.
        cache_key = (original,scene)
        try:
            hash(cache_key)
        except TypeError:
            cache_key = None
        if cache_key is not None:
            cached = self._resolution_cache.get(cache_key)
            if cached is not None:
                return cached
        conflicts = self._conflicts
        blocked = (self._blocked_aliases(scene.domain, tuple(scene.domain_ids))
                   if getattr(scene, 'source', '') == 'user_selected' else {})
        result = self._scan(original, conflicts, blocked, scene)
        if not result.hits:
            if cache_key is not None:
                if len(self._resolution_cache)>=12000:
                    self._resolution_cache.clear()
                self._resolution_cache[cache_key] = result
            return result
        conflicts = dict(conflicts)
        # Adjacent replacements can create a new larger alias (甲+乙 -> AB).
        # Plan against the original text, rejecting the involved substitutions
        # until their output is stable; never execute a second replacement pass.
        for _ in range(len(result.hits) + 1):
            subsequent = self._scan(result.text, conflicts, blocked, scene)
            if subsequent.text == result.text:
                return result
            output_spans = []
            delta = 0
            for hit in result.hits:
                output_start = hit.start + delta
                output_end = output_start + len(hit.canonical)
                output_spans.append((output_start, output_end, hit))
                delta += len(hit.canonical) - len(hit.source)
            involved = [hit for a, b, hit in output_spans if any(
                next_hit.start < b and a < next_hit.end for next_hit in subsequent.hits)]
            for hit in involved or list(result.hits):
                key = self._key(hit.source)
                conflicts[key] = TermConflict(key, (hit.canonical,), hit.library_ids,
                    "non_idempotent_combination")
            result = self._scan(original, conflicts, blocked, scene)
        return result


def runtime_snapshot(legacy: Any | None = None) -> GlossarySnapshot:
    from ..recognition.run_context import get_runtime_context
    context = get_runtime_context()
    if not context.enable_domain_terms:
        return GlossarySnapshot()
    snapshot = getattr(context, "glossary_snapshot", None)
    if snapshot is not None:
        from .multilingual_terms import source_snapshot
        code = getattr(context, 'task_language', '') or getattr(context, 'requested_language', 'und')
        if code == 'zh': code = getattr(context, 'chinese_script', 'zh-Hans')
        return source_snapshot(snapshot, code)
    if legacy is None:
        import subtitle_core as legacy
    return snapshot_glossaries(legacy, legacy.runtime_enabled_glossary_ids())


def deletion_embedding(source: str, target: str) -> list[int] | None:
    """Source index of each target character when ``target`` only deletes.

    Matched right to left, so of two identical neighbours the later one is
    kept. None when ``target`` is not a strict subsequence of ``source``."""
    if not target or len(target) >= len(source):
        return None
    picks, cursor = [], len(source) - 1
    for char in reversed(target):
        while cursor >= 0 and source[cursor] != char:
            cursor -= 1
        if cursor < 0:
            return None
        picks.append(cursor)
        cursor -= 1
    return picks[::-1]


def spoken_characters(text: str) -> str:
    """``text`` without punctuation and spaces, the way the pipeline keeps its words."""
    from ..subtitle_rules.language_rules import CONTENT_CHAR_CLASS
    return "".join(re.findall(f"[{CONTENT_CHAR_CLASS}]", text))


def word_text_spans(source: str, words: Iterable[WordUnit]) -> list[tuple[int, int, WordUnit]] | None:
    """Where each word stands in ``source`` (its text without spaces), or None when they say something else.

    2026-12-31 (user's hour of game talk, MAI word times): the pipeline keeps the words of a
    line as bare characters, the line itself has its commas and full stops. Compared as they
    are, the two never agree, so writing 四 as 4 or one glossary name threw away the measured
    times of the whole line, and its captions were spread evenly over speech and silence alike.
    A mark the words do not carry belongs to no span.
    """
    words = [word for word in words if re.sub(r"\s", "", word.text)]
    texts = [re.sub(r"\s", "", word.text) for word in words]
    joined = "".join(texts)
    if joined.casefold() == source.casefold() and len(joined) == len(source):
        places = range(len(source))
    else:
        texts = [spoken_characters(text) for text in texts]
        joined = "".join(texts)
        places = [index for index, char in enumerate(source) if spoken_characters(char)]
        if not joined or len(places) != len(joined) or "".join(source[i] for i in places).casefold() != joined.casefold():
            return None
    spans, cursor = [], 0
    for word, text in zip(words, texts):
        if text:
            spans.append((places[cursor], places[cursor + len(text) - 1] + 1, word))
        cursor += len(text)
    return spans


def remap_words(original: str, text: str, words: Iterable[WordUnit], start: float,
                end: float, confidence: float = .0) -> list[WordUnit]:
    """Transfer whole existing word spans; replacements never invent acoustic anchors."""
    words = list(words)
    compact = lambda value: re.sub(r"\s", "", value)
    source, target = compact(original), compact(text)
    spans = word_text_spans(source, words)
    if spans is None:
        return [WordUnit(start, end, text, confidence)] if text else []
    # Punctuation the words never carried has no time of its own.
    anchors = [None] * len(source)
    for low, high, word in spans:
        anchors[low:high] = [word] * (high - low)
    unspoken = None in anchors
    if source.casefold() == target.casefold() and len(source) == len(target):
        return [WordUnit(word.start, word.end, target[low:high], word.probability) for low, high, word in spans]
    output = []
    kept = deletion_embedding(source, target)
    if kept is not None:
        # Pure deletion (stammer cleanup, removed filler): every remaining
        # character keeps its own spoken anchor; a repeated unit keeps the
        # later, fluent copy (这这次 -> 这次 keeps the 这 spoken before 次).
        output = [(char, anchors[index]) for char, index in zip(target, kept) if anchors[index] is not None]
    for op, a, b, c, d in (() if kept is not None else
                           SequenceMatcher(None, source, target, autojunk=False).get_opcodes()):
        if op == "equal":
            output.extend((char, anchors[a+index]) for index, char in enumerate(target[c:d])
                          if anchors[a+index] is not None)
        elif d > c:
            fresh = [char for char in target[c:d] if not unspoken or spoken_characters(char)]
            if not fresh:
                continue
            affected = [word for word in anchors[a:b] if word is not None] or [
                word for word in (next((w for w in reversed(anchors[:a]) if w is not None), None),
                                  next((w for w in anchors[b:] if w is not None), None)) if word is not None]
            anchor = WordUnit(min(x.start for x in affected) if affected else start,
                max(x.end for x in affected) if affected else end, "", confidence)
            output.extend((char, anchor) for char in fresh)
    result = []
    previous = None
    for char, anchor in output:
        if anchor is previous or (result and result[-1].start == anchor.start
                and result[-1].end == anchor.end and result[-1].probability == anchor.probability):
            result[-1].text += char
        else:
            result.append(WordUnit(anchor.start, anchor.end, char, anchor.probability))
        previous = anchor
    return result


def remap_literal_words(original: str, result: Resolution, words: Iterable[WordUnit],
                        start: float, end: float, confidence: float = .0) -> tuple[list[WordUnit], list[dict]]:
    """Map a confirmed spelling to the whole ORIGINAL pronunciation span.

    Explicit literal hit coordinates avoid SequenceMatcher treating characters
    shared with surrounding text as the nickname's acoustic anchors. The ID is
    one indivisible token, regardless of its English spelling length. Partial
    source tokens remain coarse and are never promoted to acoustic alignment.
    """
    words = list(words)
    compact = lambda value: re.sub(r"\s", "", str(value))
    source = compact(original)
    spans = word_text_spans(source, words) if words else None
    if not spans:
        return remap_words(original, result.text, words, start, end, confidence), []
    if original.casefold() == result.text.casefold():
        return remap_words(original, result.text, words, start, end, confidence), []
    mapped, proofs = [], []
    def unchanged(a, b):
        for lo, hi, word in spans:
            left, right = max(a, lo), min(b, hi)
            if left < right:
                mapped.append(WordUnit(word.start, word.end, source[left:right], word.probability))
    cursor = 0
    for hit in result.hits:
        a, b = len(compact(original[:hit.start])), len(compact(original[:hit.end]))
        unchanged(cursor, a)
        affected = [(lo, hi, word) for lo, hi, word in spans if lo < b and a < hi]
        precise = bool(affected) and affected[0][0] == a and affected[-1][1] == b
        audio_start = min(word.start for _, _, word in affected) if affected else start
        audio_end = max(word.end for _, _, word in affected) if affected else end
        mapped.append(WordUnit(audio_start, audio_end, hit.canonical,
                               min(word.probability for _, _, word in affected) if affected else confidence))
        proofs.append({"source": hit.source, "canonical": hit.canonical,
                       "source_start": hit.start, "source_end": hit.end,
                       "audio_start": audio_start, "audio_end": audio_end,
                       "source_words": [{"text": word.text, "start": word.start, "end": word.end}
                                        for _, _, word in affected],
                       "precision": "whole_original_word_span" if precise else "partial_source_token_coarse",
                       "acoustic_verified_spelling": False})
        cursor = b
    unchanged(cursor, len(source))
    return mapped, proofs


def _report_domain_blocked_libraries(resolver, scene, scanned, segments, legacy) -> list[dict]:
    """Say once, visibly, that an enabled library was not applied because of the scene.

    2026-11-18 (user's 鳴潮 special): the Home game field 「鸣潮声优特别节目」 did not name the
    鳴潮 library's domain, so all 51 confirmed サメ → 鎖暝 replacements were skipped and the
    only trace was ``alias_domain_conflict`` in the journal. Only libraries that actually
    lost a match in this run are reported.
    """
    blocked = resolver.domain_blocked_libraries(scene)
    if not blocked:
        return []
    counts = {row['library_id']: 0 for row in blocked}
    for row in scanned:
        for hit in row['matches']:
            if hit.get('reason') != 'alias_domain_conflict':
                continue
            key = resolver._key(hit.get('source', ''))
            for library in blocked:
                if key in library['aliases']:
                    counts[library['library_id']] += 1
    reported = [{**{k: v for k, v in row.items() if k != 'aliases'}, 'skipped_matches': counts[row['library_id']]}
                for row in blocked if counts[row['library_id']]]
    if not reported or legacy is None:
        return reported
    legacy.record_run_event('terminology_library_domain_blocked', scene_domain=scene.domain,
                            scene_source=scene.source, libraries=reported)
    add = getattr(legacy, 'add_review_item', None)
    try:
        from ..recognition.run_context import get_runtime_context
        existing = list(get_runtime_context().review_items or ())
    except Exception:
        existing = []
    # The resolver runs before and after proofreading; one review item per task is enough.
    if callable(add) and not any(item.get('category') == '词库未套用' for item in existing if isinstance(item, dict)):
        names = '、'.join(f"「{row['library_name']}」" for row in reported)
        total = sum(row['skipped_matches'] for row in reported)
        first = segments[0].start if segments else 0.0
        add(first, '词库未套用',
            f'词库{names}的领域与首页游戏名称「{scene.domain}」不符，{total} 处已确认别名没有替换。'
            '把游戏名称改成词库的领域名（或留空）后重新处理即可套用。',
            '', priority=2, severity='warning')
    return reported


def apply_resolution(segment, result: Resolution, snapshot: GlossarySnapshot) -> dict:
    """Write resolved names into one segment, its words and its receipt."""
    original = segment.text
    words = list(getattr(segment, "words", ()) or ())
    aligned = word_text_spans(re.sub(r"\s", "", original), words) is not None
    segment.words, span_mappings = remap_literal_words(original, result, words,
        segment.start, segment.end, segment.confidence)
    segment.text = result.text
    segment.final_text = result.text
    case_only = original.casefold() == result.text.casefold()
    source_span_mapped = bool(span_mappings) and all(
        row["precision"] == "whole_original_word_span" for row in span_mappings)
    receipt = {"snapshot_digest": snapshot.digest, "source": original, "result": result.text,
        "hits": [x.to_dict() for x in result.hits],
        "timing": "existing-word-spans" if aligned and words else "segment-only-no-word-alignment",
        "alignment_provenance": "exact_case_only" if case_only else
            "derived_term_source_span" if source_span_mapped else "term_local_mapping",
        "span_mappings": span_mappings, "acoustic_verified_spelling": False,
        "requires_acoustic_alignment": not case_only and not source_span_mapped}
    segment.caption_arbitration.setdefault("terminology_normalization", []).append(receipt)
    return receipt


def apply_to_segments(segments: list, snapshot: GlossarySnapshot, legacy: Any | None = None) -> list:
    resolver = prepared_resolver(snapshot)
    from ..recognition.content_scene import runtime_content_scene
    scene = runtime_content_scene()
    changes, scanned, matched, word_case_syncs = [], [], 0, []
    for segment in segments:
        result = resolver.resolve(segment.text, scene=scene)
        matches = [*result.hits, *result.skipped]
        matched += bool(matches)
        scanned.append({"segment_id": segment.segment_id, "match_count": len(matches),
                        "replacement_count": len(result.hits),
                        "matches": [hit.to_dict() for hit in matches]})
        if not result.hits:
            words = list(getattr(segment, "words", ()) or ())
            joined = re.sub(r"\s", "", "".join(word.text for word in words))
            body = re.sub(r"\s", "", segment.text)
            if words and joined != body and joined.casefold() == body.casefold():
                segment.words = remap_words(segment.text, segment.text, words,
                    segment.start, segment.end, segment.confidence)
                word_case_syncs.append(segment.segment_id)
            segment.final_text = segment.text
            continue
        receipt = apply_resolution(segment, result, snapshot)
        changes.append({"segment_id": segment.segment_id, **receipt})
    _report_domain_blocked_libraries(resolver, scene, scanned, segments, legacy)
    if legacy is not None:
        legacy.record_run_event("terminology_applied", snapshot_digest=snapshot.digest,
            segment_count=len(changes), replacement_count=sum(len(x["hits"]) for x in changes),
            segment_count_kind="changed_segments_legacy", scanned_segment_count=len(segments),
            matched_segment_count=matched, changed_segment_count=len(changes),
            word_case_sync_count=len(word_case_syncs), word_case_sync_segment_ids=word_case_syncs,
            scanned_term_count=len(resolver._rules), matches=scanned,
            conflicts=[x.to_dict() for x in resolver.conflicts], changes=changes)
    return segments
