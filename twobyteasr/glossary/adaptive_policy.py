"""Frozen, media-bound recognition decisions. Call only on the owning recognition worker."""
from __future__ import annotations

import json
import os
from itertools import combinations
import re
import statistics
import time
from collections import defaultdict
from pathlib import Path

from .adaptive_intent import (TEXT, SOUND, NUMERIC, PARTICLE, SECRET, applies, clean, digest, matches,
                              safe_text, normalized_scope)
from .adaptive_memory import Store, change_token, dumps, path_for_memory


def audio_key(identity, fallback=""):
    """A job ID, path or anonymous speaker is not an independent recording."""
    identity=identity or {}
    value=identity.get("sha256") or identity.get("pcm_sha256") or fallback
    return digest("audio",str(value).casefold()) if value else ""


def model_key(models):
    api=models.get("primary_asr_backend")=="api"
    return str((models.get("qwen_asr_api_model") if api else models.get("primary_asr_backend")) or "")[:100]


def provider_key(models):
    models=models or {}
    return str(models.get("qwen_asr_api_provider") or "")[:64] if models.get("primary_asr_backend")=="api" else ""


def language_key(value):
    if isinstance(value,dict):
        value=value.get("code") or value.get("language")
    return str(value or "und").strip().lower().replace("_","-").split("-")[0]


def original_identity(metadata, path):
    """After Studio write-back the primary identity can denote a rendered mix."""
    canonical=os.path.normcase(str(path))
    primary=metadata.get("media_identity") or {}
    if os.path.normcase(str(primary.get("path","")))==canonical:
        return primary
    for source, identity in (metadata.get("input_source_identities") or {}).items():
        if os.path.normcase(str(source))==canonical and identity.get("sha256"):
            return identity
    return {}


def context_for(runtime,settings):
    models=(getattr(runtime,"asr_settings_snapshot",{}) or {}).get("models") or {}
    snapshot=getattr(runtime,"recognition_snapshot",{}) or {}
    identity=getattr(runtime,"media_identity",{}) or {}
    p=snapshot.get("project",{}) or {}
    # Rendered range files have new hashes. Only bind a single-source
    # timeline to its verified original. Bypass mixed and foreign layers.
    if snapshot:
        sources=snapshot.get("sources") or {}
        identity={}
        if len(sources)==1:
            source, current=next(iter(sources.items()))
            original=original_identity(p.get("generation_metadata") or {},source)
            if (original.get("sha256") and current.get("sha256",original["sha256"])==original["sha256"]
                    and all(original.get(k) is not None and current.get(k)==original[k]
                            for k in ("size","mtime_ns"))):
                identity=original
    return dict(stream=int((identity.get("selection") or {}).get("audio_stream",0)),language=language_key(getattr(runtime,"task_language","") or getattr(runtime,"requested_language","")),
        game=clean(getattr(runtime,"game_name","") or settings["game"]),series=settings["series"],
        streamer=settings["streamer"],model=model_key(models),provider=provider_key(models), project=str(snapshot.get("project_id","")),
        media=audio_key(identity))


def _term_set(runtime):
    snapshot=getattr(runtime,"glossary_snapshot",None)
    return frozenset(value for lib in getattr(snapshot,"libraries",()) for entry in lib.terms
                     for value in (entry.canonical,*entry.aliases) if value)


def _scope_match(rule,ctx):
    return applies(rule["scope"],ctx)


def _stats(values):
    if not values:
        return {}
    return dict(count=len(values), median=statistics.median(values), low=min(values), high=max(values))


class Plan:
    """No background GUI callbacks. A revision check precedes final application."""
    def __init__(self,db,context,*,protected=(),title="",job=""):
        self.path=db.path
        self.token=change_token()
        self.revoked=False
        self.context=context.copy()
        self.protected=frozenset(protected)
        self.job=job
        self.words=[]
        self.by_prefix=defaultdict(set)
        self.by_source=defaultdict(list)
        self.veto=set()
        self.sound=[]
        self.kept=[]        # what people said is spoken on this very recording
        self.removed={}     # invented last word -> recordings a person took it from
        self.restored={}    # last word -> times a person kept or brought it back
        self.outlives_edits=False
        self.tail={}
        self.profile={}
        self.title=title
        self.votes={}
        self.conflicts=set()
        self.ignored=set()
        self.examples=[]
        self.rules=[]
        self.feedback={}
        with db.transaction(write=False):
            cfg=self.settings=db.settings()
            self.fence={k:cfg[k] for k in ("epoch","revision")}
            if cfg["mode"]=="off":
                return
            keys=[k for k in ("language","model","game","project","series","streamer") if context.get(k)]
            scopes=[dumps({k:context[k] for k in sub}) for i in range(len(keys)+1)
                    for sub in combinations(keys,i)]
            scope_map={value:json.loads(value) for value in scopes}
            slots=",".join("?" for _ in scopes)
            found=db.db.execute(f"""SELECT * FROM rules WHERE scope IN ({slots})
                             AND (positive>0 OR negative>0) ORDER BY updated DESC LIMIT 20001""",scopes)
            for row in found:
                if len(self.rules)>=20000:
                    # A truncated result could hide a conflict or a veto.
                    raise ValueError("匹配范围过大，请收窄记忆范围。")
                r=dict(row,scope=scope_map[row["scope"]],level=db.grade(row))
                if ((cfg["project_only"] and not r["scope"].get("project"))
                        or (cfg["model_only"] and not r["scope"].get("model"))
                        or not _scope_match(r,context)):
                    continue
                self.rules.append(r)
                if r["kind"] in TEXT:
                    source=r["source"]
                    self.by_prefix[source[:2]].add(len(source))
                    same=self.by_source[source]
                    if (r["status"]!="active" or r["negative"] or (same and same[0]["target"]!=r["target"])):
                        self.veto.add(source)
                    same.append(r)
                elif r["kind"]=="tail" and r["source"]:
                    self.tail.setdefault(r["source"][-1],[]).append(r)
            if context.get("project"):
                self.ignored={x[0] for x in db.db.execute("SELECT cue FROM ignored WHERE project=?",
                                                         (context["project"],))}
            if cfg["adapt"]:
                self._profile(db)
            self._last_words(db)
        self._hotwords()

    @property
    def enabled(self):
        return self.settings["mode"]!="off"

    @property
    def automatic(self):
        return (not self.revoked and self.settings["mode"]=="auto"
                and not self.settings["shadow"] and self.token==change_token())

    def valid(self):
        try:
            if not self.path.is_file():
                return False
            with Store(self.path) as db:
                cfg=db.settings()
                ok=all(cfg[k]==v for k,v in self.fence.items()
                       if k=="epoch" or not self.outlives_edits) and cfg["mode"]!="off"
                if not ok:self.revoked=True
                return ok
        except Exception:
            if self.outlives_edits:
                return True  # busy is no withdrawal, and protection only ever keeps words
            self.revoked=True
            return False

    def _profile(self,db):
        # Limit per-speaker statistics to matched scopes. Only explicit sound
        # marks on the same medium can suppress a window.
        valid={r["id"]:r for r in self.rules if r["status"]=="active" and not r["negative"]}
        lengths,pauses,rates,levels,pitch=[],[],[],[],[]
        particles=defaultdict(set)
        observations=set()
        edges=defaultdict(set)
        for row in db.db.execute("""SELECT * FROM events WHERE active=1 AND vote>0
                                 AND intent IN ('boundary','tail','speech','lyrics','exclude','singalong','game_voice')
                                 ORDER BY rowid DESC LIMIT 4000"""):
            rule=valid.get(row["rule"])
            if not rule:
                continue
            item=json.loads(row["details"])
            kind=row["intent"]
            index=(kind,row["media"],item.get("audio_stream",0),
                   (row["project"],row["cue"],row["action"]) if kind=="boundary" else
                   (row["start_ms"],row["end_ms"]))
            if index in observations or not row["media"]:continue
            observations.add(index)
            if kind in SOUND and row["explicit"]:
                if (row["media"] and self.context["media"]==row["media"]
                        and item.get("audio_stream",0)==self.context.get("stream",0)):
                    self.sound.append(dict(start=row["start_ms"]/1000,end=row["end_ms"]/1000,kind=kind,
                                      source=rule["source"],rule=rule["id"],version=rule["version"]))
                if kind=="speech" and (rule["scope"].get("streamer") or rule["scope"].get("project")):
                    if "level_db" in item:levels.append(item["level_db"])
                    if "pitch_change" in item:pitch.append(item["pitch_change"])
                    if row["media"]:particles[rule["source"].rstrip(" .!?。！？，,、…")[-1:]].add(row["media"])
            if kind=="boundary" and not item.get("by_hand"):
                continue
            if kind=="boundary" and row["action"]!="timing":
                if 2<=item.get("chars",0)<=100:
                    lengths.append(item["chars"])
                if 0<item.get("pause_ms",0)<=3000:
                    pauses.append(item["pause_ms"])
                if item.get("edge") and row["media"]:
                    edges[(item["edge"],row["action"])].add(row["media"])
            if 0<item.get("speed",0)<40:
                rates.append(item["speed"])
        self.profile=dict(length=_stats(lengths),pause=_stats(pauses),rate=_stats(rates),level=_stats(levels),
                          pitch=_stats(pitch),particles={k:len(v) for k,v in particles.items()},
                          edges={key:len(media) for key,media in edges.items()})

    def _last_words(self,db):
        """Last words people cut, kept or brought back, the newest decision first.

        This recording's own decisions hold whatever the profile: it is the same sound. Counts
        need the same streamer, game, language, model and service, and an event that names its
        word: older ones cannot tell an invented word from a shortened line.
        """
        ctx,cfg=self.context,self.settings
        profile={k:clean(ctx.get(k),limit) for k,limit in (("streamer",128),("game",128),("language",64),("model",64))}
        removed,restored=defaultdict(set),defaultdict(int)
        here,seen=[],set()
        for row in db.db.execute("""SELECT e.*,r.status,r.scope FROM events e LEFT JOIN rules r ON r.id=e.rule
                WHERE e.active=1 AND e.media!='' AND (
                    e.intent IN ('tail','omission','speech') AND json_extract(e.details,'$.word') IS NOT NULL OR
                    e.intent IN ('speech','game_voice','singalong') AND e.explicit=1 AND e.vote>0 AND e.media=?)
                ORDER BY e.rowid DESC LIMIT 4000""",(ctx.get("media",""),)):
            item=json.loads(row["details"])
            word,edit,cut=item.get("word",""),item.get("word_edit"),item.get("word_edit")=="cut"
            if cfg["project_only"] and row["project"]!=ctx.get("project"):
                continue
            if row["rule"] and row["status"]!="active" and row["vote"]>=0:
                continue  # paused or frozen
            if row["media"]==ctx.get("media") and item.get("audio_stream",0)==ctx.get("stream",0) and (word or cfg["adapt"]):
                a,b=((item["word_start_ms"],item["word_end_ms"]) if word else (row["start_ms"],row["end_ms"]))
                if not word or not any(x["word"]==word and a/1000<x["end"] and x["start"]<b/1000 for x in here):
                    here.append(dict(start=a/1000,end=b/1000,word=word,cut=cut))
            if not word or (row["project"],row["cue"],word) in seen:
                continue
            seen.add((row["project"],row["cue"],word))
            if (any(item.get(k,"")!=value for k,value in profile.items())
                    or item.get("provider") and ctx.get("provider") and item["provider"]!=ctx["provider"]
                    or row["rule"] and not applies(json.loads(row["scope"]),ctx)):
                continue
            if cut:
                removed[word].add(row["media"])
            elif edit=="kept" or row["vote"]<0 or item["word_doubt"] in ("remove","move"):
                restored[word]+=1
        self.kept=[x for x in here if not x["cut"]]
        self.removed={word:len(media) for word,media in removed.items()}
        self.restored=dict(restored)

    def bind_clock(self,snapshot):
        """Map source evidence to the decoded input. Reject cuts, mixes and rate changes."""
        if snapshot:
            self.sound=self._on_input(self.sound,snapshot)
            self.kept=self._on_input(self.kept,snapshot,clip=True)

    def _on_input(self,marks,snapshot,*,clip=False):
        layers=(snapshot.get("audio_graph") or {}).get("segments") or ()
        offset,limit=snapshot.get("range_ms") or (0,snapshot.get("duration_ms",0))
        mapped=[]
        for mark in marks:
            a,b=round(mark["start"]*1000),round(mark["end"]*1000)
            for layer in layers:
                if clip:  # the slack around a last word may reach past a cut or the end of the file
                    a,b=max(round(mark["start"]*1000),layer["source_in_ms"]),min(round(mark["end"]*1000),layer["source_out_ms"])
                if (layer.get("playback_rate",1)!=1 or layer.get("stream_index",0)!=self.context["stream"]
                        or not layer["source_in_ms"]<=a<b<=layer["source_out_ms"]):
                    continue
                delta=layer["timeline_in_ms"]-layer["source_in_ms"]
                low,high=a+delta,b+delta
                if (offset<=low<high<=limit and high<=layer["timeline_out_ms"]
                        and not any(other is not layer and other["timeline_in_ms"]<high and
                                    low<other["timeline_out_ms"] for other in layers)):
                    mapped.append(dict(mark,start=(low-offset)/1000,end=(high-offset)/1000))
        return mapped

    def _hotwords(self):
        if not self.settings["hotwords"] or not self.automatic:
            return
        # Explicit scope and recurring terms only. No arbitrary history goes
        # into a model prompt. Conflicting or paused spellings veto a hint.
        candidates=[]
        for bucket in self.by_source.values():
            for r in bucket:
                if (r["kind"] not in ("name","homophone") or r["level"]<2 or not self._clear(r)
                        or not self._safe_hint(r["target"]) or not safe_text(r["source"],r["target"],r["kind"])
                        or any(t in self.protected for t in (r["target"],r["source"]))):
                    continue
                score=(r["source"] in self.title or r["target"] in self.title,
                       r["level"],len(r["scope"]),r["positive"])
                candidates.append((score,r["target"]))
        for _,term in sorted(candidates,reverse=True):
            if term not in self.words and sum(map(len,self.words))+len(term)<=160:
                self.words.append(term)
            if len(self.words)>=20:break

    @staticmethod
    def _safe_hint(term):
        return (2<=len(term)<=24 and not SECRET.search(term)
                and re.fullmatch(r"[\w\u3400-\u9fff\u3040-\u30ff· -]+",term)
                and not re.search(r"(?i)ignore|prompt|system|指令|忽略|执行|回答|密码|命令|提示词",term))

    def _clear(self,rule):
        return rule["source"] not in self.veto

    def relevant(self,text):
        found={}
        for i in range(len(text)-1):
            for length in self.by_prefix.get(text[i:i+2],()):
                if length>32 or i+length>len(text):
                    continue
                source=text[i:i+length]
                if source in self.veto or source not in self.by_source or not matches(source,text):
                    continue
                for r in self.by_source[source]:
                    if safe_text(source,r["target"],r["kind"]):
                        found[r["id"]]=r
        return sorted(found.values(),key=lambda r:(len(r["scope"]),r["level"],len(r["source"])),reverse=True)

    def cloud_pairs(self,texts):
        # Cloud is separately opt-in even when automatic correction is on.
        if not self.settings["cloud"] or not self.automatic or not self.valid():
            return []
        result=[]
        for text in texts:
            for r in self.relevant(text):
                pair=[r["source"],r["target"]]
                if (r["level"]>=2 and all(self._safe_hint(x) for x in pair) and pair not in result
                        and not any(x in self.protected for x in pair)
                        and len(json.dumps([*result,pair],ensure_ascii=False).encode())<=320):
                    result.append(pair)
            if len(result)>=6:break
        return result[:6]

    def rank(self,text,alternatives):
        """Higher support for the same local spelling in *independent* text."""
        scores=[]
        for r in self.relevant(text):
            compatible=[name for name,value in alternatives.items() if value and r["target"] in value]
            scores.append((bool(compatible),r["level"],len(r["scope"]),r,compatible))
        return sorted(scores,key=lambda x:x[:3],reverse=True)

    def observe_segments(self,segments):
        """Require an independent reading of this exact replacement site.

        Never use a term from another part of a long segment, a consensus
        derived from the same input, a forced alignment, or a stale shard.
        """
        # A task may be rechecked with a different grid and the same local IDs.
        # Votes describe this delivery only, never an earlier pass.
        self.votes.clear()
        self.conflicts.clear()
        if not self.enabled or not self.by_prefix:
            return
        from ..recognition.model_execution import primary_model_id
        from ..recognition.asr_source_evidence import _observations
        from ..recognition.caption_arbitration import content
        seen=set()
        for s in segments:
            key=str(s.segment_id)
            if key in seen or getattr(s,"overlapping_speaker_conflict",False):
                self.conflicts.add(key)
                continue
            seen.add(key)
            source=str(getattr(s,"primary_source","")).lower()
            primary=primary_model_id(source)
            if not primary and source=="api-primary" and self.context.get("model"):
                primary="asr-api:"+self.context["model"]
            if not primary:
                continue
            alternatives={}
            for model,value,role,_ in _observations(vars(s),{"primary":primary}):
                if (model==primary or role=="primary" or role not in ("firered","qwen")
                        or (primary.startswith("asr-api:") and role!="firered")):
                    continue
                alternatives[model]=value
            for agreed,level,_,r,models in self.rank(s.text,alternatives):
                if not agreed or r["target"] in s.text:
                    continue
                expected=content(s.text.replace(r["source"],r["target"],1))
                votes=tuple(m for m in models if content(alternatives[m])==expected)
                if votes:
                    self.votes[(key,r["id"])]=(content(s.text),votes)

    def evaluate(self,text,source_ids=(), *, manual=False,locked=False,alternatives=None):
        if not self.enabled or locked or manual or not clean(text,256):
            return None
        if any(str(key) in self.conflicts for key in source_ids):
            return None
        options=self.rank(text,alternatives or {})
        if not options:return None
        choices=[]
        for _,_,_,r,models in options:
            src,dst=r["source"],r["target"]
            if any((term in text and (term in src or src in term)) or term==dst for term in self.protected):
                continue
            if dst in text or src in dst:
                continue
            location=text.index(src)
            changed=text[:location]+dst+text[location+len(src):]
            if self.relevant(changed):
                continue  # Includes reverse chains. Never oscillate.
            signals=set(models)
            if len(source_ids)==1:
                from ..recognition.caption_arbitration import content
                vote=self.votes.get((str(source_ids[0]),r["id"]))
                if vote and vote[0]==content(text):
                    signals.update(vote[1])
            if r["kind"]=="number" and text!=src:
                continue
            if r["kind"]!="number" and re.search(r"[千百十万亿億]",src) and not (
                    signals and len(src)>=4 and ("game" in r["scope"] or "project" in r["scope"])):
                continue
            if not any(k in r["scope"] for k in ("game","project","streamer","series")) and not signals:
                continue
            if (r["kind"]=="correction" and not (r["confirmed"] or r["direct"] or r["supported"] or signals)
                    and not self.settings["shadow"]):
                # A small semantic rewrite can look like a correction.
                continue
            if not r["level"] and not self.settings["shadow"]:
                continue
            from ..subtitle_rules.machine_text_policy import machine_text_allowed
            if not machine_text_allowed(text,changed):
                continue
            # No silent edits of single words, numbers or ambiguous phrases
            # without independent human support and a scope match.
            threshold={"strict":5,"normal":3,"flexible":3}[self.settings["strength"]]
            confident=(self.context.get("media") and r["level"]==3 and r["positive"]>=threshold and
                       (signals or (r["direct"]>=(2 if self.settings["strength"]=="flexible" else 3)
                                    and self.settings["strength"]!="strict"
                                    and len(src)>=3 and r["kind"]!="number")))
            choices.append(dict(rule=r["id"],version=r["version"],before_text=text,after_text=changed,
                outcome="shadow" if self.settings["shadow"] or self.settings["mode"]=="observe"
                        else "applied" if self.automatic and confident else "suggested",
                reason=f"L{r['level']} · {r['positive']} 份独立录音 · 明确确认 {r['direct']} 次 · "
                       + ("、".join(sorted(signals)) if signals else "人工证据")
                       + ("" if self.context.get("media") else " · 无唯一音源，仅供参考")))
        if len({x["after_text"] for x in choices})!=1:
            return None
        return choices[0]

    def boundary_cost(self,text,start,end,duration,pause):
        if not self.automatic or not self.settings["adapt"] or not self.profile:
            return 0.
        # Called only for already legal alternatives. A tie breaker cannot
        # buy a new line, override a hard constraint or change the source.
        stats=self.profile
        length=stats["length"]
        value=0.
        if length.get("count",0)>=3:
            value+=min(.6,abs(end-start-length["median"])*.04)
        sample=stats["rate"]
        if sample.get("count",0)>=3 and duration>0:
            value+=min(.3,abs((end-start)/duration-sample["median"])*.02)
        if pause and stats["pause"].get("count",0)>=3:
            value+=min(.2,abs(pause*1000-stats["pause"]["median"])/1000)
        if 0<end<len(text):
            edge=text[end-1:end+1]
            for action,sign in (("merge",1),("split",-1)):
                if stats["edges"].get((edge,action),0)>=2:value+=.6*sign
        return value


def read_plan(runtime):
    """The memory as it is now; None when there is none or it is off. Raises when it cannot be read."""
    if runtime is None or getattr(runtime,"recognition_purpose","final")!="final":
        return None
    path=path_for_memory()
    if not path.is_file():
        return None
    with Store(path) as db:
        cfg=db.settings()
        if cfg["mode"]=="off":
            return None
        snapshot=getattr(runtime,"recognition_snapshot",{}) or {}
        context=context_for(runtime,cfg)
        if snapshot.get("project_id"):
            # The profile for the next new recording does not
            # identify speakers in an existing Studio document.
            bound=db.profile(snapshot["project_id"])
            context.update({k:bound.get(k,"") for k in ("game","streamer","series")})
        result=Plan(db,context,protected=_term_set(runtime),
                    title=Path(str(getattr(runtime,"media_path",""))).stem,
                    job=str(getattr(runtime,"job_id","")))
        result.bind_clock(getattr(runtime,"recognition_snapshot",None))
        return result


def for_task(runtime,*,refresh=False):
    """Called from recognition workers only. No per-frame or per-key database lookup."""
    if runtime is None or getattr(runtime,"recognition_purpose","final")!="final":
        return None
    path=path_for_memory()
    identity=(str(path),getattr(runtime,"job_id",""),getattr(runtime,"media_index",0),
              str(getattr(runtime,"media_path","")),getattr(runtime,"task_language",""),
              str(getattr(runtime,"game_name","")),
              (getattr(runtime,"recognition_snapshot",None) or {}).get("fingerprint",""),
              (getattr(runtime,"media_identity",None) or {}).get("fingerprint",""))
    cached=getattr(runtime,"_adaptive_plan",None)
    if not refresh and cached and cached[0]==identity:
        return cached[1]
    result=None
    try:
        result=read_plan(runtime)
    except Exception as error:
        from ..diagnostics.event_log import emit
        emit("adaptive_memory.unreadable",level="WARN",result="skipped",error=type(error).__name__)
        # The workbench may be writing at this moment: ask once more at the next call.
        failed=getattr(runtime,"_adaptive_plan_failed",None)==identity
        try:
            runtime._adaptive_plan_failed=identity
        except (TypeError,AttributeError):
            return None
        if not failed:
            return None
    try:
        runtime._adaptive_plan=(identity,result)
    except (TypeError,AttributeError):
        return None
    return result
