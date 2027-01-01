"""Personal recognition learning from explicit listen-check decisions. No Qt; importable without the screens.

Only what a person decided by ear in 智能听校 (or marked as a recognition
correction) becomes a sample (listen_samples.py). Samples protect words the
person heard, bring similar doubtful words to the front, and offer confirmed
writings as suggestions. In shadow mode a small model (listen_model.py) orders the list, and similar cases
and earlier corrections are shown beside an item (listen_suggestions.py).
Nothing here removes or rewrites a word. One setting switches all of it off.
docs/architecture/listen-check-learning.md has the rules.
"""
from __future__ import annotations

import atexit
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import threading

from .adaptive_intent import clean, diff_parts, digest, matches
from .listen_intent import (ACOUSTIC, DECISIONS, PAIRS, POLARITY, POSITIONS, REASONS, changed_pair, classify_correction,
                            classify_move, confirmed_name, content, eligibility, features_of, sound_key, suspect_of)
from .listen_samples import AUDIO_CLIP_BYTES, FIELDS, Damaged, Missing, Newer, Store, path_for_samples, place_of

__all__ = ["record", "revoke", "restore", "stats", "advise", "reader", "for_recording", "enabled", "settings",
           "configure", "clear", "export", "import_", "rollback", "classify_correction", "classify_move",
           "eligibility", "samples", "disable_sample", "delete_sample", "recent", "undo_recent", "recalibrate",
           "active_samples", "attach_audio", "purge_audio", "shadow_log", "model_report", "compare_models", "recommend",
           "seed_synthetic", "signature", "can_undo", "shutdown", "scope_weight", "problem", "start_fresh", "agreement"]

DEFAULTS = dict(
    # 个人化识别
    enabled=True,                   # 启用个人化识别改进
    explicit_only=True,             # 只从听校里的明确决定学习
    recommend_from_edits=False,     # 从日常修改里推荐可以学习的案例
    use_streamer=False,             # 使用已确认主播的数据（确认过主播名字后再打开）
    auto_apply=False,               # 高可信的修正自动应用
    suggestions_only=True,          # 只给建议
    keep_audio=False,               # 保留短的声音证据
    shadow_mode=True,               # 影子模式：类似案例、以前的改法和影子模型；只排序和提示
    # 智能听校的选项
    auto_advance=True, auto_play=True, loop=False, repeat_pause=.6, pad_before=.8, pad_after=.6, rate=1.,
    prefer_vocals=False,
)
RATES = (1., .75, .5)
_SECONDS = dict(repeat_pause=5., pad_before=5., pad_after=5.)
SAME_PLACE_S = .3                   # as 兔白记忆: a kept word protects its place within 0.3 s
SUGGESTED = ("ASR_SUBSTITUTION", "TERMINOLOGY")
PATTERN_PROTECTS = 1.5              # about two recordings of the same context
STALE_BASELINE = .5                 # weight of samples older than a recalibration
SHADOW_SHARE = .4                   # how far the shadow model may move an item in the order
ASIDE = ".damaged-"
_FRESH_REFUSED = {"": "样本库可以正常读取，不用重新开始。", "busy": "样本库正被占用，请稍后再试。",
                  "newer": "样本库由较新的版本写入，请用那个版本打开，这里不改动它。"}
_cache, _cache_lock = {}, threading.Lock()
_pool, _pool_lock = {}, threading.Lock()


def _text(code):
    from ..i18n import tr
    return str(tr(REASONS[code]))


class _Lease:
    """The process's one connection to a store, lent to one caller at a time. ``close`` hands it back.

    Opening and closing a connection for every decision costs a checkpoint each time (about 15 ms);
    the connection therefore stays open until shutdown(). What was committed is already on disk.
    """

    def __init__(self, store, lock):
        self._store, self._lock = store, lock

    def __getattr__(self, name):
        return getattr(self._store, name)

    def close(self):
        self._lock.release()


def _key(path):
    return os.path.normcase(os.path.abspath(str(path if path is not None else path_for_samples())))


def _open(path=None, *, create=True):
    key = _key(path)
    with _pool_lock:
        entry = _pool.get(key)
        if entry is not None and not (os.path.isfile(key) and os.path.getsize(key)):
            _pool.pop(key)[0].close()       # the file was taken away, or emptied, under the open connection
            entry = None
        if entry is None:
            entry = _pool[key] = (Store(key, create=create, shared=True), threading.RLock())
    entry[1].acquire()
    return _Lease(*entry)


def _drop(path=None):
    """Let go of a connection that failed, so the next call opens the file afresh."""
    with _pool_lock:
        entry = _pool.pop(_key(path), None)
    if entry is not None:
        try:
            entry[0].close()
        except sqlite3.Error:
            pass
    with _cache_lock:
        _cache.pop(_key(path), None)


def shutdown():
    """Close every store this process holds open (application exit, tests)."""
    with _pool_lock:
        entries = list(_pool.values())
        _pool.clear()
    for store, lock in entries:
        with lock:
            store.close()
    with _cache_lock:
        _cache.clear()


atexit.register(shutdown)


def _read(path):
    """A store that already exists, or None. Reading never creates the file."""
    try:
        return _open(path, create=False)
    except Missing:
        return None


def _valid_settings(raw):
    values = {}
    for name, default in DEFAULTS.items():
        value = (raw or {}).get(name, default)
        if type(default) is bool:
            value = value if type(value) is bool else default
        elif name == "rate":
            value = float(value) if type(value) in (int, float) and float(value) in RATES else default
        else:
            value = (round(min(_SECONDS[name], max(0., float(value))), 2)
                     if type(value) in (int, float) and value == value else default)
        values[name] = value
    return values


def settings(path=None):
    """The 「个人化识别」 and listen-check options with their defaults."""
    try:
        store = _read(path)
        if store is None:
            return dict(DEFAULTS)
        with closing(store):
            return _valid_settings(store.settings())
    except (sqlite3.Error, OSError, ValueError, TypeError):      # Newer and a damaged value are ValueErrors
        return dict(DEFAULTS)


def configure(patch, path=None):
    """Change options. Unknown names and wrong types are refused; returns the options now in force."""
    unknown = sorted(set(patch) - set(DEFAULTS))
    if unknown:
        raise ValueError("未知的设置：" + ", ".join(unknown))
    for name, value in patch.items():
        default = DEFAULTS[name]
        if type(default) is bool and type(value) is not bool:
            raise ValueError(f"{name} 需要开或关")
        if name == "rate" and (type(value) not in (int, float) or float(value) not in RATES):
            raise ValueError("试听速度只能是 1.0、0.75 或 0.5")
        if name in _SECONDS and (type(value) not in (int, float) or not 0 <= value <= _SECONDS[name]):
            raise ValueError(f"{name} 需要 0 到 {_SECONDS[name]:g} 秒")
    with closing(_open(path)) as store:
        values = _valid_settings({**store.settings(), **patch})
        store.save_settings(values)
        if patch.get("keep_audio") is False:
            store.purge_audio()             # switching the clips off also removes the ones already kept
    return values


def enabled(path=None):
    return bool(settings(path)["enabled"])


# ---- contexts -------------------------------------------------------------------------------------

def _media(identity):
    from .adaptive_policy import audio_key
    identity = identity if isinstance(identity, dict) else {}
    return audio_key(identity), int((identity.get("selection") or {}).get("audio_stream", 0) or 0)


def _context(context):
    """The contract's context as plain scope values. A raw speaker label is never a streamer."""
    from .adaptive_policy import language_key
    if context is None:
        context = {}
    if not isinstance(context, dict):
        return _runtime_context(context)
    media, stream = _media(context.get("media_identity"))
    return dict(project=str(context.get("project_id") or "")[:128], media=media, stream=stream,
                language=language_key(context.get("language")),
                model=str(context.get("primary_model") or "")[:100],
                model_version=str(context.get("primary_version") or "")[:64],
                streamer=confirmed_name(context.get("streamer")),
                game=clean(context.get("game") or context.get("domain") or "", 128),
                glossary=sorted(str(g)[:64] for g in context.get("glossary_ids") or ())[:32],
                lanes=context.get("audio_lanes") if isinstance(context.get("audio_lanes"), dict) else {})


def project_streamer(project_id, *, new_recording=False):
    """An existing project never inherits the profile meant for the next recording."""
    if not project_id and not new_recording:
        return ""
    from .adaptive_memory import Store as MemoryStore, path_for_memory
    try:
        path = path_for_memory()
        if path.is_file():
            with MemoryStore(path) as memory:
                config = memory.settings()
                if config["mode"] != "off":
                    profile = memory.profile(project_id) if project_id else config
                    return confirmed_name(profile.get("streamer"))
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
        pass
    return ""


def _runtime_context(runtime):
    """A recognition task's context (RuntimeContext): what 兔白记忆 reads, plus the model's version when known."""
    from .adaptive_policy import context_for
    models = (getattr(runtime, "asr_settings_snapshot", None) or {}).get("models") or {}
    profile = getattr(runtime, "listen_profile", None) or {}
    # The recording is resolved as the memory resolves it: a rendered range counts as its one original.
    base = context_for(runtime, dict(game="", series="", streamer=""))
    # A run over one picked audio track of a project hears that track, whatever the file's own choice was.
    lane = (getattr(runtime, "recognition_snapshot", None) or {}).get("audio_source") or {}
    stream = base["stream"] if lane.get("ordinal") is None else int(lane["ordinal"])
    return dict(project=str(base["project"] or "")[:128], media=base["media"], stream=stream, lanes={},
                language=base["language"], model=base["model"],
                model_version=str(models.get("primary_asr_version") or models.get("qwen_asr_api_version") or "")[:64],
                streamer=confirmed_name(profile.get("streamer")),
                game=clean(base["game"] or profile.get("game") or "", 128), glossary=[])


def scope_weight(sample, ctx, options, baselines=()):
    """How much an old answer counts under another context, between 0 and 1.

    Another language: nothing. Then four factors are multiplied, each (same, known on one side
    only, different): streamer (1, 0.6, 0.3) and only while 「使用已确认的主播数据」 is on; game or
    domain (1, 0.85, 0.7); primary model (1, 0.7, 0.5); the version of the same model (1, 0.9,
    0.8). Unknown on both sides tells nothing apart and counts as the same. Answers from before
    a recalibration of this streamer and model count half.
    """
    if (sample.get("language") or "und") != (ctx.get("language") or "und"):
        return 0.

    def factor(theirs, ours, one_side, different):
        theirs, ours = theirs or "", ours or ""
        return 1. if theirs == ours else one_side if not theirs or not ours else different
    weight = factor(sample.get("game"), ctx.get("game"), .85, .7)
    if options.get("use_streamer"):
        weight *= factor(sample.get("streamer"), ctx.get("streamer"), .6, .3)
    model = factor(sample.get("model"), ctx.get("model"), .7, .5)
    weight *= model if model < 1. else factor(sample.get("model_version"), ctx.get("model_version"), .9, .8)
    for line in baselines:
        if (line.get("streamer", "") == (ctx.get("streamer") or "") and line.get("model", "") == (ctx.get("model") or "")
                and int(sample.get("born_version") or 0) <= int(line.get("version", 0))):
            weight *= STALE_BASELINE
            break
    return round(weight, 4)


# ---- record and revoke ----------------------------------------------------------------------------

def _recording(item, ctx):
    """(recording, audio stream) an item was heard in: the file's own choice, unless the item names its track."""
    holder = item.get("media") if isinstance(item.get("media"), dict) else {}
    media, stream = _media(holder.get("identity")) if holder.get("identity") else (ctx["media"], ctx["stream"])
    lane = ctx["lanes"].get(str(holder.get("lane") or ""))
    if isinstance(lane, dict):
        stream = int(lane.get("stream") or 0)
        if "media_identity" in lane:            # the track is another file
            media = _media(lane["media_identity"])[0]
    return media, stream


def _place(record, item, ctx):
    item = item or {}
    holder = item.get("media") if isinstance(item.get("media"), dict) else {}
    media, stream = _recording(item, ctx)
    span = record.get("source_time")
    clock = record.get("clock") or item.get("clock") or "source"
    if isinstance(span, (list, tuple)) and len(span) == 3:
        span, clock = span[:2], span[2] or clock
    if not (isinstance(span, (list, tuple)) and len(span) == 2):
        span = item.get("source_range")
    try:
        start, end = round(float(span[0]) * 1000), round(float(span[1]) * 1000)
        if start < 0 or end < start:
            raise ValueError
    except (TypeError, ValueError, IndexError):
        start = end = -1
    if clock != "source":
        media = ""                          # an edited timeline's clock is not the recording's: the project owns it
    return dict(media=media, stream=stream, clock=clock, start_ms=start, end_ms=end,
                place=place_of(media, stream, ctx["project"] or str(record.get("project_id") or "")),
                verified=holder.get("verified") is not False)


def _fields(record, item, ctx, where, intent):
    """The sample a decision makes, or the reason code why it makes none."""
    item = item or {}
    original, replacement = record.get("original_text"), record.get("replacement_text")
    suspect, before, after = suspect_of(record, item)
    suspect = content(suspect)
    if intent not in PAIRS and intent not in ("NUMBER_FORMAT", "PUNCTUATION") and not suspect:
        return "nothing_to_learn"
    texts = dict(original=original, corrected=original if replacement is None else replacement)
    for key, value in texts.items():
        cleaned = clean(value, 256)
        if value and not cleaned:
            return "unsafe_text"
        texts[key] = cleaned
    source = target = None
    if intent in PAIRS:
        pair = changed_pair(original, replacement)
        if pair is None and intent != "ASR_DELETION":
            return "nothing_to_learn"
        source, target = pair or (None, None)
    evidence = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
    primary = evidence.get("primary") if isinstance(evidence.get("primary"), dict) else {}
    reference = record.get("evidence_ref") if isinstance(record.get("evidence_ref"), dict) else {}
    others = [dict(model=str(o.get("model") or "")[:64], text=clean(o.get("text"), 128))
              for o in evidence.get("others") or () if isinstance(o, dict)][:6]
    firered = evidence.get("firered") if isinstance(evidence.get("firered"), dict) else {}
    if firered.get("text"):
        others.append(dict(model="firered", text=clean(firered["text"], 128)))
    model = str(primary.get("model") or reference.get("primary_model") or ctx["model"] or "")[:100]
    version = str(primary.get("version") or reference.get("primary_version") or ctx["model_version"] or "")[:64]
    reliability = evidence.get("speaker_reliability")
    scope = {k: v for k, v in dict(language=ctx["language"], streamer=ctx["streamer"], game=ctx["game"],
                                   model=model, model_version=version).items() if v}
    kind = str(item.get("kind") or "")[:32]
    return dict(
        place=where["place"], origin="user", decision=record["decision"], intent=intent,
        polarity=POLARITY.get(intent, 0), item=str(item.get("id") or record.get("item_id") or "")[:256],
        kind=kind, position=POSITIONS.get(kind, "other"), project=ctx["project"],
        cue=str(record.get("cue_id") or item.get("cue_id") or "")[:128], media=where["media"],
        stream=where["stream"], clock=where["clock"], start_ms=where["start_ms"], end_ms=where["end_ms"],
        suspect=suspect[:32], sound=sound_key(suspect[:32]), before=before, after=after, **texts,
        source=source, target=target, model=model, model_version=version,
        policy=str(evidence.get("policy") or reference.get("policy") or "")[:48], others=others or None,
        features=features_of(item), speaker=str(item.get("speaker") or evidence.get("speaker") or "")[:64],
        reliability=float(reliability) if type(reliability) in (int, float) else None,
        streamer=ctx["streamer"], game=ctx["game"], language=ctx["language"], glossary=ctx["glossary"] or None,
        scope=scope, made_at=str(record.get("made_at") or "")[:40],
        reason_code=str((item.get("reason") or {}).get("code") or "")[:48] if isinstance(item.get("reason"), dict) else "")


def _answer(record, item, ctx, where, intent):
    """What a decision that is not learned says about its place, or None when it answers nothing (不确定, 剪辑需要)."""
    if intent not in DECISIONS.get(record.get("decision"), ()):
        return None
    if POLARITY.get(intent):
        return dict(polarity=POLARITY[intent])
    fields = _fields(record, item, ctx, where, intent)
    return fields if isinstance(fields, dict) else None


def _sync_terms(store):
    """Keep the glossary's own review list (its public interface, never a glossary itself) in step with the samples.

    A confirmed term stands there for as long as its sample counts: undo, 「撤销最近一次学习」, switching off,
    deleting, clearing and a rollback take it out; redo and switching on put it back. What the person accepted
    or dismissed in that list stays as they left it. A list that cannot be written is tried again next time.
    """
    try:
        due = [(token, live) for token, stands, live in store.offers() if stands != (live is not None)]
        if not due:
            return
        from .glossary_learning import GlossaryLearningStore
        terms = GlossaryLearningStore()
        gone = [token for token, live in due if live is None]
        if gone:
            terms.revert_evidence(gone)
        for token, live in due:
            if live is not None:
                terms.record_manual_edit(live["original"], live["corrected"], project=live["project"] or "",
                                         context=live["corrected"][:240], origin="user_manual", source="listen_check",
                                         token=token, glossary_ids=tuple(live["glossary"] or ()), language=live["language"] or "und")
            store.offered(token, live is not None)
    except Exception:
        pass                                # the review list is a convenience; the sample is already kept


def record(decision_record, *, item=None, context=None, path=None):
    """Keep what a listen-check decision teaches. {sample_id | None, learned, reason, reason_text}.

    Whatever the caller states, only a user's eligible decision becomes a sample
    (listen_intent.eligibility). A decision that teaches nothing still stops an
    older sample of the same place from counting, unless it repeats that sample's
    answer: then the older one, which was heard, stands (``kept_sample``: its id).
    """
    record_ = dict(decision_record or {})

    def answer(sample, reason, **more):
        return dict(sample_id=sample, learned=sample is not None, reason=reason, reason_text=_text(reason), **more)
    try:
        ctx = _context(context)
        options = settings(path)
        verdict = eligibility(record_)
        reason = verdict["reason"]
        if verdict["eligible"] and not options["enabled"]:
            reason = "off"
        elif verdict["eligible"] and options["explicit_only"] and str(record_.get("source") or "listen_check") not in (
                "listen_check", "marked_correction"):
            reason = "not_listen_check"
        where = _place(record_, item, ctx)
        decision_id = str(record_.get("decision_id") or "")
        log = dict(id=decision_id, item=str((item or {}).get("id") or record_.get("item_id") or "")[:256],
                   project=ctx["project"], decision=record_.get("decision"), intent=verdict["intent"],
                   made_by=record_.get("made_by"), made_at=str(record_.get("made_at") or "")[:40], reason=reason)
        fields = None
        if reason == "ok" and not where["verified"]:
            reason = "nothing_to_learn"     # the sound that was played is not the recording that was recognised
        if reason == "ok" and not decision_id:
            reason = "unknown_decision"
        if reason == "ok":
            fields = _fields(record_, item, ctx, where, verdict["intent"])
            if isinstance(fields, str):
                reason, fields = fields, None
        if fields is None:
            if record_.get("made_by") == "user" and record_.get("decision") in DECISIONS and decision_id:
                store = _read(path)
                if store is not None:
                    with closing(store):
                        suspect = content(suspect_of(record_, item or {})[0])[:32]
                        place = (where["place"], suspect, where["start_ms"], where["end_ms"])
                        said = _answer(record_, item, ctx, where, verdict["intent"])
                        kept = store.standing(*place, said, anchor=log["item"]) if said else None
                        if kept:
                            return answer(None, reason, intent=verdict["intent"], kept_sample=kept)
                        store.supersede(*place, dict(log, reason=reason), anchor=log["item"])
                        _forget(store)
                        _sync_terms(store)
            return answer(None, reason, intent=verdict["intent"])
        with closing(_open(path)) as store:
            sample, how = store.put(fields, log)
            if (fields["intent"] == "TERMINOLOGY" and how in ("added", "replaced") and isinstance(context, dict)
                    and context.get("offer_terms", True)):
                store.offer(decision_id, sample, fields["original"], fields["corrected"])
            _forget(store)
            _sync_terms(store)
        if how == "taken_back":
            return answer(None, how, intent=fields["intent"])
        return answer(sample, "ok", intent=fields["intent"], change=how)
    except sqlite3.OperationalError:
        return answer(None, "busy")
    except (sqlite3.Error, Newer, OSError, ValueError, TypeError, KeyError):
        _drop(path)
        return answer(None, "unreadable")


def _undo_step(decision_id, path, change):
    try:
        store = _read(path)
        if store is None:
            return False
        with closing(store):
            done = change(store, str(decision_id))
            _forget(store)
            _sync_terms(store)
        return done
    except (sqlite3.Error, Damaged, Newer, OSError):
        return False


def revoke(decision_id, path=None):
    """Undo of a decision: its sample stops counting and the decision before it is in force again."""
    return _undo_step(decision_id, path, lambda store, key: store.revoke(key))


def restore(decision_id, path=None):
    """Redo of a decision undone in the project. Not of one that 「撤销最近一次学习」 or a deletion took back."""
    return _undo_step(decision_id, path, lambda store, key: store.restore(key))


# ---- what the samples say -------------------------------------------------------------------------

def _forget(store):
    with _cache_lock:
        _cache.pop(_key(store.path), None)


class _Index:
    """Usable samples of one store state, read once."""

    def __init__(self, store):
        self.state = store.state()
        self.options = _valid_settings(store.settings())
        self.baselines = [dict(b, version=int(b.get("version", 0))) for b in store.get("baselines", []) or []]
        self.synthetic = bool(store.get("synthetic", False))
        self.model = store.get("model", None)
        rows = store.db.execute(
            """SELECT id,place,media,stream,start_ms,end_ms,suspect,sound,before,after,position,intent,polarity,
                      source,target,model,model_version,streamer,game,language,features,born,origin,clock,
                      item,original,corrected,reason_code
               FROM samples WHERE died IS NULL AND valid=1 AND disabled=0""").fetchall()
        import json
        self.rows = []
        for row in rows:
            item = dict(row)
            item["features"] = json.loads(item["features"]) if item["features"] else None
            item["born_version"] = item.pop("born")
            self.rows.append(item)
        self.by_place, self.pairs, self.codes, self.groups = {}, [], {}, {}
        by_sound = {}
        for row in self.rows:
            if row["polarity"]:
                by_sound.setdefault(row["sound"], []).append(row)
                if row["clock"] == "source" and row["start_ms"] >= 0:
                    self.by_place.setdefault((row["place"], row["suspect"]), []).append(
                        (row["start_ms"] / 1000, row["end_ms"] / 1000, row["polarity"]))
            # A word the model missed belongs to its place; only a wrong writing can come back elsewhere.
            if row["intent"] in SUGGESTED and row["source"] and row["target"]:
                self.pairs.append(row)
        if by_sound:
            import numpy as np
            code = lambda value: self.codes.setdefault(value, len(self.codes))
            for sound, members in by_sound.items():
                recordings = {}
                self.groups[sound] = dict(
                    rows=members,
                    suspect=np.array([code(r["suspect"]) for r in members]),
                    position=np.array([code(r["position"] or "other") for r in members]),
                    before=np.array([code(sound_key(content(r["before"])[-1:])) for r in members]),
                    after=np.array([code(sound_key(content(r["after"])[:1])) for r in members]),
                    invented=np.array([r["polarity"] > 0 for r in members]),
                    # One vote per recording: the strongest similar answer of each.
                    media=np.array([recordings.setdefault(r["media"] or r["place"], len(recordings)) for r in members]),
                    recordings=len(recordings))


def _index(path=None):
    """The index of the store as it is now, or None when there is no store."""
    key = _key(path)
    store = _read(path)
    if store is None:
        return None
    with closing(store):
        state = store.state()
        with _cache_lock:
            cached = _cache.get(key)
        if cached is not None and cached.state == state:
            return cached
        index = _Index(store)
    with _cache_lock:
        _cache.clear()
        _cache[key] = index
    return index


def _view(item):
    """(word, position, sound before, sound after) of a listen item or of a recognition edge word."""
    if "suffix" in item:                    # tail_evidence.candidates
        word = content(item.get("suffix"))
        before, after = content(item.get("context"))[-1:], content(item.get("after"))[:1]
    else:
        text, span = str(item.get("text") or ""), item.get("span")
        if isinstance(span, (list, tuple)) and len(span) == 2 and 0 <= span[0] < span[1] <= len(text):
            word = content(text[span[0]:span[1]])
            before, after = content(text[:span[0]])[-1:], content(text[span[1]:])[:1]
        else:
            word, before, after = content(suspect_of({}, item)[0]), "", ""
    return word, POSITIONS.get(str(item.get("kind") or ""), "other"), sound_key(before), sound_key(after)


def _similar(index, ctx, word, position, before, after, weights):
    """(invented, spoken) weight of confirmed cases like this one, one vote per recording.

    A case counts in full when the word, its position and both neighbouring sounds are the same;
    another character of the same sound 0.7, another position 0.6, each differing neighbour -0.2
    (so 0.6 when neither neighbour is the same).
    """
    sound = sound_key(word)
    group = index.groups.get(sound)
    if group is None:
        return 0., 0.
    import numpy as np
    scope = weights.get(sound)
    if scope is None:
        scope = weights[sound] = np.array([scope_weight(r, ctx, index.options, index.baselines) for r in group["rows"]])
    code = index.codes.get
    # Nothing before (or after) on both sides is the same neighbourhood too: both words end their line.
    near = .6 + .2 * (group["before"] == code(before, -1)) + .2 * (group["after"] == code(after, -1))
    weight = (scope * np.where(group["suspect"] == code(word, -1), 1., .7)
              * np.where(group["position"] == code(position, -1), 1., .6) * near)
    totals = []
    for mask in (group["invented"], ~group["invented"]):
        best = np.zeros(group["recordings"])
        np.maximum.at(best, group["media"][mask], weight[mask])
        totals.append(float(best.sum()))
    return totals[0], totals[1]


def _same_place(index, place, word, start, end):
    """+1 / -1 when the person already decided this very place, else 0. Seconds on the recording's clock."""
    answer = 0
    for low, high, polarity in index.by_place.get((place, word), ()):
        if low < end + SAME_PLACE_S and start < high + SAME_PLACE_S:
            if polarity < 0:
                return -1
            answer = 1
    return answer


def _measured_rows(index, synthetic):
    """The measured answers the model may learn from: the person's own, never those of an imported file."""
    origins = ("user", "synthetic") if synthetic else ("user",)
    return [dict(r, weight=1.) for r in index.rows if r["intent"] in ACOUSTIC and r["features"] and r["origin"] in origins]


def _shadow_model(index, path):
    """The fitted model of this store state; fitted again when enough new measured answers arrived,
    or as soon as one it may have learned from was switched off, taken back or answered otherwise."""
    from . import listen_model
    rows = _measured_rows(index, index.synthetic)
    model = index.model
    stale = (model is None or model.get("stale") or model.get("fit") != listen_model.FIT
             or abs(len(rows) - int(model.get("samples", 0))) >= max(5, len(rows) // 20))
    if stale:
        model = listen_model.fit(rows, version=index.state[1], synthetic=index.synthetic)
        try:
            with closing(_open(path)) as store, store.transaction():
                if store.state()[:2] == index.state[:2]:
                    store.set("model", model)
        except (sqlite3.Error, OSError):
            pass
        index.model = model
    return model


def _shadow_entry(model, features):
    from . import listen_model
    from ..i18n import tr
    base = dict(state=model["state"], fit=model["fit"], samples=model.get("samples", 0), media=model.get("media", 0),
                synthetic=bool(model.get("synthetic")), probability=None)
    if model["state"] == "not_enough_data":
        return dict(base, need_samples=model["need_samples"], need_media=model["need_media"],
                    text=str(tr("数据不足，影子模型还没有开始估计")))
    validation = model.get("validation", {})
    base["validation"] = dict(tested=validation.get("tested"), folds=validation.get("folds"),
                              brier=validation.get("logistic", {}).get("brier"),
                              plain_share_brier=validation.get("prior", {}).get("brier"),
                              auc=validation.get("logistic", {}).get("auc"))
    if model["state"] != "ready":
        return dict(base, text=str(tr("影子模型在留出的录音上不比直接看比例更准，暂不参与排序")))
    probability = listen_model.predict(model, features)
    if probability is None:
        return dict(base, text=str(tr("这一处没有声音测量，影子模型不估计")))
    verdict = "likely_extra" if probability >= .8 else "likely_spoken" if probability <= .2 else "unsure"
    return dict(base, probability=probability, verdict=verdict,
                text=str(tr("影子模型只参与排序，不会删字")))


def advise(items, context=None, path=None):
    """{item_id: {rank_delta, protect, basis, shadow, known, codes}} from similar confirmed cases.

    ``rank_delta`` is between -1 and 1 (above 0: listen to it earlier). ``protect``: the
    person confirmed this place as spoken, or the same pattern in about two recordings
    without a contrary answer. The same text confirmed both ways moves nothing far. With
    the feature off every item gets the neutral entry.

    With 「影子模式」 on, an item with similar places or an earlier correction also gets ``hints`` (ready
    sentences), ``similar`` and ``correction`` (what they are made from, listen_suggestions.py). They are
    shown and logged; nothing applies them.
    """
    from ..i18n import tr
    from . import listen_suggestions as suggest
    items = list(items or ())
    neutral = lambda: dict(rank_delta=0., protect=False, basis=[], shadow=None, known=None, codes=[])
    result = {str(item.get("id")): neutral() for item in items}
    try:
        index = _index(path)
    except Exception:                       # as reader(): no advice from a store that did not answer
        return result
    if index is None or not index.options["enabled"]:
        return result
    ctx, weights, logged, seen, suggested = _context(context), {}, [], [], []
    quiet = not index.options["shadow_mode"]
    model = None if quiet else _shadow_model(index, path)
    for item in items:
        entry = result[str(item.get("id"))]
        word, position, before, after = _view(item)
        where = _place({}, item, ctx)
        place = where["place"]
        start, end = (where["start_ms"] / 1000, where["end_ms"] / 1000) if where["start_ms"] >= 0 else (None, None)
        if word:
            same = _same_place(index, place, word, start, end) if start is not None and where["clock"] == "source" else 0
            invented, spoken = _similar(index, ctx, word, position, before, after, weights)
            if same < 0:
                entry.update(known="real", protect=True, rank_delta=-1.)
                entry["basis"].append(str(tr("你确认过这里确实有说")))
                entry["codes"].append("same_place_real")
            elif same > 0:
                entry.update(known="extra", rank_delta=1.)
                entry["basis"].append(str(tr("你确认过这里是多出来的字")))
                entry["codes"].append("same_place_extra")
            if invented or spoken:
                total = invented + spoken
                move = (invented - spoken) * abs(invented - spoken) / total
                if not same:
                    entry["rank_delta"] = round(move / (1. + abs(move)), 4)
                if invented:
                    entry["basis"].append(str(tr("相近的情况你确认过多字（约 {count} 份录音）", count=max(1, round(invented)))))
                    entry["codes"].append(f"similar_extra:{invented:.2f}")
                if spoken:
                    entry["basis"].append(str(tr("相近的情况你确认过确实有说（约 {count} 份录音）", count=max(1, round(spoken)))))
                    entry["codes"].append(f"similar_real:{spoken:.2f}")
                if invented and spoken:
                    entry["basis"].append(str(tr("同样的字两种情况都确认过，不偏向任何一边")))
                    entry["codes"].append("conflict")
                elif spoken >= PATTERN_PROTECTS and not same:
                    entry["protect"] = True
        if quiet:
            continue
        alike = suggest.similar(index, ctx, item, _view(item), place, start, end)
        fix = suggest.correction(index, ctx, item, place, start, end)
        if alike or fix:
            entry.update(similar=alike, correction=fix, hints=[found["sentence"] for found in (alike, fix) if found])
        if fix and not entry["known"]:
            entry["rank_delta"] = max(entry["rank_delta"], suggest.CORRECTION_RANK)
        seen.append(dict(item=str(item.get("id")), place=place, suspect=word[:32], project=ctx["project"],
                         start_ms=where["start_ms"]))
        suggested.extend(suggest.ledger_rows(str(item.get("id")), alike, fix))
        features = features_of(item)
        shadow = entry["shadow"] = _shadow_entry(model, features)
        if shadow.get("probability") is not None:
            if not entry["known"]:
                entry["rank_delta"] = round(max(-1., min(1., entry["rank_delta"] + SHADOW_SHARE * (shadow["probability"] - .5))), 4)
            entry["codes"].append(f"shadow:{shadow['probability']:.2f}")
            if entry["known"]:
                continue                    # the model may have learned from this very answer: no prediction
            logged.append(dict(item=str(item.get("id")), place=place, start_ms=round(start * 1000) if start is not None else None,
                               suspect=word[:32], project=ctx["project"], fit=f"{model['fit']}@{model.get('version', 0)}",
                               version=index.state[1], state="ready", probability=shadow["probability"],
                               verdict=shadow["verdict"], basis=dict(samples=shadow["samples"], media=shadow["media"])))
    if seen:
        try:
            with closing(_open(path)) as store:
                if logged:
                    store.log_shadow(logged)
                store.log_suggestions(seen, suggested)
        except (sqlite3.Error, OSError, ValueError):
            pass                            # the list is shown without its bookkeeping
    return result


class Reader:
    """What the samples say to one recognition task. Frozen when made; may protect or order, never remove."""

    def __init__(self, ctx, index=None, *, readable=True):
        self.context, self.index, self.readable = ctx, index, readable
        self.active = bool(index is not None and index.options["enabled"] and index.rows)
        self.options = index.options if index is not None else dict(DEFAULTS)
        self._weights = {}
        self.place = place_of(ctx["media"], ctx["stream"], ctx["project"])
        self.signature = digest("listen", index.state[0], index.state[1], self.options["enabled"],
                                self.options["use_streamer"],
                                ctx["streamer"] if self.options["use_streamer"] else "") if self.active else ""

    def protects(self, start, end, text):
        """A person heard this word at this place of this recording. Seconds on the recognition clock."""
        if not self.readable:
            return True                     # the store exists and did not answer: it may hold this very word
        if not self.active or not self.context["media"]:
            return False
        return _same_place(self.index, self.place, content(text), float(start), float(end)) < 0

    def confirmed_extra(self, start, end, text):
        """A person heard that this word is not said at this place of this recording."""
        if not self.active or not self.readable or not self.context["media"]:
            return False
        return _same_place(self.index, self.place, content(text), float(start), float(end)) > 0

    def history(self, item):
        """{removed, restored}: recordings of the same context in which the person decided so about this word."""
        if not self.active or not self.readable:
            return dict(removed=0., restored=0.)
        word, position, before, after = _view(item if isinstance(item, dict) else dict(suffix=item, kind="final_word"))
        invented, spoken = _similar(self.index, self.context, word, position, before, after, self._weights)
        return dict(removed=round(invented, 3), restored=round(spoken, 3))

    def weight(self, item):
        """How much earlier this word should be heard: confirmed inventions minus confirmed words, never below 0."""
        counts = self.history(item)
        value = max(0, int(round(counts["removed"] - counts["restored"])))
        if isinstance(item, dict) and "start" in item and "end" in item and self.confirmed_extra(
                item["start"], item["end"], item.get("suffix") or ""):
            value += 2                      # this very place was confirmed as invented: hear it first
        return value

    def review_only(self, item):
        """The pattern was confirmed as spoken (or both ways): list the word for a person, do not remove it."""
        if not self.readable:
            return True
        counts = self.history(item)
        return bool(counts["restored"] >= PATTERN_PROTECTS and not counts["removed"]
                    or (counts["restored"] >= .6 and counts["removed"] >= .6))

    def corrections(self, text, context=None):
        """Suggestions [{span, replacement, basis, ...}] from writings the person confirmed. Never applied here."""
        if not self.active or not self.readable or not text:
            return []
        from ..i18n import tr
        ctx = _context(context) if context is not None else self.context
        votes = {}
        for row in self.index.pairs:
            weight = scope_weight(row, ctx, self.options, self.index.baselines)
            if weight and matches(row["source"], text):
                targets = votes.setdefault(row["source"], {})
                media = targets.setdefault(row["target"], {})
                key = row["media"] or row["place"]
                media[key] = max(media.get(key, 0.), weight)
                media.setdefault("#intent", row["intent"])
        found = []
        for source, targets in votes.items():
            if len(targets) != 1:
                continue                    # the same writing corrected two ways: no side is taken
            (target, media), = targets.items()
            intent = media.pop("#intent")
            count, total = len(media), sum(media.values())
            at = text.index(source)
            sure = bool(self.options["auto_apply"] and not self.options["suggestions_only"] and count >= 3 and total >= 2.4)
            found.append(dict(span=[at, at + len(source)], replacement=target, intent=intent, recordings=count,
                              weight=round(total, 3), auto=sure,
                              basis=[str(tr("你在 {count} 份录音里确认过这样改", count=count))]))
        return sorted(found, key=lambda x: x["span"])

    def trusted_correction(self, item, *, terms=()):
        """A single unambiguous substitution for this doubt, never an insertion, cut or blind batch."""
        if (not self.active or self.index.synthetic or not self.options["auto_apply"]
                or self.options["suggestions_only"] or not self.context["media"]
                or self.context["language"] == "und" or item.get("state") != "open"
                or item.get("label_case") or item.get("gone") or not item.get("cue_id")
                or ((item.get("evidence") or {}).get("learned") or {}).get("protect")):
            return None
        text, span = item.get("text") or "", item.get("span")
        if not span or span[0] >= span[1]:
            return None
        match = [c for c in self.corrections(text) if c["span"][0] < span[1] and span[0] < c["span"][1]]
        if len(match) != 1 or not match[0]["auto"]:
            return None
        choice = match[0]
        start, end = choice["span"]
        source, target = text[start:end], choice["replacement"]
        # changed_pair includes context to disambiguate a short word. The *actual* edit,
        # not just those context characters, must lie inside the heard doubt.
        left, old, new, _ = diff_parts(source, target)
        low, high = start+left, start+left+len(old)
        if not old or not new or not (span[0] <= low < high <= span[1]):
            return None
        for term in terms:
            if term and text.find(term, max(0, low-len(term)+1), high+len(term)-1) >= 0:
                return None
        # The suggestion count can include imported answers, the same file, or a known project
        # without a recording. None of those is independent first-hand evidence for applying one.
        votes = {}
        current = _place({}, item, self.context)["media"]
        if not current:
            return None
        for row in self.index.pairs:
            if row["source"] != source or row["origin"] != "user" or not row["media"] or row["media"] == current:
                continue
            weight = scope_weight(row, self.context, self.options, self.index.baselines)
            if weight:
                if row["target"] != target:
                    return None
                votes[row["media"]] = max(votes.get(row["media"], 0.), weight)
        if len(votes) < 3 or sum(votes.values()) < 2.4:
            return None
        return dict(source=source, target=target, line=text[:start]+target+text[end:], intent=choice["intent"])


def reader(context=None, path=None):
    """The reader for one context. Always an object; with the feature off or no samples it protects nothing."""
    ctx = _context(context)
    try:
        index = _index(path)
    except sqlite3.OperationalError:
        try:
            index = _index(path)            # a writer held the file for a moment
        except Exception:
            return _unreadable(ctx)
    except Exception:                       # whatever went wrong (a damaged value too): not read, so nothing is let go
        _drop(path)
        return _unreadable(ctx)
    if (index and index.options["enabled"] and index.options["use_streamer"] and not ctx["streamer"]
            and context is not None and not isinstance(context, dict)):
        ctx["streamer"] = project_streamer(ctx["project"], new_recording=True)
    return Reader(ctx, index)


def _unreadable(ctx):
    try:
        from ..diagnostics.event_log import emit
        emit("listen_samples.unreadable", level="WARN", result="words_kept")
    except Exception:
        pass
    return Reader(ctx, None, readable=False)


def signature(context=None, path=None):
    """A short value that changes when the samples could change a recognition of this context ("" = no effect)."""
    return reader(context, path).signature


class _Plan:
    def __init__(self, inner, mine):
        self.inner, self.mine = inner, mine

    def valid(self):
        return (self.inner is None or self.inner.valid()) and enabled()

    def __getattr__(self, name):
        if self.inner is None:
            raise AttributeError(name)
        return getattr(self.inner, name)


class Combined:
    """兔白记忆's Preferences and the listen samples behind one face (adaptive_acoustics.Preferences' interface)."""

    def __init__(self, memory, mine):
        self.memory, self.samples = memory, mine
        self.readable = (memory is None or memory.readable) and mine.readable
        self.plan = _Plan(memory.plan if memory is not None else None, mine)
        self.learned = bool(getattr(memory, "learned", False))

    def priority(self, finding):
        return self.memory.priority(finding) if self.memory is not None else 0

    def word_history(self, char):
        counts = self.memory.word_history(char) if self.memory is not None else dict(removed=0, restored=0)
        mine = self.samples.history(dict(suffix=char, kind="final_word"))
        return dict(removed=counts.get("removed", 0) + int(round(mine["removed"])),
                    restored=counts.get("restored", 0) + int(round(mine["restored"])))

    def protects_word(self, start, end, char):
        return bool(self.memory is not None and self.memory.protects_word(start, end, char)) or self.samples.protects(start, end, char)

    def protect(self, finding, pcm):
        if self.memory is not None and self.memory.protect(finding, pcm):
            return True
        return finding.get("kind") == "unsupported_tail" and self.samples.protects(
            finding["start"], finding.get("evidence_end", finding["end"]), finding.get("suffix", ""))

    def review_only(self, item):
        return self.samples.review_only(item)

    def confirmed_extra(self, start, end, char):
        return self.samples.confirmed_extra(start, end, char)

    def weight(self, item):
        return self.samples.weight(item)


def for_recording(context, memory=None):
    """Drop-in for adaptive_acoustics.for_recording: 兔白记忆 together with the listen samples.

    With personal recognition off, or no sample that can speak, this is exactly what
    adaptive_acoustics.for_recording returns. ``memory``: that function, when the caller
    already holds it.
    """
    if memory is None:
        from .adaptive_acoustics import for_recording as memory
    known = memory(context)
    if getattr(context, "shard_id", None) or getattr(context, "language_guard_repair", False):
        return known
    mine = reader(context)
    if mine.readable and not mine.active:
        return known
    return Combined(known, mine)


# ---- management -----------------------------------------------------------------------------------

def stats(context=None, path=None):
    """Counts for the screens. ``shadow`` says plainly whether the small model has shown anything yet."""
    from . import listen_model
    from .listen_suggestions import agreement as compare
    empty = dict(confirmed_errors=0, confirmed_real=0, samples=0, model_samples=0, updated_at=None, version=0,
                 shadow=dict(state="not_enough_data", samples=0, media=0, need_samples=listen_model.MIN_SAMPLES,
                             need_media=listen_model.MIN_MEDIA, evidence="none", predicted=0, answered=0, agreed=0),
                 media=0, disabled=0, invalid=0, synthetic=False, by_intent={}, bytes=0, readable=True,
                 enabled=True, problem="", suggestions=compare(()))
    try:
        # The whole store is read as recognition reads it: what makes recognition hold every word is said here too.
        index = _index(path)
        if index is None:
            return empty
        with closing(_open(path, create=False)) as store:
            ctx = _context(context) if context is not None else None
            where, values = ("language=?", (ctx["language"],)) if ctx else ("", ())
            counts = store.statistics(where, values)
            model = store.get("model", None) or {}
            ledger = store.shadow_record()
            synthetic = bool(store.get("synthetic", False))
            result = dict(
                confirmed_errors=counts["errors"], confirmed_real=counts["kept"], samples=counts["usable"],
                model_samples=counts["measured"], updated_at=counts["updated"] or None, version=store.version(),
                media=counts["media"], disabled=counts["disabled"], invalid=counts["invalid"], synthetic=synthetic,
                by_intent=counts["by_intent"], bytes=store.path.stat().st_size, readable=True, problem="",
                enabled=index.options["enabled"], suggestions=compare(store.suggestions()),
                audio=store.audio_usage(),
                shadow=dict(state=model.get("state", "not_enough_data"), samples=counts["measured"], media=counts["media"],
                            need_samples=listen_model.MIN_SAMPLES, need_media=listen_model.MIN_MEDIA,
                            # Agreement with later decisions is the only evidence there is; below 20 answers it says nothing.
                            evidence="prospective" if ledger["answered"] >= 20 else "none", **ledger))
            if ctx and ctx["project"]:
                here = store.statistics("project=?", (ctx["project"],))
                result["project"] = dict(confirmed_errors=here["errors"], confirmed_real=here["kept"], samples=here["usable"])
            return result
    except Exception as error:
        _drop(path)
        return dict(empty, readable=False, problem=_problem_of(error))


def _problem_of(error):
    if isinstance(error, sqlite3.OperationalError) and any(word in str(error) for word in ("locked", "busy")):
        return "busy"
    return "newer" if isinstance(error, Newer) else "damaged"


def problem(path=None):
    """Why the samples cannot be read: "" (they can, or there are none yet), "busy", "newer" or "damaged".

    While there is a problem, recognition keeps every doubtful word.
    """
    try:
        _index(path)
        return ""
    except Exception as error:
        _drop(path)
        return _problem_of(error)


def start_fresh(path=None):
    """Begin an empty store where the present one is damaged. The damaged files stay beside it under another name.

    Only for a damaged one, and only when the person asks: until then recognition keeps every doubtful word.
    Returns the kept file's path.
    """
    from datetime import datetime
    if (why := problem(path)) != "damaged":
        raise ValueError(_FRESH_REFUSED[why])
    _drop(path)
    source = Path(path) if path is not None else path_for_samples()
    kept = source.with_name(f"{source.stem}{ASIDE}{datetime.now():%Y%m%d-%H%M%S-%f}{source.suffix}")
    os.replace(source, kept)
    for suffix in ("-wal", "-shm"):
        if os.path.exists(f"{source}{suffix}"):
            os.replace(f"{source}{suffix}", f"{kept}{suffix}")
    with closing(_open(path)):
        pass
    return str(kept)


def agreement(path=None):
    """How often the shadow suggestions matched the person's later decisions, as counts (listen_suggestions.agreement)."""
    from .listen_suggestions import agreement as compare
    store = _read(path)
    if store is None:
        return compare(())
    with closing(store):
        return compare(store.suggestions())


def samples(limit=200, offset=0, *, text="", usable=False, path=None):
    """Rows for the management list, newest first: what was learned, from which words, still counting or not."""
    store = _read(path)
    if store is None:
        return []
    with closing(store):
        where, values = ("suspect LIKE ? OR original LIKE ? OR corrected LIKE ?", (f"%{text}%",) * 3) if text else ("", ())
        return [{k: row.get(k) for k in ("id", "valid", "disabled", "origin", "decision", "intent", "polarity", "suspect",
                                         "original", "corrected", "source", "target", "kind", "model", "model_version",
                                         "streamer", "game", "language", "project", "start_ms", "end_ms",
                                         "confirmations", "created", "updated")}
                for row in store.samples(usable=usable, limit=limit, offset=offset, where=where, values=values)]


def _change(operation, path=None):
    with closing(_open(path)) as store:
        value = operation(store)
        _forget(store)
        _sync_terms(store)
    return value


def disable_sample(sample_id, disabled=True, path=None):
    """Stop one sample from counting without deleting it (or let it count again)."""
    return _change(lambda store: store.disable(sample_id, disabled), path) if _exists(path) else False


def delete_sample(sample_id, path=None):
    """Delete one sample for good."""
    return _change(lambda store: store.delete(sample_id), path) if _exists(path) else False


def _exists(path):
    return os.path.isfile(str(path if path is not None else path_for_samples()))


def clear(scope=None, path=None):
    """Delete all samples, or those of one scope ({streamer | game | model | model_version | project | media | language})."""
    if not scope:                           # everything also means what start_fresh put aside
        from .listen_outbox import clear_barrier
        source = Path(path) if path is not None else path_for_samples()
        with clear_barrier(source):
            for left in source.parent.glob(f"{source.stem}{ASIDE}*"):
                left.unlink(missing_ok=True)
            return _change(lambda store: store.clear(scope), path) if _exists(path) else 0
    return _change(lambda store: store.clear(scope), path) if _exists(path) else 0


def export(target, path=None):
    """Write the samples in force as JSON lines. Returns how many."""
    if not _exists(path):
        raise FileNotFoundError("还没有学习样本可以导出。")
    with closing(_open(path)) as store:
        return store.export(target)


_WHOLE = dict(valid=1, disabled=1, stream=999, confirmations=10 ** 6, created=None, updated=None,
              start_ms=10 ** 10, end_ms=10 ** 10)          # largest value; None: a time, not later than tomorrow
_SHAPES = dict(others=list, features=dict, glossary=list, scope=dict)


def _sound_values(row):
    """Whether every value of an imported line has the type and the range the store itself writes."""
    from .listen_samples import dumps, now
    for key, most in _WHOLE.items():
        value, least = row.get(key), -1 if key in ("start_ms", "end_ms") else 0
        if value is not None and not (type(value) is int and least <= value <= (now() + 86400 if most is None else most)):
            return False
    start, end = row.get("start_ms", -1), row.get("end_ms", -1)
    if start is None or end is None or end < start or (start < 0) != (end < 0) or row.get("confirmations", 1) == 0:
        return False
    if row.get("polarity") is not None and (type(row["polarity"]) is not int or row["polarity"] not in (-1, 0, 1)):
        return False
    if row.get("reliability") is not None and not _finite(row["reliability"]):
        return False
    for key in FIELDS:
        value = row.get(key)
        if value is None or key in _WHOLE or key in ("polarity", "reliability"):
            continue
        if key in _SHAPES:
            if not isinstance(value, _SHAPES[key]) or len(dumps(value)) > 8192:      # dumps refuses NaN and infinity
                return False
        elif not isinstance(value, str) or len(value) > 256:
            return False
    return all(isinstance(v, str) or _finite(v) for v in (row.get("features") or {}).values())


def _finite(value):
    return type(value) in (int, float) and abs(value) < 1e6          # NaN compares false


def _acceptable(row, synthetic_store):
    """An imported line that the eligibility rules would also have let in, or None."""
    from .listen_intent import INTENTS, NEVER
    if not isinstance(row, dict) or row.get("intent") not in INTENTS or row.get("intent") in NEVER:
        return None
    if row.get("decision") not in DECISIONS or row.get("intent") not in DECISIONS[row["decision"]]:
        return None
    if not _sound_values(row) or row.get("valid", 1) != 1:
        return None                         # a value this program never writes, or an answer that was taken back
    if row.get("origin") == "synthetic" and not synthetic_store:
        return None                         # made-up practice data never enters a person's own samples
    kept = {k: row[k] for k in FIELDS if row.get(k) is not None and k not in ("id", "dedupe", "decision_id")}
    for key in ("original", "corrected", "suspect", "source", "target", "before", "after"):
        if kept.get(key) and not clean(kept[key], 256):
            return None
    kept["streamer"] = confirmed_name(kept.get("streamer"))
    kept["origin"] = "synthetic" if row.get("origin") == "synthetic" else "import"
    kept["polarity"] = POLARITY.get(kept["intent"], 0)
    kept["media"] = str(kept.get("media") or "")
    kept["place"] = place_of(kept["media"], kept.get("stream", 0), kept.get("project", ""))
    kept["sound"] = sound_key(kept.get("suspect", ""))
    return kept


def import_(source, path=None):
    """Merge an exported file. {added, replaced, skipped, kept_own, version}; undo_recent takes it back as a whole.

    ``kept_own``: places where the person's own answer (or switch) on this machine was kept instead.
    """
    def run(store):
        synthetic = bool(store.get("synthetic", False))
        return store.import_(source, lambda row: _acceptable(row, synthetic))
    return _change(run, path)


def rollback(version, path=None):
    """Return to an earlier learning version. Returns the new version number."""
    return _change(lambda store: store.rollback(version), path)


def recent(limit=30, path=None):
    """The newest learning versions: [{version, created, action, detail, undone}]."""
    store = _read(path)
    if store is None:
        return []
    with closing(store):
        return store.versions(limit)


def can_undo(path=None):
    """Whether undo_recent has something to take back."""
    try:
        store = _read(path)
        if store is None:
            return False
        with closing(store):
            return store.newest_learning() is not None
    except Exception:                       # a store that cannot be read offers nothing
        return False


def undo_recent(path=None):
    """Take back the newest learned decision or import that still counts. The new version, or None when there is none.

    Switching off, deleting and what the project undid are left as they are (rollback goes back to a whole version).
    """
    return _change(lambda store: store.undo_learning(), path) if _exists(path) else None


def recalibrate(context, path=None):
    """Say that this streamer and model changed: older answers of that pair count half from now on.

    Kept as a learning version, so a rollback takes it back.
    """
    ctx = _context(context)

    return _change(lambda store: store.baseline(ctx["streamer"], ctx["model"]), path)


def active_samples(decisions, *, path=None):
    """Live sample ids for the given decisions, including repeated confirmations of the same answer."""
    keys = list(dict.fromkeys(key for key in decisions if key))
    if not keys:
        return {}
    try:
        from .listen_outbox import retained_answers
        retained = retained_answers(keys) if path is None else {}
        keys.extend(retained.values())
        store = _read(path)
        if store is None:
            return {}
        active = {}
        with closing(store), store.transaction(write=False) as db:
            for start in range(0, len(keys), 256):
                batch = keys[start:start+256]
                params = ",".join("?" for _ in batch)
                active.update(db.execute(f"""SELECT d.id,s.id FROM decisions d
                    JOIN samples s ON d.dedupe=s.dedupe
                    JOIN decisions top ON top.id=s.decision_id AND top.version=d.version
                    WHERE d.id IN ({params}) AND d.state='active' AND d.learned=1 AND d.off=0
                    AND s.died IS NULL AND s.valid=1 AND s.disabled=0""", batch))
        active.update({key: active[prior] for key, prior in retained.items() if prior in active})
        return active
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return {}       # a stale project flag is not proof when the store cannot answer


def attach_audio(sample_id, data, *, seconds=None, format="pcm_s16le_16k_mono", path=None, decision_id=None):
    """Keep a short clip beside a sample. Only with 「保留短音频证据」 on; False otherwise or when it is too long."""
    if not data or len(data) > AUDIO_CLIP_BYTES or not _exists(path):
        return False
    with closing(_open(path)) as store:
        return store.put_audio(sample_id, bytes(data), format=format, seconds=seconds,
                               require_consent=True, decision_id=decision_id)


def purge_audio(path=None):
    """Delete every kept clip. Returns how many."""
    return _change(lambda store: store.purge_audio(), path) if _exists(path) else 0


def shadow_log(items=None, limit=200, path=None):
    """What the shadow model said (for 详情 and for checking it later against decisions)."""
    store = _read(path)
    if store is None:
        return []
    with closing(store):
        return store.shadow(items, limit)


def _measured(path, synthetic=None):
    index = _index(path)
    if index is None:
        return [], False
    use = index.synthetic if synthetic is None else synthetic
    return _measured_rows(index, use), index.synthetic


def model_report(path=None):
    """The shadow model's state and its held-out validation, as stored with the samples."""
    index = _index(path)
    if index is None:
        from . import listen_model
        return dict(state="not_enough_data", samples=0, media=0, need_samples=listen_model.MIN_SAMPLES,
                    need_media=listen_model.MIN_MEDIA)
    model = dict(_shadow_model(index, path))
    model.pop("plan", None)
    model.pop("beta", None)
    return model


def compare_models(path=None, rows=None):
    """Side by side on held-out recordings: plain share, per-pattern share, logistic regression, boosting if present.

    ``rows``: labelled rows from elsewhere ({intent, features, media, suspect}) instead of the store's.
    """
    from . import listen_model
    if rows is None:
        rows, synthetic = _measured(path)
    else:
        synthetic = False
    report = listen_model.compare(rows)
    report["synthetic"] = synthetic
    return report


def recommend(original, replacement, *, terms=(), path=None):
    """Whether a daily edit looks like a recognition correction worth offering 「标记为识别修正」 for.

    Only with 「从日常修改推荐」 on. It offers; it never learns by itself.
    """
    options = settings(path)
    if not options["enabled"] or not options["recommend_from_edits"]:
        return None
    found = classify_correction(original, replacement, terms=terms)
    return found if found["intent"] in ("ASR_SUBSTITUTION", "ASR_DELETION", "ASR_INSERTION", "TERMINOLOGY") else None


def seed_synthetic(path, rows):
    """Fill a separate practice store with made-up samples for function tests. Never the person's own store.

    The store is marked synthetic for good: its statistics, advice and model say so, and its
    exports cannot be imported into real samples.
    """
    import uuid
    target = os.path.normcase(os.path.abspath(str(path)))
    if target == os.path.normcase(os.path.abspath(str(path_for_samples()))):
        raise ValueError("模拟数据不能写进正式的学习样本库。")
    with closing(_open(path)) as store:
        if store.db.execute("SELECT 1 FROM samples WHERE origin!='synthetic' LIMIT 1").fetchone():
            raise ValueError("这个库里有真实样本，不能混入模拟数据。")
        with store.transaction():
            store.set("synthetic", True)
        count = 0
        for row in rows:
            fields = dict(row, origin="synthetic")
            fields.setdefault("decision", "confirm_extra" if fields["intent"] == "ASR_INSERTION" else "keep_spoken")
            fields.setdefault("polarity", POLARITY.get(fields["intent"], 0))
            fields.setdefault("sound", sound_key(fields.get("suspect", "")))
            fields.setdefault("language", "zh")
            fields.setdefault("clock", "source")
            fields["place"] = place_of(fields.get("media", ""), fields.get("stream", 0), fields.get("project", ""))
            store.put(fields, dict(id="synthetic:" + uuid.uuid4().hex, decision=fields["decision"], intent=fields["intent"],
                                   made_by="synthetic", made_at="", item=fields.get("item"), project=fields.get("project")))
            count += 1
        _forget(store)
    return count
