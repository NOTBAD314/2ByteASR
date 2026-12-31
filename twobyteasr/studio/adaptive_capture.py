"""Publish small immutable observations after a successful Studio command.

The Qt stack remains authoritative. Workers receive only detached scalars.
"""
from __future__ import annotations

from itertools import islice
import os
from time import perf_counter_ns
import uuid

from ..projects.document_read import read_value, read_records_only
from ..projects.save_ownership import access
from ..glossary.adaptive_intent import EDITING_ORIGINS
from ..glossary.adaptive_policy import audio_key, language_key, model_key, provider_key
from ..glossary.adaptive_service import engine


def project_context(project,config):
    # In particular, do not iterate generation_metadata: keys may name
    # multi-MB external evidence. The only identity fallback is media data.
    with access(project):
        get=lambda k:read_value(project,"generation_metadata",k,{}) or {}
        lang=language_key(get("language"))
        model=model_key(get("models"))
        identity=get("media_identity")
        if identity.get("path"):
            from ..glossary.adaptive_policy import original_identity
            identity=original_identity(dict(media_identity=identity,
                     input_source_identities=get("input_source_identities")), project.media.path)
        media=audio_key(identity)
        return dict(job=str(get("job_id") or ""),audio_stream=(identity.get("selection") or {}).get("audio_stream",0),project=str(project.project_id),media=media,language=lang,model=model,
                    provider=provider_key(get("models")),
                    # Existing projects never inherit the next task's profile.
                    # Store._record resolves the saved project binding.
                    streamer="",game="",series="")


def source_job(top_job, key):
    """A range result writes back to the parent with its own task-scoped IDs.

    Do not expand the range history (including old caption snapshots) on an
    edit. If the original job does not own this ID, use project + cue.
    """
    if key.startswith("range-"):
        import hashlib
        prefix="range-"+hashlib.sha256(top_job.encode("utf8")).hexdigest()[:12]+"-"
        if not key.startswith(prefix):
            return ""
    return top_job


def _row(project,key):
    if not key:return None
    rows=read_records_only(project)
    if hasattr(rows,"get_by_id"):
        return rows.get_by_id(key)
    runtime=vars(project).get("_studio_state_runtime")
    if runtime is not None:
        return runtime.read_by_id.get(key)
    # Unmanaged unit-test / import projects do not always have an index.
    if isinstance(rows,(tuple,list)) and len(rows)<=64:
        return next((cue for cue in rows if cue.id==key),None)
    return None


def _final_words(project,cue_id):
    """The program's list of doubtful last words. Lent unopened: only the storage thread may decode evidence."""
    if cue_id.startswith("range-"):
        return None  # a range has its own list, which the parent project does not keep
    from ..projects.document_read import _read_bank, FieldDirectory, root_entries
    from ..projects.recognition_evidence_store import EvidenceDirectory
    key="speech_coverage"
    with access(project):
        bank=_read_bank(project,"generation_metadata")
        if isinstance(bank,FieldDirectory):
            if bank.released is not None:
                bank=bank.released
            elif key in bank.live or key in bank.read_cache:
                bank=bank.live if key in bank.live else bank.read_cache
            else:
                return root_entries(bank.root,"generation_metadata").get(key) if key in bank else None
        if isinstance(bank,EvidenceDirectory):
            if key in bank.refs:
                return bank.attachments()[key]
            bank=bank.plain
        rows=(bank.get(key) or {}).get("final_words")
        return [{k:r.get(k) for k in ("start","end","text","suffix","action")} for r in rows] if rows else None


def excerpt(project,cue,config,*,before="",after="",action="text",origin="user_edit"):
    start,end=cue.start_ms,cue.end_ms
    refs=getattr(cue,"evidence_refs",()) or ()
    ctx=project_context(project,config)
    # Map through the runtime's binary index. Do not serialize the sequence.
    if project.render_settings.get("_cue_domain")=="timeline":
        rt=getattr(project,"_edit_sequence_runtime",None)
        seg=rt.segment_at(start) if rt is not None else None
        if (not seg or end>seg.timeline_out_ms or os.path.normcase(str(seg.source_path))!=os.path.normcase(str(project.media.path))
                or seg.source_out_ms-seg.source_in_ms!=seg.timeline_out_ms-seg.timeline_in_ms):
            ctx["media"]=""
        else:
            delta=seg.source_in_ms-seg.timeline_in_ms
            start,end=start+delta,end+delta
    ctx["job"]=source_job(ctx["job"],str(cue.id))
    duration=max(1,end-start)
    if len(refs)==1 and action=="text" and origin=="user_edit":
        # Lend one immutable row, never the project or an evidence directory.
        from ..projects.document_read import root_of
        root=root_of(project)
        packed=getattr(getattr(root,"evidence",None),"data",None)
        if packed is not None:
            raw=packed.get(refs[0])
            if isinstance(raw,bytes) and len(raw)<=65536:
                ctx["_evidence"]=raw
    if action in ("text","replace","candidate","keep"):
        ctx["_final_words"]=_final_words(project,str(cue.id))
    return dict(ctx,cue=str(cue.id),speaker=str(cue.speaker_id),
                timeline_start_ms=cue.start_ms,timeline_end_ms=cue.end_ms,
                reference=str(refs[0])[:64] if refs else "",start_ms=start,end_ms=end,duration_ms=duration,
                before=before,after=after,chars=len(after),speed=len(after)*1000/duration,
                origin=origin,action=action)


def _describe(project,command,config):
    name=type(command).__name__
    origin=getattr(command,"origin","system")
    origin=str(getattr(origin,"value",origin))
    # Never invoke lazy state properties on unrelated commands.
    values=vars(command)
    if origin=="listen_check" or getattr(type(command),"listen_decision",False):
        return []  # a 智能听校 decision: its own record is the only thing that may be learned from
    prior=values.get("before")
    later=values.get("after")
    key=getattr(command,"source_cue_id",None) or getattr(command,"cue_id",None)
    stated=values.get("memory_origin") or getattr(command,"memory_origin",None)
    if origin in EDITING_ORIGINS or stated in EDITING_ORIGINS:
        return []  # a choice about the film (a cut, a listen-check decision, a bulk replace): never a correction
    if origin=="search_replace" and not stated:
        # Find-and-replace changes many lines by one rule the person typed, which may be a rename for the film as
        # well as a correction. It gets no vote. The proofreading page names what its own batches are.
        return []
    if name=="BatchReplaceTextCommand":
        # One batch gets one vote per source. Only the committed pairs are
        # sampled, and no Qt command or mutable rows are sent to the worker.
        result=[]
        author=getattr(command,"memory_origin",None) or (origin if origin!="model_adoption" else "llm")
        for cid in islice(later,12):
            cue=_row(project,cid)
            if cue and prior.get(cid)!=later[cid]:
                result.append(excerpt(project,cue,config,before=prior[cid],after=later[cid],action="replace",origin=author))
        return result
    if name=="IssueDecisionsCommand":
        # One line confirmed by hand. 「全部标记已检查」 stores the action and says nothing about a single word.
        ids=[k for k,v in later.items() if k.startswith("reviewed:") and v and v.get("status")=="resolved" and not v.get("action")]
        cue=_row(project,ids[0].partition(":")[2]) if len(ids)==1 else None
        return [excerpt(project,cue,config,before=cue.text,action="keep")] if cue else []
    if name in ("ManualTranslationCommand","SetCueTranslationCommand"):
        cue=_row(project,key)
        return [excerpt(project,cue,config,before=prior,after=later,action="translation")] if cue else []
    if key and isinstance(later,dict) and isinstance(prior,dict) and "text" in later and "text" in prior:
        cue=_row(project,key)
        if cue and prior["text"]!=later["text"]:
            source=prior["text"]
            action="candidate" if name=="AdoptReviewCandidateCommand" else "text"
            return [excerpt(project,cue,config,before=source,after=later["text"],action=action,origin=origin)]
        return []
    if name in ("CaptionSplitCommand","ManagedSplice","SpliceCuesCommand","DeleteSubtitleTracksCommand"):
        roots=getattr(command,"caption_roots",None)
        if roots:
            ids=tuple(islice(command.ids,12))
            a,b=([c for key in ids if (c:=root.tree.get_by_id(key)) is not None] for root in roots)
        else:
            a=list(islice(command._before_cues,12))
            b=list(islice(command._after_cues,12))
        if not a and not b:return []
        a.sort(key=lambda c:c.start_ms)
        b.sort(key=lambda c:c.start_ms)
        action=("delete" if not b else "split" if len(a)==1 and len(b)==2 else
                "merge" if len(a)==2 and len(b)==1 else "insert")
        if action in ("split","merge"):
            if "".join("".join(c.text.split()) for c in a)!="".join("".join(c.text.split()) for c in b):
                action="rewrite"
        row=excerpt(project,(b or a)[0],config,action=action,origin=origin)
        if action in ("split","merge"):
            pair=b if action=="split" else a
            row.update(edge=pair[0].text[-1:]+pair[1].text[:1],split_at=len(pair[0].text),
                       pause_ms=max(0,pair[1].start_ms-pair[0].end_ms),chars=len(b[0].text),
                       speed=len(b[0].text)*1000/max(1,b[0].end_ms-b[0].start_ms))
        return [row]
    if name in ("BatchTimingCommand","EditCueIntervalsCommand","ManagedIntervals") or (
            isinstance(later,dict) and ("start_ms" in later or "end_ms" in later)):
        cid=key or next(iter(getattr(command,"ids",()) or later or ()),None)
        cue=_row(project,cid)
        if cue:
            human=(name in ("ManagedIntervals","EditCueIntervalsCommand") or origin=="user_edit")
            return [excerpt(project,cue,config,action="timing",origin="user_edit" if human else "system")]
    if name=="ClipEditCommand" and getattr(command,"before_cues",None) is not None:
        action="ripple"
    elif name=="ReplaceRangeCuesCommand":
        action="range_asr"
    elif name=="PasteCaptionsCommand":
        action="paste"
    elif name in ("ReplaceCuesCommand","_MergeCaptions") or origin in ("llm","import","asr","safe_fix"):
        action=origin
    else:
        return []
    return [dict(project_context(project,config),cue="group",action=action,origin=origin)]


class Observer:
    def __init__(self):
        self.service=engine()
        self.timings=[]
        self.errors=0

    def prepare(self,project,command):
        config=self.service.config
        if config["mode"]=="off" or not config["learn"]:return None
        start=perf_counter_ns()
        try:
            return (_describe(project,command,config),config["epoch"],start)
        except Exception:
            self.errors+=1
            return None
        finally:
            self._measure(start)

    def _measure(self,start):
        self.timings.append((perf_counter_ns()-start)/1e6)
        if len(self.timings)>512:del self.timings[:128]

    def commit(self,project,node,pending,*,coalesced=None,previous=None):
        if self.service.config["mode"]=="off" or not self.service.config["learn"]:return
        start=perf_counter_ns()
        try:
            rows=[]
            for data in pending:
                if not data or data[1]!=self.service.config.get("epoch"):continue
                for item in data[0]:
                    if item["project"]!=str(project.project_id):
                        continue
                    if item["action"]=="timing":
                        current=_row(project,item["cue"])
                        if current is None or current.end_ms-current.start_ms==item["duration_ms"]:
                            continue
                        item=excerpt(project,current,self.service.config,action="timing",origin=item["origin"])
                        item["chars"]=len(current.text)
                        item["speed"]=item["chars"]*1000/max(1,item["duration_ms"])
                    if item["action"] in ("text","candidate","replace"):
                        current=_row(project,item["cue"])
                        if current is None or current.text!=item["after"]:
                            continue
                    if (coalesced is not None and item["action"]=="text" and
                            getattr(coalesced,"_coalesce_text",False) and item["origin"]=="user_edit"):
                        # Qt retained the first command's baseline and merged
                        # the final text into it. Forget the intermediate delta.
                        item=dict(item,before=coalesced.before["text"],supersedes=previous)
                    rows.append(dict(item,node=node))
            if rows:
                self.service.capture(rows)
        except Exception:
            self.errors+=1
        finally:
            self._measure(start)

    def move(self,project,graph,target):
        cfg=self.service.config
        if cfg["mode"]=="off" or not cfg["learn"]:return
        start=perf_counter_ns()
        try:
            previous=graph["head"]
            if previous==target:return
            parents=graph["nodes"]
            def parent(node):return parents.get(node,{}).get("parent")
            if parent(previous)==target:
                off,on=[previous],[]
            elif parent(target)==previous:
                off,on=[],[target]
            else:
                def ancestry(key):
                    result={}
                    while key and key not in result:
                        result[key]=None
                        key=parent(key)
                    return result
                left,right=ancestry(previous),ancestry(target)
                off,on=list(left.keys()-right.keys()),list(right.keys()-left.keys())
            self.service.submit("move",str(project.project_id),off,on,expected={"epoch":cfg["epoch"]})
        except Exception:
            self.errors+=1
        finally:
            self._measure(start)


def attach():
    # No I/O on the GUI thread. A missing or damaged store cannot block edits.
    try:
        return Observer()
    except Exception:
        return None
