"""Inspect scores within one recording. Keep embeddings only in process memory."""
from collections import defaultdict
from unittest.mock import patch
import sys
import numpy as np


def measure(raw,pcm,cues,truth,model,root):
    from twobyteasr.recognition import scoped_voiceprint as voice
    run=voice.segment_decisions
    diagnostics={}
    def norm(text):
        return ''.join(c for c in text if c.isalnum()).casefold()
    def truth_label(row):
        # The user's edited export contains the host only. Match complete
        # normalized wording within the source interval, allowing split cues.
        parts=[r for r in truth if r['end_ms']>row['start']*1000-200 and r['start_ms']<row['end']*1000+200]
        labels={r['speaker_id'] for r in parts}
        text=norm(row['text'])
        return next(iter(labels)) if len(labels)==1 and text and text in norm(''.join(r['text'] for r in parts)) else None
    def label_at(w):
        return next(r for r in raw if r['speaker']==w['label'] and abs(r['start']-w['start'])<.001)
    # Named, intelligible game-system narration excerpts, adjudicated separately
    # from the edited host-only export. Absent text alone is not a negative.
    narration={64.546,82.260,88.820,90.840,97.213,102.153,115.513,117.947,126.347,
               129.887,134.947,141.360,149.440,151.240,175.730,185.134,188.947,199.770,
               204.487,213.581,225.761,251.034}
    def observe(windows,vectors,audit):
        anchors=defaultdict(list)
        for w in windows:
            if w['kind']=='anchor' and '0|'+w['id'] in vectors:
                v=np.array(vectors['0|'+w['id']]);anchors[w['label']].append((w,v/np.linalg.norm(v)))
        dist={}
        for label,entries in anchors.items():
            mat=np.array([v for _,v in entries]);s=(mat@mat.T)[np.triu_indices(len(mat),1)]
            if len(s):dist[label]=dict(n=len(mat),pairs=len(s),quantiles=np.quantile(s,[0,.25,.5,.75,1]).round(4).tolist())
        diagnostics['distribution']=dist
        rows=[]
        for w in windows:
            if w['kind']=='check':continue
            v=vectors.get('0|'+w['id'])
            if v is None:continue
            v=np.array(v);v=v/np.linalg.norm(v)
            ranks={}
            for label,entries in anchors.items():
                mat=np.array([x for r,x in entries if r['id']!=w['id']])
                if len(mat)<2:continue
                sims=mat@mat.T
                # Diagnostic reference only: most mutually similar three anchors.
                from itertools import combinations
                idx=max(combinations(range(len(mat)),3),key=lambda ix:min(sims[i,j] for i,j in combinations(ix,2))) if len(mat)>=3 else range(len(mat))
                c=mat[list(idx)].mean(axis=0);ranks[label]=round(float(v@c/np.linalg.norm(c)),4)
            source=next(r for r in raw if r['speaker']==w['label'] and abs(r['start']-w['start'])<.001)
            all_votes=defaultdict(list)
            for other in windows:
                y=vectors.get('0|'+other['id'])
                if y is None or other['kind']=='check' or other['id']==w['id']:continue
                all_votes[other['label']].append([round(float(np.dot(v,y)/np.linalg.norm(y)),4),other['start'],other['kind']])
            near={k:sorted(values,reverse=True)[:4] for k,values in all_votes.items()}
            rows.append(dict(support=near,start=w['start'],end=w['source_end'],old=w['label'],text=source['text'],scores=ranks))
        for row in rows:
            ranked=sorted(row['scores'].values(),reverse=True)
            row['margin']=round(ranked[0]-ranked[1],4) if len(ranked)>1 else None
        diagnostics['reference_scores']=rows
        anchor_tests=[]
        for w in windows:
            if w['kind']!='anchor':continue
            votes=[]
            run([r for r in windows if r['kind']=='anchor' and r['id']!=w['id']]+[dict(w,kind='probe')],vectors,votes)
            vote=next(r for r in votes if r['start']==w['start'] and r['old']==w['label'])
            anchor_tests.append(dict(start=w['start'],old=w['label'],text=label_at(w)['text'],candidates=vote['candidates'],
                                     margin=vote['margin']))
        diagnostics['held_out_anchor_scores']=anchor_tests
        diagnostics['confirmation']=[dict(start=w['start'],old=w['label'],expected=truth_label(label_at(w)),
            narration=any(abs(t-w['start'])<.015 for t in narration)) for w in windows if w['kind']!='check']
        decisions=run(windows,vectors,audit)
        audit_by={(r['start'],r['old']):r for r in audit}
        short_refs=defaultdict(list)
        for w in windows:
            vote=audit_by.get((w['start'],w['label']))
            if w['kind']=='probe' and vote and vote['result']=='original' and vote['candidates'][0][1]>=voice.REVIEW['lowest'] and vote['margin']>=.12:
                v=np.array(vectors['0|'+w['id']]);short_refs[w['label']].append((w['id'],v/np.linalg.norm(v)))
        for w in windows:
            vote=audit_by.get((w['start'],w['label']))
            if not vote or w['kind']=='check':continue
            v=np.array(vectors['0|'+w['id']]);v/=np.linalg.norm(v)
            short={}
            for label,items in short_refs.items():
                vs=[u for key,u in items if key!=w['id']]
                if len(vs)<3:continue
                c=np.mean(vs,axis=0);short[label]=round(float(v@c/np.linalg.norm(c)),4)
            vote['short_reference_scores']=short
        diagnostics['short_reference_counts']={k:len(v) for k,v in short_refs.items()}
        return decisions
    with patch.object(voice,'segment_decisions',observe):
        report=voice.analyze_audio(raw,pcm,model_dir=model,main_python=sys.executable,
                           worker_path=root/'speaker_embed_worker.py',segment_review=True)
    diagnostics['policy']=report.get('segment_policy',{})
    diagnostics['automatic']=report['segment_decisions']
    diagnostics['pending']=report.get('segment_pending',[])
    diagnostics['policy_scores']=report['segment_scores']
    diagnostics['raw_long_counts']={label:sum(r['speaker']==label and r['end']-r['start']>=1.8 for r in raw)
                                    for label in diagnostics['distribution']}
    diagnostics['truth_tracks']=sorted({r['speaker_id'] for r in truth})
    examples=diagnostics['confirmation']
    observed={r['start']:r['new'] for r in report['segment_decisions']}
    tp=sum(observed.get(r['start'])==r['expected'] for r in examples if r['expected'] and r['start'] in observed)
    fp=sum(observed[r['start']]!=r['expected'] for r in examples if r['expected'] and r['start'] in observed)
    wrong=[r for r in examples if r['expected'] and r['old']!=r['expected']]
    negatives=[r for r in examples if r['narration']]
    diagnostics['comparison']=dict(automatic=len(observed),matched_true=tp,matched_false=fp,
        precision=tp/(tp+fp) if tp+fp else None,unadjudicated=len(observed)-tp-fp,
        known_mislabeled=len(wrong),recovered=tp,missed=[r['start'] for r in wrong if r['start'] not in observed],
        narration_controls=len(negatives),narration_reassigned=sum(r['start'] in observed for r in negatives),
        narration_to_host=sum(observed.get(r['start'])=='API_S00' for r in negatives))
    # Separate positive control with real audio. Cut 2.4 s from each verified
    # host reference of sufficient duration, withhold its entire original
    # source from both enrollment and the competitor veto, then swap its label.
    frozen=voice.segment_windows(raw)
    known=[w for w in frozen if w['kind']=='anchor' and w['end']-w['start']>=2.6
           and truth_label(label_at(w))==w['label']=='API_S00']
    extra=[dict(w,id='CONTROL'+w['id'],label='API_S02',kind='probe',end=w['start']+2.4,
                source_end=w['start']+2.4) for w in known]
    narrators=[w for w in frozen if w['kind']=='anchor' and w['end']-w['start']>=2.6 and
               any(abs(w['start']-t)<.015 for t in narration)]
    extra.extend(dict(w,id='CONTROL'+w['id'],kind='probe',end=w['start']+2.4,source_end=w['start']+2.4) for w in narrators)
    extra_checks=[dict(w,id=f"V{w['id']}_{side}",kind='check',parent=w['id'],start=w['start']+1.2*side,end=w['start']+1.2*(side+1))
                  for w in extra for side in (0,1)]
    controls=[];negative_controls=[]
    def withheld(windows,vectors,audit):
        for w,hold in zip(extra,known+narrators):
            votes=[]
            chosen=run([r for r in frozen if r['kind']=='anchor' and r['id']!=hold['id']]+[w]+[c for c in extra_checks if c['parent']==w['id']],vectors,votes)
            answer=next(r for r in votes if r['start']==w['start'] and r['old']==w['label'])
            if hold in narrators:
                negative_controls.append(dict(**answer,wrongly_reassigned=any(v['start']==w['start'] for v in chosen)))
                continue
            controls.append(dict(**answer,expected='API_S00',recovered=any(abs(v['start']-w['start'])<.001
                            and v['new']=='API_S00' for v in chosen)))
        return []
    if extra:
        with patch.object(voice,'segment_windows',lambda rows:frozen+extra+extra_checks),patch.object(voice,'segment_decisions',withheld):
            voice.analyze_audio(raw,pcm,model_dir=model,main_python=sys.executable,worker_path=root/'speaker_embed_worker.py',segment_review=True)
    diagnostics['withheld_real_audio_controls']=controls
    diagnostics['withheld_narration_controls']=negative_controls
    evaluated={v['start'] for v in report['segment_scores']}
    diagnostics['comparison']['eligible_narration_controls']=sum(r['start'] in evaluated for r in negatives)
    diagnostics['distribution_quantiles']=['minimum','p25','median','p75','maximum']
    return diagnostics
